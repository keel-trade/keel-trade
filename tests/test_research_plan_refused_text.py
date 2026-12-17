"""Q-8761 (agent-tool audit plan-text fix): a plan step the plan already knows is refused reads its served words.

keel-api serves ``steps[].refused`` (D-261's stored refusal, Q-8740's known one) and the card draws its words
(``card-study.js`` ``renderPlan``: ``locked.words || refused.words || s.words``), while ``plan_text`` printed the step as
"…: reused". Now the text prints the step's served words, as the card does.

SEED (reversed by reversing the exact edit in ``_research_view.plan_text``): drop the ``refused`` arm -> the two refused
arms red ("Random books of the same size: reused"); the reused control and the card-source arm stay green.
Non-vacuity: the recorded plan carries exactly one refused step and at least one reused step without one.
"""

from __future__ import annotations

import json
from pathlib import Path

from keel.tools.outcomes import _research_view as rv


FIXTURE = Path(__file__).parent / "fixtures" / "cards" / "plan" / "plan-check.json"
CARD = Path(rv.__file__).resolve().parents[2] / "widgets" / "assets" / "card-study.js"


def _steps_line(env: dict) -> str:
    return next(line for line in rv.plan_text(env).splitlines() if line.startswith("Steps ("))


def test_a_recorded_plans_refused_step_reads_its_served_words() -> None:
    env = json.loads(FIXTURE.read_text())
    refused = [s for s in env["steps"] if s.get("refused")]
    assert (
        len(refused) == 1 and refused[0]["to_run"] == 0
    )  # non-vacuity: the recorded D-261 refusal
    step = refused[0]
    parts = _steps_line(env).split(": ", 1)[1].split(" · ")
    said = rv._clause(step["refused"]["words"])
    assert f"{step['label']}: {said}" in parts, parts
    assert f"{step['label']}: reused" not in parts


def test_a_known_refusal_reads_its_words_and_another_step_still_reads_reused() -> None:
    words = "This study's coins weren't picked by trading volume, so there are no 2 most traded to keep."
    env = {
        "study": {"kind_label": {"name": "Check a strategy"}, "title": "t"},
        "words": {"work": "2 runs, 1 doesn't apply"},
        "run_allowed": True,
        "plan_id": "pln_x",
        "steps": [
            {"id": "base", "label": "The backtest", "to_run": 2, "runnable": True},
            {
                "id": "top",
                "label": "Only the most traded coins",
                "to_run": 0,
                "runnable": True,
                "refused": {"code": "STUDY_STEP_NOT_APPLICABLE", "words": words},
            },
            {"id": "ahead", "label": "A year ahead, resampled", "to_run": 0, "runnable": True},
        ],
        "links": {"app": "https://app.usekeel.io/research"},
    }
    assert _steps_line(env) == (
        "Steps (3): The backtest: 2 runs · Only the most traded coins: "
        + words.rstrip(".")
        + " · A year ahead, resampled: reused"
    )


def test_control_a_reused_step_with_no_refusal_still_reads_reused() -> None:
    env = json.loads(FIXTURE.read_text())
    plain = [
        s
        for s in env["steps"]
        if not s.get("refused") and not s.get("to_run") and s.get("runnable", True)
    ]
    assert plain  # non-vacuity
    parts = _steps_line(env).split(": ", 1)[1].split(" · ")
    for s in plain:
        assert f"{s['label']}: reused" in parts


def test_the_card_draws_the_same_served_words() -> None:
    """The card's plan rows read ``refused.words`` after a lock's words (one served string, two surfaces)."""
    src = CARD.read_text()
    assert "(s.refused && (s.refused.words || s.refused.message))" in src
