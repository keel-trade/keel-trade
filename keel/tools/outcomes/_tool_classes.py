"""What KIND of step each outcome tool is, for the agent funnel (spec 01 §3).

The agent-funnel measurement asks where a connector user stops: did they
only orient themselves, look around the catalogue, build something, run it,
read the result, share it, or go live? Each tool call answers that by its
class. This module is the ONE map from tool name to class. The hosted MCP
server stamps the class on every tool-call audit row it forwards
(``services/mcp-server``), and the funnel truth query
(``scripts/analytics/agent_funnel.py``) reads the same map, so the two can
never disagree about what a call was.

It is measurement metadata only. Nothing here reaches a tool's description,
schema, result or instructions: an agent never sees a class.

The map was first written in ``scripts/analytics/agent_funnel.py`` and
reviewed with the founder (2026-10-04): ``keel_backtest_compare`` is
``inspect`` and ``keel_share_create`` is ``share``. It is keyed on the
canonical (registered) names, and also lists every deprecated spelling in
``_toolsets.TOOL_ALIASES`` under its new name's class, because a frozen
connector catalog still calls the old names and historical audit rows carry
them. ``tests/test_tool_classes.py`` fails if any registered tool, on any
toolset or profile (local-only tools included), has no class.
"""

from __future__ import annotations

from typing import Literal, get_args

from ._toolsets import TOOL_ALIASES, canonical_tool_name


ToolClass = Literal["orientation", "discovery", "build", "run", "inspect", "share", "live"]

#: Every class, in funnel order.
TOOL_CLASS_NAMES: tuple[str, ...] = get_args(ToolClass)

#: Class per CANONICAL tool name. Add a row when a tool is registered; the
#: test names any tool without one.
_CANONICAL_CLASSES: dict[str, ToolClass] = {
    # Screeners spec 06: full-profile additions; existing classes stay fixed.
    "keel_blocks_get": "discovery",
    "keel_blocks_search": "discovery",
    "keel_view_describe": "discovery",
    "keel_screener_action": "build",
    "keel_screener_copy": "build",
    # L1-25 (Q-10382): a screen run's look saved as the caller's own screen, CLI only like keel_screener_copy.
    "keel_screener_save": "build",
    "keel_screener_view_set": "build",
    "keel_use_detach": "build",
    "keel_use_upgrade": "build",
    "keel_use_preview": "inspect",
    "keel_screener_list": "inspect",
    "keel_screener_passing": "inspect",
    "keel_screener_view": "inspect",
    "keel_screener_run": "run",
    "keel_screener_refresh": "run",
    "keel_screener_publish": "share",
    "keel_screener_unpublish": "share",
    "keel_screener_describe": "share",
    "keel_screener_follow": "share",
    "keel_screener_follow_view_set": "share",
    # Research spec 07 §5.1 (10 R10-07-1): every research OutcomeTool, the
    # cli_only verbs too.
    **dict.fromkeys(
        (
            "keel_research_plan",
            "keel_research_view_set",
            "keel_research_note",
            "keel_research_make_signal",
            "keel_research_add",
            "keel_research_save",
            "keel_research_copy",
            "keel_research_project",
            "keel_research_set_aside",
            "keel_research_restore",
            "keel_research_archive",
            "keel_research_delete",
        ),
        "build",
    ),
    **dict.fromkeys(
        (
            "keel_research_run",
            "keel_research_run_draft",
            "keel_research_resume",
            "keel_research_retry",
            "keel_research_cancel",
        ),
        "run",
    ),
    **dict.fromkeys(
        (
            "keel_research_get",
            "keel_research_watch",
            "keel_research_list",
            "keel_research_data",
            "keel_research_shares",
        ),
        "inspect",
    ),
    "keel_research_brief": "orientation",
    "keel_research_steps": "discovery",
    # orientation: what is Keel, what does my account have, am I connected
    "keel_help": "orientation",
    "keel_account_status": "orientation",
    "keel_plan_usage": "orientation",
    "keel_connection_check": "orientation",
    "keel_feedback": "orientation",
    "keel_auth_login": "orientation",
    "keel_auth_logout": "orientation",
    "keel_accounts_list": "orientation",
    "keel_audit_list_last": "orientation",
    "keel_overview": "orientation",  # lane D7: the account in one read (level 1)
    # discovery: components, library, search
    "keel_components_search": "discovery",
    "keel_components_get": "discovery",
    "keel_components_get_many": "discovery",
    "keel_library_list": "discovery",
    "keel_library_get": "discovery",
    "keel_strategy_search": "discovery",
    "keel_indicator_screen": "discovery",  # agentic-finance: one indicator across markets (level 1; hosted)
    "keel_markets": "discovery",  # lane D7: the markets, and a rule's coins as of a day (level 1)
    # build: create or change a strategy
    "keel_strategy_compose": "build",
    "keel_library_fork": "build",
    "keel_strategy_fork": "build",
    "keel_strategy_restore": "build",
    "keel_strategy_notes_add": "build",
    "keel_strategy_delete": "build",
    "keel_strategy_push": "build",
    "keel_strategy_upgrade": "build",
    "keel_strategy_discard": "build",
    "keel_record": "build",  # lane D7: one append-only record (level 1; hosted)
    # run: start a backtest, or run a strategy forward on paper. Paper is
    # simulated, so it is never `live`; the funnel's "started paper" stage
    # reads deploy rows, not this class (paper-trading-v2 S07 §3.13).
    "keel_backtest_run": "run",
    "keel_paper_deploy": "run",
    "keel_paper_control": "run",
    "keel_paper_renew": "run",  # agentic-finance: `keel paper renew` (CLI only; it buys a month)
    "keel_backtest_cancel": "run",  # lane D4: the run's lifecycle, as keel_research_cancel (level 1)
    # inspect: read results or saved work
    "keel_backtest_summarize": "inspect",
    "keel_backtest_positions": "inspect",
    "keel_backtest_watch": "inspect",
    "keel_backtest_compare": "inspect",
    "keel_strategy_get": "inspect",
    "keel_strategy_status": "inspect",
    "keel_strategy_diff": "inspect",
    "keel_strategy_history": "inspect",
    "keel_strategy_notes_read": "inspect",
    "keel_strategy_readiness": "inspect",
    "keel_strategy_checkout": "inspect",
    "keel_strategy_pull": "inspect",
    "keel_strategy_workspaces": "inspect",
    "keel_app_link": "inspect",
    "keel_series": "inspect",  # lane D4: a run's daily series (level 1)
    "keel_work_list": "inspect",  # agentic-finance: `keel work` (CLI only; an agent asks keel_find)
    "keel_find": "inspect",  # lane D7: one question about the account's things (level 1; hosted)
    "keel_get": "inspect",  # lane D7: things by reference (level 1)
    # share
    "keel_share_create": "share",
    "keel_shares_list": "share",  # lane S2: the account's share links (level 1, local only)
    "keel_shares_end": "share",  # round 3b item 14: end a share link (level 1, local only)
    # live: deploy, monitor, control, and the exchange account it trades on
    "keel_live_deploy": "live",
    "keel_live_control": "live",
    "keel_live_update": "live",
    "keel_live_monitor": "live",
    "keel_live_quality": "live",
    "keel_live_receipt": "live",
    "keel_deployments_list": "live",
    "keel_accounts_safety": "live",
    "keel_accounts_connect": "live",  # agentic-finance: local only, it signs with the caller's own wallet
}

#: Class per tool name: every canonical name, plus every deprecated spelling
#: under the class of the tool it now calls (derived, so the two cannot drift).
TOOL_CLASSES: dict[str, ToolClass] = {
    **_CANONICAL_CLASSES,
    **{
        old: _CANONICAL_CLASSES[new]
        for old, new in TOOL_ALIASES.items()
        if new in _CANONICAL_CLASSES
    },
}


def tool_class(name: str) -> ToolClass | None:
    """The class of tool ``name`` (canonical or a deprecated spelling).

    ``None`` for a name that is not a Keel tool, so a caller records absence
    rather than a guess.
    """
    return TOOL_CLASSES.get(canonical_tool_name(name))


__all__ = ["TOOL_CLASSES", "TOOL_CLASS_NAMES", "ToolClass", "tool_class"]
