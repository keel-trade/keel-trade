"""`keel_library_*` — the verified Keel Library on the agent surface.

Three additive outcome tools wrapping the existing keel-api library
endpoints (spec 08): list published entries, read one entry's verified
facts, and fork an entry into the caller's org as a normal editable
strategy. The library is the product's set of verified, backtested,
immutable entries — forking one is the supported "start from something
proven" path (the same mechanic the web app's Library tab uses).

Guidance boundary (founder ruling 2026-08-21, Q-ledger entry for this
lane): the library is UNLOCKED here, not pushed. Exactly three
one-sentence touchpoints exist across the whole agent surface — the
fork tool's description below, one route line in `keel_account_status`
first_session, and the strategy-fork-and-iterate skill's tool list.
Nothing in build/compose guidance references the library; the
from-thesis path (`strategy-creation`) is unchanged. Do not add
library references to knowledge files without a new founder decision.
"""

from __future__ import annotations

from typing import Any

from keel.api_path import seg
from keel.errors import KeelError, NotFoundError

from . import register
from ._base import STRATEGY_NAME_FACT, OutcomeResult, OutcomeTool, ToolContext


# keel-api's CreatedVia vocabulary (schemas/library.py, spec 05 B1.3) keyed
# by the SDK's self-declared surface (keel/surface.py). The endpoint
# defaults omitted values to "app", which would mislabel agent forks —
# so the handler always sends the mapped value explicitly.
_SURFACE_TO_CREATED_VIA: dict[str, str] = {
    "cli": "cli",
    "local-mcp": "mcp-local",
    "hosted-mcp": "mcp-remote",
    "sdk": "sdk",
    "web": "app",
    "chat": "chat",
}


def _created_via() -> str:
    from keel.surface import current_surface

    return _SURFACE_TO_CREATED_VIA.get(current_surface(), "sdk")


def _headline(headline: Any) -> Any:
    """The entry's headline metrics at display precision (Q-1877): the
    library stores `"sharpe": 0.7554992060140537`, and `keel_library_list`'s
    JSON — its text block — handed that to the model verbatim. Rounded by
    the backtest view's one precision owner; the keys are unchanged."""
    from ._backtest_view import display_number

    if not isinstance(headline, dict):
        return headline
    return {key: display_number(key, value) for key, value in headline.items()}


def _entry_row(entry: dict) -> dict[str, Any]:
    """The compact per-entry projection both list and get share."""
    return {
        "slug": entry.get("slug"),
        "name": entry.get("name"),
        "category": entry.get("category"),
        "risk_band": entry.get("risk_band"),
        "headline": _headline(entry.get("headline")),
        "default_variant_id": entry.get("default_variant_id"),
    }


#: R-011: what an unknown Library slug's 404 tells the agent to do next. The
#: generic not-found hint names strategies, commits and backtests, none of
#: which fix a mistyped (or SEO-page) slug.
UNKNOWN_ENTRY_SUGGESTION = (
    "List the Library slugs with `keel_library_list`. For a strategy that is "
    "not a Library entry, write it with `keel_strategy_compose`, save it, then "
    "run `keel_backtest_run`."
)


def _library_not_found(err: NotFoundError) -> NotFoundError:
    """The translated 404 with a Library-specific next step (R-011).

    An ``unknown_variant`` 404 (a real entry, a mistyped setting) keeps the
    variant guidance; every other 404 from these routes is an unknown entry.
    The server's message and ``detail`` (``known_slugs``) pass through.
    """
    detail = err.detail if isinstance(err.detail, dict) else None
    code = (detail or {}).get("code")
    if code == "unknown_variant":
        suggestion = (
            "Pick a `variant_id` from `keel_library_get`'s variants, or omit it for the default."
        )
    else:
        suggestion = UNKNOWN_ENTRY_SUGGESTION
    out = NotFoundError(
        str(err),
        error_code=code if isinstance(code, str) else None,
        suggestion=suggestion,
    )
    out.detail = detail
    return out


#: R10A item 2: the one order ``keel_library_list`` sorts by, the headline key it reads. An agent asked for "the best
#: library strategy" read the whole list (about 10.8k characters) to find one row.
LIBRARY_SORTS = {"sharpe": "sharpe"}
#: The most rows ``limit`` keeps; the library holds about 30 entries.
LIBRARY_LIMIT_MAX = 50


def _sorted_rows(
    entries: list[dict[str, Any]], sort: str | None, limit: int | None
) -> list[dict[str, Any]]:
    """The rows in the library's order, or by published ``sort`` (highest first; a row with no value last, in the
    library's order), then the first ``limit``. An unknown ``sort`` never reaches here: the declared enum is refused by
    name before the handler (``_declared_choices``)."""
    rows = list(entries)
    if sort is not None:
        key = LIBRARY_SORTS[sort]

        def value(row: dict[str, Any]) -> float | None:
            headline = row.get("headline")
            return _num(headline.get(key)) if isinstance(headline, dict) else None

        rows = sorted(rows, key=lambda r: (value(r) is None, -(value(r) or 0.0)))
    return rows[:limit] if limit is not None else rows


def _list_handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    client = ctx.get_client()
    try:
        result = client.get("/v1/library")
    except KeelError:
        raise
    except Exception as e:  # noqa: BLE001
        raise KeelError(
            f"Failed to list library entries: {e}",
            suggestion="Check auth with `keel_account_status`; the library needs an authenticated session.",
        )

    rows = [_entry_row(e) for e in result.get("entries", [])]
    sort, limit = args.get("sort"), args.get("limit")
    entries = _sorted_rows(rows, sort, limit)
    extra: dict[str, Any] = {
        "count": result.get("count", len(rows)),
        "data_as_of": result.get("data_as_of"),
        "entries": entries,
    }
    if sort is not None or limit is not None:
        # The order and the cut are said beside the rows, so a short list never reads as the whole library.
        extra["shown"] = len(entries)
        if sort is not None:
            extra["sorted_by"] = f"published {LIBRARY_SORTS[sort]}, highest first"
    # Level 1 (RW-52, L2-1; round 3b items 22, 32): the call that starts from an entry, its slug to fill.
    from ._handoff import answer_next_call

    nxt = answer_next_call(
        "keel_library_fork",
        {"slug": None},
        "Forks the entry you pick, by its slug, into your strategies; keel_library_get reads one entry first.",
    )
    if nxt is not None:
        extra["next_call"] = nxt
    return OutcomeResult(hero_url=f"{ctx.app_url}/library", extra=extra)


def _served_variants(variants: Any) -> Any:
    """The entry's variants as this surface returns them: on the LISTED
    profile each is `_listed_projection.LISTED_LIBRARY_VARIANT_FIELDS`
    (Q-2268); the CLI keeps keel-api's rows whole."""
    from ._toolsets import is_listed_profile

    if not isinstance(variants, list) or not is_listed_profile():
        return variants
    from ._listed_projection import LISTED_LIBRARY_VARIANT_FIELDS, pick

    return [pick(v, LISTED_LIBRARY_VARIANT_FIELDS) for v in variants]


#: L2-2 (round 3b item 33): a variant's equity curve is about 7.5 KB, and an entry of 18 variants read 269 KB, 137 KB
#: of it curves, to answer 18 Sharpe figures. With level 1 on the curves are left out unless `curves` is given; off,
#: the entry is today's, curves included.
CURVES_INPUT = "curves"


def _curves_left_out(args: dict) -> bool:
    """Whether this read leaves the variants' curves out: level 1 on (the ``series`` capability, the input's own) and
    ``curves`` not asked. Such a read asks keel-api for none (``curves=false``, L2-46, Q-10291)."""
    from ._toolsets import level1_on

    # Asked of the input's own capability, so a caller told "curves=true" can always send it.
    return not args.get(CURVES_INPUT) and level1_on("series")


def _variants_with_curves(
    variants: Any, args: dict, served_left_out: Any = None
) -> tuple[Any, dict[str, Any] | None]:
    """``(variants, note)``: the variants as served, or, with level 1 on and ``curves`` not asked, without their
    ``equity_curve`` and a note that says so and how to ask (the curves are served unchanged when asked).

    ``served_left_out``: keel-api's ``curves_left_out`` for a read sent with ``curves=false`` (each variant's
    ``equity_curve`` then null; Q-10291). The count is the service's; a service that sent the curves anyway is cut
    here as before."""
    if not isinstance(variants, list) or not _curves_left_out(args):
        return variants, None
    with_curves = [v for v in variants if isinstance(v, dict) and v.get("equity_curve") is not None]
    left_out = (
        served_left_out
        if isinstance(served_left_out, int) and not isinstance(served_left_out, bool)
        else 0
    ) + len(with_curves)
    kept = [
        {k: x for k, x in v.items() if k != "equity_curve"} if isinstance(v, dict) else v
        for v in variants
    ]
    if not left_out:
        return kept, None
    return kept, {
        "left_out": left_out,
        "words": f"Each variant's equity curve is left out ({left_out} curves); curves=true serves them.",
    }


def _get_handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    slug: str = (args.get("slug") or "").strip()
    if not slug:
        raise KeelError(
            "Missing required `slug`.",
            error_code="missing_slug",
            exit_code=2,
            suggestion="Pass the entry slug from `keel_library_list` (e.g. `ma-crossover-crypto`).",
        )

    client = ctx.get_client()
    try:
        # L2-46 (Q-10291): a read that draws no curve asks for none, so up to 18 curves (about 7.5 KB each) are not
        # sent only to be dropped here.
        params = {"curves": "false"} if _curves_left_out(args) else {}
        result = client.get(f"/v1/library/{seg(slug)}", **params)
    except NotFoundError as e:
        raise _library_not_found(e) from e
    except KeelError:
        raise
    except Exception as e:  # noqa: BLE001
        raise KeelError(
            f"Failed to fetch library entry {slug!r}: {e}",
            suggestion="Verify the slug via `keel_library_list` — slugs are kebab-case.",
        )

    extra = _entry_row(result)
    variants, curves_note = _variants_with_curves(
        result.get("variants"), args, result.get("curves_left_out")
    )
    extra.update(
        {
            "entry_version": result.get("entry_version"),
            "data_as_of": result.get("data_as_of"),
            "stale": result.get("stale"),
            "backtest_window": result.get("backtest_window"),
            "variants": _served_variants(variants),
        }
    )
    if curves_note:
        extra["curves"] = curves_note
    # Level 1 (RW-52, L2-1; round 3b items 22, 32): the fork of this entry, its default variant unless one is named.
    from ._handoff import answer_next_call

    nxt = answer_next_call(
        "keel_library_fork",
        {"slug": result.get("slug") or slug},
        "Forks this entry into your strategies (its default variant; variant_id picks another); the fork's answer "
        "names the backtest of the copy.",
    )
    if nxt is not None:
        extra["next_call"] = nxt
    # The entry's structure, drawn the way the editor draws it (PLAN
    # §4.2) — so "what IS this strategy" is answered before the fork,
    # not after it. The library payload carries the graph only when the
    # entry publishes one; absent, the envelope is unchanged.
    view = _library_view(result, hero_url=f"{ctx.app_url}/library/{slug}")
    if view is not None:
        extra["view"] = view
    facts = library_facts_line(result)
    if facts:
        # The text block's `facts:` line (Q-1843). With a view, a host's
        # text block is the view's markdown plus the operational lines —
        # and the markdown draws only the STRUCTURE, so the verified facts
        # this tool's description promises reached the model on no host
        # that hides `structuredContent` (claude.ai).
        extra["library_facts"] = facts
    # No hold line (founder, 2026-09-23, Q-1901): `GET /v1/library/{slug}`
    # is asked for the package only — keel-api reads BTC closes only under
    # `references=true`, which this tool never sends — and a `reference` an
    # older keel-api still sends unasked is not projected. The package stores
    # no benchmark figure of its own.
    return OutcomeResult(
        hero_url=f"{ctx.app_url}/library/{slug}",
        extra=extra,
    )


#: Variants named on the facts line, best Sharpe first, before "+N more".
MAX_FACT_VARIANTS = 3

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _day(value: Any) -> str | None:
    from datetime import date

    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        d = date.fromisoformat(value[:10])
    except ValueError:
        return None
    return f"{_MONTHS[d.month - 1]} {d.day}, {d.year}"


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _metrics_phrase(
    sharpe: Any,
    ret: Any,
    drawdown: Any,
    trips: Any = None,
    *,
    positions: Any = None,
    full: bool = True,
) -> str:
    """`Sharpe 0.76 · return +56.5% · max drawdown −39.7% · 1,143 trades · 512 positions`.

    The library stores percents in percent units and the drawdown as a
    positive magnitude; it is said once, negative, with the card system's
    minus (the backtest view's rule). The positions count rides beside the
    trades when the headline carries it (trade-metrics spec 01 §9 L2, L5)."""
    bits: list[str] = []
    s, r, d, t = _num(sharpe), _num(ret), _num(drawdown), _num(trips)
    p = _num(positions)
    if s is not None:
        bits.append(f"Sharpe {s:.2f}")
    if r is not None:
        bits.append(f"return {'+' if r >= 0 else '−'}{abs(r):.1f}%")
    if d is not None and full:
        bits.append(f"max drawdown −{abs(d):.1f}%")
    if full:
        from ._backtest_view import count_label

        if t is not None:
            bits.append(f"{int(t):,} {count_label()}")
        if p is not None:
            bits.append(f"{int(p):,} {count_label('positions')}")
    return " · ".join(bits)


def library_facts_line(entry: Any) -> str | None:
    """The entry's verified facts as ONE line for the model (Q-1843).

    Exactly what `keel_library_get`'s description promises — headline
    metrics, backtest window, data freshness, the published variants — read
    from the payload keel-api already returns (`routers/library.py`), never
    recomputed. None when the entry carries none of them.
    """
    if not isinstance(entry, dict):
        return None
    parts: list[str] = []
    window = entry.get("backtest_window")
    if isinstance(window, dict):
        start, end = _day(window.get("start")), _day(window.get("end"))
        if start and end:
            parts.append(f"verified run {start} – {end}")
    headline = entry.get("headline")
    if isinstance(headline, dict):
        phrase = _metrics_phrase(
            headline.get("sharpe"),
            headline.get("total_return_pct"),
            headline.get("max_drawdown_pct"),
            headline.get("trades"),
            positions=headline.get("positions"),
        )
        if phrase:
            parts.append(phrase)
    as_of = _day(entry.get("data_as_of"))
    if as_of:
        parts.append(f"data as of {as_of}" + (" (stale)" if entry.get("stale") else ""))
    variants = [
        v
        for v in entry.get("variants") or []
        if isinstance(v, dict) and v.get("publishable", True) is not False
    ]
    if variants:
        default = next((v for v in variants if v.get("is_default")), None)
        # Name only settings a fork can take (Q-2498): a variant keel-api
        # marks `forkable: false` is counted, never recommended.
        ranked = sorted(
            (
                v
                for v in variants
                if v.get("forkable", True) is not False
                and _num((v.get("metrics") or {}).get("sharpe_ratio")) is not None
            ),
            key=lambda v: -_num(v["metrics"]["sharpe_ratio"]),  # type: ignore[operator]
        )
        named = []
        for v in ranked[:MAX_FACT_VARIANTS]:
            m = v.get("metrics") or {}
            tag = " (default)" if v is default else ""
            named.append(
                f"{v.get('label') or v.get('variant_id')}{tag}: "
                + _metrics_phrase(m.get("sharpe_ratio"), m.get("total_return"), None, full=False)
            )
        text = f"{len(variants)} variant{'' if len(variants) == 1 else 's'}"
        if named:
            text += " — " + "; ".join(named)
            if len(ranked) > len(named):
                text += f"; +{len(ranked) - len(named)} more"
        if default is not None and default not in ranked[:MAX_FACT_VARIANTS]:
            text += f"; default {default.get('label') or default.get('variant_id')}"
        parts.append(text)
    return " · ".join(parts) or None


def _library_view(entry: Any, *, hero_url: str) -> dict | None:
    """The `view` for one library entry, from the graph it publishes.

    A library entry is a published, immutable strategy: its version is
    the entry version, its status is PUBLISHED, and its verified numbers
    already ride the envelope's own fields — the view carries no
    evidence block rather than re-deriving one (one computation owner
    per measurement).
    """
    from ._strategy_view import build_view

    if not isinstance(entry, dict):
        return None
    metadata = {
        "name": entry.get("name") or entry.get("slug"),
        "status": "PUBLISHED",
        "version": entry.get("entry_version"),
    }
    return build_view(entry.get("graph"), metadata, url=hero_url)


def _fork_handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    slug: str = (args.get("slug") or "").strip()
    if not slug:
        raise KeelError(
            "Missing required `slug`.",
            error_code="missing_slug",
            exit_code=2,
            suggestion=(
                "Pass the entry slug from `keel_library_list` "
                "(e.g. `ma-crossover-crypto`). To fork one of your own "
                "strategies by id instead, use `keel_strategy_fork`."
            ),
        )

    body: dict[str, Any] = {"created_via": _created_via()}
    if args.get("variant_id"):
        body["variant_id"] = args["variant_id"]
    if args.get("name"):
        body["name"] = args["name"]

    client = ctx.get_client()
    try:
        result = client.post(f"/v1/library/{seg(slug)}/fork", json=body)
    except NotFoundError as e:
        raise _library_not_found(e) from e
    except KeelError:
        raise
    except Exception as e:  # noqa: BLE001
        raise KeelError(
            f"Failed to fork library entry {slug!r}: {e}",
            suggestion=(
                "Verify the slug via `keel_library_list`. If you passed a "
                "`variant_id`, check it against `keel_library_get`'s "
                "variants: a mistyped id returns `unknown_variant` with the "
                "known ids, and a variant marked `forkable: false` cannot be "
                "forked."
            ),
        )

    new_sid = result.get("strategy_id")
    extra: dict[str, Any] = {
        "strategy_id": new_sid,
        "name": result.get("name"),
        "source_slug": result.get("source_slug"),
        "entry_version": result.get("entry_version"),
        "variant_id": result.get("variant_id"),
        "is_default_variant": result.get("is_default_variant"),
    }
    # Level 1 (T18): a library fork starts a new family that records its source, and says what it carried.
    from .strategy_fork import fork_family_fields

    extra.update(
        fork_family_fields(
            client,
            new_sid,
            {
                "source": f"keel/{result.get('source_slug') or slug}",
                "entry_version": result.get("entry_version"),
                "variant_id": result.get("variant_id"),
                # The settings the variant applied to the entry, as keel-api applied them.
                "settings": result.get("applied") or None,
            },
        )
    )
    # What the fork now holds, read back from the server (PLAN §4.2) —
    # the same view every strategy-shaped tool carries. Advisory: the
    # fork has already happened.
    from .open_in_app import app_url_for
    from .strategy_get import view_for_strategy

    if new_sid:
        view = view_for_strategy(client, new_sid, ctx)
        if view is not None:
            extra["view"] = view
    # Level 1 (RW-52, L2-1, L2-3; round 3b items 22, 32; Q-10684): the backtest of the copy, and the paper slots.
    from ._handoff import fork_next_call

    nxt, slots = fork_next_call(ctx, new_sid)
    if nxt is not None:
        extra["next_call"] = nxt
    if slots is not None:
        extra["paper_slots"] = slots

    return OutcomeResult(
        run_id=new_sid,
        hero_url=app_url_for("strategy", new_sid, ctx) if new_sid else f"{ctx.app_url}/library",
        share_url=None,
        extra=extra,
    )


#: agent-surface-quality (spec 01 §3, lane K1): the hosted copy says when the tool applies and what it is not for.
_LISTED_LEVEL1_LIBRARY_LIST = (
    "Lists the Keel Library's verified strategies (the caller's own are `keel_strategy_search`), each with "
    "slug, name, category, risk band and its backtest's headline metrics. Use this when the person wants a "
    "tested strategy to begin with or asks what Keel offers, or when the account holds no strategy yet. "
    '`sort: "sharpe"` puts the highest published Sharpe first; `limit` keeps the first N. One entry\'s facts '
    "are `keel_library_get`; starting from one is `keel_library_fork`."
)

LIBRARY_LIST = register(
    OutcomeTool(
        name="keel_library_list",
        listed_level1_description=_LISTED_LEVEL1_LIBRARY_LIST,
        # The CLI and the local server, level 1 on: the same text (ASQ-18).
        level1_description=_LISTED_LEVEL1_LIBRARY_LIST,
        required_action="strategy.read",
        cli_path=("library", "list"),
        toolset="read-only",
        description=(
            "Lists the Keel Library's verified strategies (the caller's own are "
            "`keel_strategy_search`), each with slug, name, category, risk band and its backtest's "
            'headline metrics. `sort: "sharpe"` puts the highest published Sharpe first; `limit` '
            "keeps the first N. One entry's facts are `keel_library_get`; starting from one is "
            "`keel_library_fork`."
        ),
        # R10A item 2: additive and optional; with neither, the answer is the whole library as before. No input
        # description: the tool's text states both (the hosted input-description pins, QD-112).
        input_schema={
            "type": "object",
            "properties": {
                "sort": {"type": "string", "enum": list(LIBRARY_SORTS)},
                "limit": {"type": "integer", "minimum": 1, "maximum": LIBRARY_LIMIT_MAX},
            },
        },
        annotations={
            "title": "Browse the Strategy Library",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        handler=_list_handler,
    )
)


#: Level 1, the hosted connector (QD-85): the reviewed listed copy with its instructions to the model
#: taken out and no fact cut, served only to a caller whose block says `hosted_definitions: "new"`.
#: agent-surface-quality (spec 01 §3, lane K1): the hosted copy says when the tool applies and what it is not for.
_LISTED_LEVEL1_LIBRARY_GET = (
    "Reads one Keel Library entry's verified facts; the entry or one of its variants is forked with "
    "`keel_library_fork`. Use this when the person asks about a library strategy before copying it. Headline "
    "metrics, backtest window, data freshness and published variants (parameter presets with their own "
    "metrics), from the library's verified run."
)

LIBRARY_GET = register(
    OutcomeTool(
        name="keel_library_get",
        listed_level1_description=_LISTED_LEVEL1_LIBRARY_GET,
        # The CLI and the local server, level 1 on: the same text (ASQ-18).
        level1_description=_LISTED_LEVEL1_LIBRARY_GET,
        required_action="strategy.read",
        cli_path=("library", "get"),
        toolset="read-only",
        description=(
            "Read one Keel Library entry's verified facts before a fork — forking it is "
            "`keel_library_fork`. They are its headline metrics, backtest window, data "
            "freshness and published variants (parameter presets with their own metrics), "
            "from the library's verified run; a fork's own numbers come from its own "
            "`keel_backtest_run`."
        ),
        input_schema={
            "type": "object",
            "required": ["slug"],
            "properties": {
                "slug": {
                    "type": "string",
                    "x-cli-positional": True,
                    "description": "Library entry slug (kebab-case, from `keel_library_list`).",
                },
                # Level 1 (L2-2): published and accepted only while the service lists `series` (the read of a
                # series); omitted, each variant's equity curve is left out.
                CURVES_INPUT: {
                    "type": "boolean",
                    "description": "Serve each variant's equity curve (left out unless asked).",
                    "x-level1": "series",
                },
            },
        },
        annotations={
            "title": "Read a Library Strategy",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        handler=_get_handler,
    )
)


#: Level 1, the hosted connector (QD-85): the reviewed listed copy with its instructions to the model
#: taken out and no fact cut, served only to a caller whose block says `hosted_definitions: "new"`.
#: agent-surface-quality (spec 01 §3, lane K1): the hosted copy says when the tool applies and what it is not for.
_LISTED_LEVEL1_LIBRARY_FORK = (
    "Copies a verified Keel Library strategy into this account as an editable strategy — a copy of a Keel "
    "strategy or a share link is `keel_strategy_fork`. Use this when the person wants a library strategy as "
    "their own: the copy is theirs to test, change and run on paper. It has its own "
    "history; the entry's published metrics stay the entry's. A `variant_id` from `keel_library_get` selects "
    "a published preset."
)

LIBRARY_FORK = register(
    OutcomeTool(
        name="keel_library_fork",
        listed_level1_description=_LISTED_LEVEL1_LIBRARY_FORK,
        # The CLI and the local server, level 1 on: the same text (ASQ-18).
        level1_description=_LISTED_LEVEL1_LIBRARY_FORK,
        required_action="strategy.create",
        rate_tier="mutation",
        cli_path=("library", "fork"),
        toolset="backtest",
        # grounded-in: system/chat/collaboration.md §4 (iterate on a copy — the smallest
        # change, one at a time) + spec 08 §5 (library fork provenance: the
        # forked strategy is a normal, editable strategy; entries immutable)
        # + q3-wedges 03 §4.1 C5 (fork-and-verify is the product's trust
        # mechanic — the entry's numbers are the library's run, the user's
        # evidence comes from their own re-run).
        description=(
            "Copies a verified Keel Library strategy into this account as an editable "
            "strategy — a copy of a Keel strategy or a share link is "
            "`keel_strategy_fork`. The fork is a full copy with its own history; its "
            "evidence comes from its own `keel_backtest_run`, not the entry's published "
            "metrics. A `variant_id` from `keel_library_get` selects a published preset; "
            "`ma-crossover-crypto` is the simple entry new web users start from."
        ),
        input_schema={
            "type": "object",
            "required": ["slug"],
            "properties": {
                "slug": {
                    "type": "string",
                    "x-cli-positional": True,
                    "description": "Library entry slug (kebab-case, from `keel_library_list`).",
                },
                "variant_id": {
                    "type": "string",
                    "description": (
                        "Optional variant preset from `keel_library_get`; omitted, the "
                        "entry's default applies."
                    ),
                },
                "name": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 255,
                    "description": f"Optional name for the forked strategy. {STRATEGY_NAME_FACT}",
                },
            },
        },
        annotations={
            "title": "Copy a Library Strategy",
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
            "openWorldHint": False,
        },
        handler=_fork_handler,
    )
)
