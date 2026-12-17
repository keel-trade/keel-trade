"""The CLI's share help names no host (round 3d item 3D-25, its help half; c W32, b2 W40).

`keel --help` said "Publish strategies and backtests at public usekeel.io/share URLs" and `keel share end --help`'s
example was "keel share end https://app.usekeel.io/share/<share id>": production's hosts, read on staging, where a
share's link is on another root. The help now says "a share link or its id", with `keel share end <share id>`. The
hosts in answers are lane C's half. Help text only, for every account (the plan's "all").

Every arm builds no network request (the suite's airlock).
"""

from __future__ import annotations

import click
from click.testing import CliRunner
from keel.tools.outcomes import OUTCOMES, _bootstrap, _cli_adapter, _toolsets


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset(_toolsets.LEVEL1_CAPABILITIES))
HOSTS = ("usekeel.io", "https://", "tailf4d598")


def _help(*path: str, state=ON) -> str:
    root = click.Group(name="keel")
    with _toolsets.level1_context(state):
        _cli_adapter.register_all(root, OUTCOMES)
        return CliRunner().invoke(root, [*path, "--help"]).output


def test_share_end_help_names_no_host():
    out = _help("share", "end")
    assert "keel share end <share id>" in out, out
    assert not [host for host in HOSTS if host in out], out


def test_the_share_group_names_no_host():
    for state in (ON, _toolsets.LEVEL1_OFF):
        out = _help("share", state=state)
        assert "share" in out.lower() and "Publish" in out, out
        assert not [host for host in HOSTS if host in out], out
    assert "usekeel.io" not in _cli_adapter._GROUP_HELP[("share",)]
