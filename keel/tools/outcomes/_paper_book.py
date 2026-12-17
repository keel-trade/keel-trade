"""A book's level 1 facts in words (tool spec T2, T3; lane C2's ``book`` blocks, lane K's ``book_return``).

keel-api serves a book's new facts as blocks (``book`` on a start, a replace, an update and a stop;
``GET /v1/paper/{id}/book``'s ``slot``, ``promised`` with ``fees``, ``version``, ``idle_pause`` and ``gap``). The blocks ride the
answer as served; these functions say the same facts as short lines the model reads beside them. Every figure is
copied from the block, never computed here, and a missing figure is said to be missing, never written as zero.

Two rules from the build's defects:

* X10 (Q-9641): a gap whose ``measured`` is false is "not measured yet". A day-0 row's ``status: tracking`` and
  ``residual_bps: 0`` are never worded as agreement.
* X15 (Q-9651): a row's ``total_pnl`` is realised profit on closed trades only; a book's return includes its open
  positions (``book_return.return_pct_including_open``).
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from pipeline_engine.backtest_config import BUILDER_FEE


_BASIS_WORDS = {
    "named": "as named at its start",
    "latest_result": "the account's latest result of this version as of its start",
    "source_result": "its source's published result (the source's test, not this account's)",
}

_PAUSE_WORDS = {
    "user": "its owner paused it",
    "app": "an app paused it",
    "idle": "it had no owner visit for the idle period",
    "over_cap": "it is over the plan's paper limit",
}


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _pct(value: Any) -> str | None:
    n = _num(value)
    return None if n is None else f"{n:+.2f}%"


def _usd(value: Any) -> str | None:
    n = _num(value)
    return None if n is None else f"${n:,.2f}"


def promised_line(promised: Any) -> str | None:
    """What the book rests on and its terms, from a ``promised`` block."""
    if not isinstance(promised, Mapping):
        return None
    rests = promised.get("rests_on") if isinstance(promised.get("rests_on"), Mapping) else {}
    basis = rests.get("basis")
    refs = [str(r) for r in rests.get("refs") or [] if r]
    if basis == "nothing_promised" or (basis and not refs):
        run = promised.get("run_that_would_give_one")
        line = "Rests on nothing: no result was named or found for its version"
        if isinstance(run, Mapping) and run.get("commit_id"):
            line += f"; a backtest of {run.get('commit_id')} would give one"
        line += "."
    elif refs:
        line = f"Rests on {', '.join(refs)} ({_BASIS_WORDS.get(str(basis), str(basis))})."
    else:
        line = "What it rests on is not recorded."
    if rests and rests.get("stored") is False:
        line += " Worked out as of its start; this book was started before the fact was kept."
    terms = [str(t) for t in promised.get("terms") or [] if t]
    if terms:
        line += f" Terms: {', '.join(terms)} (Keel serves no verdict on a book's terms yet)."
    return line


def _bp(value: float) -> str:
    return f"{value:g} bp"


def fees_line(fees: Any) -> str | None:
    """L2-53 (T32): the book's fee per fill beside its test's, from the book read's ``fees`` block. ``None`` when the
    block is not served (an older service): today's lines."""
    if not isinstance(fees, Mapping):
        return None
    paper, venue = _num(fees.get("paper_bps")), _num(fees.get("venue_bps"))
    builder, tested = _num(fees.get("builder_bps")), _num(fees.get("test_bps"))
    test = fees.get("test")
    if paper is not None and venue is not None and builder is not None:
        line = (
            f"Fee per fill on a native market: paper charges {_bp(paper)} ({_bp(venue)} venue + {_bp(builder)} "
            f"{BUILDER_FEE})"
        )
    elif venue is not None:
        line = f"Fee per fill on a native market: paper charges {_bp(venue)} venue plus {BUILDER_FEE}, which could not be read"
    else:
        return None
    if test and tested is not None:
        line += f"; its test {test} charged {_bp(tested)}"
        # FEEWORDS (founder, 2026-12-17): what the test's fee is made of, as keel-api serves it (`test_is`, the one
        # owner `pipeline_engine.backtest_config.fee_makeup`), so the gap reads as Keel's builder fee, not a mismatch.
        test_is = fees.get("test_is")
        if isinstance(test_is, str) and test_is:
            line += f" ({test_is})"
        if paper is not None and paper != tested:
            line += f", {_bp(round(abs(paper - tested), 4))} {'less' if paper > tested else 'more'}"
    elif test:
        line += f"; the fee its test {test} charged is not recorded"
    else:
        line += "; it rests on no backtest of this account, so no test fee is set beside it"
    # The fee's name as this profile serves it: the listed connector says "Keel's fee" (Q-10985, lane FIXCI3).
    from ._toolsets import served_fee_words

    return served_fee_words(line + ".")


#: 3D-6: why a written comparison is served as not measured.
REFERENCE_NOT_TRADED = "reference_not_traded"

NOT_TRADED_GAP = (
    "Gap to its test: not measured: Keel's run of this version has not traded yet (its value is the starting capital "
    "at every point of the record), so the record compares no trading of its own. `data.parity` and the graduation's "
    "parity criterion keep the stored comparison as written."
)


def reference_not_traded(chart: Any) -> bool:
    """3D-6: Keel's run of the version has placed no order in the record (``GET /v1/paper/{id}/comparison``): every
    one of its values equals its first (the starting capital), over at least two points. A run that traded paid a
    fee on its first order, so its value moved."""
    points = chart.get("points") if isinstance(chart, Mapping) else None
    if not isinstance(points, list):
        return False
    values = [_num(pt.get("backtest")) for pt in points if isinstance(pt, Mapping)]
    if len(values) < 2 or any(v is None for v in values):
        return False
    return all(v == values[0] for v in values[1:])


def gap_not_traded(gap: Any) -> Any:
    """3D-6: a ``gap`` block measured against a run that never traded: ``measured`` false with its reason, the stored
    status kept as ``stored_status`` (the stored figures are unchanged)."""
    if not isinstance(gap, Mapping):
        return gap
    out = {k: v for k, v in gap.items() if k != "status"}
    if "status" in gap:
        out["stored_status"] = gap["status"]
    out["measured"] = False
    out["not_measured"] = REFERENCE_NOT_TRADED
    return out


def gap_line(gap: Any) -> str | None:
    """The gap to its test (X10): "not measured yet" until a same-period comparison exists."""
    if gap is None:
        return "Gap to its test: not measured yet (no comparison has been written)."
    if not isinstance(gap, Mapping):
        return None
    if gap.get("not_measured") == REFERENCE_NOT_TRADED:
        return NOT_TRADED_GAP
    measured = gap.get("measured")
    if measured is False or (measured is None and gap.get("is_day0") is True):
        return "Gap to its test: not measured yet (no same-period comparison exists)."
    residual = _num(gap.get("residual_bps"))
    if residual is None:
        return "Gap to its test: not served."
    when = gap.get("as_of") or gap.get("window_end")
    status = gap.get("status")
    line = f"Gap to its test: {residual:+.1f} bps"
    if status:
        line += f" ({status})"
    if when:
        line += f", as of {when}"
    return line + "."


def version_line(version: Any) -> str | None:
    if not isinstance(version, Mapping):
        return None
    running = version.get("running") if isinstance(version.get("running"), Mapping) else {}
    newest = version.get("newest") if isinstance(version.get("newest"), Mapping) else {}
    ran = running.get("version") or running.get("commit_id")
    new = newest.get("version") or newest.get("commit_id")
    if not ran:
        return None
    if version.get("on_newest") is True or (new and new == ran):
        return f"Runs {ran}, the strategy's newest version."
    behind = version.get("behind")
    gap = f" ({behind} behind)" if isinstance(behind, int) and behind > 0 else ""
    return f"Runs {ran}; the newest is {new}{gap}." if new else f"Runs {ran}."


def idle_line(idle: Any) -> str | None:
    if not isinstance(idle, Mapping):
        return None
    if idle.get("applies") is True:
        days = idle.get("idle_after_days")
        falls = idle.get("falls_after")
        return f"An idle pause falls at the daily pass after {falls}" + (
            f" ({days} days after the last owner visit, {idle.get('last_viewed_at')})."
            if days
            else "."
        )
    why = idle.get("why")
    words = {
        "not_running": "it is not running",
        "not_paper": "it is not a paper run",
        "never": "it never pauses for idleness",
    }
    return f"No idle pause applies: {words.get(str(why), str(why))}." if why else None


def paused_line(row: Any, idle_days: int | None = None) -> str | None:
    """Why a paused run is paused, from its row's ``pause_reason``."""
    if not isinstance(row, Mapping) or str(row.get("status") or "").upper() != "PAUSED":
        return None
    reason = row.get("pause_reason")
    words = _PAUSE_WORDS.get(str(reason))
    if reason == "idle" and idle_days:
        words = f"it had no owner visit for {idle_days} days"
    if words is None:
        words = f"pause reason {reason}" if reason else "no pause reason was recorded"
    return f"Paused because {words}; resuming it is one call."


def slot_lines(slot: Any) -> list[str]:
    """The slot's line in order (QD-69): each stretch's version, when it ran, how long, its result, why it changed."""
    if not isinstance(slot, Mapping):
        return []
    lines: list[str] = []
    for s in slot.get("stretches") or []:
        if not isinstance(s, Mapping):
            continue
        version = s.get("version") or s.get("commit_id") or "a version"
        span = f"{s.get('started_at')} to {s.get('ended_at') or 'now'}"
        days = _num(s.get("days"))
        ret = _pct(s.get("return_pct"))
        parts = [f"{s.get('deployment_id')}: {version}, {span}"]
        if days is not None:
            parts.append(f"{days:g} days")
        parts.append(f"return {ret}" if ret else "return not computable")
        changed = s.get("changed") if isinstance(s.get("changed"), Mapping) else None
        if changed and changed.get("how"):
            how = str(changed["how"])
            if how == "replaced" and changed.get("by"):
                how = f"replaced by {changed['by']}"
            elif how == "updated" and changed.get("to_commit_id"):
                how = f"updated to {changed['to_commit_id']}"
            why = changed.get("reason")
            parts.append(f"{how}" + (f": {why}" if why else ", no reason given"))
        else:
            parts.append("running")
        lines.append("; ".join(parts))
    if slot.get("truncated") is True:
        lines.append("The line is cut to its newest 20 books.")
    return lines


def read_notes(book: Any) -> list[str]:
    """``GET /v1/paper/{id}/book``'s blocks in words, in the order an agent reads a book."""
    if not isinstance(book, Mapping):
        return []
    lines = [
        line
        for line in (
            version_line(book.get("version")),
            promised_line(book.get("promised")),
            fees_line(book.get("fees")),
            gap_line(book.get("gap")) if "gap" in book else None,
            idle_line(book.get("idle_pause")),
        )
        if line
    ]
    slot = slot_lines(book.get("slot"))
    if slot:
        lines.append("Its slot, oldest first:")
        lines.extend(f"- {line}" for line in slot)
    return lines


def start_notes(book: Any) -> list[str]:
    """A start's ``book`` block in words: what it rests on, its terms, the book it follows."""
    if not isinstance(book, Mapping):
        return []
    lines = [line for line in (promised_line(book.get("promised")),) if line]
    if book.get("follows"):
        lines.append(f"Follows {book['follows']} in its slot (a reference: nothing was stopped).")
    check = go_live_check_line(book.get("go_live_check"))
    if check:
        lines.append(check)
    return lines


def go_live_check_line(check: Any) -> str | None:
    """Q-9730: when the book's record is long enough for the go-live check, from keel-api's ``go_live_check``
    (the thresholds the book is frozen to). None when not served (an older keel-api): today's notes."""
    if not isinstance(check, Mapping):
        return None
    days, evals, earliest = (
        check.get("min_days"),
        check.get("min_evaluations"),
        check.get("earliest"),
    )
    if not isinstance(days, int) or not isinstance(evals, int) or not isinstance(earliest, str):
        return None
    line = (
        f"The go-live check reads this book once it has run {days} days and {evals} evaluations: "
        f"{earliest[:10]} at the earliest."
    )
    band = check.get("parity_band_bps")
    if isinstance(band, (int, float)) and not isinstance(band, bool):
        line += (
            f" It then compares the record with the backtest it rests on (its drawdown, and a gap within "
            f"{band:g} bps); `graduation` on the paper monitor reads where it stands."
        )
    return line


def replace_notes(old_id: str, new_id: str, book: Any) -> list[str]:
    """A replace's ``book`` block in words."""
    lines = [f"Stopped {old_id} and started {new_id}, which follows it in its slot."]
    lines.extend(line for line in start_notes(book) if not line.startswith("Follows "))
    applied = book.get("applied") if isinstance(book, Mapping) else None
    if isinstance(applied, Mapping) and applied.get("reason"):
        lines.append(f"Reason recorded: {applied['reason']}")
    return lines


def stop_notes(book: Any) -> list[str]:
    """A stop's ``final_state`` in words: days run, its return, its last gap to its test."""
    final = book.get("final_state") if isinstance(book, Mapping) else None
    if not isinstance(final, Mapping):
        return []
    days = _num(final.get("days_run"))
    ret = _pct(final.get("return_pct"))
    line = "Final state: "
    line += f"ran {days:g} days" if days is not None else "days run not served"
    line += f"; return {ret} (its own equity curve)" if ret else "; return not computable yet"
    gap = final.get("last_gap")
    gap_words = gap_line(gap)
    return (
        [line + ".", gap_words.replace("Gap to its test", "Last gap to its test")]
        if gap_words
        else [line + "."]
    )


def one_book_return_line(curve: Any) -> str | None:
    """One book's return including open positions, copied from its equity curve's last point (the overview's
    ``curve``): ``baseline_value`` is its starting capital, ``current_value`` its account value now."""
    if not isinstance(curve, Mapping):
        return None
    points = curve.get("points")
    start, now = _usd(curve.get("baseline_value")), _usd(curve.get("current_value"))
    last = points[-1] if isinstance(points, list) and points else None
    ret = _pct(last[2]) if isinstance(last, list) and len(last) > 2 else None
    if not (start or now or ret):
        return None
    parts = [f"Return including open positions: {ret}" if ret else "Return: not computable yet"]
    if start:
        parts.append(f"capital {start} at its start")
    if now:
        parts.append(f"{now} now")
    return ", ".join(parts) + "."


# ── Round 3c (lane B): a young book's age, its two counts, what graduation gates, and rows without internals ─────

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def parse_instant(value: Any) -> datetime | None:
    """An ISO instant as keel-api serves one (``2026-12-14 23:24:38.155458+00:00`` or ``…Z``), in UTC; ``None``
    when unreadable. A naive value is read as UTC (keel-api's stamps are UTC)."""
    if isinstance(value, datetime):
        at = value
    elif isinstance(value, str) and value:
        try:
            at = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    return at.replace(tzinfo=UTC) if at.tzinfo is None else at.astimezone(UTC)


def instant_words(at: datetime) -> str:
    """``14 Dec 2026 at 23:24 UTC``."""
    return f"{at.day} {_MONTHS[at.month - 1]} {at.year} at {at:%H:%M} UTC"


def age_words(start: datetime, now: datetime) -> str:
    """How long ago ``start`` was, in words a person reads: ``under an hour``, ``3 hours``, ``1 day``, ``12 days``."""
    hours = max(0.0, (now - start).total_seconds() / 3600)
    if hours < 1:
        return "under an hour"
    if hours < 48:
        n = int(hours)
        return f"{n} hour{'' if n == 1 else 's'}"
    n = int(hours // 24)
    return f"{n} days"


def evaluations_of(row: Any) -> int | None:
    """How many evaluations the book has run, as its graduation record counts them; ``None`` when not served."""
    graduation = row.get("graduation") if isinstance(row, Mapping) else None
    criteria = graduation.get("criteria") if isinstance(graduation, Mapping) else None
    evals = criteria.get("evals") if isinstance(criteria, Mapping) else None
    count = evals.get("count") if isinstance(evals, Mapping) else None
    return count if isinstance(count, int) and not isinstance(count, bool) else None


#: 3C-12: the words a return carries while no evaluation has run since the book started.
TOO_YOUNG = "Too young to rank: no evaluation has run since it started"


def age_line(row: Any, now: datetime | None = None) -> str | None:
    """3C-12: a book's start, its age and its evaluations, in words. ``None`` when the row carries no start."""
    start = parse_instant(row.get("deployed_at") if isinstance(row, Mapping) else None)
    if start is None:
        return None
    now = now or datetime.now(UTC)
    n = evaluations_of(row)
    head = f"Started {instant_words(start)}, {age_words(start, now)} ago"
    if n == 0:
        return f"{TOO_YOUNG} ({head.lower()})."
    if n is None:
        return f"{head}."
    return f"{head}; {n} evaluation{'' if n == 1 else 's'} since."


def row_age(row: Any, now: datetime | None = None) -> str | None:
    """3C-12: a list or portfolio row's age in words (``started 14 Dec 2026 at 23:24 UTC, 3 hours ago``)."""
    start = parse_instant(row.get("deployed_at") if isinstance(row, Mapping) else None)
    if start is None:
        return None
    return f"started {instant_words(start)}, {age_words(start, now or datetime.now(UTC))} ago"


def eval_counts_line(row: Any, gap: Any) -> str | None:
    """3C-11: the two counters that share a name, said apart, when they differ. The graduation record counts every
    evaluation the book has run; the gap counts the ones inside the same-period comparison with Keel's run of its
    version (``libs/paper_parity/criteria.py`` and ``block.py``)."""
    ran = evaluations_of(row)
    compared = gap.get("eval_count") if isinstance(gap, Mapping) else None
    if not isinstance(compared, int) or isinstance(compared, bool):
        parity = row.get("parity") if isinstance(row, Mapping) else None
        compared = parity.get("eval_count") if isinstance(parity, Mapping) else None
    if (
        ran is None
        or not isinstance(compared, int)
        or isinstance(compared, bool)
        or ran == compared
    ):
        return None
    return (
        f"{ran} evaluation{' has' if ran == 1 else 's have'} run; {compared} "
        f"{'is' if compared == 1 else 'are'} in the comparison with Keel's run of its version "
        "(`graduation.criteria.evals.count` counts the first, `gap.eval_count` the second)."
    )


#: 3C-19: what the graduation block gates, beside it.
GRADUATION_MEANS = (
    "`graduation` gates the go-live hand-off only: `ready` turns true once the book has run its minimum days and "
    "evaluations within its drawdown bound, and then `graduation_next` offers the link. It is no test of the "
    "strategy."
)


def is_cron(value: Any) -> bool:
    return isinstance(value, str) and value.strip().lower().startswith("cron(")


def without_cron(row: Any) -> Any:
    """3C-13: a deployment row with its cron ``schedule`` taken out (the row's ``next_run_at`` and
    ``evaluation_grid`` say when it runs), on the row and in its graduation ``carry_over``."""
    if not isinstance(row, Mapping):
        return row
    out = {k: v for k, v in row.items() if not (k == "schedule" and is_cron(v))}
    graduation = out.get("graduation")
    carry = graduation.get("carry_over") if isinstance(graduation, Mapping) else None
    if isinstance(carry, Mapping) and is_cron(carry.get("schedule")):
        out["graduation"] = {
            **graduation,
            "carry_over": {k: v for k, v in carry.items() if k != "schedule"},
        }
    return out


def row_without_internals(row: Any) -> Any:
    """3C-13: a deployment row as a level 1 caller reads it on every surface: the keys the hosted profile scrubs
    (storage key, org, content hash, config id, …) taken out at every depth, and its cron string. A live book keeps
    its ``account_id`` (``keel_accounts_safety`` takes it) and its ``tranching``."""
    from ._listed_projection import LISTED_INTERNAL_KEYS, scrub

    if not isinstance(row, Mapping):
        return row
    venue = row.get("venue") if isinstance(row.get("venue"), Mapping) else {}
    keep = {"tranching"} | ({"account_id"} if venue.get("capital_class") != "practice" else set())
    return without_cron(scrub(dict(row), frozenset(LISTED_INTERNAL_KEYS - keep)))


#: X15 (Q-9651): what ``total_pnl`` on an all-books row means, beside ``book_return``.
TOTAL_PNL_MEANS = (
    "`total_pnl` on each row is realised profit on closed trades only. `book_return.return_pct_including_open` is "
    "the book's return including open positions and costs (`pnl_including_open` on `starting_capital`); "
    "null there means not measured, never zero."
)


def _dollars(value: Any) -> str | None:
    """Whole dollars as the app prints the capital guide's amounts (``fmtUsd``: "$750", "$1,500"); cents only
    when there are any."""
    n = _num(value)
    if n is None:
        return None
    return f"${n:,.0f}" if n == int(n) else f"${n:,.2f}"


def _go_live_version(value: Any) -> str:
    return (
        f"v{value}"
        if isinstance(value, int) and not isinstance(value, bool)
        else "the version going live"
    )


def go_live_size_words(block: Any) -> str | None:
    """The go-live size in words, from keel-api's ``sizing_with_minimum`` block (D-03; Q-9639, Q-10060).

    The block is the size keel-app's go-live flow shows: the capital guide's Suggested ("Suggested minimum") of the
    newest backtest of the version going live, or why there is none (``evidence``). Every figure is the block's. A
    version with no backtest gets no size and says so, as the app does ("This version has no completed backtest.");
    an older version's backtest is named, never sized from. ``None`` for anything that is not such a block (not asked,
    level 1 off, an older service): today's answer carries no such sentence."""
    if not isinstance(block, Mapping) or not isinstance(block.get("evidence"), str):
        return None
    evidence = block["evidence"]
    version = _go_live_version(block.get("version"))
    run = block.get("backtest_run_id")
    size = _dollars(block.get("sizing_usd"))
    if evidence == "matched" and size and run:
        minimum = _dollars(block.get("capital_guide_minimum_usd"))
        closest = _dollars(block.get("capital_guide_closest_usd"))
        worst = _dollars(block.get("worst_case_loss_usd"))
        line = (
            f"Suggested minimum {size}, the figure the app shows when you go live: the least {version}, the version "
            f"going live, needs to trade like its backtest {run}."
        )
        if minimum and closest:
            line += f" It runs from {minimum}; {closest} tracks the backtest more closely."
        if worst:
            line += f" At {size} its worst tested drawdown costs about {worst}."
        return (
            line + " This is what the strategy needs to place its trades, not how much to invest."
        )
    if evidence == "stale":
        newest = block.get("newest_backtest_run_id")
        of = _go_live_version(block.get("newest_backtest_version"))
        older = (
            f" The newest backtest, {newest}, is of {of}, another version, so it does not size this one."
            if newest and of != "the version going live"
            else ""
        )
        return (
            f"No suggested size: {version}, the version going live, has no completed backtest.{older} "
            f"Backtest {version} for its size."
        )
    if evidence == "none":
        return (
            f"No suggested size: {version}, the version going live, has no completed backtest. Backtest it for its "
            "size."
        )
    if evidence == "guide_unavailable" and run:
        return (
            f"No suggested size: the stored positions of {run}, the backtest of {version}, could not be read, so the "
            "money it needs cannot be worked out. Run the backtest again for its size."
        )
    if evidence == "guide_unreadable" and run:
        return (
            f"No suggested size: the amounts stored with {run}, the backtest of {version}, could not be read. Run "
            "the backtest again for its size."
        )
    return None


def go_live_sizing_words(suggested_config: Any) -> str | None:
    """:func:`go_live_size_words` of a deploy-intent's ``suggested_config`` (its ``sizing_with_minimum`` block, present
    exactly when the service applied the ask). ``None`` without the block."""
    if not isinstance(suggested_config, Mapping):
        return None
    return go_live_size_words(suggested_config.get("sizing_with_minimum"))
