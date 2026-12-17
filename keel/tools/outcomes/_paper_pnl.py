"""One rule for what a paper book's P&L shows (D-09; spec 03 Q3, FR-02; founder 2026-12-16).

A paper book's P&L is "not yet measured" until its account has been marked after its start; then it is its P&L
including open positions, labelled so, as keel-api serves it. Every surface reads it through here: the monitor's
answer (hosted and local), the live card (through the ``measured`` flag and the words served beside the figure) and
the CLI's person views. Nothing here computes a number: the figure, its percent and its time are copied.

**Why the mark, not the figure.** keel-api writes a paper book's first account value AT its start, at its capital
(``trading.account_snapshots`` ``source='deployment'``, ``routers/paper.py`` ``_record_paper_baseline``), so the
equity read's last point exists from the first second and reads $0.00 until a mark is written. A $0.00 there is the
start, not a measure. The first mark is written with the start run's fills (the engine's post-fill snapshot at the
fill's time, ``exec-engine`` ``_settle_after_fill``), which a start that runs at once (every paper start unless it
chose its next scheduled run, Q-10100) lands within about a minute; a book that holds nothing is marked at the next
15-minute mark (keel-api's paper-mark job, :07, :22, :37 and :52). So: measured exactly when the served figure is a
number AND its ``as_of`` is after the book's ``deployed_at``.

Display only: the rule decides which words stand beside a served figure, never the figure.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ._paper_book import instant_words, parse_instant


__all__ = [
    "BOOK_RETURN_MEANS",
    "NOT_MEASURED_CARD",
    "NOT_MEASURED_TEXT",
    "PNL_LABEL",
    "book_return_measure",
    "curve_measure",
    "pnl_measure",
]

#: The figure's name on every surface.
PNL_LABEL = "P&L incl. open positions"

#: The not-yet-measured words, and when the first measure lands.
NOT_MEASURED_TEXT = (
    f"{PNL_LABEL}: not yet measured. No account value has been marked since the book started; the first mark is "
    "written with its first run's simulated fills (a start that runs at once fills within about a minute), or at "
    "the next "
    "15-minute mark if it holds nothing."
)

#: The card's one line for the same state.
NOT_MEASURED_CARD = "Not yet measured · first measure with its first fills"

#: What an all-books row's figures mean (X15's ``total_pnl`` sentence, with the rule).
BOOK_RETURN_MEANS = (
    "`total_pnl` on each row is realised profit on closed trades only. `book_return.pnl_including_open` is the "
    "book's P&L including open positions and costs (on `starting_capital`), and `return_pct_including_open` the same "
    "as a percent. `book_return.measured` false means not yet measured: no account value has been marked since the "
    "book started, so its figure (null, or the $0.00 of its start) is no measure: not yet measured, not zero."
)


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def pnl_measure(pnl: Any, return_pct: Any, as_of: Any, deployed_at: Any) -> dict[str, Any]:
    """``{"measured", "label", "text"}`` plus the copied figures when measured.

    Measured exactly when a figure is served (``pnl``, or failing it ``return_pct``: an equity read whose points
    carry no ``pnl``) and ``as_of`` is after ``deployed_at`` (both readable instants)."""
    figure, pct = _num(pnl), _num(return_pct)
    at, start = parse_instant(as_of), parse_instant(deployed_at)
    if (figure is None and pct is None) or at is None or start is None or at <= start:
        return {
            "measured": False,
            "label": PNL_LABEL,
            "text": NOT_MEASURED_TEXT,
            "card": NOT_MEASURED_CARD,
        }
    if figure is not None:
        words = f"{PNL_LABEL}: {'-' if figure < 0 else '+'}${abs(figure):,.2f}"
        if pct is not None:
            words += f" ({pct:+.2f}%)"
    else:
        words = f"{PNL_LABEL}: {pct:+.2f}%"
    words += f", as of {instant_words(at)}, simulated."
    out: dict[str, Any] = {"measured": True, "label": PNL_LABEL, "as_of": as_of, "text": words}
    if figure is not None:
        out["pnl_including_open"] = figure
    if pct is not None:
        out["return_pct_including_open"] = pct
    return out


def book_return_measure(row: Any) -> dict[str, Any] | None:
    """The rule for one all-books row, from its ``book_return`` and ``deployed_at``; ``None`` for a row that carries
    no ``book_return`` (level 1 off, a live row) or no readable start: today's row."""
    if not isinstance(row, Mapping) or not isinstance(row.get("book_return"), Mapping):
        return None
    if parse_instant(row.get("deployed_at")) is None:
        return None  # no start to tell a mark from: today's row
    ret = row["book_return"]
    return pnl_measure(
        ret.get("pnl_including_open"),
        ret.get("return_pct_including_open"),
        ret.get("as_of"),
        row.get("deployed_at"),
    )


def curve_measure(curve: Any, deployed_at: Any) -> dict[str, Any] | None:
    """The rule for one book's overview, from the monitor's compact curve: its last point's time and return including
    open positions (``[at, equity, twr_pct]``) and the last point's ``pnl``, which the monitor copies as
    ``pnl_including_open``. ``None`` for no curve or a typed performance report (another contract): today's answer."""
    if (
        not isinstance(curve, Mapping)
        or curve.get("contract_version")
        or parse_instant(deployed_at) is None
    ):
        return None
    points = curve.get("points")
    last = (
        points[-1] if isinstance(points, list) and points and isinstance(points[-1], list) else None
    )
    return pnl_measure(
        curve.get("pnl_including_open"),
        last[2] if last is not None and len(last) > 2 else None,
        last[0] if last is not None else None,
        deployed_at,
    )
