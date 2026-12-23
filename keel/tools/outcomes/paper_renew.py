"""``keel paper renew``: the next paid month of a wallet's paper run (agentic-finance spec 08, "Paper").

``POST /v1/paper/{id}/renew`` ``{dry_run?}``. A wallet buys a paper run a month at a time and nothing renews by itself.
A renewal before the month ends follows it with no gap; one after it ends starts now. The service answers a renewal
asked for again within a day with the one already paid for, so repeating the command never pays twice.

A command for a terminal, not an MCP tool: it buys something. The payment is the client's (``keel.client``: the
configured wallet, within ``KEEL_X402_MAX_USD``). A run on a plan needs no renewal and the service refuses one.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from keel.api_path import seg
from keel.errors import KeelError, NotFoundError

from . import register
from ._base import Level1, OutcomeResult, OutcomeTool, ToolContext
from ._orders import (
    DRY_RUN_INPUT,
    ORDERS_CAPABILITY,
    asked_dry_run,
    dry_run_answer,
    order_fields,
)
from .open_in_app import app_url_for


def _until(answer: Any) -> str:
    """The new paid-through time in words. An answer without one is refused: a renewal is never reported on a guess."""
    value = answer.get("paid_through") if isinstance(answer, dict) else None
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        raise KeelError(
            "Keel's answer does not say when the paid time ends, so the renewal is not confirmed.",
            error_code="invalid_response",
            suggestion="Look at `keel_work_list` before renewing again.",
        ) from None
    return when.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    deployment_id = str(args.get("deployment_id") or "").strip()
    if not deployment_id:
        raise KeelError(
            "Missing required `deployment_id` argument.",
            error_code="missing_deployment_id",
            exit_code=2,
            suggestion="Pass the paper run's id.",
        )
    dry_run = asked_dry_run("keel_paper_renew", args, ctx)
    client = ctx.get_client()
    try:
        answer = client.post(
            f"/v1/paper/{seg(deployment_id)}/renew", json={"dry_run": True} if dry_run else {}
        )
    except NotFoundError as e:
        err = NotFoundError(
            str(e),
            error_code=e.error_code,
            suggestion="Check the id: `keel_deployments_list` with `capital_class=practice` lists your paper runs.",
        )
        err.detail = getattr(e, "detail", None)
        raise err from e
    if dry_run:
        extra = dry_run_answer(
            "keel_paper_renew",
            answer,
            {"deployment_id": deployment_id},
            unit="paper_strategies_max",
        )
        extra["summary"] += f" The run would be paid through {_until(extra['resolved'])}."
        return OutcomeResult(extra=extra)

    until = _until(answer)
    order = order_fields(answer, client)
    if order.get("payment"):
        said = f"Renewed. This paper run is paid through {until}."
    else:
        said = f"This paper run was renewed already, so nothing was paid now. It is paid through {until}."
    if answer.get("status") == "PAUSED":
        said += " It is paused; resume it with `keel_paper_control` to use the time."
    url = app_url_for("paper", deployment_id, ctx)
    body: dict[str, Any] = {
        "summary": said,
        "deployment_id": deployment_id,
        "status": answer.get("status"),
        "paid_through": answer["paid_through"],
        **order,
        "terms": answer.get("terms") or [],
        "gaps": answer.get("gaps") or [],
        "url": url,
    }
    return OutcomeResult(run_id=deployment_id, hero_url=url, share_url=None, extra=body)


PAPER_RENEW = register(
    OutcomeTool(
        name="keel_paper_renew",
        cli_path=("paper", "renew"),
        cli_only=True,
        toolset="paper",
        # grounded-in: keel-api POST /v1/paper/{id}/renew (lane C, routers/paper_orders.py) + agentic-finance/specs/08.
        description=(
            "Buys the next month of a wallet's paper (simulated) run and says the new paid-through date. Nothing "
            "renews by itself. Before the paid time ends the next month follows it; after it ends the month starts "
            "now, and the gap is not simulated. Repeating it within a day returns the same renewal and pays nothing. "
            "Paid from the configured wallet, up to KEEL_X402_MAX_USD; `--dry-run` shows the price and the dates. A "
            "run on a plan needs no renewal."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "deployment_id": {
                    "type": "string",
                    "description": "The paper run, from `keel_paper_deploy` or `keel_deployments_list`.",
                },
                "dry_run": DRY_RUN_INPUT,
            },
            "required": ["deployment_id"],
        },
        annotations={
            "title": "Renew a Paper Run (Simulated)",
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
            "openWorldHint": False,
        },
        handler=_handler,
        required_action="backtest.create",
        level1=Level1(ORDERS_CAPABILITY),
    )
)
