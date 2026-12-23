"""The handoff envelope — spec 03 R1 (agent-first-build M3.1).

ONE shared response structure returned by ANY outcome tool that hits a
human-required wall (plan/quota limit, live consent scope, account
linking). Agents parse a single shape across every wall instead of
tool-specific error prose:

    {
      blocked_action:  what the agent tried ("backtest_run", "live_deploy", ...)
      reason:          why a human is required (one sentence)
      required_actor:  "human"                     (always — the wall's contract)
      action_url:      where the human acts (handoff deep link, strategy
                       overview — always an owned URL). ABSENT on anonymous
                       walls and on plan-limit walls (D-12: no plan
                       destination on any agent surface)
      limit_details:   exact numbers FROM THE API (never invented) — quota
                       walls only
      cost:            exact numbers FROM THE API (never invented) — e.g.
                       the server-computed sizing suggestion — when relevant
      talking_points:  honest lines the agent can relay verbatim. Walls that
                       ask the human to act include the do-nothing
                       alternative; a plan-limit wall states its facts and
                       stops (D-12); never "earn X%"; drawdown named
                       whenever performance numbers appear.
      resume:          how the agent resumes after the human acts:
                       {token} (pollable deploy-intent token) and/or
                       {verify_call: {tool, args, reason}}
    }

These keys ride TOP-LEVEL on the standard spec §13.5 error envelope
(``code=handoff_required`` plus message/what_was_expected/example/
suggested_next_action), so existing envelope consumers keep working and
handoff-aware agents get the R1 fields without unwrapping.

Precedents this follows: ``HostedAuthError`` (keel/hosting.py, M1.1) and
``workspace.build_conflict_envelope`` (spec 08 R4) — a KeelError subclass
carrying structured context, raised by handlers, serialized identically
by the CLI and MCP adapters.

Adopters (M3.1): ``keel_backtest_run`` (quota), ``keel_strategy_compose``
(plan caps), ``keel_live_deploy`` (live scope / unlinked account / preview
handoff_url), ``keel_live_control`` (scope). ``keel_plan_usage`` adopts
in M4.2. The LISTED directory profile never emits deploy-intent links —
``mint_deploy_intent`` is profile-gated (research/08 policy boundary;
``keel_app_link`` is the listed bridge).
"""

from __future__ import annotations

import re
from typing import Any

from keel.errors import (
    FORBIDDEN_UPSELL_RE,
    PLAN_FLOOR_CODES,
    EntitlementError,
    KeelError,
    assert_plan_copy,
    floor_change_line,
    floor_headline,
    floor_info,
    floor_wall_lines,
    more_plan_names,
    own_plan_name,
    plan_limit_detail,
    quota_allowance_note,
    quota_headline,
    quota_is_concurrent_cap,
    quota_reset_text,
    quota_suggestion,
    quota_wall_lines,
)

from ._base import ToolContext
from ._toolsets import is_listed_profile


__all__ = [
    "HandoffRequired",
    "anon_signin_handoff",
    "card_limit_view",
    "deploy_web_handoff",
    "live_scope_handoff",
    "maybe_floor_handoff",
    "maybe_quota_handoff",
    "mint_deploy_intent",
    "unlinked_account_handoff",
    "update_web_handoff",
    "validate_talking_points",
]


# Honesty guard (research/08 + agent-first-keel honesty rules): talking
# points must never promise returns. Word-boundary so "earned fees ledger"
# style identifiers elsewhere aren't affected — this scans only the
# talking_points strings passed to HandoffRequired.
_FORBIDDEN_TALKING_POINT_RE = re.compile(r"\bearns?\b|\bguaranteed?\b", re.IGNORECASE)
_DO_NOTHING_RE = re.compile(r"\bdo(ing)?\s+nothing\b", re.IGNORECASE)

# RESTRAINT guard (mcp-conversion D-11, founder ruling 2026-09-19; widened by
# D-12, 2026-09-28): runtime copy states facts and stops. The regex lives in
# `keel.errors` (FORBIDDEN_UPSELL_RE) because the 403 translation below this
# module renders wall text too; this name is kept for every existing reader.
# Families, each of which HAS shipped here: a price or billing cadence, a
# capacity promise or pitch verb ("upgrade", "unlock"), a transactional
# pointer (checkout/Stripe), urgency — and, since D-12, the other plans and
# every plan destination ("higher plans", "plan tier", "builder fee", "see
# plans", the billing tab, /pricing). The D-11 revision's "Higher plans
# include more backtests: Starter 500 a week, Trader unlimited." is exactly
# what OpenAI rejected (Q-2080) and now fails this scan.
#
# Plan NAMES are not this regex's business (D-14): the caller's own plan and
# the plans that include more reach copy only through `keel.errors`'
# renderer, from served data; plan-limit copy is also held to
# `keel.errors.assert_plan_copy` (pitch words).
_FORBIDDEN_UPSELL_RE = FORBIDDEN_UPSELL_RE


def validate_talking_points(
    talking_points: list[str], *, require_do_nothing: bool = True
) -> list[str]:
    """Structural honesty + restraint validation for `talking_points`.

    ONE validator for every surface that emits talking points — the
    handoff envelope below and `keel_plan_usage`'s facts output (spec 04
    R2) both go through here, so the rules can never fork:

    * non-empty strings;
    * the do-nothing alternative named — on a wall that asks the human to
      ACT (deploy, link, consent, sign in). A neutral plan-limit wall and
      `keel_plan_usage` propose no action, so they state their facts and
      stop (D-12: the "doing nothing is also fine" line is removed there)
      and pass ``require_do_nothing=False``;
    * no return-promising language (spec 03 R1 honesty half);
    * no price, capacity promise, transactional pointer, other plan or
      plan destination (D-11 restraint half, widened by D-12).

    Returns the list; raises ``ValueError`` otherwise (validators behave
    one exact way — repo lesson)."""
    if (
        not isinstance(talking_points, list)
        or not talking_points
        or not all(isinstance(tp, str) and tp.strip() for tp in talking_points)
    ):
        raise ValueError("talking_points must be a non-empty list of non-empty strings")
    if require_do_nothing and not any(_DO_NOTHING_RE.search(tp) for tp in talking_points):
        raise ValueError(
            "talking_points must include the do-nothing alternative (spec 03 R1 honesty rule)"
        )
    for tp in talking_points:
        if _FORBIDDEN_TALKING_POINT_RE.search(tp):
            raise ValueError(f"talking point uses forbidden return-promising language: {tp!r}")
        hit = _FORBIDDEN_UPSELL_RE.search(tp)
        if hit:
            raise ValueError(
                f"talking point uses forbidden upsell language {hit.group(0)!r} "
                f"(mcp-conversion D-11: state facts and stop): {tp!r}"
            )
    return list(talking_points)


class HandoffRequired(KeelError):
    """A tool hit a wall only a human can clear (spec 03 R1).

    Constructor validates the envelope invariants structurally — a
    handoff without a do-nothing talking point, or with return-promising
    language, is a programming error and raises immediately (repo lesson:
    validators behave one exact way; no silent fallback).
    """

    error_code = "handoff_required"
    exit_code = 6

    def __init__(
        self,
        message: str,
        *,
        blocked_action: str,
        reason: str,
        action_url: str | None,
        talking_points: list[str],
        resume: dict[str, Any],
        limit_details: dict[str, Any] | None = None,
        cost: dict[str, Any] | None = None,
        limit_view: dict[str, Any] | None = None,
        suggestion: str | None = None,
        docs_url: str | None = None,
        input: dict | None = None,
        require_do_nothing: bool = True,
        go_live: dict[str, Any] | None = None,
    ) -> None:
        if not blocked_action or not isinstance(blocked_action, str):
            raise ValueError("HandoffRequired requires a non-empty blocked_action")
        if not reason or not isinstance(reason, str):
            raise ValueError("HandoffRequired requires a non-empty reason")
        # `None` is legal on two walls: anonymous ones (spec 09 CL-1 — the
        # action is `keel_auth_login`) and plan-limit ones (D-12 — agent
        # surfaces carry no plan destination). An EMPTY STRING is still a
        # programming error; every live/account wall passes a real URL.
        if action_url is not None and (not action_url or not isinstance(action_url, str)):
            raise ValueError("HandoffRequired action_url must be a non-empty string or None")
        try:
            validate_talking_points(talking_points, require_do_nothing=require_do_nothing)
        except ValueError as e:
            raise ValueError(f"HandoffRequired {e}") from None
        if not isinstance(resume, dict) or not (resume.get("token") or resume.get("verify_call")):
            raise ValueError("HandoffRequired resume must carry a `token` and/or a `verify_call`")

        super().__init__(message, suggestion=suggestion, docs_url=docs_url, input=input)
        self.blocked_action = blocked_action
        self.reason = reason
        self.action_url = action_url
        self.talking_points = list(talking_points)
        self.resume = dict(resume)
        self.limit_details = dict(limit_details) if limit_details is not None else None
        self.cost = dict(cost) if cost is not None else None
        self.limit_view = dict(limit_view) if limit_view is not None else None
        # Level 1 only (RW-46): what going live would deploy and what proves it (`go_live_basis`). None: no key.
        self.go_live = dict(go_live) if go_live is not None else None

    def envelope_fields(self) -> dict:
        # The handoff's fields ride beside the §13.5 ones; the refusal shape
        # (`KeelError.to_envelope`, level 1 on) is built over all of them.
        envelope = super().envelope_fields()
        envelope["blocked_action"] = self.blocked_action
        envelope["reason"] = self.reason
        envelope["required_actor"] = "human"
        if self.action_url is not None:
            envelope["action_url"] = self.action_url
        if self.limit_details is not None:
            envelope["limit_details"] = self.limit_details
        if self.cost is not None:
            envelope["cost"] = self.cost
        if self.limit_view is not None:
            envelope["limit_view"] = self.limit_view
        if self.go_live is not None:
            envelope["go_live"] = self.go_live
        envelope["talking_points"] = list(self.talking_points)
        envelope["resume"] = dict(self.resume)
        return envelope


# ─── Anonymous walls (spec 09 CL-1/CL-2) ────────────────────────────────


ANON_SIGNIN_TALKING_POINT = (
    "Sign in with `keel auth login` — your strategies and backtests come with you automatically."
)


def _is_anon_session() -> bool:
    """True when the local session runs on an anonymous grant.

    Hosted mode is never anonymous (OAuth-gated); any config-read failure
    reads as not-anon so walls degrade to their normal shape rather than
    blocking on claim-flow state.
    """
    from keel.hosting import is_hosted

    if is_hosted():
        return False
    try:
        from keel.anon import is_anon

        return is_anon()
    except Exception:  # noqa: BLE001 — never let claim-state reads break a wall
        return False


def anon_signin_handoff(
    *,
    blocked_action: str,
    reason: str,
    context_point: str,
    retry_call: dict[str, Any],
    limit_details: dict[str, Any] | None = None,
) -> HandoffRequired:
    """The ONE anonymous wall shape (spec 09 CL-1): claim-before-handoff.

    While anonymous, every human-required wall resolves to signing in —
    no deploy links, no billing links, no app URLs that reference
    anon-org resources (CL-2: the future account will not own them, so
    any such URL is a post-signup dead-end). `action_url` is omitted; the
    resume is `keel_auth_login`, after which the claim runs automatically
    and the original call is retried under the signed-in account (where
    the NORMAL wall, with its real URLs, takes over if still applicable).
    """
    talking_points = [
        context_point,
        ANON_SIGNIN_TALKING_POINT,
        (
            "Doing nothing is also fine — the anonymous workspace keeps "
            "working until it expires, and nothing deploys or changes "
            "without your explicit approval."
        ),
    ]
    wall = HandoffRequired(
        reason,
        blocked_action=blocked_action,
        reason=reason,
        action_url=None,
        talking_points=talking_points,
        resume={
            "verify_call": {
                "tool": "keel_auth_login",
                "args": {},
                "reason": (
                    "Opens the browser sign-in; the anonymous workspace is "
                    "claimed into the account automatically. Then retry "
                    f"`{retry_call.get('tool', blocked_action)}` — it runs "
                    "under the signed-in account."
                ),
                "then_retry": retry_call,
            }
        },
        limit_details=limit_details,
        suggestion=(
            "This call needs a signed-in account (`keel_auth_login`); anonymous "
            "work transfers automatically at sign-in, and the blocked call then runs."
        ),
    )
    # The refusal shape's cause (lane D2): signing in is the session's step,
    # whatever wall sent the caller here.
    wall.cause = "auth_required"
    return wall


# ─── Deploy-intent minting (spec 03 R2 client half) ─────────────────────


def mint_deploy_intent(ctx: ToolContext, strategy_id: str) -> dict[str, Any] | None:
    """Mint a signed deploy-intent via ``POST /v1/deployments/deploy-intents``.

    Returns the mint response dict (``handoff_url``, ``intent_token``,
    ``expires_at``, ``suggested_config``, ...) or ``None`` when a link
    cannot/must not be issued:

    * LISTED profile → ALWAYS ``None`` (policy: the directory-listed
      surface never emits deploy-intent links; ``keel_app_link`` is
      its only app bridge — research/08).
    * Endpoint unavailable / caller lacks the scope / any API error →
      ``None``. This is a legitimate best-effort fallback chain, not a
      silent behavior fork: both outcomes are correct destinations —
      callers fall back to an owned app URL and the envelope still
      validates. Sizing inside ``suggested_config`` is server-computed
      (level 1: the app's suggested minimum for the version going live;
      off: the drawdown rule); this client never sends sizing (the
      endpoint rejects any extra field with a 422).
    """
    if is_listed_profile():
        return None
    if _is_anon_session():
        # Spec 09 CL-2 belt: no deploy-intent links while anonymous — the
        # anon branch in every wall builder returns before minting, and
        # this guard keeps any future caller from re-opening the dead-end.
        return None
    body: dict[str, Any] = {"strategy_id": strategy_id}
    from . import _toolsets

    if _toolsets.level1_on("go_live_minimum"):
        # Level 1 (D-03): ask for the size's block: the version going live, the backtest it rests on, or why there
        # is no size. Its presence in `suggested_config` is the echo; off, the request is today's, byte for byte.
        body["include"] = ["sizing_with_minimum"]
    try:
        resp = ctx.get_client().post("/v1/deployments/deploy-intents", json=body)
    except Exception:  # noqa: BLE001 — best-effort deep link; owned-URL fallback is equivalent
        return None
    if not isinstance(resp, dict) or not resp.get("handoff_url"):
        return None
    return resp


def _intent_cost(intent: dict[str, Any] | None) -> dict[str, Any] | None:
    """Exact server-computed sizing numbers for the envelope's ``cost``.

    Straight from the mint response — never invented. ``None`` when the
    server served no size and no level 1 block (today: no drawdown-bearing
    backtest yet). With the block (level 1, D-03) ``cost`` is served even
    with no size, so its words can say why there is none (the version
    going live has no backtest).
    """
    if not intent:
        return None
    suggested = intent.get("suggested_config")
    if not isinstance(suggested, dict):
        return None
    block = suggested.get("sizing_with_minimum")
    if suggested.get("sizing_usd") is None and not isinstance(block, dict):
        return None
    cost = {
        "suggested_sizing_usd": suggested.get("sizing_usd"),
        "sizing_basis": suggested.get("sizing_basis"),
    }
    if isinstance(block, dict):
        # Level 1 (D-03): served only when the mint was asked for it; absent, `cost` is today's. The size in
        # words rides here, as `keel_live_deploy`'s preview carries it in `deploy_intent.sizing_words`: a talking
        # point may not name a dollar figure (`validate_talking_points` refuses "$5…" as a price).
        from ._paper_book import go_live_sizing_words

        cost["sizing_with_minimum"] = block
        words = go_live_sizing_words(suggested)
        if words:
            cost["sizing_words"] = words
    return cost


# ─── Level 1: next calls on answers, and what going live would deploy ─────


def answer_next_call(tool: str, args: dict[str, Any], reason: str) -> dict[str, Any] | None:
    """The next call an answer carries with level 1 on (RW-52, round 3b item 22): ``{tool, args, reason}``, the shape
    of a refusal's ``next_call`` (``keel.errors.refusal_shape``). ``None`` while level 1 is off (no key: today's
    answer) or for a tool this surface does not list for this caller (never a call the caller cannot make). A
    ``None`` argument is one the call cannot fill: it is named in ``fill``, as a refusal's is."""
    from keel.errors import tool_on_surface

    from ._toolsets import level1_on

    if not level1_on() or not tool_on_surface(tool):
        return None
    call: dict[str, Any] = {"tool": tool, "args": {k: v for k, v in args.items() if v is not None}}
    unfilled = sorted(k for k, v in args.items() if v is None)
    if unfilled:
        call["fill"] = unfilled
    call["reason"] = reason
    return call


#: Q-10634 (level 4 baseline: a fresh session took 4 to 6 calls to find where things stood, and none read day 1's
#: reason): what the account's overview answers, said on the answers a return visit opens with.
LEFT_OFF_REASON = (
    "Where things stood when the account was last used: its running books, newest results and runs, and the "
    "records kept about them, each with its words."
)


def left_off_call() -> dict[str, Any] | None:
    """Q-10634: ``keel_find(question="overview")`` as the next call an answer a return visit opens with carries
    (account status, the all-books monitor, the strategy search). Level 1 on and the service listing ``find`` and
    ``overview`` only (the question refuses otherwise); ``None`` off, so the answer is today's."""
    from ._toolsets import level1_on

    if not (level1_on("find") and level1_on("overview")):
        return None
    return answer_next_call("keel_find", {"question": "overview"}, LEFT_OFF_REASON)


def paper_slots(ctx: ToolContext) -> dict[str, Any] | None:
    """The paper slots used, the limit and what is left (``plan_status``'s ``paper`` block, one ``/v1/me`` read), or
    ``None`` when the paper tools are not served here or the read fails. Asked only with level 1 on (L2-3).

    A fork is no plan read, so the plans that run more (``more_plans``) ride only at or near the limit, by the one
    rule every limit answer keeps (``keel.errors.MORE_CLAUSE_TIERS`` of :func:`keel.errors.block_tier`, the twin of
    ``platform_auth.quota.more_clause_due``: a small meter's last slot, 75%, 90%, none left); a ready count names
    none (mcp-conversion D-15, Q-9811). Q-10661: a fork at 0 of 10 paper slots named Pro (L4-05 Sonnet)."""
    from keel.errors import MORE_CLAUSE_TIERS, block_tier

    from .plan_status import PAPER_UNIT, _cap_block, _paper_served

    if not _paper_served():
        return None
    try:
        me = ctx.get_client().get("/v1/me")
    except Exception:  # noqa: BLE001 — an advisory read never fails the answer it rides
        return None
    block = _cap_block(me, PAPER_UNIT) if isinstance(me, dict) else None
    if block is not None and block_tier(block) not in MORE_CLAUSE_TIERS:
        block.pop("more_plans", None)
    return block


def backtests_out(ctx: ToolContext) -> str | None:
    """The backtest count and its reset when NONE is left ("0 of 20 backtests left; resets Jan 16.", the one count
    sentence, ``keel.errors.render_quota_sentence``), from one ``/v1/me`` read; ``None`` when any is left, the
    allowance is unlimited, the read fails or the server sent no count (never guessed).

    Q-10663: an answer offers no action the person has no allowance for. A save at 0 backtests left offered
    ``keel_backtest_run`` of the new version as its next call (L4-08, both models); it now says what is left and when
    in its place."""
    from .plan_status import _served_blocks

    try:
        me = ctx.get_client().get("/v1/me")
    except Exception:  # noqa: BLE001 — an advisory read never fails the answer it rides
        return None
    block = _served_blocks(me).get("backtest_runs") if isinstance(me, dict) else None
    if not isinstance(block, dict) or block.get("remaining") != 0:
        return None
    from keel.errors import render_quota_sentence

    return render_quota_sentence(block)


def fork_next_call(
    ctx: ToolContext, strategy_id: Any
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """``(next_call, paper_slots)`` for a fork's answer with level 1 on (RW-52, L2-1, L2-3; round 3b items 22, 32):
    the backtest of the copy, with the paper slots beside it. ``(None, None)`` off.

    Q-10684 (level 4 final build, L4-C1, C2, C4): the call was the paper start whenever a slot was free, and a copy
    has no backtest of its own ("No backtest yet"); with the trade-now paper default an agent that followed it put an
    untested copy into its paper slot, trading at once. The paper start is the step after a tested result; when no
    slot is free the slots say so (J02 leg 3 started a run it already knew would be refused)."""
    from ._toolsets import level1_on

    if not level1_on() or not isinstance(strategy_id, str) or not strategy_id:
        return None, None
    slots = paper_slots(ctx)
    remaining = (slots or {}).get("remaining")
    if remaining == 0:
        reason = (
            "Runs a backtest of the copy, which has none of its own. No paper slot is free "
            f"({slots.get('used')} of {slots.get('limit')} in use), so a paper start would be refused."
        )
    else:
        free = (
            f" ({remaining} of {slots.get('limit')} paper slots free)"
            if isinstance(remaining, int) and slots
            else ""
        )
        reason = (
            "Runs a backtest of the copy, which has none of its own. A paper start trades at once, so it is the "
            f"step after a tested result{free}."
        )
    call = answer_next_call("keel_backtest_run", {"strategy_id": strategy_id}, reason)
    return call, slots


def _version_word(sequence: Any) -> str:
    return (
        f"v{sequence}"
        if isinstance(sequence, int) and not isinstance(sequence, bool)
        else "its newest version"
    )


#: L2-54 (T25): keel-api's read-only size preview (level 1, capability ``go_live_minimum``): the mint's
#: ``suggested_config`` with ``sizing_with_minimum``, and nothing minted.
SIZE_PREVIEW_PATH = "/v1/deployments/deploy-intents/preview"


def _previewed_size(client: Any, strategy_id: str) -> dict[str, Any] | None:
    """The size preview's ``suggested_config`` for ``strategy_id``, or ``None`` when the read fails (an older
    service, a refusal, an unsupported shape). A read: nothing is minted and nothing is charged."""
    try:
        preview = client.get(SIZE_PREVIEW_PATH, strategy_id=strategy_id)
    except Exception:  # noqa: BLE001 — an advisory read never fails the hand-off
        return None
    config = preview.get("suggested_config") if isinstance(preview, dict) else None
    return config if isinstance(config, dict) else None


def go_live_basis(
    ctx: ToolContext,
    strategy_id: str,
    cost: dict[str, Any] | None,
    *,
    preview_size: bool = False,
) -> dict[str, Any] | None:
    """What going live would deploy and what proves it (RW-46, round 3b item 18), level 1 only; ``None`` off.

    The hand-off deploys the strategy's newest version and sizes it from the backtest the service cites
    (``cost.sizing_basis.backtest_run_id``; since D-03, with level 1 on, always a backtest of the version going live,
    or no size), and named neither, so a hand-off could deploy v2 while the only paper book ran v1, and say nothing.
    This names all three, read from the service: the newest version
    (``GET …/versions/HEAD/source``), the cited backtest's version (``GET /v1/backtests/{id}``) and the strategy's
    paper books (``GET /v1/deployments?capital_class=practice``). A read that fails says so in the block
    (``read: false``); nothing is guessed.

    ``preview_size`` (L2-54, T25): the caller holds no minted intent (``keel_app_link`` is a read), so Keel's size is
    read from the size preview (:data:`SIZE_PREVIEW_PATH`), which mints nothing, and served as ``size`` (the
    service's block: the size, the version and run it rests on, or why there is none) and worded by
    ``_paper_book.go_live_size_words``. Not on the listed profile, which shows no size (the mint is never called there either), and only
    when the service lists ``go_live_minimum``."""
    from ._toolsets import level1_on

    if not level1_on():
        return None
    from keel.api_path import seg

    from ._paper_book import go_live_size_words
    from ._paper_status import paper_status_word

    client = ctx.get_client()
    block: dict[str, Any] = {}
    words: list[str] = []
    previewed: dict[str, Any] | None = None
    size_block: dict[str, Any] | None = None
    if preview_size and cost is None and not is_listed_profile() and level1_on("go_live_minimum"):
        previewed = _previewed_size(client, strategy_id)
        if previewed is None:
            size_block = {"read": False}
        else:
            cost = _intent_cost({"suggested_config": previewed})
            sized = previewed.get("sizing_with_minimum")
            size_block = {
                "read": True,
                **(
                    dict(sized)
                    if isinstance(sized, dict)
                    else {"sizing_usd": previewed.get("sizing_usd")}
                ),
            }
    try:
        head = client.get(f"/v1/strategies/{seg(strategy_id)}/versions/HEAD/source")
    except Exception:  # noqa: BLE001 — an advisory read never fails the hand-off
        head = None
    head = head if isinstance(head, dict) else {}
    head_commit = head.get("commit_id")
    version = _version_word(head.get("sequence_number"))
    block["deploys"] = {
        "version": head.get("sequence_number"),
        "commit_id": head_commit,
        "read": bool(head_commit),
    }
    words.append(
        f"Going live deploys {version} ({head_commit}), the strategy's newest version."
        if head_commit
        else "The version going live could not be read; it is the strategy's newest version."
    )
    if size_block is not None:
        block["size"] = size_block
    basis = (
        (cost or {}).get("sizing_basis")
        if isinstance((cost or {}).get("sizing_basis"), dict)
        else {}
    )
    run_id = basis.get("backtest_run_id")
    if isinstance(run_id, str) and run_id:
        try:
            run = client.get(f"/v1/backtests/{seg(run_id)}")
        except Exception:  # noqa: BLE001
            run = None
        run_commit = run.get("commit_id") if isinstance(run, dict) else None
        same = bool(head_commit) and run_commit == head_commit
        block["sized_from"] = {
            "backtest_run_id": run_id,
            "commit_id": run_commit,
            "same_version": same if run_commit and head_commit else None,
        }
        if previewed is not None:
            pass  # D-03: the preview's own words below name the size, the run and its version (once).
        elif not run_commit or not head_commit:
            words.append(f"The suggested size is from {run_id}; its version could not be read.")
        elif same:
            words.append(f"The suggested size is from {run_id}, a backtest of {version}.")
        else:
            words.append(
                f"The suggested size is from {run_id}, a backtest of another version ({run_commit}), not of "
                f"{version}; a backtest of {version} gives a size of its own."
            )
    if size_block is not None and size_block["read"] is False:
        words.append("Keel's size for going live could not be read.")
    elif size_block is not None:
        # D-03: the size the app shows, from a backtest of the version going live, or why there is none.
        words.append(
            go_live_size_words(size_block) or "Keel's size for going live could not be read."
        )
    try:
        listed = client.get("/v1/deployments", capital_class="practice", limit=100)
    except Exception:  # noqa: BLE001
        listed = None
    rows = listed.get("data") if isinstance(listed, dict) else listed
    if isinstance(rows, dict):
        rows = rows.get("items")
    if not isinstance(rows, list):
        block["paper_books"] = {"read": False}
        words.append("This strategy's paper books could not be read.")
    else:
        books = [
            {
                "deployment_id": row.get("deployment_id"),
                "version": row.get("deployed_version_string"),
                "commit_id": row.get("deployed_commit_id"),
                # 3D-24: keel-app's word for a paper run (a running one is "Paper"), as the monitor and a save's
                # books_left serve it; never the deployment vocabulary's "LIVE", which reads as real capital.
                "status": paper_status_word(
                    row.get("status"),
                    health=row.get("health"),
                    pause_reason=row.get("pause_reason"),
                ),
                "same_version": (
                    row.get("deployed_commit_id") == head_commit
                    if head_commit and row.get("deployed_commit_id")
                    else None
                ),
            }
            for row in rows
            if isinstance(row, dict) and row.get("strategy_id") == strategy_id
        ]
        block["paper_books"] = books
        if not books:
            words.append("No paper book runs this strategy, so none proves the version going live.")
        for book in books:
            ran = book["version"] or book["commit_id"] or "a version that could not be read"
            if book["same_version"]:
                words.append(
                    f"Paper book {book['deployment_id']} runs {ran}: the version going live."
                )
            elif book["same_version"] is False:
                words.append(
                    f"Paper book {book['deployment_id']} runs {ran}, not {version}: it does not prove the "
                    "version going live."
                )
            else:
                words.append(f"Paper book {book['deployment_id']} runs {ran}.")
    block["words"] = " ".join(words)
    return block


# ─── Builders (the adoption surface) ─────────────────────────────────────


def _quota_details(e: EntitlementError) -> dict[str, Any] | None:
    """Parsed plan-limit numbers from ``translate_http_error``'s 403 branch.

    Returns ``None`` when the EntitlementError is NOT the quota shape
    (i.e. it's the scope-missing shape) — the discriminator is the parsed
    ``input`` dict that ``_translate_403`` attaches only for entitlement
    reasons, plus its explicit ``recovery_tool=None`` override.
    """
    if e.recovery_tool is not None:
        return None
    if not isinstance(e.input, dict) or not e.input.get("unit"):
        return None
    return e.input


def maybe_quota_handoff(
    e: EntitlementError,
    *,
    blocked_action: str,
    retry_call: dict[str, Any],
    extra_points: list[str] | None = None,
) -> HandoffRequired | None:
    """Build the plan-limit handoff from a quota-shaped EntitlementError.

    ``extra_points`` are fact lines a caller appends after the wall's own
    lines (the listed paper wall's slot-freeing line, S10 §5 / PT2-90). They
    pass the same D-12 scan as every other field of the wall.

    Returns ``None`` when ``e`` is not the quota shape (callers re-raise
    the original error). ``limit_details`` carries the EXACT numbers the
    server sent in its quota block — limit, used, remaining, the period
    and the reset instant. Nothing is invented; fields the API didn't send
    are omitted, and the rendered talking point degrades to a sentence
    that claims only what it was given.
    """
    parsed = _quota_details(e)
    if parsed is None:
        return None

    label = parsed.get("label") or parsed.get("unit_label") or parsed.get("unit")

    if _is_anon_session():
        # Spec 09 CL-1: anon quota walls are SIGNUP framing, never billing —
        # the anon plan cannot reach billing, and signing in moves the work
        # to the free plan. The exact server numbers still ride along.
        return anon_signin_handoff(
            blocked_action=blocked_action,
            reason=(
                f"The anonymous workspace's {label} allowance is used up — "
                "a larger allowance needs a signed-in account."
            ),
            context_point=(
                f"The anonymous workspace includes a small {label} "
                "allowance; signing in moves your work to the free plan and "
                "its larger limits."
            ),
            retry_call=retry_call,
            limit_details={
                "unit": parsed.get("unit"),
                "unit_label": label,
                **{
                    k: parsed[k]
                    for k in (
                        "kind",
                        "limit",
                        "used",
                        "remaining",
                        "current",
                        "need",
                        "period",
                        "resets_at",
                        "reset_epoch",
                    )
                    if parsed.get(k) is not None
                },
            },
        )

    # D-14 (2026-11-16): the wall states the caller's own numbers and reset,
    # names the plans that include more of THIS limit (served names only),
    # and says where plans are changed. No `action_url`, no `docs_url`, no
    # link on the card, no other plan's number and no price (Q-2080).

    # ONE authoritative home for the numbers (Q-1806): `limit_details`. The
    # handoff carries no `input`, so the envelope's `example` is `{}` — and
    # nothing here may point at it. The other plans ride as NAMES only
    # (`more_plans`); keel-api's `higher_plans` never reaches `parsed`.
    limit_details: dict[str, Any] = {"unit": parsed.get("unit"), "unit_label": label}
    for key in (
        "kind",
        "limit",
        "used",
        "remaining",
        "current",
        "need",
        "period",
        "resets_at",
        "reset_epoch",
        "plan",
        "plan_name",
        "more_plans",
        # The structured free way forward (spec 02 §L2): which run to stop,
        # how to free a saved screen, the reset a plan is saved for.
        "remedy",
    ):
        if parsed.get(key) is not None:
            limit_details[key] = parsed[key]

    # The sentences the user hears — the SAME lines the 403 message is made
    # of (`keel.errors.quota_wall_lines`, one computation owner), and on the
    # top plan the fact that no plan includes more (Q-10662).
    talking_points = quota_wall_lines(parsed) + list(extra_points or ())
    top = top_plan_line(parsed)
    if top is not None:
        talking_points.append(top)

    # What the CARD draws (Q-1806): a calm plan-limit state, not a red error
    # line. Card audit F6 (QD-104): it names no plan; the message and the
    # talking points above keep the plan words for the agent.
    limit_view = card_limit_view(parsed)

    reason = f"A plan limit on {label} stopped this call."
    suggestion = quota_suggestion(parsed)
    if quota_is_concurrent_cap(parsed):
        verify_reason = "The same call, unchanged; it succeeds once a slot frees."
    else:
        verify_reason = "The same call, unchanged; it succeeds after the reset."
    _assert_wall_copy(str(e), reason, suggestion, verify_reason, talking_points, limit_view)

    return HandoffRequired(
        str(e),
        blocked_action=blocked_action,
        reason=reason,
        action_url=None,
        talking_points=talking_points,
        resume={
            "verify_call": {
                **retry_call,
                "reason": verify_reason,
            }
        },
        limit_details=limit_details,
        limit_view=limit_view,
        suggestion=suggestion,
        # A plan-limit wall proposes no action, so there is no do-nothing
        # alternative to name (D-12 removed that line with the rest).
        require_do_nothing=False,
    )


def top_plan_line(info: dict[str, Any]) -> str | None:
    """``Pro is the top plan; no plan includes more.`` for a wall whose served facts say, in data, that no plan
    includes more of this limit (``more_plans`` or ``higher_plans`` sent as an empty list) and name the caller's own
    plan; otherwise ``None``. A server that sends neither key is never read as the top plan.

    Q-10662 (L4-11p Sonnet, both builds): the paper cap on Pro said only the count and how a slot frees, and the
    agent offered "upgrading the plan". Plan usage on the top plan already says it (Q-10611); the cap refusal is
    where the person meets the limit, so it states the same fact. The 403 ``message`` stays the server's wall (G1);
    this rides the talking points, which every host's model reads. No card draws it (QD-104).

    On ChatGPT (``keel.plans_link.plans_shown`` false) → ``None``: there ``more_plans`` is emptied whatever the server
    said (``keel.errors.more_plan_names``), so an empty list is no evidence of the top plan, and the line is a fact
    about other plans, which a ChatGPT limit answer does not state (ASQ-9)."""
    from keel.plans_link import plans_shown

    if not plans_shown():
        return None
    said = [info.get(key) for key in ("more_plans", "higher_plans") if key in info]
    if not said or any(not isinstance(v, list) or v for v in said):
        return None
    plan = own_plan_name(info)
    if not plan:
        return None
    return assert_plan_copy(f"{plan} is the top plan; no plan includes more.")


def _assert_wall_copy(*texts: Any) -> None:
    """Every text field of a plan-limit wall passes the plan-copy scan — not
    only the talking points — so a pitch cannot ride in through a field
    nobody thought to check (message, reason, suggestion, card, resume)."""
    for text in texts:
        if isinstance(text, dict):
            _assert_wall_copy(*text.values())
        elif isinstance(text, list):
            _assert_wall_copy(*text)
        else:
            assert_plan_copy(text)


def _without_plan(info: dict[str, Any]) -> dict[str, Any]:
    """``info`` with the caller's own plan taken out, so its sentences say "this plan" (card audit F6)."""
    return {k: v for k, v in info.items() if k not in ("plan", "plan_name")}


def card_limit_view(info: dict[str, Any]) -> dict[str, Any]:
    """A plan wall's card words (Q-1806's calm state): ``headline``, ``reset`` (or how a slot frees) and ``note``
    (what keeps working), human sentences only and never a link.

    Card audit F6 (Q-9791, founder QD-104, 2026-12-16): no card names a plan on any host, the caller's own included
    ("Backtests: 50 of 50 used on this plan"), and no card carries the plans line ("Trader, Quant and Pro include
    more."). The agent reads both in ``message`` and ``talking_points``, which are unchanged."""
    plain = _without_plan(info)
    headline = quota_headline(plain)
    # A row that leads with the plan ("{plan} screens cover up to 30 coins") reads "this plan …": a capital first.
    view: dict[str, Any] = {"headline": headline[:1].upper() + headline[1:]}
    for key, value in (
        ("reset", quota_reset_text(plain)),
        ("note", quota_allowance_note(plain)),
    ):
        if value:
            view[key] = value
    return view


def maybe_floor_handoff(
    e: KeelError, *, blocked_action: str, retry_call: dict[str, Any]
) -> HandoffRequired | None:
    """The paper/live timeframe floor refusal as a plan-limit handoff with a
    card (doc 07 §5), or ``None`` for any other error.

    ``detail`` keeps keel-api's machine half (``code``
    ``SERVING_CLOCK_BELOW_PLAN_FLOOR``, ``floor``, ``requested``), so an agent
    still branches on the code; the envelope's own code is ``handoff_required``
    like every plan wall. The retry is the same call once the strategy's
    ``target_timeframe`` is at the floor or slower.
    """
    detail = e.detail if isinstance(getattr(e, "detail", None), dict) else {}
    if detail.get("code") not in PLAN_FLOOR_CODES or not isinstance(detail.get("floor"), str):
        return None
    info = floor_info(detail)
    lines = floor_wall_lines(info)
    limit_details: dict[str, Any] = {"unit": info["unit"], "kind": "floor"}
    # `applies` names the side (plans v3 split the paper floor from the live
    # one, spec 02 §C4.7); `remedy` lists the admitted clocks (§L2).
    for key in ("floor", "requested", "applies", "plan", "plan_name", "remedy"):
        if info.get(key) is not None:
            limit_details[key] = info[key]
    names = more_plan_names(info)
    if isinstance(info.get("higher_plans"), list) or "more_plans" in info:
        limit_details["more_plans"] = names
    # The card's words (card audit F6, QD-104): no plan named, no plans line; the message and the talking points
    # keep them for the agent.
    limit_view: dict[str, Any] = {
        "headline": floor_headline(_without_plan(info)),
        # Q-10631: a clock floor has no reset; what runs instead is the card's note (drawn the same way).
        "note": floor_change_line(info, card=True),
    }
    reason = "A plan limit on the paper and live timeframe stopped this call."
    suggestion = quota_suggestion(info)
    verify_reason = (
        f"The same call, once the strategy's `target_timeframe` is {info['floor']} or slower."
    )
    # The agent reads `message` (and the text block leads with it), so it
    # names the DSL field, exactly as the talking points do (Q-7601 fix
    # round). The card draws `limit_view`, whose `note` keeps plain words.
    message = " ".join(lines)
    _assert_wall_copy(message, reason, suggestion, verify_reason, lines, limit_view)
    handoff = HandoffRequired(
        message,
        blocked_action=blocked_action,
        reason=reason,
        action_url=None,
        talking_points=lines,
        resume={"verify_call": {**retry_call, "reason": verify_reason}},
        limit_details=limit_details,
        limit_view=limit_view,
        suggestion=suggestion,
        require_do_nothing=False,
    )
    handoff.detail = plan_limit_detail(detail)
    handoff.next_call = _floor_next_call(retry_call, info)
    return handoff


def _floor_next_call(retry_call: dict[str, Any], info: dict[str, Any]) -> dict[str, Any] | None:
    """RW-52, S0r-2 (round 3b item 22): the clock refusal's next call is the one-call settings save that makes the
    retry work, ``keel_strategy_compose(strategy_id, settings={"globals.target_timeframe": <floor>})``, not the same
    start, which is refused again until the clock changes (the retry stays ``resume.verify_call``). Only while level 1
    is on and the service lists ``variations`` (the save of settings): otherwise ``None`` and the refusal's next call
    is chosen as before. Read only for a floor refusal."""
    from ._toolsets import level1_on

    args = retry_call.get("args") if isinstance(retry_call.get("args"), dict) else {}
    strategy_id = args.get("strategy_id")
    floor = info.get("floor")
    if (
        not isinstance(strategy_id, str)
        or not isinstance(floor, str)
        or not level1_on("variations")
    ):
        return None
    return {
        "tool": "keel_strategy_compose",
        "args": {"strategy_id": strategy_id, "settings": {"globals.target_timeframe": floor}},
        "reason": (
            f"Saves the strategy at {floor} as its next version, in one call; then "
            f"{retry_call.get('tool') or 'the same call'} with the same arguments starts it."
        ),
    }


def live_scope_handoff(
    e: KeelError,
    *,
    blocked_action: str,
    action_url: str,
    retry_call: dict[str, Any],
) -> HandoffRequired:
    """Build the live-consent handoff for a scope-missing 403.

    The token can't be widened by the agent — granting the live scope is
    a browser consent only the human can approve. ``action_url`` is the
    in-app place where the human can perform the action directly (their
    web session doesn't depend on the agent token's scopes).

    The ``resume.verify_call`` is surface-aware so it is executable
    EXACTLY as written (spec 03 R6): locally the recovery tool is
    ``keel_auth_login`` (browser consent); on HOSTED servers that tool is
    not registered — re-auth is the MCP *client's* OAuth flow (the
    HostedAuthError precedent), so the verify_call is the retry itself
    with the client re-auth named in its reason.
    """
    if _is_anon_session():
        # Spec 09 CL-1: an anon token can never gain the live scope — the
        # wall is sign-in, not scope re-consent.
        return anon_signin_handoff(
            blocked_action=blocked_action,
            reason=(
                "Live-trading actions need a signed-in account — anonymous "
                "sessions cannot hold the live-trading consent."
            ),
            context_point=(
                "Going live starts with signing in; live actions always "
                "carry an explicit human consent step."
            ),
            retry_call=retry_call,
        )

    from keel.hosting import is_hosted

    hosted = is_hosted()
    if hosted:
        ways_forward = (
            "Two ways forward: re-authenticate this MCP server approving "
            "the live-trading scope (in Claude Code: /mcp → re-authenticate "
            "the keel server), or act directly in the Keel app at the link."
        )
        verify_call: dict[str, Any] = {
            **retry_call,
            "reason": (
                "Hosted MCP sessions re-authorize through the client's OAuth "
                "flow, not a tool call: after the human re-authenticates this "
                "server with the live scope approved, re-run this exact call — "
                "it succeeds once the token carries the scope."
            ),
        }
    else:
        ways_forward = (
            "Two ways forward: approve a re-login with live scope "
            "(`keel_auth_login` with scope='live', or `keel auth login "
            "--scope live` in a terminal), or act directly in the Keel "
            "app at the link."
        )
        verify_call = {
            "tool": "keel_auth_login",
            "args": {"scope": "live"},
            "reason": (
                "Opens the browser consent for the live scope; after the "
                f"human approves, retry `{retry_call.get('tool', blocked_action)}`."
            ),
            "then_retry": retry_call,
        }

    talking_points = [
        (
            "Live-trading actions require an explicit human consent (the "
            "'live' scope) that agents cannot grant themselves."
        ),
        ways_forward,
        (
            "Doing nothing is also fine — nothing deploys or changes on a "
            "live account without your explicit approval."
        ),
    ]
    wall = HandoffRequired(
        str(e),
        blocked_action=blocked_action,
        reason=(
            "The session token lacks the live-trading scope; granting it "
            "is a human browser-consent step."
        ),
        action_url=action_url,
        talking_points=talking_points,
        resume={"verify_call": verify_call},
        suggestion=getattr(e, "suggestion", None),
        docs_url=getattr(e, "docs_url", None),
    )
    wall.cause = "auth_required"  # the refusal shape's cause (lane D2): the token's scope
    return wall


#: The served rule of the app's size (keel-api ``deploy_intent.RULE_CAPITAL_GUIDE_SUGGESTED``, D-03).
_APP_SIZE_RULE = "capital_guide_suggested_v1"


def _sizing_point(intent: dict[str, Any] | None) -> str:
    """The web hand-off's talking point about the size, true of what the mint served: the app's suggested minimum
    for the version going live (level 1, D-03: the served rule, or the served block) or today's drawdown sentence.
    No dollar figure: a talking point may not name one (the figure rides ``cost``)."""
    suggested = (intent or {}).get("suggested_config")
    suggested = suggested if isinstance(suggested, dict) else {}
    basis = suggested.get("sizing_basis") if isinstance(suggested.get("sizing_basis"), dict) else {}
    if basis.get("rule") == _APP_SIZE_RULE or isinstance(
        suggested.get("sizing_with_minimum"), dict
    ):
        return (
            "Any size suggested is the suggested minimum the app shows for the version going live, from "
            "that version's own backtest: what the strategy needs to place its trades, not how much to invest. "
            "Losses up to at least that backtest's max drawdown should be expected at any size."
        )
    return (
        "Any sizing suggestion shown is computed from the backtest's max "
        "drawdown; losses up to at least that drawdown should be expected "
        "at any size."
    )


def deploy_web_handoff(
    *,
    strategy_id: str,
    ctx: ToolContext,
    blocked_action: str = "live_deploy",
    detail: str | None = None,
) -> HandoffRequired:
    """Going live is a WEB handoff on every surface (D7, 2026-07-19).

    The authenticated Keel web app is the sole account/live surface:
    selecting or connecting a Hyperliquid account, reviewing the
    server-computed sizing, accepting the risk, and going live are human
    steps the agent never performs in the terminal. This is the DEFAULT
    result of ``keel_live_deploy`` on the CLI and local MCP — the same
    loop the hosted profile already uses (spec 03 R2/R4): the agent hands
    the user a link into the standalone deploy flow instead of
    enumerating accounts or POSTing ``/v1/deployments`` itself.

    A minted deploy-intent deep link is used when available (prefilled
    with the server-computed sizing + a pollable token); otherwise the
    owned ``/deploy/{strategy_id}`` entry path is the fallback (same flow,
    no prefill token). Sizing is ALWAYS server-computed (level 1: the
    app's suggested minimum for the version going live, D-03; off: the
    backtest's drawdown) — never agent-supplied.
    """
    if _is_anon_session():
        # Spec 09 CL-1/CL-2: while anonymous, going live starts with the
        # claim — no deploy URL exists that the user's future account will
        # own, so handing one out is a post-signup dead-end.
        return anon_signin_handoff(
            blocked_action=blocked_action,
            reason=(
                "Going live requires a signed-in account — this anonymous workspace cannot deploy."
            ),
            context_point=(
                "Deploying to a live account is done by you in the Keel web "
                "app after signing in; the agent never places the orders."
            ),
            retry_call={"tool": "keel_live_deploy", "args": {"strategy_id": strategy_id}},
        )

    intent = mint_deploy_intent(ctx, strategy_id)
    if intent:
        action_url = intent["handoff_url"]
    else:
        action_url = f"{ctx.app_url}/deploy/{strategy_id}"

    if intent and intent.get("intent_token"):
        # Round-trip resumption (spec 03 R6): the verify_call IS the poll —
        # `keel_live_deploy` with the intent token (preview phase) reads
        # the handoff's server-side status; 'completed' carries the
        # deployment_id, no browser return needed.
        resume: dict[str, Any] = {
            "token": intent["intent_token"],
            "verify_call": {
                "tool": "keel_live_deploy",
                "args": {"strategy_id": strategy_id, "intent_token": intent["intent_token"]},
                "reason": (
                    "Polls this handoff's server-side status: returns "
                    "handoff_state.status == 'completed' with the "
                    "deployment_id once the human finishes at action_url "
                    "(pending while they work; an expired link explains how "
                    "to mint a fresh one)."
                ),
            },
        }
    else:
        # No pollable token — completion is still observable via monitoring
        # (a read that stays on every surface).
        resume = {
            "verify_call": {
                "tool": "keel_live_monitor",
                "args": {},
                "reason": (
                    "After the human completes the deploy in the web app, the "
                    "running deployment shows up here (portfolio summary); "
                    "pass its deployment_id to inspect one deployment."
                ),
            }
        }

    reason_text = (
        "Going live is completed by you in the Keel web app — selecting or "
        "connecting the account, reviewing the sizing, and accepting the "
        "risk are human steps the agent does not perform in the terminal."
    )
    talking_points = [
        (
            "Deploying to a live account is done by you in the Keel web app: "
            "the link opens a flow to pick or connect a Hyperliquid account, "
            "review the sizing, and confirm — the agent does not place the "
            "orders."
        ),
        _sizing_point(intent),
        (
            "Doing nothing is also fine — nothing is deployed and no funds "
            "move; the strategy and its backtests stay saved."
        ),
    ]
    cost = _intent_cost(intent)
    return HandoffRequired(
        detail or reason_text,
        blocked_action=blocked_action,
        reason=reason_text,
        action_url=action_url,
        talking_points=talking_points,
        resume=resume,
        cost=cost,
        # Level 1 (RW-46): the version going live, the backtest that sized it and the paper books; off, no key.
        go_live=go_live_basis(ctx, strategy_id, cost),
        suggestion=(
            "Send the user to action_url to select/connect an account, "
            "review the sizing, and go live in the Keel web app; then run "
            "resume.verify_call to observe the running deployment (no "
            "browser return needed)."
        ),
    )


#: keel-api's start refusal a live deployment's start of a builder dex gets
#: from any agent or token (hip3-markets S04b §5.3, HM-30; S06 §5.5.1, §5.5.5).
BUILDER_DEX_START_NEEDS_APP = "BUILDER_DEX_START_NEEDS_APP"
#: The direct deploy's other web-only next steps (S04b §5.3): the unified-account
#: consent and the per-dex acknowledgment are the app's.
_WEB_ONLY_NEXT = frozenset({"unified_consent", "attestation"})


def builder_dex_start_handoff(
    detail: Any,
    *,
    blocked_action: str,
    retry_call: dict[str, Any],
    direct_next: bool = False,
    message: str | None = None,
) -> HandoffRequired | None:
    """The handoff for keel-api's 409 start refusal, or None for any other body.

    ``detail`` is the 409's ``detail`` (``code``, ``message``, ``markets``,
    ``dexes``, ``next``, ``app_url``). ``BUILDER_DEX_START_NEEDS_APP`` is
    relayed on every profile; with ``direct_next`` (the operator ``direct``
    deploy) so is a refusal whose ``next`` is the unified-account consent or
    the acknowledgment. The reason is the server's message verbatim and the
    link is its ``app_url`` (S06 §5.5.1, §5.5.5; HM-30, CS-75). Before the
    handoff the agent says what the app asks (HM-28): the talking point is
    S04b §7.5's acknowledgment in the second person. ``message`` is the
    refusal's sentence when the client carried it on the error itself
    (``str(err)``: ``translate_http_error`` keeps the code and its fields in
    ``detail`` and the sentence as the message)."""
    if not isinstance(detail, dict):
        return None
    code = detail.get("code")
    needs_app = code == BUILDER_DEX_START_NEEDS_APP or (
        direct_next and detail.get("next") in _WEB_ONLY_NEXT
    )
    sentence = detail.get("message") or message
    if not needs_app or not isinstance(sentence, str) or not sentence:
        return None
    app_url = detail.get("app_url")
    dexes = [d for d in detail.get("dexes") or () if isinstance(d, str) and d]
    dex_words = " and ".join(dexes) if dexes else "builder"
    plural = "dexes" if len(dexes) > 1 else "dex"
    return HandoffRequired(
        sentence,
        blocked_action=blocked_action,
        reason=sentence,
        action_url=app_url if isinstance(app_url, str) and app_url else None,
        talking_points=[
            (
                "Starting these markets on a live deployment is done in Keel's web app. There "
                f"you acknowledge that Keel will manage this account's positions on the "
                f"{dex_words} {plural}, including any you opened yourself, while this strategy "
                "trades there."
            ),
            (
                "Doing nothing is also fine — nothing is saved or started, and the live "
                "deployment keeps trading what it trades now."
            ),
        ],
        resume={
            "verify_call": {
                **retry_call,
                "reason": "After the human finishes in the web app, this call shows the result.",
            }
        },
        suggestion="Relay the reason as written, with action_url; the start is the user's step.",
    )


def update_web_handoff(
    *,
    deployment_id: str,
    intent: dict[str, Any],
    ctx: ToolContext,
    blocked_action: str = "live_update",
) -> HandoffRequired:
    """Updating a live deployment is a WEB handoff (deploy-wizard-v2 spec 04 §4).

    The agent can mint and share the update link; it cannot apply the
    update and cannot put configuration into the intent — the mint body is
    ``{"deployment_id"}`` and NOTHING else (the server rejects any extra
    field with a 422), and everything the review shows (version diff,
    schedule change, carried execution blocks) is derived server-side
    exactly as the in-app flow derives it.

    Unlike the deploy builders, minting here is NOT best-effort: the link
    IS the outcome, so ``keel_live_update`` propagates mint refusals
    (non-live deployment, not found) with the server's own remediation
    instead of masking them behind a generic URL. This builder therefore
    requires a successful mint response (``handoff_url`` +
    ``intent_token``). ``resume`` carries the pollable token, the link's
    ``expires_at``, and the executable poll (`keel_live_update` with
    ``intent_token`` — spec 03 R6 semantics, update endpoints).
    """
    action_url = intent.get("handoff_url")
    intent_token = intent.get("intent_token")
    if not action_url or not intent_token:
        raise ValueError(
            "update_web_handoff requires a mint response with handoff_url + intent_token"
        )

    resume: dict[str, Any] = {
        "token": intent_token,
        "verify_call": {
            "tool": "keel_live_update",
            "args": {"deployment_id": deployment_id, "intent_token": intent_token},
            "reason": (
                "Polls this update link's server-side status: returns "
                "handoff_state.status == 'completed' with the applied "
                "version once the human finishes at action_url (pending "
                "while they work; an expired link explains how to mint a "
                "fresh one)."
            ),
        },
    }
    if intent.get("expires_at"):
        resume["expires_at"] = intent["expires_at"]

    reason_text = (
        "Updating a live deployment is completed by you in the Keel web "
        "app — reviewing what changes (strategy version, any evaluation-"
        "schedule change, carried execution configuration) and confirming "
        "are human steps the agent does not perform in the terminal."
    )
    talking_points = [
        (
            "The link opens a review of exactly what this update changes — "
            "the strategy version, any evaluation-schedule change, and the "
            "execution configuration carried from the running deployment — "
            "and nothing changes until you confirm there."
        ),
        (
            "The update applies to the deployment's existing account at the "
            "next evaluation; the agent cannot apply it and cannot put "
            "configuration into the link."
        ),
        ("Doing nothing is also fine — the deployment keeps running exactly as it is."),
    ]
    return HandoffRequired(
        reason_text,
        blocked_action=blocked_action,
        reason=reason_text,
        action_url=action_url,
        talking_points=talking_points,
        resume=resume,
        suggestion=(
            "Send the user to action_url to review and confirm the update "
            "in the Keel web app; then run resume.verify_call to observe "
            "completion (no browser return needed)."
        ),
    )


def unlinked_account_handoff(
    *,
    blocked_action: str,
    strategy_id: str,
    ctx: ToolContext,
    detail: str | None = None,
) -> HandoffRequired:
    """Build the account-linking handoff (deploy without a linked account).

    Linking a Hyperliquid account requires the user's own wallet
    signatures (two EIP-712 payloads) — inherently human. On non-listed
    profiles this mints a deploy-intent deep link (spec 03 R2) so the
    human lands in the standalone handoff flow that chains account link →
    deploy; when minting isn't possible the owned ``/deploy/{strategy_id}``
    entry path is the fallback (same flow, no prefill token).
    """
    if _is_anon_session():
        # Spec 09 CL-1/CL-2: account linking presumes an account. While
        # anonymous the wall is sign-in; the normal linking wall takes over
        # on retry under the signed-in account.
        return anon_signin_handoff(
            blocked_action=blocked_action,
            reason=(
                "Linking a Hyperliquid account requires a signed-in Keel "
                "account — this workspace is anonymous."
            ),
            context_point=(
                "Going live needs a linked Hyperliquid account, which is set "
                "up in the Keel web app after signing in (two wallet "
                "signatures, done by you)."
            ),
            retry_call={"tool": "keel_live_deploy", "args": {"strategy_id": strategy_id}},
        )

    intent = mint_deploy_intent(ctx, strategy_id)
    if intent:
        action_url = intent["handoff_url"]
    else:
        action_url = f"{ctx.app_url}/deploy/{strategy_id}"

    if intent and intent.get("intent_token"):
        # Round-trip resumption (spec 03 R6): the verify_call IS the poll —
        # `keel_live_deploy` with the intent token (preview phase) reads the
        # handoff's server-side status and returns `handoff_state`;
        # 'completed' carries the deployment_id, no browser return needed.
        resume: dict[str, Any] = {
            "token": intent["intent_token"],
            "verify_call": {
                "tool": "keel_live_deploy",
                "args": {"strategy_id": strategy_id, "intent_token": intent["intent_token"]},
                "reason": (
                    "Polls this handoff's server-side status: returns "
                    "handoff_state.status == 'completed' with the "
                    "deployment_id once the human finishes at action_url "
                    "(pending while they work; an expired link explains how "
                    "to mint a fresh one)."
                ),
            },
        }
    else:
        resume = {
            "verify_call": {
                "tool": "keel_accounts_list",
                "args": {},
                "reason": (
                    "After the human links an account, it appears here — then "
                    f"retry `{blocked_action}` with its account_id."
                ),
            }
        }

    reason_text = (
        "No linked, authorized Hyperliquid account — linking requires the "
        "user's own wallet signatures, which agents cannot perform."
    )
    talking_points = [
        (
            "Going live needs a linked Hyperliquid account; linking is done "
            "by you (two wallet signatures) at the link — the flow chains "
            "account linking and the deploy review in one pass."
        ),
        (
            "Every deploy step is reviewed and confirmed by you there; any "
            "sizing suggestion shown is computed from the backtest's max "
            "drawdown, and losses up to at least that drawdown should be "
            "expected at any size."
        ),
        (
            "Doing nothing is also fine — nothing is deployed and no funds "
            "move; the strategy and its backtests stay saved."
        ),
    ]
    return HandoffRequired(
        detail or reason_text,
        blocked_action=blocked_action,
        reason=reason_text,
        action_url=action_url,
        talking_points=talking_points,
        resume=resume,
        cost=_intent_cost(intent),
        suggestion=(
            "Send the user to action_url to link an account and review the "
            "deploy; then run resume.verify_call exactly as written to "
            "observe completion (no browser return needed)."
        ),
    )
