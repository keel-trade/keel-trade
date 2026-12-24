"""Tests for the `keel_auth_logout` MCP-only outcome tool.

The handler delegates to ``keel.auth.logout``, which ends the login on the
server and wipes ~/.keel/config.yaml (tests/test_logout.py). Here we assert:

- The tool is registered in OUTCOMES and is mcp_only.
- The handler calls it exactly once, and passes on what it says.
- The envelope reports logged_out + authenticated=false + a next-hint
  that points at keel_auth_login (so the agent knows how to switch
  accounts without another round-trip).
- The tool is idempotent (safe to call when already logged out).
"""

from __future__ import annotations

from unittest.mock import patch

import pytest
from keel.tools.outcomes import OUTCOMES

# Import for side-effect registration.
from keel.tools.outcomes import auth_logout as _auth_logout_mod  # noqa: F401
from keel.tools.outcomes._base import ToolContext


@pytest.fixture
def ctx():
    return ToolContext(
        is_tty=False,
        app_url="https://app.usekeel.io",
        share_url_root="https://usekeel.io/share",
    )


def test_keel_auth_logout_is_registered():
    assert "keel_auth_logout" in OUTCOMES
    tool = OUTCOMES["keel_auth_logout"]
    assert tool.mcp_only is True
    assert tool.toolset == "always"
    assert tool.required_action == ""


def test_keel_auth_logout_ends_the_login_and_returns_envelope(ctx):
    said = {"logged_out": True, "login_ended": False, "warning": "may still work"}
    with patch("keel.auth.logout", return_value=said) as mock_logout:
        env = OUTCOMES["keel_auth_logout"].handler({}, ctx).to_envelope()

    mock_logout.assert_called_once_with()
    assert env["login_ended"] is False and env["warning"] == "may still work"
    assert env["logged_out"] is True
    assert env["authenticated"] is False
    assert "next" in env
    assert any("keel_auth_login" in line for line in env["next"])


def test_keel_auth_logout_is_idempotent(ctx):
    """Calling logout twice in a row must not error, and with nothing stored it
    asks the server nothing (the suite's network guard fails the test if it does)."""
    for _ in range(2):
        env = OUTCOMES["keel_auth_logout"].handler({}, ctx).to_envelope()
        assert env["logged_out"] is True and "login_ended" not in env
