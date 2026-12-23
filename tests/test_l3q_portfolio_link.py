"""F-C4 (level 3 walk, 2026-12-15; quant-direction-and-plans spec 03 §7.7): the all-books answer links the page that
lists what the account has.

``keel_live_monitor`` with no deployment linked ``/live?tab=portfolio`` for every account. For an account with paper
books only that page is the real-money list: "No live strategies", then "Deploy it to trade live". A paper-only
account's answer now links ``/paper``; an account with a live book, or with nothing, keeps the live portfolio. Every
account, level 1 on or off (a link to the wrong page is a defect, not a level 1 change).

SEED (2026-12-15, reversed by reversing the edit): the hero link back to the unconditional
``f"{ctx.app_url}/live?tab=portfolio"`` reds both paper-only arms; the two controls stay green.
"""

from __future__ import annotations

import pytest
from keel.tools.outcomes import _bootstrap, _toolsets

from .test_d6_book_tools_level1 import ON, Recorder, _run


_bootstrap()

APP = "https://app.usekeel.io"
PAPER_ROW = {
    "deployment_id": "dep_p",
    "name": "Momentum",
    "status": "LIVE",
    "total_pnl": 0.0,
    "venue": {"code": "PAPER", "capital_class": "practice"},
}
REAL_ROW = {"deployment_id": "dep_r", "name": "Carry", "status": "LIVE", "total_pnl": 12.0}


def _portfolio(real_rows, paper_rows, state):
    answers = {
        "real": {"capital_class": "real", "deployments": real_rows},
        "practice": {"capital_class": "practice", "deployments": paper_rows},
    }
    client = Recorder({})
    # The answer follows the class the request asked for (the Recorder logs the call before it answers).
    summary = "/v1/deployments/portfolio/summary"
    client.routes[("GET", summary)] = lambda: answers[
        client.calls[-1][4].get("capital_class", "real")
    ]
    # Agent-surface-quality (lane K3): with level 1 on, an account with nothing running also gets its newest
    # strategy read (one list read, `_monitor_next.first_step_call`); it decides nothing about the link.
    client.routes[("GET", "/v1/strategies")] = {"data": [], "pagination": {}}
    env = _run("keel_live_monitor", {}, client, state)
    # Non-vacuity: both classes were read, so the link below is decided from both lists.
    classes = sorted(c[4].get("capital_class", "real") for c in client.calls if c[1] == summary)
    assert classes == ["practice", "real"], client.calls
    return env


@pytest.mark.parametrize("state", [ON, _toolsets.LEVEL1_OFF], ids=["level1-on", "level1-off"])
def test_a_paper_only_account_links_its_paper_books(paper_sdk_released, state):
    env = _portfolio([], [PAPER_ROW], state)
    assert env["hero_url"] == f"{APP}/paper"
    assert env["url_line"].endswith(f"{APP}/paper")
    assert env["render"]["fallback_url"] == f"{APP}/paper"
    assert "live?tab=portfolio" not in str(env)


@pytest.mark.parametrize(
    ("real", "paper"),
    [([REAL_ROW], [PAPER_ROW]), ([], [])],
    ids=["live-and-paper", "nothing-running"],
)
def test_control_an_account_with_a_live_book_or_nothing_keeps_the_live_portfolio(
    paper_sdk_released, real, paper
):
    env = _portfolio(real, paper, ON)
    assert env["hero_url"] == f"{APP}/live?tab=portfolio"
    assert env["render"]["fallback_url"] == f"{APP}/live?tab=portfolio"
