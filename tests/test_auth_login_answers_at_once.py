"""The local server's sign-in answers at once with its page, and the terminal's names `--key` up front.

Q-9818 (CONNECT walk F8, 2026-12-16): ``keel_auth_login`` ran the whole browser flow inside the call, so the agent got
nothing for up to 5 minutes, and the sign-in URL went only to the server's stderr, which hosts hide; when the browser
did not open, neither the agent nor the person could see the link. It now answers at once with the page's URL
(``sign_in_url``) while the same flow waits in the background; a later call returns the signed-in summary.

The auth is unchanged: the same ``keel.auth.browser_login`` (same PKCE flow, loopback redirect, client name, token
exchange and store) runs with the same arguments; only where its wait happens moved. Asserted below on its kwargs.

Q-9817 (F7): ``keel auth login`` over SSH printed a link whose redirect is ``127.0.0.1`` on the remote machine, then
named ``--key`` only after the 5-minute timeout. The API-key way in is now printed with the link, before the wait.

SEEDS (reversed by reversing the edit, 2026-12-16): (1) the handler waiting on ``sign_in.done`` instead of
``url_ready`` for a fresh sign-in (the old blocking call) reds the at-once arm, the fake sign-in releasing itself after
3 s so the seed cannot hang; (2) the ``no_browser_line`` print dropped from ``_try_open_browser`` reds the terminal
arm. Under (1) the while-open and error arms red too (the first call blocks until the fake ends); the
fast-sign-in control stays green under both.
"""

from __future__ import annotations

import threading
import time

import pytest
from keel import browser_login as bl
from keel.errors import AuthError
from keel.tools.outcomes import OUTCOMES
from keel.tools.outcomes import auth_login as auth_login_mod
from keel.tools.outcomes._base import ToolContext


URL = "https://app.usekeel.io/oauth/connect?redirect_uri=http%3A%2F%2F127.0.0.1%3A5123%2Fcallback&state=s"
ME = {
    "principal": {"id": "prin_abc"},
    "org": {"id": "org_xyz", "name": "Test Org", "plan": "free"},
    "credential_scopes": [],
}


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    # A machine with a browser; a CI box has no display, and there the tool answers with a code (below).
    monkeypatch.setattr("keel.browser_login.browser_can_open", lambda: True)
    auth_login_mod._OPEN = None
    yield
    auth_login_mod._OPEN = None


class _FakeSignIn:
    """``keel.auth.browser_login`` as a person signing in: the page first, then the wait until ``finish``."""

    def __init__(self, *, error: BaseException | None = None, give_up_after: float = 3.0):
        self.calls: list[dict] = []
        self.signed_in = threading.Event()
        self.error = error
        self.give_up_after = give_up_after

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        kwargs["on_url"](URL)
        self.signed_in.wait(self.give_up_after)
        if self.error is not None:
            raise self.error
        return ME


def _call(args=None):
    return OUTCOMES["keel_auth_login"].handler(args or {}, _ctx())


def _ctx():
    return ToolContext(
        is_tty=False, app_url="https://app.usekeel.io", share_url_root="https://usekeel.io/share"
    )


def test_the_first_call_answers_at_once_with_the_page(monkeypatch):
    fake = _FakeSignIn()
    monkeypatch.setattr("keel.auth.browser_login", fake)
    began = time.monotonic()
    env = _call().to_envelope()
    assert time.monotonic() - began < 2.0  # not the flow's wait
    assert env["authenticated"] is False
    assert env["sign_in"] == "waiting"
    assert env["sign_in_url"] == URL
    assert URL in env["url_line"] and URL in env["sign_in_line"]
    assert "hero_url" not in env  # no "View in Keel" link to a page the person cannot use yet
    # The auth is the same flow with the same arguments; only on_url is new.
    assert len(fake.calls) == 1
    call = fake.calls[0]
    assert callable(call.pop("on_url"))
    assert call == {
        "api_url": None,
        "include_live": False,
        "auth_surface": "mcp",
        "attach_decision": None,
    }

    # The person signs in; the next call returns the signed-in summary, from the same flow (no second listener).
    fake.signed_in.set()
    env = _call().to_envelope()
    assert env["authenticated"] is True and env["org_id"] == "org_xyz"
    assert len(fake.calls) == 1
    assert auth_login_mod._OPEN is None


def test_a_call_while_the_page_is_open_answers_with_the_same_page(monkeypatch):
    monkeypatch.setattr(auth_login_mod, "FINISH_WAIT_SECONDS", 0.2)
    fake = _FakeSignIn(give_up_after=10.0)
    monkeypatch.setattr("keel.auth.browser_login", fake)
    first = _call().to_envelope()
    second = _call().to_envelope()
    assert first["sign_in_url"] == second["sign_in_url"] == URL
    assert len(fake.calls) == 1
    fake.signed_in.set()
    assert _call().to_envelope()["authenticated"] is True


def test_a_failed_sign_in_is_raised_on_the_next_call(monkeypatch):
    fake = _FakeSignIn(error=AuthError("Login timed out."))
    monkeypatch.setattr("keel.auth.browser_login", fake)
    assert _call().to_envelope()["sign_in"] == "waiting"
    fake.signed_in.set()
    with pytest.raises(AuthError, match="timed out"):
        _call()
    assert auth_login_mod._OPEN is None


def test_control_a_sign_in_that_finishes_at_once_answers_signed_in(monkeypatch):
    calls: list[dict] = []

    def fast(**kwargs):
        calls.append(kwargs)
        return ME

    monkeypatch.setattr("keel.auth.browser_login", fast)
    env = _call().to_envelope()
    assert env["authenticated"] is True
    assert env["hero_url"] == "https://app.usekeel.io/settings"
    assert len(calls) == 1


def test_the_terminal_names_the_api_key_way_in_with_the_link(monkeypatch, capsys):
    monkeypatch.setattr(bl.webbrowser, "open", lambda url, new=0: False)
    bl._try_open_browser(URL)
    err = capsys.readouterr().err
    assert URL in err
    assert "keel auth login --key <your-api-key>" in err
    assert "settings?tab=api-keys" in err
    assert err.index(URL) < err.index("--key")  # the link, then the way in where it cannot finish


def test_where_no_browser_opens_it_answers_with_a_link_and_the_code(monkeypatch):
    from keel.browser_login import PairingCode

    link = "https://app.usekeel.io/oauth/device?user_code=BCDF-GHJK"
    approved = threading.Event()
    calls: list[dict] = []

    def pair(**kwargs):
        calls.append(kwargs)
        kwargs["on_code"](
            PairingCode("BCDF-GHJK", "https://app.usekeel.io/oauth/device", link, 600)
        )
        approved.wait(3.0)
        return ME

    monkeypatch.setattr("keel.browser_login.browser_can_open", lambda: False)
    monkeypatch.setattr("keel.auth.pair_login", pair)
    env = _call({"attach_anonymous_work": True}).to_envelope()
    assert (env["sign_in"], env["sign_in_url"], env["code"]) == ("waiting", link, "BCDF-GHJK")
    assert link in env["sign_in_line"] and "BCDF-GHJK" in env["sign_in_line"]
    assert 590 <= env["sign_in_seconds_left"] <= 600
    assert calls[0]["attach_decision"] is True
    approved.set()
    assert _call({"attach_anonymous_work": True}).to_envelope()["authenticated"] is True
    assert len(calls) == 1


def test_a_live_sign_in_never_becomes_a_code(monkeypatch):
    """A pairing cannot grant live trading, so asking for it keeps the browser flow."""
    fake = _FakeSignIn()
    monkeypatch.setattr("keel.browser_login.browser_can_open", lambda: False)
    monkeypatch.setattr("keel.auth.browser_login", fake)
    env = _call({"scope": "live"}).to_envelope()
    assert env["sign_in_url"] == URL and "code" not in env
    fake.signed_in.set()
