"""`keel_overview`: the account in one read, within 8 KB (level 1, tool spec T4; lane D7).

The brief is built from studies: it leaves out strategies never studied, their runs, books whose strategy was never
studied and every strategy note, and the hosted connector had no such read. This reads keel-api's
``GET /v1/overview`` (lane C4, ``handoffs/C4.md`` §5): the running books first with their money figures and what
needs attention, what has had a book, everything else folded by stage, sitting and shape, the open records, the
saved preferences, what is left of each meter, and what changed since a point.

- A read: the route stores nothing, records no visit and moves no book's ``last_viewed_at``. Two reads with no
  write between them differ only in ``as_of``.
- ``since`` is a time with its zone, or any reference; with none the service takes the account's last write, and
  ``changed.since.applied`` says which applied.
- Every ``list`` the service writes (the body of a ``POST /v1/find`` that lists a folded row's members, or what is
  past a cut list) is served here as the call that makes it, ``{"tool": "keel_find", "args": {...}}``, so the next
  call is filled in and names a tool every surface lists (tool spec §3.3). The service's own ``result_exists`` is
  the tool's ``exists``.
- It exists only while level 1 is on and the service lists ``overview``. On the hosted connector the same read is
  ``keel_find`` with ``question="overview"`` (QD-85); :func:`read_overview` is the one code both use.

REGISTRATION (the coordinator's, ``handoffs/D7.md``): the module's line in ``OUT/__init__.py::_bootstrap``, its
rows in ``_tool_classes.py`` and ``_annotation_justifications.py``.
"""

# grounded-in: handoffs/C4.md §5 (the overview's keys, its bound and `since`); tool spec §3.3 (the next call).

from __future__ import annotations

from typing import Any

from keel.errors import KeelError, UsageError

from . import register
from ._base import Level1, OutcomeResult, OutcomeTool, ToolContext


#: The capability that gates ``GET /v1/overview`` in keel-api.
OVERVIEW_CAPABILITY = "overview"
#: The service's schema name for the answer this module reads (``overview.build_overview``).
SCHEMA = "keel.overview/1"
#: The longest ``since`` the route takes (``schemas/graph.py`` REF_MAX_CHARS).
SINCE_MAX_CHARS = 4096

#: The service's question names that differ from the tool's (the tool says ``exists``; keel-api says
#: ``result_exists``). Every other question has one name on both sides.
SERVICE_TO_TOOL_QUESTION = {"result_exists": "exists"}


def find_call(body: dict[str, Any]) -> dict[str, Any]:
    """A service ``POST /v1/find`` body as the call that makes it: ``{"tool": "keel_find", "args": {...}}``."""
    args = dict(body)
    question = args.get("question")
    if isinstance(question, str):
        args["question"] = SERVICE_TO_TOOL_QUESTION.get(question, question)
    return {"tool": "keel_find", "args": args}


def with_calls(node: Any) -> Any:
    """``node`` with every ``list`` that is a find body (an object with a ``question``) served as its call.

    Walks the whole answer, so a list under ``running.more``, a folded shape or ``changed.more`` all read the same
    way. Nothing else is touched."""
    if isinstance(node, dict):
        out: dict[str, Any] = {}
        for key, value in node.items():
            if key == "list" and isinstance(value, dict) and isinstance(value.get("question"), str):
                out[key] = find_call(value)
            else:
                out[key] = with_calls(value)
        return out
    if isinstance(node, list):
        return [with_calls(item) for item in node]
    return node


def check_since(value: Any, *, tool: str) -> str | None:
    """``since`` as the route takes it, or None when none was given; refused here when it cannot be one."""
    if value is None:
        return None
    text = value.strip() if isinstance(value, str) else ""
    if not text or len(text) > SINCE_MAX_CHARS:
        raise UsageError(
            "`since` is a time with its zone (2026-12-01T10:00:00+00:00) or a reference (`btr_…`); "
            f"{value!r} is neither. Nothing was read.",
            suggestion=f"{tool} without `since` reads what changed since the account's last write.",
            input={"since": value},
        )
    return text


def read_overview(client: Any, since: str | None) -> dict[str, Any]:
    """``GET /v1/overview`` for ``since``, each ``list`` served as its call."""
    params = {"since": since} if since is not None else {}
    answer = client.get("/v1/overview", **params)
    if not isinstance(answer, dict) or answer.get("schema") != SCHEMA:
        raise KeelError(
            "The overview answer has an unsupported shape; nothing was read from it.",
            error_code="invalid_response",
        )
    from ._work import open_work

    answer = with_calls(answer)
    work = open_work(client)
    if work is not None:
        answer["open_work"] = work
    return answer


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    since = check_since(args.get("since"), tool="keel_overview")
    return OutcomeResult(extra=read_overview(ctx.get_client(), since))


INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "since": {
            "type": "string",
            "description": (
                "What changed since this point: a time with its zone, or any reference (its time). Without it, "
                "since the account's last write; the answer's `changed.since.applied` says which applied."
            ),
        },
    },
}

DESCRIPTION = (
    "The account in one read, within 8 KB: the running paper and live books first, with their money figures and "
    "what needs attention (paused, idle pause due, gap to its test outside the band, terms due, a newer version "
    "saved); what has had a book; every other strategy folded by stage, the sitting it was made in and its shape, "
    "each fold with the `keel_find` call that lists it; open records (terms, hypotheses, reviews due); saved "
    "preferences; what is left of each meter; and what changed since `since`. A read: it stores nothing. The same "
    'read is `keel_find` with `question="overview"`.'
)

TOOL = register(
    OutcomeTool(
        name="keel_overview",
        cli_path=("overview",),
        toolset="read-only",
        description=DESCRIPTION,
        input_schema=INPUT_SCHEMA,
        annotations={
            "title": "Account Overview",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        handler=_handler,
        required_action="backtest.research.read",
        # Exists only while level 1 is on and the service lists `overview`. Not in LISTED_LEVEL1_TOOLS: on the
        # hosted connector the same read is keel_find's `overview` question (QD-85).
        level1=Level1(OVERVIEW_CAPABILITY),
    )
)
