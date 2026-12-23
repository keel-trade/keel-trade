"""The wall of a grid the account's plan lacks tells the agent what exists and what runs instead (agent-surface-quality
D5; ASQ-14; spec 01 §3 "Plan limits").

Grids stay off Free (ASQ-14). Until now a settings map on Free read "Settings maps are included on Trader, Quant and
Pro. Free runs the Check, ..." and no answer a sweeping agent read named ``set`` (usage review report I §2.5: 95 orgs
ran four or more one-off strategies in a session). At the wall of a settings map, and of the Check's nearby settings
and re-pick, the model now reads: grids exist, they are not part of this account's plan, asking again is refused the
same way, and one setting per backtest runs instead (``set`` on ``keel_backtest_run``, then
``keel_backtest_compare``). Two places carry it: the refusal's suggestion (``errors.quota_suggestion``, read by the
model on every host) and a study plan's answer at the wall (``_research_view.plan_text``).

The person's wall (the message, its talking points and card) is unchanged: it is platform_auth's twin, which the web
app also draws, and a person has no ``set`` (``tests/test_limit_copy.py`` pins it wall for wall).

SEEDS (run 2026-12-21, each reversed by reversing the exact edit): (a) drop the grid block in
``errors.quota_suggestion`` -> the suggestion arms red, the non-grid controls stay green; (b) drop the
``grid_wall_line`` append in ``plan_text`` -> the plan-answer arm reds, its order control stays green.
"""

from __future__ import annotations

import re

import pytest
from keel import limit_copy as lc
from keel.errors import assert_plan_copy, quota_suggestion, quota_wall_lines
from keel.tools.outcomes import _research_view as rv


GRIDS = ("feature:research_template_map", "feature:research_repick")
PLAN_NAMES = re.compile(r"\b(Free|Starter|Trader|Quant|Pro)\b")


def _feature_wall(unit: str) -> dict:
    return {
        "code": "plan_feature_unavailable",
        "unit": unit,
        "kind": "feature",
        "plan": {"name": "Free"},
        "higher_plans": [{"name": "Trader"}, {"name": "Quant"}, {"name": "Pro"}],
    }


@pytest.mark.parametrize("unit", GRIDS)
def test_a_grid_wall_suggestion_says_it_exists_is_not_on_this_plan_and_set_runs_instead(
    unit: str,
) -> None:
    said = quota_suggestion(_feature_wall(unit))
    assert said.startswith(
        "Plan limit; on this plan the same call is refused the same way."
    )  # the retry fact
    assert "are not part of this account's plan." in said and "grid" in said
    assert (
        lc.GRID_INSTEAD in said
        and "`set` on keel_backtest_run" in said
        and "keel_backtest_compare" in said
    )
    assert assert_plan_copy(said) == said
    assert "upgrade" not in said.lower()


@pytest.mark.parametrize("unit", GRIDS)
def test_the_grid_sentences_name_no_plan(unit: str) -> None:
    """Plan names and the plans link ride the wall's own lines and the per-host mechanism (O-2: none on ChatGPT); the
    grid sentences read the same on every host."""
    words = lc.grid_wall_words(unit)
    assert words is not None and lc.GRID_RETRY in words  # non-vacuity
    assert PLAN_NAMES.search(words) is None, words


@pytest.mark.parametrize(
    "unit",
    ["feature:research_template_signal", "feature:research_template_compare", "backtest_runs"],
)
def test_control_a_wall_that_is_not_a_grid_says_nothing_of_set(unit: str) -> None:
    info = _feature_wall(unit)
    if unit == "backtest_runs":
        info = {
            "code": "quota_exhausted",
            "unit": unit,
            "limit": 20,
            "used": 20,
            "plan": {"name": "Free"},
            "resets_at": "2027-01-05T00:00:00Z",
        }
    said = quota_suggestion(info)
    assert said.startswith("Plan limit")  # non-vacuity: a wall suggestion was rendered
    assert "keel_backtest_run" not in said and lc.grid_wall_words(unit) is None


def test_the_persons_wall_is_unchanged_and_names_no_tool() -> None:
    lines = quota_wall_lines(_feature_wall("feature:research_template_map"))
    assert (
        lines[0] == "Settings maps are included on Trader, Quant and Pro."
    )  # non-vacuity: the wall rendered
    assert not any("keel_" in line or "`set`" in line for line in lines)


WALL = (
    "Settings maps are included on Trader, Quant and Pro. Free runs the Check, which covers costs, delay and "
    "chance. Plans are changed in the Keel web app."
)


def _plan(unit: str) -> dict:
    return {
        "plan_id": "pln_x",
        "study": {"kind_label": {"name": "Map a strategy's settings"}, "title": "t"},
        "words": {"work": "28 runs", "limit": WALL},
        "run_allowed": False,
        "steps": [
            {
                "id": "map",
                "label": "Every setting",
                "to_run": 1,
                "runnable": False,
                "locked": {"unit": unit, "words": "x", "more": "Trader, Quant and Pro"},
            }
        ],
        "limits": [{"moment": "template_gate", "unit": unit, "steps": ["map"]}],
        "links": {"app": "https://app.usekeel.io/research"},
    }


def test_a_study_plan_at_a_grid_wall_says_set_runs_instead() -> None:
    lines = rv.plan_text(_plan("feature:research_template_map")).splitlines()
    assert lines[0] == WALL  # the served wall still leads
    grid = lc.grid_wall_words("feature:research_template_map")
    assert grid in lines and lc.GRID_RETRY in grid


def test_control_a_study_plan_at_another_wall_carries_no_grid_line() -> None:
    text = rv.plan_text(_plan("feature:research_template_signal"))
    assert text.splitlines()[0] == WALL  # non-vacuity: the wall answer rendered
    assert "keel_backtest_run" not in text
