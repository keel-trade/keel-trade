"""A paper start says what the person has now and names the read of the run (report H §3.3 "Come back").

Until 2026-12-21 a ``keel_paper_deploy`` answer named nothing that reads the run later, and 44% of paper starts ended
their session (report J). Agent-surface-quality spec 01 §4 K (lane K3). One or two lines on the answer: a fact about this result with a ready
call, near the top of what the model reads, only when its condition holds, offered and never required (spec §3,
ASQ-15). Level 1 on (every account); off, the answer is today's. Each arm has a condition arm (the line appears), a
control arm (the condition does not hold: no line) and a position assertion.

SEEDS (each run on 2026-12-21 and reversed by reversing the edit):

* ``paper_deploy.started_next_call`` returning ``None`` -> the three "on" arms red; the level 1 off control stays
  green.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock

from keel.tools.outcomes import _bootstrap, _toolsets, get
from keel.tools.outcomes._base import ToolContext


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset(_toolsets.LEVEL1_CAPABILITIES))
OFF = _toolsets.LEVEL1_OFF


def _ctx(client) -> ToolContext:
    return ToolContext(api_client=client, app_url="https://app.usekeel.io", is_tty=False)


def _keys_before(env: dict, key: str, later: str) -> bool:
    """``key`` comes before ``later`` in the answer: the text a hosted model reads is the answer in key order."""
    keys = list(env)
    return key in keys and later in keys and keys.index(key) < keys.index(later)


# ── A paper start: what the person has now, and the read of the run ────────────────────────────────────────────────

_STARTED = {
    "deployment_id": "dep_x",
    "strategy_id": "str_y",
    "name": "Hype carry",
    "status": "LIVE",
    "schedule": "0 0 * * *",
    "simulated_capital": 10000,
    "venue": {"code": "PAPER", "capital_class": "practice"},
    "next_run_at": "2026-12-22T00:00:00Z",
}


def _start(state, *, response: dict | None = None, args: dict | None = None) -> dict:
    client = MagicMock()
    client.post.return_value = dict(response or _STARTED)
    with _toolsets.level1_context(state):
        return (
            get("keel_paper_deploy")
            .handler({"strategy_id": "str_y", **(args or {})}, _ctx(client))
            .to_envelope()
        )


def test_a_paper_start_names_the_read_of_the_run(paper_sdk_released):
    env = _start(ON)
    call = env["next_call"]
    assert call["tool"] == "keel_live_monitor" and call["args"] == {"deployment_id": "dep_x"}
    assert call["reason"].startswith(
        "Hype carry is running on paper with $10,000 of simulated capital."
    )
    assert "in this or any later conversation" in call["reason"]
    assert "once its first run has filled, about a minute from now" in call["reason"]


def test_a_paper_starts_read_sits_before_its_notes(paper_sdk_released, monkeypatch):
    """Near the top: right after the run's id and status, before the disclosures (the hosted text block is the answer
    as JSON in key order, ``_mcp_adapter.live_result``)."""
    from keel.tools.outcomes._mcp_adapter import live_result

    monkeypatch.setenv("KEEL_SERVER_PROFILE", "listed")
    env = _start(ON)
    assert _keys_before(env, "status", "next_call") and _keys_before(env, "next_call", "run_notes")
    text = live_result(json.dumps(env), "keel_paper_deploy").content[0].text
    assert 0 < text.index('"next_call"') < text.index('"run_notes"')
    assert text.index('"next_call"') < 400  # not after the notes' 1,000 characters


def test_a_start_at_the_next_scheduled_run_says_when_the_first_numbers_exist(paper_sdk_released):
    env = _start(
        ON,
        response={**_STARTED, "first_trade": "next_scheduled_run"},
        args={"first_run": "next_scheduled_run"},
    )
    reason = env["next_call"]["reason"]
    assert "once its first run has happened (" in reason and "22 Dec 2026" in reason
    assert "about a minute" not in reason


def test_control_a_paper_start_with_level_1_off_is_todays_answer(paper_sdk_released):
    env = _start(OFF)
    assert "next_call" not in env
    assert env["deployment_id"] == "dep_x" and env["run_notes"]  # not vacuous: the start answered
