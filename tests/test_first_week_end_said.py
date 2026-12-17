"""The first-week backtests' end date is said wherever the count that includes them is (Q-10612).

Level 4 baseline product defect 3: ``keel_account_status`` said "40 of 40 backtest runs (20 plus your first-week 20)
left this month; they reset Sat 16 Jan" and ``keel_plan_usage`` "0 of 40 used on Free (20 plus your first-week 20);
resets to 20 on Jan 16", while the served ``first_week.ends_at`` was Dec 24. Five agents passed on "40 this month".
Each surface now adds one fact after the count: "The first-week 20 end on Dec 24, leaving 20 until the reset."
(the words level 1's ``status.plan_words`` already used, ``status._first_week_end``, which says nothing more once
the line carries the date).

CONTROLS: a first week with nothing left (spent first, so its end changes nothing), a bonus that runs past the
reset (the pre-v3 clause already names its date) and a block with no first week say nothing more.
"""

from __future__ import annotations

import copy

import pytest
from keel.errors import assert_plan_copy
from keel.tools.outcomes import _status_view, backtest_run, plan_status


RESETS_AT = "2027-01-16T02:19:18Z"
ENDS_AT = "2026-12-24T02:19:18Z"
SENTENCE = "The first-week 20 end on Dec 24, leaving 20 until the reset."

BLOCK = {
    "unit": "backtest_runs",
    "label": "backtests",
    "limit": 40,
    "used": 0,
    "remaining": 40,
    "period": "30d",
    "resets_at": RESETS_AT,
    "plan": "free",
    "plan_name": "Free",
    "first_week": {
        "granted": 20,
        "remaining": 20,
        "ends_at": ENDS_AT,
        "then_remaining": 20,
        "then_limit": 20,
    },
    "more_plans": ["Trader", "Quant", "Pro"],
}


def _spent(block: dict) -> dict:
    """38 of 40 used, the first week spent first: its end leaves the same 2."""
    out = copy.deepcopy(block)
    out.update(used=38, remaining=2)
    out["first_week"].update(remaining=0, then_remaining=2)
    return out


def _past_reset(block: dict) -> dict:
    out = copy.deepcopy(block)
    out["first_week"]["ends_at"] = "2027-02-01T00:00:00Z"
    return out


def _bare(block: dict) -> dict:
    out = copy.deepcopy(block)
    del out["first_week"]
    return out


def _entry(block: dict) -> dict:
    """The block as ``/v1/entitlements`` summarises it (what ``keel_account_status`` reads)."""
    return {
        "unit": block["unit"],
        "granted": block["limit"],
        "spent": block["used"],
        "available": block["remaining"],
        "period": block["period"],
        "resets_at": block["resets_at"],
        **({"first_week": block["first_week"]} if "first_week" in block else {}),
    }


def _plan_usage_line(block: dict) -> str:
    return plan_status._metered_line(block, "Free")


def _status_line(block: dict) -> str:
    return _status_view.quota_sentences([_entry(block)])


def _notice(block: dict) -> str:
    return backtest_run._quota_envelope_fields([block])["quota_notice"]


SURFACES = {"plan_usage": _plan_usage_line, "account_status": _status_line, "quota_notice": _notice}


@pytest.mark.parametrize("surface", SURFACES)
def test_the_end_date_follows_the_count(surface):
    text = SURFACES[surface](BLOCK)
    assert text.count(SENTENCE) == 1, text
    assert "(20 plus your first-week 20)" in text, text  # non-vacuity: the count the fact belongs to is there
    assert text.index("(20 plus your first-week 20)") < text.index(SENTENCE), text
    assert assert_plan_copy(text) == text  # no price, pitch or expiry urgency


def test_the_notice_keeps_its_more_clause_last():
    text = _notice(BLOCK)
    near = _notice(_spent(BLOCK))
    assert near.endswith("Trader, Quant and Pro include more."), near  # the warn tier names the plans
    assert text.endswith(SENTENCE), text  # 0 of 40 used: no tier, no more clause, the fact closes it


@pytest.mark.parametrize("surface", SURFACES)
@pytest.mark.parametrize("make", [_spent, _past_reset, _bare], ids=["spent", "past_reset", "none"])
def test_control_nothing_more_where_the_end_changes_nothing_or_is_said(surface, make):
    text = SURFACES[surface](make(BLOCK))
    assert "first-week 20 end" not in text and "leaving" not in text, text


def test_the_end_alone_when_the_server_sends_no_then_pot():
    block = copy.deepcopy(BLOCK)
    for key in ("then_remaining", "then_limit"):
        del block["first_week"][key]
    assert "The first-week 20 end on Dec 24." in _plan_usage_line(block)
