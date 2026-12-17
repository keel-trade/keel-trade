"""FR3 item 35 (W40-w2 Sonnet ``36``): a local no-card session is sent no ``_meta["keel/card"]``.

W40's local backtest receipt was 63,478 bytes as recorded (49,756 on the wire): 17,604 of them the card's data (the
curve's points, the stored metrics, the render and view blocks) in ``_meta["keel/card"]``, which no model reads and
which a client that declared no MCP Apps support never draws. With level 1 on, the local server now leaves the card
out for such a session (``_channels.card_meta_unread``); the receipt reads 35,493 bytes as recorded (32,139 on the
wire). The structured answer and the text are unchanged. The hosted server keeps the card for the same reading
(claude.ai's main conversation omits the extension per request and still draws it).

SEED (reversed by reversing the exact edit in ``_channels.py``): ``card_meta_unread`` returning False -> the local
no-card arm reds on the card; the hosted, card-client, said-nothing and level-1-off controls stay green.
Non-vacuity: each arm asserts the partition made a non-empty card for that caller (the no-card cut moved the curve),
a quantity the seed does not move.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from keel.tools.outcomes import _bootstrap, _channels, _toolsets
from keel.tools.outcomes._mcp_adapter import view_tool_result


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES)
OFF = _toolsets.LEVEL1_OFF
PAYLOADS = Path(__file__).parent / "fixtures" / "payloads"


def _envelope() -> dict:
    return json.loads((PAYLOADS / "backtest_run.json").read_text())["structuredContent"]


def _result(state, draws):
    env = _envelope()
    with _toolsets.level1_context(state), _toolsets.client_cards_context(draws):
        _, card = _channels.partition(env, "backtest")
        result = view_tool_result(json.dumps(env), "keel_backtest_run")
    return result, card


@pytest.fixture
def local(monkeypatch):
    monkeypatch.delenv("KEEL_EXECUTION_MODE", raising=False)
    monkeypatch.delenv(_channels.CARD_META_ENV, raising=False)


@pytest.fixture
def hosted(monkeypatch):
    monkeypatch.setenv("KEEL_EXECUTION_MODE", "hosted")
    monkeypatch.delenv(_channels.CARD_META_ENV, raising=False)


def test_a_local_no_card_session_is_sent_no_card_data(local):
    result, card = _result(ON, False)
    assert card.get("curve", {}).get("points")  # non-vacuity: the no-card cut made a card
    assert _channels.CARD_META_KEY not in (result.meta or {})
    # the card's resource link is still named, as for every caller
    assert (result.meta or {}).get("ui")


def test_control_the_hosted_server_keeps_the_card_for_the_same_reading(hosted):
    result, card = _result(ON, False)
    assert card.get("curve", {}).get("points")
    assert result.meta[_channels.CARD_META_KEY] == card


def test_control_the_answer_itself_is_unchanged(local, monkeypatch):
    kept, _ = _result(ON, False)
    monkeypatch.setenv("KEEL_EXECUTION_MODE", "hosted")
    with_card, _ = _result(ON, False)
    assert kept.structured_content == with_card.structured_content
    assert kept.content[0].text == with_card.content[0].text


@pytest.mark.parametrize("state, draws", [(ON, True), (ON, None), (OFF, False)])
def test_control_every_other_local_caller_is_todays(local, state, draws):
    result, card = _result(state, draws)
    meta = result.meta or {}
    if card:
        assert meta[_channels.CARD_META_KEY] == card
    else:
        assert _channels.CARD_META_KEY not in meta
