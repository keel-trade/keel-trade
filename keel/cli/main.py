"""Keel CLI — main entry point.

The CLI and MCP server bind to one shared outcome-tool surface defined
in `keel.tools.outcomes` (see spec §4 + §12). A few non-tool CLI verbs
live alongside as escape hatches:

  - `keel auth ...` — credential management (CLI-only; not an MCP tool)
  - `keel connector token` — a hosted-connector token from a connector key (CLI-only)
  - `keel mcp serve ...` — MCP stdio entrypoint (CLI-only)
  - `keel universe ...` — hand-edit local universe.yaml (CLI-only)
  - `keel skills ...` — skill management placeholder (Phase 2D rewrite)
"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _pkg_version

import click

from keel.cli.agent_mode import default_format


try:
    _KEEL_VERSION = _pkg_version("keel-trade")
except PackageNotFoundError:
    # Not pip-installed (unpacked .mcpb tree / source checkout): fall back
    # to the package's own version constant (kept true by test_version.py).
    from keel import __version__ as _KEEL_VERSION


#: The formats a script or an agent parses: a usage error answers in them as a refusal does.
_STRUCTURED_FORMATS = frozenset({"json", "table", "tsv"})


def _asked_format(ctx: click.Context) -> str:
    """The format the call asked for: a subcommand's own ``--format`` (still unparsed when its usage failed), else
    the root's, else the context's default (json for an agent)."""
    words = list(ctx.args)
    for i, word in enumerate(words):
        if word == "--format" and i + 1 < len(words):
            return words[i + 1]
        if word.startswith("--format="):
            return word.split("=", 1)[1]
    return (ctx.obj or {}).get("format") or default_format()


class KeelGroup(click.Group):
    """F24 (L4-05): Click's own usage errors (an unknown flag, a missing argument, a bad value) answer in the one
    refusal shape when the call asked for structured output, as every outcome refusal does: code ``usage_error``,
    cause ``invalid_input`` with level 1 on, Click's message, exit 2. A person at a terminal (human format) still gets
    Click's usage text. A usage error is raised while a subcommand's context is made, inside this group's
    :meth:`invoke`, so the root sees every one but a malformed root option."""

    def invoke(self, ctx: click.Context):
        try:
            return super().invoke(ctx)
        except click.UsageError as e:
            fmt = _asked_format(ctx)
            if fmt not in _STRUCTURED_FORMATS:
                raise
            from keel.errors import KeelError
            from keel.output import emit_error

            path = e.ctx.command_path if e.ctx is not None else ctx.command_path
            err = KeelError(
                e.format_message(),
                error_code="usage_error",
                exit_code=e.exit_code,
                suggestion=f"`{path} --help` prints its arguments and options.",
            )
            err.cause = "invalid_input"
            emit_error(err, fmt, tool=None, args=None)
            raise click.exceptions.Exit(e.exit_code) from None


@click.group(cls=KeelGroup)
@click.version_option(version=_KEEL_VERSION, prog_name="keel")
@click.option(
    "--format",
    "fmt",
    type=click.Choice(["json", "table", "tsv", "human"]),
    default=None,
    help="Output format (default: auto-detect from context)",
)
@click.option(
    "--dry-run",
    is_flag=True,
    # L2-44: a command that would act and has no dry run refuses the flag and does nothing.
    help="Preview without side effects, on commands that support it (reads, and commands with their own "
    "--dry-run); any other command refuses it and does nothing.",
)
@click.option("--verbose", is_flag=True, help="Verbose output")
@click.pass_context
def cli(ctx: click.Context, fmt: str | None, dry_run: bool, verbose: bool) -> None:
    """Keel: build, backtest and study strategies for Hyperliquid perps, run them on paper or live, and read every
    result, from the terminal.

    A first result with no strategy idea of your own: keel library list, keel library fork <slug>, then keel
    backtest run <strategy_id>.

    Signing in where no browser opens (SSH, CI):

    \b
        keel auth login --key <your-api-key>"""
    # Surface self-identification (spec 08 R5): commits made from the CLI
    # attribute as `cli` regardless of which client minted the token.
    from keel.surface import set_surface

    set_surface("cli")
    # Spec 09 CL-3c: the <48h anon-workspace expiry notice — one stderr
    # line, at most hourly, only while anonymous. Best-effort: a notice
    # failure must never break a command.
    try:
        from keel.anon import maybe_print_expiry_notice

        maybe_print_expiry_notice()
    except Exception:  # noqa: BLE001, S110 — nudge only; commands never fail on it
        pass
    ctx.ensure_object(dict)
    ctx.obj["format"] = fmt or default_format()
    ctx.obj["dry_run"] = dry_run
    ctx.obj["verbose"] = verbose


def _get_format(ctx: click.Context) -> str:
    """Get output format from Click context."""
    return ctx.obj.get("format", "json")


# ── Outcome tool surface (CLI + MCP share these) ────────────────────────

from keel.tools.outcomes import OUTCOMES
from keel.tools.outcomes import _bootstrap as _outcomes_bootstrap  # noqa: E402
from keel.tools.outcomes._cli_adapter import register_all as _outcomes_cli_register  # noqa: E402


_outcomes_bootstrap()
_outcomes_cli_register(cli, OUTCOMES)


# ── CLI-only escape-hatch verbs (not exposed as MCP tools) ──────────────

from keel.cli.commands.arm import arm  # noqa: E402
from keel.cli.commands.auth import auth  # noqa: E402
from keel.cli.commands.connector import connector  # noqa: E402
from keel.cli.commands.context import context  # noqa: E402
from keel.cli.commands.live_owner import limits as live_limits  # noqa: E402
from keel.cli.commands.live_owner import terms as live_terms  # noqa: E402
from keel.cli.commands.mcp_cmd import mcp  # noqa: E402
from keel.cli.commands.open_cmd import open_cmd  # noqa: E402
from keel.cli.commands.project import project  # noqa: E402
from keel.cli.commands.skills import skills  # noqa: E402
from keel.cli.commands.universe import universe  # noqa: E402


cli.add_command(auth)
# `keel login` is `keel auth login`: the first command a new person tries.
cli.add_command(auth.commands["login"], "login")
cli.add_command(mcp)
cli.add_command(universe)
cli.add_command(skills)
cli.add_command(arm)
cli.add_command(context)
cli.add_command(project)
cli.add_command(open_cmd)
cli.add_command(connector)
for _name, _command in (("limits", live_limits), ("terms", live_terms)):
    cli.commands["live"].add_command(_command, _name)


# ── L2-44: the global --dry-run on the hand-written commands ────────────
#
# The outcome commands refuse --dry-run where they would act (``_cli_adapter.dry_run_supported``). The hand-written
# ones above read no dry run either, so each that is not a read refuses it the same way, before it runs: `keel
# --dry-run context add` appended to the notes file. A new hand-written command refuses the flag until it is named
# here as a read.

#: The top-level names of the hand-written commands (everything added above).
_DRY_RUN_HAND_WRITTEN = frozenset(
    {"auth", "login", "mcp", "universe", "skills", "arm", "context", "project", "open", "connector"}
)
#: The hand-written commands that only read (they write no file, setting or request that changes anything).
_DRY_RUN_READS = frozenset(
    {
        ("auth", "whoami"),
        ("auth", "status"),
        ("arm", "status"),
        ("context", "show"),
        ("skills", "list"),
        ("skills", "show"),
        ("universe", "get"),
        ("universe", "categories"),
        ("universe", "instruments"),
        ("universe", "classes"),
        ("project", "hooks"),
        ("live", "limits", "show"),
        ("live", "terms", "show"),
        ("open",),
    }
)
_DRY_RUN_GUARD = "_keel_dry_run_guard"


def dry_run_guarded(command: click.Command) -> bool:
    """Whether ``command`` refuses the global ``--dry-run`` (L2-44)."""
    return bool(getattr(command.callback, _DRY_RUN_GUARD, False))


def _guard_dry_run(command: click.Command, path: tuple[str, ...]) -> None:
    if isinstance(command, click.Group):
        for name, sub in command.commands.items():
            _guard_dry_run(sub, (*path, name))
        return
    inner = command.callback
    if path in _DRY_RUN_READS or inner is None or dry_run_guarded(command):
        return

    def guarded(*args, **kwargs):
        ctx = click.get_current_context()
        if (ctx.obj or {}).get("dry_run"):
            from keel.tools.outcomes._cli_adapter import refuse_dry_run, typed_command

            refuse_dry_run(typed_command(), (ctx.obj or {}).get("format") or "json")
        return inner(*args, **kwargs)

    setattr(guarded, _DRY_RUN_GUARD, True)
    command.callback = guarded


for _name in sorted(_DRY_RUN_HAND_WRITTEN):
    _guard_dry_run(cli.commands[_name], (_name,))
_guard_dry_run(live_limits, ("live", "limits"))
_guard_dry_run(live_terms, ("live", "terms"))
