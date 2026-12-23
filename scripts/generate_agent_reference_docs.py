#!/usr/bin/env python3
"""Generate registry-derived MCP/CLI reference docs.

Run from the repo root:
    python packages/keel-trade/keel-sdk/scripts/generate_agent_reference_docs.py

Use --check in CI to fail when generated docs drift:
    python packages/keel-trade/keel-sdk/scripts/generate_agent_reference_docs.py --check
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import click


SCRIPT_DIR = Path(__file__).resolve().parent
SDK_ROOT = SCRIPT_DIR.parent
REPO_ROOT = SDK_ROOT.parent.parent.parent

if str(SDK_ROOT) not in sys.path:
    sys.path.insert(0, str(SDK_ROOT))
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

# Level 1: the reference lists the tools and inputs production serves (coordinator ruling on agent-surface-quality
# lane D6, Option A; ``check_surface_routing.today_outcomes`` and ``served_input_schema``). The Click tree is built
# once per process, when keel.cli.main is first imported, from that process's level 1 state; the test suite pins it
# off (tests/conftest.py), so it is built here as an off caller's in every process alike: a level 1 tool's row names
# its declared CLI path, without the arguments and options the off tree does not carry.
#
# Q-7804: and as a caller Research is served, as the reference's research rows are (``_today()`` lists the research
# tools). Run standalone, no login means Research off (``_research_local``), so the CLI had no ``keel research``
# verb and every research row's arguments and options read "-"; the drift test passed only because the suite's
# conftest pins Research on before this import. The generator now pins it the same way itself (the local read
# answers True, nothing bound: ``research_served_bound()`` stays None, as in the suite, D-358).
import check_surface_routing  # noqa: E402
from keel.tools.outcomes import (  # noqa: E402
    OUTCOMES,
    _bootstrap,
    _research_local,  # noqa: E402
    _toolsets,  # noqa: E402
)
from keel.tools.outcomes._toolsets import (  # noqa: E402
    LEVEL1_OFF,
    default_toolsets,
    is_tool_loaded,
    level1_context,
    live_write_opt_in,
)


_local_research_served = _research_local.local_research_served
_research_local.local_research_served = lambda: True
try:
    with level1_context(LEVEL1_OFF):
        from keel.cli.main import cli as KEEL_CLI  # noqa: E402
finally:
    _research_local.local_research_served = _local_research_served
from release_date import keel_trade_release_date  # noqa: E402


PACKAGE_REFERENCE = REPO_ROOT / "packages" / "keel-trade" / "docs" / "tool-reference.md"
SITE_REFERENCE = (
    REPO_ROOT / "services" / "keel-site" / "content" / "docs" / "sdk" / "tool-reference.mdx"
)

# The default local toolsets, read from the SDK (it gains `paper` with the
# released paper SDK, PT2-91), never typed here.
DEFAULT_TOOLSETS = default_toolsets()
# The hosted endpoint URL comes from the agent-surface source, never typed.
AGENT_SURFACE = REPO_ROOT / "shared" / "agent-surface.json"


def _today() -> dict:
    """The registry production serves, from its one owner (check_surface_routing.today_outcomes)."""

    return check_surface_routing.today_outcomes()


def _hosted_tools() -> frozenset[str]:
    """The hosted surface, from its one owner (check_surface_routing.hosted_tool_names):
    LISTED_PROFILE_TOOLS plus the screen tools while prod serves screens to every host."""

    return check_surface_routing.hosted_tool_names()


def _command_for_path(path: tuple[str, ...]) -> click.Command | None:
    current: click.Command = KEEL_CLI
    for part in path:
        if not isinstance(current, click.Group):
            return None
        current = current.commands.get(part.replace("_", "-"))
        if current is None:
            return None
    return current


def _all_leaf_commands(
    command: click.Command, path: tuple[str, ...] = ()
) -> dict[tuple[str, ...], click.Command]:
    if not isinstance(command, click.Group):
        return {path: command}

    leaves: dict[tuple[str, ...], click.Command] = {}
    for name, child in command.commands.items():
        leaves.update(_all_leaf_commands(child, path + (name,)))
    return leaves


def _param_label(prop: str, schema: dict) -> str:
    required_marker = "*" if schema.get("required") else ""
    typ = schema.get("type", "string")
    enum = schema.get("enum")
    if enum:
        typ = ", ".join(str(item) for item in enum)
    return f"`{prop}`{required_marker} ({typ})"


def _full_schema(tool) -> dict:
    """The local full surface's schema: an existing tool's paper form once the
    paper SDK is released (the CLI and local MCP server publish it; PT2-91),
    with its level 1 inputs only while level 1 is served to every org (check_surface_routing.served_input_schema)."""

    if _toolsets.PAPER_SDK_RELEASED and tool.paper_input_schema is not None:
        return check_surface_routing.served_input_schema(tool.paper_input_schema)
    return check_surface_routing.served_input_schema(tool.input_schema)


def _full_description(tool) -> str:
    """The local full surface's description, paper form included (see above)."""
    if _toolsets.PAPER_SDK_RELEASED and tool.paper_description is not None:
        return tool.paper_description
    return tool.description


def _schema_args(tool_name: str) -> tuple[str, str]:
    schema = _full_schema(_today()[tool_name])
    properties = schema.get("properties", {})
    required = set(schema.get("required", []))

    required_args: list[str] = []
    optional_args: list[str] = []
    for prop, prop_schema in properties.items():
        entry_schema = dict(prop_schema)
        entry_schema["required"] = prop in required
        label = _param_label(prop, entry_schema)
        if prop in required:
            required_args.append(label)
        else:
            optional_args.append(label)

    return ", ".join(required_args) or "-", ", ".join(optional_args) or "-"


def _one_line(text: str) -> str:
    compact = " ".join(text.split())
    first = compact.split(". Do NOT use", 1)[0]
    first = first.split(". ", 1)[0]
    return first.rstrip(".")


def _mdx_escape(text: str) -> str:
    """Escape prose that MDX would otherwise parse as JSX tags."""
    return text.replace("<", "&lt;").replace(">", "&gt;")


def _annotation_summary(annotations: dict) -> str:
    tags: list[str] = []
    if annotations.get("readOnlyHint"):
        tags.append("read-only")
    else:
        tags.append("write")
    if annotations.get("destructiveHint"):
        tags.append("destructive")
    if annotations.get("idempotentHint"):
        tags.append("idempotent")
    if annotations.get("openWorldHint"):
        tags.append("open-world")
    return ", ".join(tags)


def _option_names(command: click.Command) -> str:
    names: list[str] = []
    for param in command.params:
        if isinstance(param, click.Option) and not param.hidden:
            visible = [opt for opt in param.opts + param.secondary_opts if opt != "--help"]
            names.extend(visible)
    return ", ".join(f"`{name}`" for name in names) or "-"


def _argument_names(command: click.Command) -> str:
    names: list[str] = []
    for param in command.params:
        if not isinstance(param, click.Argument):
            continue
        if param.metavar:
            # F152: a positional that stands for inputs (L2-80's scalars, RW-55's array) carries their names in its
            # metavar (``[REF_A] [REF_B]``, ``[QUERY]...``); its Click name is an internal destination.
            for token in param.metavar.split():
                word = token.rstrip(".").strip("[]").lower()
                names.append(f"`{word}...`" if token.endswith("...") else f"`{word}`")
        else:
            names.append(f"`{param.name}`" if param.nargs != -1 else f"`{param.name}...`")
    return ", ".join(names) or "-"


def _cli_command_label(path: tuple[str, ...]) -> str:
    return "`keel " + " ".join(path) + "`"


def _table_cell(value: str) -> str:
    return str(value).replace("\n", " ").replace("|", "\\|").strip()


def _table_row(cells: list[str]) -> str:
    return "| " + " | ".join(_table_cell(cell) for cell in cells) + " |"


def _outcome_table() -> str:
    lines = [
        _table_row(
            [
                "MCP tool",
                "Hosted",
                "CLI command",
                "Toolset",
                "Scope",
                "Annotations",
                "Required args",
                "Optional args",
            ]
        ),
        _table_row(["---", "---", "---", "---", "---", "---", "---", "---"]),
    ]
    for name, tool in sorted(_today().items()):
        required, optional = _schema_args(name)
        cli = _cli_command_label(tool.cli_path)
        if tool.mcp_only:
            cli += " (CLI-only implementation)"
        lines.append(
            _table_row(
                [
                    f"`{name}`",
                    "✓" if name in _hosted_tools() else "—",
                    cli,
                    f"`{tool.toolset}`",
                    f"`{tool.required_action or 'read'}`",
                    _annotation_summary(tool.annotations),
                    required,
                    optional,
                ]
            )
        )
    return "\n".join(lines)


def _tool_descriptions(*, mdx: bool) -> str:
    today = _today()
    by_toolset: dict[str, list[str]] = {}
    for name, tool in sorted(today.items()):
        by_toolset.setdefault(tool.toolset, []).append(name)

    sections: list[str] = []
    for toolset in (
        "always",
        "read-only",
        "backtest",
        "share",
        "live-read",
        "paper",
        "live-write",
    ):
        names = by_toolset.get(toolset, [])
        if not names:
            continue
        sections.append(f"### `{toolset}`")
        for name in names:
            tool = today[name]
            description = _one_line(_full_description(tool))
            if mdx:
                description = _mdx_escape(description)
            sections.append(f"- `{name}`: {description}.")
        sections.append("")
    return "\n".join(sections).strip()


def _cli_only_table() -> str:
    leaves = _all_leaf_commands(KEEL_CLI)
    # Every registered tool's path, level 1 included: a level 1 command is an outcome tool, never a CLI-only one.
    outcome_paths = {tool.cli_path for tool in OUTCOMES.values()}
    lines = [
        _table_row(["CLI command", "Positional args", "Options"]),
        _table_row(["---", "---", "---"]),
    ]
    for path, command in sorted(leaves.items()):
        if path in outcome_paths:
            continue
        lines.append(
            _table_row(
                [
                    _cli_command_label(path),
                    _argument_names(command),
                    _option_names(command),
                ]
            )
        )
    return "\n".join(lines)


def _cli_outcome_table() -> str:
    lines = [
        _table_row(["CLI command", "MCP tool", "Positional args", "Options"]),
        _table_row(["---", "---", "---", "---"]),
    ]
    for name, tool in sorted(_today().items()):
        command = _command_for_path(tool.cli_path)
        if command is None:
            args = "-"
            options = "-"
        else:
            args = _argument_names(command)
            options = _option_names(command)
        lines.append(
            _table_row(
                [
                    _cli_command_label(tool.cli_path),
                    f"`{name}`",
                    args,
                    options,
                ]
            )
        )
    return "\n".join(lines)


def render_reference(*, mdx: bool) -> str:
    _bootstrap()
    today = _today()
    total_tools = len(today)
    default_tools = sum(
        1
        for tool in today.values()
        if is_tool_loaded(tool.toolset, DEFAULT_TOOLSETS, cli_only=tool.cli_only)
    )
    live_write_tools = sum(1 for tool in today.values() if tool.toolset == "live-write")
    hosted_tools = len(_hosted_tools())
    hosted_endpoint = json.loads(AGENT_SURFACE.read_text())["endpoint"]["hosted"]

    parts: list[str] = []
    if mdx:
        parts.append(
            "---\n"
            "title: MCP Tool Reference\n"
            'description: "Every Keel MCP outcome tool with its CLI equivalent: which ones the hosted endpoint registers, the opt-in live-write tools, and the CLI-only commands."\n'
            f'updated: "{keel_trade_release_date()}"\n'
            "---"
        )

    parts.extend(
        [
            "# MCP Tool Reference",
            "> Generated from `keel.tools.outcomes.OUTCOMES` and the live Click command tree. Do not edit this file by hand; run `python packages/keel-trade/keel-sdk/scripts/generate_agent_reference_docs.py`.",
            f"The `keel-trade` registry holds **{total_tools} outcome tools**; the `keel` CLI and the local stdio MCP server bind to it. The hosted endpoint (`{hosted_endpoint}`) registers a **{hosted_tools}-tool research/backtest/read surface** of them — the surface Claude, ChatGPT and every remote-MCP client see. The default local stdio MCP surface exposes **{default_tools} tools**, including read-only `keel_live_monitor`; the **{live_write_tools} live-write tools** are opt-in with `{live_write_opt_in()}`.",
            "`KEEL_TOOLSETS=live` remains a deprecated compatibility alias for `live-read,live-write`; new configs should use the explicit split.",
            "MCP is the agent surface. The CLI is the reproducible terminal surface. Outcome tools share names, schemas, handlers, structured errors, and safety annotations across both surfaces.",
            "## Outcome Tools",
            "The **Hosted** column marks the tools the hosted endpoint registers (`LISTED_PROFILE_TOOLS`, plus `LISTED_SCREEN_TOOLS` while prod serves screens to every host); every row is on the local stdio server and the CLI.",
            _outcome_table(),
            "## Tool Descriptions",
            _tool_descriptions(mdx=mdx),
            "## CLI Equivalents",
            "Outcome commands generated from the registry:",
            _cli_outcome_table(),
            "## CLI-Only Commands",
            "These commands are intentionally not MCP tools. They handle local setup, credentials, project scaffolding, local context, local arming, and local universe files.",
            _cli_only_table(),
        ]
    )
    return "\n\n".join(parts).strip() + "\n"


def write_outputs() -> None:
    outputs = {
        PACKAGE_REFERENCE: render_reference(mdx=False),
        SITE_REFERENCE: render_reference(mdx=True),
    }
    for path, content in outputs.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        print(f"Wrote {path.relative_to(REPO_ROOT)}")


def check_outputs() -> int:
    expected = {
        PACKAGE_REFERENCE: render_reference(mdx=False),
        SITE_REFERENCE: render_reference(mdx=True),
    }
    drifted: list[Path] = []
    for path, content in expected.items():
        if not path.exists() or path.read_text(encoding="utf-8") != content:
            drifted.append(path)

    if not drifted:
        print("Generated agent reference docs are fresh.")
        return 0

    print("Generated agent reference docs are stale:", file=sys.stderr)
    for path in drifted:
        print(f"  - {path.relative_to(REPO_ROOT)}", file=sys.stderr)
    print(
        "Run: python packages/keel-trade/keel-sdk/scripts/generate_agent_reference_docs.py",
        file=sys.stderr,
    )
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="Fail if generated docs are stale")
    args = parser.parse_args(argv)

    if args.check:
        return check_outputs()
    write_outputs()
    return 0


if __name__ == "__main__":
    sys.exit(main())
