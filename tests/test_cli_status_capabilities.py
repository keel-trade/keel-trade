"""F51 (L4-06): the CLI's status reads its capabilities from the CLI's own commands, not the MCP toolsets.

`KEEL_TOOLSETS` filters only the MCP surface; the CLI registers every command whatever it says. `keel status` still
derived `capabilities`, `live_monitoring_allowed` and `live_trading_allowed` from the toolsets, so a CLI whose
`keel live deploy` exists said `live_trading_allowed: false` beside a `commands` list naming it.
"""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest
from click.testing import CliRunner
from keel.tools.outcomes import OUTCOMES, _toolsets
from keel.tools.outcomes._cli_adapter import _build_click_command

ON = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES)


def _status(monkeypatch, state, *, surface: str, toolsets: str | None) -> dict:
    import keel.surface as surface_module

    monkeypatch.setattr(surface_module, "_SURFACE", surface)
    monkeypatch.setenv("KEEL_API_KEY", "keel_test_key")
    if toolsets is None:
        monkeypatch.delenv("KEEL_TOOLSETS", raising=False)
    else:
        monkeypatch.setenv("KEEL_TOOLSETS", toolsets)
    me = {"principal": {"id": "prn_x"}, "org": {"id": "org_x", "name": "A", "plan": "free"}}
    with (
        _toolsets.level1_context(state),
        patch("keel.auth.get_identity", return_value=me),
        patch("keel.client.KeelClient.get", return_value={"balances": []}),
    ):
        out = CliRunner().invoke(_build_click_command(OUTCOMES["keel_account_status"]), ["--format", "json"])
    assert out.exit_code == 0, out.output
    return json.loads(out.output)


@pytest.mark.parametrize("toolsets", [None, "research,backtest"], ids=["default", "no-live"])
def test_the_cli_status_capabilities_are_the_clis_commands(monkeypatch, toolsets):
    env = _status(monkeypatch, ON, surface="cli", toolsets=toolsets)
    # Not vacuous: the CLI serves the live commands the capabilities are read from.
    assert "keel live deploy" in env["commands"] and "keel live monitor" in env["commands"]
    assert env["capabilities"]["monitor"] == "read-write"
    assert env["capabilities"]["live_actions"] == "here"
    assert env["live_monitoring_allowed"] is True and env["live_trading_allowed"] is True


def test_an_mcp_server_still_reads_its_toolsets(monkeypatch):
    # Control: the same toolsets on a server surface still decide (spec 02 §2.5's one source).
    env = _status(monkeypatch, ON, surface="local-mcp", toolsets="research,backtest")
    assert env["live_trading_allowed"] is False
    assert env["capabilities"]["live_actions"] == "web app"
