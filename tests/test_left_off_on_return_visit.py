"""Q-10634 (level 4 baseline: day 2 is fragile): a fresh session took 4 to 6 calls to find where things stood, and
no answer it opened with pointed at the read that says so, or at the records that keep day 1's reasons. Level 1's
keel_find and keel_record fixed that when used; the baseline's day-2 sessions opened with the all-books monitor
(20 of 40), the strategy search (10) and the account status (3).

With level 1 on and the service listing `find` and `overview`, those three answers carry `left_off`: the
``keel_find(question="overview")`` call and what it answers. Off (or a service without the overview), today's answer.

SEED (2026-12-17, reversed by reversing the edit): `left_off_call` returns None -> all four tests red, each at its
level 1 on assertion (each test's off control is asserted after it, and the call test's off controls hold).
"""

from __future__ import annotations

from unittest.mock import MagicMock

from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._handoff import LEFT_OFF_REASON, left_off_call


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset(_toolsets.LEVEL1_CAPABILITIES))
NO_OVERVIEW = _toolsets.Level1State(on=True, capabilities=frozenset({"find", "records"}))
CALL = {"tool": "keel_find", "args": {"question": "overview"}, "reason": LEFT_OFF_REASON}


def _run(tool: str, args: dict, routes: dict, state) -> dict:
    client = MagicMock()

    def fake_get(path, *, headers=None, **params):
        answer = routes.get(path, {})
        return answer(params) if callable(answer) else answer

    client.get.side_effect = fake_get
    ctx = ToolContext(api_client=client, app_url="https://app.usekeel.io", is_tty=False)
    with _toolsets.level1_context(state):
        return OUTCOMES[tool].handler(args, ctx).to_envelope()


def _monitor(state) -> dict:
    summaries = {
        "real": {"capital_class": "real", "deployments": []},
        "practice": {"capital_class": "practice", "deployments": []},
    }
    routes = {"/v1/deployments/portfolio/summary": lambda p: summaries[p.get("capital_class", "real")]}
    return _run("keel_live_monitor", {}, routes, state)


def _search(state, **args) -> dict:
    routes = {"/v1/strategies": {"data": [{"strategy_id": "str_a", "name": "A"}], "pagination": {}}}
    return _run("keel_strategy_search", {"limit": 20, **args}, routes, state)


def test_the_call_is_the_overview_with_level_1_on():
    with _toolsets.level1_context(ON):
        assert left_off_call() == CALL
    # Controls: off, and a service that lists find without the overview.
    assert left_off_call() is None
    with _toolsets.level1_context(NO_OVERVIEW):
        assert left_off_call() is None


def test_the_all_books_monitor_names_it():
    assert _monitor(ON)["left_off"] == CALL
    assert "left_off" not in _monitor(_toolsets.LEVEL1_OFF)


def test_the_first_search_page_names_it_and_a_later_page_does_not():
    assert _search(ON)["left_off"] == CALL
    assert "left_off" not in _search(ON, cursor="c2")
    assert "left_off" not in _search(_toolsets.LEVEL1_OFF)


def _status(monkeypatch, state) -> dict:
    from unittest.mock import patch

    monkeypatch.setenv("KEEL_API_KEY", "keel_test_key")
    identity = {"principal": {"id": "prn_x"}, "org": {"id": "org_x", "plan": "free"}, "credential_scopes": []}
    with (
        patch("keel.auth.get_identity", return_value=identity),
        patch("keel.client.KeelClient.get", return_value={"balances": []}),
        _toolsets.level1_context(state),
    ):
        return OUTCOMES["keel_account_status"].handler({}, ToolContext()).to_envelope()


def test_the_account_status_carries_it_as_a_level_1_key(monkeypatch):
    """The status answer carries it with level 1 on, and the key has a channel home and a text line (the claude.ai
    text block)."""
    from keel.tools.outcomes._channels import CHANNEL_MAP, LEVEL1_TEXT_LINES

    assert _status(monkeypatch, ON)["left_off"] == CALL
    assert "left_off" not in _status(monkeypatch, _toolsets.LEVEL1_OFF)
    assert "left_off" in CHANNEL_MAP["status"].level1_structured
    assert ("left_off", "left off", None) in LEVEL1_TEXT_LINES["status"]
