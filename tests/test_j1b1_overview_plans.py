"""Q-10660 (lane J1b-1): the account overview at a full cap names the plans that run more and, in Claude, carries
Keel's plans link (level 4 L4-11q: level 1 agents read the cap from the overview and never said which plan runs more).

Seeded red (2026-12-17, each reverted by reversing the edit; the controls stayed green): see the lane handoff
``projects/fable/quant-direction-and-plans/orchestration/buildplan/handoffs/J1b-1.md``.
"""

from __future__ import annotations

import copy
import json

from keel import plans_link
from keel.tools.outcomes import _bootstrap, _toolsets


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


# ── Q-10660: the overview at a full cap ──────────────────────────────────────────────────────────────────────────


def _overview(*meters: dict) -> dict:
    """An overview answer as keel_find(question="overview") serves it, cut to the keys read."""
    return {
        "share_url": None,
        "question": "overview",
        "schema": "keel.overview/1",
        "running": {"total": 10, "paper": 10, "live": 0, "books": []},
        "meters": list(meters),
    }


FULL_PAPER = {
    "unit": "paper_strategies_max",
    "used": 10,
    "left": 0,
    "limit": 10,
    "more_plans": ["Pro"],
}
READY_BACKTESTS = {
    "unit": "backtest_runs",
    "used": 11,
    "left": 1989,
    "limit": 2000,
    "resets_at": "2027-01-16T04:58:54Z",
}
NEAR_STUDIES = {
    "unit": "research_studies",
    "used": 14,
    "left": 1,
    "limit": 15,
    "resets_at": "2027-01-16T04:58:54Z",
    "more_plans": ["Quant", "Pro"],
}


def test_the_overview_at_a_full_cap_carries_the_plans_link_in_claude_only():
    full = _overview(READY_BACKTESTS, FULL_PAPER)
    with plans_link.client_context("Claude"):
        line = plans_link.instruction_for(full)
        assert line == (
            "Plan limit reached: the count is in this overview's meters. Keel's plans: "
            + URL
            + "wall"
            + FRAG
        )
        near = plans_link.instruction_for(_overview(READY_BACKTESTS, NEAR_STUDIES))
        assert near is not None and near.endswith(URL + "near" + FRAG) and "reset" in near
        # Controls: a ready account, and the top plan (served `[]`), carry nothing.
        assert plans_link.instruction_for(_overview(READY_BACKTESTS)) is None
        assert plans_link.instruction_for(_overview(dict(FULL_PAPER, more_plans=[]))) is None
        # Both channels: the last talking point of the structured result.
        envelope = json.loads(plans_link.with_talking_point(json.dumps(full)))
        assert envelope["talking_points"][-1] == line
    # ASQ-9 (2026-12-21): every client but ChatGPT and Codex reads it (nothing bound: the local server and the CLI).
    for client in (None, "Claude Code"):
        with plans_link.client_context(client):
            assert plans_link.instruction_for(full) is not None
    for client in ("ChatGPT", "Codex"):
        with plans_link.client_context(client):
            assert plans_link.instruction_for(full) is None
            assert plans_link.with_talking_point(json.dumps(full)) == json.dumps(full)
