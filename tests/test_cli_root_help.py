"""L4-12 (F54) and L4-13 (F78): what `keel --help` says Keel is, and where compact JSON and `--full` are written down.

- The root docstring said "AI-native strategy development CLI", which names neither the venue nor what the CLI does.
- With level 1 on (every account, QD-117), `--format json` on the run, compare and study commands prints compact JSON
  and `--full` prints the whole answer (3D-27); only each command's own help said so, never `keel --help`,
  `docs/cli-reference.md` or the release notes.
"""

from __future__ import annotations

from pathlib import Path

import click
from click.testing import CliRunner
from keel.cli.main import cli
from keel.tools.outcomes import OUTCOMES
from keel.tools.outcomes import _toolsets
from keel.tools.outcomes._cli_adapter import CLI_COMPACT_CUTS, compact_commands, register_all
from keel.tools.outcomes._toolsets import (
    LEVEL1_CAPABILITIES,
    LEVEL1_OFF,
    LEVEL1_PENDING_CAPABILITIES,
    Level1State,
)

SDK = Path(__file__).resolve().parents[1]
ON = Level1State(on=True, capabilities=LEVEL1_CAPABILITIES - LEVEL1_PENDING_CAPABILITIES)


def _root_help(state: Level1State) -> str:
    root = click.Group("keel", help=cli.help)
    with _toolsets.level1_context(state):
        register_all(root, OUTCOMES)
        out = CliRunner().invoke(root, ["--help"], terminal_width=200)
    assert out.exit_code == 0, out.output
    return out.output


def test_the_root_help_says_what_keel_does():
    text = " ".join((cli.help or "").split())
    assert "AI-native" not in text
    for word in ("Hyperliquid", "backtest", "paper", "live"):
        assert word in text, word


def test_the_root_help_names_the_library_first_result():
    """J26 (L4-C4: both agents spent 3 to 14 calls reading --help before any work): the root help names the fastest
    first result, the library path, as commands. SEED (2026-12-17, reversed by reversing the edit): the second
    paragraph dropped from the docstring reds this arm; the what-Keel-does arm stays green."""
    for state in (ON, LEVEL1_OFF):
        text = " ".join(_root_help(state).split())
        order = [text.find(c) for c in ("keel library list", "keel library fork <slug>", "keel backtest run")]
        assert -1 not in order and order == sorted(order), text
    # Each named command is a real one on the root (not vacuous).
    with _toolsets.level1_context(LEVEL1_OFF):
        root = click.Group("keel")
        register_all(root, OUTCOMES)
        assert {"list", "fork"} <= set(root.commands["library"].commands)
        assert "run" in root.commands["backtest"].commands


def test_level1_root_help_names_every_compact_command_and_full():
    every = compact_commands(research=True)
    # Not vacuous: the seven commands of CLI_COMPACT_CUTS, each a real command.
    assert len(every) == len(CLI_COMPACT_CUTS) >= 7, every
    text = _root_help(ON)
    assert "--full for the whole answer" in text
    for command in compact_commands(research=_toolsets.research_served()):
        assert command in text, command


def test_off_the_root_help_names_no_full():
    # Control: level 1 off has no --full anywhere, so its root help never names one.
    assert "--full" not in _root_help(LEVEL1_OFF)


def test_the_cli_reference_and_the_release_notes_name_compact_json_and_full():
    reference = (SDK.parent / "docs" / "cli-reference.md").read_text()
    section = reference.split("## JSON Output", 1)[1].split("\n## ", 1)[0]
    assert "--full" in section and "left_out" in section
    for command in compact_commands(research=True):
        assert f"`{command}`" in section, command
    # The notes name it in the release that carried it, 0.12.0 (2026-12-17), read by its heading: a later release
    # adds a section above it, so a position ("the first dated section") stops finding it at the next version.
    changelog = (SDK / "CHANGELOG.md").read_text()
    parts = changelog.split("\n## [0.12.0] ", 1)
    assert len(parts) == 2, "the CHANGELOG has no [0.12.0] section"
    notes = parts[1].split("\n## [", 1)[0]
    assert "--full" in notes and "compact JSON" in notes


def test_the_cli_reference_names_the_hosted_screens_and_studies_as_served():
    """L4-15 (Q-6788): the reference names every hosted screen and study tool, with no switch left to state, and
    counts no skills in words (it said "eight" beside a list of nine)."""
    from keel.skills import BUNDLED_SKILLS
    from keel.tools.outcomes._toolsets import LISTED_RESEARCH_TOOLS, LISTED_SCREEN_TOOLS

    reference = (SDK.parent / "docs" / "cli-reference.md").read_text()
    line = next(x for x in reference.splitlines() if x.startswith("These commands are available in the CLI"))
    names = LISTED_SCREEN_TOOLS | LISTED_RESEARCH_TOOLS
    assert len(names) >= 7  # not vacuous
    for name in sorted(names):
        assert f"`{name}`" in line, name
    assert "flag is on" not in line and "while Research is on" not in line
    assert "unchanged" not in line
    words = ("one two three four five six seven eight nine ten eleven twelve").split()
    skills_line = next(x for x in reference.splitlines() if x.startswith("keel help skills "))
    said = [w for w in words if f" {w} " in f" {skills_line} "]
    assert said in ([], [words[len(BUNDLED_SKILLS) - 1]]), skills_line
