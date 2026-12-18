"""``keel connector token``: what it will send, accept, print, remember and wait for.

Security review 2026-12-17, second pass, item 7. Each of these was shown by the
reviewer's proofs against the command as it stood:

* a token was remembered for as long as the answer's ``expires_in`` said
  (``1e400``: for ever), and a 20-second token was served from the cache;
* a "token" carrying ESC, BEL, CR, LF and spaces was accepted and printed (the
  check decoded only the middle segment and the decoder drops what is not
  base64), and an ``error_description`` was printed as sent;
* a newline in ``--api-url``, an IDN host and an undecodable key each ended in
  a traceback;
* a two-line ``KEEL_CONNECTOR_KEY`` (a connector key, then an API key) was sent
  whole, the API key with it;
* ``~/.keel`` was created 0755, the cache was written through a predictable
  temporary name without ``O_EXCL``, and a cache file anyone could write was
  believed;
* a 50 MB answer was read whole, a 200 MB gzip answer inflated, and an answer
  dripped a byte at a time was waited on with no overall deadline.

What is NOT changed and is said in the help text: the command reads a token's
claims and cannot verify its signature (it holds no key). The hosted connector
verifies it when the token is used.
"""

from __future__ import annotations

import base64
import gzip
import http.server
import json
import os
import socket
import stat
import threading
import time

import pytest
import respx
from click.testing import CliRunner
from httpx import Response
from keel import config as keel_config
from keel import connector
from keel.cli.main import cli


KEY = "nb_ck_" + "k" * 43
API_KEY = "nb_ag_" + "Z" * 43
HOSTED = "https://mcp.usekeel.io/mcp"
LOCAL_HOSTED = "http://127.0.0.1/mcp"
URL = "https://api.usekeel.io/v1/auth/oauth/token"
ESC = "\x1b"


def make_token(*, aud=HOSTED, life: float = 3600, sub="prn_key") -> str:
    def part(obj: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")

    now = int(time.time())
    claims = {"sub": sub, "aud": aud, "token_use": "access", "iat": now, "exp": now + int(life)}
    return f"{part({'alg': 'HS256', 'typ': 'JWT'})}.{part(claims)}.c2lnbmF0dXJl"


@pytest.fixture(autouse=True)
def _environment(monkeypatch, tmp_path):
    home = tmp_path / "home" / ".keel"  # does not exist: the command creates it
    monkeypatch.setattr(keel_config, "CONFIG_DIR", home)
    monkeypatch.setattr(keel_config, "CONFIG_FILE", home / "config.yaml")
    monkeypatch.setenv("KEEL_CONNECTOR_KEY", KEY)
    for name in (
        "KEEL_API_KEY",
        "KEEL_API_URL",
        "KEEL_CONNECTOR_RESOURCE",
        "HTTP_PROXY",
        "http_proxy",
        "ALL_PROXY",
        "all_proxy",
        "HTTPS_PROXY",
        "https_proxy",
    ):
        monkeypatch.delenv(name, raising=False)
    yield home


def _run(*argv: str):
    return CliRunner().invoke(cli, ["connector", "token", *argv])


def _cache(home) -> dict | None:
    path = home / connector.CACHE_FILE_NAME
    return json.loads(path.read_text()) if path.exists() else None


def _one_line_error(result) -> str:
    """Exit 1, nothing on stdout, exactly one line on stderr, no traceback, no control bytes."""
    assert result.exit_code == 1, (result.exit_code, result.stdout, result.stderr)
    assert result.stdout == ""
    assert result.exception is None or isinstance(result.exception, SystemExit)
    lines = result.stderr.strip().splitlines()
    assert len(lines) == 1, result.stderr
    assert "Traceback" not in result.stderr
    assert all(ch >= " " and ch != "\x7f" for ch in lines[0]), repr(lines[0])
    assert lines[0].startswith("keel connector token: ")
    return lines[0]


def _granted(token: str, expires_in=3600) -> Response:
    return Response(
        200, json={"access_token": token, "token_type": "Bearer", "expires_in": expires_in}
    )


# ── how long a token is remembered ───────────────────────────────────────────


@pytest.mark.parametrize("claimed", [1e400, 86400 * 365, 3601, "3600000", 7200.5])
@respx.mock
def test_a_token_is_remembered_for_an_hour_at_most_whatever_the_answer_claims(
    _environment, claimed
):
    """``1e400`` is legal JSON and reads as infinity. The token's own ``exp`` says ten years."""
    token = make_token(life=10 * 365 * 86400)
    body = '{"access_token": "%s", "expires_in": %s}' % (
        token,
        json.dumps(claimed).replace("Infinity", "1e400"),
    )
    respx.post(URL).mock(
        return_value=Response(200, content=body, headers={"content-type": "application/json"})
    )
    before = time.time()

    assert connector.connector_token() == token

    remembered = _cache(_environment)
    assert remembered is not None
    assert before < remembered["expires_at"] <= time.time() + connector.MAX_REMEMBER_SECONDS


@respx.mock
def test_ten_years_later_the_remembered_token_is_not_served(_environment, monkeypatch):
    token = make_token(life=10 * 365 * 86400)
    route = respx.post(URL).mock(return_value=_granted(token, expires_in=1e9))
    connector.connector_token()
    assert route.call_count == 1
    real = time.time
    monkeypatch.setattr(connector.time, "time", lambda: real() + 3600)  # an hour on, not ten years

    connector.connector_token()

    assert route.call_count == 2


@respx.mock
def test_a_token_with_less_than_five_minutes_is_returned_but_never_remembered(_environment):
    """The answer says an hour; the token itself ends in 20 seconds. It is what Keel gave,
    so it is returned, but the cache serves only tokens with more than five minutes left."""
    short = make_token(life=20)
    route = respx.post(URL).mock(return_value=_granted(short, expires_in=3600))

    assert connector.connector_token() == short
    assert _cache(_environment) is None
    assert connector.connector_token() == short
    assert route.call_count == 2  # asked again: nothing was served from a cache


@respx.mock
def test_a_remembered_token_is_served_only_while_its_own_exp_leaves_five_minutes(_environment):
    """The file's ``expires_at`` is not believed past the token's own ``exp``."""
    soon = make_token(life=240)
    _environment.mkdir(parents=True)
    (_environment / connector.CACHE_FILE_NAME).write_text(
        json.dumps(
            {
                "key_sha256": connector._key_hash(KEY),
                "api_url": "https://api.usekeel.io",
                "resource": HOSTED,
                "access_token": soon,
                "expires_at": time.time() + 3000,
            }
        )
    )
    os.chmod(_environment / connector.CACHE_FILE_NAME, 0o600)
    fresh = make_token()
    route = respx.post(URL).mock(return_value=_granted(fresh))

    assert connector.connector_token() == fresh
    assert route.call_count == 1


# ── what is accepted as a token, and what is printed ─────────────────────────


def _with_control_characters() -> str:
    head, payload, _sig = make_token().split(".")
    return f"{ESC}]0;TITLE{chr(7)}{head} X.{payload[:10]}\n {payload[10:]}.sig\r\nX-Injected: yes"


@pytest.mark.parametrize(
    "token",
    [
        _with_control_characters(),
        make_token() + "\n",
        " " + make_token(),
        make_token().replace(".", ". ", 1),
        make_token() + ".extra",
        "é" + make_token(),
        ".".join(make_token().split(".")[:2]),  # header.payload with no third segment
    ],
    ids=[
        "esc-bel-crlf",
        "trailing-newline",
        "leading-space",
        "space-inside",
        "four-parts",
        "non-ascii",
        "two-parts",
    ],
)
@respx.mock
def test_a_token_that_is_not_plain_jwt_text_is_not_printed_or_remembered(_environment, token):
    respx.post(URL).mock(return_value=_granted(token))

    for argv in ([], ["--header"]):
        line = _one_line_error(_run(*argv))
        assert "not a token for the hosted connector" in line
    assert _cache(_environment) is None


@respx.mock
def test_an_error_description_is_printed_as_one_plain_line():
    hostile = f"bad key{ESC}[2J{ESC}]0;x\x07\r\nSecond line\x00 with ‮ bidi " + "z" * 5000
    respx.post(URL).mock(
        return_value=Response(401, json={"error": "invalid_client", "error_description": hostile})
    )

    line = _one_line_error(_run())

    assert "bad key" in line and "Second line" in line
    assert "‮" not in line and len(line) < 600


@respx.mock
def test_a_retry_after_that_is_not_a_small_number_is_not_printed():
    respx.post(URL).mock(
        return_value=Response(
            429, json={"error": "rate_limited"}, headers={"Retry-After": "9" * 400}
        )
    )
    line = _one_line_error(_run())
    assert "9999" not in line and "Try again later" in line


# ── addresses, resources and keys that are not what they should be ────────────


@pytest.mark.parametrize(
    "argv",
    [
        ["--api-url", "http://loc\nalhost"],
        ["--api-url", "https://api.usekeel.io\r\nHost: evil"],
        ["--api-url", "https://ⓛocalhost"],
        ["--api-url", "https://api.usekeel.io/\tpath"],
        ["--api-url", "https://exa mple.test"],
        ["--api-url", "http://127.0.0.1:9", "--resource", "http://x\r\nInjected: 1"],
        ["--api-url", "http://127.0.0.1:9", "--resource", "not a url"],
        ["--api-url", "http://127.0.0.1:9", "--resource", "ftp://x/mcp"],
        ["--api-url", "http://127.0.0.1:9", "--resource", "http://127.0.0.1/" + "m" * 3000],
    ],
    ids=[
        "newline",
        "crlf-header",
        "idn-host",
        "tab",
        "space",
        "resource-crlf",
        "resource-not-url",
        "resource-ftp",
        "resource-long",
    ],
)
def test_an_address_or_resource_that_is_not_plain_is_refused_in_one_line(argv):
    with respx.mock(assert_all_called=False) as router:
        route = router.post(url__regex=r".*").mock(return_value=_granted(make_token()))
        _one_line_error(_run(*argv))
    assert route.call_count == 0


@pytest.mark.parametrize(
    "value",
    [
        KEY + "\n" + API_KEY,  # two lines: a connector key, then an API key
        KEY + " " + API_KEY,
        '"' + KEY + '"',
        "'" + KEY + "'",
        "Bearer " + KEY,
        "﻿" + KEY,
        KEY + "&grant_type=password&resource=http://evil",
        KEY + "\x00",
        KEY + "\udcff",  # a byte the environment could not decode
        KEY + "é",
        "nb_ck_",
        "nb_ck_short",
        "NB_CK_" + "k" * 43,
        "NB_AG_" + "Z" * 43,
        "sk-live-123",
    ],
    ids=[
        "two-lines",
        "two-values",
        "double-quoted",
        "single-quoted",
        "bearer",
        "bom",
        "form-metacharacters",
        "nul",
        "undecodable-byte",
        "non-ascii",
        "prefix-only",
        "too-short",
        "upper-case",
        "upper-case-api-key",
        "another-secret",
    ],
)
def test_a_key_value_that_is_anything_but_one_connector_key_is_never_sent(monkeypatch, value):
    try:
        monkeypatch.setenv("KEEL_CONNECTOR_KEY", value)
    except (ValueError, UnicodeEncodeError):  # the platform will not hold it in the environment
        monkeypatch.setattr(connector.os, "environ", {**os.environ, "KEEL_CONNECTOR_KEY": value})
    with respx.mock(assert_all_called=False) as router:
        route = router.post(url__regex=r".*").mock(return_value=_granted(make_token()))
        line = _one_line_error(_run())
    assert route.call_count == 0
    for piece in (KEY, API_KEY, value.strip()[:12] if len(value.strip()) > 20 else KEY):
        assert piece not in line


@pytest.mark.parametrize("value", [KEY + "\n", "  " + KEY + " \r\n", "\t" + KEY])
@respx.mock
def test_control_white_space_around_one_key_is_trimmed_and_only_the_key_is_sent(monkeypatch, value):
    """A key read from a file ends in a newline. Around ONE key, white space is not "more"."""
    monkeypatch.setenv("KEEL_CONNECTOR_KEY", value)
    route = respx.post(URL).mock(return_value=_granted(make_token()))
    result = _run()
    assert result.exit_code == 0, result.stderr
    sent = route.calls.last.request.content.decode()
    assert f"client_secret={KEY}&" in sent or sent.endswith(f"client_secret={KEY}")


@pytest.mark.parametrize("key", [KEY.encode(), 7, ["nb_ck_x"], object()])
def test_the_python_call_refuses_a_key_that_is_not_text(key):
    with pytest.raises(connector.ConnectorTokenError):
        connector.connector_token(key=key)  # type: ignore[arg-type]


def test_anything_unexpected_is_still_one_line(monkeypatch):
    def boom(**kwargs):
        raise RuntimeError("something nobody planned for\nwith a second line")

    monkeypatch.setattr(connector, "connector_token", boom)
    line = _one_line_error(_run())
    assert "RuntimeError" in line and "second line" not in line


# ── the directory and the remembered file ────────────────────────────────────


@pytest.mark.parametrize("umask", [0o022, 0o000])
@respx.mock
def test_the_directory_is_made_owner_only_and_so_is_the_file(_environment, umask):
    respx.post(URL).mock(return_value=_granted(make_token()))
    old = os.umask(umask)
    try:
        assert not _environment.exists()
        connector.connector_token()
    finally:
        os.umask(old)
    assert stat.S_IMODE(os.lstat(_environment).st_mode) == 0o700
    path = _environment / connector.CACHE_FILE_NAME
    assert stat.S_IMODE(os.lstat(path).st_mode) == 0o600
    assert sorted(p.name for p in _environment.iterdir()) == [connector.CACHE_FILE_NAME]


@respx.mock
def test_the_cache_is_never_written_through_a_symlink(_environment, tmp_path):
    victim = tmp_path / "victim.txt"
    victim.write_text("precious")
    _environment.mkdir(parents=True)
    (_environment / connector.CACHE_FILE_NAME).symlink_to(victim)
    # The temporary name the command used to write through (predictable, no O_EXCL).
    predictable = _environment / f"{connector.CACHE_FILE_NAME}.{os.getpid()}.tmp"
    predictable.symlink_to(victim)
    route = respx.post(URL).mock(return_value=_granted(make_token()))

    token = connector.connector_token()
    again = connector.connector_token()

    assert victim.read_text() == "precious"
    assert token and again and route.call_count == 2  # nothing remembered, nothing read back
    assert (_environment / connector.CACHE_FILE_NAME).is_symlink()


@pytest.mark.parametrize("mode", [0o666, 0o644, 0o660, 0o604])
@respx.mock
def test_a_remembered_file_others_can_write_or_read_is_not_believed(_environment, mode):
    planted = make_token(sub="prn_SOMEONE_ELSE")
    _environment.mkdir(parents=True)
    path = _environment / connector.CACHE_FILE_NAME
    path.write_text(
        json.dumps(
            {
                "key_sha256": connector._key_hash(KEY),
                "api_url": "https://api.usekeel.io",
                "resource": HOSTED,
                "access_token": planted,
                "expires_at": time.time() + 3000,
            }
        )
    )
    os.chmod(path, mode)
    real = make_token()
    route = respx.post(URL).mock(return_value=_granted(real))

    assert connector.connector_token() == real
    assert route.call_count == 1
    assert stat.S_IMODE(os.lstat(path).st_mode) == 0o600  # replaced by an owner-only file


@respx.mock
def test_control_an_owner_only_remembered_file_is_served(_environment):
    route = respx.post(URL).mock(return_value=_granted(make_token()))
    first = connector.connector_token()
    assert connector.connector_token() == first
    assert route.call_count == 1


# ── how much is read, and for how long ───────────────────────────────────────


class _Raw:
    """A listener on this computer that answers with exactly the bytes it is given."""

    def __init__(self, respond):
        outer = self
        self.requests = 0

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers.get("content-length", 0)))
                outer.requests += 1
                try:
                    respond(self)
                except OSError:
                    pass

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def _send(handler, status: int, body: bytes, **headers):
    handler.send_response(status)
    handler.send_header("content-type", "application/json")
    handler.send_header("content-length", str(len(body)))
    for name, value in headers.items():
        handler.send_header(name.replace("_", "-"), value)
    handler.end_headers()
    handler.wfile.write(body)


@pytest.fixture
def raw():
    made: list[_Raw] = []

    def start(respond) -> _Raw:
        made.append(_Raw(respond))
        return made[-1]

    yield start
    for one in made:
        one.close()


def _local(server: _Raw, *argv: str):
    return _run("--api-url", server.url, "--resource", LOCAL_HOSTED, *argv)


def test_an_answer_larger_than_the_cap_is_not_read(raw):
    answer = json.dumps({"access_token": make_token(aud=LOCAL_HOSTED), "expires_in": 3600}).encode()
    big = raw(lambda h: _send(h, 200, b" " * (4 * 1024 * 1024) + answer))
    started = time.monotonic()
    line = _one_line_error(_local(big))
    assert "too large" in line
    assert time.monotonic() - started < 10
    # Control: the same answer without the padding is accepted.
    small = raw(lambda h: _send(h, 200, answer))
    assert _local(small).exit_code == 0


def test_a_refusal_larger_than_the_cap_is_not_read_either(raw):
    big = raw(lambda h: _send(h, 401, b" " * (4 * 1024 * 1024) + b"{}"))
    assert "too large" in _one_line_error(_local(big))


def test_a_compressed_answer_is_refused_not_inflated(raw):
    answer = json.dumps({"access_token": make_token(aud=LOCAL_HOSTED), "expires_in": 3600}).encode()
    bomb = gzip.compress(b" " * (64 * 1024 * 1024) + answer, 9)
    assert len(bomb) < connector.MAX_ANSWER_BYTES  # small on the wire: only inflating it is large
    server = raw(lambda h: _send(h, 200, bomb, content_encoding="gzip"))
    started = time.monotonic()
    line = _one_line_error(_local(server))
    assert "compressed" in line
    assert time.monotonic() - started < 10


def test_an_answer_dripped_a_byte_at_a_time_ends_at_the_deadline(monkeypatch, raw):
    """Every read is inside the read timeout, so only an overall deadline ends it."""
    monkeypatch.setattr(connector, "DEADLINE_SECONDS", 1.5)

    def drip(handler):
        handler.send_response(200)
        handler.send_header("content-type", "application/json")
        handler.send_header("content-length", "100000")
        handler.end_headers()
        for _ in range(60):
            handler.wfile.write(b" ")
            handler.wfile.flush()
            time.sleep(0.25)

    server = raw(drip)
    started = time.monotonic()
    line = _one_line_error(_local(server))
    elapsed = time.monotonic() - started
    assert "took too long" in line
    assert 1.0 < elapsed < 8, elapsed


def test_a_server_that_accepts_and_never_answers_ends_at_the_read_timeout(monkeypatch):
    import httpx

    monkeypatch.setattr(
        connector, "_TIMEOUT", httpx.Timeout(connect=1.0, read=1.0, write=1.0, pool=1.0)
    )
    silent = socket.socket()
    silent.bind(("127.0.0.1", 0))
    silent.listen(5)
    try:
        started = time.monotonic()
        line = _one_line_error(
            _run(
                "--api-url",
                f"http://127.0.0.1:{silent.getsockname()[1]}",
                "--resource",
                LOCAL_HOSTED,
            )
        )
        assert "Could not reach Keel" in line
        assert time.monotonic() - started < 8
    finally:
        silent.close()


# ── what the help says ───────────────────────────────────────────────────────


def test_the_help_states_that_the_token_is_read_not_verified():
    result = CliRunner().invoke(cli, ["connector", "token", "--help"])
    assert result.exit_code == 0
    text = " ".join(result.stdout.split())
    assert "cannot verify" in text and "signature" in text
    assert "one hour" in text or "an hour" in text


# ── third security review: the deadline covers the whole request (F2) ─────────


def _drip_headers(handler):
    """The reviewer's server: its response HEADERS, one byte every 2 seconds. Every read
    is inside the read timeout, and no byte of a body ever arrives."""
    data = b"HTTP/1.1 200 OK\r\n" + b"X-Pad: " + b"a" * 400 + b"\r\n"
    for index in range(len(data)):
        handler.wfile.write(data[index : index + 1])
        handler.wfile.flush()
        time.sleep(2)


def test_headers_dripped_a_byte_every_two_seconds_end_at_the_deadline(monkeypatch, raw):
    """The deadline used to be checked between body chunks, so a server that never finished
    its headers held the command for as long as it liked (60 s and more, measured)."""
    monkeypatch.setattr(connector, "DEADLINE_SECONDS", 3.0)
    server = raw(_drip_headers)
    started = time.monotonic()

    line = _one_line_error(_local(server))

    elapsed = time.monotonic() - started
    assert "took too long" in line
    assert 2.5 < elapsed < 7, elapsed


def test_a_connect_that_never_completes_is_inside_the_deadline_too(monkeypatch):
    """The connect stage is the client's own timeout today; with that removed the overall
    deadline still ends it (so the deadline does not depend on the client's stage timeouts)."""
    import httpx

    monkeypatch.setattr(connector, "DEADLINE_SECONDS", 2.0)
    monkeypatch.setattr(connector, "_TIMEOUT", httpx.Timeout(None))
    silent = socket.socket()
    silent.bind(("127.0.0.1", 0))
    silent.listen(1)
    try:
        started = time.monotonic()
        line = _one_line_error(
            _run(
                "--api-url",
                f"http://127.0.0.1:{silent.getsockname()[1]}",
                "--resource",
                LOCAL_HOSTED,
            )
        )
        assert "took too long" in line
        assert 1.5 < time.monotonic() - started < 6
    finally:
        silent.close()


def test_the_process_exits_at_the_deadline_with_one_line(raw, tmp_path):
    """The whole command in a process of its own against the slow-header server: it prints
    its one line, exits 1, and the process is gone (no thread left holding it open)."""
    import subprocess
    import sys

    server = raw(_drip_headers)
    script = (
        "import sys\n"
        "from pathlib import Path\n"
        "from keel import config, connector\n"
        "config.CONFIG_DIR = Path(sys.argv[2])\n"
        "config.CONFIG_FILE = config.CONFIG_DIR / 'config.yaml'\n"
        "connector.DEADLINE_SECONDS = 3.0\n"
        "from keel.cli.main import cli\n"
        "cli(['connector', 'token', '--api-url', sys.argv[1], '--resource', sys.argv[3]])\n"
    )
    env = {k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy")}
    env.update(KEEL_CONNECTOR_KEY=KEY, PYTHONDONTWRITEBYTECODE="1")
    started = time.monotonic()
    done = subprocess.run(
        [sys.executable, "-c", script, server.url, str(tmp_path / "home" / ".keel"), LOCAL_HOSTED],
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
        check=False,
    )
    elapsed = time.monotonic() - started
    assert done.returncode == 1, (done.returncode, done.stderr[-400:])
    assert done.stdout == ""
    lines = done.stderr.strip().splitlines()
    assert len(lines) == 1 and "took too long" in lines[0], done.stderr[-400:]
    assert elapsed < 12, elapsed


def test_the_request_runs_on_a_daemon_thread(monkeypatch):
    """What lets the process exit at the deadline: the request's thread is a daemon."""
    import threading

    seen: list[bool] = []
    real = connector._ask_once

    def spy(*args, **kwargs):
        seen.append(threading.current_thread().daemon)
        return real(*args, **kwargs)

    monkeypatch.setattr(connector, "_ask_once", spy)
    with respx.mock:
        respx.post(URL).mock(return_value=_granted(make_token()))
        connector.connector_token()
    assert seen == [True]


# ── third review, Info: a hostile answer is one error, never another exception ─


def _token_with_raw_claims(raw_claims: str) -> str:
    def part(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).decode().rstrip("=")

    return f"{part(json.dumps({'alg': 'none'}).encode())}.{part(raw_claims.encode())}.c2ln"


_BIG = "1" + "0" * 400
_HOSTILE_ANSWERS = {
    "expires_in the integer 10**400": lambda: (
        '{"access_token": "%s", "expires_in": %s}' % (make_token(), _BIG)
    ),
    "expires_in 1e400": lambda: '{"access_token": "%s", "expires_in": 1e400}' % make_token(),
    "expires_in a list": lambda: '{"access_token": "%s", "expires_in": [[1]]}' % make_token(),
    "token whose exp is the integer 10**400": lambda: json.dumps(
        {
            "access_token": _token_with_raw_claims(
                '{"aud":"%s","token_use":"access","exp":%s}' % (HOSTED, _BIG)
            ),
            "expires_in": 3600,
        }
    ),
    "token whose exp is Infinity": lambda: json.dumps(
        {
            "access_token": _token_with_raw_claims(
                '{"aud":"%s","token_use":"access","exp":Infinity}' % HOSTED
            )
        }
    ),
    "token whose claims nest 100,000 deep": lambda: json.dumps(
        {"access_token": _token_with_raw_claims("[" * 100_000)}
    ),
    "an answer nested 20,000 deep": lambda: "[" * 20_000,
    "an answer that is a number": lambda: "7",
    "access_token an object": lambda: '{"access_token": {"a": 1}}',
}


@pytest.mark.parametrize("name", sorted(_HOSTILE_ANSWERS))
def test_a_hostile_answer_raises_the_one_error_and_nothing_else(_environment, name):
    """``connector_token()`` is called by helpers that catch ``ConnectorTokenError``. A
    ``RecursionError`` or an ``OverflowError`` out of it (deep JSON, an integer too large
    for a float) is a traceback in someone's agent."""
    body = _HOSTILE_ANSWERS[name]()
    with respx.mock:
        respx.post(URL).mock(
            return_value=Response(200, content=body, headers={"content-type": "application/json"})
        )
        try:
            token = connector.connector_token()
        except connector.ConnectorTokenError:
            token = None
        if token is not None:
            # Accepted: then it is a real token for the hosted connector, with a finite life.
            assert connector._is_token_for(token, HOSTED, time.time())
        _one_line_error(_run("--fresh")) if token is None else None
    remembered = _cache(_environment)
    if remembered is not None:
        assert remembered["expires_at"] <= time.time() + connector.MAX_REMEMBER_SECONDS


def test_a_hostile_remembered_file_is_ignored_not_raised(_environment):
    """The file is read with the same functions as an answer."""
    _environment.mkdir(parents=True)
    path = _environment / connector.CACHE_FILE_NAME
    for content in (
        "[" * 20_000,
        '{"expires_at": %s}' % _BIG,
        '{"access_token": 7, "expires_at": 1e400}',
    ):
        path.write_text(content)
        os.chmod(path, 0o600)
        with respx.mock:
            route = respx.post(URL).mock(return_value=_granted(make_token()))
            assert connector.connector_token()
            assert route.call_count == 1


# ── third review, Info: an existing directory ────────────────────────────────


@pytest.mark.parametrize("mode", [0o777, 0o755, 0o750])
@respx.mock
def test_an_existing_directory_this_user_owns_is_tightened(_environment, mode):
    """A ``~/.keel`` that already existed kept its mode, so the token file sat in a
    directory others could list or, at 0777, replace files in. It is this user's: 0700."""
    _environment.mkdir(parents=True)
    os.chmod(_environment, mode)
    respx.post(URL).mock(return_value=_granted(make_token()))

    connector.connector_token()

    assert stat.S_IMODE(os.lstat(_environment).st_mode) == 0o700
    assert _cache(_environment) is not None


@respx.mock
def test_a_directory_that_is_a_symbolic_link_is_not_used(_environment, tmp_path):
    """``~/.keel`` as a link to somewhere else: the token is neither written into the
    link's target nor read back from it."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    _environment.parent.mkdir(parents=True)
    _environment.symlink_to(elsewhere, target_is_directory=True)
    route = respx.post(URL).mock(return_value=_granted(make_token()))

    first = connector.connector_token()
    assert list(elsewhere.iterdir()) == []
    # A file planted in the target is not believed either.
    (elsewhere / connector.CACHE_FILE_NAME).write_text(
        json.dumps(
            {
                "key_sha256": connector._key_hash(KEY),
                "api_url": "https://api.usekeel.io",
                "resource": HOSTED,
                "access_token": make_token(sub="prn_PLANTED"),
                "expires_at": time.time() + 3000,
            }
        )
    )
    os.chmod(elsewhere / connector.CACHE_FILE_NAME, 0o600)
    second = connector.connector_token()

    assert first and second and route.call_count == 2
    assert "prn_PLANTED" not in base64.urlsafe_b64decode(second.split(".")[1] + "==").decode()
