"""``keel_backtest_compare``'s together mode relays a decline across daily closes in the service's words (Q-10440).

keel-api's ``POST /v1/together`` declines a pair whose members close their days at different times (research's
Q-10218 rule) and refuses a read with no pair on one close (``TOGETHER_DIFFERENT_DAILY_CLOSES``). The agent acts on
the words, so the tool's sentences carry them as served, and never a set figure the service did not serve.

Seeded (2026-12-17, by a script that restored each file byte for byte, sha checked), one red each:
``together_lines`` ignoring ``declined`` reds the set arm; the declined-pair branch removed reds the pair arm;
``_verdict_line`` printing the row always reds the verdict arm. The as-held control and the 15 arms of
``test_c6b_together_level1`` stay green under all three.
"""

from __future__ import annotations

import pytest
from keel.errors import KeelError
from keel.tools.outcomes.backtest_compare import together_lines

from tests.test_c6b_together_level1 import BOOK_A, RUN, RUN_2, Client, _answer, _call, _echoing


WORDS = (
    "These run on different daily closes (00:00 and 04:00 UTC), so their days cover different hours. "
    "Pair them on one close."
)


def _apart() -> dict:
    """The service's answer for a book and a 1d run (midnight) beside a 1d@4h run (``services/together.py``)."""
    members = [BOOK_A, RUN, RUN_2]
    out = _answer(members)
    out.update(kind=None, set=None)
    out["tables"] = {
        "pairs": [
            {
                "member": BOOK_A,
                "member_b": RUN,
                "return_correlation": 1.0,
                "days": 9,
                "holdings": "not available",
            },
            {
                "member": BOOK_A,
                "member_b": RUN_2,
                "declined": "TOGETHER_DIFFERENT_DAILY_CLOSES",
                "message": WORDS,
            },
            {
                "member": RUN,
                "member_b": RUN_2,
                "declined": "TOGETHER_DIFFERENT_DAILY_CLOSES",
                "message": WORDS,
            },
        ],
        "pairs.coins": [],
        "measures": [],
    }
    out["declined"] = {
        "code": "TOGETHER_DIFFERENT_DAILY_CLOSES",
        "message": WORDS,
        "closes": {BOOK_A: "00:00", RUN: "00:00", RUN_2: "04:00"},
    }
    out["verdicts"] = [
        {
            "baseline": BOOK_A,
            "other": RUN_2,
            "verdict": "not_comparable",
            "row": None,
            "answer": WORDS,
        },
    ]
    return out


def test_the_set_is_not_read_and_the_words_lead():
    lines = together_lines(_apart())
    assert lines[0].startswith(WORDS)
    assert not any("Together as held" in line for line in lines)


def test_each_declined_pair_says_why_and_the_pair_on_one_close_reads():
    lines = together_lines(_apart())
    assert f"{BOOK_A} and {RUN_2}: {WORDS}" in lines
    assert f"{RUN} and {RUN_2}: {WORDS}" in lines
    assert any(
        line.startswith(f"{BOOK_A} and {RUN}: return correlation 1.00 over 9 days")
        for line in lines
    )


def test_a_declined_verdict_carries_its_words_and_no_row():
    lines = together_lines(_apart())
    assert f"{RUN_2} against {BOOK_A}: not comparable: {WORDS}" in lines


def test_the_as_held_answer_is_unchanged():
    lines = together_lines(_echoing()({"members": [BOOK_A, RUN]}))
    assert lines[0].startswith("Together as held")


def test_the_refusal_with_no_pair_on_one_close_is_relayed_with_its_words():
    refused = KeelError(WORDS, error_code="validation_error")
    refused.detail = {
        "code": "TOGETHER_DIFFERENT_DAILY_CLOSES",
        "closes": {RUN: "00:00", RUN_2: "04:00"},
    }
    with pytest.raises(KeelError) as raised:
        _call({"members": [RUN, RUN_2]}, Client(refused))
    assert str(raised.value).startswith(WORDS) or WORDS in str(raised.value)
    assert raised.value.detail["code"] == "TOGETHER_DIFFERENT_DAILY_CLOSES"
    assert raised.value.detail["closes"][RUN_2] == "04:00"


# ── Q-10911: a book read at a result's daily close ─────────────────────────────────────────────────────────────


def test_a_book_read_at_the_results_close_says_so():
    """The service read the book at 04:00 beside a ``1d@4h`` run (its member says ``daily_close``): one line names
    it, after the set's line. A book on the UTC day says nothing (control)."""
    answer = _echoing()({"members": [BOOK_A, RUN_2]})
    answer["members"][0]["daily_close"] = "04:00"
    lines = together_lines(answer)
    assert lines[0].startswith("Together as held")
    said = f"{BOOK_A} is read at its equity at 04:00 UTC each day, the daily close of the results beside it."
    assert said in lines
    plain = together_lines(_echoing()({"members": [BOOK_A, RUN_2]}))
    assert not any("is read at its equity" in line for line in plain)


def test_a_book_read_per_pair_names_each_close():
    answer = _apart()
    answer["members"][0].update(daily_close="00:00", read_at_closes=["04:00", "12:00"])
    lines = together_lines(answer)
    assert f"{BOOK_A} is read at its equity at 04:00 and 12:00 UTC each day, the daily close of the results beside it." in lines
    assert lines[0].startswith(WORDS)
