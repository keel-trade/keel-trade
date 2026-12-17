"""The next call a book tool names, checked against the surface it is served on (X11, Q-9642).

The book tools' texts had two forms chosen by profile only (``_paper_strings.PaperString``): ``listed`` for the
hosted connector and ``full`` for everything else, with "full" read as "every tool is here". The default local
server is the full profile, yet it loads ``_toolsets.default_toolsets()``, which leaves out ``live-write``
(``keel_live_deploy``, ``keel_live_control``, ``keel_live_update``). Text written for "full" therefore named tools
that server does not list, and an agent following it found no such tool.

:func:`tool_served` answers the question the profile could not: is this tool on the surface serving this call now.
A text that names a tool asks it first; when the answer is no it names the place the step is reached instead
(:func:`live_tools_line`). The listed forms are untouched: the hosted definitions are held as reviewed.
"""

from __future__ import annotations


#: The tools only the opt-in ``live-write`` toolset loads.
LIVE_WRITE_TOOLS: tuple[str, ...] = ("keel_live_deploy", "keel_live_control", "keel_live_update")


def tool_served(name: str) -> bool:
    """Whether ``name`` is a tool the surface serving this call lists now.

    A server, local or hosted (``keel.surface``: ``local-mcp``, ``hosted-mcp``; or any listed-profile process), lists
    what ``_toolsets.is_tool_loaded`` loads under its profile and ``KEEL_TOOLSETS``. The CLI has every registered
    command (its context carries no toolsets) and a bare SDK import can call every handler, each gated only by
    level 1. A name no tool registers is never served.
    """
    from keel.surface import current_surface

    from . import OUTCOMES, _bootstrap
    from ._toolsets import is_listed_profile, is_tool_loaded, level1_tool_served, load_toolsets

    _bootstrap()
    tool = OUTCOMES.get(name)
    if tool is None:
        return False
    surface = current_surface()
    if surface not in ("local-mcp", "hosted-mcp") and not is_listed_profile():
        if surface == "cli" and tool.mcp_only:
            return False
        return level1_tool_served(name)
    return is_tool_loaded(
        tool.toolset,
        load_toolsets(),
        local_only=tool.local_only,
        name=tool.name,
        cli_only=tool.cli_only,
    )


def live_tools_line() -> str:
    """Where live deployments are acted on, for a surface that does not list the live tools: the Keel web app, and
    on a local server the ``KEEL_TOOLSETS`` value that adds them (which keeps the default set)."""
    from ._toolsets import live_write_opt_in

    return (
        "Live deployments are started and changed in the Keel web app (`keel_app_link` opens it); a local Keel "
        f"server lists the live tools with {live_write_opt_in()}."
    )


def control_tool_words(tool: str) -> str:
    """The suggestion beside a refusal that names the tool controlling the other class of run: the tool when this
    surface lists it, else where that step is reached here."""
    if tool_served(tool):
        return f"use {tool}"
    if tool in LIVE_WRITE_TOOLS:
        return live_tools_line()
    return f"{tool} is not listed on this surface."
