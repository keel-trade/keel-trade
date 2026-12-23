"""In Claude, the plans link reaches the study plan answer at a limit and the study-type and map-size walls
(R8W item 5; QD-102, taken under QD-110 as the coordinator's stated default).

Round 7 W2 (e) gave the studies refusal its plan facts (Q-9801), and left two gaps open: the plan answer at a limit
(``keel_research_plan``, ``run_allowed: false``) is a SUCCESS, so step 1's wall arm never read it; and the plan-time
walls for a study type the plan lacks and a map over the plan's size named their plans in words only, so the SDK's
one plan-limit reader found none. One path, reused, nothing new built for the copy:

* the plan answer: ``plans_link.planned_wall_facts`` reads the plans keel-api already serves as data on that answer
  (``plan_fit.findings[].more_plans``, exactly the plans each finding's wall names) and the studies count's reset
  (its ``limits[]`` entry), and ``_wall_line_for`` gives the same sentence and the same ``wall`` trigger as every other
  wall;
* the run: keel-api's ``not_runnable`` now serves ``plan``, ``plan_name`` and ``higher_plans`` on those two walls too
  (keel-api ``test_research_gated_wall_plan_facts.py``), which the SDK's research reader carries as ``more_plans``.

Every non-Claude client (the nine names of ``test_plans_link_claude.NEUTRAL_CLIENTS``) reads no URL on any of these.

Each plan arm drives the real server on the listed profile (``test_research_listed_strip._call``: the handler, the
envelope, the channel reducer, the adapter, the boundary) over a served body: the recorded staging plans
(``fixtures/cards/plan/plan-free-limit.json``, ``plan-map-wall.json``, read only) with the ``plan_fit`` keel-api's
``fit_finding`` serves today, and the study-type wall of ``test_research_other_template_way_on``.

SEEDS (each reversed by reversing the exact edit):
  * ``instruction_for`` without its ``planned_wall_facts`` arm -> the three Claude plan arms red; the run-time arms,
    the over-every-plan control and every neutral arm green.
  * ``serving_claude`` answering True for every client -> every neutral arm red.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest
from keel import plans_link

from tests import _plans_link_scenarios as scenarios
from tests.test_plans_link_claude import NEUTRAL_CLIENTS
from tests.test_research_listed_strip import _call
from tests.test_research_other_template_way_on import _remedy, _walled


PLANS = Path(__file__).parent / "fixtures" / "cards" / "plan"


def _wall_url() -> str:
    """The wall's plans link on the app this process links NOW (QD-120: its origin is ``KEEL_APP_URL``, which a hosted
    fixture sets), so it is read at assertion time, never at import. claude.ai's link (its ``utm_source``, ASQ-9)."""
    with plans_link.client_context(plans_link.CLAUDE_CLIENT_NAME):
        return plans_link.plans_url("wall")


def _finding(code: str, unit: str, names: list[str]) -> dict:
    return {"code": code, "unit": unit, "what": "…", "more_plans": names, "way": None}


def _recorded(name: str, finding: dict) -> dict:
    body = json.loads((PLANS / f"{name}.json").read_text())
    assert body["run_allowed"] is False and body["words"]["limit"]  # non-vacuity: a served wall
    body["plan_fit"] = {"fits": False, "findings": [finding]}
    return body


def _studies_used_up() -> dict:
    return _recorded(
        "plan-free-limit",
        _finding("STUDY_PLAN_STUDIES_LIMIT", "research_studies", ["Trader", "Quant", "Pro"]),
    )


def _map_over_plan(names: list[str] | None = None) -> dict:
    return _recorded(
        "plan-map-wall",
        _finding(
            "STUDY_PLAN_TOO_MANY_BACKTESTS",
            "research_backtests_max",
            ["Quant", "Pro"] if names is None else names,
        ),
    )


def _type_not_on_plan() -> dict:
    body = _walled(_remedy())
    body["plan_fit"] = {
        "fits": False,
        "findings": [
            _finding(
                "STUDY_PLAN_TEMPLATE_NOT_INCLUDED",
                "feature:research_template_entries",
                ["Trader", "Pro"],
            )
        ],
    }
    return body


PLAN_BODIES = {
    "studies_used_up": (_studies_used_up, "check"),
    "type_not_on_plan": (_type_not_on_plan, "entries"),
    "map_over_plan": (_map_over_plan, "map"),
}


def _plan(name: str, client: str | None):
    make, template = PLAN_BODIES[name]
    with plans_link.client_context(client):
        return _call("listed", "keel_research_plan", {"template": template}, make())


def _texts(result) -> list[str]:
    return [getattr(block, "text", "") or "" for block in result.content or []]


def _wire(result) -> str:
    return json.dumps(scenarios.wire(result))


@pytest.mark.parametrize("name", list(PLAN_BODIES))
def test_claude_reads_the_plans_link_on_a_plan_its_plan_does_not_run(name: str) -> None:
    result = _plan(name, "Claude")
    # Q-10610: once in each channel, the structured result's last talking point (no card draws talking points)
    last = result.structured_content["talking_points"][-1]
    assert last.endswith(_wall_url()), last
    assert "\n".join(_texts(result)).count(_wall_url()) == 1
    assert json.dumps(result.structured_content).count(_wall_url()) == 1
    assert plans_link.handed_over(result) == "wall"
    # the reset is said only where the count resets: the studies count, never a study type or a map's size
    assert ("after the reset" in last) is (name == "studies_used_up"), last
    assert (
        result.structured_content["run_allowed"] is False
    )  # the plan answer itself, not a refusal


def test_control_a_map_no_plan_runs_and_a_ready_plan_carry_no_link() -> None:
    from tests.test_research_listed_strip import _plan_body

    over = _map_over_plan(
        names=[]
    )  # keel-api's finding for a map over the largest map any plan runs
    with plans_link.client_context("Claude"):
        none_more = _call("listed", "keel_research_plan", {"template": "map"}, over)
        ready = _call("listed", "keel_research_plan", {"template": "check"}, _plan_body())
    for result in (none_more, ready):
        assert plans_link.handed_over(result) is None
        assert "settings?tab=billing" not in _wire(result) and "usekeel.io/pricing" not in _wire(
            result
        )


#: keel-api's run-time refusals of those two walls (``research_backend.not_runnable``, agent surface), as it now
#: serves them: the words unchanged, the plan facts added.
_HIGHER = [
    {"plan": "quant", "version": "v3", "name": "Quant"},
    {"plan": "pro", "version": "v3", "name": "Pro"},
]
TYPE_WALL = {
    "detail": {
        "code": "plan_feature_unavailable",
        "message": (
            "Signal studies are included on Quant and Pro. Trader runs the Check, which covers costs, delay and "
            "chance. Plans are changed in the Keel web app."
        ),
        "unit": "feature:research_template_signal",
        "plan": "trader",
        "plan_name": "Trader",
        "higher_plans": _HIGHER,
    }
}
MAP_WALL = {
    "detail": {
        "code": "quota_cap_reached",
        "message": (
            "This map has 384 settings; this plan runs maps of up to 25. Quant and Pro include more. Plans are "
            "changed in the Keel web app."
        ),
        "unit": "research_backtests_max",
        "plan": "trader",
        "plan_name": "Trader",
        "higher_plans": _HIGHER,
    }
}
RUN_ARGS = {"study_id": "stu_" + "a" * 26, "max_runs": 10}


@pytest.fixture
def run_walls(monkeypatch):
    monkeypatch.setitem(scenarios.WALLS, "type_run", ("keel_research_run", RUN_ARGS, TYPE_WALL))
    monkeypatch.setitem(scenarios.WALLS, "map_run", ("keel_research_run", RUN_ARGS, MAP_WALL))


@pytest.mark.parametrize("name", ["type_run", "map_run"])
def test_claude_reads_the_plans_link_at_the_run_of_either_wall(run_walls, name: str) -> None:
    envelope_json, result = scenarios.render(name, "Claude")
    assert "\n".join(_texts(result)).count(_wall_url()) == 1
    assert result.structured_content["talking_points"][-1].endswith(_wall_url())
    assert plans_link.handed_over(result) == "wall"
    detail = json.loads(envelope_json)["detail"]
    assert detail["more_plans"] == ["Quant", "Pro"] and "higher_plans" not in envelope_json


@pytest.mark.parametrize("client", NEUTRAL_CLIENTS, ids=repr)
def test_no_other_client_reads_a_plans_url_on_any_of_them(run_walls, client) -> None:
    results = [_plan(name, client) for name in PLAN_BODIES]
    results += [scenarios.render(name, client)[1] for name in ("type_run", "map_run")]
    for result in results:
        assert "settings?tab=billing" not in _wire(result) and "utm_" not in _wire(result)
        assert plans_link.handed_over(result) is None
    # ASQ-9 / O-2 (2026-12-21) replaced QD-106 here: ChatGPT and Codex read no other plan's name, in any of them
    # (the server's sentence naming them is taken out, keel.errors.without_other_plans); the own plan stays.
    for result in results:
        assert re.findall(r"\b(?:Quant|Pro|Starter)\b", _wire(result)) == [], _wire(result)[:400]
    envelope_json, _ = scenarios.render("type_run", client)
    assert "Trader runs the Check" in json.loads(envelope_json)["message"]
    # Control: claude.ai's connector reads the names on the same wall.
    envelope_json, _ = scenarios.render("type_run", "Claude")
    assert "Quant and Pro" in json.loads(envelope_json)["message"]


def test_the_facts_reader_reads_only_a_plan_that_may_not_run() -> None:
    body = _studies_used_up()
    facts = plans_link.planned_wall_facts(body)
    assert facts == {"more_plans": ["Trader", "Quant", "Pro"], "resets_at": "2026-12-18"}
    ready = copy.deepcopy(body) | {"run_allowed": True}
    assert plans_link.planned_wall_facts(ready) is None
    assert (
        plans_link.planned_wall_facts({"run_allowed": False}) is None
    )  # no plan id: not a plan answer
