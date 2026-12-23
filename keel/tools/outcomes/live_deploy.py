"""`keel_live_deploy`: go live with a strategy, here or in the web app.

Two ways, by what the caller may do (agentic-finance spec 08):

* **From here.** A CLI, local MCP or SDK caller whose login holds the live
  scope, with an ``account_id``. ``preview=true`` asks keel-api for its own
  sizing, the owner's limit and a single-use ``confirmation_token``;
  ``direct=true, preview=false`` with that token starts the strategy and
  places real orders. The server decides: it refuses without an owner's limit,
  above it, without the owner's accepted terms, without the token, and for any
  hosted chat host's token. Nothing in this module can widen that.
* **In the web app.** Every hosted surface, a login without the live scope, no
  ``account_id``, or ``direct=false``: a handoff (``code=handoff_required``)
  whose ``action_url`` opens the deploy flow. A wallet has no web login, so it
  is never sent there.

Calling with ``intent_token`` and ``preview=true`` is a status poll of a
handoff (spec 03 R6): ``handoff_state`` says whether the person finished.

``KEEL_ALLOW_DIRECT_DEPLOY`` used to arm the first way. It is accepted and does
nothing. Local arming (``keel arm live``) still applies to the confirming call:
a guard against accidental commands, not a security control.
"""

from __future__ import annotations

import hashlib
from typing import Any

from keel.errors import ConflictError, EntitlementError, KeelError, NotFoundError
from keel.permissions import GUARD_NOTE

from . import register
from ._base import OutcomeResult, OutcomeTool, ToolContext
from .open_in_app import app_url_for


def _live_wall_handoff(e: EntitlementError, *, blocked_action: str, strategy_id: str, ctx):
    """Map a live-path 403 to the shared handoff envelope (spec 03 R1).

    Quota shape (e.g. live_strategies_max cap) → billing handoff with the
    API's exact numbers. Scope shape (token lacks `runner.*`) → live-consent
    handoff; the human can also act directly on the strategy overview
    (their web session doesn't depend on this token's scopes).
    """
    from ._handoff import live_scope_handoff, maybe_quota_handoff

    retry_call = {
        "tool": "keel_live_deploy",
        "args": {"strategy_id": strategy_id, "preview": True},
    }
    handoff = maybe_quota_handoff(e, blocked_action=blocked_action, retry_call=retry_call)
    if handoff is not None:
        return handoff
    return live_scope_handoff(
        e,
        blocked_action=blocked_action,
        action_url=app_url_for("strategy", strategy_id, ctx),
        retry_call=retry_call,
    )


def _schedule_value(schedule: Any) -> str | None:
    if schedule is None:
        return None
    schedule_s = str(schedule).strip()
    return schedule_s or None


def _poll_intent_status(intent_token: str, *, strategy_id: str, ctx: ToolContext) -> OutcomeResult:
    """Pure server-side status read for a deploy-intent handoff (spec 03 R6).

    This is the executable form of the handoff envelope's
    ``resume.verify_call``: no preview call, no write-through guard, no
    account requirement — it answers exactly one question ("did the human
    finish the handoff?") from server state via
    ``POST /v1/deployments/deploy-intents/status``. Nothing relies on a browser
    session: completion is DERIVED server-side from the deployment the
    wizard created, so the agent observes it without the user returning
    to the tab.
    """
    from keel.errors import EntitlementError, UsageError

    client = ctx.get_client()
    try:
        resp = client.post(
            "/v1/deployments/deploy-intents/status", json={"intent_token": intent_token}
        )
    except EntitlementError as e:
        # The status endpoint checks nothing beyond auth + token↔org
        # binding, so an EntitlementError here IS the wrong-org 403. The
        # class-default "re-login with live scope" remediation would
        # mislead — name the actual fix (R7).
        raise KeelError(
            str(e),
            error_code="deploy_intent_wrong_org",
            exit_code=6,
            suggestion=(
                "This session is authenticated to a different Keel org than "
                "the one that minted the deploy link. Mint a fresh link from "
                "THIS session (`keel_live_deploy` with preview=True returns "
                "`handoff_url` + `deploy_intent.intent_token`), or re-login "
                "as the org that owns the strategy and retry."
            ),
        ) from e
    except UsageError as e:
        # 400: tampered / truncated / not-a-deploy-link token (server
        # remediation text rides the message).
        raise KeelError(
            str(e),
            error_code="deploy_intent_invalid",
            exit_code=7,
            suggestion=(
                "The intent token failed verification (truncated, altered, or "
                "not a deploy link). Mint a fresh one: `keel_live_deploy` with "
                "preview=True returns `handoff_url` and "
                "`deploy_intent.intent_token`."
            ),
        ) from e

    status = resp.get("status") if isinstance(resp, dict) else None
    if status not in {"pending", "completed", "expired"}:
        # One exact contract; an unknown shape is an error, never guessed at.
        raise KeelError(
            f"Unexpected deploy-intent status response: {resp!r}",
            error_code="deploy_intent_status_unexpected",
            exit_code=1,
            retryable=True,
            suggestion=(
                "The server returned an unknown handoff status shape — retry "
                "once; if it persists the API and SDK versions have drifted "
                "(run `keel_connection_check`)."
            ),
        )

    handoff_state: dict[str, Any] = {
        "status": status,
        "intent_id": resp.get("intent_id"),
        "strategy_id": resp.get("strategy_id") or strategy_id,
        "expires_at": resp.get("expires_at"),
    }
    extra: dict[str, Any] = {"handoff_state": handoff_state}

    if status == "completed":
        deployment_id = resp.get("deployment_id")
        handoff_state["deployment_id"] = deployment_id
        handoff_state["deployment_status"] = resp.get("deployment_status")
        extra["note"] = (
            "The human completed the handoff — the strategy is deployed. "
            "No browser return needed; monitor it from here."
        )
        extra["next_action"] = {
            "tool": "keel_live_monitor",
            "args": {"deployment_id": deployment_id} if deployment_id else {},
            "reason": "Inspect the running deployment (status, evaluations, orders).",
        }
        hero = app_url_for("live", deployment_id, ctx) if deployment_id else f"{ctx.app_url}/live"
        return OutcomeResult(run_id=deployment_id, hero_url=hero, share_url=None, extra=extra)

    if status == "expired":
        handoff_state["remediation"] = resp.get("remediation") or (
            "This deploy link has expired (links live for up to 1 hour). "
            "Mint a fresh one and hand it to the user again."
        )
        extra["next_action"] = {
            "tool": "keel_live_deploy",
            "args": {"strategy_id": handoff_state["strategy_id"], "preview": True},
            "reason": (
                "The link lapsed unused (≤1h lifetime). A fresh preview mints "
                "a new handoff_url + intent token to hand to the user."
            ),
        }
        return OutcomeResult(run_id=None, hero_url=None, share_url=None, extra=extra)

    # pending — the link is live and the human hasn't finished yet.
    extra["note"] = (
        "The human hasn't completed the handoff yet (the link is still "
        "live). Poll this same call again in a bit — or check "
        "`keel_accounts_list` to see whether an account got linked mid-flow."
    )
    extra["next_action"] = {
        "tool": "keel_live_deploy",
        "args": {"strategy_id": handoff_state["strategy_id"], "intent_token": intent_token},
        "reason": "Re-poll the handoff status; it flips to 'completed' when the human finishes.",
    }
    return OutcomeResult(run_id=None, hero_url=None, share_url=None, extra=extra)


def _org_has_no_accounts(ctx: ToolContext) -> bool:
    """True only when the org's account list is verifiably empty.

    Any fetch failure returns False — the caller then raises its normal
    error; we never claim "no linked account" on a guess.

    The probe counts exchange accounts only (paper-trading-v2 S06 §3.5.1,
    PT2-16): it asks for ``capital_class=real``, so an org whose only account
    is a paper one still gets the unlinked-account handoff.
    """
    try:
        result = ctx.get_client().get("/v1/accounts", limit=1, capital_class="real")
    except Exception:  # noqa: BLE001 — check is advisory; caller keeps its own error
        return False
    if isinstance(result, dict):
        data = result.get("data")
        if isinstance(data, list):
            return len(data) == 0
    if isinstance(result, list):
        return len(result) == 0
    return False


def _owner_is_wallet() -> bool:
    from keel.config import load_config

    return load_config().selected_owner == "wallet"


_DIRECT_PREVIEW = "/v1/deployments/preview/direct"
_SIZING_FIELDS = (
    "account_value_usd",
    "max_leverage",
    "max_leverage_source",
    "max_notional_usd",
    "limits",
    "running_deployment_id",
    "running_strategy_id",
)


def _confirmation_fields(args: dict, sized: dict, blocked: dict | None) -> dict[str, Any]:
    """The token and the call that uses it, or what stops the deploy."""
    from keel.permissions import read_arm_status

    from .live_control import OWNER_STEPS

    if blocked:
        return {
            "blocked_by": {**blocked, "next_step": OWNER_STEPS.get(blocked.get("code"))},
            "confirmation_token": None,
        }
    token = sized["confirmation_token"]
    carried = ("strategy_id", "account_id", "schedule", "first_run")
    arm = read_arm_status()
    return {
        "confirmation_token": token,
        "confirmation_expires_at": sized.get("confirmation_expires_at"),
        **({} if arm.armed else {"local_guard": f"{arm.reason} {GUARD_NOTE}"}),
        "next_action": {
            "tool": "keel_live_deploy",
            "args": {
                **{k: args[k] for k in carried if args.get(k)},
                "direct": True,
                "preview": False,
                "confirmation_token": token,
            },
            "reason": (
                "After the person agrees to this preview, this call starts the strategy and "
                "places real orders. The token works once, for this exact request."
            ),
        },
    }


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    strategy_id = (args.get("strategy_id") or "").strip()
    account_id = (args.get("account_id") or "").strip()
    preview = bool(args.get("preview", True))
    schedule = _schedule_value(args.get("schedule"))
    token = (args.get("confirmation_token") or "").strip() or None
    intent_token = (args.get("intent_token") or "").strip() or None
    direct: bool | None = args.get("direct")

    if not strategy_id:
        raise KeelError(
            "Missing required `strategy_id` argument.",
            error_code="missing_strategy_id",
            exit_code=2,
            suggestion="Pass strategy_id positional (CLI) or {strategy_id: ...} (MCP).",
        )

    # ── Handoff status poll (spec 03 R6) ──────────────────────────────
    # `intent_token` + preview phase = the resume path of a handoff
    # envelope: a pure status read. Runs BEFORE both the default handoff
    # and the direct path — the whole point of the handoff is that no
    # account is linked yet, and it works on every surface.
    if preview and intent_token:
        return _poll_intent_status(intent_token, strategy_id=strategy_id, ctx=ctx)

    from keel.hosting import is_hosted

    from ._handoff import deploy_web_handoff

    def web_handoff() -> KeelError:
        return deploy_web_handoff(blocked_action="live_deploy", strategy_id=strategy_id, ctx=ctx)

    if is_hosted():
        # A chat host's connection never places orders; keel-api refuses its token as well.
        if direct:
            raise KeelError(
                "From this connection, going live is done in the Keel web app: call "
                "`keel_live_deploy` without `direct` for the link.",
                error_code="direct_deploy_disabled",
                exit_code=2,
                suggestion="Leave `direct` out and open the returned `action_url`.",
            )
        raise web_handoff()

    wallet_owner = _owner_is_wallet()
    if direct is False and not wallet_owner:
        raise web_handoff()
    if direct is None and not wallet_owner and (not account_id or not (preview or token)):
        raise web_handoff()
    if not preview and token and direct is not True:
        # The one call that places orders says so; the CLI's own confirmation keys on it.
        raise KeelError(
            "Starting real orders from here takes `direct=true`.",
            error_code="direct_required",
            exit_code=2,
            suggestion="Repeat the call with `direct=true` and the same confirmation_token.",
        )

    if not account_id and wallet_owner:
        raise KeelError(
            "Missing required `account_id` argument.",
            error_code="missing_account_id",
            exit_code=2,
            suggestion=(
                "`keel_accounts_list` lists this wallet's Hyperliquid accounts; "
                "`keel_accounts_connect` connects one."
            ),
        )
    if not account_id:
        # No account_id given. If the org genuinely has NO linked account,
        # this is not an agent usage error — it's the human account-linking
        # wall (spec 03 R1): emit the shared handoff envelope instead of
        # telling the agent to pick from an empty list. If accounts exist
        # (or the check itself fails), the classic usage error stands.
        if _org_has_no_accounts(ctx):
            from ._handoff import unlinked_account_handoff

            raise unlinked_account_handoff(
                blocked_action="live_deploy",
                strategy_id=strategy_id,
                ctx=ctx,
            )
        raise KeelError(
            "Missing required `account_id` argument.",
            error_code="missing_account_id",
            exit_code=2,
            suggestion=(
                "Call `keel_accounts_list` first to pick an account_id, or "
                "`keel_accounts_connect` to connect one."
            ),
        )

    client = ctx.get_client()
    # The token confirms exactly this body, so the preview and the deploy build it once, here.
    # D-09 (founder 2026-12-16, "default to trade now and not wait for the rebalance"): `start_now`, default now.
    body: dict[str, Any] = {
        "strategy_id": strategy_id,
        "account_id": account_id,
        **({"schedule": schedule} if schedule else {}),
        "start_now": args.get("first_run") != "next_scheduled_run",
    }
    from .live_control import owner_refusal

    sized: Any = None
    if preview and direct is None and not wallet_owner:
        # Asked before anything local moves: a login without the live scope gets
        # today's web app link, with no local edit pushed on the way.
        try:
            sized = client.post(_DIRECT_PREVIEW, json=body)
        except EntitlementError as e:
            raise (owner_refusal(e) or web_handoff()) from e
        except KeelError:
            sized = None  # the push below may be what fixes it; asked again after it

    # ── Write-through guard (spec 08 R2) ──────────────────────────────
    # Deploys reference SERVER HEAD. A deploy must never reference a
    # strategy whose local working copy is silently ahead. Preview phase:
    # local-ahead → push first by default (write-through), then preview
    # the pushed state; `auto_push=False` opts out (raises `local_ahead`).
    # A true conflict (server moved too) always stops — never forces.
    from ._sync_guard import write_through_guard

    sync_note: str | None = None
    if preview:
        push_result = write_through_guard(
            args,
            strategy_id=strategy_id,
            action="live-deploy preview",
            default_message="Auto-push before live deploy",
        )
        if push_result is not None and push_result.get("status") == "pushed":
            sized = None  # the version previewed is no longer the one that would deploy
            pushed_seq = push_result.get("sequence")
            pushed_commit = push_result.get("commit_id")
            commit_str = f", commit_id={pushed_commit}" if pushed_commit else ""
            sync_note = (
                f"Local was ahead — auto-pushed (sequence={pushed_seq}"
                f"{commit_str}) so the preview reflects your local edits. "
                "The deploy will run this new server HEAD."
            )

    # The confirming call only: the token (keel-api checks it), then nothing edited
    # since the preview, then this machine's own guard. A preview needs none of them.
    if not preview:
        if token is None:
            raise KeelError(
                "Actual live deploy requires a confirmation_token from a preview.",
                error_code="missing_confirmation_token",
                exit_code=2,
                suggestion=(
                    "Call `keel_live_deploy` with `preview=true`, show the preview to the "
                    "person, then call again with `preview=false`, `direct=true` and the "
                    "returned `confirmation_token`."
                ),
            )
        # Check-only: if local moved AFTER the preview, pushing now would
        # deploy something the user never previewed. Stop and require a
        # fresh preview instead (which write-throughs by default).
        write_through_guard(
            args,
            strategy_id=strategy_id,
            action="live deploy",
            default_message="Auto-push before live deploy",
            check_only=True,
            check_only_suggestion=(
                "Local edits appeared after the preview. Re-run "
                "`keel_live_deploy` with `preview=True` — it pushes local "
                "edits by default and issues a fresh confirmation_token "
                "for what will actually deploy."
            ),
        )
        from keel.permissions import assert_armed_for_account

        assert_armed_for_account(account_id)

    if preview:
        try:
            if sized is None:
                sized = client.post(_DIRECT_PREVIEW, json=body)
            preview_data = client.post("/v1/deployments/preview", json={"strategy_id": strategy_id})
        except EntitlementError as e:
            refusal = owner_refusal(e)
            if refusal is not None:
                raise refusal from e
            raise _live_wall_handoff(
                e, blocked_action="live_deploy", strategy_id=strategy_id, ctx=ctx
            ) from e
        except NotFoundError as e:
            if "account not found" in str(e).lower() and not wallet_owner:
                from ._handoff import unlinked_account_handoff

                raise unlinked_account_handoff(
                    blocked_action="live_deploy", strategy_id=strategy_id, ctx=ctx, detail=str(e)
                ) from e
            raise
        except KeelError as e:
            raise (owner_refusal(e) or e) from None
        blocked = sized.get("blocked_by") if isinstance(sized, dict) else None
        token = sized.get("confirmation_token") if isinstance(sized, dict) else None
        if not token and not blocked:
            raise KeelError(
                "Keel answered the preview without a confirmation.",
                error_code="unexpected_response",
                suggestion="Run the preview again; if it repeats, update keel-trade.",
            )
        extra: dict[str, Any] = {}
        if sync_note:
            extra["sync_note"] = sync_note

        # Deploy-intent deep link (spec 03 R2): the preview additionally
        # returns `handoff_url` — a signed, short-lived link into the
        # standalone handoff flow, prefilled with server-computed sizing.
        # Best-effort (older APIs / missing scope → omitted); NEVER minted
        # on the listed directory profile (mint_deploy_intent gates it).
        from ._handoff import mint_deploy_intent

        intent = None if wallet_owner else mint_deploy_intent(ctx, strategy_id)
        if intent:
            extra["handoff_url"] = intent["handoff_url"]
            extra["deploy_intent"] = {
                "intent_token": intent.get("intent_token"),
                "expires_at": intent.get("expires_at"),
                "suggested_config": intent.get("suggested_config"),
            }
            # X9 (Q-9639): the size that respects the backtest's minimum, in words, when the service served it
            # (`sizing_with_minimum`; absent, the answer is today's).
            from ._paper_book import go_live_sizing_words

            sizing = go_live_sizing_words(intent.get("suggested_config"))
            if sizing:
                extra["deploy_intent"]["sizing_words"] = sizing

        # Deploy-preflight card (spec 06 R2 — full/unlisted profile
        # only; this tool never registers on the listed profile and the
        # policy scan proves the card's absence there). Render-only:
        # the card shows the server-computed sizing + estimates already
        # in this envelope. The preview has no hero_url, so the plain
        # URL fallback line (non-negotiable, R2) is set explicitly.
        from ._render import card_render_block

        _preflight_fallback = extra.get("handoff_url") or app_url_for("strategy", strategy_id, ctx)
        extra["render"] = card_render_block("preflight", fallback_url=_preflight_fallback, ctx=ctx)
        extra["url_line"] = f"View in Keel: {_preflight_fallback}"
        return OutcomeResult(
            run_id=None,
            hero_url=None,
            share_url=None,
            extra={
                **extra,
                "preview": {
                    "strategy_id": strategy_id,
                    "account_id": account_id,
                    "schedule": schedule,
                    "derived_schedule": (preview_data or {}).get("derived_schedule")
                    if isinstance(preview_data, dict)
                    else None,
                    "weights": (preview_data or {}).get("weights")
                    if isinstance(preview_data, dict)
                    else None,
                    "est_slippage": (preview_data or {}).get("est_slippage")
                    if isinstance(preview_data, dict)
                    else None,
                    "est_fees": (preview_data or {}).get("est_fees")
                    if isinstance(preview_data, dict)
                    else None,
                    # The pinned known issues (04-R34): non-empty means the
                    # deploy itself will be refused until the strategy is
                    # upgraded (D-42), so the agent can tell before acting.
                    "known_issues": (preview_data or {}).get("known_issues") or []
                    if isinstance(preview_data, dict)
                    else [],
                    "raw": preview_data,
                },
                # keel-api's own numbers: what the strategy can hold, against the owner's limit.
                "sizing": {k: sized.get(k) for k in _SIZING_FIELDS},
                **_confirmation_fields(args, sized, blocked),
            },
        )

    # Actual deploy.
    if intent_token:
        # Telemetry-only handoff attribution (spec 03 R2/R6): a valid token
        # bound to this exact strategy+org makes the server emit
        # `handoff_completed`; an invalid/expired/mismatched token is logged
        # server-side and never fails the deploy.
        body["intent_token"] = intent_token
    try:
        # One key per confirmation: the same call again after a lost answer
        # returns the deployment it started, never a second one.
        result = client.post(
            "/v1/deployments",
            json={**body, "confirmation_token": token},
            headers={"Idempotency-Key": f"live-{hashlib.sha256(token.encode()).hexdigest()}"},
        )
    except EntitlementError as e:
        refusal = owner_refusal(e)
        if refusal is not None:
            raise refusal from e
        raise _live_wall_handoff(
            e, blocked_action="live_deploy", strategy_id=strategy_id, ctx=ctx
        ) from e
    except ConflictError as e:
        # hip3-markets S06 §5.5.5 (HM-30, CS-75): every agent or token start of
        # a builder dex, and the unified-account consent or acknowledgment it
        # needs, is the web app's; relay the server's sentence and link.
        from ._handoff import builder_dex_start_handoff

        handoff = builder_dex_start_handoff(
            e.detail,
            blocked_action="live_deploy",
            retry_call={"tool": "keel_live_monitor", "args": {}},
            direct_next=True,
            message=str(e),
        )
        if handoff is not None:
            raise handoff from e
        raise (owner_refusal(e) or e) from None
    except NotFoundError as e:
        # keel-api: NotFoundError("account", id) → detail "account not
        # found: <id>". The account either was never linked or is gone —
        # a human wall, not a retryable agent error. Strategy-not-found
        # stays a plain NotFoundError.
        if "account not found" in str(e).lower() and not wallet_owner:
            from ._handoff import unlinked_account_handoff

            raise unlinked_account_handoff(
                blocked_action="live_deploy",
                strategy_id=strategy_id,
                ctx=ctx,
                detail=str(e),
            ) from e
        raise
    except KeelError as e:
        # D-42: a strategy pinning a known-issue component is refused until it
        # is upgraded — no parameter of this tool overrides it (04-R34).
        from ._known_issue import known_issue_refusal

        refusal = known_issue_refusal(e, strategy_id=strategy_id)
        if refusal is not None:
            raise refusal from e
        raise
    deployment_id = None
    if isinstance(result, dict):
        deployment_id = result.get("deployment_id") or result.get("id")

    hero_url = app_url_for("live", deployment_id, ctx) if deployment_id else f"{ctx.app_url}/live"
    # The deploy's `quota` (the last live slot taken, doc 07 §5) is projected
    # like every quota block — keel-api's `higher_plans` carries the other
    # plans' limits, which no agent surface relays (founder Q1).
    deployment = (
        {k: v for k, v in result.items() if k != "quota"} if isinstance(result, dict) else result
    )
    extra: dict[str, Any] = {"deployment": deployment}
    if isinstance(result, dict):
        from .backtest_run import served_quota_fields

        extra.update(served_quota_fields(result.get("quota")))
    # Quota visibility (spec 04 R5): the deploy response carries `remaining`
    # counters (e.g. {"live_slots": 0}) ONLY when remaining capacity is
    # strictly below 20% of the plan cap. Surface it top-level so agents can
    # plan ahead of the wall — numbers only, no upsell language.
    if isinstance(result, dict) and result.get("remaining"):
        extra["remaining"] = result["remaining"]
    from .live_control import carries_run_block, run_block

    if carries_run_block(result):
        # RF-80.4: a new deployment trades at once; the run it requested.
        extra["run"] = run_block(result)
    return OutcomeResult(
        run_id=deployment_id,
        hero_url=hero_url,
        share_url=None,
        extra=extra,
    )


LIVE_DEPLOY = register(
    OutcomeTool(
        name="keel_live_deploy",
        required_action="runner.create",
        rate_tier="live",
        cli_path=("live", "deploy"),
        toolset="live-write",
        # grounded-in: agentic-finance/specs/08-operation.md (Live) + this module's docstring;
        # specs/03-golive-handoff-mobile.md for the web handoff.
        description=(
            "Go live with a strategy on a Hyperliquid account: real orders, real money. Two ways. "
            "From here, when this login has the live scope: pass `account_id` (from "
            "`keel_accounts_list`; `keel_accounts_connect` connects one). The first call previews and "
            "starts nothing: it returns Keel's own sizing (the most the strategy can hold on this "
            "account), the owner's live trading limit, what blocks it if anything does, and a "
            "`confirmation_token`. After the person agrees, call again with `direct=true`, "
            "`preview=false` and that token to start it. The limit and Keel's terms are set by the "
            "account's owner, never by this tool. "
            "In the Keel WEB APP: without `account_id`, without the live scope, or with "
            "`direct=false`, it returns a handoff (`code=handoff_required`) whose `action_url` opens "
            "the web deploy flow, where the person picks the account, reviews the sizing and starts "
            "it. Calling with `intent_token` (from the handoff's `resume.token`) returns "
            "`handoff_state` (pending|completed|expired). "
            "`keel_live_monitor` watches a running deployment and `keel_live_control` stops it. "
            "Do NOT use to update an already-deployed strategy to a new version: use "
            "`keel_live_update`."
        ),
        input_schema={
            "type": "object",
            # `account_id` is enforced by the HANDLER, not the schema
            # (spec 03 R1): an org with zero linked accounts must receive
            # the account-linking handoff envelope — a schema-required
            # arg would stop that call at the adapter pre-flight with a
            # generic usage error and dead-end the path to live.
            "required": ["strategy_id"],
            "properties": {
                "strategy_id": {
                    "type": "string",
                    "description": "Strategy to deploy. From `keel_strategy_search`.",
                },
                "account_id": {
                    "type": "string",
                    "description": (
                        "Hyperliquid trading account. From `keel_accounts_list`. "
                        "Needed to go live from here; without it the web app link is returned."
                    ),
                },
                "direct": {
                    "type": "boolean",
                    "description": (
                        "True starts the strategy from here instead of the web app, and is required "
                        "with `preview=false`. False always returns the web app link. Omitted: a "
                        "preview when `account_id` is given and this login has the live scope, else "
                        "the web app link. A hosted connector always gets the link."
                    ),
                },
                "preview": {
                    "type": "boolean",
                    "default": True,
                    "description": (
                        "True (default): return the preview and its confirmation_token; nothing "
                        "starts. False, with `direct=true` and the token: start it."
                    ),
                },
                "confirmation_token": {
                    "type": "string",
                    "description": (
                        "The token the preview returned: good once, for ten minutes, for the "
                        "same strategy version, account, schedule and first_run. Required with "
                        "`preview=false`."
                    ),
                },
                "schedule": {
                    "type": "string",
                    "description": ("Optional cron expression overriding the strategy's schedule."),
                },
                "first_run": {
                    "type": "string",
                    "enum": ["now", "next_scheduled_run"],
                    "description": (
                        "When the first run is; pass the same value to the preview and the start. Omitted or "
                        "`now`: at once, on the latest closed bar's signal (the web deploy flow's default). "
                        "`next_scheduled_run`: at the strategy's next scheduled run."
                    ),
                },
                "intent_token": {
                    "type": "string",
                    "description": (
                        "Deploy-intent token from a handoff envelope's "
                        "`resume.token` (or an earlier preview's "
                        "`deploy_intent.intent_token`). With `preview=true` "
                        "(default) the call becomes a pure status poll: it "
                        "returns `handoff_state` (pending|completed|expired) "
                        "for that handoff link instead of running a preview — "
                        "'completed' includes the deployment_id, so the agent "
                        "observes the human finishing the flow without any "
                        "browser return. With `preview=false` it rides along "
                        "the actual deploy for handoff attribution (telemetry "
                        "only; never fails the deploy)."
                    ),
                },
                "auto_push": {
                    "type": "boolean",
                    "default": True,
                    "description": (
                        "Write-through default (true): if the strategy is "
                        "checked out locally with unpushed edits, the preview "
                        "pushes them first so the deploy references what you "
                        "actually have. Set false to opt out — local-ahead "
                        "then raises `local_ahead`. Conflicts (server moved "
                        "too) always stop regardless."
                    ),
                },
                "push_message": {
                    "type": "string",
                    "description": (
                        "Commit message when the preview's write-through guard "
                        "pushes local edits. Defaults to 'Auto-push before "
                        "live deploy'."
                    ),
                },
            },
        },
        annotations={
            "title": "Deploy Strategy Live",
            "readOnlyHint": False,
            "destructiveHint": True,
            "idempotentHint": False,
            "openWorldHint": True,
        },
        handler=_handler,
        confirm_in_cli=True,
    )
)
