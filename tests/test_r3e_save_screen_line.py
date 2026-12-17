"""The save answer's screen-instead-of-signal line through the REAL local validator (Q-9653; round 3, lane R3-E).

``tests/test_level1_strategy_tools.py`` proves ``keel_strategy_compose`` says lane P's line from a FAKE validator
that hands it ``signal_shortfall``. This file proves the real one does: ``keel.tools.local.strategy_validate`` now
carries ``pipeline_engine.validation_shared.signal_shortfall`` over the validated file's outputs, so a dry run of a
screen that declared some roles but not all is told why it is a screen, with level 1 on, and not with it off.

Seeded red (2026-12-14): drop the ``signal_shortfall`` key from ``strategy_validate``'s answer; the two
validator arms and the compose arm with level 1 on fail, while the compose arm with level 1 off (the control:
no line, whatever the validator says) keeps passing.
"""

from __future__ import annotations

import pytest
from keel.tools.local import strategy_validate
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._base import ToolContext


_bootstrap()

SID = "str_01hzzzzzzzzzzzzzzzzzzzzzza"
PREFIX = 'Globals(target_timeframe="1h")\nUniverse(symbols=["BTC", "ETH"])\n'
TAIL = 'Store("a"), ForecastScaler(), Store("b")'


def _screen(roles: str = "") -> str:
    return (
        PREFIX
        + f'Outputs(slots=["a", "b"]{roles})\n'
        + f'Pipeline([FundingDataLoader(), RollingMean(window="7d"), {TAIL}])\n'
    )


PARTLY = _screen(', roles={"a": "signal"}')
NONE_DECLARED = _screen()
STRATEGY = (
    "Globals(target_timeframe='1d')\nPipeline([PriceDataLoader(), ROC(period=20)], name='x')\n"
)


class _Client:
    def __init__(self):
        self.calls: list[tuple[str, str]] = []

    def post(self, path, json=None, **params):
        self.calls.append(("POST", path))
        return {"compiled": True}

    def get(self, path, **params):
        self.calls.append(("GET", path))
        return {}


def test_the_validator_says_which_role_is_short():
    result = strategy_validate(source=PARTLY)
    assert result["valid"], result["errors"]
    short = result["signal_shortfall"]
    assert (short["inferred"], short["declared"], short["meant_signal"]) == (["b"], ["a"], True)
    assert short["line"].startswith(
        "This file is a screen, not a signal: the role of b is inferred."
    )


def test_a_strategy_and_a_screen_with_no_declared_role_are_not_short_of_a_signal():
    assert strategy_validate(source=STRATEGY)["signal_shortfall"] is None
    none = strategy_validate(source=NONE_DECLARED)["signal_shortfall"]
    assert none is not None and none["meant_signal"] is False


@pytest.mark.parametrize("on", [False, True])
def test_a_dry_run_of_a_partly_declared_screen_is_told_why_level1_on_only(on, monkeypatch):
    from keel.tools import remote

    monkeypatch.setattr(remote, "strategy_compile", lambda **_k: {"compiled": True})
    state = (
        _toolsets.Level1State(on=True, capabilities=frozenset({"overview"}))
        if on
        else _toolsets.LEVEL1_OFF
    )
    with _toolsets.level1_context(state):
        out = (
            OUTCOMES["keel_strategy_compose"]
            .handler(
                {"source": PARTLY, "strategy_id": SID, "dry_run": True},
                ToolContext(api_client=_Client()),
            )
            .to_envelope()
        )
    assert "signal_shortfall" not in (out.get("validation") or {})
    if on:
        assert out["saved_as"]["kind"] == "screen"
        assert out["saved_as"]["inferred"] == ["b"]
        assert out["next"] == out["saved_as"]["line"]
    else:
        assert "saved_as" not in out
