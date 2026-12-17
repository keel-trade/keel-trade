"""The go-live sizing words on the web handoff (X9, Q-9639; lane D6 §2, round 3 lane R3-E; D-03, Q-10060).

``deploy_web_handoff`` mints the deploy intent. With level 1 on and ``go_live_minimum`` listed, the mint asks for
``sizing_with_minimum`` and, when the service serves the block, the handoff's ``cost`` carries it and the size in
words (``_paper_book.go_live_sizing_words``) as ``cost.sizing_words``, as ``keel_live_deploy``'s preview carries
``deploy_intent.sizing_words``. Not in ``talking_points``: the talking-point validator refuses a dollar figure as a
price (the ``$`` arm below). Since D-03 the served size is the app's suggested minimum for the version going live,
so the talking point about the size says that instead of "computed from the backtest's max drawdown"; and a version
with no backtest still gets ``cost`` with no size and words that say why. Off, or not listed: today's request, points
and cost, byte for byte. A service that ignores the ask (no block, today's rule) words nothing and keeps today's
points.

Seeded red (2026-12-14): drop the ``cost["sizing_words"] = words`` line; the words arm fails while the off and the
no-block arms (the controls) keep passing. Seeded red (2026-12-16, D-03): ``_sizing_point`` returning today's
sentence reds the on arm only; ``_intent_cost`` returning ``None`` with no size reds the no-backtest arm only.
"""

from __future__ import annotations

from typing import Any

import pytest
from keel.tools.outcomes import _bootstrap, _toolsets
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._handoff import deploy_web_handoff
from keel.tools.outcomes._paper_book import go_live_sizing_words


_bootstrap()

SID = "str_01hzzzzzzzzzzzzzzzzzzzzzza"
ON = _toolsets.Level1State(on=True, capabilities=frozenset({"go_live_minimum"}))
ON_ELSEWHERE = _toolsets.Level1State(on=True, capabilities=frozenset({"overview"}))
PLAIN = {"sizing_usd": 250.0, "sizing_basis": {"rule": "drawdown_conservative_v1"}}
#: keel-api's level 1 block for vector A of ``services/keel-api/tests/fixtures/go_live_size_vectors.json``.
BLOCK = {
    "sizing_usd": 750,
    "rule": "capital_guide_suggested_v1",
    "evidence": "matched",
    "version": 2,
    "commit_id": "cmt_gls_a_v2",
    "backtest_run_id": "btr_gls_a_v2",
    "capital_guide_minimum_usd": 500,
    "capital_guide_closest_usd": 1500,
    "max_drawdown_pct": 21.2,
    "worst_case_loss_usd": 159,
    "good_result": False,
    "newest_backtest_run_id": None,
    "newest_backtest_version": None,
}
SIZED = {
    "sizing_usd": 750,
    "sizing_basis": {"rule": "capital_guide_suggested_v1", "backtest_run_id": "btr_gls_a_v2"},
    "sizing_with_minimum": BLOCK,
}
STALE = {
    "sizing_usd": None,
    "sizing_basis": None,
    "sizing_with_minimum": {
        **{k: None for k in BLOCK},
        "rule": "capital_guide_suggested_v1",
        "evidence": "stale",
        "version": 3,
        "commit_id": "cmt_gls_b_v3",
        "newest_backtest_run_id": "btr_gls_b_v2",
        "newest_backtest_version": 2,
    },
}


class _Client:
    def __init__(self, suggested: dict[str, Any]):
        self.suggested = suggested
        self.sent: list[dict] = []

    def post(self, path, json=None, **params):
        assert path == "/v1/deployments/deploy-intents"
        self.sent.append(json)
        return {
            "handoff_url": "https://app.usekeel.io/deploy/x?intent=tok",
            "intent_token": "tok",
            "suggested_config": dict(self.suggested),
        }


@pytest.fixture(autouse=True)
def _local(monkeypatch):
    for key in ("KEEL_SERVER_PROFILE", "KEEL_EXECUTION_MODE"):
        monkeypatch.delenv(key, raising=False)
    from keel.tools.outcomes import _handoff

    monkeypatch.setattr(_handoff, "_is_anon_session", lambda: False)


def _handoff(state, suggested):
    client = _Client(suggested)
    with _toolsets.level1_context(state):
        handoff = deploy_web_handoff(
            strategy_id=SID, ctx=ToolContext(api_client=client, app_url="https://app.usekeel.io")
        )
    return handoff, client.sent


@pytest.mark.parametrize("state", [_toolsets.LEVEL1_OFF, ON_ELSEWHERE], ids=["off", "not-listed"])
def test_off_the_mint_and_the_points_are_todays(state):
    """Not asked, the service serves no block (lane K: the block is present exactly when the ask was applied)."""
    handoff, sent = _handoff(state, PLAIN)
    assert sent == [{"strategy_id": SID}]
    assert len(handoff.talking_points) == 3
    assert "max drawdown" in handoff.talking_points[1]
    assert handoff.talking_points[2].startswith("Doing nothing is also fine")
    assert handoff.cost == {
        "suggested_sizing_usd": 250.0,
        "sizing_basis": {"rule": "drawdown_conservative_v1"},
    }


def test_on_the_mint_asks_and_the_cost_says_the_apps_size():
    handoff, sent = _handoff(ON, SIZED)
    assert sent == [{"strategy_id": SID, "include": ["sizing_with_minimum"]}]
    words = go_live_sizing_words(SIZED)
    assert words and words.startswith("Suggested minimum $750, the figure the app shows when you go live")
    assert handoff.cost["sizing_words"] == words
    assert handoff.cost["sizing_with_minimum"] == BLOCK
    assert handoff.cost["suggested_sizing_usd"] == 750
    today, _ = _handoff(_toolsets.LEVEL1_OFF, PLAIN)
    # One talking point differs: the size is the app's suggested minimum, no longer "computed from the drawdown".
    changed = [(a, b) for a, b in zip(handoff.talking_points, today.talking_points) if a != b]
    assert len(handoff.talking_points) == len(today.talking_points) and len(changed) == 1
    assert "suggested minimum the app shows for the version going live" in changed[0][0]
    assert "max drawdown" in changed[0][1]
    assert handoff.to_envelope()["cost"]["sizing_words"] == words


def test_on_a_version_with_no_backtest_gets_no_size_and_words_that_say_why():
    handoff, _ = _handoff(ON, STALE)
    assert handoff.cost["suggested_sizing_usd"] is None
    assert handoff.cost["sizing_words"] == (
        "No suggested size: v3, the version going live, has no completed backtest. The newest backtest, "
        "btr_gls_b_v2, is of v2, another version, so it does not size this one. Backtest v3 for its size."
    )
    assert "$" not in handoff.cost["sizing_words"]


def test_the_words_cannot_be_a_talking_point():
    """Why they ride ``cost``: the one talking-point validator refuses a dollar figure."""
    from keel.tools.outcomes._handoff import validate_talking_points

    words = go_live_sizing_words(SIZED)
    with pytest.raises(ValueError, match="upsell"):
        validate_talking_points([words, "Doing nothing is also fine."])


def test_on_a_service_that_served_no_block_words_nothing():
    handoff, sent = _handoff(ON, PLAIN)
    assert sent == [{"strategy_id": SID, "include": ["sizing_with_minimum"]}]
    today, _ = _handoff(_toolsets.LEVEL1_OFF, PLAIN)
    assert handoff.talking_points == today.talking_points
    assert handoff.cost == today.cost
