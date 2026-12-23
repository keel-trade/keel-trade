"""Q-10663 (lane J1b-1): a save at 0 backtests left offers no backtest; it says what is left and when (level 4 L4-08,
both models: "v3 not backtested" with a backtest offered at 0 left).

Seeded red (2026-12-17, each reverted by reversing the edit; the controls stayed green): see the lane handoff
``projects/fable/quant-direction-and-plans/orchestration/buildplan/handoffs/J1b-1.md``.
"""

from __future__ import annotations

import copy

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


# ── Q-10663: no backtest offered at 0 left ───────────────────────────────────────────────────────────────────────


def _save(monkeypatch, client):
    from keel.tools.outcomes import strategy_compose as compose
    from keel.tools.outcomes._base import OutcomeResult

    monkeypatch.setattr(compose, "_head_source", lambda client, sid: ("src", 2))
    monkeypatch.setattr(compose, "_head_version_stamp", lambda client, sid: (2, None))
    monkeypatch.setattr(
        compose,
        "_post_variation",
        lambda *a, **k: {
            "saved": True,
            "description": "Lookback 40 → 60",
            "strategy": {"strategy_id": SID, "current_sequence": 3},
        },
    )
    monkeypatch.setattr(
        compose,
        "_finish_save",
        lambda *a, **k: OutcomeResult(extra={"strategy_id": SID, "version": 3}),
    )
    import keel.hosting
    import keel.surface as surface

    monkeypatch.setattr(keel.hosting, "is_hosted", lambda: True)
    monkeypatch.setattr(surface, "_SURFACE", "local-mcp")
    monkeypatch.delenv("KEEL_TOOLSETS", raising=False)
    monkeypatch.delenv("KEEL_SERVER_PROFILE", raising=False)
    with _toolsets.level1_context(ON):
        return compose._variation_handler(
            {"strategy_id": SID, "settings": {"step[2].lookback": 60}},
            ToolContext(api_client=client),
        ).to_envelope()


def test_a_save_at_no_backtests_left_says_what_is_left_and_when_instead_of_offering_one(
    monkeypatch,
):
    out = _save(monkeypatch, Client({"/v1/me": _me(0, 10, backtests_left=0)}))
    assert "next_call" not in out
    assert out["backtests_left"] == "0 of 20 backtests left; resets Jan 16."
    # Controls: backtests left, and a failed read, keep the backtest as the next call.
    some = _save(monkeypatch, Client({"/v1/me": _me(0, 10, backtests_left=3)}))
    assert some["next_call"]["tool"] == "keel_backtest_run" and "backtests_left" not in some
    failed = _save(monkeypatch, Client({"/v1/me": RuntimeError("down")}))
    assert failed["next_call"]["tool"] == "keel_backtest_run" and "backtests_left" not in failed
