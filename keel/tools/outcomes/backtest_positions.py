"""`keel_backtest_positions` — a completed run's positions, bounded (Q-1893).

Each item is ONE position, from entry to exit. Founder rename 2026-09-23:
the tool shipped as `keel_backtest_round_trips`; "round trips" did not read
to users, so the tool, its title and its envelope say "positions"
(`positions`, `position_count`, `listed_positions`). The keel-api route and
its block keep their internal names (`trips`, `round_trips`,
`listed_round_trips`); :func:`_positions_vocab` and :data:`_ENVELOPE_KEYS`
are the one place that maps them. `position_count` is the run's own
position count (keel-api `run_positions`, trade-metrics spec 01 §4.3):
null on a run that did not record one, with `position_count_note` saying
so. It includes positions still open at the window end; this tool lists
closed positions only, so the listed count can be lower. The run's era
stamp is never relayed (spec 01 §6.3).

Founder decision 2026-09-23: agents need a trade-level read to explain WHY
two runs differ (the same MACD strategy closed at 12:00 vs 00:00 UTC:
−7.1% vs +44.6% over the same 29 round trips), "but suggest calling it per
coin or for a subset time period … some have thousands of trades, we don't
want the result to return all".

So the default call is a SUMMARY (counts, win rate, P&L by asset, the best
and worst positions) and says how to narrow; an `asset` and/or `start`/`end`
scope returns one PAGE of positions (default 25, max 100) with a cursor.

**One keel-api call per read.** `GET /v1/backtests/{id}/trades`
(keel-api `utils/backtest_trades.py`, the
ONE computation owner) reads the stored `results.json` once and returns the
bounded block; this module copies it and adds the run's signed carry, read
through `_backtest_view._carry` (the one reading of the worker's funding
sign). `compare_to` is the only two-call path: the same scoped read on a
second run, aligned here by nearest entry time.

The MCP name says "positions", not "trades": `trade` is a forbidden stem
in listed-profile tool names (tests/test_policy_scan.py). The CLI verb is
`keel backtest positions`; `keel backtest trades` (the verb this shipped
under) stays as an alias — the CLI is not the listed surface.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from keel.api_path import seg
from keel.errors import KeelError, NotFoundError, ValidationError

from . import register
from ._base import OutcomeResult, OutcomeTool, ToolContext
from ._surface_hints import tool_ref
from .open_in_app import app_url_for


DEFAULT_LIMIT = 25
MAX_LIMIT = 100
#: `compare_to` pairs a position with the other run's nearest same-side entry
#: within this many hours (a bar-offset change moves entries by hours, not
#: days; a pairing wider than this is two different decisions).
PAIR_WINDOW_HOURS = 72.0

_BASIS = (
    "Positions are built from the run's stored closed trades: P&L is price moves "
    "net of fees, realized exits only. Carry is not recorded per position — "
    "`carry` is the run total. A position still open at the window end is not "
    "listed, so `position_count` can be above the number listed."
)

#: Beside a null `position_count` (an Era A run, spec 01 §6.2).
_NOT_RECORDED = "Positions are not recorded for this run."


def _narrow_hint(env: dict) -> str:
    assets = [r.get("asset") for r in env.get("by_asset") or [] if isinstance(r, dict)]
    example = assets[0] if assets else "BTC"
    return (
        f"Per-asset positions: asset='{example}'. A window: start/end "
        "(YYYY-MM-DD, on entry time). Pages hold up to 100 rows; `cursor` "
        "continues one. compare_to=<backtest_id> with an asset lines two runs' "
        "positions up by entry time."
    )


def _parse(ts: Any) -> datetime | None:
    if not isinstance(ts, str):
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _fetch(client, backtest_id: str, params: dict) -> dict:
    try:
        return client.get(f"/v1/backtests/{seg(backtest_id)}/trades", **params)
    except NotFoundError:
        raise NotFoundError(
            f"Backtest {backtest_id} not found.",
            suggestion=(
                f"Verify the backtest_id — it is the id {tool_ref('keel_backtest_run')} returned."
            ),
        )


def _carry(block: dict) -> Any:
    from ._backtest_view import _carry as carry_of

    return carry_of(
        {"funding": block.get("funding"), "funding_included": block.get("funding_included")}
    )


#: keel-api block key → this tool's envelope key (the one vocabulary map).
_ENVELOPE_KEYS = {
    "trips": "positions",
    "run_positions": "position_count",
    "listed_round_trips": "listed_positions",
}


def _positions_vocab(value: Any) -> Any:
    """A summary / by-asset row with its `round_trips` count named `positions`."""
    if isinstance(value, list):
        return [_positions_vocab(v) for v in value]
    if isinstance(value, dict) and "round_trips" in value:
        return {("positions" if k == "round_trips" else k): v for k, v in value.items()}
    return value


def _positions_vocab_measures(measures: dict) -> dict:
    """The trades read's ``measures`` block in this tool's words: ``round_trips`` is ``positions``."""
    out = {}
    for key, value in measures.items():
        name = _ENVELOPE_KEYS.get(key, key)
        out[name] = _positions_vocab(value) if key != "run" else value
    return out


def _slim(trip: dict) -> dict:
    return {
        k: trip.get(k)
        for k in ("side", "entry_time", "exit_time", "entry_price", "exit_price", "pnl")
    } | {"return_pct": trip.get("return_pct")}


def pair_positions(a: list[dict], b: list[dict], *, window_hours: float = PAIR_WINDOW_HOURS):
    """Greedy nearest-entry pairing of two runs' positions for ONE asset.

    Each position pairs at most once, same side only, within ``window_hours``.
    Returns ``(pairs, only_a, only_b)``; a pair carries both positions, the
    entry gap in hours and ``pnl_diff = b.pnl - a.pnl``.
    """
    candidates = []
    for i, ta in enumerate(a):
        ea = _parse(ta.get("entry_time"))
        if ea is None:
            continue
        for j, tb in enumerate(b):
            eb = _parse(tb.get("entry_time"))
            if eb is None or tb.get("side") != ta.get("side"):
                continue
            gap = (eb - ea).total_seconds() / 3600.0
            if abs(gap) <= window_hours:
                candidates.append((abs(gap), i, j, gap))
    candidates.sort()
    used_a: set[int] = set()
    used_b: set[int] = set()
    pairs = []
    for _, i, j, gap in candidates:
        if i in used_a or j in used_b:
            continue
        used_a.add(i)
        used_b.add(j)
        pa, pb = a[i].get("pnl") or 0.0, b[j].get("pnl") or 0.0
        pairs.append(
            {
                "a": _slim(a[i]),
                "b": _slim(b[j]),
                "entry_gap_hours": round(gap, 2),
                "pnl_diff": round(pb - pa, 2),
            }
        )
    only_a = [_slim(t) for k, t in enumerate(a) if k not in used_a]
    only_b = [_slim(t) for k, t in enumerate(b) if k not in used_b]
    return pairs, only_a, only_b


def _compare(client, backtest_id: str, other_id: str, params: dict, limit: int) -> dict:
    """Both runs' scoped positions (one page of up to 100 each), aligned."""
    scoped = {**params, "limit": MAX_LIMIT, "sort": "time"}
    scoped.pop("cursor", None)
    blk_a = _fetch(client, backtest_id, scoped)
    blk_b = _fetch(client, other_id, scoped)
    trips_a, trips_b = blk_a.get("trips") or [], blk_b.get("trips") or []
    pairs, only_a, only_b = pair_positions(trips_a, trips_b)
    pairs.sort(key=lambda p: (-abs(p["pnl_diff"]), p["a"]["entry_time"] or ""))
    net_a = (blk_a.get("summary") or {}).get("net_pnl")
    net_b = (blk_b.get("summary") or {}).get("net_pnl")
    out: dict[str, Any] = {
        "compare_to": other_id,
        "a": {"backtest_id": backtest_id, "summary": _positions_vocab(blk_a.get("summary"))},
        "b": {"backtest_id": other_id, "summary": _positions_vocab(blk_b.get("summary"))},
        "net_pnl_diff": (
            round(net_b - net_a, 2)
            if isinstance(net_a, (int, float)) and isinstance(net_b, (int, float))
            else None
        ),
        "pairs": pairs[:limit],
        "pairs_total": len(pairs),
        "only_in_a": only_a[:limit],
        "only_in_b": only_b[:limit],
        "pairing": (
            f"Nearest same-side entry within {PAIR_WINDOW_HOURS:g} hours; pnl_diff is "
            "b minus a; pairs ordered by the largest difference first."
        ),
    }
    if blk_a.get("cursor") or blk_b.get("cursor"):
        out["truncated"] = (
            "More than 100 positions in scope on at least one run: the first 100 "
            "by entry time are compared. A narrower start/end covers the rest."
        )
    return out


# ── Level 1 (tool spec T5, X14; lanes B-5 and B-4) ─────────────────────────────────────────────────────────────


def _prior_day(day: str) -> str | None:
    from datetime import date, timedelta

    try:
        return (date.fromisoformat(day[:10]) - timedelta(days=1)).isoformat()
    except ValueError:
        return None


def window_line(start: str | None, end: str | None, *, held: bool = False) -> str | None:
    """3C-33: the window this read applied, in words. This tool's ``end`` is exclusive (entry time) where
    ``keel_backtest_summarize``'s is inclusive (W36, W23); neither meaning changes, each answer says its own.

    ``held`` (3D-34, c 03 W38; level 1's ``held_during``): the read lists every position held at any time in the
    window, not the ones entered in it, so the line says "held at any time" (it said "entered", under a line saying
    "held at any time")."""
    if not start and not end:
        return None
    last = _prior_day(end) if end else None
    what = "Positions held at any time" if held else "Positions entered"
    if start and end:
        line = f"{what} from {start[:10]} up to {end[:10]}, not including {end[:10]}"
    elif end:
        line = f"{what} before {end[:10]}, not including {end[:10]}"
    else:
        return f"{what} from {start[:10]} (included) to the run's end."
    return line + (f" (the last day included is {last})." if last else ".")


#: The paired figures keel-api's ``run_not_recorded`` names, in the words this tool's lines use.
_NOT_RECORDED_NAMES: dict[str, str] = {
    "trades": "trades",
    "win_rate": "trade win rate",
    "positions": "positions",
    "position_win_rate": "position win rate",
}


def _not_recorded_clause(not_recorded: Any) -> str | None:
    """``the run's positions and position win rate are not recorded for this run: runs of its era recorded trades
    only, not positions`` (F36, 3C-7): the figures the ``measures`` ask leaves absent, with keel-api's words for why,
    grouped by those words. None when the run recorded all four."""
    if not isinstance(not_recorded, dict):
        return None
    groups: dict[str, list[str]] = {}
    for field, name in _NOT_RECORDED_NAMES.items():
        words = not_recorded.get(field)
        if isinstance(words, str) and words.strip():
            groups.setdefault(words.strip(), []).append(name)
    clauses = []
    for words, names in groups.items():
        listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
        verb = "is" if len(names) == 1 else "are"
        clauses.append(f"the run's {listed} {verb} {words}")
    return "; ".join(clauses) or None


def _counts_line(extra: dict, measures: Any, not_recorded: Any = None) -> str | None:
    """Each count beside the rate of its own population, with its measure (Q-9650, X14).

    From the served counts only: the run's positions (``count.engine.positions``, closed plus still open at the
    end), those still open at the end (``count.engine.open_at_end``) and the positions this read lists, each with a
    closing row (``count.read.positions``). Nothing is subtracted from anything. A figure the run did not record is
    said as not recorded, in keel-api's words (``run_not_recorded``, F36), never left out in silence."""
    run = (
        measures.get("run")
        if isinstance(measures, dict) and isinstance(measures.get("run"), dict)
        else {}
    )

    def stated(key: str) -> tuple[Any, Any]:
        row = run.get(key)
        return (row.get("value"), row.get("measure")) if isinstance(row, dict) else (None, None)

    parts = []
    listed = extra.get("listed_positions")
    summary = extra.get("summary") if isinstance(extra.get("summary"), dict) else {}
    # RW-12 (round 3b item 8): under a scope (a window, a coin), the summary's count is the population the rows
    # and the rate belong to; the service's `listed_round_trips` can count the whole run. The line takes the
    # scope's count and says what the field counts, so "80 listed" never sits above 8 rows.
    in_scope = summary.get("positions")
    scoped = isinstance(extra.get("scope"), dict) and isinstance(in_scope, int)
    count = in_scope if scoped else listed
    if count is not None:
        rate = summary.get("win_rate_pct")
        where = " in this scope" if scoped else ""
        clause = f"{count} listed{where}, each with a closing row (count.read.positions)"
        if rate is not None:
            clause += f", {rate}% of them with a profit after fees (win_rate.read.positions)"
        if scoped and listed is not None and listed != in_scope:
            clause += f" (`listed_positions` {listed} counts the whole run, not this scope)"
        parts.append(clause)
    positions, positions_id = stated("positions")
    open_end, open_id = stated("open_at_end")
    rate, rate_id = stated("position_win_rate")
    if positions is not None:
        clause = f"the run's {positions} positions ({positions_id or 'not stated'})"
        if open_end is not None:
            clause += f", {open_end} still open at the end ({open_id or 'not stated'})"
        if rate is not None:
            clause += f", {rate}% of the closed ones with a profit ({rate_id or 'not stated'})"
        parts.append(clause)
    trades, trades_id = stated("trades")
    trade_rate, trade_rate_id = stated("win_rate")
    if trades is not None and trade_rate is not None:
        parts.append(
            f"the run's {trades} trades ({trades_id or 'not stated'}), {trade_rate}% of the closed ones with a "
            f"profit ({trade_rate_id or 'not stated'}): the card's win rate"
        )
    unrecorded = _not_recorded_clause(not_recorded)
    if unrecorded:
        parts.append(unrecorded)
    if not parts:
        return None
    line = "; ".join(parts) + "."
    return line[0].upper() + line[1:]


def _measure_ids(node: Any) -> list[str]:
    """Every measure id a served ``measures`` block names, in order: its string values and each row's
    ``measure``."""
    found: list[str] = []

    def walk(value: Any) -> None:
        if isinstance(value, str):
            if value.count(".") >= 2 and value not in found:
                found.append(value)
        elif isinstance(value, dict):
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(node)
    return found


def _level1_additions(
    extra: dict, client: Any, backtest_id: str, args: dict, start: str | None, end: str | None
) -> None:
    """Holdings as of a day and orders by coin at a capital (``GET /holdings``, ``GET /orders``), asked by the
    caller, so a refusal is the result. Lane D1's guard has refused either input where ``series`` is not listed."""
    from ._backtest_view import run_read

    capital = args.get("capital")
    if args.get("as_of"):
        extra["holdings"] = run_read(
            client, backtest_id, "holdings", strict=True, as_of=args["as_of"], capital=capital
        )
    if args.get("orders"):
        # This tool's `end` is exclusive (entry time); the orders read takes days inclusive.
        extra["orders"] = run_read(
            client,
            backtest_id,
            "orders",
            strict=True,
            capital=capital,
            start=start[:10] if start else None,
            end=_prior_day(end) if end else None,
        )


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    backtest_id = (args.get("backtest_id") or "").strip()
    if not backtest_id:
        raise ValidationError(
            "`keel_backtest_positions` needs a `backtest_id`.",
            suggestion="Pass the backtest_id that `keel_backtest_run` returned.",
        )
    asset = (args.get("asset") or "").strip() or None
    start = (args.get("start") or "").strip() or None
    end = (args.get("end") or "").strip() or None
    cursor = (args.get("cursor") or "").strip() or None
    compare_to = (args.get("compare_to") or "").strip() or None
    sort = args.get("sort") or "pnl"
    if sort not in ("pnl", "time"):
        raise ValidationError("`sort` is 'pnl' or 'time'.")
    try:
        limit = int(args.get("limit") or DEFAULT_LIMIT)
    except (TypeError, ValueError):
        raise ValidationError("`limit` is a whole number from 1 to 100.")
    if compare_to and not asset:
        raise ValidationError(
            "`compare_to` lines two runs up for ONE asset, so it needs `asset`.",
            suggestion=(
                "Call without compare_to first: the summary's by_asset table names "
                "the assets that moved each run."
            ),
        )

    params: dict[str, Any] = {"limit": limit, "sort": sort}
    for key, value in (("asset", asset), ("start", start), ("end", end), ("cursor", cursor)):
        if value is not None:
            params[key] = value
    # Level 1: `held_during` is sent only when given (lane D1's guard refused it where `measures` is not listed);
    # the measure ids are asked whenever the service lists `measures`, and served only when it applied them.
    from ._backtest_view import MEASURES_CAPABILITY, level1_on_for

    if args.get("capital") is not None and not (args.get("as_of") or args.get("orders")):
        raise ValidationError(
            "`capital` scales `as_of` holdings or `orders`; neither was asked.",
            suggestion="Add `orders=true`, or `as_of` with a day.",
        )
    held_during = bool(args.get("held_during"))
    if held_during:
        if not (start or end):
            raise ValidationError(
                "`held_during` widens a `start`/`end` window to every position held in it; no window was given."
            )
        params["held_during"] = "true"
    asked_measures = level1_on_for(MEASURES_CAPABILITY)
    if asked_measures:
        params["measures"] = "true"

    client = ctx.get_client()
    hero_url = app_url_for("backtest", backtest_id, ctx, query={"tab": "trades"})

    if compare_to:
        extra = _compare(client, backtest_id, compare_to, params, limit)
        extra["backtest_id"] = backtest_id
        extra["scope"] = {"asset": asset, "start": start, "end": end}
        extra["basis"] = _BASIS
        window = window_line(start, end)
        if window:
            extra["window_line"] = window
        return OutcomeResult(run_id=backtest_id, hero_url=hero_url, share_url=None, extra=extra)

    block = _fetch(client, backtest_id, params)
    if not isinstance(block, dict):
        raise KeelError(f"Unexpected positions response for {backtest_id}.")
    if held_during:
        from ._base import require_applied

        # The echo (handoffs/B-4.md §3): a window widened to held positions says `scope.window_on == "held"`.
        scope = block.get("scope") if isinstance(block.get("scope"), dict) else {}
        echo = {"held_during": True} if scope.get("window_on") == "held" else {}
        require_applied("keel_backtest_positions", {"held_during": True}, echo)

    extra: dict[str, Any] = {"backtest_id": backtest_id}
    for key in (
        "scope",
        "summary",
        "by_asset",
        "more_assets",
        "best",
        "worst",
        "sort",
        "trips",
        "cursor",
        "assets_available",
        "listed_round_trips",
    ):
        if key in block:
            extra[_ENVELOPE_KEYS.get(key, key)] = _positions_vocab(block[key])
    # The run's own position count (keel-api `run_positions`, spec 01 §4.3),
    # null when the run did not record one — said, never guessed.
    extra["position_count"] = block.get("run_positions")
    if extra["position_count"] is None:
        extra["position_count_note"] = _NOT_RECORDED
    extra["carry"] = _carry(block)
    extra["basis"] = _BASIS
    if asked_measures and isinstance(block.get("measures"), dict):
        # Served only when the service applied it; a block that is absent was not served (an older service).
        extra["measures"] = _positions_vocab_measures(block["measures"])
        # F36 (3C-7): the ask leaves a figure the run did not record ABSENT; keel-api's `run_not_recorded` says why,
        # by the run's era, and it rides beside the measures so an absent row never reads as one nobody computed.
        not_recorded = block.get("run_not_recorded")
        if isinstance(not_recorded, dict) and not_recorded:
            extra["measures"]["not_recorded"] = dict(not_recorded)
        counts = _counts_line(extra, block["measures"], not_recorded)
        if counts:
            extra["counts_line"] = counts
            # Round 3b item 34 (L2-14): where two win rates (or two counts) of one family meet, each one's
            # definition, as the service serves it.
            from ._backtest_view import measure_lines

            said = measure_lines(client, _measure_ids(block["measures"]))
            if said:
                extra["measure_lines"] = said
    if held_during:
        extra["held_during"] = (
            "Every position held at any time in the window is listed whole, with its whole realised P&L."
        )
    _level1_additions(extra, client, backtest_id, args, start, end)
    window = window_line(start, end, held=held_during)
    if window:
        extra["window_line"] = window
    if block.get("scope") is None:
        extra["narrow"] = _narrow_hint(block)
        # L2-23 (T16; J06, all three tiers): positions read for "what does price do after my entries" hold a question
        # the entries study answers; a summary of a run that held positions offers its plan call (level 1, where
        # Research is served; the one run read it needs is made only then).
        held = extra.get("position_count") or (block.get("summary") or {}).get("round_trips")
        summary_read = not (
            asset or start or end or cursor or args.get("as_of") or args.get("orders")
        )
        if summary_read and isinstance(held, int) and held > 0:
            from ._backtest_view import add_more, entries_more

            add_more(extra, entries_more(client, backtest_id))
    elif block.get("cursor"):
        extra["narrow"] = "More positions in scope: pass `cursor` for the next page."
    return OutcomeResult(run_id=backtest_id, hero_url=hero_url, share_url=None, extra=extra)


_LEVEL1_BACKTEST_POSITIONS = (
    "Reads the positions of one finished backtest, entry to exit, which drove its result; not for its totals "
    "by source or by month (`keel_backtest_summarize`). Use this when the person asks what it held and when, "
    "which coins made or lost the most, or what price did around its entries. Default: a summary (count, win "
    "rate, P&L by asset, five best, five worst). `asset` and/or `start`/`end`: one page of positions (entry "
    "and exit time and price, side, entry value, net P&L, fees) and a `cursor`; `held_during` lists every "
    "position held in the window. `as_of`: what it held at a day's last bar. `orders`: its orders by coin, at "
    "`capital`. `compare_to` pairs two runs' positions for one asset."
)

BACKTEST_POSITIONS = register(
    OutcomeTool(
        name="keel_backtest_positions",
        required_action="backtest.read",
        cli_path=("backtest", "positions"),
        toolset="backtest",
        # grounded-in: keel-api utils/backtest_trades.py (the grouping of
        # stored exit legs into positions, the summary/page bound) and the
        # founder decision quoted in the module docstring (Q-1893).
        description=(
            "The positions of ONE completed backtest, entry to exit — what drove "
            "its result. Default: a summary (count, win rate, P&L by asset, five "
            "best, five worst). `asset` and/or `start`/`end`: one page of "
            "positions (entry/exit time and price, side, entry value, net P&L, "
            "fees) and a `cursor`. `compare_to` pairs two runs' positions for one "
            "asset."
        ),
        # Level 1, every host (agent-surface-quality spec 01 §3, lane K2): what it does and what it is not for in the
        # first line, then when to use it, then its modes, each fact of the earlier level 1 copy kept. Sources: the
        # backtest-and-analyze skill ("`keel_backtest_positions` lists each position from entry to exit. Say whether
        # one coin or one month carries the result") and L2-23 (J06: "what does price do after my entries").
        level1_description=_LEVEL1_BACKTEST_POSITIONS,
        listed_level1_description=_LEVEL1_BACKTEST_POSITIONS,
        input_schema={
            "type": "object",
            "required": ["backtest_id"],
            "properties": {
                "backtest_id": {
                    "type": "string",
                    "x-cli-positional": True,
                    "description": "A completed run's id: the `run_id` that `keel_backtest_run` returns.",
                },
                "asset": {
                    "type": "string",
                    "description": "One asset's positions (e.g. 'BTC').",
                },
                "start": {
                    "type": "string",
                    "description": "Window start on entry time, YYYY-MM-DD (inclusive).",
                },
                "end": {
                    "type": "string",
                    "description": "Window end on entry time, YYYY-MM-DD (exclusive).",
                },
                "limit": {
                    "type": "integer",
                    "default": DEFAULT_LIMIT,
                    "minimum": 1,
                    "maximum": MAX_LIMIT,
                    "description": "Maximum rows per page within a scope (1-100).",
                },
                "cursor": {
                    "type": "string",
                    "description": "The `cursor` from a previous page.",
                },
                "sort": {
                    "type": "string",
                    "enum": ["pnl", "time"],
                    "default": "pnl",
                    "description": (
                        "Row order within a scope: `pnl` = largest absolute P&L "
                        "first, `time` = entry time."
                    ),
                },
                "compare_to": {
                    "type": "string",
                    "description": (
                        "A second backtest_id; with `asset`, pairs the two runs' "
                        "positions by nearest entry time."
                    ),
                },
                # Level 1 (tool spec T5): published and sent only while the service lists the capability.
                "held_during": {
                    "type": "boolean",
                    "description": (
                        "With `start`/`end`: every position held at any time in the window, listed whole, not "
                        "only those entered in it."
                    ),
                    "x-level1": "measures",
                },
                "as_of": {
                    "type": "string",
                    "format": "date",
                    "description": (
                        "A day (YYYY-MM-DD): what the run held at that day's last bar, by coin: side, size in "
                        "coins, weight and value, at `capital`. The run's last day reads its last bar."
                    ),
                    "x-level1": "series",
                },
                "orders": {
                    "type": "boolean",
                    "description": (
                        "The run's orders by coin over `start`/`end`, at `capital`: their count, usual size, "
                        "value and fees, and how many fall under the venue's order minimum at that capital."
                    ),
                    "x-level1": "series",
                },
                "capital": {
                    "type": "number",
                    "exclusiveMinimum": 0,
                    "description": (
                        "With `as_of` or `orders`: the starting capital to scale to, in USD. Omitted: the run's own."
                    ),
                    "x-level1": "series",
                },
            },
        },
        annotations={
            "title": "Read a Backtest's Positions",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        handler=_handler,
    )
)
