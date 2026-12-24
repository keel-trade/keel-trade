"""`keel auth logout` ends the login on the server, then clears the file (Q-11289)."""

from __future__ import annotations

import json

import httpx
import pytest
import respx
from click.testing import CliRunner
from keel.cli.main import cli
from keel.config import load_file_config, save_config
from keel.token_store import store_oauth_tokens, store_wallet_session

from ._wallet_fakes import API, WALLET_ENV, stored_session


APP = "https://staging-app.example.test"
REVOKE = f"{API}/v1/auth/oauth/revoke"


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for name in (*WALLET_ENV, "KEEL_API_URL", "KEEL_APP_URL"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def revoke():
    with respx.mock(assert_all_called=False) as router:
        yield router.post(REVOKE).respond(200)


def _login():
    store_oauth_tokens(access_token="at", refresh_token="krt_mine", expires_in=3600, api_url=API)


def _paste_key():
    config = load_file_config()
    config.api_key, config.api_url = "nb_ag_shared", API
    save_config(config)


def _logout() -> dict:
    result = CliRunner().invoke(cli, ["--format", "json", "auth", "logout"])
    assert result.exit_code == 0, result.output
    stored = load_file_config()
    assert (stored.api_key, stored.refresh_token, stored.wallet_session) == (None, None, None)
    return json.loads(result.output)


def test_the_login_is_ended_on_the_server_before_the_file_is_cleared(revoke):
    _login()
    held = []
    revoke.side_effect = lambda request: (
        held.append(load_file_config().refresh_token) or httpx.Response(200)
    )
    assert _logout() == {"logged_out": True, "login_ended": True}
    (call,) = revoke.calls
    assert json.loads(call.request.content)["token"] == "krt_mine"
    assert held == ["krt_mine"]  # still stored while the server was asked
    # Again, with nothing stored: nothing is sent and nothing fails.
    assert _logout() == {"logged_out": True} and len(revoke.calls) == 1


@pytest.mark.parametrize(
    "answer", [httpx.ConnectError("down"), httpx.ReadTimeout("slow"), 404, 429, 503], ids=str
)
def test_a_server_that_does_not_confirm_still_clears_and_says_so(revoke, answer):
    _login()
    revoke.side_effect = answer if isinstance(answer, Exception) else None
    if isinstance(answer, int):
        revoke.respond(answer)
    said = _logout()
    assert said["login_ended"] is False
    assert "may still work" in said["warning"] and f"{APP}/agents" in said["warning"]
    assert "krt_mine" not in json.dumps(said)


def test_an_address_that_cannot_be_called_still_clears():
    store_oauth_tokens(
        access_token="at", refresh_token="krt_mine", expires_in=1, api_url="https://host:port"
    )
    assert _logout()["login_ended"] is False


def test_an_interrupted_logout_still_clears(revoke):
    _login()
    revoke.side_effect = KeyboardInterrupt
    CliRunner().invoke(cli, ["auth", "logout"])
    assert load_file_config().refresh_token is None


def test_the_login_goes_to_the_server_it_came_from(revoke, monkeypatch):
    _login()
    monkeypatch.setenv("KEEL_API_URL", "https://elsewhere.example.test")
    assert _logout()["login_ended"] is True and len(revoke.calls) == 1


def test_a_pasted_key_is_left_alone_and_the_person_is_told(revoke):
    _paste_key()
    said = _logout()
    assert not revoke.called and "login_ended" not in said
    assert "still works" in said["note"] and f"{APP}/settings?tab=api-keys" in said["note"]
    assert "nb_ag_shared" not in json.dumps(said)


def test_a_live_wallet_session_is_said_to_end_by_itself(revoke):
    store_wallet_session(stored_session())
    assert "ends by itself at" in _logout()["note"]
    store_wallet_session(stored_session(minutes=-1))  # control: already over
    assert _logout() == {"logged_out": True}
    assert not revoke.called
