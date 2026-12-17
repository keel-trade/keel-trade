"""A paper start says the run is on paper, not live (R8W item 3; host walk 2026-12-16b, claude.ai P4).

Opus answered a ``keel_paper_deploy`` with "The paper run is live". The answer said ``status: "Paper"`` and the two
disclosures (simulated fills; the auto-pause) and never said, as a sentence, what the run is; "live" is the word Keel
keeps for a run with real capital. A start's ``run_notes`` now open with ``DEPLOY_RUNNING_LINE``: running on paper
(simulated), not live, and what live names. A fact (QD-103), one text on both profiles. Every paper start, every
account (the deploy is not behind level 1).

SEED (reversed by reversing the edit): ``paper_deploy._run_notes`` without ``DEPLOY_RUNNING_LINE.for_profile(),``
-> every arm here red but the scan control.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest
from keel.tools.outcomes import _paper_strings as ps
from keel.tools.outcomes._base import ToolContext


_RESPONSE = {
    "deployment_id": "dep_x",
    "strategy_id": "strat_y",
    "name": "Hype carry",
    "status": "LIVE",
    "schedule": "0 */4 * * *",
    "venue": {"code": "PAPER", "capital_class": "practice"},
}


def _deploy(monkeypatch, profile: str) -> dict:
    from keel.tools.outcomes import get

    client = MagicMock()
    client.post.return_value = dict(_RESPONSE)
    monkeypatch.setenv("KEEL_SERVER_PROFILE", profile)
    ctx = ToolContext(api_client=client, app_url="https://app.usekeel.io")
    return get("keel_paper_deploy").handler({"strategy_id": "strat_y"}, ctx).to_envelope()


@pytest.mark.parametrize("profile", ["full", "listed"])
def test_a_start_opens_with_on_paper_not_live(paper_sdk_released, monkeypatch, profile):
    env = _deploy(monkeypatch, profile)
    first = env["run_notes"].splitlines()[0]
    assert first == ps.DEPLOY_RUNNING_LINE.form(listed=profile == "listed")
    assert first.startswith("Running on paper (simulated), not live")
    assert "live names a run with real capital" in first


def test_the_hosted_text_block_carries_it(paper_sdk_released, monkeypatch):
    """The hosted connector draws the paper card from `_meta`; the text the model reads keeps the notes."""
    from keel.tools.outcomes._mcp_adapter import live_result

    env = _deploy(monkeypatch, "listed")
    text = live_result(json.dumps(env), "keel_paper_deploy").content[0].text
    assert ps.DEPLOY_RUNNING_LINE.listed in json.loads(text)["run_notes"]


def test_control_the_listed_form_names_no_banned_stem():
    """The listed form passes the policy scan's listed text rule (no deploy, trade, fund, go live …)."""
    from tests.test_policy_scan import FORBIDDEN_TEXT_RE

    assert FORBIDDEN_TEXT_RE.search(ps.DEPLOY_RUNNING_LINE.listed) is None
    assert ps.DEPLOY_RUNNING_LINE in ps.ALL_PAPER_STRINGS
