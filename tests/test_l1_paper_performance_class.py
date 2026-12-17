"""A paper run's own stats, curve and daily P&L name its money class (Q-9167, open list L2-01 SDK half).

keel-api's `GET /v1/deployments/{id}/{stats,equity,daily-pnl}` take `capital_class` (R11-API, Q-9167):
`practice` computes the paper run from its own ledger, while a classless read negotiates the performance
contract, whose view of a paper run is always "unavailable" (it reports real accounts only). So the hosted
connector read "unavailable" for every paper run on staging until the monitor named the class.

Driven over the real FastMCP wire on a full-profile local server, `KeelClient.get` faked per path, and once
through the real `KeelClient._request` to prove a practice read is sent without the contract header.

Seeds (each applied by an exact edit, then reversed):
* `_performance_params` returns `{}` for every class: the four practice arms red; the real and positions
  controls stay green.
* `_CLASSED_VIEWS` loses "pnl": the pnl arm reds alone.
"""

from __future__ import annotations

import asyncio
import json
import os
from contextlib import contextmanager
from unittest import mock

import pytest
from keel.tools.outcomes import _bootstrap


_bootstrap()

API = "https://api.test.usekeel.io"
_ENV = (
    "KEEL_SERVER_PROFILE",
    "KEEL_EXECUTION_MODE",
    "KEEL_TOOLSETS",
    "KEEL_API_KEY",
    "KEEL_API_URL",
)

_PAPER = {
    "deployment_id": "dep_paper",
    "strategy_id": "str_x",
    "name": "Hype carry",
    "status": "LIVE",
    "schedule": "0 */4 * * *",
    "venue": {"code": "PAPER", "capital_class": "practice"},
}
_REAL = {
    **_PAPER,
    "deployment_id": "dep_live",
    "venue": {"code": "HYPERLIQUID", "capital_class": "real"},
}


@contextmanager
def _full_local():
    saved = {k: os.environ.get(k) for k in _ENV}
    for k in _ENV:
        os.environ.pop(k, None)
    os.environ.update(KEEL_API_KEY="keel_l1_class", KEEL_API_URL=API)
    try:
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _reads(row: dict, view: str | None) -> list:
    reads: list = []
    dep = row["deployment_id"]

    def get(self, path, *, headers=None, **params):
        reads.append((path, params))
        if path == f"/v1/deployments/{dep}":
            return row
        return {"points": []}

    async def run():
        from fastmcp import Client
        from keel.mcp.server import create_server

        args = {"deployment_id": dep, **({"view": view} if view else {})}
        async with Client(create_server()) as client:
            return await client.call_tool("keel_live_monitor", args, raise_on_error=False)

    with _full_local(), mock.patch("keel.client.KeelClient.get", get):
        asyncio.run(run())
    return reads


def _params_of(reads: list, suffix: str) -> dict:
    hits = [p for path, p in reads if path.endswith(suffix)]
    assert len(hits) == 1, (suffix, reads)  # non-vacuity: the read happened, once
    return hits[0]


@pytest.mark.parametrize(
    ("view", "suffix"), [("stats", "/stats"), ("equity", "/equity"), ("pnl", "/daily-pnl")]
)
def test_a_paper_runs_performance_view_names_practice(view, suffix):
    assert _params_of(_reads(_PAPER, view), suffix).get("capital_class") == "practice"


def test_a_paper_overviews_stats_and_curve_reads_name_practice():
    reads = _reads(_PAPER, None)
    assert _params_of(reads, "/stats").get("capital_class") == "practice"
    assert _params_of(reads, "/equity").get("capital_class") == "practice"
    # The detail read (the owner visit) names no class.
    assert _params_of(reads, "/v1/deployments/dep_paper") == {}


@pytest.mark.parametrize(
    ("view", "suffix"), [("stats", "/stats"), ("equity", "/equity"), ("pnl", "/daily-pnl")]
)
def test_CONTROL_a_real_runs_performance_view_names_no_class(view, suffix):
    assert "capital_class" not in _params_of(_reads(_REAL, view), suffix)


def test_CONTROL_a_paper_runs_positions_read_names_no_class():
    assert "capital_class" not in _params_of(_reads(_PAPER, "positions"), "/positions")


def test_a_practice_performance_read_is_sent_without_the_contract_header():
    """Through the real client: the class rides the query and the contract header is never sent."""
    from keel.client import KeelClient
    from keel.config import KeelConfig

    sent: list = []

    def request_http(self, method, path, **kwargs):
        sent.append((path, kwargs.get("params"), dict(kwargs.get("headers") or {})))
        return {"total_return_pct": 1.0}

    client = KeelClient(KeelConfig(api_key="keel_l1_class", api_url=API))
    with mock.patch.object(KeelClient, "_request_http", request_http):
        client.get(
            "/v1/deployments/dep_paper/stats",
            headers={"X-Keel-Agent-Telemetry": "1"},
            capital_class="practice",
        )
    assert len(sent) == 1
    path, params, headers = sent[0]
    assert params == {"capital_class": "practice"}
    assert "X-Keel-Performance-Contract" not in headers
    assert json.dumps(headers) == json.dumps({"X-Keel-Agent-Telemetry": "1"})
