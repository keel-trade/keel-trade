"""A plan the account's plan does not run leads with the finding, and every plan answer says ``ready`` (research
spec 14 SC-3, SC-4, §3.3 "Not on this plan", §3.6; Q-8790).

Staging, 2026-12-03: a study type the plan lacks returned ``Plan · Map a strategy's settings · …`` with its runs, its
count and its steps, and the Check call and the plans came last. A per-plan bound is served as a plan by design (04
§2.2, so the app can draw it with its locked rows), and ``plan_text`` wrote the plan first because it was written for
the app's reading order. The answer now reads, in order: the served wall, the way forward with its call, ONE line for
the plan Keel worked out, then ``View in Keel``. No Steps line and no allowance line. ``structuredContent`` carries
``ready: false``, the served ``plan_fit`` and ``next`` (the in-plan call), the one channel ChatGPT keeps.

Each arm drives the real server on the listed profile over a served body (``test_research_listed_strip._call``).

SEEDS (each reversed by reversing the edit, md5 checked, 2026-12-03):
  * ``plan_text`` without its walled branch -> the five finding arms red (the answer leads "Plan · …" again); the
    ready control and the ``plan_ready`` arm stay green.
  * ``plan_result`` without ``ready`` -> the four arms that read ``structuredContent.ready`` red; the served
    ``plan_fit`` arm (keel-api's own ``ready``), the no-call arm and the ``plan_ready`` arm stay green.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tests.test_research_listed_strip import _call, _plan_body
from tests.test_research_other_template_way_on import CALL, SAME, SUBJECT, WALL, _remedy, _walled


PLANS = Path(__file__).parent / "fixtures" / "cards" / "plan"
LINK = "View in Keel: "
PLAN_FIT = {
    "fits": False,
    "findings": [
        {
            "code": "STUDY_PLAN_TEMPLATE_NOT_INCLUDED",
            "unit": "feature:research_template_entries",
            "what": WALL,
            "more_plans": ["Trader", "Pro"],
            "way": {
                "words": SAME,
                "call": {
                    "tool": "keel_research_plan",
                    "args": {"template": "check", "subjects": [SUBJECT]},
                },
            },
        }
    ],
}


def _text(result) -> list[str]:
    """The answer's lines as the model reads them, after the card preface every card-backed result opens with."""
    from keel.tools.outcomes._mcp_adapter import CARD_SHOWN_LINE

    text = "\n".join(getattr(b, "text", "") or "" for b in result.content or [])
    return text.removeprefix(CARD_SHOWN_LINE).lstrip("\n").splitlines()


def _plan(body: dict, template: str = "entries"):
    return _call("listed", "keel_research_plan", {"template": template}, body)


def _planned_line(body: dict) -> str:
    return (
        f"Planned, not run here: {body['study']['kind_label']['name']} · {body['study']['title']} · "
        f"{body['words']['work']}"
    )


def test_a_study_type_the_plan_lacks_leads_with_the_wall_then_the_call() -> None:
    body = _walled(_remedy())
    result = _plan(body)
    lines = _text(result)
    assert lines[:3] == [WALL, f"{SAME} {CALL} plans it.", _planned_line(body)]
    assert lines[3].startswith(LINK) and len(lines) == 4
    structured = result.structured_content
    assert structured["ready"] is False and structured["run_allowed"] is False
    assert structured["next"] == f"{SAME} {CALL} plans it."
    assert getattr(result, "is_error", False) is False


def test_a_served_plan_fit_is_the_finding_and_rides_structured_content() -> None:
    """keel-api's ``plan_fit`` (spec 14 §3.2) is the way forward when served, and is passed through as served."""
    body = _walled(
        _remedy(form=False, words=None)
    )  # the limit's own remedy says nothing: the finding does
    body["plan_fit"], body["ready"] = copy.deepcopy(PLAN_FIT), False
    result = _plan(body)
    assert _text(result)[:3] == [WALL, f"{SAME} {CALL} plans it.", _planned_line(body)]
    structured = result.structured_content
    assert structured["plan_fit"] == PLAN_FIT and structured["ready"] is False
    assert structured["next"] == f"{SAME} {CALL} plans it."


def test_a_finding_with_no_call_says_its_sentence_and_names_no_next() -> None:
    words = "A Check needs exactly one strategy, so your plan has no study of this signal."
    body = _walled(_remedy(form=False, words=words))
    result = _plan(body)
    assert _text(result)[:3] == [WALL, words, _planned_line(body)]
    assert "next" not in result.structured_content


@pytest.mark.parametrize("fixture", ["plan-map-wall", "plan-free-limit"])
def test_a_map_over_the_plans_size_and_studies_used_up_take_the_same_shape(fixture: str) -> None:
    """The recorded staging plans: a map over the plan's size, and a study count that is used up. The served wall
    leads, the one planned line follows; no Steps line, no allowance line, no issue line said again."""
    body = json.loads((PLANS / f"{fixture}.json").read_text())
    assert body["run_allowed"] is False and body["words"]["limit"]  # non-vacuity: a served wall
    assert (
        body["steps"] and body["words"]["allowance"]
    )  # ... and the lines that no longer follow it
    result = _plan(body, template="map" if "map" in fixture else "check")
    lines = _text(result)
    assert lines[0] == body["words"]["limit"]
    assert lines[1] == _planned_line(body) and lines[2].startswith(LINK) and len(lines) == 3
    said = "\n".join(lines)
    assert "Steps (" not in said and body["words"]["allowance"] not in said
    assert result.structured_content["ready"] is False and "next" not in result.structured_content


def test_control_a_ready_plan_reads_as_before_and_says_ready() -> None:
    """Control: a plan that runs still leads "Plan · …", keeps its Steps line and ends on the run call; ``ready`` is
    true and ``next`` is the run call (Q-8430)."""
    body = _plan_body()
    result = _plan(body, template="check")
    lines = _text(result)
    assert lines[0].startswith("Plan · Check a strategy · ")
    assert any(line.startswith("Steps (") for line in lines)
    run = f'keel_research_run(plan_id="{body["plan_id"]}") runs this plan.'
    assert lines[-2] == run and lines[-1].startswith(LINK)
    structured = result.structured_content
    assert structured["ready"] is True and structured["next"] == run
    assert not any(line.startswith("Planned, not run here") for line in lines)


def test_ready_is_the_served_field_when_keel_api_says_it() -> None:
    from keel.tools.outcomes._research_view import plan_next, plan_ready

    body = _plan_body()
    assert (
        plan_ready(body) is True
    )  # derived: run_allowed and no error issue (its notes are warnings)
    assert (
        plan_ready({**body, "ready": False}) is False
        and plan_next({**body, "ready": False}) is None
    )
    errored = {**body, "issues": [{"code": "STUDY_X", "severity": "error", "message": "m"}]}
    assert plan_ready(errored) is False
    # an issue that names no severity on a served plan is not an error (a stored-result note)
    assert plan_ready({**body, "issues": [{"code": "STUDY_PLAN_STORED_EXPIRED", "message": "m"}]})
    assert plan_ready({**body, "run_allowed": False}) is False
