"""`keel_series` — the daily series of up to eight backtests, or their totals over a stretch (tool spec T6, T19).

Level 1, local only (QD-85): the CLI and the local server carry it; on the hosted connector the same reads ride on
``keel_backtest_summarize`` (its ``series`` input) and ``keel_backtest_compare`` (the lined-up pair).

Each run is one ``GET /v1/backtests/{id}/series`` or ``/totals`` (lane B-5, handoffs/B-5.md §2.4 and §2.5), behind
the capability ``series``. Every number is the service's, relayed: the daily return, equity, exposure and P&L by
source (price, carry, cost); turnover in one unit (``turnover.engine.traded.day``); realised volatility under its
measure; the warm-up days marked; and, for totals, the parts by coin, source and side that sum to the whole with any
remainder named. Where an older run kept less, the read says what (``not_kept``) and names the restoring call
(``restore``); this tool never fills a gap.

Results only today: a book's or a portfolio's daily series has no read on this service yet, so a reference that is
not a backtest (``btr_…``) is refused by name before anything is read.

A daily answer is paged by size (round L2, L2-56; W31: five runs over 246 days answered 404,507 characters and the
host cut it whole): see :func:`_paged`.
"""

from __future__ import annotations

import json
import re
from typing import Any

from keel.errors import ValidationError

from . import register
from ._base import Level1, OutcomeResult, OutcomeTool, ToolContext


MAX_RUNS = 8
_RUN_REF = re.compile(r"^btr_[0-9a-zA-Z]+$")
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")

#: The most characters one answer is, as the local server sends it (``json.dumps`` of the envelope). The host's cut
#: is in TOKENS (Claude Code: 25,000), and this dense JSON runs about 2.5 characters a token: wave 2 lost both
#: whole-window reads at 63,755 characters (W31 `04`, `05`), while a 25,400-character page arrived whole (`06`). 30,000
#: is about half the cut, the margin a denser page or another host needs (FR1 lane P, W31). A day's row of one run is
#: about 315 characters, so five runs hold about 15 days a page and one run about 80.
PAGE_BOUND = 30_000


def _ids(args: dict) -> list[str]:
    ids = [str(i).strip() for i in (args.get("ids") or []) if str(i).strip()]
    if not 1 <= len(ids) <= MAX_RUNS or len(set(ids)) != len(ids):
        raise ValidationError(f"`ids` names 1 to {MAX_RUNS} different backtests (got {len(ids)}).")
    others = [i for i in ids if not _RUN_REF.match(i)]
    if others:
        raise ValidationError(
            f"keel_series reads backtests (btr_…); {', '.join(others)} is not one. A book's or a portfolio's "
            "daily series has no read on this Keel service yet; nothing was read."
        )
    for key in ("start", "end"):
        value = args.get(key)
        if value not in (None, "") and not (isinstance(value, str) and _DAY.match(value)):
            raise ValidationError(f"`{key}` is a day, YYYY-MM-DD (got {value!r}).")
    return ids


def _next_call(ids: list[str], args: dict, answers: list[dict]) -> str | None:
    """The call that reads the next stretch, when any run has more days than one read serves.

    F133 (open list L1-33; Q-10236): a weights block's own bound (92 days a read) names its next day too, never only
    the days' 4,000, so weights past day 92 are one named read away; and the call keeps the asked ``include``, as the
    pager's own reads (:func:`_read_call`) do, so the next stretch reads the same columns."""
    starts = []
    for answer in answers:
        if not isinstance(answer, dict):
            continue
        if answer.get("next_start"):
            starts.append(answer["next_start"])
        weights = answer.get("weights")
        if isinstance(weights, dict) and weights.get("next_start"):
            starts.append(weights["next_start"])
    if not starts:
        return None
    if (args.get("read") or "daily") == "daily":
        return _read_call(ids, min(starts), args)
    return f"keel_series ids={ids} read={args.get('read')} start={min(starts)}" + (
        f" end={args['end']}" if args.get("end") else ""
    )


def _first_days(answer: dict, args: dict) -> str:
    """The run's first day after warm-up and, when this read starts at the run's first day, its first day held.

    RW-11 (round 3b item 8): ``warmup.traded_from`` is the first day after warm-up, not the first position (a
    strategy may hold nothing for months after it); this line said "first position bar" of it. The first day
    held is read off the served rows (the first whose exposure is not 0), never computed from anything else."""
    from ._backtest_view import covered_day_of

    warmup = answer.get("warmup") if isinstance(answer.get("warmup"), dict) else {}
    traded_from = covered_day_of(warmup.get("traded_from")) or warmup.get("traded_from")
    words = f"trading from {traded_from} (the first day after warm-up)"
    # F133 (Q-10236): a read whose start is on or before the first day after warm-up covers every day a position
    # could open on, so its first day held is read as well; one that starts later cannot say it.
    start = args.get("start")
    if start and not (isinstance(traded_from, str) and str(start) <= traded_from):
        return words
    held = next(
        (
            row.get("day")
            for row in answer.get("days") or []
            if isinstance(row, dict)
            and isinstance(row.get("exposure"), (int, float))
            and row["exposure"] != 0
        ),
        None,
    )
    if held is not None:
        words += f"; first day held {held}"
    elif not answer.get("next_start") and any(
        isinstance(row, dict) and isinstance(row.get("exposure"), (int, float))
        for row in answer.get("days") or []
    ):
        words += "; no day held"
    return words


def _run_line(run_id: str, answer: dict, args: dict) -> str:
    """One run's summary line over its whole read."""
    vol = answer.get("volatility") if isinstance(answer.get("volatility"), dict) else {}
    vol_words = (
        f"volatility {vol['value']:.2f} a year ({vol.get('measure')}, {vol.get('days')} days)"
        if isinstance(vol.get("value"), (int, float))
        else f"volatility withheld ({vol.get('withheld', 'not served')})"
    )
    return (
        f"{run_id}: {answer.get('count', 0)} days, {answer.get('first')} to {answer.get('last')} "
        f"({answer.get('source')}); {_first_days(answer, args)}; {vol_words}"
        + (f"; not kept: {', '.join(answer['not_kept'])}" if answer.get("not_kept") else "")
    )


def _chars(extra: dict) -> int:
    """The answer's size as the local server sends it (``_mcp_adapter``: ``json.dumps(result.to_envelope(),
    default=str)``; the envelope is ``share_url`` then ``extra``)."""
    return len(json.dumps({"share_url": None, **extra}, default=str))


def _day_rows(block: Any) -> list[dict]:
    rows = block.get("days") if isinstance(block, dict) else None
    if not isinstance(rows, list):
        return []
    return [r for r in rows if isinstance(r, dict) and isinstance(r.get("day"), str)]


def _read_call(ids: list[str], start: str, args: dict) -> str:
    """The daily read of ``ids`` from ``start``, with the asked end and include (``_next_call``'s form)."""
    call = f"keel_series ids={ids} read=daily start={start}"
    if args.get("end"):
        call += f" end={args['end']}"
    if args.get("include"):
        call += f" include={list(args['include'])}"
    return call


def _page(
    ids: list[str],
    args: dict,
    answers: list[dict],
    run_lines: list[str],
    days: list[str],
    k: int,
    without_by_coin: list[int],
) -> dict:
    """The answer holding the first ``k`` of ``days`` (the days every run's read covers, in order).

    Each run's block is the service's, with only ``days`` (and ``weights.days``) cut to the page; ``page`` names the
    days it holds and ``next_start`` the first day of it left out. Its count, first, last, volatility and by_coin
    stay the service's over the whole read."""
    first, last = days[0], days[k - 1]
    series: list[dict] = []
    for index, answer in enumerate(answers):
        rows = answer.get("days") if isinstance(answer.get("days"), list) else []
        kept = [r for r in rows if not (isinstance(r, dict) and str(r.get("day")) > last)]
        rest = [r for r in _day_rows(answer) if r["day"] > last]
        block = {**answer, "days": kept}
        held = _day_rows(block)
        block["page"] = {
            "first": held[0]["day"] if held else None,
            "last": held[-1]["day"] if held else None,
            "count": len(kept),
        }
        if rest:
            block["next_start"] = rest[0]["day"]
        weights = answer.get("weights")
        if isinstance(weights, dict) and isinstance(weights.get("days"), list):
            w_rest = [r for r in _day_rows(weights) if r["day"] > last]
            block["weights"] = {
                **weights,
                "days": [
                    r
                    for r in weights["days"]
                    if not (isinstance(r, dict) and str(r.get("day")) > last)
                ],
                **({"next_start": w_rest[0]["day"]} if w_rest else {}),
            }
        if index in without_by_coin:
            block.pop("by_coin", None)
        series.append(block)

    # The reads that serve every day left out. A run with days left joins the next page when the next page's first
    # day is one its read takes (the asked start was, or its first day is on or before it); a run that starts after
    # it is read from its own first day, so no named read is refused as outside a run.
    leaving = [
        (run_id, block["next_start"], _day_rows(answer))
        for run_id, block, answer in zip(ids, series, answers, strict=True)
        if block.get("next_start")
    ]
    following = min((n for _, n, _ in leaving), default=None)
    together = [
        run_id
        for run_id, _, rows in leaving
        if args.get("start") or (rows and rows[0]["day"] <= following)
    ]
    later: dict[str, list[str]] = {}
    for run_id, n, _ in leaving:
        if run_id not in together:
            later.setdefault(n, []).append(run_id)
    reads = ([_read_call(together, following, args)] if together else []) + [
        _read_call(group, start, args) for start, group in sorted(later.items())
    ]
    whole = [
        run_id for run_id, block in zip(ids, series, strict=True) if not block.get("next_start")
    ]
    left = [d for d in days if d > last]
    line = (
        f"Days {first} to {last}: {k} of the {len(days)} days from {days[0]} to {days[-1]}. The answer is paged by "
        f"size, under {PAGE_BOUND:,} characters, and no day is cut. Each run's count, first, last, volatility and "
        "by_coin are over its whole read, and `page` says which days `days` holds."
    )
    if reads:
        line += " The next page is `next`, and each page names the one after it."
    if len(reads) > 1:
        line += " A run that starts later is read from its own first day: `reads`."
    if whole and reads:
        line += f" Read whole on this page: {', '.join(whole)}."
    left_out: dict[str, Any] = {"line": line}
    if left:
        left_out["days"] = {"first": following, "last": days[-1], "count": len(left)}
    elif following:
        # Every served day is here and the service serves more past its own read (4,000 days, or 92 of weights).
        left_out["days"] = {"first": following}
    if len(reads) > 1:
        left_out["reads"] = reads[1:]
    if without_by_coin:
        left_out["fields"] = {
            f"series[{index}].by_coin": (
                f"{ids[index]}'s orders, traded value, turnover and fees by coin over {answers[index].get('first')} "
                f"to {answers[index].get('last')}: "
                + _read_call(
                    [ids[index]],
                    str(answers[index].get("first")),
                    {"end": answers[index].get("last"), "include": ["by_coin"]},
                )
            )
            for index in sorted(without_by_coin)
        }
    lines = [
        f"{run_line}; here {block['page']['first']} to {block['page']['last']}"
        if block["page"]["count"]
        else f"{run_line}; none of its days on this page"
        for run_line, block in zip(run_lines, series, strict=True)
    ]
    extra: dict[str, Any] = {"read": "daily", "series": series}
    if reads:
        extra["next_start"] = following
        extra["next"] = reads[0]
        lines.append(f"More days: {reads[0]}.")
    extra["left_out"] = left_out
    extra["summary"] = "\n".join(lines)
    return extra


def _paged(ids: list[str], args: dict, answers: list[dict], run_lines: list[str]) -> dict | None:
    """L2-56 (T19, A-7): a daily answer past :data:`PAGE_BOUND`, as the most days that keep it under the bound.

    The days a page holds scale with the runs and the columns: the page is the longest run of days, shared by every
    run, whose answer measures under the bound (each day's rows are kept whole). A page never runs past a day the
    service did not serve (its 4,000-day read, a weights block's 92 days), so the next page reads both on. When even
    one day is over the bound, a run's ``by_coin`` (over its whole read) is left out, the last run first, each named
    in ``left_out.fields`` with the read that serves it. ``None`` when nothing was served (the caller keeps it)."""
    days = sorted({r["day"] for answer in answers for r in _day_rows(answer)})
    if not days:
        return None
    limits = []
    for answer in answers:
        rows = _day_rows(answer)
        if answer.get("next_start") and rows:
            limits.append(rows[-1]["day"])
        weights = answer.get("weights")
        if isinstance(weights, dict) and weights.get("next_start") and _day_rows(weights):
            limits.append(_day_rows(weights)[-1]["day"])
    # "Of" counts every day the read covers; the page stops at the last day every read served.
    servable = sum(1 for d in days if not limits or d <= min(limits))
    without: list[int] = []

    def fits(k: int) -> bool:
        return _chars(_page(ids, args, answers, run_lines, days, k, without)) <= PAGE_BOUND

    with_coins = [i for i, answer in enumerate(answers) if answer.get("by_coin")]
    while not fits(1) and with_coins:
        without.append(with_coins.pop())
    low, high = 1, servable
    while low < high:
        mid = (low + high + 1) // 2
        if fits(mid):
            low = mid
        else:
            high = mid - 1
    return _page(ids, args, answers, run_lines, days, low, without)


def _stretches_differ(ids: list[str], rows: list[dict]) -> str | None:
    """F133 (Q-10236): runs whose totals cover different days say so, each with its stretch, so two sums over
    different days are not read as a like-for-like comparison. None for one run, or when every stretch is the same or
    one is not served."""
    stretches = []
    for row in rows:
        stretch = row.get("stretch") if isinstance(row, dict) else None
        if not isinstance(stretch, dict) or not stretch.get("start") or not stretch.get("end"):
            return None
        stretches.append((str(stretch["start"]), str(stretch["end"])))
    if len(set(stretches)) < 2:
        return None
    each = "; ".join(f"{run_id} {a} to {b}" for run_id, (a, b) in zip(ids, stretches, strict=True))
    return (
        f"These totals cover different days ({each}), so they are not sums over the same stretch; one `start` and "
        "`end` inside every run reads them over the same days."
    )


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    from ._backtest_view import by_source_block, parallel_map, run_read

    ids = _ids(args)
    read = args.get("read") or "daily"
    client = ctx.get_client()
    stretch = {"start": args.get("start") or None, "end": args.get("end") or None}
    if read == "totals":
        answers = parallel_map(
            lambda run_id: run_read(client, run_id, "totals", strict=True, **stretch), ids
        )
        rows = [{**(a or {}), **(by_source_block(a) or {})} for a in answers]
        lines = [
            f"{run_id}: {row.get('line', 'not read')}"
            for run_id, row in zip(ids, rows, strict=True)
        ]
        differ = _stretches_differ(ids, rows)
        if differ:
            lines.append(differ)
        extra: dict[str, Any] = {"read": "totals", "totals": rows}
    else:
        include = ",".join(args.get("include") or []) or None
        answers = parallel_map(
            lambda run_id: run_read(
                client, run_id, "series", strict=True, include=include, **stretch
            ),
            ids,
        )
        extra = {"read": "daily", "series": answers}
        lines = [
            _run_line(run_id, answer or {}, args)
            for run_id, answer in zip(ids, answers, strict=True)
        ]
    run_lines = list(lines)
    after = _next_call(ids, args, answers)
    if after:
        extra["next"] = after
        lines.append(f"More days: {after}.")
    extra["summary"] = "\n".join(lines)
    if read != "totals" and _chars(extra) > PAGE_BOUND:
        # L2-56: one answer stays under the bound; an answer under it is today's, byte for byte.
        paged = _paged(ids, args, [a or {} for a in answers], run_lines)
        if paged is not None:
            extra = paged
    return OutcomeResult(extra=extra)


INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["ids"],
    "properties": {
        "ids": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 1,
            "maxItems": MAX_RUNS,
            "uniqueItems": True,
            "description": "One to eight completed backtests (btr_…).",
            "x-cli-positional": True,
        },
        "read": {
            "type": "string",
            "enum": ["daily", "totals"],
            "default": "daily",
            "description": (
                "`daily`: each day's equity, return, exposure, P&L by source (price, carry, cost) and turnover, "
                "warm-up days included and marked, paged by days. `totals`: the P&L over the stretch by "
                "coin, by source and by side, summing to the whole."
            ),
        },
        "start": {
            "type": "string",
            "format": "date",
            "description": "First day, YYYY-MM-DD, inclusive.",
        },
        "end": {
            "type": "string",
            "format": "date",
            "description": "Last day, YYYY-MM-DD, inclusive.",
        },
        "include": {
            "type": "array",
            "items": {"type": "string", "enum": ["weights", "by_coin"]},
            "uniqueItems": True,
            "description": (
                "With `daily`: `weights`, the weights held at each day's last bar (92 days a read); `by_coin`, "
                "orders, value and fees by coin."
            ),
        },
    },
}

# grounded-in: handoffs/B-5.md §2.4 and §2.5 (the series and totals reads, their keys and bounds); tool spec T6, T19.
DESCRIPTION = (
    "Daily series of one to eight completed backtests, whole and unthinned: equity, return, exposure, P&L by "
    "source (price, carry, cost) and turnover by day, with realised volatility under its measure and the warm-up "
    "days marked; or `read=totals`, the P&L over a stretch by coin, source and side, the parts summing to the "
    "whole and any remainder named. Paged by days (`next`). Where an older run kept less, the answer names what "
    "and the call that restores it. A read."
)

TOOL = register(
    OutcomeTool(
        name="keel_series",
        required_action="backtest.read",
        cli_path=("backtest", "series"),
        toolset="backtest",
        description=DESCRIPTION,
        input_schema=INPUT_SCHEMA,
        annotations={
            "title": "Read Backtest Series",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        handler=_handler,
        # Exists only while level 1 is on and the service lists `series`; never on the hosted connector (QD-85:
        # there the series rides on keel_backtest_summarize and keel_backtest_compare).
        level1=Level1("series", local_only=True),
    )
)
