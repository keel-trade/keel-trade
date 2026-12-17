"""R10A item 4: a young paper book's monitor answer says when its first measure can land, from its schedule.

The live card drew "Not yet measured · no return is recorded yet" for J11's day-old book because nothing served said
when the first measure lands (Q-9795's plan left it undrawn for that reason). A paper book is measured bar by bar
against Keel's own run of its version (``comparison``), written the night after a bar closes; its start run decides
on the bar that closed before the start, so the first bar it can be measured on is the next one its schedule closes
(``next_run_at``). ``live_monitor.first_measure_block`` serves that (level 1, beside the book's notes); the card draws
"first measure after <when>" from it (``test_card_hosts_l3e.py``, the ``young-first`` arm).

SEED (2026-12-16, reverted by reversing the edit): ``first_measure_block`` returning ``None`` first -> the served arm
reds; every control (``None``) stays green.
"""

from __future__ import annotations

from keel.tools.outcomes.live_monitor import first_measure_block


#: l2-298's young book (``level-3-stills/hosted-answers/l2-298/07-keel_live_monitor.json``): started 22:16, its start
#: run decided on the 15 Dec close, next run at the 16 Dec close, nothing compared, ``stats`` not measured.
ROW = {"deployed_at": "2026-12-15 22:16:21.040405+00:00", "next_run_at": "2026-12-16T00:00:00Z"}
NEXT = {"at": "2026-12-16T00:00:00Z", "text": "Next run: 16 Dec 2026 at 00:00 UTC."}
LAST = {"at": "2026-12-15 00:00:00+00:00", "ran_at": "2026-12-15 22:16:38+00:00", "outcome": "completed"}
EMPTY = {"points": [], "bars": 0}
UNMEASURED = {
    "stats": {
        "contract_version": "account_performance.v1",
        "return_quality": "unavailable",
        "reason_codes": ["reporting_membership_unavailable"],
    }
}


def test_a_young_book_is_told_when_its_first_measure_lands() -> None:
    block = first_measure_block(ROW, NEXT, LAST, EMPTY, UNMEASURED)
    assert block == {
        "at": "2026-12-16T00:00:00Z",
        "when": "16 Dec 2026 at 00:00 UTC",
        "text": (
            "First record against Keel's run of this version after 16 Dec 2026 at 00:00 UTC: the first bar after "
            "the book's start closes then (its next run), and its record is written the night after. Its P&L "
            "including open positions is measured before that, from its first marked account value."
        ),
    }
    # a book whose start run has not run yet reads the same
    assert first_measure_block(ROW, NEXT, None, None, {}) == block


def test_control_a_book_already_compared_is_measured() -> None:
    compared = {"points": [["2026-12-16T00:00:00Z", 9991.6, 9990.0]], "bars": 1}
    assert first_measure_block(ROW, NEXT, LAST, compared, UNMEASURED) is None


def test_control_a_book_that_evaluated_a_bar_after_its_start_waits_on_the_nightly_pass() -> None:
    later = {**LAST, "at": "2026-12-16 00:00:00+00:00"}
    nxt = {"at": "2026-12-17T00:00:00Z", "text": "Next run: 17 Dec 2026 at 00:00 UTC."}
    assert first_measure_block(ROW, nxt, later, EMPTY, UNMEASURED) is None


def test_control_a_measured_report_or_an_older_report_serves_nothing() -> None:
    measured = {"stats": {"contract_version": "account_performance.v1", "return_quality": "estimated"}}
    assert first_measure_block(ROW, NEXT, LAST, EMPTY, measured) is None
    older = {"stats": {"total_return": 0.0}}  # not the typed report: this rule does not read it
    assert first_measure_block(ROW, NEXT, LAST, EMPTY, older) is None


def test_control_no_scheduled_run_serves_nothing() -> None:
    paused = {"at": None, "text": "No run is scheduled while it is paused."}
    assert first_measure_block(ROW, paused, LAST, EMPTY, UNMEASURED) is None
    assert first_measure_block(ROW, None, LAST, EMPTY, UNMEASURED) is None
    assert first_measure_block({}, NEXT, LAST, EMPTY, UNMEASURED) is None
