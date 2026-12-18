"""``keel connector token`` (agent-first-reach spec 03 §6): a hosted-connector token from a connector key.

The command is a thin wrapper over one request, so the tests drive the real command (Click's runner) and the real
module, with Keel's token address answered at the HTTP transport (respx; the suite has no network). They hold:

* standard output is the token and nothing else (``--header``: the one JSON header object), because Claude Code's
  ``headersHelper`` and Codex's ``http_headers_helper`` read it whole;
* the request is the standard client-credentials form with the key as ``client_secret``, sent to the configured API;
* the token is remembered in an owner-only file that never holds the key, reused until five minutes before it
  ends, and never reused for another key or another API;
* the key comes from ``KEEL_CONNECTOR_KEY`` only, never ``KEEL_API_KEY``;
* every failure is one line on standard error, exit code 1, nothing on standard output, and never the key;
* a connector key given to ``keel auth login --key`` is refused (keel-api answers 401 to its ``/v1/me`` check) and
  is not stored;
* it is a CLI command only: no outcome tool carries it, so the hosted connector never lists it.
"""

from __future__ import annotations

import base64
import json
import stat
import time
from urllib.parse import parse_qs

import httpx
import keel
import pytest
import respx
from click.testing import CliRunner
from keel import config as keel_config
from keel import connector
from keel.cli.main import cli


KEY = "nb_ck_" + "k" * 43
OTHER_KEY = "nb_ck_" + "z" * 43
API_KEY = "nb_ag_" + "a" * 43
API = "https://api.usekeel.io"
URL = f"{API}/v1/auth/oauth/token"
HOSTED = "https://mcp.usekeel.io/mcp"
STAGING_API = "https://staging-api.tailf4d598.ts.net"
STAGING_HOSTED = "https://staging-mcp.example.test/mcp"


def make_token(sub: str, aud: str = HOSTED, *, now: float | None = None) -> str:
    """A token shaped as Keel mints one: the command reads its claims before using it
    (tests/test_connector_cli_address.py holds that check)."""

    def part(obj: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")

    now = int(time.time() if now is None else now)
    claims = {"sub": sub, "aud": aud, "token_use": "access", "iat": now, "exp": now + 3600}
    return f"{part({'alg': 'HS256'})}.{part(claims)}.c2ln"


TOKEN = make_token("first")
SECOND = make_token("second")
STAGING_TOKEN = make_token("staging", STAGING_HOSTED)


@pytest.fixture(autouse=True)
def _environment(monkeypatch, tmp_path):
    monkeypatch.setattr(keel_config, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(keel_config, "CONFIG_FILE", tmp_path / "config.yaml")
    monkeypatch.setenv("KEEL_CONNECTOR_KEY", KEY)
    for name in ("KEEL_API_KEY", "KEEL_API_URL", "KEEL_CONNECTOR_RESOURCE"):
        monkeypatch.delenv(name, raising=False)
    yield tmp_path


def _granted(token: str = TOKEN, expires_in: int = 3600) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "access_token": token,
            "token_type": "Bearer",
            "expires_in": expires_in,
            "scope": "base",
        },
    )


def _run(*argv: str):
    return CliRunner().invoke(cli, ["connector", "token", *argv])


def _assert_one_error_line(result, *needles: str) -> str:
    assert result.exit_code == 1, (result.exit_code, result.output)
    assert result.stdout == ""
    lines = result.stderr.strip().splitlines()
    assert len(lines) == 1, lines
    assert lines[0].startswith("keel connector token: ")
    for needle in needles:
        assert needle in lines[0], lines[0]
    assert KEY not in result.stderr and KEY[6:] not in result.stderr
    return lines[0]


@respx.mock
def test_it_prints_the_token_and_nothing_else():
    route = respx.post(URL).mock(return_value=_granted())
    result = _run()
    assert result.exit_code == 0, result.output
    assert result.stdout == TOKEN + "\n"
    assert result.stderr == ""

    request = route.calls.last.request
    form = parse_qs(request.content.decode())
    assert form == {
        "grant_type": ["client_credentials"],
        "client_secret": [KEY],
        "resource": [HOSTED],
    }
    assert "authorization" not in request.headers
    assert request.headers["user-agent"].startswith("Keel CLI")


@respx.mock
def test_header_prints_the_one_header_object():
    respx.post(URL).mock(return_value=_granted())
    result = _run("--header")
    assert result.exit_code == 0, result.output
    assert result.stdout == json.dumps({"Authorization": f"Bearer {TOKEN}"}) + "\n"
    assert json.loads(result.stdout) == {"Authorization": f"Bearer {TOKEN}"}


@respx.mock
def test_the_token_is_remembered_in_an_owner_only_file_without_the_key(_environment):
    route = respx.post(URL).mock(side_effect=[_granted(TOKEN), _granted(SECOND)])
    assert _run().stdout == TOKEN + "\n"
    assert _run().stdout == TOKEN + "\n"
    assert _run("--header").stdout == json.dumps({"Authorization": f"Bearer {TOKEN}"}) + "\n"
    assert route.call_count == 1  # a helper run on every connection asks Keel once

    cache = _environment / connector.CACHE_FILE_NAME
    assert stat.S_IMODE(cache.stat().st_mode) == 0o600
    text = cache.read_text()
    assert KEY not in text and KEY[6:] not in text
    assert json.loads(text)["access_token"] == TOKEN

    # --fresh asks again and remembers the new one.
    assert _run("--fresh").stdout == SECOND + "\n"
    assert route.call_count == 2
    assert _run().stdout == SECOND + "\n"
    assert route.call_count == 2


@respx.mock
def test_a_remembered_token_is_reused_until_five_minutes_before_it_ends(monkeypatch):
    clock = {"now": float(int(time.time()))}
    # Minted at the test's own clock: the margin is measured to the token's own ``exp``
    # as well as to the answer's ``expires_in``.
    first = make_token("first", now=clock["now"])
    second = make_token("second", now=clock["now"] + 3300)
    route = respx.post(URL).mock(side_effect=[_granted(first), _granted(second)])
    monkeypatch.setattr(connector.time, "time", lambda: clock["now"])
    assert connector.REUSE_MARGIN_SECONDS == 300

    assert connector.connector_token() == first
    clock["now"] += 3600 - 301  # 5 min 1 s of life left: still reused
    assert connector.connector_token() == first
    assert route.call_count == 1
    clock["now"] += 1  # exactly the margin left: a new one
    assert connector.connector_token() == second
    assert route.call_count == 2


@respx.mock
def test_another_key_or_another_api_never_gets_the_remembered_token(monkeypatch):
    prod = respx.post(URL).mock(side_effect=[_granted(TOKEN), _granted(SECOND)])
    staging = respx.post(f"{STAGING_API}/v1/auth/oauth/token").mock(
        return_value=_granted(STAGING_TOKEN)
    )
    assert connector.connector_token() == TOKEN
    assert connector.connector_token(key=OTHER_KEY) == SECOND
    assert parse_qs(prod.calls.last.request.content.decode())["client_secret"] == [OTHER_KEY]

    monkeypatch.setenv("KEEL_API_URL", STAGING_API)
    monkeypatch.setenv("KEEL_CONNECTOR_RESOURCE", STAGING_HOSTED)
    assert connector.connector_token() == STAGING_TOKEN
    assert staging.call_count == 1 and prod.call_count == 2


@respx.mock
def test_the_python_export_is_the_same_call():
    respx.post(URL).mock(return_value=_granted())
    assert keel.connector_token() == TOKEN
    assert connector.authorization_header(TOKEN) == {"Authorization": f"Bearer {TOKEN}"}


@respx.mock
def test_the_key_is_read_from_its_own_variable_never_the_api_keys(monkeypatch):
    route = respx.post(URL).mock(return_value=_granted())
    monkeypatch.delenv("KEEL_CONNECTOR_KEY")
    monkeypatch.setenv("KEEL_API_KEY", KEY)
    line = _assert_one_error_line(_run(), "KEEL_CONNECTOR_KEY is not set", "settings?tab=api-keys")
    assert "Hosted connector" in line
    assert route.call_count == 0


@respx.mock
def test_a_value_that_is_no_keel_key_is_refused_before_any_request(monkeypatch):
    route = respx.post(URL).mock(return_value=_granted())
    monkeypatch.setenv("KEEL_CONNECTOR_KEY", "sk-not-a-keel-key")
    _assert_one_error_line(_run(), "must hold one connector key", "nb_ck_")
    assert "sk-not-a-keel-key" not in _run().stderr
    assert route.call_count == 0


@respx.mock
def test_an_api_key_is_never_sent_to_the_token_address(monkeypatch):
    """An API key (``nb_ag_``) is refused by its shape. It is the wrong kind of key, and
    a year-long secret that signs in the REST API has no business on this request."""
    route = respx.post(URL).mock(return_value=_granted())
    monkeypatch.setenv("KEEL_CONNECTOR_KEY", API_KEY)
    line = _assert_one_error_line(
        _run(), "an API key, not a connector key", "settings?tab=api-keys", "Hosted connector"
    )
    assert API_KEY not in line and API_KEY[6:] not in line
    assert route.call_count == 0


def _refused(status: int, error: str, description: str, code: str = "token_invalid", **headers):
    return httpx.Response(
        status,
        json={
            "error": error,
            "error_description": description,
            "detail": description,
            "code": code,
            "status": status,
        },
        headers=headers,
    )


@pytest.mark.parametrize(
    "response, needles",
    [
        pytest.param(
            _refused(400, "unauthorized_client", "This is an API key, for the keel CLI…"),
            (
                "an API key, not a connector key",
                "https://app.usekeel.io/settings?tab=api-keys",
                "Hosted connector",
            ),
            id="an-api-key",
        ),
        pytest.param(
            _refused(401, "invalid_client", "This key has been revoked."),
            ("Keel refused the connector key", "This key has been revoked."),
            id="revoked",
        ),
        pytest.param(
            _refused(401, "invalid_client", "This key has expired.", code="token_expired"),
            ("The connector key has expired", "https://app.usekeel.io/settings?tab=api-keys"),
            id="expired",
        ),
        pytest.param(
            httpx.Response(
                429, json={"detail": "Too many requests"}, headers={"Retry-After": "1800"}
            ),
            ("Too many token requests", "Try again in 1800 seconds"),
            id="limit-reached",
        ),
        pytest.param(
            httpx.Response(
                500, json={"error": "server_error", "error_description": "retry shortly."}
            ),
            ("Keel answered 500", "retry shortly"),
            id="keel-side",
        ),
        pytest.param(
            httpx.Response(200, json={"token_type": "Bearer"}),
            ("held no token",),
            id="no-token-in-the-answer",
        ),
    ],
)
@respx.mock
def test_each_failure_is_one_line_on_standard_error(response, needles, _environment):
    respx.post(URL).mock(return_value=response)
    _assert_one_error_line(_run(), *needles)
    _assert_one_error_line(_run("--header"), *needles)
    assert not (_environment / connector.CACHE_FILE_NAME).exists()  # nothing remembered


@respx.mock
def test_keel_out_of_reach_is_one_line_too():
    respx.post(URL).mock(side_effect=httpx.ConnectError("no route"))
    _assert_one_error_line(_run(), "Could not reach Keel at https://api.usekeel.io", "ConnectError")


@respx.mock
def test_the_staging_api_names_the_staging_app(monkeypatch):
    monkeypatch.setenv("KEEL_API_URL", STAGING_API)
    monkeypatch.setenv("KEEL_CONNECTOR_RESOURCE", STAGING_HOSTED)
    respx.post(f"{STAGING_API}/v1/auth/oauth/token").mock(
        return_value=_refused(400, "unauthorized_client", "This is an API key.")
    )
    _assert_one_error_line(_run(), "https://staging-app.tailf4d598.ts.net/settings?tab=api-keys")


@respx.mock
def test_a_connector_key_is_refused_at_keel_auth_login(_environment):
    """`keel auth login --key` checks a key with GET /v1/me. keel-api answers a connector key 401 there (its
    APIKeyProvider; services/keel-api/tests/test_connector_key_create_postgres.py proves that answer), so the
    CLI stores nothing."""
    me = respx.get(f"{API}/v1/me").mock(
        return_value=httpx.Response(
            401,
            json={
                "type": "https://api.usekeel.io/errors/authentication_failed",
                "title": "Unauthorized",
                "status": 401,
                "detail": "This is a connector key. It only gets one-hour tokens for the hosted connector "
                "(POST /v1/auth/oauth/token with grant_type=client_credentials); it does not sign in the "
                "REST API, the keel CLI or the local MCP server. Use an API key for those.",
                "code": "token_invalid",
            },
        )
    )
    result = CliRunner().invoke(cli, ["--format", "json", "auth", "login", "--key", KEY])
    assert me.call_count == 1
    assert result.exit_code != 0, result.output
    assert (
        not (_environment / "config.yaml").exists()
        or KEY not in (_environment / "config.yaml").read_text()
    )
    assert keel_config.load_file_config().api_key is None

    # Control: the same command stores an API key that /v1/me admits.
    respx.get(f"{API}/v1/me").mock(
        return_value=httpx.Response(
            200,
            json={
                "principal": {"id": "prn_1"},
                "org": {"id": "org_1", "name": "o", "plan": "free"},
            },
        )
    )
    ok = CliRunner().invoke(cli, ["--format", "json", "auth", "login", "--key", API_KEY])
    assert ok.exit_code == 0, ok.output
    assert keel_config.load_file_config().api_key == API_KEY


def test_it_is_a_cli_command_only_never_an_mcp_tool():
    from keel.tools.outcomes import OUTCOMES

    names = (
        [tool.name for tool in OUTCOMES.values()]
        if isinstance(OUTCOMES, dict)
        else [t.name for t in OUTCOMES]
    )
    assert len(names) > 20  # non-vacuous: the registry is loaded
    assert [n for n in names if "connector" in n] == []
    assert "connector" in cli.commands and "token" in cli.commands["connector"].commands
