"""`keel_backtest_cancel` — stop a backtest that has not finished (tool spec §14: the route exists, the tool did not).

Level 1, on every surface: the CLI, the local server and, since Q-11050 (tool spec §14's second hosted batch), the
hosted connector (``_toolsets.LISTED_LEVEL1_TOOLS``; the connector holds ``backtest.cancel``).
``POST /v1/backtests/{id}/cancel`` (keel-api, Q-1220) decides by who holds the run:

* queued: no worker holds it, so it is cancelled at once and nothing ran (the run unit stays spent, the compute
  estimate is returned);
* running: the worker is asked to stop, and does so at its next phase boundary; it may still complete if the ask
  landed after its last checkpoint;
* already asked: the same answer again;
* finished: refused, ``BACKTEST_ALREADY_TERMINAL``.

Destructive: it ends a run. The CLI asks to confirm.
"""

from __future__ import annotations

from typing import Any

from keel.api_path import seg
from keel.errors import ValidationError

from . import register
from ._base import Level1, OutcomeResult, OutcomeTool, ToolContext
from .open_in_app import app_url_for


#: The service's status → what it means for the caller, in one sentence each.
_WORDS = {
    "cancelled": "Cancelled. No worker had started it, so nothing ran.",
    "cancel_requested": (
        "Asked to stop. A worker is running it and stops at its next phase boundary; it may still complete if the "
        "ask landed after its last checkpoint. keel_backtest_watch shows where it ends."
    ),
}


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    backtest_id = (args.get("backtest_id") or "").strip()
    if not backtest_id:
        raise ValidationError("`keel_backtest_cancel` needs a `backtest_id`.")
    client = ctx.get_client()
    answer = client.post(f"/v1/backtests/{seg(backtest_id)}/cancel")
    answer = answer if isinstance(answer, dict) else {}
    status = str(answer.get("status") or "").lower()
    extra: dict[str, Any] = {
        "backtest_id": backtest_id,
        "status": status or "unknown",
        "summary": _WORDS.get(status, f"The run's status is {status or 'not stated'}."),
    }
    for key in ("cancel_requested_at", "cancelled_at", "error_message"):
        if answer.get(key) is not None:
            extra[key] = answer[key]
    hero_url = app_url_for("backtest", backtest_id, ctx)
    return OutcomeResult(run_id=backtest_id, hero_url=hero_url, share_url=None, extra=extra)


# grounded-in: keel-api POST /v1/backtests/{id}/cancel (Q-1220: queued, running, asked twice, finished); tool spec §14.
TOOL = register(
    OutcomeTool(
        name="keel_backtest_cancel",
        required_action="backtest.cancel",
        # Hosted (Q-11050): a stop, the class of keel_research_cancel (mutation).
        rate_tier="mutation",
        cli_path=("backtest", "cancel"),
        toolset="backtest",
        # The hosted copy (Q-11050): the same facts in fewer words, for the hosted description budget.
        # agent-surface-quality (spec 01 §3, lane K2): the same facts with when to use it (both directories ask for it).
        listed_description=(
            "Stops a backtest that is queued or running, before it finishes. Use this when the person asks to "
            "stop a run. Queued: cancelled at once, nothing ran. Running: it stops at its next phase boundary, "
            "or completes if asked after its last checkpoint. A finished run is refused; asking twice answers "
            "the same."
        ),
        description=(
            "Stops a backtest that is queued or running, before it finishes. Use this when the person asks to stop "
            "a run. Queued: cancelled at once, nothing ran. Running: the worker stops at its next phase boundary, "
            "or completes if the ask came after its last checkpoint. A finished run is refused "
            "(`BACKTEST_ALREADY_TERMINAL`). Asking twice answers the same."
        ),
        input_schema={
            "type": "object",
            "required": ["backtest_id"],
            "properties": {
                "backtest_id": {
                    "type": "string",
                    "x-cli-positional": True,
                    "description": "The run to stop: the `run_id` that `keel_backtest_run` returned.",
                },
            },
        },
        listed_input_schema={
            "type": "object",
            "required": ["backtest_id"],
            "properties": {
                "backtest_id": {
                    "type": "string",
                    "x-cli-positional": True,
                    "description": "The run to stop: the `run_id` that `keel_backtest_run` returned.",
                }
            },
        },
        annotations={
            "title": "Cancel Backtest",
            "readOnlyHint": False,
            "destructiveHint": True,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        handler=_handler,
        confirm_in_cli=True,
        # Exists only while level 1 is on; hosted through LISTED_LEVEL1_TOOLS (Q-11050).
        level1=Level1(),
    )
)
