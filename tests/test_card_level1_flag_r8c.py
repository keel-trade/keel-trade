"""R8C item 7: the card learns its caller has level 1 on from ``_meta["keel/card"].level1``, and from nowhere else.

Card audit F10 to F12 (Q-9797) and the round's other level 1 card changes need the card to know the caller's level.
L3E's proposal, taken: the SDK stamps ``level1: true`` into the card-only channel when level 1 is on for the caller,
the host adapter sets ``body[data-level1]``, and the card's level 1 styles key on it. ``_meta`` is the channel no host
gives the model, so the agent's text and structured content are unchanged; with level 1 off the result is byte for
byte what it was (QD-86).

SEED (2026-12-16, reversed): ``with_level1_card`` returning ``result`` at once -> the two "stamped" arms red; the off,
non-card, unread and string arms green.
"""

from __future__ import annotations

import json

import pytest
from keel.tools.outcomes import _toolsets
from keel.tools.outcomes._channels import CARD_META_KEY
from keel.tools.outcomes._mcp_adapter import CARD_LEVEL1_KEY, result_for_mode
from keel.tools.outcomes._toolsets import LEVEL1_CAPABILITIES, Level1State


ON = Level1State(on=True, capabilities=LEVEL1_CAPABILITIES)
OFF = Level1State(on=False)

RECEIPT = {
    "hero_url": "https://app.usekeel.io/backtests/btr_x?tab=tearsheet",
    "status": "completed",
    "curve": {"points": [[1, 2]]},
    "view": {
        "kind": "backtest",
        "size": "receipt",
        "name": "Funding carry",
        "markdown": "**Funding carry** · v1",
    },
}
REFUSAL = {
    "code": "invalid_input",
    "message": "Cannot backtest.",
    "detail": {"code": "invalid_input"},
}


def _result(state: Level1State, mode: str, envelope: dict, tool: str):
    with _toolsets.level1_context(state):
        return result_for_mode(mode, json.dumps(envelope), tool)


def _dump(result) -> str:
    if isinstance(result, str):
        return result
    return json.dumps(
        {
            "content": [c.model_dump() for c in result.content],
            "structured": result.structured_content,
            "meta": result.meta,
        },
        sort_keys=True,
        default=str,
    )


@pytest.fixture(autouse=True)
def _card_meta_as_hosted(monkeypatch) -> None:
    """The hosted servers' setting (``KEEL_CARD_META_MOVE=1``, staging and prod): card-only blocks ride
    ``_meta["keel/card"]``, so the stamp is measured beside real card data."""
    monkeypatch.setenv("KEEL_CARD_META_MOVE", "1")


def test_a_level1_card_answer_is_stamped_in_the_card_channel_only() -> None:
    on = _result(ON, "view", RECEIPT, "keel_backtest_run")
    off = _result(OFF, "view", RECEIPT, "keel_backtest_run")
    assert on.meta[CARD_META_KEY][CARD_LEVEL1_KEY] is True
    # Nothing the model reads moves: the text block and the structured content are the level 1 off answer's.
    assert [c.model_dump() for c in on.content] == [c.model_dump() for c in off.content]
    assert on.structured_content == off.structured_content
    # The card's own data is still there beside the stamp (not vacuous: the curve rides the card channel).
    assert "curve" in off.meta[CARD_META_KEY]
    assert {k for k in on.meta[CARD_META_KEY] if k != CARD_LEVEL1_KEY} == set(
        off.meta[CARD_META_KEY]
    )


def test_a_level1_refusal_is_stamped_too() -> None:
    """A refusal card draws level 1 words (F4) and the level 1 styles alike."""
    on = _result(ON, "view", REFUSAL, "keel_backtest_run")
    assert on.meta[CARD_META_KEY] == {CARD_LEVEL1_KEY: True}


def test_control_level1_off_is_byte_for_byte_as_before() -> None:
    from keel.tools.outcomes._mcp_adapter import with_level1_card

    with _toolsets.level1_context(OFF):
        off = result_for_mode("view", json.dumps(RECEIPT), "keel_backtest_run")
        before = _dump(off)
        assert _dump(with_level1_card(off, "keel_backtest_run")) == before
    assert CARD_LEVEL1_KEY not in off.meta[CARD_META_KEY]


@pytest.mark.parametrize(
    ("mode", "tool"),
    [
        ("view", "keel_library_get"),  # a tool with no card
        ("legacy", "keel_live_monitor"),  # the bare string mode carries no _meta
    ],
)
def test_control_no_card_and_a_bare_string_are_left_alone(mode: str, tool: str) -> None:
    on = _result(ON, mode, RECEIPT, tool)
    off = _result(OFF, mode, RECEIPT, tool)
    assert _dump(on) == _dump(off)


def test_control_a_local_session_that_draws_no_card_gets_no_card_data(monkeypatch) -> None:
    """FR3 item 35: a local no-card client is sent no ``_meta["keel/card"]``; the stamp does not bring it back."""
    monkeypatch.delenv("KEEL_HOSTED", raising=False)
    monkeypatch.setattr("keel.hosting.is_hosted", lambda: False)
    with _toolsets.client_cards_context(False):
        result = _result(ON, "view", RECEIPT, "keel_backtest_run")
    assert CARD_META_KEY not in (result.meta or {})
