"""RL-96 (founder, 2026-12-02; Q-8732): "Strategy = how it trades; study = the test." keel_research_plan's
``delay``, ``exposure_multiple`` and ``vol_cap`` stay listed (removing one breaks a frozen connector, R-25), and each
says to leave it out and where the test lives instead: the strategy (fork it and change its own setting, or map that
setting), and for timing the Check's late rows. Was AUDIT-3 S3's "Act this many days late: <the catalog's range>".

Seeded red (reversed by reversing the edit): the old "Act this many days late: ..." delay words red the first arm.
Control: another parameter's words are unchanged.
"""

from __future__ import annotations

from keel.tools.outcomes import _output_schemas as s


STRATEGY_SETTINGS = ("delay", "exposure_multiple", "vol_cap")


def test_the_strategy_settings_say_leave_out_and_point_at_the_strategy() -> None:
    words = {k: s._PLAN_WORDS[k] for k in STRATEGY_SETTINGS}
    assert len(words) == 3  # non-vacuity: all three are still listed (R-25)
    for key, said in words.items():
        # Review C (2026-12-21, the scanner list): "Leave out: …" read as an order; the fact is that it is not a
        # study's input.
        assert said.startswith("Not a study input: "), key
        assert "strategy" in said, key
        assert "Act this many" not in said and "as a fraction a year" not in said, key
    assert "late rows" in words["delay"]  # timing: the Check already measures it
    for key in ("exposure_multiple", "vol_cap"):
        assert "fork the strategy" in words[key] and "map" in words[key], key
    # the direct run's copy follows the plan's words
    assert s._RUN_WORDS["delay"] == f"Direct run: n{s._PLAN_WORDS['delay'][1:]}"


def test_control_other_words_unchanged() -> None:
    assert (
        s._PLAN_WORDS["split"] == "A date that divides the days into before and after (YYYY-MM-DD)."
    )
