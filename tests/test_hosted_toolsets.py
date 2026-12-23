"""Hosted toolset profile (spec 01 R2).

A ``hosted`` execution mode excludes the 8 filesystem/browser-bound
tools, expressed in the toolset machinery (`_toolsets.is_tool_loaded` +
`OutcomeTool.local_only`) — NOT ad-hoc server-side filtering — so
CLI/local behavior is unchanged. Workspace-optional tools no-op their
local branches server-side.
"""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest
from keel.errors import KeelError
from keel.hosting import bind_request_credentials, clear_request_credentials
from keel.tools.outcomes import OUTCOMES, _bootstrap
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._mcp_adapter import loaded_tool_names
from keel.tools.outcomes._toolsets import LEVEL1_CAPABILITIES, Level1State, level1_context


HOSTED_EXCLUDED = {
    "keel_strategy_checkout",
    "keel_strategy_push",
    "keel_strategy_pull",
    "keel_strategy_status",
    "keel_strategy_discard",
    "keel_strategy_workspaces",
    "keel_auth_login",
    "keel_auth_logout",
    "keel_accounts_connect",  # agentic-finance spec 08: signs with the caller's own wallet
}

ALL_TOOLSETS_ENV = "read-only,backtest,share,live-read,paper,live-write"


@pytest.fixture(autouse=True)
def _bootstrap_registry():
    _bootstrap()
    clear_request_credentials()
    yield
    clear_request_credentials()


# ---------------------------------------------------------------------------
# Toolset machinery — the exclusion itself
# ---------------------------------------------------------------------------


def test_exactly_the_reviewed_tools_are_local_only():
    """The spec 01 R2 list and the wallet-signing connect, exactly — no more, no fewer. A new
    FS-bound tool must declare local_only=True to join this set."""
    local_only = {t.name for t in OUTCOMES.values() if t.local_only}
    assert local_only == HOSTED_EXCLUDED


def test_hosted_loads_everything_except_the_local_only(monkeypatch):
    monkeypatch.setenv("KEEL_TOOLSETS", ALL_TOOLSETS_ENV)
    monkeypatch.setenv("KEEL_EXECUTION_MODE", "hosted")
    hosted = set(loaded_tool_names(OUTCOMES))
    cli_only = {t.name for t in OUTCOMES.values() if t.cli_only}
    # The suite's caller is level 1 off (tests/conftest.py): the level 1 tools are not loaded for it.
    level1 = {t.name for t in OUTCOMES.values() if t.level1 is not None}
    assert hosted == set(OUTCOMES) - HOSTED_EXCLUDED - cli_only - level1
    assert hosted.isdisjoint(HOSTED_EXCLUDED)


def test_local_mode_tool_surface_is_unchanged(monkeypatch):
    """CLI/local MCP keeps the full surface — the exclusion never fires
    outside hosted mode."""
    monkeypatch.setenv("KEEL_TOOLSETS", ALL_TOOLSETS_ENV)
    monkeypatch.delenv("KEEL_EXECUTION_MODE", raising=False)
    cli_only = {t.name for t in OUTCOMES.values() if t.cli_only}
    # The suite's caller is level 1 off (tests/conftest.py): the level 1 tools are not loaded for it.
    level1 = {t.name for t in OUTCOMES.values() if t.level1 is not None}
    assert set(loaded_tool_names(OUTCOMES)) == set(OUTCOMES) - cli_only - level1


def test_exactly_the_reviewed_cli_only_tools_and_the_cli_still_registers_them():
    """L13 §2b: five screen commands are CLI-only — absent from MCP on every
    profile, still `keel` commands.

    # SEED (L13, 2026-11-03): drop `cli_only=True` from
    # `keel/tools/outcomes/screener_copy.py` — this reds. Reverse the edit.
    """
    import click
    from keel.tools.outcomes._cli_adapter import register_all as cli_register_all

    from tests._research_delta import RESEARCH_CLI_ONLY
    from tests._screeners_delta import SCREENER_CLI_ONLY

    # Research's CLI-only verbs (07 §2.2, AT-1).
    cli_only = {t.name for t in OUTCOMES.values() if t.cli_only}
    # ... and agentic-finance's `keel work` (an MCP client asks keel_find(question="work")) and `keel paper renew`.
    assert cli_only == SCREENER_CLI_ONLY | RESEARCH_CLI_ONLY | {
        "keel_work_list",
        "keel_paper_renew",
    }
    root = click.Group("keel")
    # Level 1 with every capability: `keel work` is a command once the service lists `orders`.
    with level1_context(Level1State(on=True, capabilities=LEVEL1_CAPABILITIES)):
        cli_register_all(root, OUTCOMES)
    for name in sorted(cli_only):
        node = root
        for part in OUTCOMES[name].cli_path:
            node = node.commands.get(part)
            assert node is not None, f"CLI lost {name}"


def test_cli_registration_ignores_hosted_exclusion(monkeypatch):
    """The CLI adapter registers from OUTCOMES directly (all commands,
    every mode) — hosted exclusion must not leak into the CLI even if
    the env var were set in the CLI process."""
    monkeypatch.setenv("KEEL_EXECUTION_MODE", "hosted")
    import click
    from keel.tools.outcomes._cli_adapter import register_all as cli_register_all

    root = click.Group("keel")
    cli_register_all(root, OUTCOMES)

    def _resolve(path: tuple[str, ...]):
        node = root
        for part in path:
            node = node.commands.get(part)
            if node is None:
                return None
        return node

    for name in HOSTED_EXCLUDED:
        if OUTCOMES[name].mcp_only:
            # auth login/logout: the CLI surface is hand-rolled in
            # keel.cli (not adapter-generated) — out of adapter scope.
            continue
        assert _resolve(OUTCOMES[name].cli_path) is not None, f"CLI lost {name}"


# ---------------------------------------------------------------------------
# Workspace-optional tools — hosted no-op of local branches
# ---------------------------------------------------------------------------


def test_strategy_diff_hosted_never_reads_pod_files(monkeypatch, tmp_path):
    """An existing pod file path must NOT be readable through diff refs
    hosted-side (information disclosure + wrong semantics)."""
    monkeypatch.setenv("KEEL_EXECUTION_MODE", "hosted")
    from keel.tools.outcomes.strategy_diff import _read_path_or_source

    secret = tmp_path / "secret.py"
    secret.write_text("TOP-SECRET-POD-CONTENT")

    with pytest.raises(KeelError) as exc_info:
        _read_path_or_source(str(secret))
    assert "TOP-SECRET-POD-CONTENT" not in str(exc_info.value.to_envelope())
    assert "hosted" in str(exc_info.value).lower()

    # Multi-line inline DSL still passes straight through.
    dsl = "Globals(target_timeframe='4h')\nPipeline(steps=[])"
    assert _read_path_or_source(dsl) == dsl


def test_strategy_diff_local_still_reads_files(monkeypatch, tmp_path):
    monkeypatch.delenv("KEEL_EXECUTION_MODE", raising=False)
    from keel.tools.outcomes.strategy_diff import _read_path_or_source

    f = tmp_path / "s.py"
    f.write_text("local file contents")
    assert _read_path_or_source(str(f)) == "local file contents"


def test_strategy_compose_hosted_rejects_source_file(monkeypatch, tmp_path):
    monkeypatch.setenv("KEEL_EXECUTION_MODE", "hosted")
    from keel.tools.outcomes.strategy_compose import _read_source

    f = tmp_path / "strategy.py"
    f.write_text("Globals()")
    with pytest.raises(KeelError) as exc_info:
        _read_source({"source_file": str(f)})
    envelope = exc_info.value.to_envelope()
    assert envelope["code"] == "usage_error"
    assert "source" in envelope["what_was_expected"]
    # Inline source is unaffected.
    assert _read_source({"source": "Globals()"}) == "Globals()"


def test_backtest_run_hosted_skips_divergence_guard(monkeypatch):
    """Hosted: no caller FS → the local-divergence guard must not even
    probe the workspace layer (pod paths are meaningless)."""
    monkeypatch.setenv("KEEL_EXECUTION_MODE", "hosted")

    def _boom(*a, **k):  # pragma: no cover — must not be called
        raise AssertionError("workspace layer must not be touched hosted-side")

    monkeypatch.setattr("keel.workspace.get_workspace", _boom)
    bind_request_credentials(token="caller-tok", api_url="https://staging-api.test")

    submitted = {"id": "bt_hosted1", "status": "queued", "strategy_id": "strat_x"}
    # The handler also runs the best-effort ownership projection
    # (`_ownership.fetch_projection` → ONE GET to /v1/strategy-work since
    # Q-0533; it was two GETs against the work-session routes before).
    # Unstubbed it would reach the real `api_url` bound above; the empty dict
    # is the no-hint-fields branch this test's assertions expect.
    with (
        patch("keel.client.KeelClient.post", return_value=submitted),
        patch("keel.client.KeelClient.get", return_value={}),
    ):
        result = OUTCOMES["keel_backtest_run"].handler(
            {
                "strategy_id": "strat_x",
                "start_date": "2025-01-01",
                "end_date": "2025-06-30",
                "wait": False,
            },
            ToolContext(is_tty=False),
        )
    assert result.run_id == "bt_hosted1"


def test_strategy_search_hosted_never_lists_local_workspaces(monkeypatch):
    monkeypatch.setenv("KEEL_EXECUTION_MODE", "hosted")

    def _boom(*a, **k):  # pragma: no cover — must not be called
        raise AssertionError("local workspace listing must not run hosted-side")

    monkeypatch.setattr("keel.workspace.list_workspaces", _boom)
    bind_request_credentials(token="caller-tok", api_url="https://staging-api.test")

    remote = {"items": [{"id": "strat_1", "name": "Alpha", "org_id": "org_1"}]}
    with patch("keel.client.KeelClient.get", return_value=remote):
        # is_tty=True is the worst case — the only branch that merges
        # local workspaces in local mode.
        result = OUTCOMES["keel_strategy_search"].handler({}, ToolContext(is_tty=True))
    ids = {r["strategy_id"] for r in result.extra["results"]}
    assert ids == {"strat_1"}


def test_hosted_status_reports_hosted_visible_tools(monkeypatch):
    """keel_account_status's tools_visible mirrors the hosted registration set."""
    monkeypatch.setenv("KEEL_TOOLSETS", ALL_TOOLSETS_ENV)
    monkeypatch.setenv("KEEL_EXECUTION_MODE", "hosted")
    bind_request_credentials(token="caller-tok", api_url="https://staging-api.test")

    with (
        patch(
            "keel.auth.get_identity",
            return_value={
                "principal": {"id": "prn_1"},
                "org": {"id": "org_1", "name": "o", "plan": "free"},
                "credential_scopes": [],
            },
        ),
        patch("keel.client.KeelClient.get", return_value={"balances": []}),
    ):
        result = OUTCOMES["keel_account_status"].handler({}, ToolContext(is_tty=False))
    visible = set(result.extra["tools_visible"])
    cli_only = {t.name for t in OUTCOMES.values() if t.cli_only}
    # The suite's caller is level 1 off (tests/conftest.py): the level 1 tools are not visible to it.
    level1 = {t.name for t in OUTCOMES.values() if t.level1 is not None}
    assert visible == set(OUTCOMES) - HOSTED_EXCLUDED - cli_only - level1
    assert json.loads(json.dumps(result.extra))  # envelope stays serializable
