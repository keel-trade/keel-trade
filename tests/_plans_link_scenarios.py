"""The results a plans link can ride (QD-102; mcp-conversion 08 §5 steps 1 and 2), rendered the way the MCP
boundary returns them.

Each scenario drives the REAL tool handler (keel-api faked: a ``MagicMock`` client that answers or raises what
``translate_http_error`` makes of a 403 body) and the REAL ``result_for_mode`` of the tool's registration mode, so
what is compared is the wire result a host receives: every content block's text, ``structuredContent``,
``isError`` and ``_meta``. The near scenario builds its success envelope with the real quota projection and notice
(``backtest_run._quota_envelope_fields``); a successful run's polling is not what is under test.

``render(name, client)`` binds ``client`` as the session's client (``keel.plans_link.client_context``, what the
hosted server binds from the token's ``client_name``); ``client=None`` binds nothing, the local server's state and
every call before QD-102. ``fixtures/plans_link_neutral_golden.json`` holds every scenario rendered with nothing
bound. It was first written from the tree BEFORE the plans link existed (2026-12-15), so "ChatGPT and every unknown
client are unchanged" was a comparison with what the code did, not with itself. Its one writer is
:func:`write_golden` (Q-9832), run when a served neutral answer moves on purpose (a plan wall's words, QD-103):

    cd packages/keel-trade/keel-sdk && env -u PYTHONPATH <sdk venv>/bin/python -m tests._plans_link_scenarios
    scripts/ci/prettier-pinned.sh --write packages/keel-trade/keel-sdk/tests/fixtures/plans_link_neutral_golden.json

It refuses to write a golden that carries Keel's plans link, so a regeneration can never bake the link into what
"neutral" means; ``test_no_plans_url_off_claude`` reads that property on every client without the golden.
"""

from __future__ import annotations

import contextlib
import json
import pathlib
import re
from collections.abc import Callable, Iterator
from typing import Any
from unittest.mock import MagicMock

import pytest
from keel.errors import KeelError, translate_http_error
from keel.tools.outcomes import _bootstrap, get
from keel.tools.outcomes._base import OutcomeResult, ToolContext


_bootstrap()

APP = "https://app.usekeel.io"
RESET_EPOCH = 1790553600  # 2026-09-28T00:00:00Z
RESETS_AT = "2026-09-28T00:00:00Z"


def _quota_403(
    unit: str, label: str, kind: str, code: str, limit: int, used: int, reset: bool = True
) -> dict:
    quota: dict[str, Any] = {
        "kind": kind,
        "unit": unit,
        "label": label,
        "code": code,
        "limit": limit,
        "used": used,
        "remaining": max(0, limit - used),
        "plan": "free",
        "plan_name": "Free",
        "higher_plans": [
            {"plan": "trader", "version": "v2", "name": "Trader", "limit": limit * 10},
            {"plan": "pro", "version": "v2", "name": "Pro", "limit": limit * 40},
        ],
    }
    if reset:
        quota.update(period="weekly", reset_epoch=RESET_EPOCH)
    return {
        "title": "Forbidden",
        "status": 403,
        "detail": f"You've used all {limit} {label} included on this plan.",
        "code": code,
        "quota": quota,
    }


BACKTEST_WALL = _quota_403("backtest_runs", "backtests", "insufficient", "quota_exhausted", 50, 50)
PAPER_WALL = _quota_403(
    "paper_strategies", "paper strategies", "cap_exceeded", "quota_cap_reached", 1, 1, reset=False
)
RESEARCH_WALL = {
    "detail": {
        "code": "quota_exhausted",
        "message": "Studies can't run yet. You have used 5 of 5 studies; they reset on Mon 7 Dec.",
        "card_words": "Studies can't run yet. You have used 5 of 5 studies; they reset on Mon 7 Dec.",
        "unit": "research_studies",
        "used": 5,
        "limit": 5,
    }
}

#: name -> (tool, args, the 403 body the call meets)
WALLS: dict[str, tuple[str, dict, dict]] = {
    "wall_backtest": (
        "keel_backtest_run",
        {"strategy_id": "str_x", "end_date": "2026-09-23"},
        BACKTEST_WALL,
    ),
    "wall_paper_cap": ("keel_paper_deploy", {"strategy_id": "str_x"}, PAPER_WALL),
    "wall_screener": ("keel_screener_run", {"strategy_id": "str_" + "a" * 26}, BACKTEST_WALL),
    "wall_research": (
        "keel_research_run",
        {"study_id": "stu_" + "a" * 26, "max_runs": 10},
        RESEARCH_WALL,
    ),
}


def _quota_block(used: int, limit: int = 20) -> dict:
    """A served backtest-runs block at ``used`` of ``limit``: the shape keel-api's quota ladder sends."""
    return {
        "unit": "backtest_runs",
        "label": "backtests",
        "limit": limit,
        "used": used,
        "remaining": limit - used,
        "period": "weekly",
        "resets_at": RESETS_AT,
        "plan": "free",
        "plan_name": "Free",
        "higher_plans": [
            {"plan": "trader", "version": "v2", "name": "Trader", "limit": 1000},
            {"plan": "pro", "version": "v2", "name": "Pro", "limit": 4000},
        ],
    }


#: name -> used of 20: 16 is the warn tier (80%, the notice names the plans), 10 the notice tier (50%, a bare
#: count, no plans named: the control).
NEARS: dict[str, int] = {"near_warn": 16, "near_notice": 10}


def _me() -> dict:
    """``/v1/me`` for a Free org 4 of 50 backtests in (the plan-usage read)."""
    return {
        "principal": {"id": "prn_1", "type": "user"},
        "org": {"id": "org_1", "name": "Test Org", "plan": "free", "status": "active"},
        "entitlements": [],
        "plan_status": {
            "plan": "free",
            "plan_name": "Free",
            "quotas": [
                {
                    "unit": "backtest_runs",
                    "label": "backtests",
                    "limit": 50,
                    "used": 4,
                    "remaining": 46,
                    "unlimited": False,
                    "period": "weekly",
                    "resets_at": RESETS_AT,
                    "higher_plans": [
                        {"plan": "trader", "version": "v2", "name": "Trader", "limit": 1000},
                        {"plan": "pro", "version": "v2", "name": "Pro", "limit": 4000},
                    ],
                }
            ],
        },
    }


_BALANCES = {
    "balances": [
        {
            "unit": "backtest_runs",
            "granted": 50,
            "spent": 4,
            "reserved": 0,
            "available": 46,
            "period": "weekly",
            "resets_at": RESETS_AT,
        }
    ]
}

SCENARIOS: tuple[str, ...] = (*WALLS, *NEARS, "plan_usage", "account_status")
GOLDEN_PATH = pathlib.Path(__file__).parent / "fixtures" / "plans_link_neutral_golden.json"
#: What Keel's plans link writes (``keel.plans_link``): none of it may be in the neutral golden.
_LINK_MARKS = (
    "utm_campaign=plans_link",
    "Keel's plans",
    "usekeel.io/pricing",
    "settings?tab=billing",
)


def _wall(name: str, mp: pytest.MonkeyPatch) -> tuple[str, str]:
    from keel.tools.outcomes import _mcp_adapter as adapter

    tool, args, body = WALLS[name]
    exc = translate_http_error(403, json.dumps(body))
    client = MagicMock()
    for verb in ("post", "get", "patch", "put"):
        getattr(client, verb).side_effect = exc
    ctx = ToolContext(api_client=client, app_url=APP)
    try:
        get(tool).handler(args, ctx)
    except KeelError as raised:
        return tool, json.dumps(adapter.refusal_envelope(raised, tool, args), default=str)
    raise AssertionError(f"{name}: {tool} did not refuse")


def _near(name: str) -> tuple[str, str]:
    from keel.tools.outcomes.backtest_run import _quota_envelope_fields

    fields = _quota_envelope_fields([_quota_block(NEARS[name])])
    view = {"kind": "backtest", "size": "receipt", "markdown": "Backtest queued: Demo, v1.\n"}
    result = OutcomeResult(
        run_id="btr_01k5g8w2y3z4a5b6c7d8e9f0g3",
        hero_url=None,
        share_url=None,
        extra={"status": "queued", "view": view, **fields},
    )
    return "keel_backtest_run", json.dumps(result.to_envelope(), default=str)


def _plan_usage() -> tuple[str, str]:
    client = MagicMock()
    client.get.return_value = _me()
    ctx = ToolContext(api_client=client, app_url=APP)
    result = get("keel_plan_usage").handler({}, ctx)
    return "keel_plan_usage", json.dumps(result.to_envelope(), default=str)


def _account_status(mp: pytest.MonkeyPatch) -> tuple[str, str]:
    mp.setenv("KEEL_API_KEY", "k")
    mp.setattr(
        "keel.auth.get_identity",
        lambda: {"org": {"id": "org_1", "name": "Acme", "plan": "free"}, "principal": {"id": "p"}},
    )
    mp.setattr("keel.client.KeelClient.get", lambda self, path, **kw: _BALANCES)
    ctx = ToolContext(is_tty=False, app_url=APP)
    result = get("keel_account_status").handler({}, ctx)
    return "keel_account_status", json.dumps(result.to_envelope(), default=str)


@contextlib.contextmanager
def _bound(client: str | None) -> Iterator[None]:
    if client is None:
        yield
        return
    from keel.plans_link import client_context

    with client_context(client):
        yield


#: A view's election key (``_base.election_key``: the wall clock of the call and a per-process sequence), in a dict
#: or in a JSON string inside one: the two fields of a result that differ from call to call.
_AT_RE = re.compile(r'(\\*"at\\*": \\*")\d{4}-\d\d-\d\dT[0-9:.]+Z')
_SEQ_RE = re.compile(r'(\\*"seq\\*": )\d+')


def normalized(text: str) -> str:
    """``text`` (JSON) with every election instant ``<at>`` and every election sequence ``0``."""
    return _SEQ_RE.sub(r"\g<1>0", _AT_RE.sub(r"\g<1><at>", text))


def wire(result: Any) -> Any:
    """A result as the wire carries it: each content block's text, ``structuredContent``, ``isError``, ``_meta``;
    a bare string (a legacy tool's success, which FastMCP wraps itself) as itself. A view's election instant reads
    ``<at>`` and its sequence ``0`` (:func:`normalized`)."""
    if isinstance(result, str):
        out: Any = {"string": result}
    else:
        out = {
            "content": [getattr(block, "text", None) for block in result.content],
            "structured_content": result.structured_content,
            "is_error": bool(getattr(result, "is_error", False)),
            "meta": getattr(result, "meta", None),
        }
    return json.loads(normalized(json.dumps(out, default=str)))


def render(
    name: str,
    client: str | None = None,
    *,
    record: Callable[..., None] | None = None,
    line: bool = True,
) -> tuple[str, Any]:
    """``(envelope_json, result)`` for scenario ``name`` with ``client`` bound as the session's client. ``record``
    replaces ``keel.hosting.record_outcome`` for the call (the hosted outcome slot), when given. ``line=False``
    renders the answer before the plans link was added (the builders of step 1 and step 2 answer ``None``): the
    golden's content, and what a plans-shown answer is with its one line taken off."""
    from keel.tools.outcomes import _mcp_adapter as adapter

    mp = pytest.MonkeyPatch()
    try:
        mp.setenv("KEEL_SERVER_PROFILE", "listed")
        mp.setenv("KEEL_EXECUTION_MODE", "local")
        mp.setenv("KEEL_APP_URL", APP)
        mp.delenv("KEEL_TOOLSETS", raising=False)
        mp.setattr("keel.tools.outcomes._handoff._is_anon_session", lambda: False)
        if record is not None:
            mp.setattr("keel.hosting.record_outcome", record)
        if not line:
            mp.setattr("keel.plans_link.instruction_for", lambda envelope: None)
            mp.setattr("keel.plans_link.plan_read_line", lambda tool_name: None)
            mp.setattr("keel.tools.outcomes.plan_status.plan_read_line", lambda tool_name: None)
        with _bound(client):
            if name in WALLS:
                tool, envelope_json = _wall(name, mp)
            elif name in NEARS:
                tool, envelope_json = _near(name)
            elif name == "plan_usage":
                tool, envelope_json = _plan_usage()
            elif name == "account_status":
                tool, envelope_json = _account_status(mp)
            else:
                raise KeyError(name)
            result = adapter.result_for_mode(adapter.registration_mode(tool), envelope_json, tool)
        return envelope_json, result
    finally:
        mp.undo()


def golden() -> dict[str, Any]:
    """Every scenario's wire result with no client bound and no plans link line (``line=False``): the golden's content.

    Since ASQ-9 (2026-12-21) the plans link is shown to every client but ChatGPT and Codex, the unbound local server
    included, so "neutral" is no longer what any client reads: it is the answer a plans-shown client reads with its one
    line taken off, which the Claude arms compare against. ChatGPT reads less (no other plan's name either), and
    ``test_no_plans_url_off_claude`` reads that property without the golden."""
    return {name: wire(render(name, None, line=False)[1]) for name in SCENARIOS}


def write_golden() -> pathlib.Path:
    """The ONE writer of ``fixtures/plans_link_neutral_golden.json`` (Q-9832): :func:`golden` as JSON (sorted keys,
    two-space indent; run ``prettier-pinned.sh --write`` on it after, as the commit hook would). Raises, writing
    nothing, when the render carries any part of Keel's plans link: the golden is the answer before the line, never
    one with it."""
    text = json.dumps(golden(), indent=2, sort_keys=True) + "\n"
    leaked = [mark for mark in _LINK_MARKS if mark in text]
    if leaked:
        raise RuntimeError(
            f"the line-off render carries Keel's plans link ({leaked}); the golden is not rewritten"
        )
    GOLDEN_PATH.write_text(text, encoding="utf-8")
    return GOLDEN_PATH


if __name__ == "__main__":
    print(write_golden())
