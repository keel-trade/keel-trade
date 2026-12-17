"""An identical re-run answered from the stored run says so, in keel-api's words (D-04's SDK half; Q-2439).

keel-api (D04, `038de74dfb`) answers a submit identical to a stored completed run with that run (200), `reused:
{ref, at, words}` and a `RUN_REUSED` warning: "Same as btr_…, finished … UTC: the same version, window, costs, data
and engine, so its result is the answer. No backtest was used." The run tool showed the stored run by its id and no
sentence. It now relays `reused` with its `line` (the words, never re-worded), for every account, and the text block
says it.

Seed (reversed by reversing the edit): `reused_fields` returns `{}` → the three relay arms red; the new-run control
stays green.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._channels import level1_lines


_bootstrap()

WORDS = (
    "Same as btr_stored, finished 2026-12-16 14:02 UTC: the same version, window, costs, data and engine, so its "
    "result is the answer. No backtest was used."
)
STORED = {"id": "btr_stored", "status": "completed", "strategy_id": "str_r", "metrics": {}}


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr("keel.tools.outcomes.backtest_run._POLL_INTERVAL_S", 0.0)
    monkeypatch.setattr("keel.tools.outcomes.backtest_run._POLL_MAX_S", 0.05)


def _run(submitted: dict, state) -> dict:
    ctx = ToolContext(is_tty=False, app_url="https://app.usekeel.io")
    with (
        patch("keel.client.KeelClient.post", return_value=submitted),
        patch("keel.client.KeelClient.get", return_value=dict(STORED)),
        _toolsets.level1_context(state),
    ):
        return (
            OUTCOMES["keel_backtest_run"]
            .handler({"strategy_id": "str_r", "wait": False, "skip_readiness": True}, ctx)
            .to_envelope()
        )


REUSED = {
    **STORED,
    "reused": {"ref": "btr_stored", "at": "2026-12-16T14:02:11Z", "words": WORDS},
    "warnings": [{"code": "RUN_REUSED", "message": WORDS}],
}


@pytest.mark.parametrize(
    "state",
    [
        _toolsets.LEVEL1_OFF,
        _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES),
    ],
)
def test_a_reused_answer_relays_keel_apis_words(state):
    env = _run(dict(REUSED), state)
    assert env["reused"]["ref"] == "btr_stored" and env["reused"]["line"] == WORDS
    assert env["run_id"] == "btr_stored"


def test_the_text_block_says_it():
    env = _run(dict(REUSED), _toolsets.LEVEL1_OFF)
    assert f"reused: {WORDS}" in level1_lines(env, "backtest")


def test_CONTROL_a_new_run_carries_no_reused():
    env = _run({"id": "btr_new", "status": "queued", "strategy_id": "str_r"}, _toolsets.LEVEL1_OFF)
    assert "reused" not in env
