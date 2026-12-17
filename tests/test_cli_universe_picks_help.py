"""`keel universe set --help` lists the five pick options only while KEEL_UNIVERSE_PICKS is on.

With the switch off (prod), the CLI's listed surface, and so the generated tool reference that keel-site
publishes, is main's; the options still parse, and keel-api refuses them with its "not available yet"
(golive review B, finding 8c). `test_cli_universe_picks.py` pins the ON arm's behaviour.
"""

from __future__ import annotations

import importlib

import pytest
from click.testing import CliRunner
from keel.cli.main import cli  # noqa: F401  first: the commands module imports main's helpers
from pipeline_engine import universe_picks_switch as sw

PICK_FLAGS = ("--picks", "--all", "--top-fraction", "--min-history", "--exclude-tags")


@pytest.fixture
def set_help(monkeypatch):
    """`universe set --help` from the commands module re-imported under a given switch value."""
    import keel.cli.commands.universe as mod

    def run(value: str | None) -> str:
        if value is None:
            monkeypatch.delenv(sw.ENV_VAR, raising=False)
        else:
            monkeypatch.setenv(sw.ENV_VAR, value)
        sw.reset_universe_picks_switch()
        fresh = importlib.reload(mod)
        result = CliRunner().invoke(fresh.universe, ["set", "--help"])
        assert result.exit_code == 0, result.output
        return result.output

    yield run
    monkeypatch.delenv(sw.ENV_VAR, raising=False)
    sw.reset_universe_picks_switch()
    importlib.reload(mod)
    sw.reset_universe_picks_switch()


def test_off_lists_mains_options_and_none_of_the_picks(set_help):
    out = set_help(None)
    assert "--asset-classes" in out and "--volume-quartiles" in out  # not vacuous: main's options are listed
    for flag in PICK_FLAGS:
        assert flag not in out


def test_on_lists_the_five_pick_options(set_help):
    out = set_help("on")
    for flag in PICK_FLAGS:
        assert flag in out
