"""``keel work``: what is still running or waiting for this account, whoever started it (agentic-finance spec 03).

``GET /v1/work``. A command for a terminal: an agent asks ``keel_find(question="work")``, the same rows. This read also
names the API keys that are about to end, because the service knows which key is asking.
"""

from __future__ import annotations

from typing import Any

from keel.errors import KeelError

from . import register
from ._base import Level1, OutcomeResult, OutcomeTool, ToolContext
from ._orders import ORDERS_CAPABILITY
from ._work import WORK_INPUTS, work_rows


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    params = {k: args[k] for k in ("state", "type", "cursor", "limit") if args.get(k) is not None}
    answer = ctx.get_client().get("/v1/work", **params)
    if not isinstance(answer, dict):
        raise KeelError(
            "The open work answer has an unsupported shape; nothing was read from it.",
            error_code="invalid_response",
        )
    body: dict[str, Any] = {
        "question": "work",
        "items": work_rows(answer.get("items")),
        "next_cursor": answer.get("next_cursor"),
        "poll_after_seconds": answer.get("poll_after_seconds"),
        "expiring": answer.get("expiring") or [],
    }
    if body["next_cursor"]:
        body["next"] = {"tool": "keel_work_list", "args": {**params, "cursor": body["next_cursor"]}}
    return OutcomeResult(extra=body)


TOOL = register(
    OutcomeTool(
        name="keel_work_list",
        cli_path=("work",),
        cli_only=True,
        toolset="read-only",
        # grounded-in: keel-api GET /v1/work (lane W, libs/db/queries/work.py) + agentic-finance/specs/06, open work.
        description=(
            "Lists the backtests, studies, screens, paper runs and indicator reads that are still running or waiting, "
            "whoever started them, with the command for each next step, and what ends within 7 days (paper runs and "
            "API keys). Reads only."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "state": {
                    "type": "string",
                    "enum": list(WORK_INPUTS["state"]),
                    "description": "open: running or waiting now. recent: finished. Omitted: open first, then recent.",
                },
                "type": {
                    "type": "string",
                    "enum": list(WORK_INPUTS["type"]),
                    "description": "One kind of work. Omitted: every kind.",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 100,
                    "description": "Rows a page.",
                },
                "cursor": {
                    "type": "string",
                    "description": "The `next_cursor` of the answer before.",
                },
            },
        },
        annotations={
            "title": "Open Work",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        handler=_handler,
        required_action="backtest.research.read",
        level1=Level1(ORDERS_CAPABILITY),
    )
)
