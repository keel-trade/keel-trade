"""`keel_markets`: the markets with their volume and listing date, or the coins a rule picks as of a day
(level 1, tool spec T10; lane D7).

The service could already answer both, and no tool asked: the CLI's ``keel universe`` lists instruments with no
volume, and nothing sent a pick day (tool spec §14: "the service accepts a past day; the tool sends none"). Two
forms, both on keel-api's existing universe routes (no level 1 route is involved):

* **The list** (no ``pick``): ``GET /v1/universe/instruments`` in the class vocabulary (so each row carries
  ``history_start``, the start of the market's current listing history), joined with one
  ``POST /v1/universe/resolve`` ranking by traded dollar volume (``mode: top_volume``, ``top_n`` the 200-market
  cap) over ``lookback`` (7d by default) ending at ``as_of``. Markets past the 200 most traded have no volume here
  and say so (``volume: null``, ``volume_rank: null``). Ordered by volume, most traded first; paged with a cursor.
* **A pick** (``pick``): the rule's selectors, exactly the ones a Universe declaration carries
  (``DECLARATION_SELECTORS`` in ``libs/db/queries/universe_resolver.py``; a test holds the two lists equal), sent
  to ``POST /v1/universe/resolve`` with ``as_of``. The answer is the coins as of that instant, with the service's
  own snapshot note, ranking, warnings and what it dropped.

Inputs the service does not know are refused here, never sent: the resolve route drops unknown keys silently, so a
mistyped selector would otherwise resolve a different list with no error (build plan §2 rule 4).

- A read: both routes read only. It spends nothing.
- It exists whenever level 1 is on (``Level1()``: the routes are not level 1 routes, so no capability names them).
  On the hosted connector the same read is ``keel_find`` with ``question="markets"`` (QD-85);
  :func:`read_markets` is the one code both use.

REGISTRATION (the coordinator's, ``handoffs/D7.md``): the module's line in ``OUT/__init__.py::_bootstrap``, its
rows in ``_tool_classes.py`` and ``_annotation_justifications.py``.
"""

# grounded-in: services/keel-api/src/routers/universe.py (ResolveUniverseRequest/Response, list_instruments);
# libs/db/queries/universe_resolver.py DECLARATION_SELECTORS and MAX_UNIVERSE_SYMBOLS.

from __future__ import annotations

import re
from typing import Any

from keel.errors import KeelError, UsageError

from . import register
from ._base import Level1, OutcomeResult, OutcomeTool, ToolContext


#: The selectors a pick takes: a Universe declaration's (``universe_resolver.DECLARATION_SELECTORS``), held equal
#: to it by ``tests/test_d7_reads_and_record.py``.
PICK_KEYS: frozenset[str] = frozenset(
    {
        "mode",
        "market",
        "symbols",
        "categories",
        "top_n",
        "exclusions",
        "inclusions",
        "lookback",
        "volume_quartiles",
        "min_trailing_dollar_volume",
        "min_trailing_notional_proxy",
        "asset_classes",
        "all",
        "top_fraction",
        "min_history",
        "picks",
        "exclude_tags",
    }
)
#: The most markets one ranking returns (``universe_resolver.MAX_UNIVERSE_SYMBOLS``).
RANKED_MAX = 200
LOOKBACKS = ("7d", "30d", "90d")
#: Rows a page of the list holds at most, by tool.
PAGE_MAX = 50

#: The keys of a pick's answer this read serves, as the service named them (``ResolveUniverseResponse``).
PICK_ANSWER_KEYS = (
    "as_of",
    "snapshot_note",
    "count",
    "rankings",
    "pick_counts",
    "class_counts",
    "pool_size",
    "warnings",
    "resolution_note",
    "dropped",
    "symbol_status",
)

_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_INSTANT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})$")

#: What each form takes. Anything else given is refused: an input a form does not use is never dropped.
LIST_INPUTS = frozenset(
    {"as_of", "asset_classes", "include_delisted", "lookback", "limit", "cursor"}
)
PICK_INPUTS = frozenset({"as_of", "pick"})


#: Every class the list reads (``asset_classes``), for a ready call that lists every market.
LIST_CLASSES = ("crypto", "stocks", "indices", "commodities", "fx", "preipo")

#: A pick a rule takes, the example every pick refusal carries.
_PICK_EXAMPLE = {"mode": "top_volume", "top_n": 20}


def _known_pick(pick: dict[str, Any]) -> dict[str, Any]:
    """``pick`` without the selectors a rule does not take, when what is left names a mode; else the example rule."""
    known = {k: v for k, v in pick.items() if k in PICK_KEYS}
    return known if "mode" in known else dict(_PICK_EXAMPLE)


def _refuse(tool: str, message: str, *, example: dict[str, Any], suggestion: str) -> UsageError:
    """A refusal before any read. ``example`` is the envelope's ``example``, the input that WOULD work (as the
    suggestion says it), never the input refused: BATCH-10 (open list L1-09) read ``{"lookback": "30d"}`` as the
    example beside "without `lookback`"."""
    return UsageError(message + " Nothing was read.", suggestion=suggestion, input=example)


def instant_of(as_of: Any, *, tool: str) -> str | None:
    """``as_of`` as the resolve route takes it: a day reads as 00:00 UTC of that day; an instant needs its zone."""
    if as_of is None:
        return None
    text = as_of.strip() if isinstance(as_of, str) else ""
    if _DAY.match(text):
        return f"{text}T00:00:00+00:00"
    if _INSTANT.match(text):
        return text.replace("Z", "+00:00") if text.endswith("Z") else text
    raise _refuse(
        tool,
        f"`as_of` is a day (2025-06-01, read as 00:00 UTC) or an instant with its zone; {as_of!r} is neither.",
        example={"as_of": "2025-06-01"},
        suggestion=f'{tool} with as_of="2025-06-01".',
    )


def _offset_of(cursor: Any, *, tool: str) -> int:
    if cursor is None:
        return 0
    if isinstance(cursor, str) and cursor.startswith("m:") and cursor[2:].isdigit():
        return int(cursor[2:])
    raise _refuse(
        tool,
        f"`cursor` {cursor!r} is not a markets cursor (the `next_cursor` of the list before).",
        example={},
        suggestion=f"{tool} without `cursor` reads the first page.",
    )


def _classes_param(value: Any, *, tool: str) -> str:
    if value is None:
        return "crypto"
    if isinstance(value, str):
        value = [value]
    if (
        not isinstance(value, (list, tuple))
        or not value
        or not all(isinstance(v, str) for v in value)
    ):
        raise _refuse(
            tool,
            f"`asset_classes` is a list of classes (crypto, stocks, indices, commodities, fx, preipo); {value!r} "
            "is not.",
            example={"asset_classes": ["crypto"]},
            suggestion=f'{tool} with asset_classes=["crypto"].',
        )
    return ",".join(v.strip() for v in value)


def read_list(client: Any, args: dict[str, Any], *, tool: str, page_max: int) -> dict[str, Any]:
    """The list form: every market with its listing date and its traded dollar volume over ``lookback``."""
    as_of = instant_of(args.get("as_of"), tool=tool)
    lookback = args.get("lookback") or "7d"
    if lookback not in LOOKBACKS:
        raise _refuse(
            tool,
            f"`lookback` is one of {', '.join(LOOKBACKS)}; {lookback!r} is not.",
            example={"lookback": "7d"},
            suggestion=f'{tool} with lookback="7d".',
        )
    limit = args.get("limit") or page_max
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= page_max:
        raise _refuse(
            tool,
            f"`limit` is 1 to {page_max}; {limit!r} is not.",
            example={"limit": page_max},
            suggestion=f"{tool} with limit={page_max}.",
        )
    offset = _offset_of(args.get("cursor"), tool=tool)
    classes = _classes_param(args.get("asset_classes"), tool=tool)
    params: dict[str, Any] = {"asset_classes": classes}
    if args.get("include_delisted"):
        params["include_delisted"] = True
    rows = client.get("/v1/universe/instruments", **params)
    if not isinstance(rows, list):
        raise KeelError(
            "The instruments answer has an unsupported shape; nothing was read from it.",
            error_code="invalid_response",
        )
    body: dict[str, Any] = {"mode": "top_volume", "top_n": RANKED_MAX, "lookback": lookback}
    if classes != "crypto":
        body["asset_classes"] = classes.split(",")
    if as_of is not None:
        body["as_of"] = as_of
    ranked = client.post("/v1/universe/resolve", json=body)
    rankings = ranked.get("rankings") if isinstance(ranked, dict) else None
    if (
        not isinstance(rankings, dict)
        and isinstance(ranked, dict)
        and "rankings" in ranked
        and ranked.get("supply_before_filters") == 0
    ):
        # L2-55 (T20): the service ranks and ranked nothing (it serves null for an empty ranking), e.g. a day before
        # its volume data starts. Not an older service: its own words say why.
        rankings = {}
        said = "; ".join(w for w in ranked.get("warnings") or [] if isinstance(w, str))
        volume_note = (
            f"No market is ranked by traded dollar volume over the {lookback} ending at "
            f"{ranked.get('as_of') or as_of or 'now'}, so `volume` is null on every row"
            + (f". The ranking says: {said}." if said else ".")
        )
    elif not isinstance(rankings, dict):
        # An older service ranks without serving the ranking: the list is served, its volume is not.
        rankings = {}
        volume_note = "This Keel service does not serve the volume ranking; volume is not read."
    else:
        volume_note = (
            f"Volume is traded dollar volume over the {lookback} ending at "
            f"{ranked.get('as_of') or as_of or 'now'}, for the {RANKED_MAX} most traded; past them it is not read."
        )
    markets: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("symbol"), str):
            continue
        rank = rankings.get(row["symbol"])
        rank = rank if isinstance(rank, dict) else {}
        markets.append(
            {
                "symbol": row["symbol"],
                "status": row.get("status", "active"),
                "listed_since": row.get("history_start"),
                "volume": rank.get("trailing_notional"),
                "volume_rank": rank.get("rank"),
                **({"asset_class": row["asset_class"]} if row.get("asset_class") else {}),
            }
        )
    markets.sort(key=lambda m: (m["volume_rank"] is None, m["volume_rank"] or 0, m["symbol"]))
    page = markets[offset : offset + limit]
    next_offset = offset + len(page)
    return {
        "form": "list",
        "as_of": ranked.get("as_of") if isinstance(ranked, dict) else as_of,
        "lookback": lookback,
        "total": len(markets),
        "ranked": sum(1 for m in markets if m["volume_rank"] is not None),
        "markets": page,
        "next_cursor": f"m:{next_offset}" if next_offset < len(markets) else None,
        "words": (
            f"{len(markets)} markets; {len(page)} on this page, most traded first. "
            "`listed_since` is where the market's current listing history starts. " + volume_note
        ),
    }


def read_pick(client: Any, args: dict[str, Any], *, tool: str) -> dict[str, Any]:
    """The pick form: the coins the rule picks as of ``as_of`` (now, when none is given)."""
    pick = args.get("pick")
    if not isinstance(pick, dict) or not pick:
        raise _refuse(
            tool,
            "`pick` is a rule's selectors, as a Universe declaration writes them "
            '({"mode": "top_volume", "top_n": 20}).',
            example={"pick": dict(_PICK_EXAMPLE)},
            suggestion=f'{tool} with pick={{"mode": "top_volume", "top_n": 20}}.',
        )
    unknown = sorted(set(pick) - PICK_KEYS)
    if unknown:
        raise _refuse(
            tool,
            f"`pick` holds {', '.join(repr(k) for k in unknown)}, which a rule does not take "
            f"(it takes {', '.join(sorted(PICK_KEYS))}).",
            example={"pick": _known_pick(pick)},
            suggestion="The same selectors as the strategy's Universe declaration.",
        )
    if "mode" not in pick:
        raise _refuse(
            tool,
            "`pick` names no `mode` (manual, category or top_volume).",
            example={"pick": dict(_PICK_EXAMPLE)},
            suggestion=f'{tool} with pick={{"mode": "top_volume", "top_n": 20}}.',
        )
    body = dict(pick)
    as_of = instant_of(args.get("as_of"), tool=tool)
    if as_of is not None:
        body["as_of"] = as_of
    answer: dict[str, Any] | None = None
    try:
        answer = _resolve(client, body)
    except KeelError as err:
        # F4 (staging): a pick of names only ("gold", "bitcoin") is refused whole, UNIVERSE_NOTHING_TRADEABLE, with
        # each name's did-you-mean in the refusal; when every name has one, the names are read as those markets
        applied = _refusal_applicable(body, err)
        if not applied:
            raise _with_ready_call(err, body, args, tool=tool) from None
    else:
        applied = _applicable(body, answer)
    if applied or answer is None:
        # Q6 (report N §2.4: "gold", "bitcoin", "nvda" dropped with the right market in the warning): each named
        # symbol with one did-you-mean is asked again as that market, once, and the answer says so. A name whose
        # market is already named is read as it too, so the answer never says it dropped that name (F4).
        answer = _resolve(client, {**body, "symbols": _applied_symbols(body["symbols"], applied)})
    out: dict[str, Any] = {"form": "pick", "pick": pick, "coins": answer["resolved"]}
    if applied:
        out["applied"] = applied
        # A fact about what was read, never an order to read it (agent-surface-quality spec 01 §3, lane K1).
        (asked, used), *rest = applied.items()
        out["applied_note"] = (
            f"{asked!r} was read as {used}" + "".join(f", {a!r} as {u}" for a, u in rest) + "."
        )
    out.update({k: answer[k] for k in PICK_ANSWER_KEYS if answer.get(k) is not None})
    if as_of is None:
        out["as_of_applied"] = "now"
    return out


def _resolve(client: Any, body: dict[str, Any]) -> dict[str, Any]:
    answer = client.post("/v1/universe/resolve", json=body)
    if not isinstance(answer, dict) or not isinstance(answer.get("resolved"), list):
        raise KeelError(
            "The pick answer has an unsupported shape; nothing was read from it.",
            error_code="invalid_response",
        )
    return answer


def _applicable(body: dict[str, Any], answer: dict[str, Any]) -> dict[str, str]:
    """``{named: market}`` for each symbol a pick named that the service dropped and gave one did-you-mean for
    (``suggestions``: ``bitcoin`` is ``BTC``, ``gold`` is ``xyz:GOLD``). A name whose market is already named is
    read as it too (F4): the pick asks for that market once, and the answer never says "dropped bitcoin, did you
    mean BTC?" beside a BTC it holds."""
    named = body.get("symbols")
    hints = answer.get("suggestions")
    if not isinstance(named, list) or not isinstance(hints, dict):
        return {}
    return {
        sym: hints[sym]
        for sym in named
        if isinstance(sym, str) and isinstance(hints.get(sym), str) and hints[sym] != sym
    }


def _applied_symbols(named: list[Any], applied: dict[str, str]) -> list[Any]:
    """The pick's symbols with each applied name read as its market, in order, each market once."""
    return list(
        dict.fromkeys(applied.get(sym, sym) if isinstance(sym, str) else sym for sym in named)
    )


#: The refusal a pick with nothing Keel trades answers (``universe_resolver.UniverseNothingTradeable``).
NOTHING_TRADEABLE = "UNIVERSE_NOTHING_TRADEABLE"


def _refusal_suggestions(body: dict[str, Any], err: KeelError) -> dict[str, str | None] | None:
    """``{named: its one did-you-mean or None}`` for each symbol a NOTHING_TRADEABLE refusal of a named pick reads as
    unknown (its ``symbols`` block: status and suggestion per symbol); None for any other refusal, or when a named
    symbol is not unknown (a delisted or unserved market has no name to read it as)."""
    named = body.get("symbols")
    detail = getattr(err, "detail", None)
    if err.error_code != NOTHING_TRADEABLE or not isinstance(named, list) or not named:
        return None
    listing = detail.get("symbols") if isinstance(detail, dict) else None
    if not isinstance(listing, dict):
        return None
    out: dict[str, str | None] = {}
    for sym in named:
        row = listing.get(sym) if isinstance(sym, str) else None
        if not isinstance(row, dict) or row.get("status") != "unknown":
            return None
        hint = row.get("suggestion")
        out[sym] = hint if isinstance(hint, str) and hint and hint != sym else None
    return out


def _refusal_applicable(body: dict[str, Any], err: KeelError) -> dict[str, str]:
    """``{named: market}`` when EVERY symbol a refused named pick asked for is unknown and has one did-you-mean;
    else ``{}`` (the refusal stands)."""
    hints = _refusal_suggestions(body, err)
    if not hints or any(h is None for h in hints.values()):
        return {}
    return {sym: hint for sym, hint in hints.items() if hint is not None}


def _with_ready_call(
    err: KeelError, body: dict[str, Any], args: dict[str, Any], *, tool: str
) -> KeelError:
    """``err`` (a NOTHING_TRADEABLE refusal of names, some without a did-you-mean) with the call that would work as
    its ``next_call``: the same pick with each suggested market in place of its name and the names with none left
    out; with no suggestion at all, the list of markets in every class, to pick the market from. Any other
    refusal is returned as it is."""
    hints = _refusal_suggestions(body, err)
    if hints is None:
        return err
    lead = {"question": "markets"} if tool == "keel_find" else {}
    as_of = {"as_of": args["as_of"]} if args.get("as_of") is not None else {}
    named = [hint for hint in hints.values() if hint is not None]
    unread = [sym for sym, hint in hints.items() if hint is None]
    if named:
        pick = {**args["pick"], "symbols": list(dict.fromkeys(named))}
        said = ", ".join(f"{sym!r} as {hint}" for sym, hint in hints.items() if hint is not None)
        err.next_call = {
            "tool": tool,
            "args": {**lead, "pick": pick, **as_of},
            "reason": (
                f"The same pick reading {said}; {', '.join(repr(s) for s in unread)} "
                f"{'has' if len(unread) == 1 else 'have'} no market by that name."
            ),
        }
    else:
        err.next_call = {
            "tool": tool,
            "args": {**lead, "asset_classes": list(LIST_CLASSES), **as_of},
            "reason": "No market is named like these; the list of markets in every class, to pick from.",
        }
    return err


def read_markets(
    client: Any, args: dict[str, Any], *, tool: str, page_max: int = PAGE_MAX
) -> dict[str, Any]:
    """Either form, by whether ``pick`` was given; an input the form does not take is refused first."""
    given = {k for k, v in args.items() if v is not None and v is not False}
    form, takes = ("pick", PICK_INPUTS) if args.get("pick") is not None else ("list", LIST_INPUTS)
    extra = sorted(given - takes)
    if extra:
        said = ", ".join(f"`{k}`" for k in extra)
        raise _refuse(
            tool,
            f"The {form} form of markets does not take {said}"
            + (
                "; a pick carries its own lookback and classes inside `pick`."
                if form == "pick"
                else "."
            ),
            example={k: args[k] for k in sorted(given - set(extra))},
            suggestion=f"{tool} without {said}.",
        )
    if form == "pick":
        return read_pick(client, args, tool=tool)
    return read_list(client, args, tool=tool, page_max=page_max)


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    return OutcomeResult(extra=read_markets(ctx.get_client(), args, tool="keel_markets"))


#: The inputs, shared with keel_find's `markets` question.
MARKETS_PROPERTIES: dict[str, Any] = {
    "as_of": {
        "type": "string",
        "description": (
            "The day (2025-06-01, read as 00:00 UTC) or instant with its zone the volume and a pick are as of. "
            "Without it, now."
        ),
    },
    "pick": {
        "type": "object",
        "description": (
            "A rule's selectors, as a Universe declaration writes them: `mode` (manual, category, top_volume) and "
            "`top_n`, `categories`, `symbols`, `lookback`, `min_trailing_dollar_volume`, `asset_classes`, "
            "`exclusions`, `inclusions` and the rest. With it, the answer is the coins the rule picks as of "
            "`as_of`; without it, the list of markets."
        ),
    },
    "asset_classes": {
        "type": "array",
        "items": {"type": "string"},
        "description": "The list's classes: crypto (the default), stocks, indices, commodities, fx, preipo.",
    },
    "include_delisted": {
        "type": "boolean",
        "description": "The list also holds delisted markets.",
    },
    "lookback": {
        "type": "string",
        "enum": list(LOOKBACKS),
        "description": "The list's volume window, ending at `as_of`: 7d (the default), 30d or 90d.",
    },
}

INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        **MARKETS_PROPERTIES,
        "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": PAGE_MAX,
            "description": f"The list's rows on one page, 1 to {PAGE_MAX} (default {PAGE_MAX}).",
        },
        "cursor": {
            "type": "string",
            "description": "The list's next page: the `next_cursor` of the answer before.",
        },
    },
}

DESCRIPTION = (
    "The markets Keel has, each with its traded dollar volume over a window and the day its listing history "
    "starts, most traded first, paged; or, given `pick` (a rule's selectors, as a Universe declaration writes "
    "them), the coins that rule picks as of `as_of`, a past day included, with the ranking it used and what it "
    "dropped. A read: it spends nothing."
)

TOOL = register(
    OutcomeTool(
        name="keel_markets",
        cli_path=("markets",),
        toolset="read-only",
        description=DESCRIPTION,
        input_schema=INPUT_SCHEMA,
        annotations={
            "title": "List Markets",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        handler=_handler,
        required_action="strategy.read",
        # Exists whenever level 1 is on: its routes are not level 1 routes. Not in LISTED_LEVEL1_TOOLS: on the
        # hosted connector the same read is keel_find's `markets` question (QD-85).
        level1=Level1(),
    )
)
