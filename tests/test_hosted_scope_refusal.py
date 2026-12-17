"""Q-8373: a missing-scope refusal on a host never sends the caller to a CLI command.

keel-api answers a missing credential scope with "Re-authenticate with the required scope (`keel auth login`) or use
an API key that has it." That is right for the CLI. On a hosted connection there is no such command, and until this
fix the sentence reached the agent word for word (the screen list on Claude, 2026-11-14 and 2026-11-23).
"""

from __future__ import annotations

import json

import pytest


_SENTENCE = (
    "This credential's scopes don't allow sharing.read. Re-authenticate with the required scope "
    "(`keel auth login`) or use an API key that has it."
)


def _body(*reasons: str) -> str:
    return json.dumps(
        {
            "type": "https://api.usekeel.io/errors/forbidden",
            "title": "Forbidden",
            "status": 403,
            "detail": _SENTENCE,
            "reasons": list(reasons),
        }
    )


@pytest.fixture
def listed(monkeypatch):
    monkeypatch.setenv("KEEL_SERVER_PROFILE", "listed")


def test_a_hosted_scope_refusal_names_the_action_and_the_way_out(listed):
    from keel.errors import translate_http_error

    err = translate_http_error(403, _body("credential:scope_denied:sharing.read"))
    text = json.dumps(err.to_envelope())
    assert "keel auth login" not in text and "API key" not in text
    assert str(err) == "This connection's permissions do not include sharing.read."
    assert "Reconnecting the Keel connector" in err.suggestion and "keel_feedback" in err.suggestion
    assert err.recovery_tool is None
    # the machine half is unchanged: the code, and the reason a tool can read
    assert err.error_code == "insufficient_entitlements"
    assert err.server_reasons == ("credential:scope_denied:sharing.read",)


def test_the_cli_keeps_keel_apis_sentence(monkeypatch):
    """The control: with the local tools registered, the same body reads as keel-api wrote it."""
    from keel.errors import translate_http_error

    monkeypatch.delenv("KEEL_SERVER_PROFILE", raising=False)
    monkeypatch.delenv("KEEL_EXECUTION_MODE", raising=False)
    err = translate_http_error(403, _body("credential:scope_denied:sharing.read"))
    assert str(err) == _SENTENCE


def test_a_hosted_refusal_that_is_not_a_missing_scope_is_unchanged(listed):
    """A role refusal on a host keeps the server's own sentence and the status pointer."""
    from keel.errors import translate_http_error

    err = translate_http_error(403, _body("role:viewer_cannot:sharing.read"))
    assert str(err) == _SENTENCE
    assert "keel_account_status" in err.suggestion


def _local(monkeypatch):
    monkeypatch.delenv("KEEL_SERVER_PROFILE", raising=False)
    monkeypatch.delenv("KEEL_EXECUTION_MODE", raising=False)


def test_a_local_credential_with_no_account_scope_is_pointed_at_the_paper_monitor_not_a_login(monkeypatch):
    """I-2 (round 3c, 3C-39's other half; ``W16-opus/answers/14-accounts-list.err``): with level 1 on, a CLI or
    local credential with no ``account.read`` hears that it has no account scope and that paper books are read
    with the live monitor; its next call is the monitor, never a re-login with live scope."""
    from keel.errors import translate_http_error
    from keel.tools.outcomes import _toolsets
    from keel.tools.outcomes._toolsets import LEVEL1_CAPABILITIES, Level1State

    _local(monkeypatch)
    body = _body("credential:scope_denied:account.read")
    with _toolsets.level1_context(Level1State(on=True, capabilities=LEVEL1_CAPABILITIES)):
        err = translate_http_error(403, body)
    assert "no account scope" in str(err) and "keel live monitor" in str(err)
    assert "keel_live_monitor" in str(err)
    assert err.recovery_tool == "keel_live_monitor"
    assert "auth" not in (err.recovery_tool or "") and "scope='live'" not in (err.suggestion or "")
    assert err.server_reasons == ("credential:scope_denied:account.read",)
    # Off: today's words and today's re-login pointer, byte for byte.
    with _toolsets.level1_context(Level1State(on=False)):
        off = translate_http_error(403, body)
    assert str(off) == _SENTENCE and off.recovery_tool == "keel_auth_login"
    # Control: another missing scope with level 1 on reads as before.
    with _toolsets.level1_context(Level1State(on=True, capabilities=LEVEL1_CAPABILITIES)):
        other = translate_http_error(403, _body("credential:scope_denied:sharing.read"))
    assert str(other) == _SENTENCE and other.recovery_tool == "keel_auth_login"
