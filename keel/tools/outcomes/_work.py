"""Open and recent work as this surface can act on it (agentic-finance spec 03): the rows ``GET /v1/work`` and
``POST /v1/find`` (question ``work``) serve, for ``keel_find``, the account overview and ``keel work``.

The service names each row's next steps by permission and route. A person or an agent acts through a tool, so each step
becomes the call this surface carries, filled in; a step with no tool here is left out, never named. A listed connector
is served no payment word (ASQ-7 to ASQ-15), so the fields that say what paid are dropped there.
"""

from __future__ import annotations

import re
from typing import Any

from keel.errors import KeelError

from ._orders import ORDERS_CAPABILITY, off_listed


__all__ = [
    "OPEN_WORK_SHOWN",
    "WORK_INPUTS",
    "open_work",
    "work_rows",
    "work_supported",
    "work_unsupported",
]

#: The filters ``question="work"`` takes in ``where``, and ``keel work`` as flags.
WORK_INPUTS: dict[str, tuple[str, ...]] = {
    "state": ("open", "recent"),
    "type": ("backtest", "study", "screen", "paper", "indicator"),
}
#: The most open jobs the overview shows; the rest are one call away.
OPEN_WORK_SHOWN = 5

#: What says who paid, and how much: never on a listed connector.
_PAID_FIELDS = ("payment_state", "funding", "amount", "units")

#: Each step the service may name: the tool, the input that takes the id, any fixed input, and what the call does.
_STEPS: dict[str, tuple[str, str, dict[str, Any], str]] = {
    "backtest.read": ("keel_backtest_watch", "backtest_id", {}, "Where it stands."),
    "backtest.results.read": ("keel_backtest_summarize", "backtest_id", {}, "Its result."),
    "backtest.cancel": ("keel_backtest_cancel", "backtest_id", {}, "Stops it."),
    "runner.read": ("keel_live_monitor", "deployment_id", {}, "How it is doing."),
    "paper.stop": ("keel_paper_control", "deployment_id", {"action": "stop"}, "Stops it."),
    "backtest.research.read": ("keel_research_get", "study_id", {}, "Where it stands."),
    "backtest.research.cancel": ("keel_research_cancel", "run_set_id", {}, "Stops it."),
}
_ID = re.compile(r"/(btr_\w+|stu_\w+|rus_\w+|dep_\w+)(?:/|$)")
#: The kind of id each input takes; a route that names another kind has no call here.
_PREFIX = {
    "backtest_id": "btr_",
    "deployment_id": "dep_",
    "study_id": "stu_",
    "run_set_id": "rus_",
}


def work_supported() -> bool:
    from ._toolsets import level1_on

    return level1_on(ORDERS_CAPABILITY)


def work_unsupported(said: str, args: dict[str, Any]) -> KeelError:
    """The open-work read asked of a service that does not list it: refused before any request."""
    from keel.errors import UsageError

    err = UsageError(
        f"{said} is not supported by this Keel service for this account yet; nothing was read.",
        suggestion='keel_find with question="since" lists what changed.',
        input=args,
    )
    err.detail = {
        "reason": "level1_input_unsupported",
        "inputs": ["question"],
        "capabilities": [ORDERS_CAPABILITY],
    }
    return err


def _next_calls(steps: Any) -> list[dict[str, Any]]:
    from ._handoff import answer_next_call

    calls = []
    for step in steps if isinstance(steps, list) else []:
        known = _STEPS.get(step.get("action")) if isinstance(step, dict) else None
        found = _ID.search(str(step.get("how") or "")) if known else None
        if known is None or found is None:
            continue
        tool, key, fixed, reason = known
        if not found[1].startswith(_PREFIX[key]):
            continue
        call = answer_next_call(tool, {key: found[1], **fixed}, reason)
        if call is not None:
            calls.append(call)
    return calls


def work_rows(rows: Any) -> list[dict[str, Any]]:
    """Each served row, with ``next`` as this surface's calls and no empty field."""
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise KeelError(
            "The open work answer has an unsupported shape; nothing was read from it.",
            error_code="invalid_response",
        )
    hidden = frozenset() if off_listed() else frozenset(_PAID_FIELDS)
    out = []
    for row in rows:
        kept = {
            k: v
            for k, v in row.items()
            if k not in hidden and k != "next" and v is not None and v is not False
        }
        calls = _next_calls(row.get("next"))
        if calls:
            kept["next"] = calls
        out.append(kept)
    return out


def open_work(client: Any) -> dict[str, Any] | None:
    """The overview's open-work section: how many jobs are open, the newest few, what ends soon and the call that lists
    the rest. ``None`` when the service does not list the read. A read that fails is said, and the overview stands."""
    if not work_supported():
        return None
    body = {"question": "work", "where": {"state": "open"}, "limit": OPEN_WORK_SHOWN}
    listing = {"tool": "keel_find", "args": {"question": "work"}}
    try:
        answer = client.post("/v1/find", json=body)
        rows = work_rows(answer.get("cards") if isinstance(answer, dict) else None)
    except KeelError:
        return {"not_read": True, "words": "Open work could not be read just now.", "list": listing}
    total = answer.get("total")
    out: dict[str, Any] = {"total": total if isinstance(total, int) else len(rows), "cards": rows}
    if answer.get("expiring"):
        out["expiring"] = answer["expiring"]
    if out["total"] > len(rows):
        out["list"] = listing
    return out
