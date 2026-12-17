"""Q-10946 (level 4 L4-05t): a study plan's text said "adds 24 versions tried" and nothing of what it means; the
plan's ``versions_tried.why`` was served "" and read by no surface. keel-api now serves the reason
(``research.words.versions_tried_why``) and ``plan_text`` prints it as served, on the line after the work line, on the
CLI and in the model's text (one renderer).

SEED (recorded in the commit, reversed by reversing the edit): ``plan_text`` not reading ``versions_tried.why`` reds
the served arm. Controls: a plan served an empty reason (an older keel-api, level 1 off, a plan that adds none) prints
today's lines exactly, and a plan the account's plan does not run (the wall) prints no reason.
"""

from __future__ import annotations

from keel.tools.outcomes._research_view import plan_text


WORK = "45 runs, 1 reused · about 1 to 2 min, in the background · adds 24 versions tried"
WHY = (
    "Versions tried counts each version of the strategy a study evaluates that no study before it did, such as each "
    "setting of a map. The Sharpe discounted for versions tried allows for all of them, in this study and in the "
    "strategy's later ones: the more versions tried, the more a best result is discounted for luck."
)


def _env(why: str, **extra) -> dict:
    return {
        "study": {"title": "Momentum check", "kind_label": {"key": "check", "name": "Check"}},
        "writes": "a new study, version 1",
        "words": {"work": WORK, **extra.pop("words", {})},
        "versions_tried": {"family": "fam_a", "before": 3, "added": 24, "why": why},
        "steps": [{"id": "costs", "label": "Twice the costs", "to_run": 2, "runnable": True}],
        "run_allowed": True,
        "plan_id": "pln_x",
        "links": {"app": "https://app.example.test/research/new?plan=pln_x"},
        **extra,
    }


def test_the_served_reason_follows_the_work_line() -> None:
    lines = plan_text(_env(WHY)).splitlines()
    i = lines.index(WORK)
    assert lines[i + 1] == WHY
    assert sum(line == WHY for line in lines) == 1  # said once


def test_control_an_empty_reason_prints_todays_lines() -> None:
    lines = plan_text(_env("")).splitlines()
    i = lines.index(WORK)
    assert not lines[i + 1].startswith("Versions tried counts")
    assert plan_text(_env("")) == plan_text({**_env(""), "versions_tried": {"added": 24}})


def test_control_a_plan_this_account_cannot_run_prints_no_reason() -> None:
    walled = _env(WHY, run_allowed=False, words={"limit": "Settings maps aren't included in this account's plan."})
    assert WHY not in plan_text(walled)
