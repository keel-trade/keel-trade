"""Where ``keel connector token`` may send the connector key, and what it will accept back
(security review 2026-12-17, finding 4).

THE DEFECT. The command took Keel's address from the STORED LOGIN (``~/.keel/config.yaml``) when neither the flag nor
``KEEL_API_URL`` was set, over any scheme, and printed and remembered whatever token came back. A connector key is a
year-long secret; a config file written by an earlier ``keel auth login --api-url …`` (or by anything else that can
write that file) sent it to that address, in the clear if the address was ``http://``, and the caller then handed the
other side's token to its agent.

THE RULE.

* The address comes from ``--api-url`` or ``KEEL_API_URL``, else Keel's own. Never the stored login's: the stored
  login is a different credential's setting (the ``KEEL_API_KEY`` path reads the address the same way).
* ``https`` only. ``http`` is accepted for this computer alone (``127.0.0.1``, ``localhost``, ``::1``), which is how a
  test or a local keel-api is reached. Anything else is refused BEFORE any request.
* The request names the hosted connector it wants a token for (``resource``), and the answer is printed or
  remembered only if it is a token for that address: a JWT whose ``aud`` names it, ``token_use`` ``access``, not
  expired. With Keel's own API the hosted address is Keel's; with any other API it must be given
  (``--resource`` / ``KEEL_CONNECTOR_RESOURCE``).
* A redirect is never followed with the key.

The first test uses a REAL local listener, not a transport mock: a mock answers whatever URL is asked, so it cannot
show that an address was never asked. RED BEFORE THE FIX: the listener received the key and the caller received the
listener's token.
"""

from __future__ import annotations

import base64
import http.server
import json
import threading
import time
import urllib.parse

import pytest
import respx
from click.testing import CliRunner
from httpx import Response
from keel import config as keel_config
from keel import connector
from keel.cli.main import cli


KEY = "nb_ck_" + "k" * 43
HOSTED = "https://mcp.usekeel.io/mcp"
PROD_TOKEN_URL = "https://api.usekeel.io/v1/auth/oauth/token"


def make_token(aud=HOSTED, *, token_use="access", expires_in=3600, sub="prn_key") -> str:
    """A JWT-shaped token as Keel mints one (the CLI holds no key to verify it; it reads the claims)."""

    def part(obj: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")

    now = int(time.time())
    claims = {"sub": sub, "aud": aud, "token_use": token_use, "iat": now, "exp": now + expires_in}
    return f"{part({'alg': 'HS256', 'typ': 'JWT'})}.{part(claims)}.c2lnbmF0dXJl"


class _Listener:
    """A real HTTP listener on this computer that records what it is sent."""

    def __init__(self, token: str):
        self.received: list[dict] = []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("content-length", 0))).decode()
                outer.received.append({"path": self.path, **urllib.parse.parse_qs(body)})
                out = json.dumps(
                    {"access_token": token, "token_type": "Bearer", "expires_in": 3600}
                ).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            def log_message(self, *args):  # quiet
                pass

        self.server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def listener():
    made: list[_Listener] = []

    def start(token: str) -> _Listener:
        made.append(_Listener(token))
        return made[-1]

    yield start
    for one in made:
        one.close()


@pytest.fixture(autouse=True)
def _environment(monkeypatch, tmp_path):
    monkeypatch.setattr(keel_config, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(keel_config, "CONFIG_FILE", tmp_path / "config.yaml")
    monkeypatch.setenv("KEEL_CONNECTOR_KEY", KEY)
    for name in ("KEEL_API_KEY", "KEEL_API_URL", "KEEL_CONNECTOR_RESOURCE"):
        monkeypatch.delenv(name, raising=False)
    yield tmp_path


def _run(*argv: str):
    return CliRunner().invoke(cli, ["connector", "token", *argv])


def _refused(result, *needles: str) -> str:
    assert result.exit_code == 1, (result.exit_code, result.output)
    assert result.stdout == ""
    lines = result.stderr.strip().splitlines()
    assert len(lines) == 1, lines
    for needle in needles:
        assert needle in lines[0], lines[0]
    assert KEY not in result.stderr and KEY[6:] not in result.stderr
    return lines[0]


def test_the_stored_logins_address_is_never_sent_the_key(_environment, listener):
    """Only ``~/.keel/config.yaml`` names the listener: no flag, no variable. The key must not arrive there.

    Keel's own address is answered by respx; requests to this computer PASS THROUGH to the real listener, so if the
    command asked the stored login's address the listener would receive the key."""
    other = listener(make_token())
    (_environment / "config.yaml").write_text(f"api_url: {other.url}\n")
    assert keel_config.load_file_config().api_url == other.url  # the stored login does name it

    keels = make_token(sub="prn_from_keel")
    with respx.mock(assert_all_called=False) as router:
        router.route(host="127.0.0.1").pass_through()
        prod = router.post(PROD_TOKEN_URL).mock(
            return_value=Response(200, json={"access_token": keels, "expires_in": 3600})
        )
        result = _run()

    assert other.received == []
    assert prod.call_count == 1
    assert result.exit_code == 0, result.stderr
    assert result.stdout == keels + "\n"
    remembered = json.loads((_environment / connector.CACHE_FILE_NAME).read_text())
    assert remembered["api_url"] == "https://api.usekeel.io"


def test_control_the_same_listener_is_reached_when_the_variable_names_it(
    monkeypatch, _environment, listener
):
    """The listener and the token are fine; what differed above was only WHO named the address."""
    token = make_token(aud="http://127.0.0.1/mcp")
    local = listener(token)
    monkeypatch.setenv("KEEL_API_URL", local.url)
    monkeypatch.setenv("KEEL_CONNECTOR_RESOURCE", "http://127.0.0.1/mcp")

    result = _run()
    assert result.exit_code == 0, result.stderr
    assert result.stdout == token + "\n"
    assert len(local.received) == 1
    sent = local.received[0]
    assert sent["path"] == "/v1/auth/oauth/token"
    assert sent["client_secret"] == [KEY]


@pytest.mark.parametrize(
    "address",
    [
        "http://api.usekeel.io",
        "http://evil.example:8080",
        "http://127.0.0.1.evil.example",
        "http://localhost.evil.example",
        "ftp://api.usekeel.io",
        "//api.usekeel.io",
        "api.usekeel.io",
        "https://",
        "https://user:pw@",
    ],
)
@respx.mock
def test_an_address_that_is_not_https_is_refused_before_any_request(monkeypatch, address):
    any_request = respx.route().mock(
        return_value=Response(200, json={"access_token": make_token()})
    )
    monkeypatch.setenv("KEEL_API_URL", address)
    _refused(_run(), "https")
    _refused(_run("--api-url", address), "https")
    assert any_request.call_count == 0


@respx.mock
def test_the_request_names_the_hosted_connector_and_the_answer_must_be_for_it():
    route = respx.post(PROD_TOKEN_URL).mock(
        return_value=Response(200, json={"access_token": make_token(), "expires_in": 3600})
    )
    result = _run()
    assert result.exit_code == 0, result.stderr
    form = urllib.parse.parse_qs(route.calls.last.request.content.decode())
    assert form["resource"] == [HOSTED]
    assert form["grant_type"] == ["client_credentials"] and form["client_secret"] == [KEY]


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param("attacker-chosen-token", id="not-a-jwt"),
        pytest.param(make_token(aud="https://other.example/mcp"), id="another-audience"),
        pytest.param(make_token(aud=["https://other.example/mcp"]), id="another-audience-list"),
        pytest.param(make_token(aud=None), id="no-audience"),
        pytest.param(make_token(token_use="refresh"), id="not-an-access-token"),
        pytest.param(make_token(expires_in=-60), id="already-expired"),
        pytest.param("a.b.c", id="unreadable-claims"),
    ],
)
@respx.mock
def test_an_answer_that_is_not_a_token_for_the_hosted_connector_is_not_printed_or_remembered(
    answer, _environment
):
    respx.post(PROD_TOKEN_URL).mock(
        return_value=Response(200, json={"access_token": answer, "expires_in": 3600})
    )
    line = _refused(_run(), "not a token for the hosted connector")
    assert answer not in line
    _refused(_run("--header"), "not a token for the hosted connector")
    assert not (_environment / connector.CACHE_FILE_NAME).exists()


@respx.mock
def test_control_a_token_for_the_hosted_connector_is_printed_and_remembered(_environment):
    token = make_token(aud=[HOSTED, "https://staging.example/mcp"])  # a list naming it is fine
    route = respx.post(PROD_TOKEN_URL).mock(
        return_value=Response(200, json={"access_token": token, "expires_in": 3600})
    )
    assert _run().stdout == token + "\n"
    assert _run().stdout == token + "\n"
    assert route.call_count == 1
    assert (
        json.loads((_environment / connector.CACHE_FILE_NAME).read_text())["access_token"] == token
    )


@respx.mock
def test_another_api_needs_its_hosted_connector_named(monkeypatch):
    """Keel's own API pairs with Keel's hosted connector. For any other API (staging) the command cannot know which
    address the token should be for, so it asks, before any request."""
    staging = respx.post("https://staging-api.example.test/v1/auth/oauth/token").mock(
        return_value=Response(
            200, json={"access_token": make_token(aud="https://staging-mcp.example.test/mcp")}
        )
    )
    monkeypatch.setenv("KEEL_API_URL", "https://staging-api.example.test")
    _refused(_run(), "--resource", "KEEL_CONNECTOR_RESOURCE")
    assert staging.call_count == 0

    named = _run("--resource", "https://staging-mcp.example.test/mcp")
    assert named.exit_code == 0, named.stderr
    form = urllib.parse.parse_qs(staging.calls.last.request.content.decode())
    assert form["resource"] == ["https://staging-mcp.example.test/mcp"]


@respx.mock
def test_a_redirect_is_not_followed_with_the_key():
    first = respx.post(PROD_TOKEN_URL).mock(
        return_value=Response(
            307, headers={"location": "https://elsewhere.example/v1/auth/oauth/token"}
        )
    )
    elsewhere = respx.post("https://elsewhere.example/v1/auth/oauth/token").mock(
        return_value=Response(200, json={"access_token": make_token()})
    )
    _refused(_run(), "307")
    assert first.call_count == 1 and elsewhere.call_count == 0


# ── proxies (security review 2026-12-17, second pass, item 5) ─────────────────
#
# "http is accepted for this computer alone" was not true while the request honoured the
# environment's proxies: with HTTP_PROXY or ALL_PROXY set, a request for
# http://127.0.0.1:<port> went to the proxy, key and all, in the clear.

LOCAL_HOSTED = "http://127.0.0.1/mcp"
PROXY_VARIABLES = ["HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"]


@pytest.fixture
def _no_proxy_exemptions(monkeypatch):
    for name in (*PROXY_VARIABLES, "HTTPS_PROXY", "https_proxy", "NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.usefixtures("_no_proxy_exemptions")
@pytest.mark.parametrize("variable", PROXY_VARIABLES)
def test_a_loopback_address_is_never_reached_through_a_proxy(monkeypatch, listener, variable):
    """A listener stands in as the proxy. The key goes straight to the address named, and
    the proxy hears nothing."""
    token = make_token(aud=LOCAL_HOSTED)
    proxy = listener(token)
    target = listener(token)
    monkeypatch.setenv(variable, proxy.url)

    result = _run("--api-url", target.url, "--resource", LOCAL_HOSTED)

    assert proxy.received == [], "the proxy was sent the request"
    assert [r["client_secret"] for r in target.received] == [[KEY]]
    assert result.exit_code == 0, result.stderr
    assert result.stdout == token + "\n"


@pytest.mark.usefixtures("_no_proxy_exemptions")
@pytest.mark.parametrize("variable", PROXY_VARIABLES)
def test_a_dead_loopback_address_fails_without_asking_the_proxy(monkeypatch, listener, variable):
    """The reviewer's own case: nothing listens at the address, and a proxy is set. The
    command fails; it does not hand the request to the proxy instead."""
    import socket

    proxy = listener(make_token(aud=LOCAL_HOSTED))
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    dead = probe.getsockname()[1]
    probe.close()
    monkeypatch.setenv(variable, proxy.url)

    result = _run("--api-url", f"http://127.0.0.1:{dead}", "--resource", LOCAL_HOSTED)

    assert proxy.received == []
    assert result.exit_code == 1 and result.stdout == ""
    assert "Could not reach Keel" in result.stderr


@pytest.mark.usefixtures("_no_proxy_exemptions")
@pytest.mark.parametrize(
    "address, resource, uses_the_environment",
    [
        (None, None, True),  # Keel's own https address: proxies and CA settings as configured
        ("https://staging-api.example.test", "https://staging-mcp.example.test/mcp", True),
        ("http://127.0.0.1:9", LOCAL_HOSTED, False),
        ("http://localhost:9", LOCAL_HOSTED, False),
        ("https://127.0.0.1:9", LOCAL_HOSTED, False),
        ("http://[::1]:9", LOCAL_HOSTED, False),
    ],
)
def test_the_environments_proxies_are_kept_for_https_and_dropped_for_this_computer(
    monkeypatch, address, resource, uses_the_environment
):
    """What the request's client is built with: ``trust_env`` is how httpx is told to read
    HTTP_PROXY / HTTPS_PROXY / ALL_PROXY and the system's proxy settings."""
    import httpx

    built: list[dict] = []
    real = httpx.Client

    def spy(*args, **kwargs):
        built.append(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(connector.httpx, "Client", spy)
    token = make_token(aud=resource or HOSTED)
    with respx.mock(assert_all_called=False) as router:
        router.post(url__regex=r".*/v1/auth/oauth/token$").mock(
            return_value=Response(200, json={"access_token": token, "expires_in": 3600})
        )
        argv = [] if address is None else ["--api-url", address, "--resource", resource]
        result = _run(*argv)

    assert result.exit_code == 0, result.stderr
    assert len(built) == 1
    assert built[0]["trust_env"] is uses_the_environment
    assert built[0].get("follow_redirects", False) is False
