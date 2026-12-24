"""The task and credential parts of ``keel_account_status`` and ``keel_connection_check`` (agentic-finance spec 00 and
spec 01): whether one job can run now and the one thing to do if not, which owner this process acts as, and what this
environment can do to sign in.

``GET /v1/me?task=<capability id>`` answers the first. A listed connector is served the readiness and the next step
only: what pays for a call is not a word it carries (ASQ-7 to ASQ-15), and neither is a wallet.

Nothing here signs, opens a browser or prints a credential: the wallet is its masked address and what it can do.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from importlib.resources import files
from typing import Any

from keel.errors import KeelError

from ._base import LEVEL1_INPUT_KEY
from ._orders import ORDERS_CAPABILITY, off_listed


__all__ = [
    "READINESS",
    "TASK_INPUT",
    "credential_facts",
    "credential_line",
    "environment_facts",
    "read_me",
    "sign_in_step",
    "sign_in_words",
    "signed_out_task",
    "task_facts",
    "task_line",
]

#: What each readiness (contracts.md) is called in the answer's one line.
_READINESS_WORDS = {
    "ready": "can run now",
    "needs_input": "needs more information first",
    "needs_authority": "is not allowed for this sign-in",
    "limit_reached": "is at its limit",
    "unsupported": "is not available here",
    "unavailable": "is not available right now",
    "unknown": "could not be checked",
}
READINESS = frozenset(_READINESS_WORDS)

TASK_INPUT: dict[str, Any] = {
    "type": "string",
    "description": (
        "One job, such as indicator.screen, backtest.run, research.run or paper.deploy: whether it can run now, and "
        "what it needs if not."
    ),
    LEVEL1_INPUT_KEY: ORDERS_CAPABILITY,
}


@lru_cache(maxsize=1)
def task_tools() -> dict[str, str]:
    """Each task id and the tool that does it (``scripts/build_data.py`` ``build_task_tools``, from the capability
    table)."""
    return json.loads(files("keel.data").joinpath("task_tools.json").read_text())


def _for_surface(line: str) -> str:
    """A served sentence in this surface's words: on the CLI a tool is its command and an input its flag."""
    from keel.surface import current_surface

    if current_surface() != "cli":
        return line
    from .status import cli_command

    line = line.replace("dry_run: true", "--dry-run")
    return re.sub(r"\bkeel_\w+", lambda m: cli_command(m[0]) or m[0], line)


def task_facts(me: Any, task: str) -> dict[str, Any]:
    """The ``task`` block of ``/v1/me``, for this surface: ``{id, readiness, reason, next}``, the allowance, and off
    the listed connector what can pay and what is selected. A body without the block raises: "ready" is never
    assumed."""
    block = me.get("task") if isinstance(me, dict) else None
    if (
        not isinstance(block, dict)
        or block.get("id") != task
        or block.get("readiness") not in READINESS
    ):
        raise KeelError(
            f"Keel's answer does not say whether {task} can run.",
            error_code="invalid_response",
            suggestion="Try again later, or make the call itself with a dry run.",
        )
    from keel.errors import tool_on_surface

    out: dict[str, Any] = {"id": task, "readiness": block["readiness"]}
    tool = task_tools().get(task)
    if tool is not None and not tool_on_surface(tool):
        out.update(
            readiness="unsupported",
            reason="not_on_this_surface",
            next="This is done in the Keel web app or the Keel CLI, not here.",
        )
        return out
    out["reason"] = block.get("reason")
    step = block.get("next")
    out["next"] = _for_surface(step) if isinstance(step, str) and step else None
    if isinstance(block.get("allowance"), dict):
        out["allowance"] = block["allowance"]
    if off_listed():
        for key in ("identity", "funding"):
            if isinstance(block.get(key), dict):
                out[key] = block[key]
    return out


def read_me(task: str) -> Any:
    """``GET /v1/me?task=…``: the account with the ``task`` block."""
    from keel.client import KeelClient

    client = KeelClient()
    try:
        return client.get("/v1/me", task=task)
    finally:
        client.close()


def signed_out_task(config: Any, task: str) -> dict[str, Any]:
    """The task's block with no working sign-in: it needs one, by the shortest way that works here. Nothing is asked
    of the service."""
    from keel.auth import credential_view
    from keel.browser_login import browser_can_open

    if task not in task_tools():
        raise KeelError(
            "Keel has no task by that name.",
            error_code="unknown_task",
            suggestion="One of: " + ", ".join(sorted(task_tools())) + ".",
        )
    view = credential_view(config)
    step = sign_in_step(view, browser=browser_can_open())
    return {
        "id": task,
        "readiness": "needs_authority",
        "reason": "signed_out" if step else "owner_not_chosen",
        "next": f"Sign in with {sign_in_words(step)}." if step else view["choose"],
    }


def task_line(task: Any) -> str | None:
    """``backtest.run can run now.``, with the next step when there is one and, off the listed connector, what pays."""
    if not isinstance(task, dict) or task.get("readiness") not in _READINESS_WORDS:
        return None
    line = f"{task['id']} {_READINESS_WORDS[task['readiness']]}."
    funding = task.get("funding")
    if isinstance(funding, dict) and funding.get("selected"):
        others = [f for f in funding.get("available") or [] if f != funding["selected"]]
        line += f" Paid with: {funding['selected']}"
        line += f" (also available: {', '.join(others)})." if others else "."
    if task.get("next"):
        line += f" Next: {task['next']}"
    return line


# ── which owner and credential ───────────────────────────────────────────────────────────────────────────────────────


def credential_facts(config: Any) -> dict[str, Any] | None:
    """:func:`keel.auth.credential_view` where it may be said: the CLI and a local server. ``None`` elsewhere."""
    if not off_listed():
        return None
    from keel.auth import credential_view

    return credential_view(config)


def credential_line(view: Any) -> str | None:
    """Which owner is in use and why, and the wallet when there is one."""
    if not isinstance(view, dict):
        return None
    if view.get("choice_required"):
        return f"Two owners are configured and none is chosen. {view.get('choose')}"
    owner, wallet = view.get("owner"), view.get("wallet")
    parts = []
    if owner:
        source = view.get("credential_source")
        parts.append(f"Acting as: {owner}" + (f" ({source})" if source and source != owner else ""))
    if isinstance(wallet, dict) and wallet.get("address"):
        can = wallet.get("can") if isinstance(wallet.get("can"), dict) else {}
        words = {
            "sign_in": "sign in",
            "pay_x402": "pay by x402",
            "sign_typed_data": "sign typed data",
        }
        able = [said for key, said in words.items() if can.get(key)]
        parts.append(
            f"wallet {wallet['address']}" + (f" can {', '.join(able)}" if able else " cannot sign")
        )
    if isinstance(wallet, dict) and wallet.get("problem"):
        parts.append(f"wallet problem: {wallet['problem']}")
    return "; ".join(parts) + "." if parts else None


# ── what this environment can do to sign in ──────────────────────────────────────────────────────────────────────────


def sign_in_step(view: dict[str, Any], *, browser: bool) -> str | None:
    """The shortest sign-in that works in this environment, as a command. None when an account and a wallet are both
    configured with no choice made: the step is then the choice (``view["choose"]``), not a sign-in."""
    if view.get("choice_required"):
        return None
    wallet = view.get("wallet")
    can = wallet.get("can") if isinstance(wallet, dict) else None
    if view.get("owner") == "wallet" and isinstance(can, dict) and can.get("sign_in"):
        return "keel auth wallet"
    return "keel auth login" if browser else "keel auth login --pair"


def sign_in_words(step: str) -> str:
    """``step`` (:func:`sign_in_step`) in this surface's words, to follow "sign in with". The CLI is told the command.
    A caller with tools is told the tool first, since that is what it can call, then the command. A wallet signs in by
    command everywhere: ``keel_auth_login`` signs in a person. A connector signs in through its client."""
    from keel.surface import current_surface

    if not off_listed():
        return "the connector's own sign-in (reconnect it in the client)"
    if current_surface() == "cli" or step == "keel auth wallet":
        return f"`{step}`"
    if step == "keel auth login":
        return "keel_auth_login (`keel auth login` from a terminal)"
    return (
        f"keel_auth_login if its page can be opened on this machine, or `{step}` from a terminal (no browser was "
        "found here)"
    )


def environment_facts(config: Any) -> dict[str, Any]:
    """What this process has to work with, read locally (no request, no credential needed): the service it calls,
    whether a browser can open here, whether an API key is set, the wallet and what it can sign, and the shortest
    working sign-in."""
    import os

    from keel.auth import credential_view
    from keel.browser_login import browser_can_open

    view = credential_view(config)
    browser = browser_can_open()
    return {
        "api_url": config.api_url,
        "browser_can_open": browser,
        "api_key_set": bool(os.environ.get("KEEL_API_KEY")),
        "credential": view,
        "sign_in_with": sign_in_step(view, browser=browser),
    }
