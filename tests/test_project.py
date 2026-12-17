"""Tests for `keel project init` (spec §10 templates + hooks)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from keel.cli.main import cli
from keel.project import init_project, render_template


runner = CliRunner()


def test_render_template_includes_required_sections():
    body = render_template(project_name="funding-carry-v2")
    assert "# Project: funding-carry-v2" in body
    assert "## What Keel is" in body
    assert "## Keel" in body
    assert "## Recommended workflow" in body
    assert "## Where to find help" in body


def test_init_project_writes_all_files(tmp_path):
    written = init_project(cwd=tmp_path)
    paths = {w.path.name for w in written}
    assert paths == {"CLAUDE.md", "AGENTS.md", ".cursorrules", "rules.md", "workspace.yaml"}
    # All files should exist
    for w in written:
        assert w.path.exists()
        assert w.skipped is False


def test_init_project_skips_existing_without_force(tmp_path):
    (tmp_path / "CLAUDE.md").write_text("# already here\n")
    written = init_project(cwd=tmp_path)
    claude = next(w for w in written if w.path.name == "CLAUDE.md")
    assert claude.skipped is True
    assert claude.existed_before is True
    # And the existing content is preserved.
    assert (tmp_path / "CLAUDE.md").read_text() == "# already here\n"


def test_init_project_overwrites_with_force(tmp_path):
    (tmp_path / "CLAUDE.md").write_text("# already here\n")
    written = init_project(cwd=tmp_path, force=True)
    claude = next(w for w in written if w.path.name == "CLAUDE.md")
    assert claude.skipped is False
    assert claude.existed_before is True
    # Content replaced.
    body = (tmp_path / "CLAUDE.md").read_text()
    assert "## What Keel is" in body


def test_cli_project_init(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(cli, ["--format", "json", "project", "init"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)
    assert "files" in data
    assert len(data["files"]) == 5
    assert (tmp_path / "CLAUDE.md").exists()


def test_cli_project_hooks_prints_config():
    result = runner.invoke(cli, ["project", "hooks"])
    assert result.exit_code == 0
    out = result.output
    assert '"hooks"' in out
    assert "keel_backtest_run" in out
    assert "pre_tool_use" in out


# ── Q-9649: the template names only things that exist ──────────────────────

import re  # noqa: E402

import click  # noqa: E402

from keel.context import read_project_context  # noqa: E402
from keel.skills import list_skills  # noqa: E402


def _cli_command(words: list[str]) -> tuple[click.Command, list[str]]:
    """Resolve the longest command path in `words`; return it and the words left over."""
    ctx = click.Context(cli)
    cmd: click.Command = cli
    rest = list(words)
    while rest and isinstance(cmd, click.Group):
        nxt = cmd.get_command(ctx, rest[0])
        if nxt is None:
            break
        cmd, rest = nxt, rest[1:]
    return cmd, rest


def test_every_command_and_flag_the_template_names_exists():
    body = render_template(project_name="p")
    commands = re.findall(r"`(keel [^`]+)`", body)
    # Not vacuous: the workflow, help and conventions lines name about ten commands.
    assert len(commands) >= 8, commands
    bad = []
    for text in commands:
        words = text.split()[1:]
        cmd, rest = _cli_command(words)
        if cmd is cli:
            bad.append((text, "no such command"))
            continue
        flags = {opt for p in cmd.params for opt in (*p.opts, *p.secondary_opts)}
        for word in rest:
            if word.startswith("--") and word not in flags:
                bad.append((text, word))
    assert bad == []


def test_the_template_names_no_cache_variable_or_hook_and_counts_the_skills():
    body = render_template(project_name="p")
    assert "KEEL_CACHE_PATH" not in body
    assert "hook" not in body.split("## Where to find help")[0].lower()
    assert f"`keel skills list` — {len(list_skills())} skills" in body


def test_project_init_leaves_a_project_context_to_read(tmp_path):
    # The first workflow step reads keel://context/project; in the folder `project init` just made it is not empty.
    init_project(cwd=tmp_path)
    entry = read_project_context(cwd=tmp_path)
    assert entry.exists
    assert "Strategy:" in entry.body

