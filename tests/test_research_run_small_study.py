"""A direct run sent without ``max_runs`` runs a small study (research spec 14 SC-12, §3.8, item 7; Q-8791's batch).

ChatGPT agents start from ``keel_research_run``, never from the planning tool (production, 2026-11-23 to 26: 0 of 25
research calls planned). Since Q-8430 a direct run without ``max_runs`` answers with the plan; a guessed low
``max_runs`` is still refused (seen 2026-12-03 00:08). Now a study at or under the size the app previews without
asking (keel-api serves it: 20 runs, 60 seconds) that is ready and within the allowance runs by the plan just made;
anything larger, not ready, over the allowance or planned by a keel-api that does not serve the size answers with
its plan, as before. ``max_runs`` keeps its meaning when sent.

SEED (reversed by reversing the edit, 2026-12-03): ``runs_unasked`` returning False (the tree before) -> the three
small-study arms red; the eight plan-answer arms, the ``max_runs`` control and the words arm stay green (10).
"""

from __future__ import annotations

import pytest
from keel.tools.outcomes import OUTCOMES, research_run

from tests.test_research_tools import _FORM, FakeClient, _ctx, _study


def _plan(to_run: int = 20, after: int = 0, seconds: float = 60.0, **over) -> dict:
    plan = {
        "plan_id": "pln_a",
        "run_allowed": True,
        "study": {
            "title": "Check of Momentum rotation",
            "kind_label": {"name": "Check a strategy"},
        },
        "words": {"work": f"{to_run} runs"},
        "runs": {"to_run": to_run, "after": after, "reused": 0},
        "estimate": {"seconds_high": seconds},
        "preview": {"auto": False, "auto_preview_max_runs": 20, "auto_preview_max_seconds": 60.0},
        "allowance": {"within_allowance": True},
        "links": {"app": "https://app.usekeel.io/research"},
    }
    plan.update(over)
    return plan


def _call(plan: dict, **args):
    client = FakeClient(
        {("post", "/v1/research/plans"): plan, ("post", "/v1/research/runs"): _study("running")}
    )
    result = OUTCOMES["keel_research_run"].handler({**_FORM, "wait": False, **args}, _ctx(client))
    return client, result


@pytest.mark.parametrize("to_run,after,seconds", [(20, 0, 60.0), (1, 0, 2.5), (14, 6, 59.0)])
def test_a_small_study_runs_by_the_plan_just_made(to_run, after, seconds) -> None:
    client, result = _call(_plan(to_run, after, seconds))
    assert [c[:2] for c in client.calls] == [
        ("post", "/v1/research/plans"),
        ("post", "/v1/research/runs"),
    ]
    assert client.calls[0][2]["json"] == _FORM  # the plan of the form as sent
    assert client.calls[1][2]["json"] == {"plan_id": "pln_a"}  # run by its id, sent alone
    assert result.extra["view"]["mode"] == "run"


@pytest.mark.parametrize(
    "why,plan",
    [
        ("21 runs", _plan(21)),
        ("runs after the first count", _plan(15, 6)),
        ("over 60 seconds", _plan(5, 0, 60.01)),
        ("over the allowance", _plan(allowance={"within_allowance": False})),
        ("not ready: the plan does not run it", _plan(run_allowed=False)),
        ("not ready: keel-api says so", _plan(ready=False)),
        ("an older keel-api serves no preview size", _plan(preview={"auto": False})),
        ("no estimate", _plan(estimate={})),
    ],
)
def test_anything_else_answers_with_its_plan_as_before(why: str, plan: dict) -> None:
    client, result = _call(plan)
    assert [c[:2] for c in client.calls] == [("post", "/v1/research/plans")], (
        why
    )  # nothing submitted
    view = result.extra["view"]
    assert (view["mode"], view["size"]) == ("plan", "receipt"), why
    assert view["markdown"].startswith(research_run.PLANNED_NOT_RUN + "\n"), why


def test_control_max_runs_keeps_its_meaning_when_sent() -> None:
    client, _ = _call(_plan(1), max_runs=5)
    assert [c[:2] for c in client.calls] == [("post", "/v1/research/runs")]
    assert client.calls[0][2]["json"] == {"plan": _FORM, "max_runs": 5}


def test_the_words_say_it_and_fit_their_budgets() -> None:
    assert "with no max_runs a small study runs." in research_run.LISTED_DESCRIPTION
    # 600 since agent-surface-quality (lane R's item 4; ``test_listed_screens`` holds the same figure): it was 255.
    assert len(research_run.LISTED_DESCRIPTION) <= 600
    words = research_run.PROPERTIES["max_runs"]["description"]
    assert "Without it a small study runs, and a larger one answers with its plan." in words
    assert 20 <= len(words) <= 320
