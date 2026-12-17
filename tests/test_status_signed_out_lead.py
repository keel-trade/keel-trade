"""`keel status` signed out, at a prompt, opens with how to sign in from a terminal (Q-9819, CONNECT walk F11).

The walk (2026-12-16, a 0.12.0 wheel against staging) printed 140 lines signed out: the view, then every field (70
tool names, the routing JSON), and the sign-in hint last, naming the agent's tool first ("keel_auth_login opens the
browser sign-in (keel auth login from a terminal)"). The human output now leads with `keel auth login` and, for a
machine with no browser, `keel auth login --key`. Level 1 on or off alike (signed out, a CLI cannot read level 1).

- signed out: the first line names `keel auth login`, the second the API-key way in;
- control: signed in, the first line is the view, as before; `--format json` carries no lead (unchanged).
SEED (reversed by reversing the edit, 2026-12-16): the lead's echo dropped from ``_render`` reds both signed-out arms;
the controls stay green.
"""

from __future__ import annotations

import json

import click
import pytest
from click.testing import CliRunner
from keel.tools.outcomes import _cli_adapter, _toolsets
from keel.tools.outcomes._base import OutcomeResult


ON = _toolsets.Level1State(on=True, capabilities=frozenset(_toolsets.LEVEL1_CAPABILITIES))
OFF = _toolsets.LEVEL1_OFF
HERO = "https://app.usekeel.io/strategies"


def _status(authenticated: bool) -> OutcomeResult:
    header = (
        "**Keel** · not signed in"
        if not authenticated
        else "**Keel** · signed in as Test Org · free plan"
    )
    return OutcomeResult(
        hero_url=HERO,
        extra={
            "authenticated": authenticated,
            "view": {"kind": "status", "markdown": header},
            "tools_visible": ["keel_account_status", "keel_auth_login"],
            "next": "Not signed in — keel_auth_login opens the browser sign-in (keel auth login from a terminal).",
        },
    )


def _print(result: OutcomeResult, fmt: str, state) -> str:
    @click.command()
    def show():
        _cli_adapter._render(result, fmt, tool_name="keel_account_status")

    with _toolsets.level1_context(state):
        out = CliRunner().invoke(show)
    assert out.exception is None, out.exception
    return out.output


@pytest.mark.parametrize("state", [OFF, ON], ids=["level1-off", "level1-on"])
def test_signed_out_status_leads_with_the_terminal_sign_in(state):
    lines = _print(_status(False), "human", state).splitlines()
    assert lines[0].startswith("Not signed in. keel auth login"), lines[:3]
    assert "keel auth login --key <your-api-key>" in lines[1]
    assert "settings?tab=api-keys" in lines[1]


@pytest.mark.parametrize("state", [OFF, ON], ids=["level1-off", "level1-on"])
def test_control_signed_in_status_is_unchanged(state):
    out = _print(_status(True), "human", state)
    assert out.splitlines()[0] == "**Keel** · signed in as Test Org · free plan"
    assert "Not signed in" not in out.splitlines()[0]


def test_control_json_carries_no_lead():
    out = _print(_status(False), "json", OFF)
    body = json.loads(out)
    assert body["authenticated"] is False
    assert "Not signed in. keel auth login" not in out
