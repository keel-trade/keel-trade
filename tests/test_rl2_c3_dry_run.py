"""L2-44 (T2, A-26): the global ``keel --dry-run`` is honoured or refused, never ignored.

J09 Opus ran ``keel --dry-run paper deploy`` and started a real paper book: the flag reached every handler as
``ctx.dry_run`` and only the tools with their own ``dry_run`` input read it. Every other write ignored it. The CLI
now refuses the flag, before the handler runs, on a command that is not a read and has no dry run of its own; a read
still runs and a command with its own dry run still previews. Every account (a safety defect), level 1 on or off.
"""

from __future__ import annotations

import json

import pytest
from click.testing import CliRunner
from keel.cli.main import cli
from keel.tools.outcomes import OUTCOMES, _bootstrap
from keel.tools.outcomes._base import OutcomeResult, ToolContext
from keel.tools.outcomes._toolsets import LEVEL1_CAPABILITIES, Level1State, level1_context


_bootstrap()
SID = "str_" + "a" * 26


class _Client:
    """Records every request; a paper deploy's POST answers as a started book would."""

    def __init__(self):
        self.calls: list[tuple] = []

    def get(self, path, **params):
        self.calls.append(("get", path))
        return {}

    def post(self, path, json=None, **params):
        self.calls.append(("post", path, json))
        return {"deployment_id": "dep_" + "b" * 26, "status": "running"}

    def patch(self, path, json=None, **params):
        self.calls.append(("patch", path, json))
        return {}

    def delete(self, path, **params):
        self.calls.append(("delete", path))
        return {}


def _writes(client: _Client) -> list[tuple]:
    return [c for c in client.calls if c[0] != "get"]


@pytest.mark.parametrize("fmt", ["json", "human"])
def test_dry_run_paper_deploy_is_refused_and_sends_nothing(monkeypatch, fmt):
    client = _Client()
    monkeypatch.setattr(ToolContext, "get_client", lambda self: client)
    result = CliRunner().invoke(cli, ["--format", fmt, "--dry-run", "paper", "deploy", SID])
    assert result.exit_code == 2, result.output
    assert _writes(client) == [], client.calls
    said = result.stderr
    assert "`keel paper deploy` has no dry run; nothing was done." in said
    if fmt == "json":
        envelope = json.loads(said)
        assert envelope["code"] == "usage_error"
        assert envelope["detail"] == {
            "reason": "dry_run_unsupported",
            "command": "keel paper deploy",
        }


def test_without_dry_run_the_same_deploy_posts(monkeypatch):
    """Control arm: the refusal reacts to the flag, not to the command."""
    client = _Client()
    monkeypatch.setattr(ToolContext, "get_client", lambda self: client)
    CliRunner().invoke(cli, ["--format", "json", "paper", "deploy", SID])
    assert [c[1] for c in _writes(client)] == ["/v1/paper"]


def _record_handler(request, name: str) -> list[ToolContext]:
    """Swap the (frozen) tool's handler for one that records its context; restored after the test."""
    seen: list[ToolContext] = []

    def handler(args, ctx):
        seen.append(ctx)
        return OutcomeResult(extra={"ok": True})

    tool = OUTCOMES[name]
    original = tool.handler
    object.__setattr__(tool, "handler", handler)
    request.addfinalizer(lambda: object.__setattr__(tool, "handler", original))
    return seen


def test_a_command_with_its_own_dry_run_still_previews(request):
    seen = _record_handler(request, "keel_strategy_compose")
    result = CliRunner().invoke(
        cli, ["--format", "json", "--dry-run", "strategy", "compose", "--source", "x = 1"]
    )
    assert result.exit_code == 0, result.output
    assert len(seen) == 1 and seen[0].dry_run is True


def test_a_read_with_dry_run_still_runs(request):
    seen = _record_handler(request, "keel_strategy_get")
    result = CliRunner().invoke(cli, ["--format", "json", "--dry-run", "strategy", "get", SID])
    assert result.exit_code == 0, result.output
    assert len(seen) == 1


@pytest.mark.parametrize(
    "argv",
    [
        ["live", "deploy", SID],
        ["paper", "control", "dep_" + "b" * 26, "--action", "stop", "--yes"],
        ["share", "create", SID, "--yes"],
        ["strategy", "delete", SID, "--yes"],
        ["backtest", "run", SID],
    ],
)
def test_other_writes_are_refused_before_their_handler(request, argv):
    tool = next(t for t in OUTCOMES.values() if t.cli_path == tuple(argv[:2]))
    seen = _record_handler(request, tool.name)
    result = CliRunner().invoke(cli, ["--format", "json", "--dry-run", *argv])
    assert result.exit_code == 2, result.output
    assert seen == []
    assert f"`keel {argv[0]} {argv[1]}` has no dry run" in result.stderr


def test_the_rule_reads_the_marking_and_the_input():
    """Every registered tool is either a read, takes its own dry_run, or is refused; the refused set is not empty
    and holds the writes J09 and the plan name."""
    from keel.tools.outcomes._base import without_level1_inputs
    from keel.tools.outcomes._cli_adapter import dry_run_supported

    refused = {name for name, tool in OUTCOMES.items() if not dry_run_supported(tool)}
    reads = {n for n, t in OUTCOMES.items() if t.annotations.get("readOnlyHint") is True}
    # Level 1 is off here: a dry_run input the service does not list yet is not a dry run (agentic-finance).
    own = {
        n
        for n, t in OUTCOMES.items()
        if "dry_run" in (without_level1_inputs(t.input_schema).get("properties") or {})
    }
    assert len(refused) > 0 and len(reads) > 0 and len(own) > 0
    assert refused == set(OUTCOMES) - reads - own
    assert {
        "keel_paper_deploy",
        "keel_live_deploy",
        "keel_paper_control",
        "keel_share_create",
        "keel_record",
        "keel_strategy_delete",
    } <= refused
    assert {
        "keel_strategy_compose",
        "keel_screener_view_set",
        "keel_research_view_set",
    } <= own - refused
    with level1_context(Level1State(on=True, capabilities=LEVEL1_CAPABILITIES)):
        for name in ("keel_backtest_run", "keel_paper_deploy"):
            assert dry_run_supported(OUTCOMES[name]), name  # once the service lists `orders`
        assert not dry_run_supported(OUTCOMES["keel_live_deploy"])  # control


# ── The hand-written commands (keel context, keel universe, keel arm, keel auth, …) ──


@pytest.fixture
def config_dir(monkeypatch, tmp_path):
    # The home directory too: before L2-45 the user layer ignored KEEL_CONFIG_DIR, and a red run of this file wrote
    # to the real ~/.keel/context.md.
    from pathlib import Path

    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    monkeypatch.setenv("KEEL_CONFIG_DIR", str(tmp_path / "cfg"))
    return tmp_path / "cfg"


def test_dry_run_context_add_writes_nothing(config_dir):
    from keel.context import home_context_path

    notes = home_context_path()
    result = CliRunner().invoke(cli, ["--format", "json", "--dry-run", "context", "add", "a note"])
    assert result.exit_code == 2, result.output
    assert "`keel context add` has no dry run; nothing was done." in result.stderr
    assert not notes.exists()
    # Control arm: the same command without the flag writes.
    result = CliRunner().invoke(cli, ["--format", "json", "context", "add", "a note"])
    assert result.exit_code == 0, result.output
    assert "a note" in notes.read_text(encoding="utf-8")


def test_dry_run_context_show_still_reads(config_dir):
    result = CliRunner().invoke(cli, ["--format", "json", "--dry-run", "context", "show"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["layer"] == "user"


def _leaves(group, path=()):
    import click

    for name, cmd in group.commands.items():
        if isinstance(cmd, click.Group):
            yield from _leaves(cmd, (*path, name))
        else:
            yield (*path, name), cmd


def test_every_hand_written_leaf_is_guarded_or_a_named_read():
    from keel.cli.main import _DRY_RUN_HAND_WRITTEN, _DRY_RUN_READS, dry_run_guarded

    # `keel live` is generated, except the owner's two hand-written groups under it.
    owner = (("live", "limits"), ("live", "terms"))
    hand = [
        (path, cmd)
        for path, cmd in _leaves(cli)
        if path[0] in _DRY_RUN_HAND_WRITTEN or path[:2] in owner
    ]
    assert len(hand) >= 20
    guarded = {path for path, cmd in hand if dry_run_guarded(cmd)}
    reads = {path for path, _ in hand} - guarded
    assert reads == set(_DRY_RUN_READS)
    assert (
        ("context", "add") in guarded
        and ("universe", "set") in guarded
        and ("mcp", "serve") in guarded
        and ("live", "limits", "set") in guarded
        and ("live", "terms", "accept") in guarded
    )
