"""`keel auth login --pair`: RFC 8628 against agentic-finance contracts.md."""

from __future__ import annotations

import json
from urllib.parse import parse_qs

import httpx
import pytest
import respx
from click.testing import CliRunner
from keel import browser_login as bl
from keel import pending_pairing
from keel.cli.main import cli
from keel.config import load_file_config
from keel.errors import AuthError

from ._wallet_fakes import API, WALLET_ENV


DEVICE_CODE = "kdc_secret-device-code"
GRANT = {
    "device_code": DEVICE_CODE,
    "user_code": "BCDF-GHJK",
    "verification_uri": "https://app.example.test/oauth/device",
    "verification_uri_complete": "https://app.example.test/oauth/device?user_code=BCDF-GHJK",
    "expires_in": 600,
    "interval": 5,
}
TOKENS = {"access_token": "at", "refresh_token": "rt", "expires_in": 3600, "scope": "strategy.read"}


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for name in (*WALLET_ENV, "SSH_CONNECTION", "SSH_CLIENT", "SSH_TTY"):
        monkeypatch.delenv(name, raising=False)


class Clock:
    def __init__(self):
        self.now, self.waits = 0.0, []

    def sleep(self, seconds):
        self.waits.append(seconds)
        self.now += seconds


def refusal(error):
    return httpx.Response(400, json={"error": error, "error_description": "x"})


def _pair(*polls, grant=GRANT, clock=None, shown=None):
    clock = clock or Clock()
    with respx.mock(assert_all_called=False) as router:
        start = router.post(f"{API}/v1/auth/oauth/device_authorization").respond(200, json=grant)
        token = router.post(f"{API}/v1/auth/oauth/token").mock(side_effect=list(polls))
        try:
            result = bl.run_pairing(
                api_url=API,
                on_code=(shown.append if shown is not None else lambda code: None),
                sleep=clock.sleep,
                clock=lambda: clock.now,
            )
        finally:
            _pair.start, _pair.polls = start.calls, token.calls
    return result


def test_the_requests_are_the_contracts_and_the_interval_is_the_servers():
    clock, shown = Clock(), []
    result = _pair(
        refusal("authorization_pending"), httpx.Response(200, json=TOKENS), clock=clock, shown=shown
    )
    assert (result.access_token, result.refresh_token) == ("at", "rt")
    asked = parse_qs(_pair.start[0].request.read().decode())
    assert asked["client_id"] == ["keel-cli"] and asked["scope"] == ["base"]
    assert parse_qs(_pair.polls[0].request.read().decode()) == {
        "grant_type": ["urn:ietf:params:oauth:grant-type:device_code"],
        "device_code": [DEVICE_CODE],
        "client_id": ["keel-cli"],
    }
    assert clock.waits == [5, 5]
    assert shown[0].user_code == "BCDF-GHJK" and DEVICE_CODE not in repr(shown[0])
    assert "at" not in repr(result).split("'")


def test_slow_down_lengthens_every_later_wait():
    clock = Clock()
    pending = refusal("authorization_pending")
    _pair(refusal("slow_down"), pending, httpx.Response(200, json=TOKENS), clock=clock)
    assert clock.waits == [5, 10, 10]


def test_a_failed_poll_is_not_the_end():
    _pair(httpx.ConnectError("down"), httpx.Response(503), httpx.Response(200, json=TOKENS))


@pytest.mark.parametrize(
    ("error", "says"),
    [
        ("access_denied", "was denied"),
        ("expired_token", "expired"),
        ("invalid_grant", "did not accept"),
    ],
)
def test_a_final_answer_ends_it_with_one_sentence(error, says):
    with pytest.raises(AuthError, match=says) as caught:
        _pair(refusal(error))
    assert len(_pair.polls) == 1 and caught.value.error_code == error
    assert str(caught.value).count(".") == 1 and DEVICE_CODE not in str(caught.value.to_envelope())


def test_it_stops_when_the_code_expires():
    with pytest.raises(AuthError, match="expired"):
        _pair(*[refusal("authorization_pending")] * 50, grant={**GRANT, "expires_in": 12})
    assert len(_pair.polls) == 2


def test_a_server_without_pairing_says_so():
    with respx.mock:
        respx.post(f"{API}/v1/auth/oauth/device_authorization").respond(404)
        with pytest.raises(AuthError, match="no sign-in by code"):
            bl.run_pairing(api_url=API)


# ── when it is used ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("platform", "env", "opens"),
    [
        ("darwin", {}, True),
        ("darwin", {"SSH_CONNECTION": "1 2 3 4"}, False),
        ("linux", {}, False),
        ("linux", {"DISPLAY": ":0"}, True),
        ("linux", {"DISPLAY": ":0", "SSH_TTY": "/dev/pts/0"}, False),
        ("linux", {"WAYLAND_DISPLAY": "wayland-0"}, True),
        ("win32", {}, True),
    ],
)
def test_where_a_browser_can_finish_the_sign_in(monkeypatch, platform, env, opens):
    for name in ("DISPLAY", "WAYLAND_DISPLAY"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(bl.sys, "platform", platform)
    monkeypatch.setattr(bl.shutil, "which", lambda name: None)
    assert bl.browser_can_open() is opens


ME = {"principal": {"id": "prn_X"}, "org": {"id": "org_Y", "plan": "trader"}}


@pytest.fixture
def logins(monkeypatch):
    used = []
    monkeypatch.setenv("KEEL_AGENT_MODE", "false")
    monkeypatch.setattr("keel.auth.pair_login", lambda **kw: used.append("pair") or ME)
    monkeypatch.setattr("keel.auth.pair_login_in_steps", lambda **kw: used.append("steps") or ME)
    monkeypatch.setattr("keel.auth.browser_login", lambda **kw: used.append("browser") or ME)
    return used


@pytest.mark.parametrize(
    ("args", "opens", "used"),
    [
        ([], True, ["browser"]),
        ([], False, ["steps"]),
        (["--pair"], True, ["steps"]),
        (["--no-browser"], True, ["steps"]),
    ],
)
def test_which_login_runs(monkeypatch, logins, args, opens, used):
    monkeypatch.setattr(bl, "browser_can_open", lambda: opens)
    result = CliRunner().invoke(cli, ["auth", "login", *args])
    assert result.exit_code == 0, result.output
    assert logins == used


def test_a_terminal_waits_and_a_captured_run_answers_in_steps(monkeypatch, logins):
    """CliRunner's stderr is no terminal, so every other test here takes the stepped path."""
    monkeypatch.setattr(
        "click.testing._NamedTextIOWrapper.isatty", lambda self: True, raising=False
    )
    assert CliRunner().invoke(cli, ["auth", "login", "--pair"]).exit_code == 0
    assert logins == ["pair"]


def test_at_a_prompt_a_login_answers_in_words(logins):
    said = CliRunner().invoke(cli, ["--format", "human", "auth", "login", "--pair"]).output
    assert said.splitlines()[0] == "Signed in with your Keel account: org_Y (trader plan)."
    assert "  keel status" in said and "[" not in said and "prn_X" not in said


def test_pairing_works_in_agent_mode_when_asked_for(monkeypatch, logins):
    monkeypatch.setenv("KEEL_AGENT_MODE", "true")
    assert CliRunner().invoke(cli, ["auth", "login", "--pair"]).exit_code == 0
    assert logins == ["steps"]


@pytest.mark.parametrize(
    ("args", "opens"),
    [
        (["--pair", "--scope", "live"], True),
        (["--scope", "live"], False),
        (["--pair", "--key", "k"], True),
    ],
)
def test_a_code_never_asks_for_live_or_takes_a_key(monkeypatch, logins, args, opens):
    monkeypatch.setattr(bl, "browser_can_open", lambda: opens)
    assert CliRunner().invoke(cli, ["auth", "login", *args]).exit_code == 2
    assert logins == []


def test_a_paired_login_is_stored_like_any_login(monkeypatch, capsys):
    monkeypatch.setattr(bl.time, "sleep", lambda s: None)
    with respx.mock:
        respx.post(f"{API}/v1/auth/oauth/device_authorization").respond(200, json=GRANT)
        respx.post(f"{API}/v1/auth/oauth/token").respond(200, json=TOKENS)
        respx.get(f"{API}/v1/me").respond(200, json=ME)
        from keel.auth import pair_login

        assert pair_login(API) == ME
    stored = load_file_config()
    assert (stored.api_key, stored.refresh_token, stored.api_url) == ("at", "rt", API)
    printed = capsys.readouterr()
    assert "BCDF-GHJK" in printed.err and GRANT["verification_uri"] in printed.err
    assert printed.out == "" and DEVICE_CODE not in printed.err
    # The one-step link comes first, then the code to compare it with.
    assert printed.err.index(GRANT["verification_uri_complete"]) < printed.err.index("  BCDF-GHJK")


# ── in steps, where the output is read only once the command ends ────────────


@pytest.fixture
def server(monkeypatch):
    """Keel's two pairing endpoints, with the answers to its polls; sleeping moves the clocks."""
    clock = Clock()
    monkeypatch.setattr(pending_pairing.time, "time", lambda: 1_000_000 + clock.now)
    monkeypatch.setattr(
        pending_pairing,
        "wait_for_approval",
        lambda pairing, **kw: bl.wait_for_approval(
            pairing, sleep=clock.sleep, clock=lambda: clock.now, **kw
        ),
    )
    with respx.mock(assert_all_called=False) as router:
        router.start = router.post(f"{API}/v1/auth/oauth/device_authorization").respond(
            200, json=GRANT
        )
        router.token = router.post(f"{API}/v1/auth/oauth/token").mock(
            return_value=refusal("authorization_pending")
        )
        router.get(f"{API}/v1/me").respond(200, json=ME)
        router.clock = clock
        yield router


def _step():
    result = CliRunner().invoke(
        cli, ["--format", "json", "auth", "login", "--pair", "--api-url", API]
    )
    assert DEVICE_CODE not in result.output
    return result


def test_the_first_run_answers_at_once_and_a_later_one_signs_in(server):
    first = _step()
    said = json.loads(first.output)
    assert first.exit_code == 0 and said["authenticated"] is False and said["sign_in"] == "waiting"
    assert said["sign_in_url"] == GRANT["verification_uri_complete"] and said["code"] == "BCDF-GHJK"
    assert "keel auth login --pair" in said["next"][0]
    assert not server.token.called and server.clock.now == 0
    stored = pending_pairing._path()
    assert stored.stat().st_mode & 0o777 == 0o600

    still = json.loads(_step().output)  # nobody approved yet: the same code, after a short wait
    assert (still["sign_in"], still["code"]) == ("waiting", "BCDF-GHJK")
    assert 0 < server.clock.now <= pending_pairing.PATIENCE_SECONDS
    assert still["sign_in_seconds_left"] < said["sign_in_seconds_left"]

    server.token.mock(return_value=httpx.Response(200, json=TOKENS))
    done = json.loads(_step().output)
    assert done["authenticated"] is True and len(server.start.calls) == 1
    assert load_file_config().api_key == "at" and not stored.exists()


@pytest.mark.parametrize("error", ["access_denied", "invalid_grant"])
def test_a_refused_code_ends_and_the_next_run_starts_another(server, error):
    _step()
    server.token.mock(return_value=refusal(error))
    refused = _step()
    assert refused.exit_code == 4 and "keel auth login --pair" in refused.output
    assert json.loads(_step().output)["sign_in"] == "waiting" and len(server.start.calls) == 2


def test_an_expired_code_is_replaced_not_waited_on(server):
    _step()
    server.clock.now += GRANT["expires_in"]
    assert json.loads(_step().output)["sign_in_seconds_left"] == GRANT["expires_in"]
    assert len(server.start.calls) == 2 and not server.token.called


def test_a_code_from_another_server_is_not_used_and_logout_drops_it(server):
    _step()
    assert pending_pairing._load("https://other.example.test") is None
    assert CliRunner().invoke(cli, ["auth", "logout"]).exit_code == 0
    assert not pending_pairing._path().exists()
