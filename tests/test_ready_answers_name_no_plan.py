"""Q-9811 (mcp-conversion D-15, "Not on a ready answer"; QD-106 as it stands): plan names on an agent answer only at or
near a limit, on every client.

QD-106: every client reads the plans that include more BY NAME where a limit is reached or near (the 75% and 90%
notices, a small meter's last unit, a wall, a refused step), and only Claude also reads the plans link (QD-102,
``keel.plans_link.serving_claude``, the one client split). D-15: other plans are "Not on a ready answer". Three ready
answers named them on every client:

* every study plan and run answer's count, "2 of 2 studies left; resets Jan 14. Trader, Quant and Pro include more."
  (keel-api's ``research.words.agent_study_status``; fixed there and pinned by keel-api's
  ``test_research_plan_limit_words.test_q9811_a_ready_plan_answer_names_no_plan``; here the SDK is shown to add none);
* a backtest's ``quota`` block at the 50% notice carried ``more_plans`` beside a notice that names none
  (``backtest_run.project_quota_block``);
* the level 1 compare answer's study line, "this plan does not include it (Quant, Pro include it)"
  (``backtest_compare.attach_study_compare``).

Every arm is the wire result a host receives (``_plans_link_scenarios``: the REAL handler, keel-api faked, the REAL
``result_for_mode``; the plan answer through the real listed server, ``test_research_listed_strip._call``).

SEEDS (run 2026-12-16, each reversed by reversing the exact edit):
  * ``project_quota_block`` without its tier gate -> the three ``near_notice`` ready arms red; every limit arm green.
  * ``attach_study_compare`` naming the plans again (``(Quant include it)``, ``more_plans``) -> the three compare ready
    arms red.
  * ``plans_link.instruction_for`` handing every Claude success the near line -> the two Claude ready arms red (the
    50% backtest and the study plan: a plans link on a ready answer); every other client green.
  * ``project_quota_block``'s gate inverted (``in``) -> the three ``near_warn`` limit arms red (``more_plans`` gone at
    80%, so Claude's near link too) and the three 50% ready arms red.
"""

from __future__ import annotations

import copy
import json
import re

import pytest
from keel import plans_link

from tests import _plans_link_scenarios as scenarios
from tests.test_studies_wall_plans_link import ARGS, STUDIES_WALL


#: Every host: the local server (nothing bound), ChatGPT, and Claude (the one client that also reads a link).
HOSTS = (None, "ChatGPT", "Claude")

#: Any plan Keel has sold or sells, by served name: the property under test, so it is typed here on purpose.
PLAN_NAME_RE = re.compile(r"\b(?:Free|Starter|Trader|Quant|Pro)\b")
#: The plans link's page (QD-120: the app's billing tab).
PLANS_URL = "settings?tab=billing"


def _wire(result) -> str:
    return json.dumps(scenarios.wire(result))


def _names(text: str) -> list[str]:
    return sorted(set(PLAN_NAME_RE.findall(text)))


# ── Ready answers: no plan name, and no plans link, on any host ─────────────────────────────────────────────────

#: keel-api's agent plan answer for a Free org at 2 of 2 studies left, as it serves it with Q-9811's fix: the count
#: names no plan (``words.agent_study_status(0, 2, "2027-01-14")``, keel-api's own test pins the plan answer to it).
READY_ALLOWANCE = "2 of 2 studies left; resets Jan 14. Planning, reading, saving and runs that reuse every result do not count."


def _ready_plan_body() -> dict:
    from tests.test_research_listed_strip import SHAPES

    body = copy.deepcopy(SHAPES["plan"])
    assert body["run_allowed"] is True  # non-vacuity: a plan that may run
    body["allowance"] = {
        "study": None,
        "units": [
            {
                "unit": "research_studies",
                "cost": 1,
                "used": 0,
                "limit": 2,
                "next": None,
                "resets_at": "2027-01-14T00:00:00Z",
            }
        ],
        "within_allowance": True,
    }
    body["words"] = {**body["words"], "allowance": READY_ALLOWANCE}
    return body


def _ready_plan(client: str | None):
    from tests.test_research_listed_strip import _call

    with plans_link.client_context(client):
        return _call("listed", "keel_research_plan", {"template": "check"}, _ready_plan_body())


def _compare_lacking(client: str | None) -> dict:
    from tests.test_r3c_c_answers import ON, _me, _two_versions

    more = [{"template": "compare", "higher_plans": [{"id": "quant", "name": "Quant"}]}]
    with plans_link.client_context(client):
        return _two_versions(ON, _me(["check"], more))


@pytest.mark.parametrize("client", HOSTS, ids=repr)
def test_a_backtest_at_the_50_percent_notice_names_no_plan(client) -> None:
    envelope_json, result = scenarios.render("near_notice", client)
    served = json.loads(envelope_json)
    # non-vacuity: a counted block whose served facts name plans (keel-api's `higher_plans`)
    assert served["quota"] and served["quota_notice"].startswith("10 of 20 backtests left")
    wire = _wire(result)
    assert _names(wire) == [], (client, _names(wire))
    assert "more_plans" not in wire
    assert PLANS_URL not in wire and plans_link.handed_over(result) is None


@pytest.mark.parametrize("client", HOSTS, ids=repr)
def test_a_study_plan_at_2_of_2_left_names_no_plan(client) -> None:
    result = _ready_plan(client)
    wire = _wire(result)
    assert READY_ALLOWANCE in wire  # non-vacuity: the count is said
    assert _names(wire) == [], (client, _names(wire))
    assert PLANS_URL not in wire and plans_link.handed_over(result) is None


@pytest.mark.parametrize("client", HOSTS, ids=repr)
def test_a_compare_answer_names_no_plan_for_a_study_its_plan_lacks(client) -> None:
    env = _compare_lacking(client)
    block = env["study_compare"]
    assert block["included"] is False  # non-vacuity: /v1/me served the plans that include it
    assert block["line"].endswith("this plan does not include it.")
    said = json.dumps(env)
    assert _names(said) == [], (client, _names(said))
    assert "more_plans" not in block


# ── At or near a limit: the names on every host, the link on Claude only ────────────────────────────────────────


@pytest.fixture
def limits(monkeypatch):
    monkeypatch.setitem(scenarios.WALLS, "studies_now", ("keel_research_run", ARGS, STUDIES_WALL))


LIMIT_NAMES = {
    "wall_backtest": ["Pro", "Trader"],
    "wall_paper_cap": ["Pro", "Trader"],
    "near_warn": ["Pro", "Trader"],
    "studies_now": ["Pro", "Quant", "Trader"],
}


@pytest.mark.parametrize("client", HOSTS, ids=repr)
@pytest.mark.parametrize("name", list(LIMIT_NAMES))
def test_at_or_near_a_limit_every_host_reads_the_names_and_only_claude_the_link(
    limits, name, client
) -> None:
    envelope_json, result = scenarios.render(name, client)
    wired = scenarios.wire(result)
    texts = wired.get("string") or " ".join(
        t for t in wired.get("content") or [] if isinstance(t, str)
    )
    # ASQ-9 / O-2 (2026-12-21): every host but ChatGPT (and Codex) reads the names and the link; ChatGPT reads neither.
    shown = client != "ChatGPT"
    for plan in LIMIT_NAMES[name]:
        assert (plan in _names(texts)) is shown, (name, client, texts)
    if name == "near_warn":
        # 16 of 20: the 80% notice, so the block carries the plans its notice names, in the data too
        assert json.loads(envelope_json)["quota"][0].get("more_plans", []) == (
            ["Trader", "Pro"] if shown else []
        )
    trigger = plans_link.handed_over(result)
    if shown:
        assert trigger in ("wall", "near"), (name, trigger)
    else:
        assert trigger is None and PLANS_URL not in _wire(result), (name, client)
