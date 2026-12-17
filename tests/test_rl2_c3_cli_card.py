"""L2-80 (A-17): CLI discovery in one read.

Opus's 16 CLI runs spent 107 calls and 800,000 characters on help pages: a group's help named its commands but not
their arguments, so agents read each leaf; a usage error taught one flag at a time; and the obvious forms failed
(``keel plan`` needs ``status``, ``keel deployments`` needs ``list``, ``strategy diff`` takes ``--ref-a``,
``components get`` is ``describe``, ``strategy search`` takes ``--query``, ``--refs`` takes one value a flag,
``strategy get <id>@4`` is refused). CLI help has no account: every account (plan section 8), additive.
"""

from __future__ import annotations

import json

import click
import pytest
from click.testing import CliRunner
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._base import OutcomeResult, ToolContext


_bootstrap()
SID = "str_" + "a" * 26
ON = _toolsets.Level1State(on=True, capabilities=frozenset(_toolsets.LEVEL1_CAPABILITIES))


def _root() -> click.Group:
    from keel.tools.outcomes._cli_adapter import register_all

    root = click.Group("keel", help="Keel.")
    register_all(root, OUTCOMES)
    return root


def _invoke(*argv: str, root: click.Group | None = None):
    return CliRunner().invoke(root or _root(), list(argv), obj={"format": "json"})


def _help(*argv: str, root: click.Group | None = None) -> str:
    out = _invoke(*argv, "--help", root=root)
    assert out.exit_code == 0, out.output
    return out.output


CARD_HEAD = "Each command with its arguments"


def _card(text: str) -> list[str]:
    """The card's lines: after its heading, up to the next blank line."""
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip().startswith(CARD_HEAD))
    out = []
    for line in lines[start + 1 :]:
        if not line.strip():
            break
        out.append(line.strip())
    return out


def _card_line(text: str, command: str) -> str:
    lines = [line for line in _card(text) if line.startswith(command + " ") or line == command]
    assert len(lines) == 1, (command, lines)
    return lines[0]


# ── A group's help is a command card ──


def test_a_groups_help_lists_each_command_with_its_arguments_on_one_line():
    text = _help("backtest")
    run = _card_line(text, "keel backtest run")
    assert run.startswith("keel backtest run STRATEGY_ID ")
    for flag in ("--start-date", "--end-date", "--version", "--config", "--no-wait"):
        assert flag in run, flag
    assert (
        "--format" not in run and "--present" not in run
    )  # every command has --format; --present is hidden
    assert _card_line(text, "keel backtest summarize").startswith("keel backtest summarize ")
    # An alias is named beside its command, not listed twice.
    positions = _card_line(text, "keel backtest positions")
    assert "(also: trades)" in positions
    assert not [line for line in _card(text) if line.startswith("keel backtest trades")]


def test_with_level1_on_the_card_names_the_level1_inputs_the_service_lists():
    with _toolsets.level1_context(ON):
        run = _card_line(_help("backtest"), "keel backtest run")
    assert "--conditions-of" in run and "--set" in run
    # Control arm: off, today's inputs only.
    run = _card_line(_help("backtest"), "keel backtest run")
    assert "--conditions-of" not in run and "--set" not in run


def test_the_live_help_names_the_views_and_a_required_option_is_unbracketed():
    text = _help("live")
    assert "--view positions|weights|trades" in text  # L2-46's usual call
    control = _card_line(text, "keel live control")
    assert "--action " in control and "[--action" not in control


def test_every_outcome_groups_card_covers_every_command():
    root = _root()
    ctx = click.Context(root, info_name="keel")
    groups = [
        n for n in root.list_commands(ctx) if isinstance(root.get_command(ctx, n), click.Group)
    ]
    assert len(groups) >= 15
    for name in groups:
        group = root.get_command(ctx, name)
        card = _card(_help(name, root=root))
        for leaf in group.list_commands(click.Context(group, info_name=name, parent=ctx)):
            command = group.get_command(ctx, leaf)
            if isinstance(command, click.Group):
                continue
            canonical = command.name
            assert any(line.startswith(f"keel {name} {canonical}") for line in card), (
                name,
                canonical,
            )


# ── A usage error prints the command's whole usage ──


def test_a_bad_flag_prints_the_leafs_usage():
    out = _invoke("backtest", "run", SID, "--bogus")
    assert out.exit_code == 2
    usage = next(line for line in out.output.splitlines() if line.startswith("Usage:"))
    assert "keel backtest run STRATEGY_ID" in usage
    assert "--start-date" in out.output and "--end-date" in out.output
    assert "No such option" in out.output and "--bogus" in out.output


def test_a_bad_value_prints_the_leafs_usage_with_the_values_it_takes():
    out = _invoke("live", "control", "dep_" + "b" * 26, "--action", "bogus")
    assert out.exit_code == 2
    usage = out.output.split("Try ")[0]
    assert "keel live control DEPLOYMENT_ID" in usage
    assert "--action pause|resume|stop|trigger" in " ".join(usage.split())


# ── The obvious forms work ──


def _record(request, name: str) -> list[dict]:
    seen: list[dict] = []

    def handler(args, ctx):
        seen.append(dict(args))
        return OutcomeResult(extra={"ok": True})

    tool = OUTCOMES[name]
    original = tool.handler
    object.__setattr__(tool, "handler", handler)
    request.addfinalizer(lambda: object.__setattr__(tool, "handler", original))
    return seen


@pytest.mark.parametrize(
    ("group", "default", "tool"),
    [("plan", "status", "keel_plan_usage"), ("deployments", "list", "keel_deployments_list")],
)
def test_a_group_alone_runs_its_usual_command(request, group, default, tool):
    seen = _record(request, tool)
    out = _invoke(group)
    assert out.exit_code == 0, out.output
    assert len(seen) == 1
    assert json.loads(out.output) == {"share_url": None, "ok": True}
    # The group's help still prints with --help, and names what it runs alone.
    assert f"keel {group} alone runs keel {group} {default}" in " ".join(_help(group).split())


def test_strategy_diff_takes_its_two_refs_as_positionals(request):
    seen = _record(request, "keel_strategy_diff")
    out = _invoke("strategy", "diff", "a.py", "b.py")
    assert out.exit_code == 0, out.output
    assert seen[-1]["ref_a"] == "a.py" and seen[-1]["ref_b"] == "b.py"
    out = _invoke("strategy", "diff", "--ref-a", "a.py", "--ref-b", "b.py")
    assert out.exit_code == 0, out.output
    assert seen[-1]["ref_a"] == "a.py" and seen[-1]["ref_b"] == "b.py"
    out = _invoke("strategy", "diff", "a.py")
    assert out.exit_code == 2 and "ref_b" in out.output
    out = _invoke("strategy", "diff", "a.py", "--ref-a", "c.py")
    assert out.exit_code == 2 and "given twice" in out.output


def test_strategy_search_takes_its_words_as_positionals(request):
    seen = _record(request, "keel_strategy_search")
    out = _invoke("strategy", "search", "momentum", "trend")
    assert out.exit_code == 0, out.output
    assert seen[-1]["query"] == "momentum trend"
    out = _invoke("strategy", "search", "--query", "carry")
    assert out.exit_code == 0 and seen[-1]["query"] == "carry"
    out = _invoke("strategy", "search")
    assert out.exit_code == 0 and "query" not in seen[-1]


def test_components_get_is_describe(request):
    seen = _record(request, "keel_components_get")
    out = _invoke("components", "get", "ROC")
    assert out.exit_code == 0, out.output
    assert seen[-1]["name"] == "ROC"


def test_strategy_get_takes_a_version_ref(request):
    seen = _record(request, "keel_strategy_get")
    out = _invoke("strategy", "get", SID + "@4")
    assert out.exit_code == 0, out.output
    assert seen[-1]["strategy_id"] == SID and seen[-1]["version"] == "4"
    # Control arm: a plain id keeps today's version default.
    out = _invoke("strategy", "get", SID)
    assert seen[-1]["strategy_id"] == SID and seen[-1]["version"] == "HEAD"


def test_a_repeatable_flag_says_so():
    with _toolsets.level1_context(ON):
        text = _help("find")
        get = _help("get")
    assert "Repeat --refs for each" in " ".join(text.split())
    assert "Repeat --refs for each" in " ".join(get.split())


def test_the_handler_sees_no_cli_only_key(request):
    """The positionals' Click destination is never an input name."""
    seen = _record(request, "keel_strategy_diff")
    _invoke("strategy", "diff", "a.py", "b.py")
    assert set(seen[-1]) <= set(OUTCOMES["keel_strategy_diff"].input_schema["properties"])


def test_a_get_with_the_fake_client_still_reads_the_id(monkeypatch):
    """The split happens before the id check, so the service is asked for the id and its version."""
    calls: list[str] = []

    class _Client:
        def get(self, path, **params):
            calls.append(path)
            raise RuntimeError("stop after the first read")

    monkeypatch.setattr(ToolContext, "get_client", lambda self: _Client())
    _invoke("strategy", "get", SID + "@4")
    assert calls and calls[0] == f"/v1/strategies/{SID}"
