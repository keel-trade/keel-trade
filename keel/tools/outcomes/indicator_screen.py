"""``keel_indicator_screen``: one technical indicator across markets, now or over a period (agentic-finance spec 04 §A).

``GET /v1/indicators/{slug}`` (lane Q) takes the public Indicators API's query and answers its body plus ``billing``.
The tool builds that query from named inputs, reads the slug and the timeframe against the bundled catalog
(``keel/data/indicator_catalog.json``, a slim copy of the Indicators API's own) so a wrong name is answered here with
the nearest ones, and turns the body into ranked rows. Every other bound (an argument's range, the coins, the cells) is
the service's, whose refusal names the fix.

The composed screen is ``keel_screener_run``: several measures, funding, open interest, a filter, a saved table. This
tool saves nothing.

History is one call: up to :data:`HISTORY_VALUES_MAX` values come back bar by bar; a longer one comes back as each
coin's last, mean, lowest and highest over the period, and says so.
"""

from __future__ import annotations

import difflib
import json
import re
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from importlib.resources import files
from typing import Any

from keel.api_path import seg
from keel.errors import EntitlementError, KeelError, UsageError

from . import register
from ._base import Level1, OutcomeResult, OutcomeTool, ToolContext, listed_schema
from ._orders import (
    FUNDING_INPUT,
    asked_dry_run,
    dry_run_answer,
    funding_given,
    off_listed,
)


INDICATORS_CAPABILITY = "indicators"
PLAN_UNIT = "indicator_cells"
MODES = ("latest", "history")
RANKS = ("highest", "lowest")
DEFAULT_TIMEFRAME = "1h"
#: History with no ``start``: this many bars back from the newest closed one.
HISTORY_BARS = 100
#: The most values one history answer carries bar by bar (coins times bars).
HISTORY_VALUES_MAX = 1_000

_MINUTES = {"m": 1, "h": 60, "d": 1440}
_NAME = re.compile(r"[^a-z0-9]+")


@lru_cache(maxsize=1)
def catalog() -> dict[str, Any]:
    """The bundled catalog (``scripts/build_data.py``, ``build_indicator_catalog``)."""
    return json.loads(files("keel.data").joinpath("indicator_catalog.json").read_text())


def _key(text: str) -> str:
    return _NAME.sub("", text.lower())


def find_indicator(asked: Any) -> dict[str, Any]:
    """The catalog entry named by its slug or name in any case or spacing (``RSI``, ``Bollinger Bands``)."""
    entries = catalog()["indicators"]
    key = _key(asked) if isinstance(asked, str) else ""
    for entry in entries:
        if key and key in (_key(entry["slug"]), _key(entry["name"])):
            return entry
    slugs = [entry["slug"] for entry in entries]
    near = difflib.get_close_matches(
        str(asked or "").lower().replace(" ", "-"), slugs, n=3, cutoff=0.5
    )
    err = UsageError(
        f"There is no indicator called {asked!r}; nothing was read."
        + ("" if near else f" The {len(slugs)} indicators: {', '.join(slugs)}."),
        suggestion=(
            f"The nearest {'is' if len(near) == 1 else 'are'} {', '.join(near)}."
            if near
            else "A measure that is not an indicator (funding, returns, open interest) is a screen: keel_screener_run."
        ),
        error_code="unknown_indicator",
    )
    if near:
        err.input = {"slug": near[0]}
    raise err


def _step(timeframe: str) -> timedelta:
    return timedelta(minutes=int(timeframe[:-1]) * _MINUTES[timeframe[-1]])


def _stamp(at: datetime) -> str:
    return f"{at:%Y-%m-%dT%H:%MZ}"


def _instant(name: str, value: str) -> datetime:
    text = value.strip()
    for pattern in ("%Y-%m-%d", "%Y-%m-%dT%H:%MZ", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            return datetime.strptime(text, pattern).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    raise UsageError(
        f"`{name}` is a UTC date such as 2026-01-01 or 2026-01-01T04:00Z; {value!r} is not. Nothing was read.",
        suggestion=f"Send {name} as 2026-01-01.",
        input={name: "2026-01-01"},
    )


def _coins_asked(universe: str) -> int:
    """The most coins the universe text can name."""
    if "," in universe:
        return len([c for c in universe.split(",") if c])
    if universe.startswith("top:") and universe[4:].isdigit():
        return int(universe[4:])
    return catalog()["max_coins"] if universe in ("all", "stocks") else 1


def _text(value: Any) -> str:
    """An indicator setting as the query spells it."""
    return ("true" if value else "false") if isinstance(value, bool) else str(value)


def build_query(args: dict, entry: dict[str, Any], now: datetime) -> dict[str, str]:
    """The route's query for one call. Refuses, before a request, what the tool's own inputs cannot mean."""
    universe = re.sub(r"\s+", "", str(args.get("universe") or ""))
    if not universe:
        raise UsageError(
            "`universe` says which coins to read; nothing was read.",
            suggestion='One coin is "BTC", several "BTC,ETH,SOL", the most traded "top:50".',
            input={"universe": "BTC"},
        )
    timeframe = args.get("timeframe") or DEFAULT_TIMEFRAME
    settings = args.get("params") or {}
    known = {arg["name"] for arg in entry["args"]}
    unknown = sorted(set(settings) - known)
    if unknown:
        raise UsageError(
            f"{entry['slug']} has no setting {', '.join(unknown)}; nothing was read. "
            + (
                "Its settings: "
                + ", ".join(f"{a['name']} (default {_text(a['default'])})" for a in entry["args"])
                + "."
                if known
                else "It has no settings."
            ),
            suggestion="Send only those in `params`.",
            input={"params": {a["name"]: a["default"] for a in entry["args"]}},
        )
    query = {"universe": universe, "tf": timeframe, **{k: _text(v) for k, v in settings.items()}}
    mode = args.get("mode") or "latest"
    start, end = args.get("start"), args.get("end")
    if mode == "latest":
        if start or end:
            raise UsageError(
                '`start` and `end` read a period, which is mode="history"; nothing was read.',
                suggestion='The same call with mode="history".',
                input={"mode": "history"},
            )
        return {**query, "at": "latest"}
    step = _step(timeframe)
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    newest = epoch + ((now - epoch) // step) * step
    until = _instant("end", end) if end else None
    since = _instant("start", start) if start else (until or newest) - HISTORY_BARS * step
    query["start"] = _stamp(since)
    if until is not None:
        query["end"] = _stamp(until)
    bars = max(0, ((until or newest) - since) // step)
    if bars * _coins_asked(universe) > HISTORY_VALUES_MAX:
        query["format"] = "summary"
    return query


def _unreadable() -> KeelError:
    return KeelError(
        "The indicator answer has an unsupported shape; nothing was read from it.",
        error_code="invalid_response",
    )


def _number(value: Any) -> float | int | None:
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def _round(value: float | int | None) -> float | int | None:
    """Six significant digits: enough to rank and to read, on any price scale."""
    return None if value is None else float(f"{value:.6g}")


def _ranked(rows: list[dict[str, Any]], by: str, rank: str) -> list[dict[str, Any]]:
    """Rows with a value by it, ties by coin, then the rows with none by coin."""
    ready = [r for r in rows if r.get(by) is not None]
    ready.sort(key=lambda r: r["coin"])
    ready.sort(key=lambda r: r[by], reverse=rank == "highest")
    return ready + sorted((r for r in rows if r.get(by) is None), key=lambda r: r["coin"])


def _settings_words(meta: dict[str, Any]) -> str:
    settings = meta.get("settings")
    if not isinstance(settings, dict) or not settings:
        return ""
    return " (" + ", ".join(f"{k} {_text(v)}" for k, v in settings.items()) + ")"


def scale_words(entry: dict[str, Any], meta: dict[str, Any], coins: int) -> str | None:
    """That the order across coins is not a comparison, for an indicator in each coin's own price or volume units."""
    if coins < 2:
        return None
    scale = entry["cross_section"]
    settings = meta.get("settings") if isinstance(meta.get("settings"), dict) else {}
    for arg, by_value in entry["cross_section_by_arg"].items():
        scale = by_value.get(settings.get(arg), scale)
    unit = {"price_level": "price", "volume_level": "volume"}.get(scale)
    if unit is None:
        return None
    return f"{entry['name']} is in each coin's own {unit} units, so its order across coins is not a comparison of them."


def read_rows(body: Any, *, mode: str, rank: str) -> tuple[str, str | None, list[dict[str, Any]]]:
    """``(form, as_of, rows)`` from the route's body: ``latest``, ``summary`` or ``history`` rows, ranked."""
    if not isinstance(body, dict) or not isinstance(body.get("meta"), dict):
        raise _unreadable()
    if mode == "history" and isinstance(body.get("index"), list):
        values = body.get("values")
        index = body["index"]
        if not isinstance(values, dict) or any(
            not isinstance(v, list) or len(v) != len(index) for v in values.values()
        ):
            raise _unreadable()
        rows = [
            {
                "coin": coin,
                "last": _round(_number(series[-1])) if series else None,
                "values": [_round(_number(v)) for v in series],
            }
            for coin, series in values.items()
        ]
        return "history", (index[-1] if index else None), _ranked(rows, "last", rank)
    data = body.get("data")
    if not isinstance(data, list) or any(not isinstance(r, dict) or "coin" not in r for r in data):
        raise _unreadable()
    if mode == "history":
        fields = ("last", "mean", "min", "max")
        if any(f not in row for row in data for f in fields):
            raise _unreadable()
        rows = [{"coin": r["coin"], **{f: _round(_number(r[f])) for f in fields}} for r in data]
        as_of = max(
            (r["last_bar"] for r in data if isinstance(r.get("last_bar"), str)), default=None
        )
        return "summary", as_of, _ranked(rows, "last", rank)
    if any("value" not in row or "bar" not in row for row in data):
        raise _unreadable()
    bars = [r["bar"] for r in data if isinstance(r["bar"], str)]
    as_of = max(bars, default=None)
    rows = [
        {
            "coin": r["coin"],
            "value": _round(_number(r["value"])),
            # a coin whose newest closed bar is older than the answer's says its own
            **({"bar": r["bar"]} if r["bar"] != as_of else {}),
        }
        for r in data
    ]
    return "latest", as_of, _ranked(rows, "value", rank)


def bar_words(index: list[Any], timeframe: Any) -> dict[str, Any] | list[Any]:
    """The bars each coin's ``values`` are on: the first, the last and how many when they are evenly spaced (each value
    is then the next bar), else every one."""
    if len(index) < 2 or not isinstance(timeframe, str):
        return index
    try:
        at = [datetime.fromisoformat(str(b).replace("Z", "+00:00")) for b in index]
    except ValueError:
        return index
    step = _step(timeframe)
    if any(b - a != step for a, b in zip(at, at[1:], strict=False)):
        return index
    return {"first": index[0], "last": index[-1], "count": len(index), "every": timeframe}


def _summary(
    entry: dict[str, Any],
    meta: dict[str, Any],
    form: str,
    as_of: str | None,
    coins: int,
    shown: int,
    rank: str,
) -> str:
    from .live_monitor import _utc_words

    at = _utc_words(as_of) or as_of or "no closed bar"
    what = f"{entry['title']}{_settings_words(meta)} on {meta.get('tf')} bars"
    if form == "latest":
        head = f"{what}, at the close of {at}"
    else:
        window = meta.get("window") if isinstance(meta.get("window"), dict) else {}
        since = _utc_words(window.get("start")) or window.get("start") or "the first bar"
        head = f"{what}, from {since} to the close of {at}"
    if coins > 1:
        order = f"{rank} {'value' if form == 'latest' else 'last value'} first"
        head += (
            f": {shown} of {coins} coins, {order}" if shown < coins else f": {coins} coins, {order}"
        )
    if form == "summary":
        head += (
            ". The period is longer than one answer carries bar by bar, so each coin has its last, mean, lowest and "
            "highest value over it"
        )
    return head + "."


def _next(entry: dict[str, Any], args: dict, form: str, rows: list[dict[str, Any]]) -> dict | None:
    """One offered call."""
    from ._handoff import answer_next_call

    if form == "latest" and rows:
        coin = rows[0]["coin"]
        return answer_next_call(
            "keel_indicator_screen",
            {
                "slug": entry["slug"],
                "universe": coin,
                "timeframe": args.get("timeframe") or DEFAULT_TIMEFRAME,
                "mode": "history",
                **({"params": args["params"]} if args.get("params") else {}),
            },
            f"{coin}'s last {HISTORY_BARS} bars of it.",
        )
    return answer_next_call(
        "keel_components_get",
        {"name": entry["name"]},
        f"{entry['name']} as a building block of a strategy, for testing a rule on it. A read.",
    )


def _service_refusal(err: KeelError, entry: dict[str, Any], args: dict) -> KeelError:
    """The service's refusal with its own fix as the next step (RFC 9457 ``fix`` and ``param``), and for a setting out
    of its range the same call at the nearest value the range allows (agentic-finance F10: every rig pass asked a
    Bollinger width for period 1 and got a sentence with no call)."""
    detail = err.detail if isinstance(getattr(err, "detail", None), dict) else {}
    fix = detail.get("fix")
    if isinstance(fix, str) and fix:
        err.suggestion = f"{fix[:1].upper()}{fix[1:].rstrip('.')}."
    call = _in_range_call(detail.get("param"), entry, args)
    if call is not None and err.error_code == "arg_out_of_range":
        err.next_call = call
    return err


def _in_range_call(param: Any, entry: dict[str, Any], args: dict) -> dict[str, Any] | None:
    """The refused call with ``param`` at the bound of its range nearest the value given, else ``None``."""
    from ._handoff import answer_next_call

    given = args.get("params") if isinstance(args.get("params"), dict) else {}
    value = given.get(param) if isinstance(param, str) else None
    spec = next((a for a in entry["args"] if a["name"] == param), None)
    low, high = (spec or {}).get("min"), (spec or {}).get("max")
    if (
        low is None
        or high is None
        or isinstance(value, bool)
        or not isinstance(value, (int, float))
    ):
        return None
    if low <= value <= high:
        return None
    bound = low if value < low else high
    return answer_next_call(
        "keel_indicator_screen",
        {**args, "params": {**given, param: bound}},
        f"The nearest {param} it takes: {bound}, where {value} was asked for.",
    )


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    entry = find_indicator(args.get("slug"))
    mode = args.get("mode") or "latest"
    rank = args.get("rank") or "highest"
    query = build_query(args, entry, datetime.now(timezone.utc))
    funding = funding_given("keel_indicator_screen", args, ctx)
    dry_run = asked_dry_run("keel_indicator_screen", args, ctx, capability=INDICATORS_CAPABILITY)
    path = f"/v1/indicators/{seg(entry['slug'])}"
    client = ctx.get_client()
    try:
        body = client.get(path, **funding, **query, **({"dry_run": "true"} if dry_run else {}))
    except EntitlementError as err:
        from ._handoff import maybe_quota_handoff

        handoff = maybe_quota_handoff(
            err,
            blocked_action="indicator_screen",
            retry_call={"tool": "keel_indicator_screen", "args": dict(args)},
        )
        if handoff is not None:
            raise handoff from err
        raise
    except KeelError as err:
        raise _service_refusal(err, entry, args) from None
    if dry_run:
        return OutcomeResult(
            extra=dry_run_answer("keel_indicator_screen", body, args, unit=PLAN_UNIT)
        )

    form, as_of, rows = read_rows(body, mode=mode, rank=rank)
    meta = body["meta"]
    coins = len(rows)
    top = args.get("top")
    shown = rows[:top] if top else rows
    extra: dict[str, Any] = {
        "indicator": entry["slug"],
        "summary": _summary(entry, meta, form, as_of, coins, len(shown), rank),
        "as_of": as_of,
    }
    call = _next(entry, args, form, shown)
    if call is not None:
        extra["next_call"] = call
    notes = [scale_words(entry, meta, coins)]
    if any(r["value" if form == "latest" else "last"] is None for r in shown):
        when = entry["null_when"] or "the coin has too few bars yet"
        notes.append(f"An empty value means {when}.")
    if meta.get("provisional"):
        notes.append("The newest bars are provisional and can still be corrected.")
    said = [n for n in notes if n]
    if said:
        extra["notes"] = said
    if form == "history":
        extra["bars"] = bar_words(body["index"], meta.get("tf"))
    extra["rows"] = shown
    extra["cells"] = meta.get("cells")
    billing = body.get("billing")
    if off_listed() and isinstance(billing, dict):
        extra["billing"] = billing
    return OutcomeResult(extra=extra)


INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["slug", "universe"],
    "properties": {
        "slug": {
            "type": "string",
            "x-cli-positional": True,
            "description": (
                "The indicator: rsi, macd, atr, adx, sma, ewma, bollinger-bands, stochastic, supertrend, vwap, … An "
                "unknown name is answered with the whole list."
            ),
        },
        "universe": {
            "type": "string",
            "description": 'The coins: "BTC", "BTC,ETH,SOL", "top:50" by volume, "all" or "stocks". Up to 200.',
        },
        "timeframe": {
            "type": "string",
            "enum": ["15m", "30m", "1h", "2h", "3h", "4h", "6h", "8h", "12h", "1d"],
            "default": DEFAULT_TIMEFRAME,
            "description": "The bar the indicator is computed on.",
        },
        "mode": {
            "type": "string",
            "enum": list(MODES),
            "default": "latest",
            "description": "latest: the value at the last closed bar. history: every bar from `start`.",
        },
        "params": {
            "type": "object",
            "description": 'The indicator\'s settings, such as {"period": 21}. Omitted: its defaults.',
        },
        "start": {
            "type": "string",
            "description": f"history: the first bar, a UTC date or time. Omitted: {HISTORY_BARS} bars back.",
        },
        "end": {
            "type": "string",
            "description": "history: where to stop, not included. Omitted: the last closed bar.",
        },
        "rank": {
            "type": "string",
            "enum": list(RANKS),
            "default": "highest",
            "description": "Which coins come first, by the newest value.",
        },
        "top": {
            "type": "integer",
            "minimum": 1,
            "maximum": 200,
            "description": "How many ranked coins to return. Every coin in `universe` is still read.",
        },
        "dry_run": {
            "type": "boolean",
            "description": "true: how many values it would use, with nothing read or used.",
        },
        "funding": FUNDING_INPUT,
    },
}

#: The hosted copy (ASQ-7 to ASQ-15), one text for every host (ASQ-18). Sources: what it reads and its bounds, the
#: Indicators API's catalog and lane Q's route; the siblings, their own descriptions.
LISTED_DESCRIPTION = (
    "Reads one technical indicator (RSI, MACD, ATR and about 40 more) on up to 200 Hyperliquid "
    "markets. Use this when the person asks what an indicator reads now or read over a "
    'period: `mode="latest"` ranks the coins at the last closed bar, `mode="history"` returns each bar. Not for '
    "funding, open interest, returns or several measures together (`keel_screener_run`), nor for testing a rule on it "
    "(`keel_backtest_run`). Uses the plan's indicator values, one a coin a bar; `dry_run=true` counts them."
)

DESCRIPTION = LISTED_DESCRIPTION

LISTED_INPUT_SCHEMA = listed_schema("keel_indicator_screen", INPUT_SCHEMA)

# grounded-in: keel-api GET /v1/indicators/{slug} (lane Q); services/indicator-api screen.py (the query) and formats.py
# (the body); spec 04 §A.
TOOL = register(
    OutcomeTool(
        name="keel_indicator_screen",
        cli_path=("indicator", "screen"),
        toolset="read-only",
        description=DESCRIPTION,
        listed_description=LISTED_DESCRIPTION,
        input_schema=INPUT_SCHEMA,
        listed_input_schema=LISTED_INPUT_SCHEMA,
        annotations={
            "title": "Read an Indicator",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        handler=_handler,
        required_action="data.indicator.read",
        level1=Level1(INDICATORS_CAPABILITY),
    )
)
