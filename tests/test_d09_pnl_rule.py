"""D-09: one rule for a paper book's P&L (``keel.tools.outcomes._paper_pnl``): not yet measured until a mark after
the book's start, then the P&L including open positions, labelled.

l2-298's books (Q-9699, ``hosted-answers/l2-298/08-keel_live_monitor.json``) read ``pnl_including_open`` 0.0 on two
books minutes old: the equity read's last point was the start's own account value (keel-api writes it at the
capital, ``source='deployment'``), so 0.0 there is no measure. Their siblings read -9.60 and -9.74 from the mark
written with the start run's fills.

SEED (2026-12-16, reversed by reversing the edit): ``at <= start`` -> ``at < start`` in ``pnl_measure`` -> the
start-only arm reds (it reads as measured, "+$0.00"); the null and the marked arms stay green (controls).
"""

from __future__ import annotations

from keel.tools.outcomes._paper_pnl import (
    BOOK_RETURN_MEANS,
    NOT_MEASURED_TEXT,
    PNL_LABEL,
    book_return_measure,
    curve_measure,
    pnl_measure,
)


START = "2026-12-15 22:16:21.040405+00:00"


def _row(pnl, pct, as_of):
    return {
        "deployment_id": "dep_a",
        "deployed_at": START,
        "total_pnl": 0.0,
        "book_return": {
            "starting_capital": 10000.0,
            "account_value": None if pnl is None else 10000.0 + pnl,
            "pnl_including_open": pnl,
            "return_pct_including_open": pct,
            "realized_pnl": 0.0,
            "as_of": as_of,
        },
    }


def test_a_book_whose_only_value_is_its_start_is_not_yet_measured():
    got = book_return_measure(_row(0.0, 0.0, "2026-12-15T22:16:21.040405+00:00"))
    assert got == {
        "measured": False,
        "label": PNL_LABEL,
        "text": NOT_MEASURED_TEXT,
        "card": "Not yet measured · first measure with its first fills",
    }


def test_control_a_book_with_no_value_is_not_yet_measured():
    assert book_return_measure(_row(None, None, None))["measured"] is False


def test_a_book_marked_after_its_start_shows_its_pnl_including_open_positions_labelled():
    got = book_return_measure(_row(-9.74, -0.0974, "2026-12-15T22:16:38.512000+00:00"))
    assert got == {
        "measured": True,
        "label": PNL_LABEL,
        "pnl_including_open": -9.74,
        "return_pct_including_open": -0.0974,
        "as_of": "2026-12-15T22:16:38.512000+00:00",
        "text": "P&L incl. open positions: -$9.74 (-0.10%), as of 15 Dec 2026 at 22:16 UTC, simulated.",
    }


def test_a_measured_zero_after_the_start_is_a_measure():
    """A book that holds nothing is marked at the next 15-minute mark; its $0.00 then is a measure."""
    got = pnl_measure(0.0, 0.0, "2026-12-15T22:22:00.130000+00:00", START)
    assert got["measured"] is True and got["text"].startswith(
        "P&L incl. open positions: +$0.00 (+0.00%)"
    )


def test_a_row_without_book_return_is_todays_row():
    assert book_return_measure({"deployment_id": "dep_live", "total_pnl": 12.0}) is None


def test_the_overview_reads_the_rule_from_its_curve():
    """The monitor's compact curve: the start's own point only (not measured), then a mark after it (measured)."""
    start_only = {"points": [["2026-12-15T22:16:21.040405Z", 10000.0, 0.0]], "pnl_including_open": 0.0}
    assert curve_measure(start_only, START)["measured"] is False
    marked = {
        "points": [["2026-12-15T22:16:21.040405Z", 10000.0, 0.0], ["2026-12-15T22:16:38Z", 9990.26, -0.0974]],
        "pnl_including_open": -9.74,
        "baseline_value": 10000.0,
        "current_value": 9990.26,
    }
    got = curve_measure(marked, START)
    assert got["measured"] is True and got["pnl_including_open"] == -9.74
    assert curve_measure(None, START) is None
    assert curve_measure({"contract_version": "account_performance.v1"}, START) is None


def test_an_equity_read_with_no_pnl_on_its_points_is_measured_by_its_return():
    """keel-api's points always carry ``pnl``; a read whose points do not (an older service) still tells the start
    from a mark, by the last point's time, and words the return."""
    curve = {"points": [["2026-11-13T00:00:00+00:00", 1000.0, 0.0], ["2026-12-14T00:00:00+00:00", 964.0, -3.6]]}
    got = curve_measure(curve, "2026-11-12 23:59:00+00:00")
    assert got["measured"] is True and "pnl_including_open" not in got
    assert got["text"] == "P&L incl. open positions: -3.60%, as of 14 Dec 2026 at 00:00 UTC, simulated."


def test_the_not_yet_measured_words_call_the_first_fills_simulated_and_state_facts():
    """Guidelines run J9 (Q-10541, Q-10540; checklist H2, QD-103): a paper book's not-yet-measured words state its
    first fills, so they say simulated, as the measured line does ("..., simulated.", the test above); and what an
    all-books row's figure means is a fact, never a reply rule ("say not yet measured").

    SEEDS (each reversed by reversing the edit): drop "simulated " from ``NOT_MEASURED_TEXT`` -> the first assert
    reds; put "; say not yet measured, never zero" back in ``BOOK_RETURN_MEANS`` -> the last reds. The control (the
    measured line, the test above) stays green through both."""
    assert "first run's simulated fills" in NOT_MEASURED_TEXT
    assert "`book_return.measured` false means not yet measured" in BOOK_RETURN_MEANS
    assert "is no measure: not yet measured, not zero." in BOOK_RETURN_MEANS
    assert " say " not in f" {BOOK_RETURN_MEANS} "
