"""Q-9725: a key with no account scope (every default API key) reads no accounts. With level 1 on,
``keel_accounts_list`` says so as its answer (``accounts_readable: false``, where the accounts are seen, where paper
books are read) instead of failing; no ``accounts`` list is given (an empty one reads as "no accounts"). Level 1 off:
today's refusal. The skill test (level 2, batch 9) met the refusal in 10 of 15 deploy-and-monitor runs on the local
profile."""

from __future__ import annotations

import json

import pytest

from keel.errors import KeelError, translate_http_error
from keel.tools.outcomes import OUTCOMES, ToolContext, _bootstrap
from keel.tools.outcomes import _toolsets
from keel.tools.outcomes._toolsets import LEVEL1_CAPABILITIES, Level1State


_bootstrap()


def _body(reason: str) -> str:
    return json.dumps(
        {
            "type": "https://api.usekeel.io/errors/forbidden",
            "title": "Forbidden",
            "status": 403,
            "detail": "This credential's scopes don't allow account.read.",
            "reasons": [reason],
        }
    )


class _Refusing:
    def __init__(self, reason: str):
        self.reason = reason
        self.paths: list[str] = []

    def get(self, path, **params):
        self.paths.append(path)
        raise translate_http_error(403, _body(self.reason))


@pytest.fixture(autouse=True)
def _local(monkeypatch):
    monkeypatch.delenv("KEEL_SERVER_PROFILE", raising=False)
    monkeypatch.delenv("KEEL_EXECUTION_MODE", raising=False)


def _call(args: dict, reason: str = "credential:scope_denied:account.read", on: bool = True):
    client = _Refusing(reason)
    state = Level1State(on=True, capabilities=LEVEL1_CAPABILITIES) if on else Level1State(on=False)
    with _toolsets.level1_context(state):
        result = OUTCOMES["keel_accounts_list"].handler(args, ToolContext(api_client=client))
    assert client.paths  # the route was asked (not vacuous)
    return result


@pytest.mark.parametrize("args", [{}, {"account_id": "acc_1"}])
def test_a_key_with_no_account_scope_gets_an_answer_not_a_failure(args):
    """SEED (reversed by reversing the edit): ``_unreadable`` returns None -> this raises the refusal."""
    out = _call(args).to_envelope()
    assert out["accounts_readable"] is False
    assert "account scope" in out["note"] and "keel_live_monitor" in out["note"]
    assert "accounts" not in out and "account" not in out
    assert out["next_call"]["tool"] == "keel_live_monitor"
    assert out["hero_url"].endswith("/accounts")


def test_control_level1_off_keeps_todays_refusal():
    with pytest.raises(KeelError):
        _call({}, on=False)


def test_control_another_refusal_still_fails():
    with pytest.raises(KeelError):
        _call({}, reason="role:viewer_cannot:account.read")
