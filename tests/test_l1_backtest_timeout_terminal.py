"""A backtest that stopped at the worker's time limit is over, never "still running" (open list L1-31, Q-2424).

The worker's hard-timeout arm writes `status = 'TIMEOUT'`, served lowercased as `timeout`; every SDK terminal set
left it out, so `keel_backtest_run` polled a dead run to the end of its budget and answered "Backtest still running
after Ns. Poll status_url…", and `keel_backtest_watch` watched it until its own timeout with `terminal: false`.

Seeds (each applied by an exact edit, then reversed):
* drop `"timeout"` from `backtest_run._TERMINAL_STATUSES`: the run arm reds (still running); the failed control stays.
* drop `"timeout"` from `backtest_watch._TERMINAL_STATUSES`: the watch arm reds.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest
from keel.tools.outcomes import OUTCOMES, _bootstrap
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes.backtest_run import TIMEOUT_INFO


_bootstrap()


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr("keel.tools.outcomes.backtest_run._POLL_INTERVAL_S", 0.0)
    monkeypatch.setattr("keel.tools.outcomes.backtest_run._POLL_MAX_S", 0.05)
    monkeypatch.setattr("keel.tools.outcomes.backtest_watch.time.sleep", lambda _s: None)


def _detail(status: str) -> dict:
    return {
        "id": "btr_t",
        "status": status,
        "strategy_id": "str_t",
        "error_message": "Backtest exceeded the time limit." if status == "timeout" else None,
    }


def _ctx() -> ToolContext:
    return ToolContext(is_tty=False, app_url="https://app.usekeel.io")


def _run(status: str) -> dict:
    submitted = {"id": "btr_t", "status": "queued", "strategy_id": "str_t"}
    with (
        patch("keel.client.KeelClient.post", return_value=submitted),
        patch("keel.client.KeelClient.get", return_value=_detail(status)),
    ):
        return (
            OUTCOMES["keel_backtest_run"]
            .handler({"strategy_id": "str_t", "wait": True, "skip_readiness": True}, _ctx())
            .to_envelope()
        )


def test_a_timed_out_run_is_reported_as_over():
    env = _run("timeout")
    assert env["status"] == "timeout"
    assert env["info"] == TIMEOUT_INFO
    assert "still running" not in env["info"]
    assert env["error_message"] == "Backtest exceeded the time limit."


def test_CONTROL_a_failed_run_keeps_its_words():
    env = _run("failed")
    assert env["info"] == "Backtest terminated with status=failed."


def test_a_watch_of_a_timed_out_run_ends_at_once():
    with patch("keel.client.KeelClient.get", return_value=_detail("timeout")):
        env = (
            OUTCOMES["keel_backtest_watch"]
            .handler({"backtest_id": "btr_t", "skip_readiness": True}, _ctx())
            .to_envelope()
        )
    assert env["terminal"] is True and env["timed_out"] is False
    assert env["polls"] == 1
    assert env["info"] == TIMEOUT_INFO
