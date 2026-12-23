"""Round 7 W2 (e), level 4 plan spec 04 §9.2: at the studies limit, Claude's answer carries the plans link the way
every other plan wall's does (QD-102), and ChatGPT reads the same limit facts with no link (QD-104).

keel-api's studies 403 now serves the facts every other wall serves (``plan``, ``plan_name``, ``higher_plans`` by
name, the count and the reset; ``research_backend.studies_plan_fields``, keel-api's
``test_research_studies_wall_plan_facts.py``). Nothing new is built here: the SDK's ONE plan-limit reader
(``keel.errors._plan_info`` -> ``more_plan_names``) now finds a higher plan, so ``keel.plans_link._wall_line`` gives the
same sentence and the same ``wall`` trigger it gives the backtest wall, at the same boundary call. The research reader
(``keel.errors._research_refusal``) carries the other plans as NAMES only (``more_plans``), as every other wall's
detail does, so no other plan's number reaches the agent.

Each arm drives the REAL ``keel_research_run`` handler (keel-api faked with the body it now serves at the plan-time
wall, copied from its output on 2026-12-16) through the REAL ``result_for_mode`` (``tests/_plans_link_scenarios``).

SEEDS (round 7 W2, each reversed by reversing the exact edit): ``_research_refusal``'s projection naming no plan
(``more_plans = []``) -> the Claude, ChatGPT and names-only arms red; ``_research_refusal`` keeping ``higher_plans``
(the filter back to ``k != "message"``) -> the names-only arm red, the link arms green. The no-link control (the top
plan, and the body before this change) stays green through both.
"""

from __future__ import annotations

import copy
import json

import pytest

from tests import _plans_link_scenarios as scenarios


#: keel-api's plan-time studies wall for a Free org at 2 of 2, as ``research_backend.not_runnable`` served it.
STUDIES_WALL: dict = {
    "detail": {
        "code": "quota_exhausted",
        "message": (
            "This study can't run yet, and nothing was charged. You have used 2 of 2 studies; they reset Dec 1. "
            "Planning, reading, saving and runs that reuse every result do not count. Saved as a Draft, this study "
            "can run from Dec 1. Trader, Quant and Pro include more. Plans are changed in the Keel web app."
        ),
        "unit": "research_studies",
        "used": 2,
        "limit": 2,
        "resets_at": "2026-12-01T00:00:00+00:00",
        "plan": "free",
        "plan_name": "Free",
        "higher_plans": [
            {"plan": "trader", "version": "v3", "name": "Trader"},
            {"plan": "quant", "version": "v3", "name": "Quant"},
            {"plan": "pro", "version": "v3", "name": "Pro"},
        ],
        "remedy": {"kind": "save_for_reset", "resets_at": "2026-12-01T00:00:00Z"},
    }
}

ARGS = {"study_id": "stu_" + "a" * 26, "max_runs": 10}


def _top_plan_wall() -> dict:
    body = copy.deepcopy(STUDIES_WALL)
    body["detail"].update(
        plan="pro",
        plan_name="Pro",
        higher_plans=[],
        used=400,
        limit=400,
        message="This study can't run yet, and nothing was charged. You have used 400 of 400 studies; they reset "
        "Dec 1.",
    )
    return body


@pytest.fixture
def walls(monkeypatch):
    monkeypatch.setitem(scenarios.WALLS, "studies_now", ("keel_research_run", ARGS, STUDIES_WALL))
    monkeypatch.setitem(
        scenarios.WALLS, "studies_top", ("keel_research_run", ARGS, _top_plan_wall())
    )
    monkeypatch.setitem(
        scenarios.WALLS, "studies_before", ("keel_research_run", ARGS, scenarios.RESEARCH_WALL)
    )


def _texts(result) -> list[str]:
    return [getattr(block, "text", "") for block in result.content]


def test_claude_reads_the_plans_link_as_at_the_backtest_wall(walls) -> None:
    from keel import plans_link

    envelope_json, result = scenarios.render("studies_now", "Claude")
    with plans_link.client_context("Claude"):
        line = plans_link.instruction_for(json.loads(envelope_json))
    assert line is not None and "utm_content=wall" in line, line
    # the same path: the backtest wall's sentence, word for word, with a reset to name; once in the text and once
    # as the structured result's last talking point (Q-10610: the channel Claude Code's model reads)
    _, backtest = scenarios.render("wall_backtest", "Claude")
    for got in (backtest, result):
        assert "\n".join(_texts(got)).count(line) == 1
        assert got.structured_content["talking_points"][-1] == line
    assert plans_link.handed_over(result) == "wall"
    assert "after the reset" in line  # the reset template, read from the served resets_at


def test_chatgpt_reads_the_same_limit_facts_and_no_link(walls) -> None:
    envelope_json, result = scenarios.render("studies_now", "ChatGPT")
    texts = " ".join(_texts(result))
    assert "settings?tab=billing" not in texts and "utm_" not in texts
    envelope = json.loads(envelope_json)
    detail = envelope["detail"]
    assert (detail["used"], detail["limit"]) == (2, 2) and detail["resets_at"].startswith(
        "2026-12-01"
    )
    # ASQ-9 / O-2 (2026-12-21): ChatGPT's limit answer names no other plan, in the data or the words; the count,
    # the reset and the Draft stay (the server's sentence naming the plans is taken out, errors.without_other_plans).
    assert detail["more_plans"] == []
    assert "Trader" not in envelope["message"] and "Plans are changed" not in envelope["message"]
    assert (
        "You have used 2 of 2 studies" in envelope["message"]
        and "Saved as a Draft" in envelope["message"]
    )
    # the suggestion is a fact (QD-103): the reset and what is left; it no longer says the message names plans
    assert envelope["what_was_expected"].startswith(
        "Plan limit; the allowance resets Dec 1 and 0 of 2 are left"
    )
    assert "which plans include more" not in envelope["what_was_expected"]


def test_the_other_plans_ride_as_names_only(walls) -> None:
    envelope_json, result = scenarios.render("studies_now", "Claude")
    assert "higher_plans" not in envelope_json
    assert json.loads(envelope_json)["detail"]["more_plans"] == ["Trader", "Quant", "Pro"]
    assert "higher_plans" not in json.dumps(scenarios.wire(result))


def test_control_a_wall_that_names_no_higher_plan_gets_no_link(walls) -> None:
    from keel import plans_link

    for name in (
        "studies_top",
        "studies_before",
    ):  # the top plan; a server that named none (never guessed)
        envelope_json, result = scenarios.render(name, "Claude")
        with plans_link.client_context("Claude"):
            assert plans_link.instruction_for(json.loads(envelope_json)) is None, name
        assert plans_link.handed_over(result) is None, name
