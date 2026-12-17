"""Round 7 W2 item (f), QD-104 as the founder clarified it on 2026-12-16: "i think fine to name, just not give link to
upgrade page".

Every client reads the limit facts and the plans that include more by name, then "Plans are changed in the Keel web
app." (mcp-conversion D-14, release-v1.219 on every client). Only a Claude session (the token's ``client_name``
"Claude", ``keel.plans_link.serving_claude``) also reads a link to Keel's plans page (QD-102). No other client, and no
session with no client bound (the local server), ever reads a URL to the plans, pricing or billing page.

``test_plans_link_claude`` proves "a neutral client is unchanged" byte for byte against the tree before the link; that
golden moves with every copy change (it is stale after Q-9798). This reads the property itself, so it holds through
copy changes: every scenario the plans link can ride (the four walls, both near tiers, both plan reads), the studies
wall that now names its plans (Q-9801), and a plan read whose ``/v1/me`` carries keel-api's billing page
(``plan_status.manage_url``), ``upgrade_options`` and ``offers``, the fields behind the 2026-09-28 rejection (Q-2080).

SEEDS (round 7 W2, each reversed by reversing the exact edit): ``plans_link.serving_claude`` answering true for every
client -> 72 red, every neutral arm of the eight link-carrying scenarios (the Claude arms green); ``plan_status``
forwarding ``manage_url`` to the plan read -> 10 red, the billing scenario's nine neutral arms and its Claude arm (a
second plans-ish URL). Clean: 100 passed.
"""

from __future__ import annotations

import json
import re

import pytest

from tests import _plans_link_scenarios as scenarios
from tests.test_plans_link_claude import NEUTRAL_CLIENTS, TRIGGER
from tests.test_studies_wall_plans_link import ARGS, STUDIES_WALL


BILLING = "https://app.usekeel.io/settings?tab=billing"

#: Any URL, and the ones that lead to a plan, price or payment page.
_URL_RE = re.compile(r"https?://[^\s\"'<>\\)]+")
_PLANS_ISH_RE = re.compile(r"pricing|billing|checkout|upgrade|/plans\b|subscri", re.IGNORECASE)


_ME = scenarios._me


def _me_with_billing() -> dict:
    """``/v1/me`` as keel-api serves it to an authenticated caller: the plan-usage block plus the billing page, the
    other plans' prices and limits (``pricing.plan_status_summary``)."""
    me = _ME()
    me["plan_status"].update(
        manage_url=BILLING,
        upgrade_url=BILLING,
        upgrade_options=[{"plan": "trader", "name": "Trader", "price_monthly": 49, "url": BILLING}],
        offers=[{"plan": "trader", "name": "Trader"}, {"plan": "pro", "name": "Pro"}],
    )
    return me


@pytest.fixture
def scenario(monkeypatch):
    monkeypatch.setitem(scenarios.WALLS, "studies_now", ("keel_research_run", ARGS, STUDIES_WALL))

    def render(name: str, client: str | None):
        if name == "plan_usage_billing":
            monkeypatch.setattr(scenarios, "_me", _me_with_billing)
            return scenarios.render("plan_usage", client)
        return scenarios.render(name, client)

    return render


NAMES = (*scenarios.SCENARIOS, "studies_now", "plan_usage_billing")


def _plans_urls(result) -> list[str]:
    wire = json.dumps(scenarios.wire(result))
    return [u for u in _URL_RE.findall(wire) if _PLANS_ISH_RE.search(u)]


@pytest.mark.parametrize("client", NEUTRAL_CLIENTS, ids=repr)
@pytest.mark.parametrize("name", NAMES)
def test_no_plans_or_billing_url_reaches_a_non_claude_answer(scenario, name, client) -> None:
    _, result = scenario(name, client)
    assert _plans_urls(result) == [], (name, client)


def test_non_claude_answers_keep_the_plan_names_and_where_plans_change(scenario) -> None:
    said = {
        name: json.dumps(scenarios.wire(scenario(name, "ChatGPT")[1]))
        for name in ("wall_backtest", "wall_paper_cap", "near_warn", "plan_usage", "studies_now")
    }
    for name in ("wall_backtest", "wall_paper_cap", "near_warn", "plan_usage"):
        assert "Trader and Pro include more" in said[name], name
    assert "Trader, Quant and Pro include more" in said["studies_now"]
    for name in ("wall_backtest", "wall_paper_cap", "studies_now"):
        assert "Plans are changed in the Keel web app." in said[name], name
    assert "plans are changed in the Keel web app" in said["plan_usage"]


@pytest.mark.parametrize("name", [*sorted(TRIGGER), "studies_now", "plan_usage_billing"])
def test_control_claude_reads_one_plans_link_and_no_other_plans_url(scenario, name) -> None:
    from keel.plans_link import plans_url

    _, result = scenario(name, "Claude")
    trigger = TRIGGER.get(name) or {"studies_now": "wall", "plan_usage_billing": "plan_usage"}[name]
    urls = _plans_urls(result)
    assert urls and set(urls) == {plans_url(trigger)}, (name, urls)


def test_the_billing_scenario_is_not_vacuous() -> None:
    # the input carries the billing page, so an empty scan is the SDK stopping it, not a page never served
    assert BILLING in json.dumps(_me_with_billing())
    assert len(NAMES) == 10 and len(NEUTRAL_CLIENTS) == 9
