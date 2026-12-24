"""Render an OutcomeTool as a Click command.

Each `OutcomeTool` declares a JSON Schema for its input. The adapter
turns that schema into Click options + arguments following these
conventions:

- `required` properties that look like IDs (suffix `_id`, or the first
  required string) become positional arguments
- Booleans → `--flag/--no-flag` with the schema default
- Enums → `click.Choice([...])`
- Arrays → `click.option(..., multiple=True)`
- Underscores in property names → hyphens in CLI flag names

`confirm_in_cli=True` adds a `--yes` flag. Human TTY callers get an
interactive prompt; detected agent-mode callers must pass `--yes`
explicitly after user confirmation.
"""

from __future__ import annotations

import json
import re
from typing import Any

import click

from keel.errors import KeelError
from keel.output import emit, emit_error, format_field_line

from ._base import OutcomeResult, OutcomeTool, ToolContext
from ._toolsets import PARAM_ALIASES


def _flag_name(prop: str) -> str:
    return f"--{prop.replace('_', '-')}"


def _is_id_arg(prop: str, schema_prop: dict) -> bool:
    """Heuristic: required string that's an id or marked positional.

    Tools can opt a property in explicitly via `x-cli-positional: true`
    in the JSON schema; otherwise any required string ending in `_id`
    (or named `topic`) is treated as the canonical "thing you're
    operating on."
    """
    if schema_prop.get("x-cli-positional") is True:
        return True
    if schema_prop.get("type") != "string":
        return False
    return prop.endswith("_id") or prop in {"target_id", "topic"}


def _cli_input_schema(tool: OutcomeTool) -> dict:
    """The schema the CLI binds: the full profile's, paper form included.

    The CLI is the local full surface, so an existing tool's paper form (the
    deployments list's ``capital_class``, the share tool's ``paper`` target;
    S06 §3.5.1, §3.7) reaches its flags exactly as it reaches the local MCP
    server's ``inputSchema`` (``_mcp_adapter.effective_input_schema``).
    """
    from . import _toolsets
    from ._base import level1_schema_view
    from ._mcp_adapter import without_research_properties

    # MCP-FINAL batch 3 #6: a Research-only parameter (share create's --views, --show-author) is a flag only while
    # this caller is served Research, as on the MCP schema.
    if _toolsets.PAPER_SDK_RELEASED and tool.paper_input_schema is not None:
        schema = without_research_properties(tool.name, tool.paper_input_schema)
    else:
        schema = without_research_properties(tool.name, tool.input_schema)
    # Level 1 (lane D1): a level 1 input is a flag only while this caller's /v1/me block lists its capability, as on
    # the MCP schema. A schema that declares none comes back as the same object. A level 1 enum value (lane D6:
    # keel_paper_control's `replace`) is a choice of its flag on the same terms (`_level1_enums`).
    from ._level1_enums import level1_enum_view

    return level1_enum_view(tool.name, level1_schema_view(schema))


def _cli_unsupported_level1(tool: OutcomeTool) -> dict[str, dict]:
    """The tool's level 1 inputs this caller's service does not support, ``{name: its property}``. Each is still a
    flag, hidden from ``--help``: given, it reaches the handler's guard (``_base.level1_guard``), which says the
    service does not support it yet, where Click alone would say "No such option". Empty for every tool today."""
    from ._base import LEVEL1_INPUT_KEY, level1_inputs

    marked = level1_inputs(tool.input_schema)
    if not marked:
        return {}
    served = _cli_input_schema(tool).get("properties", {})
    return {
        name: {
            k: v for k, v in tool.input_schema["properties"][name].items() if k != LEVEL1_INPUT_KEY
        }
        for name in marked
        if name not in served
    }


def _cli_description(tool: OutcomeTool) -> str:
    """The full profile's description, paper form included (see above)."""
    from . import _toolsets

    if tool.level1_description is not None and _toolsets.level1_on():
        return (
            tool.level1_description
        )  # level 1 (lane D1): asked only of a tool that declares the copy
    if _toolsets.PAPER_SDK_RELEASED and tool.paper_description is not None:
        return tool.paper_description
    return tool.description


def positional_arg_of(tool: OutcomeTool) -> str | None:
    """The property the CLI takes as its positional argument (at most one): the first required string that looks
    like an id, else any property explicitly marked ``x-cli-positional: true``."""
    schema = _cli_input_schema(tool)
    properties: dict = schema.get("properties", {})
    for prop in schema.get("required", []):
        if _is_id_arg(prop, properties.get(prop, {})):
            return prop
    for prop, schema_prop in properties.items():
        if schema_prop.get("x-cli-positional") is True:
            return prop
    return None


def _build_click_command(tool: OutcomeTool) -> click.Command:
    schema = _cli_input_schema(tool)
    properties: dict = schema.get("properties", {})
    required: list[str] = list(schema.get("required", []))

    # Decide which property becomes a positional arg (at most one).
    positional_arg = positional_arg_of(tool)
    # Level 1 inputs the caller's service does not support (lane D1): hidden flags, refused by the handler's guard.
    unsupported_level1 = _cli_unsupported_level1(tool)
    array_props = [p for p, s in {**properties, **unsupported_level1}.items() if _is_array(s)]
    # A renamed parameter's old flag (`_toolsets.PARAM_ALIASES`, Q-2267):
    # registered hidden, typed as the new property, and rewritten to the new
    # name when GIVEN — a scripted `keel strategy get --no-ownership-hint`
    # keeps working after the rename, exactly as the MCP call does.
    aliases = {
        old: new for old, new in PARAM_ALIASES.get(tool.name, {}).items() if new in properties
    }
    # RW-55 (round 3b item 26): an array input also taken as positionals, beside its flag.
    also_positional = _also_positional(tool.name, properties, positional_arg)
    # L2-80 (A-17): scalar inputs also taken as positionals, beside their flags (`keel strategy diff A B`).
    scalars = _positional_scalars(tool.name, properties, positional_arg, also_positional)

    # Build the callback.
    def callback(**kwargs):
        # Normalise: hyphens → underscores already handled by Click's
        # `dest` rules. Translate `none`-valued args away so handlers see
        # a clean dict.
        args: dict = {k: v for k, v in kwargs.items() if v is not None}
        positional_too = list(args.pop(_ALSO_POSITIONAL_DEST, None) or ())
        for old, new in aliases.items():
            # A hidden boolean flag arrives as False when absent (Click gives
            # flags a default), so only a given value — True, or any
            # non-boolean value — is the caller's and wins over the new name.
            given = args.pop(old, None)
            if given is not None and given is not False:
                args[new] = given
        # Array properties reach the handler in the shape MCP sends (Q-2211):
        # a JSON list, and no key at all when omitted. Click hands a tuple
        # for `multiple=True` / `nargs=-1` — `()` when the flag is absent —
        # so an optional array read `()` as "given" and a list check refused
        # every call. The handler's own validation is then the one path.
        for prop in array_props:
            if prop in args:
                if args[prop]:
                    args[prop] = list(args[prop])
                else:
                    del args[prop]
        if also_positional is not None:
            # The positionals first, then any given by the flag, in the order typed.
            merged = positional_too + list(args.get(also_positional) or [])
            if merged:
                args[also_positional] = merged
            elif also_positional in required:
                raise click.UsageError(
                    f"Missing {also_positional}: pass at least one, as `keel "
                    f"{' '.join(p.replace('_', '-') for p in tool.cli_path)} <{also_positional[:-1]}>` "
                    f"or with {_flag_name(also_positional)} (repeat it for each)."
                )
        words = list(args.pop(_SCALARS_DEST, None) or ())
        if scalars:
            _merge_positional_scalars(tool, scalars, words, args, required)
        # L2-80: `keel strategy get str_…@4` reads version 4 (the form every answer names a version by).
        _split_version_ref(tool.name, args)

        ctx_obj = click.get_current_context().obj or {}
        # Per-subcommand --format wins over top-level --format. Users
        # reach for `keel status --format json` first; the framework
        # should accept it there as well as `keel --format json status`.
        subcommand_fmt = args.pop("format", None)
        fmt = subcommand_fmt or ctx_obj.get("format", "human")
        if ctx_obj.get("dry_run", False) and not dry_run_supported(tool):
            # L2-44 (T2): the global --dry-run on a write with no dry run of its own is refused before the handler
            # runs (J09: `keel --dry-run paper deploy` started a real paper book). Every account.
            refuse_dry_run(typed_command(), fmt, tool=tool.name, args=args)
        dry_run = ctx_obj.get("dry_run", False) or args.pop("dry_run", False)

        yes = bool(kwargs.get("yes"))
        # Strip the CLI-only `yes` flag — it's already been honored by
        # the confirm prompt / agent-mode explicitness gate.
        args.pop("yes", None)
        # 3D-27: the CLI-only `--full` (level 1 on, a command in CLI_COMPACT_CUTS) is never an input.
        full = bool(args.pop(_FULL_DEST, False))

        if _requires_cli_confirmation(tool, args) and not yes:
            from keel.cli.agent_mode import is_agent_mode

            if is_agent_mode():
                _refuse_agent_confirmation(tool, args, fmt)

            import sys

            if sys.stdin.isatty():
                _confirm_destructive(tool, args)

        # Toolsets only filter the MCP surface, not the CLI — every
        # outcome is reachable on the command line.
        import os as _os

        _app_url = _os.environ.get("KEEL_APP_URL")
        tool_ctx = ToolContext(
            is_tty=_is_human_format(fmt),
            dry_run=dry_run,
            **({"app_url": _app_url} if _app_url else {}),
        )
        try:
            result = tool.handler(args, tool_ctx)
        except KeelError as e:
            if not _emit_research_refusal(tool, e, fmt):
                _emit_cli_error(e, _output_fmt(fmt), tool=tool.name, args=args)
            raise click.exceptions.Exit(e.exit_code)
        except Exception as e:  # noqa: BLE001
            emit_error(
                KeelError(
                    f"Unexpected error in {tool.name}: {e}",
                    suggestion="Run `keel doctor` to diagnose.",
                ),
                _output_fmt(fmt),
                tool=tool.name,
                args=args,
            )
            raise click.exceptions.Exit(1)

        _render(result, fmt, tool_name=tool.name, full=full)
        if _refused_plan(tool, result):
            # SDK-FIX (JOURNEYS J6 w14): a plan whose Run is refused (its served wall) exits non-zero, so a script
            # that plans then runs stops here; the plan and its wall are printed above.
            raise click.exceptions.Exit(1)

    # Decorate with options (reverse order: Click applies last decorator first).
    options: list = []
    names_as_commands = _names_as_commands()
    for prop in sorted(properties.keys(), key=lambda p: (p != positional_arg, p)):
        if prop == positional_arg:
            continue
        shape = properties[prop]
        if tool.name.startswith("keel_research_") and isinstance(shape.get("description"), str):
            shape = {**shape, "description": cli_flag_help(shape["description"])}
        if names_as_commands and isinstance(shape.get("description"), str):
            shape = {**shape, "description": cli_names(shape["description"])}
        opt = _prop_to_option(
            prop,
            shape,
            # A positional too (RW-55, L2-80): the flag is optional and the callback asks for one of the two.
            required=prop in required and prop != also_positional and prop not in scalars,
            hidden=prop in CLI_HIDDEN_PROPS and prop not in required,
        )
        options.append(opt)
    for old, new in sorted(aliases.items()):
        # The new property's shape minus its default, so an absent old flag
        # never masquerades as a given value.
        shape = {k: v for k, v in properties[new].items() if k != "default"}
        options.append(_prop_to_option(old, shape, required=False, hidden=True))
    for name, shape in sorted(unsupported_level1.items()):
        options.append(_prop_to_option(name, shape, required=False, hidden=True))

    cmd = click.pass_context(callback) if False else callback  # noqa: SIM108
    for opt in options:
        cmd = opt(cmd)

    if positional_arg:
        # Required iff the property is in the schema's required list.
        pos_required = positional_arg in required
        # Variadic positional for array types marked `x-cli-positional`:
        # `keel components describe-batch ROC EWMA ForecastScaler` is far
        # nicer than `--names ROC --names EWMA --names ForecastScaler`.
        positional_schema = properties.get(positional_arg, {})
        if positional_schema.get("type") == "array":
            cmd = click.argument(positional_arg, nargs=-1, required=pos_required)(cmd)
        else:
            cmd = click.argument(positional_arg, required=pos_required)(cmd)
    elif also_positional is not None:
        cmd = click.argument(
            _ALSO_POSITIONAL_DEST, nargs=-1, required=False, metavar=f"{also_positional.upper()}..."
        )(cmd)
    elif scalars:
        metavar = (
            f"[{scalars[0].upper()}]..."
            if len(scalars) == 1
            else " ".join(f"[{p.upper()}]" for p in scalars)
        )
        cmd = click.argument(_SCALARS_DEST, nargs=-1, required=False, metavar=metavar)(cmd)

    if tool.confirm_in_cli:
        cmd = click.option("--yes", is_flag=True, help="Skip confirmation prompt.")(cmd)

    if names_as_commands and tool.name in CLI_COMPACT_CUTS:
        # 3D-27: level 1 on only, so with level 1 off this command's options and help are today's.
        cmd = click.option(
            "--full",
            _FULL_DEST,
            is_flag=True,
            default=False,
            help=(
                "With --format json: print the whole answer, indented, the blocks only a chat host's card draws "
                "included (left out by default and named in left_out)."
            ),
        )(cmd)

    # Accept --format at the subcommand level too — `keel status --format json`
    # is what users reach for first (the top-level form `keel --format json status`
    # also works and takes precedence only when the subcommand form is absent).
    cmd = click.option(
        "--format",
        "format",
        type=click.Choice(["json", "table", "tsv", "human"]),
        default=None,
        help="Override output format (overrides top-level --format)",
    )(cmd)

    # Last leaf name is the verb.
    leaf = tool.cli_path[-1].replace("_", "-")
    from .research_cli import RESEARCH_CLI_HELP

    said, examples = RESEARCH_CLI_HELP.get(tool.cli_path) or CLI_HELP.get(tool.cli_path, (None, ()))
    # "\b" keeps Click from rewrapping the examples (a command must read as one line to be copied).
    epilog = "\b\nExamples:\n" + "\n".join(f"  {e}" for e in examples) if examples else None
    if names_as_commands and tool.name in _CLI_LEVEL1_EPILOGS:
        # L2-77 (K7), level 1 on: the command's help carries what its description teaches (Click cuts the help at
        # the first sentence). Off: today's help.
        epilog = _CLI_LEVEL1_EPILOGS[tool.name](tool) or epilog
    help_text = said or _one_line_help(_cli_description(tool))
    cmd = click.command(
        name=leaf,
        # RW-53 (round 3b item 23): with level 1 on, a tool named in help reads as the command that makes it.
        help=cli_names(help_text) if names_as_commands else help_text,
        epilog=epilog,
        # L2-80: the usage line is the command's card, so a usage error prints every argument and option.
        cls=CardCommand,
    )(cmd)
    return cmd


#: RW-55 (round 3b item 26): an array input the CLI takes as positionals AS WELL AS by its flag. `keel get <ref>`:
#: the top-level help shows `keel get` with no flag, and `--refs` (repeated) was the only form, so a reference passed
#: the way every other command takes its id was refused. Only for a command with no other positional.
_CLI_ALSO_POSITIONAL: dict[str, str] = {"keel_get": "refs"}
#: The Click destination of those positionals (never an input name).
_ALSO_POSITIONAL_DEST = "also_positional_values"

#: L2-80 (A-17): string inputs the CLI also takes as positionals, beside their flags, in order. A command of one takes
#: every word given as that one value (``keel strategy search momentum trend``); of several, one value each
#: (``keel strategy diff A B``). Opus took ``--ref-a`` and ``--query`` from a usage error, one flag a round.
_CLI_POSITIONAL_SCALARS: dict[str, tuple[str, ...]] = {
    "keel_strategy_diff": ("ref_a", "ref_b"),
    "keel_strategy_search": ("query",),
}
#: Their Click destination (never an input name).
_SCALARS_DEST = "positional_scalar_values"

#: L2-80: ``id input → version input`` for a command that reads a version ref, ``str_…@4``, as the id and that
#: version (J09 Opus: ``keel strategy get str_…@4`` was refused, its refusal's example the same form).
_CLI_VERSION_REFS: dict[str, tuple[str, str]] = {"keel_strategy_get": ("strategy_id", "version")}


def _positional_scalars(
    tool_name: str, properties: dict, positional_arg: str | None, also_positional: str | None
) -> tuple[str, ...]:
    props = _CLI_POSITIONAL_SCALARS.get(tool_name, ())
    if not props or positional_arg is not None or also_positional is not None:
        return ()
    if not all((properties.get(p) or {}).get("type") == "string" for p in props):
        return ()
    return props


def _merge_positional_scalars(
    tool: OutcomeTool, scalars: tuple[str, ...], words: list[str], args: dict, required: list[str]
) -> None:
    """Put the positionals ``words`` into ``args`` under ``scalars`` (L2-80); a value given both ways, more
    positionals than inputs, or a required input given neither way is a usage error that names both forms."""
    command = "keel " + " ".join(p.replace("_", "-") for p in tool.cli_path)
    form = f"`{command} " + " ".join(f"<{p}>" for p in scalars) + "`"
    if len(scalars) == 1 and words:
        words = [" ".join(words)]
    if len(words) > len(scalars):
        raise click.UsageError(f"{command} takes at most {len(scalars)} values: {form}.")
    for prop, word in zip(scalars, words):
        if prop in args:
            raise click.UsageError(
                f"`{prop}` given twice: as a positional and with {_flag_name(prop)}."
            )
        args[prop] = word
    missing = [p for p in scalars if p in required and p not in args]
    if missing:
        raise click.UsageError(
            f"Missing {', '.join(missing)}: pass it as {form} or with "
            + " and ".join(_flag_name(p) for p in missing)
            + "."
        )


def _split_version_ref(tool_name: str, args: dict) -> None:
    pair = _CLI_VERSION_REFS.get(tool_name)
    if pair is None:
        return
    id_prop, version_prop = pair
    value = args.get(id_prop)
    if not isinstance(value, str) or "@" not in value:
        return
    if args.get(version_prop) not in (None, "", "HEAD"):
        return  # a version given both ways: the id check refuses the ref as it did
    base, _, version = value.partition("@")
    if base and version:
        args[id_prop], args[version_prop] = base, version


def _also_positional(tool_name: str, properties: dict, positional_arg: str | None) -> str | None:
    prop = _CLI_ALSO_POSITIONAL.get(tool_name)
    if prop is None or positional_arg is not None:
        return None
    if (properties.get(prop) or {}).get("type") != "array":
        return None
    return prop


def _names_as_commands() -> bool:
    """Whether this CLI writes each tool it names as the ``keel`` command (RW-53): level 1 on. Off, the words are
    today's."""
    from ._toolsets import level1_on

    return level1_on()


def cli_names(text: str) -> str:
    """Each connector tool named in ``text`` as the ``keel`` command that makes it (RW-53, round 3b item 23): a call
    with its arguments (``keel_paper_deploy(strategy_id="str_…", simulated_capital=1000)``) becomes the command with
    the CLI's flag names, a bare name becomes the command's words. The one formatter is
    ``_research_commands.cli_call``; a tool the CLI has no command for stays as written.

    3D-28: a call written in words, ``keel_screener_view with run_id="res_…" and cursor="…"`` (a screen's next
    page), is a call too: it becomes the command (``keel screener view res_… --cursor …``)."""
    from ._research_commands import cli_call, cli_text

    def worded(found: re.Match) -> str:
        args = dict(_WORDED_ARG.findall(found.group(2)))
        return cli_call(found.group(1), args) or found.group(0)

    return cli_text(_WORDED_CALL.sub(worded, text))


#: 3D-28: a connector call written in words (``_screener_view.page_line``): the tool, "with", then ``name="value"``
#: pairs joined by "and" or a comma.
_WORDED_CALL = re.compile(
    r'\b(keel_[a-z_]+) with ([a-z_]+="[^"]*"(?:(?:,| and|, and) [a-z_]+="[^"]*")*)'
)
_WORDED_ARG = re.compile(r'([a-z_]+)="([^"]*)"')
#: 3D-28: a string that holds a connector call (``keel_x(`` or ``keel_x with name=``): only such a string is
#: rewritten inside an answer, so a bare tool name kept as a machine value (a ``via``, a ``tool``) never moves.
_HOLDS_CALL = re.compile(r"\bkeel_[a-z_]+(?:\(| with [a-z_]+=)")
#: 3D-28: members the walk leaves as they are: the machine call itself (its tool and arguments), text already made
#: the CLI's by ``_render`` (``view.markdown``), the card's own blocks and a strategy's source.
_CLI_NEXT_KEEP = frozenset(
    {"tool", "args", "input", "command", "markdown", "card_data", "render", "source", "view_source"}
)


def cli_next_call(call: object) -> object:
    """A ``next_call`` (``{tool, args, …}``) with ``command``, the ``keel`` command that makes it, added beside its
    tool and args (they stay the machine id); returned unchanged when the CLI has no command for it."""
    if not isinstance(call, dict) or not isinstance(call.get("tool"), str):
        return call
    from ._research_commands import cli_call

    # 3D-28: a saved version's books left behind name their call's arguments `input` (keel-api `books_left`).
    args = (
        call.get("args")
        if isinstance(call.get("args"), dict)
        else call.get("input")
        if isinstance(call.get("input"), dict)
        else {}
    )
    command = cli_call(call["tool"], args)
    out = dict(call)
    if command is not None:
        out["command"] = command
    if isinstance(out.get("reason"), str):
        out["reason"] = cli_names(out["reason"])
    return out


def cli_next(envelope: dict) -> dict:
    """An answer or refusal as the CLI serves it with level 1 on (RW-53): every next call it carries (``next_call``, a
    ``next`` that is a call, the refusal's ``suggested_next_action``) gains its ``keel`` command; a ``next`` that is a
    sentence names commands, not connector tools. Nothing is removed.

    3D-28: the whole answer, not four top-level keys: any ``{"tool", "args"}`` (or ``"input"``) at any depth gains
    its ``command`` (the overview's ``list`` and ``table``, a book's ``tests.list``, a saved version's
    ``books_left[].next``), and any string that holds a connector call (``sweep_note``'s
    ``keel_research_plan(...)``, a screen's "keel_screener_view with run_id=…") names the command, through the one
    formatter (:func:`cli_names`). The envelope given is not changed."""
    out = dict(envelope)
    # `addresses`: a strategy read's pointer to where its settings are listed (RW-44), a call of the same shape.
    for key in _CLI_NEXT_TOP:
        value = out.get(key)
        if isinstance(value, dict) and value.get("tool"):
            out[key] = cli_next_call(value)
        elif key == "next" and isinstance(value, str):
            out[key] = cli_names(value)
    walked: dict = {}
    for key, value in out.items():
        if key in _CLI_NEXT_TOP and isinstance(value, dict) and value.get("tool"):
            walked[key] = _cli_next_members(value)  # its command added above
        elif (key in _CLI_NEXT_TOP and isinstance(value, str)) or key in _CLI_NEXT_KEEP:
            walked[key] = value
        else:
            walked[key] = _cli_next_walk(value)
    return walked


#: The four keys ``cli_next`` read before 3D-28 (round 3b item 23), each a call or, for ``next``, a sentence.
_CLI_NEXT_TOP = ("next_call", "next", "suggested_next_action", "addresses")
#: 3D-28: what else an object may carry and still be a call: a dict with a ``tool`` and arguments (``args`` or
#: ``input``) is one; without arguments it is one only when it carries nothing but these (the overview's ``table``
#: is ``{"tool": "keel_strategy_diff"}``), so a record that names a tool (a row of call history) is not.
_CALL_ONLY_KEYS = frozenset({"tool", "reason", "label", "words", "why", "command"})


def _is_call(value: dict) -> bool:
    if not isinstance(value.get("tool"), str) or not value["tool"].startswith("keel_"):
        return False
    if isinstance(value.get("args"), dict) or isinstance(value.get("input"), dict):
        return True
    return set(value) <= _CALL_ONLY_KEYS


def _cli_next_members(call: dict) -> dict:
    """A call, already given its command, with its other members walked (3D-28)."""
    return {
        key: value if key in _CLI_NEXT_KEEP or key == "reason" else _cli_next_walk(value)
        for key, value in call.items()
    }


def _cli_next_walk(value: Any) -> Any:
    """``value`` with every call inside it given its command and every string that holds a connector call naming the
    command (3D-28). Containers are rebuilt, so the value given is not changed."""
    if isinstance(value, str):
        return cli_names(value) if "keel_" in value and _HOLDS_CALL.search(value) else value
    if isinstance(value, list):
        return [_cli_next_walk(item) for item in value]
    if not isinstance(value, dict):
        return value
    if _is_call(value):
        return _cli_next_members(cli_next_call(value))
    return {
        key: item if key in _CLI_NEXT_KEEP else _cli_next_walk(item) for key, item in value.items()
    }


def _emit_cli_error(err: KeelError, fmt: str, *, tool: str, args: dict) -> None:
    """A refusal on the CLI. Level 1 off: ``keel.output.emit_error``, today's. On: the one refusal shape with each next
    call as the ``keel`` command that makes it (RW-53, L2-5: a plan-limit refusal named ``keel_paper_deploy`` and its
    ``simulated_capital`` to a person at a terminal); in human mode the ``next:`` line is that command."""
    from ._toolsets import level1_on

    if not level1_on():
        emit_error(err, fmt, tool=tool, args=args)
        return
    import sys

    from keel.errors import refusal_shape
    from keel.output import with_plans_line

    envelope = cli_next(refusal_shape(err.to_envelope(), tool=tool, args=args))
    envelope, plans_line = with_plans_line(envelope)
    if fmt in {"json", "table", "tsv"}:
        text = json.dumps(envelope, indent=2)
    else:
        lines = [f"Error: {envelope.get('message') or envelope.get('code') or err}"]
        sna = envelope.get("suggested_next_action")
        if isinstance(sna, dict) and sna.get("reason"):
            lines.append(f"  → {cli_names(str(sna['reason']))}")
        nxt = envelope.get("next_call")
        if isinstance(nxt, dict) and nxt.get("tool"):
            said = nxt.get("command") or (
                f"{nxt['tool']} {json.dumps(nxt.get('args') or {}, default=str)}"
            )
            lines.append(f"  next: {said}")
        if plans_line:
            lines.append(f"  {plans_line}")
        text = "\n".join(lines)
    sys.stderr.write(text + "\n")
    sys.stderr.flush()


#: A command's one-line help when its MCP description is written for an agent (STG-SURFACES #19: `keel app open`'s
#: help read the listed tool's "Returns a link to view and manage this strategy", which the listed surface freezes,
#: and named no study id). Research verbs carry theirs in ``research_cli.RESEARCH_CLI_HELP``.
CLI_HELP: dict[tuple[str, ...], tuple[str, tuple[str, ...]]] = {
    ("app", "open"): (
        "Print the Keel web app link for a strategy (str_…), backtest (btr_…), running strategy (dep_…), "
        "study (stu_…) or share id.",
        ("keel app open stu_…", "keel app open <23-character share id>"),
    ),
    # Round 3b item 14 (level 1; the command exists only while the service lists `shares`): a share id may begin with
    # "-", which the CLI reads as an option unless it follows "--"; the link itself never begins with one.
    # 3D-25 (c W32, b2 W40): no host in the help; a share's link is on the root of the surface that made it.
    ("share", "end"): (
        "End a share: give a share link or its id; what a recipient already copied stays theirs.",
        (
            "keel share end <share id>",
            "keel share end <share link>",
            "keel share end -- -<share id that begins with a dash>",
        ),
    ),
}

#: L2-77 (K7): the help topics that teach the strategy language, in the order `keel strategy compose --help` names
#: them; a topic this install does not serve (``composition_patterns`` until the DSL lane's topic is vendored) is left
#: out rather than named.
COMPOSE_HELP_TOPICS: tuple[str, ...] = (
    "dsl_syntax",
    "strategy_patterns",
    "composition_patterns",
    "screen_recipes",
)
#: Where ``keel help`` finds a topic by its file name (``help._BUNDLED_KNOWLEDGE_DIRS``).
_HELP_TOPIC_DIRS = ("knowledge", "reference", "patterns")


def help_topic_served(stem: str) -> bool:
    """Whether ``keel help <stem>`` has a document to serve in this install."""
    from importlib import resources

    try:
        data = resources.files("keel.data")
    except ModuleNotFoundError:
        return False
    return any(data.joinpath(d).joinpath(f"{stem}.md").is_file() for d in _HELP_TOPIC_DIRS)


def compose_skeleton(description: str) -> str | None:
    """The description's own skeleton, ``Declarations, then one Pipeline:`` through the ``], name=…)`` line that
    closes the example; None when the description carries none."""
    lines = description.splitlines()
    start = next(
        (i for i, line in enumerate(lines) if line.startswith("Declarations, then one Pipeline:")),
        None,
    )
    if start is None:
        return None
    end = next((i for i in range(start, len(lines)) if lines[i].startswith("], name=")), None)
    return None if end is None else "\n".join(lines[start : end + 1])


def _compose_epilog(tool: OutcomeTool) -> str | None:
    """L2-77 (K7): `keel strategy compose --help` ends with the skeleton from the tool's description and the
    ``keel help`` topics that teach the language (W12 Opus read compose's help 7 and 10 times; the help said "as in
    the example above" and held no example)."""
    parts = []
    skeleton = compose_skeleton(_cli_description(tool))
    if skeleton is not None:
        parts.append("\b\n" + skeleton)
    topics = [t for t in COMPOSE_HELP_TOPICS if help_topic_served(t)]
    if topics:
        parts.append(
            "\b\nThe language, its patterns and screen recipes:\n"
            + "\n".join(f"  keel help {t}" for t in topics)
        )
    return "\n\n".join(parts) or None


#: Level 1 on only (L2-77): a command whose help gains an epilog built from its tool, ``tool name → builder``.
_CLI_LEVEL1_EPILOGS = {"keel_strategy_compose": _compose_epilog}

#: STG-SURFACES #27: a research flag's help is the research input schema's line, written for the MCP tools; on the
#: terminal each tool call it names reads as the command that makes it. Every pair is held to occur in some research
#: flag's line (``test_cli_research_flag_help``), so a reworded schema line cannot leave a dead entry here.
CLI_FLAG_WORDS: tuple[tuple[str, str], ...] = (
    ("keel_research_get(subject=…)", "`keel research get --subject '…'`"),
    ("(keel_research_get serves it)", "(`keel research get stu_… --format json` serves it)"),
    ("from keel_research_plan (pln_…)", "from `keel research plan` (pln_…)"),
)

#: Properties the CLI accepts but does not list in its help: `present` sizes the card a chat host draws, and a
#: terminal draws no card (STG-SURFACES #27, "How this result displays in the chat").
CLI_HIDDEN_PROPS = frozenset({"present"})


def cli_flag_help(text: str) -> str:
    """A flag's help with each MCP call it names as the `keel` command (:data:`CLI_FLAG_WORDS`)."""
    for mcp, cli in CLI_FLAG_WORDS:
        text = text.replace(mcp, cli)
    return text


# Conventional short-flag aliases. Adding via the prop-name table beats
# requiring every tool to spell `x-cli-short` — `-m` for message is git's
# convention and an agent + user both reach for it without thinking.
_DEFAULT_SHORT_FLAGS = {
    "message": "-m",
    "ref": "-r",
    "limit": "-n",
}


def _flag_aliases(prop: str, schema: dict) -> list[str]:
    """Build the click.option flag args (long + optional short).

    ``x-cli-flag`` names the long flag when it differs from the property
    (``keel paper deploy --capital`` for ``simulated_capital``, S06 §3.2.6);
    the value still reaches the handler under the property name.
    """
    flags = [schema.get("x-cli-flag") or _flag_name(prop)]
    short = schema.get("x-cli-short") or _DEFAULT_SHORT_FLAGS.get(prop)
    if short:
        flags.append(short)
    return flags


class _JSONObjectParamType(click.ParamType):
    """Parse a CLI option as a JSON object before invoking its handler."""

    name = "JSON object"

    def convert(self, value, param, ctx):
        if isinstance(value, dict):
            return value
        try:
            parsed = json.loads(value)
        except (TypeError, json.JSONDecodeError):
            self.fail("must be a valid JSON object", param, ctx)
        if not isinstance(parsed, dict):
            self.fail("must decode to a JSON object", param, ctx)
        return parsed


_JSON_OBJECT = _JSONObjectParamType()


def _is_array(schema: dict) -> bool:
    """An array property, or one that takes one value or a list (``"type": ["array", "string"]``, round 3b item 16):
    the CLI takes it as a repeatable flag, and a single use reaches the handler as a one-item list, as MCP may send."""
    kind = schema.get("type")
    return kind == "array" or (isinstance(kind, list) and "array" in kind)


def _prop_to_option(prop: str, schema: dict, *, required: bool, hidden: bool = False):
    flags = _flag_aliases(prop, schema)
    if _is_array(schema) and schema.get("type") != "array":
        schema = {**schema, "type": "array"}
    help_text = schema.get("description", "")
    schema_type = schema.get("type", "string")
    default = schema.get("default")

    if "enum" in schema and schema_type == "integer":
        # An integer enum (S06 §3.2.2's simulated_capital presets): Click
        # matches the typed text against the choices as strings on every
        # supported version, and the handler receives the int. A value
        # outside the enum is a usage error before any request is sent.
        choices = [str(v) for v in schema["enum"]]
        return click.option(
            *flags,
            prop,
            type=click.Choice(choices),
            callback=lambda _ctx, _param, value: None if value is None else int(value),
            required=required,
            default=None if default is None else str(default),
            show_default=default is not None,
            help=help_text,
            hidden=hidden,
        )

    if "enum" in schema:
        return click.option(
            *flags,
            prop,
            type=click.Choice(schema["enum"]),
            required=required,
            default=default,
            show_default=default is not None,
            help=help_text,
            hidden=hidden,
        )

    if schema_type == "boolean":
        # Click's `--flag/--no-flag` pattern lets the user explicitly
        # override the default in either direction. Boolean flags can't
        # also carry a short alias the way string options do, so we
        # skip the alias mechanism for them.
        # Q-7581: a boolean with no schema default stays None when omitted (the callback drops it), so the
        # handler sees "not given" as MCP sends it, never an explicit False (`keel share create --permission fork`).
        no_flag = f"--no-{prop.replace('_', '-')}"
        return click.option(
            f"{flags[0]}/{no_flag}",
            default=default,
            show_default=default is not None,
            help=help_text,
            hidden=hidden,
        )

    if schema_type == "array":
        return click.option(
            *flags,
            prop,
            multiple=True,
            # L2-80 (A-11): W20 passed several refs as one comma list; the flag takes one value a use.
            help=f"{help_text} Repeat {flags[0]} for each.".strip(),
            hidden=hidden,
        )

    if schema_type == "integer":
        return click.option(
            *flags,
            prop,
            type=int,
            required=required,
            default=default,
            show_default=default is not None,
            help=help_text,
            hidden=hidden,
        )

    if schema_type == "number":
        return click.option(
            *flags,
            prop,
            type=float,
            required=required,
            default=default,
            show_default=default is not None,
            help=help_text,
            hidden=hidden,
        )

    if schema_type == "object":
        return click.option(
            *flags,
            prop,
            type=_JSON_OBJECT,
            required=required,
            help=help_text,
            hidden=hidden,
        )

    # Default: string-ish
    return click.option(
        *flags,
        prop,
        type=str,
        required=required,
        default=default,
        show_default=default is not None,
        help=help_text,
        hidden=hidden,
    )


def _one_line_help(description: str) -> str:
    """Trim a long MCP description to a single Click-help line."""
    first_sentence = description.split(". ")[0].strip().rstrip(".")
    return first_sentence


def _refused_plan(tool: OutcomeTool, result: object) -> bool:
    """A research plan answer whose Run is refused: ``run_allowed`` false with the served wall (``words.limit``)."""
    if getattr(tool, "name", None) != "keel_research_plan":
        return False
    extra = getattr(result, "extra", None)
    if not isinstance(extra, dict):
        return False
    words = extra.get("words") if isinstance(extra.get("words"), dict) else {}
    return extra.get("run_allowed") is False and bool(words.get("limit"))


def _emit_research_refusal(tool: OutcomeTool, err: KeelError, fmt: str) -> bool:
    """RI-251 (07 §3.4; COST-SDK residual 5): in human output a research refusal prints as its MCP text does (the
    served words, the next call as a ``keel`` command, ``View in Keel`` last;
    ``_research_commands.cli_refusal_text``) on stderr. False for any other tool, any structured format (the
    envelope stays byte for byte) and any error that is not a research refusal."""
    if not tool.name.startswith("keel_research_"):
        return False
    if not _is_human_format(fmt):
        return _emit_research_refusal_json(err, fmt)
    from ._research_commands import cli_refusal_text

    text = cli_refusal_text(err.to_envelope())
    if text is None:
        return False
    import sys

    sys.stderr.write(text + "\n")
    sys.stderr.flush()
    return True


def _emit_research_refusal_json(err: KeelError, fmt: str) -> bool:
    """MCP-FINAL batch 3 #3: a research refusal in ``--format json`` named its next step by the MCP tool alone
    (``"tool": "keel_research_get"``), a name a CLI caller cannot run. The envelope keeps every field (``tool`` and
    ``args`` stay the machine id), and its next step gains ``command``, the ``keel`` command that makes it
    (``_research_commands.cli_call``); its reason reads as the CLI's (``cli_text``). Any other error is untouched."""
    from ._research_commands import cli_call, cli_text, refusal_link

    envelope = err.to_envelope()
    action = envelope.get("suggested_next_action")
    if refusal_link(envelope) is None or not (isinstance(action, dict) and action.get("tool")):
        return False
    command = cli_call(str(action["tool"]), action.get("args") or {})
    if command is None:
        return False
    action = {**action, "command": command}
    if isinstance(action.get("reason"), str):
        action["reason"] = cli_text(action["reason"])
    import json
    import sys

    payload = {**envelope, "suggested_next_action": action}
    if _names_as_commands():
        # RW-53: the refusal shape's `next_call` (level 1) gains its command too.
        payload = cli_next(payload)
    sys.stderr.write(json.dumps(payload, indent=2) + "\n")
    sys.stderr.flush()
    return True


def _is_human_format(fmt: str) -> bool:
    return fmt in {"human", "table"}


def _output_fmt(fmt: str) -> str:
    """Normalise to the formats `emit()` understands."""
    return fmt if fmt in {"json", "tsv", "table", "human"} else "json"


def dry_run_supported(tool: OutcomeTool) -> bool:
    """L2-44 (T2): whether ``keel --dry-run <command>`` is honoured. A read (marked read-only) changes nothing whatever
    the flag says, and a tool with its own ``dry_run`` input previews (it reads ``ctx.dry_run``). Any other tool would
    act, so the CLI refuses the flag before its handler runs: the flag reached every handler, and only those with
    the input read it (J09 Opus: ``keel --dry-run paper deploy`` started a real paper book)."""
    if tool.annotations.get("readOnlyHint") is True:
        return True
    return "dry_run" in (_cli_input_schema(tool).get("properties") or {})


def typed_command() -> str:
    """The command being run, as typed: ``keel paper deploy`` (the root's own name, ``cli`` under a test runner,
    read as ``keel``)."""
    parts = click.get_current_context().command_path.split()
    if parts:
        parts[0] = "keel"
    return " ".join(parts)


def refuse_dry_run(
    command: str, fmt: str, *, tool: str | None = None, args: dict | None = None
) -> None:
    """L2-44: refuse the global ``--dry-run`` on ``command``, which has no dry run; nothing is sent or written. Exits
    2 (``usage_error``, ``detail.reason`` ``dry_run_unsupported``). The one owner of the words, for the outcome
    commands and the hand-written ones (``keel.cli.main``)."""
    from keel.errors import UsageError

    err = UsageError(
        f"`{command}` has no dry run; nothing was done.",
        suggestion=(
            f"Run `{command}` without --dry-run to do it. --dry-run applies to reads and to the commands with "
            "their own --dry-run flag."
        ),
    )
    err.detail = {"reason": "dry_run_unsupported", "command": command}
    if tool is not None:
        _emit_cli_error(err, _output_fmt(fmt), tool=tool, args=args or {})
    else:
        emit_error(err, _output_fmt(fmt))
    raise click.exceptions.Exit(err.exit_code)


def _requires_cli_confirmation(tool: OutcomeTool, args: dict) -> bool:
    """Return whether this concrete CLI call needs explicit confirmation."""
    if not tool.confirm_in_cli:
        return False
    # `keel live deploy` defaults to a browser handoff (a link-out, not a
    # destructive action). Only the explicit power-user in-terminal deploy
    # (`--direct --no-preview`) writes live capital and needs confirmation;
    # the default handoff and the `--direct` preview step do not.
    if tool.name == "keel_live_deploy":
        return bool(args.get("direct")) and args.get("preview", True) is False
    return True


#: The confirmed CLI tools that act on real capital: their refusal keeps the QD-103 yes as a fact.
_LIVE_CONFIRM_TOOLS = frozenset({"keel_live_deploy", "keel_live_control"})


def _refuse_agent_confirmation(tool: OutcomeTool, args: dict, fmt: str) -> None:
    """Emit a structured refusal when an agent omits `--yes`."""
    command_path = click.get_current_context().command_path
    parts = command_path.split()
    if parts and parts[0] == "cli":
        parts[0] = "keel"
    command = " ".join(parts)

    # QD-103 (Q-10942): the refusal states what the command does and the call that runs it; it never tells the
    # agent to go and ask. The one yes that stays is real capital (the live tools), said as the person's call.
    if tool.name == "keel_share_create":
        does = "This publishes the target: it is shared publicly at a usekeel.io/share page."
    elif tool.name in _LIVE_CONFIRM_TOOLS:
        does = "This acts on real capital and real positions, the person's call."
    else:
        # The person's TTY prompt's own words (`_confirm_destructive`).
        what = CONFIRM_WORDS.get(tool.name, "a change that may not be undone")
        does = f"This runs `{command}`, {what}."
    expected = f"{does} The same command with `--yes` runs it."

    emit_error(
        KeelError(
            f"Agent-mode CLI requires `--yes` for {tool.name}.",
            error_code="cli_confirmation_required",
            exit_code=2,
            suggestion=expected,
            input={"command": f"{command} ... --yes", "args": args},
        ),
        _output_fmt(fmt),
        tool=tool.name,
        args=args,
    )
    raise click.exceptions.Exit(2)


def _confirm_destructive(tool: OutcomeTool, args: dict) -> None:
    """Prompt the user before a destructive action when they're at a
    TTY without `--yes`.

    STG-SURFACES #17: the person reads the command they ran, as they would
    type it (``keel share create stu_… --views 0``,
    ``_research_commands.cli_call``), never the MCP tool's name and its
    ``key=value`` arguments."""
    from ._research_commands import cli_call

    given = {k: v for k, v in args.items() if k != "yes"}
    command = cli_call(tool.name, given) or "keel " + " ".join(
        p.replace("_", "-") for p in tool.cli_path
    )
    what = CONFIRM_WORDS.get(tool.name, "a change that may not be undone")
    click.confirm(f"This runs `{command}`, {what}.\nContinue?", abort=True)


#: MCP-FINAL: a destructive verb whose effect is not "may not be undone" says what it does instead. A cancel stops a
#: study's runs still to go; the finished ones are kept and the study can be resumed.
CONFIRM_WORDS: dict[str, str] = {
    "keel_research_cancel": "which stops the runs still to go; the finished runs are kept and the study can be resumed",
}


def _render_comparison(envelope: dict, markdown: str) -> None:
    """A compare in a terminal: the table, its hold lines, the link (Q-2221).

    The markdown is the whole comparison (table, run links, warnings,
    notes). Every other field is the table's structured twin, a spec diff
    or card data, so nothing is dumped: the lines after the markdown are
    the ones an MCP text host reads (`operational_lines`, the one owner),
    with each hold on its own line. `--format json` keeps the envelope.

    F183 (lane R10B): then the coins the runs traded and what was tried, the
    two lines the compare card draws beside its costs, in the words the model
    reads (`_channels.level1_lines`, their one owner; level 1 adds both keys,
    so an answer without them adds no line), and, as every person view ends,
    where every field is and the link.
    """
    from ._backtest_view import reference_line
    from ._channels import level1_lines
    from ._cli_human import EVERY_FIELD_LINE
    from ._mcp_adapter import operational_lines

    click.echo(markdown.rstrip())
    many = envelope.get("references")
    holds = many if isinstance(many, list) and many else [envelope.get("reference")]
    # One sentence per hold, in `reference_line`'s words (the MCP `reference`
    # row's owner), where MCP joins them into one line.
    lines = [
        f"reference: {line}"
        for line in (reference_line(hold, comparison=True) for hold in holds)
        if line
    ]
    rest = {k: v for k, v in envelope.items() if k not in ("reference", "references")}
    lines += operational_lines(rest)
    said = {k: envelope[k] for k in ("coins", "tried") if k in envelope}
    lines += level1_lines(said, "comparison")
    if lines:
        click.echo()
        for line in lines:
            click.echo(line)
    click.echo()
    click.echo(EVERY_FIELD_LINE)
    if envelope.get("hero_url"):
        click.echo(envelope["hero_url"])


def signed_out_lead(tool_name: str | None, envelope: dict) -> list[str] | None:
    """`keel status` signed out, at a prompt: the two lines that sign a terminal in, first (Q-9819). None otherwise.

    None too with an account and a wallet both set up and neither chosen: signing in again would not settle it, and
    the view below says the choice and its commands."""
    if tool_name != "keel_account_status" or envelope.get("authenticated") is not False:
        return None
    credential = envelope.get("credential")
    if isinstance(credential, dict) and credential.get("choice_required"):
        return None
    from keel.browser_login import no_browser_line

    return ["Not signed in. keel auth login signs in through your browser.", no_browser_line()]


def _render(
    result: OutcomeResult, fmt: str, *, tool_name: str | None = None, full: bool = False
) -> None:
    from ._backtest_view import KIND_COMPARISON

    envelope = result.to_envelope()
    if _names_as_commands():
        # RW-53 (round 3b item 23), level 1 on: each next call the answer carries gains its `keel` command, and the
        # text names commands, not connector tools (a study's text already did, below). Off: today's envelope.
        envelope = cli_next(envelope)
        view = envelope.get("view")
        if (
            isinstance(view, dict)
            and view.get("kind") != "study"
            and isinstance(view.get("markdown"), str)
        ):
            envelope["view"] = {**view, "markdown": cli_names(view["markdown"])}
    if _is_human_format(fmt):
        # Q-9819: signed out, `keel status` at a prompt opens with how to sign in from a terminal; it was the last of
        # 140 lines, and named the agent's tool first. `--format json` is untouched.
        lead = signed_out_lead(tool_name, envelope)
        if lead:
            for line in lead:
                click.echo(line)
            click.echo()
        # The view first, verbatim (PLAN §4.6): a strategy in a terminal
        # is the block list, not a nested graph object printed as JSON.
        # `--format json` is untouched — the field is still in there.
        view = envelope.get("view")
        markdown = view.get("markdown") if isinstance(view, dict) else None
        if isinstance(markdown, str) and markdown.strip() and view.get("kind") == KIND_COMPARISON:
            _render_comparison(envelope, markdown)
            return
        if isinstance(markdown, str) and markdown.strip() and view.get("kind") == "screener":
            click.echo(markdown.rstrip())
            return
        if isinstance(markdown, str) and markdown.strip() and view.get("kind") == "study":
            # WL-AG-14 (A3 #5): a research answer on a terminal is its text, with each next call as the `keel`
            # command that makes it; its last line is already "View in Keel". The envelope printed field by field
            # after it (plan source, steps, all 25 children) was 120+ lines of JSON; `--format json` keeps it.
            from ._research_commands import cli_text

            click.echo(cli_text(markdown).rstrip())
            return
        # Level 3 item 8 (G4, F-L1): a person view for overview, live monitor, status, plan status, deployments list,
        # record, find and the backtest reads; the fields stay behind `--format json`. F186 (QD-117): for every
        # account, not only level 1 on. Off, the answer's next calls gain their commands here, for the view alone
        # (the view prints commands; on, `cli_next` gave them above); the JSON stays today's either way. A tool or
        # view with none prints as below, as before.
        from ._cli_human import human_view

        lines = human_view(tool_name, envelope if _names_as_commands() else cli_next(envelope))
        if lines is not None:
            for line in lines:
                click.echo(line)
            return
        if isinstance(markdown, str) and markdown.strip():
            click.echo(markdown.rstrip())
            click.echo()
        # All payload fields to stdout so the user can pipe/grep.
        # Spinners + status would go to stderr (we don't emit any
        # today). hero_url + share_url are the LAST lines on stdout
        # so they're easy to click — Vercel/Sentry pattern per spec §5.
        for k, v in envelope.items():
            # url_line duplicates hero_url/share_url, which already
            # print as the LAST clickable lines below — skip the field
            # form in human mode (structured formats keep it).
            if k in {"hero_url", "share_url", "resource_uri", "url_line"}:
                continue
            # The view printed above; its JSON form would be the wall of
            # nested graph this change exists to remove.
            if k == "view" and isinstance(markdown, str) and markdown.strip():
                continue
            # `curve` is the CARD's series — 240 columnar triples the
            # backtest widget draws. A terminal draws no chart, so
            # printing it means 240 rows of numbers immediately after a
            # one-line receipt. Skipped the way `view` is; `--format
            # json` is untouched and still carries it.
            if k == "curve" and isinstance(v, dict) and v.get("points"):
                continue
            # A next call with its `keel` command (level 1 on, `cli_next`) prints as the command to type.
            if k in ("next", "next_call", "addresses") and isinstance(v, dict) and v.get("command"):
                click.echo(f"{k}: {v['command']}")
                continue
            # The period table (Q-2565) prints as the same GFM table the MCP
            # text block carries (`periods_markdown`, the one renderer), not
            # as its JSON rows; `--format json` keeps the block.
            if k == "periods" and isinstance(v, dict):
                from ._backtest_view import periods_markdown

                table = periods_markdown(v)
                if table:
                    click.echo(f"periods: {table}")
                    continue
            # Renderer-first (Q-0913): `keel.output.FIELD_RENDERERS` is the
            # ONE owner of how an execution field reads, so the CLI and the
            # CLI-only verbs in keel/cli/commands cannot drift. Unknown
            # structured values keep this surface's long-standing indented
            # JSON fallback.
            click.echo(format_field_line(k, v, envelope, nested="indent"))
        if envelope.get("resource_uri"):
            click.echo(envelope["resource_uri"])
        if envelope.get("hero_url"):
            click.echo(envelope["hero_url"])
        if envelope.get("share_url"):
            click.echo(envelope["share_url"])
        if (
            envelope.get("url_line")
            and not envelope.get("hero_url")
            and not envelope.get("share_url")
        ):
            # Handler-supplied link line (e.g. a preview whose only
            # link is a handoff URL) — still ends the output clickable.
            click.echo(envelope["url_line"])
    else:
        view = envelope.get("view")
        if (
            isinstance(view, dict)
            and view.get("kind") == "study"
            and isinstance(view.get("markdown"), str)
        ):
            # AUDIT S3 #3: `--format json`'s text is the CLI's too, each next call the `keel` command that makes it
            # (the text form's :func:`cli_text`); the MCP form stays MCP's.
            from ._research_commands import cli_text

            envelope = {**envelope, "view": {**view, "markdown": cli_text(view["markdown"])}}
        if (
            _output_fmt(fmt) == "json"
            and not full
            and tool_name in CLI_COMPACT_CUTS
            and _names_as_commands()
        ):
            # 3D-27, level 1 on: compact JSON without the card's blocks; `--full`, or level 1 off, today's answer.
            emit(cli_compact_answer(tool_name, envelope), "json", compact=True)
            return
        emit(envelope, _output_fmt(fmt))


#: The Click destination of ``--full`` (3D-27): never an input name.
_FULL_DEST = "cli_full_answer"

_BACKTEST_CARD_BLOCKS: tuple[tuple[str, str], ...] = (
    ("curve.points", "the equity curve's points, which a chat host's chart draws"),
    ("render", "how a chat host draws the card"),
    ("metrics_raw", "the stored metrics as the service returns them, which the card reads"),
    ("view.tiles", "the card's tiles"),
    ("view.more_tiles", "the card's further tiles"),
    ("view.url_line", "the card's link line (url_line is kept)"),
    ("reference.series", "the hold line's points, which the chart draws"),
)

_STUDY_CARD_BLOCKS: tuple[tuple[str, str], ...] = (
    ("card_data", "what a chat host's card draws: its charts, tiles and copy"),
    ("card_summary.thumb", "the card's thumbnail series"),
    (
        "view.markdown",
        "the answer as text; the same command without --format json prints it",
    ),
)

#: Round 3d item 3D-27 (the plan's §2): with level 1 on, ``--format json`` of these commands prints compact JSON and
#: leaves out what only a chat host's card draws, each named in ``left_out``; ``--full`` prints today's answer. Off,
#: nothing changes: same keys, same indent, same bytes. ``path → what it is``. A path is a key, a member
#: (``view.tiles``) or a member of each element of a list (``view.runs[].curve``). Every path is a ``card`` or
#: ``drop`` row of the tool's kind in ``_channels.CHANNEL_MAP`` (held by a test): what is left out is what the
#: hosted connector keeps out of the model's answer already, never a fact only the model reads.
CLI_COMPACT_CUTS: dict[str, tuple[tuple[str, str], ...]] = {
    "keel_backtest_run": _BACKTEST_CARD_BLOCKS,
    "keel_backtest_watch": _BACKTEST_CARD_BLOCKS,
    "keel_backtest_summarize": _BACKTEST_CARD_BLOCKS,
    "keel_backtest_compare": (
        ("view.runs[].curve", "each run's equity curve, which a chat host's chart draws"),
        ("render", "how a chat host draws the card"),
        ("metrics_raw_a", "the first run's stored metrics, which the card reads"),
        ("metrics_raw_b", "the second run's stored metrics, which the card reads"),
        ("metrics_raw_by_run", "each run's stored metrics, which the card reads"),
        ("reference.series", "the hold line's points, which the chart draws"),
        ("references[].series", "each hold line's points, which the chart draws"),
        ("view.url_line", "the card's link line (url_line is kept)"),
        ("spec_diff", "the two-run step diff, the same as spec_diffs[1]"),
        ("run_a", "the first run's summary, the same as view.runs"),
        ("run_b", "the second run's summary, the same as view.runs"),
        ("performance", "the performance table, the same as view.rows and view.deltas"),
        ("cost_profile", "the cost table, the same as view.rows"),
    ),
    "keel_research_run": _STUDY_CARD_BLOCKS,
    "keel_research_get": _STUDY_CARD_BLOCKS,
    "keel_research_list": (
        ("card_data", "what a chat host's card draws"),
        (
            "view.markdown",
            "the list as text; the same command without --format json prints it",
        ),
        ("studies[].card_summary", "each study's card"),
        ("studies[].headline", "each study's card headline"),
        ("studies[].set_aside", "whether each study is set aside"),
        ("studies[].archived", "whether each study is archived"),
        ("studies[].maker", "who made each study"),
        ("studies[].project_ids", "each study's projects"),
        ("studies[].notes_total", "each study's count of notes"),
        ("studies[].card_version", "each study's card version"),
        ("studies[].plan_id", "each study's plan"),
        ("studies[].stale", "each study's stale parts"),
    ),
}

#: The one sentence ``left_out`` opens with (3D-27).
CLI_LEFT_OUT_LINE = (
    "This JSON leaves out what only a chat host's card draws (fields); the same command with --full prints the "
    "whole answer."
)


def _pop_cli_path(obj: Any, parts: list[str]) -> bool:
    """Remove the member at ``parts`` from ``obj`` (copied on the way down by the caller); True when any was."""
    if not parts or not isinstance(obj, dict):
        return False
    head, rest = parts[0], parts[1:]
    if head.endswith("[]"):
        items = obj.get(head[:-2])
        if not isinstance(items, list) or not rest:
            return False
        copied = [dict(item) if isinstance(item, dict) else item for item in items]
        hit = [_pop_cli_path(item, rest) for item in copied]
        if any(hit):
            obj[head[:-2]] = copied
        return any(hit)
    if not rest:
        if head in obj:
            del obj[head]
            return True
        return False
    child = obj.get(head)
    if not isinstance(child, dict):
        return False
    copied = dict(child)
    if _pop_cli_path(copied, rest):
        obj[head] = copied
        return True
    return False


def cli_compact_answer(tool_name: str, envelope: dict) -> dict:
    """``envelope`` without the card's blocks :data:`CLI_COMPACT_CUTS` names for ``tool_name``, each one present
    named in ``left_out`` (3D-27). A compare that already left fields out (3C-23, three or more runs) keeps its own
    ``left_out`` fields and line, and gains these. A study list's row gains ``command``, the read of that study. The
    envelope given is not changed."""
    out = dict(envelope)
    left: dict[str, str] = {}
    for path, words in CLI_COMPACT_CUTS.get(tool_name, ()):
        if _pop_cli_path(out, path.split(".")):
            left[path] = words
    if tool_name == "keel_research_list" and isinstance(out.get("studies"), list):
        out["studies"] = [
            {**row, "command": f"keel research get {row['study_id']}"}
            if isinstance(row, dict) and isinstance(row.get("study_id"), str)
            else row
            for row in out["studies"]
        ]
    if not left:
        return out
    before = out.get("left_out")
    if isinstance(before, dict) and isinstance(before.get("fields"), dict):
        line = before.get("line")
        out["left_out"] = {
            **before,
            "line": f"{line} {CLI_LEFT_OUT_LINE}" if isinstance(line, str) else CLI_LEFT_OUT_LINE,
            "fields": {**before["fields"], **left},
        }
    else:
        out["left_out"] = {"line": CLI_LEFT_OUT_LINE, "fields": left}
    return out


# Help text for each CLI group, surfaced at `keel --help`.
_GROUP_HELP: dict[tuple[str, ...], str] = {
    ("strategy",): "Create, search, fork, diff, and inspect strategies.",
    ("backtest",): "Run backtests and read their results.",
    # 3C-35: `keel live monitor` reads paper runs too, and the top-level list cuts a line at its first sentence.
    ("live",): "Go live and control it; monitor live and paper runs.",
    ("deployments",): "List the deployments in your org (ids, accounts, status).",
    ("paper",): "Start and control paper runs; keel live monitor reads them. "
    "A paper run is simulated: no real orders are placed.",
    ("components",): "Search the component catalog and inspect schemas.",
    ("signals",): "Find signals: Keel's library signals and your own (an alias of blocks search).",
    # D-344 (9), CONFORM-MCP F17: the group's line in `keel --help`.
    ("research",): "Plan, run and read studies of a strategy or signal you already have.",
    ("accounts",): "Read Hyperliquid trading accounts attached to your org.",
    # 3D-25: no host (staging's share links are on another root).
    ("share",): "Publish strategies and backtests as public share links.",
    ("audit",): "Inspect agent / tool call history.",
    ("library",): "Browse and fork verified Keel Library entries.",
    ("ownership",): "Read what a strategy still needs before it can go live.",
    ("strategy", "memory"): "Read and append per-strategy notes (cross-conversation memory).",
    # 3C-35: the six top-level groups that had no line in `keel --help`.
    ("app",): "Print the Keel web app link for any Keel id.",
    ("blocks",): "Find and read reusable output blocks (Keel's and your own).",
    ("plan",): "Read your plan: its limits and what is used.",
    ("screener",): "Run, view, follow and publish screens.",
    ("use",): "Preview, upgrade or detach a block used in a strategy.",
    ("view",): "Describe the view kinds a screen or study can show.",
}

#: 3C-35: each group's help ends with its usual calls written in full, required arguments included, so the group's
#: `--help` is enough to make one (agents read a group's help and then each sub-command's: 8 to 10 help reads a run).
_GROUP_CALLS: dict[tuple[str, ...], tuple[str, ...]] = {
    ("strategy",): (
        'keel strategy search --query "momentum"',
        "keel strategy get str_…",
        'keel strategy compose --source-file strategy.py --name "<name>"',
        "keel strategy fork <str_… or share id>",
    ),
    ("backtest",): (
        "keel backtest run str_… --start-date 2025-01-01 --end-date 2026-01-01",
        "keel backtest watch btr_…",
        "keel backtest summarize btr_…",
        "keel backtest compare btr_… btr_…",
        "keel backtest positions btr_…",
    ),
    # L2-46 (A-2): W36 Opus took `--view positions` as the only read and rebuilt holdings from a backtest.
    ("live",): (
        "keel live monitor",
        "keel live monitor dep_… --view positions|weights|trades",
        "keel live control dep_… --action pause",
    ),
    ("paper",): (
        "keel paper deploy str_… --capital 10000",
        "keel live monitor dep_… --view positions|weights|trades",
        "keel paper control dep_… --action stop",
    ),
    ("deployments",): ("keel deployments list",),
    ("components",): (
        'keel components search --query "<what it should do>"',
        "keel components describe <Name>",
        "keel components describe-batch <Name> <Name>",
    ),
    ("research",): (
        "keel research plan --template check --subjects 'Strategy(\"str_…@3\")'",
        "keel research run pln_…",
        "keel research get stu_…",
    ),
    ("accounts",): ("keel accounts list",),
    ("share",): ("keel share create btr_…", "keel share create str_…"),
    ("audit",): ("keel audit list-last --n 20",),
    ("library",): ("keel library list", "keel library get <slug>", "keel library fork <slug>"),
    ("ownership",): ("keel ownership status str_…",),
    ("signals",): ('keel signals search "<words>"',),
    ("app",): ("keel app open str_…", "keel app open btr_…"),
    ("blocks",): ('keel blocks search "<words>"', "keel blocks get <block>"),
    ("plan",): ("keel plan status",),
    ("screener",): (
        "keel screener list",
        "keel screener run --source-file screen.py",
        "keel screener view str_…",
    ),
    ("use",): ("keel use preview str_… --ref <block> --output <output>",),
    ("view",): ("keel view describe", "keel view describe <kind>"),
}

#: 3C-35: the top-level help says where the strategy language is taught.
ROOT_EPILOG = (
    "\b\nThe strategy language is taught by keel help:\n"
    "  keel help            lists its documents\n"
    "  keel help <topic>    reads one"
)

#: 3D-27 (F78), level 1 on: the root help says which commands print compact JSON and how to get the whole answer.
#: Named from :data:`CLI_COMPACT_CUTS`, never typed, so a command added there is named here too.
ROOT_JSON_LINE = (
    "--format json on {commands} prints one line and leaves out what only a chat host's card draws "
    "(named in left_out); add --full for the whole answer, indented."
)

#: L2-47 (T28): the operating-core sections the root help also carries, each with the switch that serves its group.
#: The CLI has no instructions, so `keel --help` never said that a ranking now is a screen or that a question about a
#: strategy or signal you have is a study (W08 Sonnet did not reach). The text is the section's own first paragraph
#: (``screens_core.md``, ``research_core.md``), read through the assembler, never a copy.
_ROOT_SECTIONS: tuple[tuple[str, str], ...] = (
    ("screens", "screens_served"),
    ("research", "research_served"),
)


def root_epilog(*, research: bool) -> str:
    """:data:`ROOT_EPILOG`, then each :data:`_ROOT_SECTIONS` line its switch serves (``research`` is the value
    :func:`register_all` read once), in the CLI's words (each tool named as its ``keel`` command)."""
    from pipeline_engine.reference.system import assemble

    from . import _toolsets
    from ._research_commands import cli_text

    served = {"screens_served": _toolsets.screens_served(), "research_served": research}
    lines = [
        cli_text(assemble.section(sid).terse) for sid, switch in _ROOT_SECTIONS if served[switch]
    ]
    if _names_as_commands():
        lines.append(ROOT_JSON_LINE.format(commands=", ".join(compact_commands(research=research))))
    # "\b": Click would rewrap the paragraph at a hyphen and print `keel screener view- set`.
    return "\n\n".join([ROOT_EPILOG, *("\b\n" + line for line in lines)])


def compact_commands(*, research: bool) -> list[str]:
    """The ``keel`` commands :data:`CLI_COMPACT_CUTS` covers, as typed (the research ones only when served)."""
    from . import OUTCOMES, _bootstrap

    _bootstrap()
    out = []
    for name in CLI_COMPACT_CUTS:
        if name.startswith("keel_research_") and not research:
            continue
        tool = OUTCOMES.get(name)
        if tool is not None and tool.cli_path:
            out.append("keel " + " ".join(p.replace("_", "-") for p in tool.cli_path))
    return out


def _group_epilog(path: tuple[str, ...]) -> str | None:
    """``Usual calls:`` and :data:`_GROUP_CALLS`' lines; ``\\b`` keeps Click from rewrapping a command."""
    calls = _GROUP_CALLS.get(path)
    return "\b\nUsual calls:\n" + "\n".join(f"  {c}" for c in calls) if calls else None


# ── L2-80 (A-17): CLI discovery in one read ─────────────────────────────
#
# Opus's 16 CLI runs spent 107 calls and 800,000 characters on help pages: a group's help named its commands but not
# their arguments, so agents read every leaf, and a usage error taught one flag a round. A group's help is now a
# command card (each command with its arguments and options on one line), and a command's usage line is that same
# line, so a usage error prints all of it. Every account (CLI help; plan section 8).

#: The card's heading.
CARD_HEADING = "Each command with its arguments ([…] optional, ... repeatable):"
#: Options every command has, left out of its card line.
_CARD_SKIP = frozenset({"help", "format"})
#: A choice option names its values on the card while they fit this many characters; past it, ``…``.
_CARD_CHOICES_MAX = 48


def _card_option(param: click.Option) -> str:
    longs = [o for o in param.opts if o.startswith("--")] or list(param.opts)
    if param.is_flag:
        # A `--x/--no-x` flag shows the form that changes its default.
        flag = (
            param.secondary_opts[0] if param.secondary_opts and param.default is True else longs[0]
        )
        piece = flag
    else:
        choices = getattr(param.type, "choices", None)
        joined = "|".join(str(c) for c in choices) if choices else ""
        if joined and len(joined) <= _CARD_CHOICES_MAX:
            value = joined
        elif isinstance(param.type, (click.types.IntParamType, click.types.FloatParamType)):
            value = "N"
        else:
            value = "…"
        piece = f"{longs[0]} {value}"
    if not param.required:
        piece = f"[{piece}]"
    return piece + ("..." if param.multiple else "")


def _card_argument(param: click.Argument) -> str:
    if param.metavar:
        return param.metavar
    name = (param.name or "").upper()
    piece = name if param.required else f"[{name}]"
    return piece + ("..." if param.nargs == -1 else "")


def card_pieces(command: click.Command, ctx: click.Context) -> list[str]:
    """``command``'s arguments, then its options, as its card writes them: required ones bare, optional ones in
    brackets, a repeatable one followed by ``...``; hidden options and the ones every command has left out."""
    arguments, options = [], []
    for param in command.get_params(ctx):
        if isinstance(param, click.Argument):
            arguments.append(_card_argument(param))
        elif isinstance(param, click.Option) and not param.hidden and param.name not in _CARD_SKIP:
            options.append(param)
    # Required options first, then the rest by name (Click keeps them in decorator order, reversed).
    options.sort(key=lambda p: (not p.required, (p.name or "")))
    return arguments + [_card_option(p) for p in options]


class CardCommand(click.Command):
    """An outcome command whose usage line is its card (L2-80): Click prints the usage line on ``--help`` and above
    every usage error, so a refused flag or a missing option shows every argument and option at once."""

    def collect_usage_pieces(self, ctx: click.Context) -> list[str]:
        return card_pieces(self, ctx)


def _keel_path(ctx: click.Context) -> str:
    parts = ctx.command_path.split()
    if parts:
        parts[0] = "keel"
    return " ".join(parts)


def group_card(group: click.Group, ctx: click.Context) -> list[str]:
    """One line a command, as typed: ``keel backtest run STRATEGY_ID [--start-date …] …``. A command registered under
    several names is listed once, with its other names; a sub-group's commands follow, each on its own line."""
    names: dict[int, list[str]] = {}
    commands: dict[int, click.Command] = {}
    for name in group.list_commands(ctx):
        command = group.get_command(ctx, name)
        if command is None or command.hidden:
            continue
        names.setdefault(id(command), []).append(name)
        commands.setdefault(id(command), command)
    lines = []
    for key, command in commands.items():
        canonical = command.name if command.name in names[key] else names[key][0]
        sub = click.Context(command, info_name=canonical, parent=ctx)
        if isinstance(command, click.Group):
            lines += group_card(command, sub)
            continue
        line = " ".join([_keel_path(sub), *card_pieces(command, sub)])
        others = [n for n in names[key] if n != canonical]
        lines.append(line + (f"  (also: {', '.join(others)})" if others else ""))
    return lines


class CardGroup(click.Group):
    """An outcome group whose help ends with its command card, then its usual calls (L2-80)."""

    def format_epilog(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
        lines = group_card(self, ctx)
        if lines:
            formatter.write_paragraph()
            with formatter.indentation():
                formatter.write_text(
                    "\b\n" + CARD_HEADING + "\n" + "\n".join(f"  {line}" for line in lines)
                )
        super().format_epilog(ctx, formatter)


class HandWrittenCardGroup(CardGroup):
    """F125 (L4-02): a hand-written group (``auth``, ``universe``, ``context``, ``arm``, ``project``, ``skills``) with
    the outcome groups' command card: every command it declares is a :class:`CardCommand` (so its usage line, and every
    usage error, prints all its arguments and options), and every sub-group one of these (``arm live``)."""

    command_class = CardCommand
    group_class = type


#: L2-80: a group that runs its usual command when given none (``keel plan`` runs ``keel plan status``), where it
#: printed its help and exited 2.
_GROUP_DEFAULTS: dict[tuple[str, ...], str] = {("plan",): "status", ("deployments",): "list"}


def _run_default(name: str):
    @click.pass_context
    def callback(ctx: click.Context) -> None:
        if ctx.invoked_subcommand is None:
            ctx.invoke(ctx.command.get_command(ctx, name))

    return callback


# CLI verb aliases — keys are the canonical leaf name (matches the
# tool's `cli_path[-1]`), values are the additional verb names to also
# register. Used for UX-discoverability where the canonical tool name
# is misleading or non-obvious. Agents keep reaching for these
# alternatives by intuition; instead of fighting that, accept them.
_CLI_VERB_ALIASES: dict[tuple[str, ...], tuple[str, ...]] = {
    # `keel components compose-help <name>` is the canonical name (matches
    # the MCP tool `keel_components_get`), but "describe" is what
    # every agent reaches for. The misnamed-tool finding is filed as P2 in
    # `projects/agent-v2/06-prod-readiness-followups.md`; the proper
    # rename ships in v0.5.0 as a breaking change. Until then, accept
    # both verb forms in the CLI so agents aren't blocked.
    ("components", "compose-help"): ("describe", "detail", "get"),
    # `keel backtest positions` is the canonical verb (MCP
    # `keel_backtest_positions`, founder rename 2026-09-23, Q-1893); it
    # shipped as `keel backtest trades` the same day, which stays an alias.
    ("backtest", "positions"): ("trades",),
}

#: A command under another group, with arguments preset: ``{alias path: (target path, preset args)}``. 07 A1 and
#: §2.2: ``keel signals search`` is ``keel blocks search --role signal``, a CLI alias, not a registry entry (one search
#: over outputs, not two). A3 A1: ``keel signals`` was "No such command".
_CLI_PRESET_ALIASES: dict[tuple[str, ...], tuple[tuple[str, ...], dict]] = {
    ("signals", "search"): (("blocks", "search"), {"role": "signal"}),
    # D-415 D5: ``keel signals list`` is ``keel research get --library mine`` (the user's own signals with their calls)
    ("signals", "list"): (("research", "get"), {"library": "mine"}),
}

#: AUDIT S3 #14: what each preset alias does, in its own words, for ``keel <group> --help`` (whose command list read
#: only "`keel blocks search --role signal`.") and the command's own help; the target command follows as "The same as
#: …".
_CLI_PRESET_HELP: dict[tuple[str, ...], str] = {
    ("signals", "search"): (
        "Find signals, Keel's library signals and your own, by terms, family or output type."
    ),
    ("signals", "list"): "List your signals, each with the exact call a study names it by.",
}


def register_all(parent: click.Group, outcomes: dict[str, OutcomeTool]) -> None:
    """Attach every outcome tool as a CLI command under `parent`.

    Groups are derived from `tool.cli_path[:-1]`; the leaf becomes the
    command name. Any aliases declared in `_CLI_VERB_ALIASES` register
    the same Click command under additional names.
    """
    from ._toolsets import is_research_tool, level1_tool_served, research_served

    group_cache: dict[tuple[str, ...], click.Group] = {(): parent}
    # `keel research` exists only while this caller's /v1/me serves Research
    # (research.enabled on; FINAL-LIST §D): off, no verb and no help line.
    served = research_served()
    if parent.epilog is None:
        # 3C-35: `keel --help` says where the language is taught; L2-47: and the screens and research lines it serves.
        parent.epilog = root_epilog(research=served)
    # A level 1 tool's command exists only while this caller's /v1/me block is
    # on and lists its capability (lane D1): off, no verb and no help line.
    visible = {
        name: tool
        for name, tool in outcomes.items()
        if not tool.mcp_only and (served or not is_research_tool(name)) and level1_tool_served(name)
    }

    for tool in visible.values():
        cmd = _build_click_command(tool)
        group_path = tool.cli_path[:-1]
        group = _ensure_group(parent, group_path, group_cache)
        group.add_command(cmd)
        # Register aliases (same callback, different verb name).
        aliases = _CLI_VERB_ALIASES.get(tool.cli_path, ())
        for alias_name in aliases:
            group.add_command(cmd, name=alias_name)
    by_path = {tool.cli_path: tool for tool in visible.values()}
    for path, (target, preset) in _CLI_PRESET_ALIASES.items():
        tool = by_path.get(target)
        if tool is None:
            continue
        group = _ensure_group(parent, path[:-1], group_cache)
        group.add_command(_preset_command(tool, path[-1], preset, path))


def _preset_command(
    tool: OutcomeTool, name: str, preset: dict, path: tuple[str, ...] = ()
) -> click.Command:
    """An existing command under another group with some arguments preset (``_CLI_PRESET_ALIASES``): the same
    callback, each preset applied when the caller did not send that argument."""
    cmd = _build_click_command(tool)
    callback = cmd.callback
    assert callback is not None

    def preset_callback(**kwargs):
        for key, value in preset.items():
            if kwargs.get(key) is None:
                kwargs[key] = value
        return callback(**kwargs)

    target = " ".join(tool.cli_path)
    flags = " ".join(f"--{k.replace('_', '-')} {v}" for k, v in preset.items())
    same = f"The same as `keel {target} {flags}`."
    said = _CLI_PRESET_HELP.get(path)
    return CardCommand(
        name=name,
        params=cmd.params,
        callback=preset_callback,
        help=f"{said} {same}" if said else f"`keel {target} {flags}`: {cmd.help or ''}".strip(),
        short_help=said or f"`keel {target} {flags}`.",
    )


def _ensure_group(
    root: click.Group,
    path: tuple[str, ...],
    cache: dict[tuple[str, ...], click.Group],
) -> click.Group:
    if path in cache:
        return cache[path]
    parent = _ensure_group(root, path[:-1], cache)
    leaf = path[-1].replace("_", "-")
    said = _GROUP_HELP.get(path)
    default = _GROUP_DEFAULTS.get(path)
    if default is not None:
        command = " ".join(path).replace("_", "-")
        said = f"{said} keel {command} alone runs keel {command} {default}." if said else None
    grp = CardGroup(
        name=leaf,
        help=said,
        epilog=_group_epilog(path),
        invoke_without_command=default is not None,
        callback=_run_default(default) if default is not None else None,
    )
    parent.add_command(grp)
    cache[path] = grp
    return grp
