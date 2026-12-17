"""L2-45 (T3): the user context layer lives in the Keel config directory, read at call time.

``keel context`` and ``keel://context/user`` read and wrote ``~/.keel/context.md`` whatever ``KEEL_CONFIG_DIR`` said,
so every account on a machine shared one notes file: W03 Haiku's notes were read by W08 Opus on another account. The
user layer is now ``<config dir>/context.md``, ``KEEL_CONFIG_DIR`` read when the file is touched, with no fallback
read of ``~/.keel/context.md`` under another config dir (a fallback is the leak). Without the variable nothing moves.
Every account (a safety defect).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner
from keel.cli.main import cli
from keel.context import (
    append_user_context,
    home_context_path,
    init_user_context,
    read_layer,
    read_user_context,
    write_user_context,
)


@pytest.fixture
def home(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    monkeypatch.delenv("KEEL_CONFIG_DIR", raising=False)
    return tmp_path / "home"


def test_two_config_dirs_keep_two_files(home, monkeypatch, tmp_path):
    a, b = tmp_path / "acct-a", tmp_path / "acct-b"
    monkeypatch.setenv("KEEL_CONFIG_DIR", str(a))
    append_user_context("account A's note")
    assert home_context_path() == a / "context.md"

    monkeypatch.setenv("KEEL_CONFIG_DIR", str(b))
    assert home_context_path() == b / "context.md"
    entry = read_user_context()
    assert entry.exists is False and entry.body == ""
    write_user_context("# account B\n")
    assert "account A's note" not in read_layer("user").body  # the keel://context/user read

    monkeypatch.setenv("KEEL_CONFIG_DIR", str(a))
    body = read_user_context().body
    assert "account A's note" in body and "account B" not in body
    assert not (home / ".keel" / "context.md").exists()


def test_no_fallback_to_the_home_file_under_another_config_dir(home, monkeypatch, tmp_path):
    shared = home / ".keel" / "context.md"
    shared.parent.mkdir(parents=True)
    shared.write_text("another account's note\n", encoding="utf-8")
    monkeypatch.setenv("KEEL_CONFIG_DIR", str(tmp_path / "acct"))
    entry = read_user_context()
    assert entry.exists is False and entry.body == ""
    assert entry.source == tmp_path / "acct" / "context.md"


def test_without_the_variable_the_home_file_is_read_as_today(home):
    """Control arm: no KEEL_CONFIG_DIR, today's path and today's file."""
    assert home_context_path() == home / ".keel" / "context.md"
    init_user_context(user="me")
    assert (home / ".keel" / "context.md").exists()
    assert "# Keel context for me" in read_user_context().body


def test_cli_context_follows_the_config_dir_and_calls_it_this_machines_notes(
    home, monkeypatch, tmp_path
):
    monkeypatch.setenv("KEEL_CONFIG_DIR", str(tmp_path / "acct"))
    runner = CliRunner()
    result = runner.invoke(cli, ["--format", "json", "context", "add", "only in acct"])
    assert result.exit_code == 0, result.output
    assert "only in acct" in (tmp_path / "acct" / "context.md").read_text(encoding="utf-8")
    shown = json.loads(runner.invoke(cli, ["--format", "json", "context", "show"]).stdout)
    assert shown["exists"] is True and "only in acct" in shown["body"]
    assert shown["source"] == str(tmp_path / "acct" / "context.md")

    help_text = runner.invoke(cli, ["context", "--help"]).output
    assert "this machine's notes" in help_text
    assert "KEEL_CONFIG_DIR" in runner.invoke(cli, ["context", "add", "--help"]).output
