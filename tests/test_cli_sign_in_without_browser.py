"""Q-10682 (level 4 final build, L4-C4 both models): asked how to work over SSH with no browser, neither agent gave
``keel auth login --key``. It sat only in ``keel auth login --help``; the helps they read (``keel --help``,
``keel open --help``) and ``keel auth --help`` named only a bare ``keel auth login``, which opens a browser. Each now
states the key sign-in as a fact.

Seeded red (2026-12-17, reverted by reversing the edit): the line taken out of ``keel open --help`` reds that arm
alone; the login help's own ``--key`` (the control, unchanged) stays green.
"""

from __future__ import annotations

import pytest
from click.testing import CliRunner


KEY_LINE = "keel auth login --key <your-api-key>"


@pytest.mark.parametrize("args", [["--help"], ["open", "--help"], ["auth", "--help"]])
def test_the_helps_an_agent_reads_state_the_key_sign_in(args):
    from keel.cli.main import cli

    out = CliRunner().invoke(cli, args).output
    assert KEY_LINE in out, out
    assert "SSH" in out


def test_control_the_login_help_still_names_its_key_option():
    from keel.cli.main import cli

    out = CliRunner().invoke(cli, ["auth", "login", "--help"]).output
    assert "--key" in out and "SSH" in out
