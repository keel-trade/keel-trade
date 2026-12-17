"""F125 (L4-02): the hand-written groups print the command card the outcome groups print (L2-80).

`keel auth --help`, `keel universe --help`, `keel context --help`, `keel arm --help`, `keel project --help` and
`keel skills --help` named their commands but not their arguments, so an agent read every leaf, and a usage error on
one of their commands taught one flag a round.
"""

from __future__ import annotations

import click
import pytest
from click.testing import CliRunner
from keel.cli.main import cli
from keel.tools.outcomes._cli_adapter import CARD_HEADING, CardCommand

HAND_WRITTEN = ("auth", "universe", "context", "arm", "project", "skills")


def _help(*argv: str) -> str:
    out = CliRunner().invoke(cli, [*argv, "--help"], terminal_width=200)
    assert out.exit_code == 0, out.output
    return out.output


def _leaves(group: click.Group, path: tuple[str, ...]) -> list[tuple[tuple[str, ...], click.Command]]:
    out = []
    for name, command in group.commands.items():
        if command.hidden:
            continue
        if isinstance(command, click.Group):
            out += _leaves(command, (*path, name))
        else:
            out.append(((*path, name), command))
    return out


@pytest.mark.parametrize("name", HAND_WRITTEN)
def test_a_hand_written_group_prints_its_card(name):
    leaves = _leaves(cli.commands[name], (name,))
    assert leaves  # not vacuous: the group has commands
    text = _help(name)
    assert CARD_HEADING in text
    for path, _command in leaves:
        assert f"keel {' '.join(path)}" in text, path


def test_every_hand_written_command_is_a_card_command():
    leaves = [leaf for name in HAND_WRITTEN for leaf in _leaves(cli.commands[name], (name,))]
    assert len(leaves) >= 20, len(leaves)
    assert [p for p, c in leaves if not isinstance(c, CardCommand)] == []


def test_a_usage_error_prints_every_option_of_the_command():
    out = CliRunner().invoke(cli, ["--format", "human", "arm", "live", "set", "--bogus"])
    assert out.exit_code == 2
    assert "--account" in out.stderr and "--ttl" in out.stderr, out.stderr


def test_an_outcome_group_still_prints_its_card():
    # Control: the outcome groups' card is unchanged by the hand-written groups' class.
    assert CARD_HEADING in _help("backtest") and "keel backtest run" in _help("backtest")
