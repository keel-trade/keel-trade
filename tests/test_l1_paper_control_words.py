"""A paper restart or replace says the new run is on paper, not live (open list L1-01; Q-9805's other half, R8-W.md:175).

R8W gave a paper START `run_notes` opening with `DEPLOY_RUNNING_LINE` (claude.ai P4 read "The paper run is live").
`keel_paper_control`'s restart and replace also start a run, and their answers carried only the "Paper (simulated)"
label, the shape that let the model compose "live" in the first place. Now they carry the same line.

SEED (reversed by reversing the edit): drop the `"run_notes": DEPLOY_RUNNING_LINE.for_profile(),` entry from the
restart/replace answer → both restart arms red; the pause control stays green.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest
from keel.tools.outcomes import _paper_strings as ps
from keel.tools.outcomes._base import ToolContext


_RESTARTED = {
    "deployment_id": "dep_new",
    "status": "LIVE",
    "venue": {"code": "PAPER", "capital_class": "practice"},
    "restarted_from": "dep_old",
}


def _control(monkeypatch, profile: str, action: str, answer: dict) -> dict:
    from keel.tools.outcomes import get

    client = MagicMock()
    client.post.return_value = dict(answer)
    monkeypatch.setenv("KEEL_SERVER_PROFILE", profile)
    ctx = ToolContext(api_client=client, app_url="https://app.usekeel.io")
    return (
        get("keel_paper_control")
        .handler({"deployment_id": "dep_old", "action": action}, ctx)
        .to_envelope()
    )


@pytest.mark.parametrize("profile", ["full", "listed"])
def test_a_restart_says_the_new_run_is_on_paper_not_live(paper_sdk_released, monkeypatch, profile):
    env = _control(monkeypatch, profile, "restart", _RESTARTED)
    assert env["run_notes"] == ps.DEPLOY_RUNNING_LINE.form(listed=profile == "listed")
    assert env["run_notes"].startswith("Running on paper (simulated), not live")


def test_the_hosted_text_block_carries_it(paper_sdk_released, monkeypatch):
    from keel.tools.outcomes._mcp_adapter import live_result

    env = _control(monkeypatch, "listed", "restart", _RESTARTED)
    text = live_result(json.dumps(env), "keel_paper_control").content[0].text
    assert ps.DEPLOY_RUNNING_LINE.listed in text


def test_CONTROL_a_pause_starts_no_run_and_carries_no_line(paper_sdk_released, monkeypatch):
    env = _control(monkeypatch, "full", "pause", {"deployment_id": "dep_old", "status": "PAUSED"})
    assert "run_notes" not in env
