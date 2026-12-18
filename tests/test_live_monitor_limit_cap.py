"""A ``limit`` past a view's row cap is read at the cap, and the answer says so (Q-11068).

One ChatGPT user called ``keel_live_monitor({view: "trades", limit: 500})`` for 18 deployments on 2026-12-13 and was
refused each time (``argument_out_of_range``): the schema's ``maximum`` is the widest view's cap (5000, weights
history), while orders, trades and executions serve at most 200 (keel-api ``routers/live.py``, ``le=200``). The read
now asks for the cap and carries ``limit_note``; a limit within the cap sends today's request with no note.

SEED (reversed, 2026-12-18): ``live_monitor.py`` as it was before Q-11068 (the refusal) -> the four capped arms red
(``argument_out_of_range``); the two controls, the caps arm and the description arm green.
"""

from __future__ import annotations

import re
from unittest.mock import MagicMock, call

import pytest
from keel.tools.outcomes import _bootstrap, get, live_monitor
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._toolsets import SERVER_PROFILE_ENV


TELEMETRY = {"X-Keel-Agent-Telemetry": "1"}


@pytest.fixture(autouse=True)
def _bootstrap_outcomes():
    _bootstrap()


def _read(args: dict) -> tuple[MagicMock, dict]:
    client = MagicMock()
    client.get.return_value = {"data": [], "pagination": {"next_cursor": None}}
    result = get("keel_live_monitor").handler(
        {"deployment_id": "dep_42", **args},
        ToolContext(api_client=client, app_url="https://app.usekeel.io"),
    )
    return client, result.to_envelope()


def test_the_caps_are_real():
    """Non-vacuity on quantities no seed moves: three views cap at 200, one at 5000, and the schema's maximum is
    the widest (so 500 passes the schema and reaches the handler)."""
    caps = live_monitor._PAGINATED_VIEWS
    assert {caps["trades"], caps["orders"], caps["executions"]} == {200}
    assert live_monitor._LIMIT_MAX == 5000 > 500


def test_trades_past_the_cap_reads_the_most_recent_200():
    client, env = _read({"view": "trades", "limit": 500})
    assert client.get.call_args == call(
        "/v1/deployments/dep_42/trades", headers=TELEMETRY, limit=200
    )
    assert env["limit_note"] == (
        "Showing the most recent 200; the trades view returns at most 200 per call. "
        "The page's `pagination` cursor reads the next page."
    )


def test_trades_in_another_order_says_the_rows_read():
    client, env = _read({"view": "trades", "limit": 500, "sort_by": "notional"})
    assert client.get.call_args.kwargs["limit"] == 200
    assert env["limit_note"].startswith(
        "Showing 200 rows; the trades view returns at most 200 per call."
    )


def test_orders_past_the_cap_reads_200():
    client, env = _read({"view": "orders", "limit": 1000})
    assert client.get.call_args == call(
        "/v1/deployments/dep_42/orders", headers=TELEMETRY, limit=200
    )
    assert env["limit_note"] == "Showing 200 rows; the orders view returns at most 200 per call."


def test_the_listed_connector_names_its_own_view(monkeypatch):
    monkeypatch.setenv(SERVER_PROFILE_ENV, "listed")
    client, env = _read({"view": "trade_history", "limit": 500})
    assert client.get.call_args.kwargs["limit"] == 200
    assert "the trade_history view returns at most 200 per call" in env["limit_note"]


def test_control_a_limit_within_the_cap_is_todays_read():
    client, env = _read({"view": "trades", "limit": 25})
    assert client.get.call_args == call(
        "/v1/deployments/dep_42/trades", headers=TELEMETRY, limit=25
    )
    assert "limit_note" not in env


def test_control_weights_history_takes_its_own_cap():
    client, env = _read({"view": "weights-history", "limit": 5000})
    assert client.get.call_args.kwargs["limit"] == 5000 and "limit_note" not in env


def test_the_limit_text_states_each_views_cap():
    """The schema text and the caps agree on both profiles: every number the description names is a cap, and each
    cap is named."""
    from keel.tools.outcomes import OUTCOMES

    tool = OUTCOMES["keel_live_monitor"]
    texts = [tool.input_schema["properties"]["limit"]["description"]]
    listed = getattr(tool, "listed_input_schema", None)
    if isinstance(listed, dict):
        texts.append(listed["properties"]["limit"]["description"])
    for text in texts:
        named = {int(n) for n in re.findall(r"\b(\d+)\b", text)}
        assert named == set(live_monitor._PAGINATED_VIEWS.values()), text
