"""``keel_strategy_readiness`` asks for what a strategy rests on (Q-9640; lane R3-C, applied by the round 3 integrator).

While the caller's service lists ``readiness_evidence``, the one projection read carries ``include=evidence``, and
the answer the model reads gains ``evidence``, the echo ``included`` and a note that ``missing_evidence`` reads the
app's chat only. Off, or the capability not listed: the request and the answer are today's. An answer that does not
echo ``included == ["evidence"]`` (a service that ignored the parameter) serves no evidence.

Seeded red: make ``ask_evidence`` always False in ``ownership_status._handler``: the two "on" arms fail; the off
arms (the controls) pass.
"""

from __future__ import annotations

from typing import Any

import pytest
from keel.tools.outcomes import OUTCOMES, ToolContext, _bootstrap, _toolsets


_bootstrap()

EVIDENCE = {
    "reads": "Backtests, studies and books of this strategy made on any surface.",
    "stage": "on_paper",
    "backtests": {"runs": 2, "completed": 2, "last_run_at": "2026-12-01T00:00:00Z"},
    "studies": {"ran": 0, "latest": []},
    "books": [],
    "baseline": {"met": True, "from": ["backtests"]},
    "truncated": [],
}
TODAY = {
    "strategy_id": "str_1",
    "overall_status": "owned_baseline",
    "next_recommended_action": {"kind": "show_failure_modes"},
    "missing_evidence": ["baseline_backtest"],
    "live_readiness_blockers": [],
}
ON = _toolsets.Level1State(on=True, capabilities=frozenset({"readiness_evidence"}))
ON_ELSEWHERE = _toolsets.Level1State(on=True, capabilities=frozenset({"overview"}))


class _Client:
    def __init__(self, answer: dict[str, Any]) -> None:
        self.answer = answer
        self.calls: list[dict] = []

    def get(self, path: str, **params: Any) -> Any:
        assert path == "/v1/strategy-work"
        self.calls.append(params)
        return {k: (list(v) if isinstance(v, list) else v) for k, v in self.answer.items()}


def _read(state, answer):
    client = _Client(answer)
    with _toolsets.level1_context(state):
        env = (
            OUTCOMES["keel_strategy_readiness"]
            .handler({"strategy_id": "str_1"}, ToolContext(api_client=client))
            .to_envelope()
        )
    return client.calls, env


def test_on_the_read_asks_and_the_model_reads_the_evidence():
    calls, env = _read(ON, {**TODAY, "evidence": EVIDENCE, "included": ["evidence"]})
    assert calls == [{"strategy_id": "str_1", "include": "evidence"}]
    assert env["evidence"] == EVIDENCE and env["included"] == ["evidence"]
    assert "chat only" in env["evidence_note"]
    assert env["missing_evidence"] == ["baseline_backtest"]
    # the full profile's projection stays today's shape: the evidence is said once, beside it
    assert "evidence" not in env["projection"] and "included" not in env["projection"]


def test_on_an_answer_that_did_not_apply_the_include_serves_no_evidence():
    calls, env = _read(ON, {**TODAY, "evidence": EVIDENCE})
    assert calls == [{"strategy_id": "str_1", "include": "evidence"}]
    assert not {"evidence", "included", "evidence_note"} & set(env)


@pytest.mark.parametrize(
    "state", [_toolsets.LEVEL1_OFF, ON_ELSEWHERE], ids=["off", "on-without-capability"]
)
def test_off_the_request_and_the_answer_are_todays(state):
    calls, env = _read(state, TODAY)
    assert calls == [{"strategy_id": "str_1"}]
    assert not {"evidence", "included", "evidence_note"} & set(env)
    assert env["projection"]["missing_evidence"] == ["baseline_backtest"]
