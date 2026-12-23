"""Q-10662 (lane J1b-1): the paper cap refusal on the top plan says no plan includes more (level 4 L4-11p Sonnet told a
Pro person to free a slot "by upgrading the plan").

Seeded red (2026-12-17, each reverted by reversing the edit; the controls stayed green): see the lane handoff
``projects/fable/quant-direction-and-plans/orchestration/buildplan/handoffs/J1b-1.md``.
"""

from __future__ import annotations

import copy
import json
from unittest import mock

from keel.errors import translate_http_error
from keel.tools.outcomes import _bootstrap, _toolsets, get
from keel.tools.outcomes._base import ToolContext


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES)
SID = "str_0000000000000000000000000a"
URL = "https://app.usekeel.io/settings?tab=billing&utm_source=claude&utm_medium=connector&utm_campaign=plans_link&utm_content="
#: The plan comparison anchor every plans link ends with (QD-120).
FRAG = "#compare"


class Client:
    """Answers by path; records every call."""

    def __init__(self, answers: dict):
        self.answers = answers
        self.calls: list[tuple[str, str]] = []

    def get(self, path, **params):
        self.calls.append(("GET", path))
        answer = self.answers.get(path)
        if isinstance(answer, Exception):
            raise answer
        return copy.deepcopy(answer)


# ── Q-10662: the cap refusal on the top plan ─────────────────────────────────────────────────────────────────────


def _paper_cap_403(plan: str, plan_name: str, higher: list[dict] | None) -> dict:
    quota = {
        "kind": "cap_exceeded",
        "unit": "paper_strategies_max",
        "label": "paper strategies",
        "code": "quota_cap_reached",
        "limit": 20,
        "used": 20,
        "remaining": 0,
        "plan": plan,
        "plan_name": plan_name,
    }
    if higher is not None:
        quota["higher_plans"] = higher
    return {"title": "Forbidden", "status": 403, "code": "quota_cap_reached", "quota": quota}


def _refusal(body: dict) -> dict:
    from keel.errors import KeelError
    from keel.tools.outcomes import _mcp_adapter as adapter

    exc = translate_http_error(403, json.dumps(body))
    client = mock.MagicMock()
    for verb in ("post", "get", "patch", "put"):
        getattr(client, verb).side_effect = exc
    args = {"strategy_id": SID}
    try:
        get("keel_paper_deploy").handler(args, ToolContext(api_client=client, app_url="https://a"))
    except KeelError as raised:
        return adapter.refusal_envelope(raised, "keel_paper_deploy", args)
    raise AssertionError("keel_paper_deploy did not refuse")


TOP = "Pro is the top plan; no plan includes more."


def test_the_paper_cap_on_the_top_plan_says_no_plan_includes_more():
    pro = _refusal(_paper_cap_403("pro", "Pro", []))
    assert pro["talking_points"][0].startswith("Paper strategies: 20 of 20 running on Pro.")
    assert pro["talking_points"][-1] == TOP
    assert TOP not in pro["message"]  # the server's wall (G1) is unchanged
    # Controls: a plan below the top names the plans that run more and no top-plan fact; an older server that says
    # nothing about other plans is never read as the top plan.
    quant = _refusal(
        _paper_cap_403("quant", "Quant", [{"plan": "pro", "version": "v3", "name": "Pro"}])
    )
    assert not any("top plan" in p for p in quant["talking_points"])
    assert any("Pro runs more" in p for p in quant["talking_points"])
    older = _refusal(_paper_cap_403("pro", "Pro", None))
    assert not any("top plan" in p for p in older["talking_points"])
