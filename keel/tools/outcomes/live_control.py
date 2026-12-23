"""`keel_live_control` — pause / resume / stop / trigger a live deployment.

Per spec §4 #14: the destructive control surface for live deployments.
One tool, one `action` enum, one positional `deployment_id`. Always
routes through host confirmation via `destructiveHint=true`.

Every action here operates on a deployment that already runs. `pause` and
`stop` need nothing but the live scope: no limit, no terms, no payment. `resume`
and `trigger` can add exposure, so keel-api checks the owner's live limit first
(agentic-finance spec 08). A stop ends trading; it closes nothing, so its
answer reports the account's positions and the orders not yet finished, each
from its own read, and says so when either could not be read.

Routes used (verified against the API live router):
  - pause   → POST   /v1/deployments/{id}/pause
  - resume  → POST   /v1/deployments/{id}/resume
  - stop    → DELETE /v1/deployments/{id}
  - trigger → POST   /v1/deployments/{id}/trigger

Do NOT use to go live / deploy a new strategy — call `keel_live_deploy`. Do NOT use to read state — call
`keel_live_monitor` instead.
"""

from __future__ import annotations

from keel.api_path import seg
from keel.errors import EntitlementError, KeelError, NotFoundError, ValidationError

from . import register
from ._base import OutcomeResult, OutcomeTool, ToolContext
from .open_in_app import app_url_for


# action → (method, path-suffix)
_ACTIONS: dict[str, tuple[str, str]] = {
    "pause": ("POST", "/pause"),
    "resume": ("POST", "/resume"),
    "stop": ("DELETE", ""),
    "trigger": ("POST", "/trigger"),
}


#: What to do about keel-api's refusals of a direct live start (its ``live_direct`` codes), by code. The web app's
#: own flow needs no limit, so a person always has that way.
OWNER_STEPS: dict[str, str] = {
    "live_limits_unset": (
        "The account's owner sets a live trading limit: a person on the Keel web app's Agents page, a wallet with "
        "`keel live limits set`. An API key or CLI login cannot. A person can instead go live in the Keel web app: "
        "`keel_live_deploy` with `direct=false` returns the link."
    ),
    "live_limit_exceeded": (
        "A lower leverage cap in the strategy, a smaller balance or a higher limit fits it. Only the account's owner "
        "raises the limit: a person on the Keel web app's Agents page, a wallet with `keel live limits set`."
    ),
    "terms_required": (
        "The account's owner reads and accepts Keel's current terms: a person on the Keel web app's Agents page, a "
        "wallet with `keel live terms show`, then `keel live terms accept`. An API key or CLI login cannot."
    ),
    "present_required": (
        "This login only goes live in the Keel web app: `keel_live_deploy` with `direct=false` returns the link."
    ),
    "live_confirmation_required": (
        "`keel_live_deploy` with `preview=true` returns a new sizing and a new token, good for that request only."
    ),
    "live_book_changed": (
        "Another live strategy changed at the same moment. `keel_live_deploy` with `preview=true` returns the sizing "
        "as it is now."
    ),
    "account_value_unavailable": "Hyperliquid's balance could not be read just now, and nothing started. The same call works once it can be.",
}


def owner_refusal(err: KeelError) -> KeelError | None:
    """keel-api's coded refusal of a direct live start, with its own words, code and next step; None for any other.

    A missing live scope is not one: it keeps the sign-in handoff."""
    detail = err.detail if isinstance(err.detail, dict) else {}
    code = detail.get("code")
    if code not in OWNER_STEPS:
        return None
    refusal = KeelError(str(err), error_code=code, exit_code=6, suggestion=OWNER_STEPS[code])
    refusal.detail = detail
    return refusal


#: Order states nothing more happens to. Any other word, one this version does not know included, is reported as
#: not finished.
_FINISHED_ORDERS = frozenset(
    {
        "FILLED",
        "REJECTED",
        "SKIPPED",
        "SKIPPED_MIN_NOTIONAL",
        "PRESUMED_DEAD",
        "CANCELED",
        "ERROR",
    }
)


def _after_stop(client, deployment_id: str) -> dict:
    """What a stopped strategy leaves behind, read separately. The stop is already done: a read that fails says
    so and never reads as nothing left."""
    from ._paper_guard import AGENT_TELEMETRY_HEADERS

    deployment = f"/v1/deployments/{seg(deployment_id)}"

    def read(path: str, pick) -> tuple[list | None, str | None]:
        try:
            return pick(client.get(f"{deployment}/{path}", headers=AGENT_TELEMETRY_HEADERS)), None
        except Exception as e:  # noqa: BLE001 - reported in the answer; the stop itself succeeded
            return None, f"Could not be read ({getattr(e, 'error_code', type(e).__name__)})."

    positions, positions_error = read("positions", lambda body: list(body["perp_positions"]))
    orders, orders_error = read(
        "orders", lambda rows: [o for o in rows if o["status"] not in _FINISHED_ORDERS]
    )
    if positions is None:
        words = (
            "Trading stopped. The account's positions could not be read: check them on Hyperliquid."
        )
    elif positions:
        words = (
            f"Trading stopped. The account still holds {len(positions)} position(s): a stop closes "
            "nothing, so close them on Hyperliquid if they should not stay open."
        )
    else:
        words = "Trading stopped. The account holds no position."
    return {
        "positions": positions,
        "open_orders": orders,
        **({"positions_unread": positions_error} if positions_error else {}),
        **({"open_orders_unread": orders_error} if orders_error else {}),
        "note": words,
    }


def run_block(result: object) -> dict[str, str] | None:
    """The write's ``run: {request_id, status} | null`` (spec 02 §2.5, RF-80.4).

    With ``run.on_lifecycle_change`` on, a deploy, resume or restart writes its
    run request in the state change's transaction, so the book trades at once,
    and the route answers the request it wrote. Returned only as the route sent
    it, reduced to its two fields; an unknown shape raises rather than reading
    as "no run". The caller adds the key only when the route carried it, so
    with the switch off every envelope is exactly today's.
    """
    run = result.get("run") if isinstance(result, dict) else None
    if run is None:
        return None
    if (
        not isinstance(run, dict)
        or not isinstance(run.get("request_id"), str)
        or not isinstance(run.get("status"), str)
    ):
        raise KeelError(
            f"keel-api answered a run block outside its contract: {run!r}",
            error_code="unexpected_response",
            exit_code=1,
            suggestion="Read the deployment with `keel_live_monitor`; report the SDK version.",
        )
    return {"request_id": run["request_id"], "status": run["status"]}


def carries_run_block(result: object) -> bool:
    """Whether the route's answer carried a ``run`` key (null included)."""
    return isinstance(result, dict) and "run" in result


# Where the deployment ends up in lifecycle terms after each action.
_NEW_STATE: dict[str, str] = {
    "pause": "paused",
    "resume": "active",
    "stop": "stopped",
    "trigger": "rebalance_queued",
}


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    deployment_id = (args.get("deployment_id") or "").strip()
    action = (args.get("action") or "").strip()
    override = bool(args.get("override") or False)

    if not deployment_id:
        raise KeelError(
            "Missing required `deployment_id` argument.",
            error_code="missing_deployment_id",
            exit_code=2,
            suggestion="Pass deployment_id as the positional argument.",
        )
    if action not in _ACTIONS:
        raise ValidationError(
            f"Unknown action {action!r}. Valid actions: {sorted(_ACTIONS)}",
            suggestion=(
                f"Pass `action` as one of: {', '.join(sorted(_ACTIONS))}. "
                "Each maps to a specific live-deployment state transition."
            ),
        )
    if override and action != "trigger":
        # A-3 (2026-08-10): `override` re-runs a bar that already has a run
        # (the API mints a trigger_override_id past the idempotent dedup);
        # it means nothing on lifecycle actions, and silently accepting it
        # there would teach callers a flag that does nothing.
        raise ValidationError(
            "`override` is only meaningful with action='trigger'.",
            suggestion=(
                "Drop `override`, or use action='trigger' to force a re-run "
                "of a bar that already has a run."
            ),
        )

    # Second lock — `stop` and `trigger` mutate live state; require
    # local arming. `pause` and `resume` are arming-gated too because
    # they affect a real deployment's behavior.
    from keel.permissions import assert_armed_for_account

    assert_armed_for_account(None)  # no account_id in path; cross-account allowed

    method, suffix = _ACTIONS[action]
    path = f"/v1/deployments/{seg(deployment_id)}{suffix}"
    # A query parameter, never text in the path: the client refuses a path
    # carrying `?` (Q-3352).
    params = {"override": "true"} if override else {}

    client = ctx.get_client()
    try:
        if method == "POST":
            result = client.post(path, **params)
        elif method == "DELETE":
            result = client.delete(path, **params)
        else:  # pragma: no cover — _ACTIONS is closed
            raise KeelError(
                f"Internal error: unsupported method {method!r}.",
                error_code="internal_error",
                exit_code=1,
                suggestion=(
                    "This is a bug in the SDK — the action table is supposed to be "
                    "closed. Report it with the failing command + version "
                    "(`keel --version`)."
                ),
            )
    except EntitlementError as e:
        # Scope wall (spec 03 R1): controlling a live deployment without
        # the live scope is a human-consent handoff. Quota-shaped 403s
        # (unlikely here) map to the billing handoff with exact numbers.
        from ._handoff import live_scope_handoff, maybe_quota_handoff

        retry_call = {
            "tool": "keel_live_control",
            "args": {
                "deployment_id": deployment_id,
                "action": action,
                **({"override": True} if override else {}),
            },
        }
        refusal = owner_refusal(e)
        if refusal is not None:
            raise refusal from e
        handoff = maybe_quota_handoff(e, blocked_action="live_control", retry_call=retry_call)
        if handoff is None:
            handoff = live_scope_handoff(
                e,
                blocked_action="live_control",
                action_url=app_url_for("live", deployment_id, ctx),
                retry_call=retry_call,
            )
        raise handoff from e
    except NotFoundError as e:
        # The guard's paper arm (paper-trading-v2 S06 §3.6): the live routes
        # 404 a practice id with zero writes; one telemetry-marked detail
        # read names the paper run and keel_paper_control. Held with the
        # paper SDK (§3.11 item 1, PT2-28): read at call time, so a held
        # process answers HEAD's 404 with no extra read.
        from . import _toolsets

        if _toolsets.PAPER_SDK_RELEASED:
            from ._paper_guard import other_class_refusal

            refusal = other_class_refusal(client, deployment_id, this_class="real")
            if refusal is not None:
                raise refusal from e
        raise
    except KeelError as e:
        # D-42 / 04-R34: resuming a deployment whose commit pins a
        # known-issue component is refused (it stays PAUSED, its schedule
        # untouched) until the strategy is upgraded and the new version
        # deployed. No parameter here — `override` included — bypasses it.
        from ._known_issue import known_issue_refusal

        refusal = known_issue_refusal(e) or owner_refusal(e)
        if refusal is not None:
            raise refusal from e
        raise

    extra = {
        "action": action,
        "new_state": _NEW_STATE[action],
        "result": result,
    }
    if action == "resume" and carries_run_block(result):
        # RF-80.4: the resume trades at once; the run it requested.
        extra["run"] = run_block(result)
    if action == "stop":
        extra["after_stop"] = _after_stop(client, deployment_id)
    return OutcomeResult(
        run_id=deployment_id,
        hero_url=app_url_for("live", deployment_id, ctx),
        share_url=None,
        extra=extra,
    )


_LIVE_CONTROL_DESCRIPTION = (
    "Control an EXISTING live deployment: pause, resume, stop, or trigger a manual "
    "rebalance. It works on a deployment that is already live and does not start a new one. "
    "Always routes through host confirmation via `destructiveHint=true`: "
    "`stop` ends the deployment and closes no position: its answer lists what the "
    "account still holds and any order not finished. `pause`/`resume` toggle its "
    "schedule, `trigger` forces one immediate off-schedule rebalance. `resume` and "
    "`trigger` stay inside the owner's live trading limit; `pause` and `stop` need "
    "none. Get the "
    "`deployment_id` and current state from `keel_live_monitor` first. "
    "Do NOT use to go live / deploy a NEW strategy — call `keel_live_deploy`. "
    "Do NOT use to update a deployment to its strategy's newer version — call "
    "`keel_live_update`, which mints the web update handoff link. "
    "Do NOT use to read state — call `keel_live_monitor`."
)

LIVE_CONTROL = register(
    OutcomeTool(
        name="keel_live_control",
        required_action="runner.pause",
        rate_tier="live",
        cli_path=("live", "control"),
        toolset="live-write",
        # grounded-in: this module's docstring (what each action needs, and what a stop reports) + _ACTIONS/_NEW_STATE.
        description=_LIVE_CONTROL_DESCRIPTION,
        # The held touch-up (paper-trading-v2 S06 §3.6, §3.11 item 1):
        # published only while the paper SDK is released.
        paper_description=(
            _LIVE_CONTROL_DESCRIPTION + " It refuses a paper (simulated) run with invalid_target; "
            "`keel_paper_control` controls paper runs."
        ),
        input_schema={
            "type": "object",
            "required": ["deployment_id", "action"],
            "properties": {
                "deployment_id": {
                    "type": "string",
                    "description": "Deployment to control. From `keel_live_monitor`.",
                },
                "action": {
                    "type": "string",
                    "enum": sorted(_ACTIONS.keys()),
                    "description": (
                        "Lifecycle action: 'pause' (halt schedule), 'resume' "
                        "(re-enable schedule), 'stop' (terminate deployment), "
                        "'trigger' (force one immediate rebalance)."
                    ),
                },
                "override": {
                    "type": "boolean",
                    "description": (
                        "With action='trigger' only: force a re-run of a bar "
                        "that ALREADY has a run. Without it a re-trigger of an "
                        "evaluated bar is an idempotent no-op (the run dedup "
                        "wins); with it the API mints a trigger_override_id so "
                        "the new run persists alongside the original. Loosens "
                        "nothing else — authorization and LIVE status still "
                        "apply."
                    ),
                },
            },
        },
        annotations={
            "title": "Control Live Strategy",
            "readOnlyHint": False,
            "destructiveHint": True,
            "idempotentHint": False,
            "openWorldHint": True,
        },
        handler=_handler,
        confirm_in_cli=True,
    )
)
