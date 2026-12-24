"""`keel_account_status` — who is signed in, the quota, what this server carries.

Renamed from `keel_status` on 2026-10-01 (Q-2080): "status" alone read as
service health or strategy state to OpenAI's name scan. The old name is a
callable alias (`_toolsets.TOOL_ALIASES`).

Per spec §4 #1: "Am I authed? Which account? Cache fresh? Catalog
version vs live?"

Do NOT use to enumerate strategies (`keel_strategy_search`).
"""

from __future__ import annotations

from typing import Any

from keel.errors import project_first_week

from . import register
from ._base import OutcomeResult, OutcomeTool, ToolContext
from ._status_view import CAPABILITY_PHRASE, CAPABILITY_PHRASE_PAPER_LISTED, served_org_name
from ._task_status import (
    TASK_INPUT,
    credential_facts,
    read_me,
    signed_out_task,
    task_facts,
    task_line,
)
from ._toolsets import live_write_opt_in


#: The live-trading route's guidance on a HOSTED server without live-write
#: (Q-1744). A hosted user cannot set an environment variable on our server,
#: so "opt in via KEEL_TOOLSETS" names a remedy that does not exist for them;
#: live actions happen in the web app, reached through `keel_app_link`
#: (the same routing as `_surface_hints.LISTED_LIVE_HINT`).
HOSTED_LIVE_ACTIONS_NEXT = (
    "Live actions on a strategy (deploy, pause, resume, stop) are done in the "
    "Keel web app — `keel_app_link` returns the link. This connector does not "
    "carry them, and nothing the user sets here changes that."
)


def _workflow_routes(
    *, live_read_loaded: bool, live_write_loaded: bool, hosted: bool = False
) -> list[dict[str, Any]]:
    """High-signal routes for first-contact agents.

    Keep this compact: `keel_account_status` is usually the first call, so it
    should steer tool choice without becoming another manual.

    ``hosted`` changes only the live-trading route's advice when live-write
    is not loaded: the env-var opt-in is a local-install lever (Q-1744).
    """
    routes: list[dict[str, Any]] = [
        {
            "name": "first_session",
            "when": "new Keel session, unknown auth state, or unfamiliar project",
            "prompt": None,
            "tools": ["keel_account_status", "keel_auth_login", "keel_help"],
            "next": [
                "Call keel_account_status first.",
                "If authenticated=false, call keel_auth_login.",
                "For strategy work, load the strategy-creation prompt before composing.",
                "To start from a verified strategy instead of composing from scratch, see keel_library_list.",
            ],
        },
        {
            "name": "research_strategy",
            "when": "create or materially edit a strategy, then produce evidence",
            "prompt": "strategy-creation",
            "tools": [
                "keel_components_search",
                "keel_components_get_many",
                "keel_strategy_compose",
                "keel_backtest_run",
                "keel_backtest_summarize",
            ],
            "next": [
                "Decompose the thesis into component roles.",
                "Search candidates, then batch-fetch full component schemas.",
                "Dry-run compose before saving; backtest only after compose succeeds.",
            ],
        },
        {
            "name": "existing_strategy_iteration",
            "when": "user names an existing strategy or wants local file edits",
            "prompt": "strategy-fork-and-iterate",
            "tools": [
                "keel_strategy_search",
                "keel_strategy_get",
                "keel_strategy_checkout",
                "keel_strategy_status",
                "keel_strategy_push",
                "keel_backtest_run",
            ],
            "next": [
                "Search or fetch the strategy first.",
                "Use checkout/status/push for local edits; backtest server HEAD.",
            ],
        },
        {
            "name": "debug_recovery",
            "when": "a tool fails, validation loops, auth breaks, or outputs look stale",
            "prompt": "recover-from-error",
            "tools": ["keel_connection_check", "keel_help", "keel_audit_list_last"],
            "next": [
                "Read the structured error envelope before trying another tool.",
                "Use keel_connection_check for environment/auth issues.",
            ],
        },
    ]

    routes.append(
        {
            "name": "live_monitoring",
            "when": ("user asks about running live strategies, portfolio state, or live positions"),
            "prompt": "portfolio-review",
            "tools": ["keel_accounts_list", "keel_live_monitor"],
            "available": live_read_loaded,
            "next": [
                "Use keel_live_monitor(deployment_id='all', view='portfolio') for the aggregate view.",
                (
                    "Use keel_live_monitor(deployment_id=<id>, view='positions') "
                    "for an on-demand Hyperliquid account snapshot."
                ),
                (
                    "Read keel_live_monitor.freshness before interpreting live data; "
                    "positions are exchange snapshots, portfolio/history views are "
                    "recorded backend state."
                ),
            ],
        }
    )

    live_route = {
        "name": "live_trading",
        "when": ("user explicitly asks to deploy, pause, resume, stop, or trigger live capital"),
        "prompt": "deploy-and-monitor",
        "tools": ["keel_accounts_list", "keel_live_deploy", "keel_live_monitor"],
        "available": live_write_loaded,
        "read_available": live_read_loaded,
        "next": [
            f"Opt into live write tools with {live_write_opt_in()}.",
            (
                "Preview first; actual deploy requires confirmation_token, "
                "--yes in agent-mode CLI, live OAuth scope, and local arming."
            ),
            (
                "Read keel_live_monitor.freshness before interpreting live data; "
                "positions are exchange snapshots, portfolio/history views are "
                "recorded backend state."
            ),
            "Use portfolio-review for existing deployment summaries.",
        ],
    }
    if hosted and not live_write_loaded:
        live_route["tools"] = ["keel_app_link", "keel_live_monitor"]
        live_route["next"] = [
            HOSTED_LIVE_ACTIONS_NEXT,
            (
                "Read keel_live_monitor.freshness before interpreting live data; "
                "positions are exchange snapshots, portfolio/history views are "
                "recorded backend state."
            ),
        ]
    if live_write_loaded:
        live_route["tools"].append("keel_live_control")
    routes.append(live_route)
    return routes


#: The live route's `when`, in the base register (spec 02 §2.5).
LIVE_ROUTE_WHEN = "live actions on a running strategy"


def route_facts(routes: list[dict[str, Any]], loaded: Any) -> list[dict[str, Any]]:
    """`{name, when, tools}` for every route whose every tool is loaded.

    The routes' `next` / `prompt` prose was method (the chat layer's), and
    naming a tool the server does not load is a false fact about it."""
    names = set(loaded or [])
    out = []
    for route in routes:
        tools = [t for t in route.get("tools") or [] if isinstance(t, str)]
        if not tools or not set(tools) <= names:
            continue
        when = LIVE_ROUTE_WHEN if route.get("name") == "live_trading" else route.get("when")
        out.append({"name": route.get("name"), "when": when, "tools": tools})
    return out


def action_covered(action: str | None, scopes: list[str]) -> bool:
    """Whether a credential's scopes allow ``action``: the IAM-style match keel-api applies
    (``libs/platform_auth/actions.py`` ``action_matches_pattern``: ``*``, ``domain.*``, ``*.verb``, exact). A tool
    that names no action needs none."""
    if not action:
        return True
    for pattern in scopes:
        if pattern == "*":
            return True
        if pattern.endswith(".*") and (action == pattern[:-2] or action.startswith(pattern[:-1])):
            return True
        if pattern.startswith("*.") and (action.endswith(pattern[1:]) or action == pattern[2:]):
            return True
        if action == pattern:
            return True
    return False


def routes_within_scopes(routes: list[dict[str, Any]], scopes: list[str]) -> list[dict[str, Any]]:
    """Each route without the tools ``scopes`` do not cover (3C-39); a route left with none is left out."""
    from . import OUTCOMES

    out = []
    for route in routes:
        tools = [
            t
            for t in route.get("tools") or []
            if t not in OUTCOMES or action_covered(OUTCOMES[t].required_action, scopes)
        ]
        if tools:
            out.append({**route, "tools": tools})
    return out


def _cli_names_commands() -> bool:
    """Level 1 on the CLI (3C-39): the status names commands, never connector tools. Off: today's answer."""
    from keel.surface import current_surface

    from ._toolsets import level1_on

    return current_surface() == "cli" and level1_on()


def cli_command(name: str) -> str | None:
    """The ``keel`` command that makes tool ``name`` (``_research_commands.cli_call``, the one formatter), or its
    CLI path for a tool the CLI serves through its own command (``keel auth login``); ``None`` when it has none."""
    from . import OUTCOMES
    from ._research_commands import cli_call

    tool = OUTCOMES.get(name)
    if tool is None or not tool.cli_path:
        return None
    return cli_call(name, {}) or "keel " + " ".join(p.replace("_", "-") for p in tool.cli_path)


def _as_cli_status(body: dict[str, Any]) -> None:
    """The CLI's status (3C-39, level 1): ``commands`` (every command this CLI serves) in place of the server's
    ``tools_visible``, and each route's tools as commands.

    F51 (L4-06): ``capabilities``, ``live_monitoring_allowed`` and ``live_trading_allowed`` are the CLI's too, read
    from the tools this CLI registers (``_cli_adapter.register_all``'s rule: not MCP-only, Research while served, a
    level 1 tool while its capability is). They were the MCP toolsets' this process happens to read
    (``KEEL_TOOLSETS``), which filter only the MCP surface, so a CLI whose ``keel live deploy`` exists said
    ``live_trading_allowed: false``."""
    from . import OUTCOMES
    from ._status_view import capabilities_for
    from ._toolsets import is_research_tool, level1_tool_served, research_served

    served = research_served()
    names = {
        name
        for name, tool in OUTCOMES.items()
        if (served or not is_research_tool(name)) and level1_tool_served(name)
    }
    commands = {cli_command(name) for name in names}
    body.pop("tools_visible", None)
    body["commands"] = sorted(c for c in commands if c)
    capabilities = capabilities_for(
        name for name in names if not OUTCOMES[name].mcp_only and OUTCOMES[name].cli_path
    )
    body["capabilities"] = capabilities
    body["live_monitoring_allowed"] = capabilities["monitor"] != "none"
    body["live_trading_allowed"] = capabilities["monitor"] == "read-write"
    if isinstance(body.get("workflow_routes"), list):
        body["workflow_routes"] = [
            {**r, "tools": [c for c in (cli_command(t) for t in r.get("tools") or []) if c]}
            for r in body["workflow_routes"]
        ]


def _first_week_end(block: dict[str, Any], line: str) -> str:
    """`` The first-week 20 end on Dec 21.`` when the served first-week grant still has some left and the sentence
    does not already say when it ends (the v3 row names the grant, not its end: L2-4's agent read 40 as the month's
    allowance); else empty."""
    from datetime import datetime

    fw = block.get("first_week") if isinstance(block.get("first_week"), dict) else {}
    granted, remaining, ends = fw.get("granted"), fw.get("remaining"), fw.get("ends_at")
    if not (
        isinstance(granted, int)
        and isinstance(remaining, int)
        and remaining > 0
        and isinstance(ends, str)
    ):
        return ""
    try:
        day = datetime.fromisoformat(ends.replace("Z", "+00:00"))
    except ValueError:
        return ""
    said = f"{day:%b} {day.day}"
    if said in line or f"{day.day} {day:%b}" in line:
        return ""
    return f" The first-week {granted} end on {said}."


def plan_words(me: dict) -> dict[str, Any]:
    """The backtest allowance and the paper slots from ``/v1/me``, each as ``keel_plan_usage`` words it (L2-3, L2-4).

    ``backtests``: the one sentence ``plan_status._metered_line`` writes ("Backtests: 1 of 40 used on Free; resets …"),
    the first-week grant and the day it ends folded in while some of it is left. ``paper``: the paper slots' block
    (used, limit, remaining) and its sentence, only where the paper tools are served. A part the server did not send
    is absent; nothing is computed here that the server did not serve."""
    from keel.errors import own_plan_name

    from .plan_status import PAPER_UNIT, _cap_block, _metered_line, _paper_served, _served_blocks
    from .plan_status import _plan_status as served_plan_status

    ps = served_plan_status(me)
    org = me.get("org") if isinstance(me.get("org"), dict) else {}
    plan = ps.get("plan") or org.get("plan")
    plan_name = own_plan_name(
        {"plan_name": me.get("plan_name") or ps.get("plan_name"), "plan": plan}
    )
    out: dict[str, Any] = {}
    backtests = _served_blocks(me).get("backtest_runs")
    if backtests is not None:
        line = _metered_line(backtests, plan_name)
        if line:
            out["backtests"] = line + _first_week_end(backtests, line)
    paper = _cap_block(me, PAPER_UNIT) if _paper_served() else None
    if paper is not None:
        on = plan_name or "this plan"
        if paper["limit"] == "unlimited":
            words = "Paper strategies: unlimited."
        elif paper["limit"] == 0:
            words = f"Paper strategies: not on {on}."
        elif paper["remaining"] == 0:
            words = (
                f"Paper strategies: {paper['used']} of {paper['limit']} running on {on}; none free, so a paper "
                "start is refused until one stops."
            )
        else:
            words = (
                f"Paper strategies: {paper['used']} of {paper['limit']} running on {on}; "
                f"{paper['remaining']} free."
            )
        out["paper"] = {**paper, "words": words}
    return out


#: agent-surface-quality (lane K1; report J §3 #1: 97 of the 134 orgs that call only the status and monitor reads have
#: nothing running, and 66% of status calls end the session): the status of an account with no paper strategy
#: running names a first step, as the empty strategy search does (Q-10943). The fact is the paper slots' own count
#: from the account read already made; no request is added, so a live strategy is neither read nor claimed.
FIRST_STEP_REASON = (
    "No paper strategy is running on this account. Keel's library lists tested strategies, and keel_library_fork "
    "copies one in, ready to backtest; keel_strategy_search lists this account's own strategies with each one's "
    "newest backtest."
)


def first_step_call(limits: Any) -> dict[str, Any] | None:
    """The library read as the next call of a status answer whose paper slots hold nothing (level 1 on, the paper
    tools served): ``{tool, args, reason}``. ``None`` with a paper strategy running, with no paper block served (so
    nothing is known), or where the library is not on this surface."""
    from ._handoff import answer_next_call

    paper = limits.get("paper") if isinstance(limits, dict) else None
    used = paper.get("used") if isinstance(paper, dict) else None
    if isinstance(used, bool) or used != 0:
        return None
    return answer_next_call("keel_library_list", {}, FIRST_STEP_REASON)


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    from keel.config import load_config
    from keel.hosting import is_hosted

    config = load_config()
    hosted = is_hosted()
    task = (args or {}).get("task")
    task = task.strip() if isinstance(task, str) and task.strip() else None
    body: dict[str, Any] = {"authenticated": bool(config.api_key)}
    if hosted:
        # On the hosted server `api_url` is the pod's IN-CLUSTER base
        # (`http://keel-api.<ns>.svc.cluster.local:8080`) — plumbing no user
        # can reach or act on (Q-1744). The user's address is the web app.
        body["app_url"] = ctx.app_url
    else:
        body["api_url"] = config.api_url
        # Q-2579: which credential this process acts as — `env KEEL_API_KEY`
        # (the stored login is not used) or `stored login` (None: signed out).
        from keel.config import credential_source_label

        body["credential_source"] = credential_source_label(config)
        # Which owner this process acts as, what chose it, and what its wallet can do. Local: nothing is signed.
        credential = credential_facts(config)
        if credential is not None:
            body["credential"] = credential
            if config.selected_owner == "wallet" and not (credential["wallet"] or {}).get(
                "signed_in"
            ):
                # Reading the account would sign with the wallet, and a status never signs.
                body["authenticated"] = False

    # Always read live env — CLI ctx has empty toolsets (CLI exposes
    # every command); MCP ctx mirrors env. Read env directly so both
    # paths return the truth.
    from . import all_tools
    from ._mcp_adapter import loaded_tool_names
    from ._status_view import WALLET_PLAN, capabilities_for
    from ._toolsets import load_toolsets, server_profile

    profile = server_profile()
    active = load_toolsets()
    loaded = loaded_tool_names({t.name: t for t in all_tools()})
    # ONE source for what this server can do (spec 02 §2.5): the tools the
    # ACTIVE profile loads. The listed profile ignores `KEEL_TOOLSETS`, so
    # deriving from it said "live trading allowed" on a connector serving no
    # live-write tool.
    capabilities = capabilities_for(loaded)
    body["profile"] = profile
    body["capabilities"] = capabilities
    body["tools_visible"] = loaded  # envelope-only (the model has tools/list)
    body["live_monitoring_allowed"] = capabilities["monitor"] != "none"
    body["live_trading_allowed"] = capabilities["monitor"] == "read-write"
    if profile == "full":
        # Full profile only (R-22): the routes as `{name, when, tools}`,
        # filtered to routes whose every tool is loaded — no method prose.
        body["toolsets_loaded"] = sorted(active)
        body["workflow_routes"] = route_facts(
            _workflow_routes(
                live_read_loaded="live-read" in active,
                live_write_loaded="live-write" in active,
                hosted=hosted,
            ),
            loaded,
        )

    # Best-effort live identity probe — handlers fail soft on auth.
    credential_scopes: list[str] = []
    if body["authenticated"]:
        try:
            from keel.auth import get_identity

            me = read_me(task) if task else get_identity()
            # /v1/me returns nested {principal: {id}, org: {id, name, plan}, credential_scopes: [...]}
            # — same shape `_login_summary` reads. Flat-key reads would
            # silently return None for every field (caught in the v0.4.x smoke).
            principal = me.get("principal") or {}
            org = me.get("org") or {}
            scopes = me.get("credential_scopes") or []
            credential_scopes = [s for s in scopes if isinstance(s, str)]
            body["identity"] = {
                "org_name": served_org_name(org.get("name")),  # 3C-38
                "plan": org.get("plan"),
                "tier": "live" if "runner.*" in scopes else "base",
            }
            if profile == "listed":
                # The listed result names the account, never its internal
                # ids (Q-2268): an email-free display name when the server
                # serves one, else nothing beyond the org name and plan.
                label = principal.get("display_name")
                if isinstance(label, str) and label.strip() and "@" not in label:
                    body["identity"]["display_name"] = label.strip()
            else:
                # The CLI and local server keep the ids for support.
                body["identity"] = {
                    "principal_id": principal.get("id"),
                    "org_id": org.get("id"),
                    **body["identity"],
                }

            # A plan grant (plan-grants spec 01 §7): only a paid org can hold
            # one. Paid is every rung of the plan ladder above the unpaid ones,
            # never a list of paid ids (spec 02 §C4.10: a Quant org got no grant).
            # Q-8382: read off /v1/me (Keel's own record of the grant), never
            # GET /v1/billing/subscription, whose billing.read a hosted
            # connection does not hold.
            if is_paid_plan(org.get("plan")):
                grant = _plan_grant(me)
                if grant:
                    body["identity"]["plan_grant"] = grant

            # Level 1 (L2-3, L2-4; round 3b item 32): the paper slots and the backtest allowance, each in one plain
            # sentence (`keel_plan_usage`'s own words), so a start known to be refused is not tried and "40 left"
            # is not read for a plan of 20 with a first-week grant. Off: today's answer.
            from ._toolsets import level1_on

            if level1_on():
                limits = plan_words(me)
                if limits:
                    body["limits"] = limits
                # Q-10634: where things stood, the read a return visit needs (level 1, the service listing find).
                from ._handoff import left_off_call

                left_off = left_off_call()
                if left_off is not None and _cli_names_commands():
                    # 3C-39: on the CLI the status names commands, never connector tools.
                    from ._research_commands import cli_call

                    command = cli_call("keel_find", {"question": "overview"})
                    left_off = (
                        {"command": command, "reason": left_off["reason"]} if command else None
                    )
                if left_off is not None:
                    body["left_off"] = left_off
                # agent-surface-quality (lane K1): an account with no paper strategy running gets a first step. A
                # server's answer only: its sentence names connector tools, which the CLI's status never does (3C-39).
                first = None if _cli_names_commands() else first_step_call(limits)
                if first is not None:
                    body["first_step"] = first

            if task:
                body["task"] = task_facts(me, task)

            # Anonymous claim-later state (spec 05 R4): anon quota +
            # expiry + claim instructions, numbers straight from the
            # server (plan_status.remaining — never invented locally).
            if org.get("plan") == "anon" or config.anon_org_id:
                plan_status = me.get("plan_status") or {}
                metadata = org.get("metadata") or {}
                anon_meta = metadata.get("anon") or {}
                body["anonymous"] = {
                    "active": True,
                    "org_expires_at": anon_meta.get("expires_at"),
                    "remaining": plan_status.get("remaining"),
                    "limits": plan_status.get("limits"),
                    "claim": (
                        "Run `keel auth login` to keep this work — the "
                        "workspace (all strategies and backtests) transfers "
                        "to your account automatically and stops expiring."
                    ),
                }
            # Spec 09 CL-8: a deferred claim awaiting the user's decision.
            if config.pending_claim and not config.pending_claim.get("declined"):
                from keel.anon import pending_claim_public

                # Projection only — the stored record carries the anon
                # refresh token, which never rides a tool result.
                body["pending_claim"] = pending_claim_public(config.pending_claim)
        except Exception as e:  # noqa: BLE001
            # Only suggest re-auth on an actual 401. Network blips, 5xx,
            # parse failures etc. should NOT contradict `authenticated:
            # true` with a misleading "session likely expired" hint —
            # users would re-login unnecessarily and the agent reads the
            # contradiction back as uncertainty.
            from keel.errors import AuthError

            if task and not isinstance(e, AuthError):
                raise  # the question was about the task: a failed answer is a failure, never a status without it
            body["identity_error"] = str(e)
            if isinstance(e, AuthError):
                body["authenticated"] = False

        # Best-effort entitlements probe — gives agents a window into
        # plan-limit usage BEFORE they run a batch of backtests. If a unit is
        # exhausted or close to it, the agent can warn the user and
        # surface the billing-upgrade URL proactively instead of waiting
        # for the next call to 403. Failure is soft — handlers must not
        # block status on an entitlements outage.
        try:
            from keel.client import KeelClient

            client = KeelClient()
            try:
                ent = client.get("/v1/entitlements")
            finally:
                client.close()

            balances = ent.get("balances") or [] if isinstance(ent, dict) else []
            # Surface the high-signal consumable units agents care about
            # most. keel-api EntitlementBalance fields: `granted` /
            # `spent` / `reserved` / `available` (NOT consumed/remaining
            # — those don't exist on the API response).
            #
            # Each entry is annotated with `consumed_by` — the surface(s)
            # that actually charge this unit, mirroring
            # `libs/platform_auth/actions.py:COSTED_ACTIONS`. Agents need
            # this to answer "will doing X burn my Y quota?" correctly —
            # e.g. `ai_messages` is exclusively spent by the Keel web app's
            # chat, NEVER by MCP/CLI/SDK tool calls. No host is named: a
            # staging answer named production's (3C-34).
            # The agent reads `consumed_by` inline instead of guessing
            # from unit names.
            CONSUMED_BY: dict[str, list[str]] = {
                "backtest_runs": [
                    "MCP tool calls (keel_backtest_run)",
                    "CLI (keel backtest run)",
                    "web app backtest UI",
                ],
                "backtest_compute_seconds": [
                    "MCP tool calls (keel_backtest_run)",
                    "CLI (keel backtest run)",
                    "web app backtest UI",
                ],
                "ai_messages": ["the Keel web app's chat ONLY"],
                # Spec 02 §2.5: the unit names its consumers without the
                # listed surface's banned verbs (the old strings named
                # `deploy`/`deploys`).
                "live_strategies_max": [
                    "local MCP server with the live tools loaded",
                    "CLI",
                    "web app live strategies",
                ],
                "eval_runs": ["agent evaluation runs (internal/admin)"],
            }
            UNIT_NOTES: dict[str, str] = {
                "ai_messages": (
                    "NOT consumed by MCP/CLI/SDK tool calls. Conversation "
                    "tokens used by an agent host driving Keel via MCP are "
                    "billed by that host's LLM provider, NOT by Keel."
                ),
            }
            pays_per_run = (body.get("identity") or {}).get("plan") == WALLET_PLAN
            summary: list[dict] = []
            for b in balances:
                unit = b.get("unit")
                if unit not in CONSUMED_BY:
                    continue
                granted = b.get("granted")
                if pays_per_run and not granted:
                    continue  # nothing is granted to a wallet: "0 of 0 left" would read as used up
                entry: dict = {
                    "unit": unit,
                    "granted": granted,
                    "spent": b.get("spent"),
                    "available": b.get("available"),
                    "consumed_by": CONSUMED_BY[unit],
                }
                # L2-50's check: a cap unit's count in use (its `available` is the cap itself), so its sentence
                # says what is left. Only where the server sends it.
                if isinstance(b.get("cap_current"), int) and not isinstance(
                    b.get("cap_current"), bool
                ):
                    entry["cap_current"] = b["cap_current"]
                # WHEN it refills, straight from the server (M0.2/M1.3).
                # "4 backtests left" is not actionable without it — the
                # agent cannot tell a six-day lockout from a six-hour one.
                # Projected explicitly and ONLY when the server sent it: a
                # keel-api that does not serve the period carries no reset,
                # and inventing one here would be the null-number sentence
                # Q-1590 shipped, one layer down.
                for key in ("period", "resets_at", "seconds_to_reset", "reserved"):
                    if b.get(key) is not None:
                        entry[key] = b[key]
                # The signup allowance, while the server reports one (plan
                # change spec 01 §C6: both pots wherever a limit shows),
                # projected to its allow-list like every agent surface.
                first_week = project_first_week(b.get("first_week"))
                if first_week:
                    entry["first_week"] = first_week
                # Mark unlimited explicitly so agents don't show
                # "2147483647 remaining" to the user.
                if granted == 2147483647:
                    entry["unlimited"] = True
                if unit in UNIT_NOTES:
                    entry["note"] = UNIT_NOTES[unit]
                summary.append(entry)
            # The caller's own units only — no plan destination (D-12: the
            # `upgrade_url` this carried was the billing tab, whose plan
            # buttons start Stripe Checkout; Q-2080).
            body["entitlements"] = {"summary": summary}
        except Exception as e:  # noqa: BLE001
            # Don't block status on this — surface the failure as a hint
            # so the agent knows entitlements aren't visible right now.
            body["entitlements_error"] = str(e)

    # 3C-39: a route names no tool this credential's scopes do not cover (an API key with no `account.read` was
    # routed to `keel_accounts_list`, which refused it). An empty or unread scope list filters nothing.
    if isinstance(body.get("workflow_routes"), list) and credential_scopes:
        body["workflow_routes"] = routes_within_scopes(body["workflow_routes"], credential_scopes)
    # 3C-39, level 1: on the CLI, the list is the commands and every route names commands.
    cli_words = _cli_names_commands()
    if cli_words:
        _as_cli_status(body)

    # ONE `next` string, the first condition that holds (spec 02 §2.5); a
    # unit exhausted is the quota line's to say, not a separate `next`.
    from ._status_view import build_status_view, status_next

    next_line = status_next(body, hosted=hosted, profile=profile)
    if next_line:
        body["next"] = next_line

    if task and "task" not in body:
        body["task"] = signed_out_task(config, task)
    # The strategies list — not `/settings`, which opens on the billing tab
    # (D-12 §4.4: no agent surface links a plan destination).
    hero_url = f"{ctx.app_url}/strategies"
    body["view"] = build_status_view(
        body, profile=profile, url=hero_url, cli=cli_words, first_line=task_line(body.get("task"))
    )
    return OutcomeResult(
        run_id=None,
        hero_url=hero_url,
        share_url=None,
        extra=body,
    )


#: The listed description, its capability clause formatted in: HEAD's
#: `CAPABILITY_PHRASE`, or the listed flag's amended clause in its twin
#: (paper-trading-v2 S06 §3.4.2, §3.4.5).
_LISTED_DESCRIPTION = (
    "Report who is signed in to Keel, on which plan and with how much quota left — "
    "plan usage per unit is `keel_plan_usage`, a failing connection "
    "`keel_connection_check`. It carries the account and plan, the remaining quota "
    "(backtest runs, compute seconds) with the reset instant, and what this "
    "connector can do: {phrase}."
)

STATUS = register(
    OutcomeTool(
        name="keel_account_status",
        required_action="audit.read",
        cli_path=("status",),
        toolset="always",
        # grounded-in: status.py _handler (workflow_routes first_session +
        # entitlements/quota probe + surface_hints); system/chat/tool_usage.md:31-39
        # ("Don't Falsely Claim a Tool is Missing" — orient to the surface
        # you actually have before reaching for a lower-level tool).
        description=(
            "Report who is signed in to Keel, on which plan and with how much quota left — "
            "plan usage per unit is `keel_plan_usage`, a failing connection "
            "`keel_connection_check`. It carries the account and plan, the remaining quota "
            "(backtest runs, compute seconds, live strategy slots) with the reset instant, "
            "and what this connector can do: the toolsets visible under `KEEL_TOOLSETS` "
            "and the MCP tools they load."
        ),
        # Listed-profile copy (Q-1744): the connector has no API URL a user
        # can act on and no `KEEL_TOOLSETS` a user can set, so the listed
        # string describes what the result carries HERE. The capability
        # clause is the status view's line-3 phrase, byte for byte (Q-1960):
        # a fact about this connector's tools, never a session permission —
        # "one read-only call" beside "live monitoring read-only" became
        # "the session is read-only for live trading" in a ChatGPT refusal.
        # The first sentence stays shared with `description` (R-4). No
        # "first of a session" (Q-2080, 2026-10-01): OpenAI's scan read it as
        # a trigger beyond the user's request; the instructions say when to
        # call it, the description says what it returns.
        # The CLI and the local server, level 1 on (ASQ-18): the hosted text's opening and its "Use this when". Two
        # things differ, each for a reason: it does not name `keel_find`, which a local caller may not be served
        # (Q-9642, tests/test_r3e_q9642_names.py), and its last clause is the local one (what this server can do is
        # the toolsets it loads, which may include live tools, so the hosted boundary clause would be false here).
        level1_description=(
            "Who is signed in to Keel, the plan, and the quota left (backtest runs, compute seconds) with its "
            "reset instant; usage per unit is `keel_plan_usage`, a failing connection `keel_connection_check`. "
            "Use this when the person asks about their account, plan or limits, or after a limit refused a call. "
            "The quota also counts live strategy slots. What this server can do: the toolsets visible under "
            "`KEEL_TOOLSETS` and the MCP tools they load."
        ),
        listed_description=_LISTED_DESCRIPTION.format(phrase=CAPABILITY_PHRASE),
        # The listed flag's twin (S06 §3.4.2): the amended clause (§3.4.5).
        listed_paper_description=_LISTED_DESCRIPTION.format(phrase=CAPABILITY_PHRASE_PAPER_LISTED),
        # Q-11050: the new definitions say the plan and quota once; the capability clause stays verbatim.
        listed_level1_description=(
            (
                "Report who is signed in to Keel, on which plan and with how much quota left — plan usage per unit "
                "is `keel_plan_usage`, a failing connection `keel_connection_check`. It carries the account and "
                "plan, the remaining quota (backtest runs, compute seconds) with the reset instant, and what this "
                "connector can do:",
                "Who is signed in to Keel, the plan, and the quota left (backtest runs, compute seconds) with its "
                "reset instant; usage per unit is `keel_plan_usage`, a failing connection `keel_connection_check`. "
                # agent-surface-quality (spec 01 §3, lane K1): when the read applies, and the read it is not.
                "Use this when the person asks about their account, plan or limits, or after a limit refused a "
                "call. Not for what the account holds (`keel_find`). "
                "What this connector can do:",
            ),
        ),
        input_schema={"type": "object", "properties": {"task": TASK_INPUT}, "required": []},
        annotations={
            "title": "Check Account and Plan",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        handler=_handler,
    )
)


#: The plan ladder's unpaid rungs (``platform_auth.config.TIER_LADDER`` starts ``anon``, ``free``); every other
#: plan an org holds is paid, whatever it is named, so a new tier (``quant``, plans v3) needs no SDK change.
UNPAID_PLANS: frozenset[str] = frozenset({"anon", "free"})


def is_paid_plan(plan: object) -> bool:
    """Whether an org's served plan id is a paid rung (anything on the ladder above ``free``)."""
    return isinstance(plan, str) and bool(plan) and plan not in UNPAID_PLANS


def _plan_grant(me: dict) -> dict | None:
    """The org's active plan grant as ``/v1/me`` serves it (``plan_grant``:
    Keel's own record, ``{kind, plan, ends_at, then_plan}``), or None.

    Q-8382: this was a second call, to ``GET /v1/billing/subscription``, made
    inside a catch-all. Its ``billing.read`` is outside a hosted connection's
    scopes, so on every host the refusal was swallowed and no grant was ever
    named. The identity read already made carries it now; nothing else is
    called."""
    from datetime import datetime, timezone

    grant = me.get("plan_grant")
    if not isinstance(grant, dict) or not grant.get("ends_at"):
        return None
    try:
        ends = datetime.fromtimestamp(int(grant["ends_at"]), tz=timezone.utc).date().isoformat()
    except (TypeError, ValueError, OverflowError):
        return None
    return {"kind": grant.get("kind"), "free_until": ends, "then_plan": grant.get("then_plan")}
