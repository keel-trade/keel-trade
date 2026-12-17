"""`keel_strategy_delete` — hard-delete a strategy.

Replaces: `strategy_archive`, `strategy_discard`.

Calls `DELETE /v1/strategies/{id}` — destructive, non-idempotent.
Workspace artifacts on disk are NOT touched; clean those up locally
if needed.

Do NOT use to stop a live deployment — call `keel_live_control` with
action=stop.
"""

from __future__ import annotations

import re
from typing import Any

from keel.api_path import seg
from keel.errors import KeelError, NotFoundError

from . import register
from ._base import OutcomeResult, OutcomeTool, ToolContext
from ._surface_hints import tool_ref


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    strategy_id: str = (args.get("strategy_id") or "").strip()
    if not strategy_id:
        raise KeelError(
            "Missing required `strategy_id`.",
            error_code="missing_strategy_id",
            exit_code=2,
            suggestion=(
                "Pass the strategy id explicitly (e.g. `keel_strategy_delete "
                "strategy_id=str_abc`). Find ids via `keel_strategy_search`. "
                "If you just want to drop the LOCAL workspace and leave the "
                "server strategy intact, use `keel_strategy_discard` instead."
            ),
        )

    client = ctx.get_client()
    try:
        client.delete(f"/v1/strategies/{seg(strategy_id)}")
    except NotFoundError:
        raise NotFoundError(
            f"Strategy not found: {strategy_id}",
            suggestion=f"{tool_ref('keel_strategy_search')} lists the available strategies.",
        )
    except KeelError as e:
        _no_raw_archive_route(e, strategy_id)
        raise
    except Exception as e:  # noqa: BLE001
        raise KeelError(
            f"Failed to delete strategy {strategy_id}: {e}",
            suggestion=(
                "If the strategy has an active live deployment or queued "
                "backtest, the server rejects delete. Stop the deployment "
                "(`keel_live_control` with action='stop') and wait for "
                "in-flight backtests, then retry. Otherwise run `keel_connection_check`."
            ),
        )

    extra: dict[str, Any] = {"strategy_id": strategy_id, "deleted": True}

    return OutcomeResult(
        run_id=strategy_id,
        hero_url=f"{ctx.app_url}/strategies",
        share_url=None,
        extra=extra,
    )


#: keel-api's delete refusals for a strategy whose history the platform keeps; each names a raw
#: `POST /v1/strategies/{id}/archive`, a route no Keel tool makes (round 3b, lane R3b-H).
_ARCHIVE_INSTEAD_CODES = frozenset(
    {"STRATEGY_DELETE_RETAINED_HISTORY", "STRATEGY_DELETE_REFERENCED"}
)
_RAW_ARCHIVE = re.compile(
    r"Archive it instead [—-] POST /v1/strategies/\S+/archive"
    r"(?: moves it to ARCHIVED and out of your active list)?"
)


def _no_raw_archive_route(err: KeelError, strategy_id: str) -> None:
    """Level 1 only: the refusal says plainly that no Keel tool archives a strategy and where it is archived (its card
    on the Keel web app's strategies page), with `keel_app_link` as the next call, in place of the raw route. Off, the
    refusal is today's, word for word."""
    detail = err.detail if isinstance(getattr(err, "detail", None), dict) else {}
    code = detail.get("code") if isinstance(detail.get("code"), str) else err.error_code
    if code not in _ARCHIVE_INSTEAD_CODES:
        return
    from ._toolsets import level1_on

    if not level1_on():
        return
    said = str(err.args[0]) if err.args else ""
    err.args = (
        _RAW_ARCHIVE.sub(
            "No Keel tool archives a strategy; it is archived from its card on the Keel web app's strategies page, "
            "which moves it to ARCHIVED and out of the active list",
            said,
        ),
        *err.args[1:],
    )
    err.recovery_tool = "keel_app_link"
    err.recovery_tool_args = {"id": strategy_id}
    err.suggestion = (
        "No Keel tool archives a strategy: it is archived in the Keel web app, from its card on the strategies page; "
        "keel_app_link returns the link."
    )


#: Q-9642 (level 1, the CLI and the local server): today's description with `keel_live_control`, which the default
#: local server does not list, replaced by where live deployments are stopped.
_LEVEL1_DESCRIPTION = (
    "Hard-delete a strategy on the platform — IRREVERSIBLE. Once "
    "deleted, the strategy_id can't be reused and its entire version "
    "history is gone. Prefer recovery over deletion: to undo a bad "
    "edit use `keel_strategy_restore` (history is preserved), and to drop "
    "only the LOCAL working copy use `keel_strategy_discard`. "
    "Reach for delete only when the user explicitly wants the strategy "
    "gone for good. Local workspace files are NOT removed — clean "
    "those up separately. "
    "It does not stop a live deployment: live deployments are started and changed in the Keel web app or by the opt-in live tools. "
    "Do NOT use to remove a local workspace — call "
    "`keel_strategy_discard`."
)

STRATEGY_DELETE = register(
    OutcomeTool(
        name="keel_strategy_delete",
        level1_description=_LEVEL1_DESCRIPTION,
        required_action="strategy.delete",
        rate_tier="mutation",
        cli_path=("strategy", "delete"),
        toolset="backtest",
        # grounded-in: system/chat/collaboration.md:86 (recovery is a change
        # operation — search/restore first, don't delete; deleting silently
        # drops work).
        description=(
            "Hard-delete a strategy on the platform — IRREVERSIBLE. Once "
            "deleted, the strategy_id can't be reused and its entire version "
            "history is gone. Prefer recovery over deletion: to undo a bad "
            "edit use `keel_strategy_restore` (history is preserved), to drop "
            "only the LOCAL working copy use `keel_strategy_discard`, and to "
            "stop a live deployment use `keel_live_control` with action=stop. "
            "Reach for delete only when the user explicitly wants the strategy "
            "gone for good. Local workspace files are NOT removed — clean "
            "those up separately. "
            "Do NOT use to stop a live deployment — call `keel_live_control` "
            "with action=stop. "
            "Do NOT use to remove a local workspace — call "
            "`keel_strategy_discard`."
        ),
        input_schema={
            "type": "object",
            "required": ["strategy_id"],
            "properties": {
                "strategy_id": {
                    "type": "string",
                    "x-cli-positional": True,
                    "description": "Strategy id to delete.",
                },
            },
        },
        annotations={
            "title": "Delete Strategy",
            "readOnlyHint": False,
            "destructiveHint": True,
            "idempotentHint": False,
            "openWorldHint": False,
        },
        handler=_handler,
        confirm_in_cli=True,
    )
)
