"""`keel_account_status` as a view tool (agent-surface-cleanup spec 02 §2.5).

One pure builder: the status body `status._handler` already assembles →
`capabilities` (derived from the tools the ACTIVE profile loads, never from
`KEEL_TOOLSETS`, which the listed profile ignores — the defect where the
listed status said "live trading allowed" while serving no live-write tool)
and the `view` whose markdown is the model's text block:

    **Keel** · signed in as {org_name} · {plan} plan
    [Identity check failed: {identity_error}]   (only when the probe failed)
    {quota_sentences} | [Quota could not be read: {entitlements_error}] Quota is per org and shared across the web app, the CLI and other chats.
    {line_3}
    View in Keel: {app_url}/strategies

Every sentence is a fact read from the body; a unit the server did not send
is omitted, never invented (Q-1590).
"""

from __future__ import annotations

import re
from typing import Any

from ._base import election_key


__all__ = [
    "CAPABILITY_PHRASE",
    "CAPABILITY_PHRASE_PAPER_LISTED",
    "WALLET_PLAN",
    "LIVE_WRITE_TOOLS",
    "build_status_view",
    "capabilities_for",
    "capability_line",
    "capability_phrase",
    "pays_per_run_line",
    "served_org_name",
    "status_next",
]

#: 3C-38: the name keel-api gives an org it provisions for a sign-up with no email: ``f"{name}'s Org"`` with
#: ``name = f"User ({clerk_user_id})"`` (``libs/platform_auth/provisioning.py``, ``services/keel-api/src/routers/
#: webhooks.py``, ``auth/providers/clerk.py``). It carries the auth provider's user id, which an agent relayed.
_PROVISIONED_ORG_NAME = re.compile(r"User \(user_[A-Za-z0-9]+\)'s Org")
#: What such an org is called in an answer.
DEFAULT_ORG_LABEL = "your account"


def served_org_name(name: Any) -> Any:
    """The org name an answer serves: a provisioned default (:data:`_PROVISIONED_ORG_NAME`) reads
    :data:`DEFAULT_ORG_LABEL`; a name the person chose, or none, is served as it is (3C-38)."""
    if isinstance(name, str) and _PROVISIONED_ORG_NAME.fullmatch(name.strip()):
        return DEFAULT_ORG_LABEL
    return name


#: Tools whose presence means live WRITES happen on this server.
LIVE_WRITE_TOOLS = frozenset({"keel_live_deploy", "keel_live_control", "keel_live_update"})

KIND_STATUS = "status"
#: The plan id of every organization a wallet owns: no allowance, each run is paid for.
WALLET_PLAN = "wallet"

_UNLIMITED = 2147483647

#: Line 3, keyed by `(profile, monitor, live_actions)` — every reachable text
#: (spec 02 §2.5's table). A combination outside the table has no line.
#:
#: Each text states what THIS server's tools do, never a permission level
#: (Q-1960): "live monitoring read-only; live actions in the Keel web app"
#: reached a ChatGPT user as "the connected Keel session is read-only for
#: live trading". The listed/read-only row's phrase is `CAPABILITY_PHRASE`,
#: which the listed `keel_account_status` description and the `surface-listed`
#: instructions body quote byte for byte (agent-surface-cleanup fix-wave
#: resolution #10; pinned by test_policy_scan's permission guard).
#:
#: Aligned with the listed instructions' no-trading boundary (04 §5.3, D-12):
#: "no order or start/stop tools — those are in the Keel web app" implied
#: ordering was one step away. It now states the same boundary the
#: instructions do — the connector cannot place orders, move funds or
#: connect wallets, and running strategies are managed in the web app.
CAPABILITY_PHRASE = (
    "research and backtests; it cannot place orders, move funds or connect wallets; "
    "strategies that are running are managed in the Keel web app"
)
#: The same clause with the listed flag on (paper-trading-v2 S06 §3.4.5,
#: agreed wording PT2-2, amended by S10 §6 / PT2-90): the instructions' amended
#: boundary sentence in the
#: status view's register. Served on the listed profile only while
#: `listed_paper_enabled()` is true (`capability_phrase()`).
CAPABILITY_PHRASE_PAPER_LISTED = (
    "research, backtests and paper-trading runs; it cannot place real orders, move "
    "funds or connect wallets; paper-trading runs are simulated, and they can be "
    "started, paused, updated and stopped here; real-capital strategies are managed in "
    "the Keel web app"
)
_NOT_LOADED_PHRASE = (
    "research and backtests; live status is not loaded; it cannot place orders, move "
    "funds or connect wallets; strategies that are running are managed in the Keel web app"
)


def capability_phrase() -> str:
    """The listed capability clause: :data:`CAPABILITY_PHRASE`, or with the
    listed flag on :data:`CAPABILITY_PHRASE_PAPER_LISTED` (S06 §3.4.2).
    Read at call time."""
    from ._toolsets import is_listed_profile, listed_paper_enabled

    if is_listed_profile() and listed_paper_enabled():
        return CAPABILITY_PHRASE_PAPER_LISTED
    return CAPABILITY_PHRASE


def _line_3() -> dict[tuple[str, str, str], str]:
    """Line 3 by (profile, monitor, live actions), built at call time so the
    listed row follows the listed flag (S06 §3.4.2); every other row, and the
    listed row with the flag off, is the import-time table it replaced."""
    return {
        ("listed", "read-only", "web app"): f"This connector: {capability_phrase()}.",
        ("listed", "none", "web app"): f"This connector: {_NOT_LOADED_PHRASE}.",
        ("full", "none", "web app"): f"This server: {_NOT_LOADED_PHRASE}.",
        ("full", "read-only", "web app"): f"This server: {CAPABILITY_PHRASE}.",
        ("full", "read-write", "here"): (
            "This server: research, backtests, live status, and live tools that start, "
            "stop and update strategies with explicit consent."
        ),
    }


#: Line 3 of the CLI's status with level 1 on (3C-39): the CLI serves every command (`keel --help` lists them);
#: the live ones act only as `keel live deploy` states (a confirmation, a live scope, arming on this machine).
CLI_CAPABILITY_LINE = (
    "This CLI: research, backtests, paper runs and live status; its live commands start, stop and update "
    "strategies only with explicit confirmation, a live scope and this machine armed (keel arm)."
)


def capabilities_for(loaded: Any) -> dict[str, Any]:
    """`capabilities` from the loaded tool names — ONE source (spec 02 §2.5)."""
    names = set(loaded or [])
    live_write = bool(names & LIVE_WRITE_TOOLS)
    if "keel_live_monitor" not in names:
        monitor = "none"
    else:
        monitor = "read-write" if live_write else "read-only"
    return {
        "research": "keel_components_search" in names,
        "backtest": "keel_backtest_run" in names,
        "monitor": monitor,
        "live_actions": "here" if "keel_live_deploy" in names else "web app",
    }


def capability_line(profile: str, capabilities: dict[str, Any]) -> str | None:
    key = (profile, str(capabilities.get("monitor")), str(capabilities.get("live_actions")))
    return _line_3().get(key)


def _unit_block(entry: dict) -> dict[str, Any] | None:
    """`entitlements.summary[]` → a quota block `render_quota_sentence` reads."""
    if not isinstance(entry, dict):
        return None
    limit, remaining = entry.get("granted"), entry.get("available")
    if entry.get("unlimited") or limit == _UNLIMITED:
        return {"unit": entry.get("unit"), "unlimited": True}
    if not isinstance(limit, int) or not isinstance(remaining, int):
        return None
    block: dict[str, Any] = {
        "unit": entry.get("unit"),
        "limit": limit,
        "used": entry.get("spent"),
        "remaining": remaining,
    }
    current = entry.get("cap_current")
    if isinstance(current, int) and not isinstance(current, bool):
        # L2-50's check: a cap unit's `available` is the cap itself (platform_auth.entitlements' cap branch), so
        # what is left is the cap less what runs, as keel_plan_usage reads it (`plan_status._cap_block`). It read
        # "1 of 1 live strategies max left" with the one live strategy running.
        block["used"] = current
        block["remaining"] = max(0, limit - current)
    for key in ("period", "resets_at", "seconds_to_reset", "reserved", "first_week"):
        if entry.get(key) is not None:
            block[key] = entry[key]
    return block


def _fraction(block: dict) -> str:
    from keel.errors import _label_for_unit, first_week_bonus, render_first_week_clause

    label = block.get("label") or _label_for_unit(str(block.get("unit") or ""))
    text = f"{block['remaining']:,} of {block['limit']:,} {label}"
    bonus = first_week_bonus(block) if block.get("unit") == "backtest_runs" else None
    if bonus is not None:
        # The v3 rows' first-week words (PLANS-REVIEW R16): the period's own allowance beside the bonus.
        text += f" ({block['limit'] - bonus:,} plus your first-week {bonus:,})"
    else:
        clause = render_first_week_clause(
            block
        )  # a bonus that runs past the reset keeps the pre-v3 clause
        if clause:
            text += f" {clause}"
    reserved = block.get("reserved")
    if isinstance(reserved, int) and not isinstance(reserved, bool) and reserved > 0:
        text += f" ({reserved:,} reserved by runs in flight)"
    return text


def first_week_end_sentence(block: Any) -> str | None:
    """``The first-week 20 end on Dec 24, leaving 20 until the reset.``: when the first-week backtests inside a count
    end, said after that count (Q-10612). The v3 words "(20 plus your first-week 20); resets to 20 on Jan 16" name
    the reset but not the earlier date the first-week part ends, so "40 until Jan 16" was read where it is 40 until
    Dec 24, then 20.

    ``None`` unless the block counts backtests with a first-week bonus inside it that ends by the reset
    (``errors.first_week_bonus``: a bonus that runs past the reset keeps the pre-v3 clause, which names its date),
    some of that bonus is left (a spent first week ends without changing the count), and ``ends_at`` parses.
    ``leaving N until the reset`` only from the served ``then_remaining``; a fact, never an urgency word."""
    from keel.errors import first_week_bonus, format_reset_date, quota_reset_instant

    if not isinstance(block, dict) or block.get("unit") != "backtest_runs":
        return None
    granted = first_week_bonus(block)
    first_week = block.get("first_week")
    if granted is None or not isinstance(first_week, dict):
        return None
    left = first_week.get("remaining")
    if not isinstance(left, int) or isinstance(left, bool) or left <= 0:
        return None
    ends = quota_reset_instant(first_week.get("ends_at"))
    if ends is None:
        return None
    sentence = f"The first-week {granted:,} end on {format_reset_date(ends)}"
    then = first_week.get("then_remaining")
    if isinstance(then, int) and not isinstance(then, bool) and then >= 0:
        sentence += f", leaving {then:,} until the reset"
    return sentence + "."


def quota_sentences(summary: Any) -> str | None:
    """Line 2's sentences: one per finite unit the server sent; units that
    share a period and a reset instant are joined into one sentence.

    While the server reports a first-week allowance on the backtest-runs
    unit, the fraction says the period's allowance beside it ("(20 plus your
    first-week 20)", the v3 rows' words that ``keel_plan_usage`` and the run
    notice use; a bonus that runs past the reset keeps the pre-v3 clause,
    ``errors.render_first_week_clause``). A silent unit (compute) is not
    listed.
    """
    from keel.errors import (
        _label_for_unit,
        format_reset_instant,
        quota_period_phrase,
        quota_reset_instant,
    )
    from keel.limit_copy import TIER_NO_NEAR_UNITS

    # A silent unit (compute, PLANS-REVIEW R7) is never a count; its refusal names it when it is spent.
    blocks = [
        b
        for b in (_unit_block(e) for e in summary or [])
        if b is not None and str(b.get("unit") or "") not in TIER_NO_NEAR_UNITS
    ]
    if not blocks:
        return None
    sentences: list[str] = []
    groups: dict[tuple[Any, Any], list[dict]] = {}
    order: list[tuple[Any, Any]] = []
    for block in blocks:
        if block.get("unlimited"):
            label = _label_for_unit(str(block.get("unit") or ""))
            sentences.append(f"Unlimited {label}.")
            continue
        key = (block.get("period"), quota_reset_instant(block))
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(block)
    for key in order:
        group = groups[key]
        head = " and ".join(_fraction(b) for b in group)
        when = key[1]
        reset = f"; they reset {format_reset_instant(when)}" if when else ""
        sentences.append(f"{head} left{quota_period_phrase(group[0])}{reset}.")
        sentences += [t for t in (first_week_end_sentence(b) for b in group) if t]
    return " ".join(sentences) if sentences else None


def pays_per_run_line(body: dict) -> str | None:
    """Line 2 for a wallet's workspace, which has no plan allowance: it pays for each run, up to this machine's own
    limit for one call. ``None`` for every other plan, and on a listed connector, where what pays is not said."""
    from ._orders import off_listed

    identity = body.get("identity")
    if not isinstance(identity, dict) or identity.get("plan") != WALLET_PLAN or not off_listed():
        return None
    line = "This wallet pays for each run; it has no plan allowance."
    credential = body.get("credential")
    limit = credential.get("x402_max_usd") if isinstance(credential, dict) else None
    if limit:
        line += f" One call may cost at most ${limit} (KEEL_X402_MAX_USD)."
    return line


def status_next(body: dict, *, hosted: bool, profile: str) -> str | None:
    """The ONE `next` string (spec 02 §2.5) — the first condition that holds."""
    if body.get("authenticated") is False:
        if hosted or profile == "listed":
            return (
                "Not signed in — the connector's own sign-in (reconnect it in the "
                "client) starts a session."
            )
        credential = body.get("credential")
        if isinstance(credential, dict):
            from keel.browser_login import browser_can_open

            from ._task_status import sign_in_step, sign_in_words

            if credential.get("choice_required"):
                return str(credential.get("choose"))
            step = sign_in_step(credential, browser=browser_can_open())
            if step != "keel auth login":
                return f"Not signed in — sign in with {sign_in_words(step)}."
        return (
            "Not signed in — keel_auth_login opens the browser sign-in "
            "(keel auth login from a terminal)."
        )
    claim = body.get("pending_claim")
    if isinstance(claim, dict) and not claim.get("declined"):
        return (
            "A deferred claim is waiting: keel_auth_login(attach_anonymous_work=true|false) "
            "resolves it."
        )
    anonymous = body.get("anonymous")
    if isinstance(anonymous, dict) and anonymous.get("active"):
        expires = anonymous.get("org_expires_at") or "soon"
        return (
            f"This is an anonymous workspace, expiring {expires}; keel_auth_login keeps "
            "its strategies and backtests."
        )
    return None


def _header(body: dict) -> str:
    anonymous = body.get("anonymous")
    if isinstance(anonymous, dict) and anonymous.get("active"):
        expires = anonymous.get("org_expires_at")
        return "**Keel** · anonymous workspace" + (f" · expires {expires}" if expires else "")
    if body.get("authenticated") is False:
        return "**Keel** · not signed in"
    identity = body.get("identity") if isinstance(body.get("identity"), dict) else {}
    bits = ["**Keel**"]
    if identity.get("org_name"):
        bits.append(f"signed in as {identity['org_name']}")
    elif body.get("authenticated"):
        bits.append("signed in")
    if identity.get("plan") and identity["plan"] != WALLET_PLAN:
        plan = f"{identity['plan']} plan"
        grant = identity.get("plan_grant")
        if isinstance(grant, dict) and grant.get("free_until"):
            plan += f" (granted, free until {grant['free_until']}, then {grant.get('then_plan') or 'free'})"
        bits.append(plan)
    return " · ".join(bits)


def _anon_quota(anonymous: dict) -> str | None:
    """Line 2 for an anonymous org — the same sentence renderer over the
    server's own `remaining` / `limits` (never numbers invented locally)."""
    remaining, limits = anonymous.get("remaining"), anonymous.get("limits")
    if not isinstance(remaining, dict) or not isinstance(limits, dict):
        return None
    summary = [
        {"unit": unit, "granted": limits.get(unit), "available": left}
        for unit, left in remaining.items()
        if isinstance(limits.get(unit), int) and isinstance(left, int)
    ]
    return quota_sentences(summary)


def build_status_view(
    body: dict,
    *,
    profile: str,
    url: str | None,
    cli: bool = False,
    first_line: str | None = None,
) -> dict[str, Any]:
    """The status `view`: `{kind, size, markdown, object, at, seq}`. ``cli`` (3C-39, level 1 on the CLI): line 3
    is :data:`CLI_CAPABILITY_LINE`, what the CLI does, never a server's line. ``first_line`` answers the task asked
    about, under the header."""
    from ._task_status import credential_line

    lines = [_header(body)]
    if first_line:
        lines.append(first_line)
    credential = body.get("credential")
    # An account signed in by browser or key, with no wallet beside it, is what the header already says.
    if isinstance(credential, dict) and (
        credential.get("wallet") or credential.get("choice_required")
    ):
        acting = credential_line(credential)
        if acting:
            lines.append(acting)
    # claude.ai reads ONLY the text block, so a failed probe is a line, not
    # just a `structuredContent` field: without it a network blip read as a
    # signed-in session with no org and no quota (review 2, lane A).
    identity_error = body.get("identity_error")
    if isinstance(identity_error, str) and identity_error.strip():
        lines.append(f"Identity check failed: {identity_error.strip()}")
    anonymous = body.get("anonymous")
    if isinstance(anonymous, dict) and anonymous.get("active"):
        quota = _anon_quota(anonymous)
    else:
        entitlements = body.get("entitlements")
        summary = entitlements.get("summary") if isinstance(entitlements, dict) else None
        quota = quota_sentences(summary)
    pays = pays_per_run_line(body)
    if pays:
        lines.append(pays)
    if quota:
        lines.append(
            f"{quota} Quota is per org and shared across the web app, the CLI and other chats."
        )
    else:
        entitlements_error = body.get("entitlements_error")
        if isinstance(entitlements_error, str) and entitlements_error.strip():
            lines.append(f"Quota could not be read: {entitlements_error.strip()}")
    line_3 = (
        CLI_CAPABILITY_LINE if cli else capability_line(profile, body.get("capabilities") or {})
    )
    if line_3:
        lines.append(line_3)
    # QD-102 step 2: on Claude only, Keel's plans page (`keel.plans_link`); every other client: no line.
    from keel.plans_link import plan_read_line

    plans = plan_read_line("keel_account_status")
    if plans:
        lines.append(plans)
    if url:
        lines.append(f"View in Keel: {url}")
    view: dict[str, Any] = {"kind": KIND_STATUS, "size": "receipt"}
    identity = body.get("identity") if isinstance(body.get("identity"), dict) else {}
    # The card is about the caller's account. The listed result carries no
    # org id (Q-2268), so its election object is the constant — every status
    # card in one session is about the same account and supersedes the last.
    view.update(election_key(identity.get("org_id") or "account"))
    view["markdown"] = "\n".join(lines) + "\n"
    return view
