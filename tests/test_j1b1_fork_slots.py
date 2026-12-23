"""Q-10661 (lane J1b-1): a fork names the plans that run more paper books only at or near the paper limit, by the one
rule (``keel.errors.MORE_CLAUSE_TIERS``, the twin of ``platform_auth.quota.more_clause_due``; level 4 L4-05 Sonnet:
Pro named at 0 of 10 paper slots).

Seeded red (2026-12-17, each reverted by reversing the edit; the controls stayed green): see the lane handoff
``projects/fable/quant-direction-and-plans/orchestration/buildplan/handoffs/J1b-1.md``.
"""

from __future__ import annotations

import copy

import pytest
from keel.tools.outcomes import _bootstrap, _toolsets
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


def _me(paper_used: int, paper_limit: int, *, backtests_left: int = 39) -> dict:
    return {
        "org": {"plan": "trader"},
        "entitlements": [
            {
                "unit": "paper_strategies_max",
                "granted": paper_limit,
                "cap_current": paper_used,
                "higher_plans": [
                    {"plan": "quant", "version": "v3", "name": "Quant"},
                    {"plan": "pro", "version": "v3", "name": "Pro"},
                ],
            },
        ],
        "plan_status": {
            "plan": "trader",
            "plan_name": "Trader",
            "quotas": [
                {
                    "unit": "backtest_runs",
                    "label": "backtests",
                    "limit": 20,
                    "used": 20 - backtests_left,
                    "remaining": backtests_left,
                    "unlimited": False,
                    "resets_at": "2027-01-16T05:00:00Z",
                }
            ],
        },
    }


# ── Q-10661: a fork names the plans only at or near the paper limit ──────────────────────────────────────────────


@pytest.mark.parametrize(
    "used, limit, named",
    [
        (0, 10, False),  # L4-05 Sonnet's fork: a ready count names no plan
        (5, 10, False),  # 50%: the bare notice tier, still no plan
        (8, 10, True),  # 80%: near
        (10, 10, True),  # none left
        (0, 1, True),  # a small meter's last slot is its one near moment (the owner's rule, L4-C1)
    ],
)
def test_a_fork_names_the_plans_only_at_or_near_the_paper_limit(monkeypatch, used, limit, named):
    from keel.tools.outcomes import plan_status
    from keel.tools.outcomes._handoff import paper_slots

    monkeypatch.setattr(plan_status, "_paper_served", lambda: True)
    slots = paper_slots(ToolContext(api_client=Client({"/v1/me": _me(used, limit)})))
    assert slots["used"] == used and slots["limit"] == limit  # not vacuous: the block was read
    assert ("more_plans" in slots) is named
    if named:
        assert slots["more_plans"] == ["Quant", "Pro"]
