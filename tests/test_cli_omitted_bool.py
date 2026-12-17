"""Q-7581: an omitted boolean flag with no schema default reaches the handler as "not given", never False.

`keel share create str_x --permission fork` was refused with "contradicts include_source=False": the CLI adapter
gave every boolean option without a schema default a Click default of False, so an omitted `--include-source`
reached `keel_share_create` as an explicit False, while MCP sends no key at all.
"""

from __future__ import annotations

import click
import pytest
from click.testing import CliRunner
from keel.cli.main import cli
from keel.errors import KeelError
from keel.tools.outcomes import OUTCOMES, _bootstrap
from keel.tools.outcomes._base import ToolContext


def _no_default_booleans() -> list[tuple[str, str]]:
    _bootstrap()
    found = []
    for name, tool in sorted(OUTCOMES.items()):
        if not getattr(tool, "cli_path", None):
            continue
        for prop, schema in (tool.input_schema or {}).get("properties", {}).items():
            kind = schema.get("type")
            if (kind == "boolean" or (isinstance(kind, list) and "boolean" in kind)) and "default" not in schema:
                found.append((name, prop))
    return found


def _command(path: tuple[str, ...]) -> click.Command | None:
    # None when the command is not on this CLI (a level 1 or Research command on an account without it).
    ctx = click.Context(cli)
    cmd: click.Command = cli
    for part in path:
        assert isinstance(cmd, click.Group), path
        nxt = cmd.get_command(ctx, part)
        if nxt is None:
            return None
        cmd = nxt
    return cmd


def test_every_boolean_without_a_schema_default_is_none_when_omitted():
    pairs = _no_default_booleans()
    # Not vacuous: share_create's two and the research resume/retry flags are among them.
    assert len(pairs) >= 10, pairs
    assert ("keel_share_create", "include_source") in pairs
    wrong, checked = [], []
    for name, prop in pairs:
        cmd = _command(OUTCOMES[name].cli_path)
        params = {p.name: p for p in cmd.params} if cmd is not None else {}
        if prop in params:
            checked.append((name, prop))
            if params[prop].default is not None:
                wrong.append((name, prop, params[prop].default))
    assert ("keel_share_create", "include_source") in checked
    assert len(checked) >= 10, checked
    assert wrong == []


class _Reached(KeelError):
    pass


def _reach_client(self):
    raise _Reached("reached the client", error_code="reached_client", exit_code=3)


def test_share_create_permission_fork_alone_reaches_the_api(monkeypatch):
    monkeypatch.setattr(ToolContext, "get_client", _reach_client)
    result = CliRunner().invoke(
        cli, ["share", "create", "str_abc123", "--permission", "fork", "--yes", "--format", "json"]
    )
    assert "contradicts" not in result.output, result.output
    assert "reached_client" in result.output, result.output


@pytest.mark.parametrize(
    "extra", [["--no-include-source"], ["--include-source", "--permission", "view"]], ids=["false", "view"]
)
def test_a_disagreeing_pair_is_still_refused_before_the_api(monkeypatch, extra):
    # Control: the refusal itself is live, so the arm above greens on the omitted flag, not on a dead check.
    monkeypatch.setattr(ToolContext, "get_client", _reach_client)
    args = ["share", "create", "str_abc123", "--yes", "--format", "json"]
    args += extra if "--permission" in extra else ["--permission", "fork", *extra]
    result = CliRunner().invoke(cli, args)
    assert "contradicts" in result.output, result.output
    assert "reached_client" not in result.output
