"""Two level 1 tools of lane D4, local only: ``keel_series`` and ``keel_backtest_cancel``.

* ``keel_series`` (capability ``series``): one ``GET /series`` or ``/totals`` per run, relayed; a reference that is
  not a backtest is refused before anything is read; the next stretch is named when a run has more days.
* ``keel_backtest_cancel`` (no capability: on whenever level 1 is on): ``POST /v1/backtests/{id}/cancel``.

Off, both tools refuse before any request (lane D1's guard, ``level1_off``). Each arm drives the real handler over a
recording client; nothing talks to a network.

Seeded (2026-12-14, by an edit reversed by reversing it): ``_ids`` taking any reference reds the "not a backtest"
arm only; the cancel tool reading the service's status without lower-casing it reds the cancel arm only.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from keel.errors import KeelError, ValidationError
from keel.tools.outcomes import _toolsets
from keel.tools.outcomes import backtest_cancel as cancel_tool
from keel.tools.outcomes import series as series_tool
from keel.tools.outcomes._base import ToolContext


ON = _toolsets.Level1State(on=True, capabilities=frozenset({"series"}))
ON_ELSEWHERE = _toolsets.Level1State(on=True, capabilities=frozenset({"overview"}))
OFF = _toolsets.LEVEL1_OFF
A = "btr_01aaaaaaaaaaaaaaaaaaaaaaaa"
B = "btr_01bbbbbbbbbbbbbbbbbbbbbbbb"


class Client:
    def __init__(self, answers: dict[str, Any]):
        self.answers = answers
        self.calls: list[tuple[str, str, dict]] = []

    def _answer(self, method, path, payload):
        self.calls.append((method, path, payload))
        answer = self.answers[f"{method} {path}"]
        return copy.deepcopy(answer(payload) if callable(answer) else answer)

    def get(self, path, headers=None, **params):
        return self._answer("GET", path, params)

    def post(self, path, json=None, headers=None, **params):
        return self._answer("POST", path, json or {})


def _series(run_id: str, *, next_start=None) -> dict:
    return {
        "job_id": run_id,
        "source": "kept",
        "first": "2025-10-01",
        "last": "2026-12-01",
        "count": 427,
        "next_start": next_start,
        "days": [{"day": "2025-10-01", "equity": 10012.3, "return": 0.00123}],
        "warmup": {"traded_from": "2025-10-09T00:00:00+00:00"},
        "volatility": {"value": 0.41, "measure": "volatility.research.daily", "days": 427},
        "not_kept": [],
    }


TOTALS = {
    "stretch": {"start": "2026-01-01", "end": "2026-03-31", "days": 90},
    "whole": {"pnl": 812.4, "return": 0.0791},
    "by_source": {"price": 1010.2, "funding": 61.0, "fees": 88.3, "slippage": 48.5},
    "by_coin": [{"coin": "BTC", "total": 340.1}],
    "remainder": 0.1,
}


def _call(tool, args: dict, client: Client, state=ON) -> dict:
    with _toolsets.level1_context(state):
        return tool.TOOL.handler(args, ToolContext(api_client=client)).to_envelope()


def test_off_both_tools_refuse_before_any_request():
    for state in (OFF, ON_ELSEWHERE):
        client = Client({})
        with pytest.raises(KeelError) as raised:
            _call(series_tool, {"ids": [A]}, client, state)
        assert raised.value.detail["reason"] == "level1_off" and client.calls == []
    with pytest.raises(KeelError) as raised:
        _call(cancel_tool, {"backtest_id": A}, Client({}), OFF)
    assert raised.value.detail["reason"] == "level1_off"


def test_the_daily_series_of_two_runs_with_the_next_stretch_named():
    client = Client(
        {
            f"GET /v1/backtests/{A}/series": _series(A),
            f"GET /v1/backtests/{B}/series": _series(B, next_start="2026-12-02"),
        }
    )
    env = _call(series_tool, {"ids": [A, B], "start": "2025-10-01", "include": ["by_coin"]}, client)
    assert [p for _, _, p in client.calls] == [{"start": "2025-10-01", "include": "by_coin"}] * 2
    assert [s["job_id"] for s in env["series"]] == [A, B]
    assert "427 days, 2025-10-01 to 2026-12-01 (kept)" in env["summary"]
    assert "volatility 0.41 a year (volatility.research.daily, 427 days)" in env["summary"]
    # F133 (L1-33): the next read keeps the asked include.
    assert env["next"].endswith("start=2026-12-02 include=['by_coin']"), env["next"]


def test_totals_over_a_stretch_with_carry_apart():
    client = Client({f"GET /v1/backtests/{A}/totals": TOTALS})
    env = _call(
        series_tool,
        {"ids": [A], "read": "totals", "start": "2026-01-01", "end": "2026-03-31"},
        client,
    )
    assert client.calls[0][2] == {"start": "2026-01-01", "end": "2026-03-31"}
    row = env["totals"][0]
    assert row["by_coin"] == TOTALS["by_coin"] and "carry paid $61.00" in row["line"]


def test_a_reference_that_is_not_a_backtest_is_refused_before_anything_is_read():
    client = Client({})
    with pytest.raises(ValidationError) as raised:
        _call(series_tool, {"ids": [A, "dep_01xxxxxxxxxxxxxxxxxxxxxxxx"]}, client)
    assert "dep_01" in str(raised.value) and client.calls == []


def test_cancel_says_what_the_service_did():
    client = Client({f"POST /v1/backtests/{A}/cancel": {"id": A, "status": "CANCELLED"}})
    env = _call(cancel_tool, {"backtest_id": A}, client)
    assert env["status"] == "cancelled" and env["summary"].startswith(
        "Cancelled. No worker had started it"
    )
    client = Client({f"POST /v1/backtests/{A}/cancel": {"id": A, "status": "CANCEL_REQUESTED"}})
    env = _call(cancel_tool, {"backtest_id": A}, client)
    assert env["summary"].startswith("Asked to stop.")
    assert cancel_tool.TOOL.annotations["destructiveHint"] is True
    # Q-11050: the cancel is hostable (listed on hosted once LISTED_LEVEL1_TOOLS names it) with a mutation tier;
    # the series read stays local only.
    assert not cancel_tool.TOOL.level1.local_only and series_tool.TOOL.level1.local_only
    assert cancel_tool.TOOL.hostable and cancel_tool.TOOL.rate_tier == "mutation"
