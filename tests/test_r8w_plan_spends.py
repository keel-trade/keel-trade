"""A study plan offered in ``more`` says planning spends nothing (R8W item 4; host walk 2026-12-16b, claude.ai P1).

After a backtest, Opus closed with "Want me to plan one and show you what it would use from your allowance before
running it?". A study plan spends nothing (``research.words._FREE_ACTIONS``: "Planning, reading, saving and runs that
reuse every result do not count."), but nothing the agent had read said so: the run's answer offered the Check's plan
call in ``more`` with only what the Check adds, and the hosted words beside it (the RESEARCH instruction line and
``keel_research_plan``'s description, frozen hosted text under QD-85) say a plan states "what it spends" before
``keel_research_run`` runs it, which reads as a preview that needs a yes. Every ``more`` entry that offers a study plan
now says it as a fact (:data:`_backtest_view.PLAN_SPENDS_WORDS`). Level 1 only (``more`` exists only there).

SEED (reversed by reversing the edit): ``more_entry`` without its ``keel_research_plan`` branch -> the Check arm and
the text-line arm red; the control (a summarize entry) stays green.
"""

from __future__ import annotations

from keel.tools.outcomes import _channels, _toolsets
from keel.tools.outcomes._backtest_view import PLAN_SPENDS_WORDS, check_more, more_entry


STRATEGY = "str_01m9xwdkz153cwk5qcv57sshzm"


def test_the_check_plan_entry_says_planning_spends_nothing():
    with _toolsets.research_served_context(True):
        entry = check_more(STRATEGY, 3, tried={"configs": 2})
    assert entry is not None and entry["tool"] == "keel_research_plan"
    assert entry["adds"].endswith(f"({PLAN_SPENDS_WORDS})")
    assert "the Sharpe discounted for the 2 configs tried" in entry["adds"]
    assert PLAN_SPENDS_WORDS.startswith("planning spends nothing")


def test_the_text_line_the_model_reads_carries_it():
    """claude.ai's model reads only the text block: the run's level 1 `more` line."""
    with _toolsets.research_served_context(True):
        entry = check_more(STRATEGY, 3)
    lines = _channels.level1_lines({"more": [entry]}, "backtest")
    (more,) = [line for line in lines if line.startswith("more: ")]
    assert PLAN_SPENDS_WORDS in more


def test_control_another_read_says_nothing_of_spending():
    entry = more_entry("keel_backtest_summarize", {"backtest_id": "btr_x"}, "its P&L by source")
    assert entry["adds"] == "its P&L by source"
