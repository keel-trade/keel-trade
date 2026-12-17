"""``keel_help`` names the read that answers plan questions (Q-10945).

Level 4 (final build): agents asked ``keel_help`` for "plans", "plan" or "platform-operations", or listed the topics, to
learn the account's limits in nine sessions (L4-01, L4-02 in five, L4-04, L4-07) and got the study-by-plan table, a
screen passage or data coverage. The plan is a
live read, not reference text, so the plan topics answer with the read: ``keel_plan_usage`` (each limit, what is used,
the reset; spends nothing), ``keel_account_status`` for the plan's name, and how a limit's refusal reads. No plan name
and no price (QD-114). Level 1 on, it carries ``next_call``; the CLI says ``keel plan status``.

SEED (recorded in the commit): ``PLAN_TOPICS`` emptied reds the plan arms (the words search answers instead); the
control (a real doc topic is still served from its document) stays green.
"""

from __future__ import annotations

import pytest
from keel import surface
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._base import ToolContext


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset())
PLAN_NAMES = ("Free", "Trader", "Quant", "Pro", "Starter")


def _ask(topic: str, state=ON) -> dict:
    with _toolsets.level1_context(state):
        return OUTCOMES["keel_help"].handler({"topic": topic}, ToolContext()).to_envelope()


@pytest.mark.parametrize("asked", ["plans", "plan", "plan limits", "plan_usage", "limits", "usage"])
def test_a_plan_topic_names_the_plan_read(asked: str) -> None:
    env = _ask(asked)
    assert env["topic"] == "plans" and env["asked"] == asked
    assert "keel_plan_usage" in env["body"] and "resets" in env["body"]
    assert env["next_call"]["tool"] == "keel_plan_usage"
    assert not any(name in env["body"].split() for name in PLAN_NAMES), env["body"]
    assert "$" not in env["body"]


def test_the_cli_names_the_command(monkeypatch) -> None:
    monkeypatch.setattr(surface, "_SURFACE", "cli")
    env = _ask("plans")
    assert "`keel plan status`" in env["body"] and "keel_plan_usage" not in env["body"]


def test_control_a_doc_topic_is_its_document() -> None:
    env = _ask("risk_management")
    assert env["topic"] == "risk_management" and "body" in env and "next_call" not in env
