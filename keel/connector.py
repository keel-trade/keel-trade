"""A token for the hosted connector, with no browser (``keel connector token``).

The hosted connector (``https://mcp.usekeel.io/mcp``) takes a one-hour token.
A person with a browser gets one by signing in from their client. A program
with no browser gets one from a **connector key**: a key created in the Keel
app (Settings, API keys, "Hosted connector") that does only this. This module
swaps the key for the token with the standard OAuth client-credentials request
at Keel's token address::

    POST <api>/v1/auth/oauth/token
    grant_type=client_credentials&client_secret=<connector key>

and remembers the token until five minutes before it ends, so a helper that
runs on every connection (Claude Code's ``headersHelper``, Codex's
``http_headers_helper``) asks Keel about once an hour.

**Where the key may go, and what may come back** (security review 2026-12-17,
finding 4). A connector key is a year-long secret, so:

* Keel's address is ``--api-url`` / ``api_url`` or ``KEEL_API_URL``, else Keel's
  own. NEVER the stored login's address in ``~/.keel/config.yaml``: that file
  is another credential's setting, and whatever can write it could otherwise
  redirect the key (``KEEL_API_KEY`` reads its address the same way).
* ``https`` only; ``http`` for this computer alone (``127.0.0.1``,
  ``localhost``, ``::1``). Anything else is refused before any request, and a
  redirect is never followed. An address on this computer is reached directly:
  the environment's and the system's proxies are not used for it (they are for
  ``https``, as usual).
* The request names the hosted connector the token is for (``resource``), and
  the answer is returned or remembered only if it IS a token for that address:
  a JWT whose ``aud`` names it, ``token_use`` ``access``, not expired. With
  Keel's own API that address is Keel's hosted connector; with any other API it
  must be given (``--resource`` / ``KEEL_CONNECTOR_RESOURCE``). The claims are
  read, NOT verified: this side holds no key, so it cannot check a signature.
  The check stops a wrong answer from being handed to an agent as the user's
  token; the hosted connector verifies the signature when the token is used.

**Hardening** (security review 2026-12-17, second pass, item 7):

* the key is ONE connector key and nothing else: white space around it is
  trimmed (a key read from a file ends in a newline), and a value with a second
  line, quotes, a ``Bearer`` prefix or any other character is never sent;
* an address or a resource with a control character, white space or a host that
  is not plain ASCII is refused in one line;
* a token is plain JWT text (three runs of URL-safe characters) or it is not a
  token: nothing with an escape, a space or a line break is printed;
* a token is remembered for at most an hour whatever the answer's
  ``expires_in`` says, never past its own ``exp``, and served from the file
  only while more than five minutes remain;
* ``~/.keel`` is created owner-only; the file is written through a temporary
  file of an unguessable name, never through a symbolic link; a remembered file
  that is a link, is not this user's, or that anyone else can read or write is
  not believed;
* the answer is read up to ``MAX_ANSWER_BYTES``, never decompressed, and the
  whole request (connect, headers, body) ends at ``DEADLINE_SECONDS``: it runs
  on a daemon thread joined for that long;
* an existing ``~/.keel`` this user owns is tightened to owner-only, and one
  that is a symbolic link is not used;
* an answer nobody vetted raises ``ConnectorTokenError`` and nothing else;
* every failure is one line on standard error; text that came from the network
  is printed without control characters.

The key is read from ``KEEL_CONNECTOR_KEY``. Deliberately not
``KEEL_API_KEY``: that variable means "this is the whole sign-in for this
process" to the CLI and the local server, and a connector key signs in neither.

Nothing here prints, logs, stores or raises with the key. The remembered file
(``~/.keel/connector-token.json``, owner-only) holds the token, when it ends,
the API address and a SHA-256 of the key, so a changed key is never answered
with the old key's token.

Python::

    import keel
    token = keel.connector_token()          # reads KEEL_CONNECTOR_KEY
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
import tempfile
import time
from pathlib import Path

import httpx

from keel.errors import KeelError


__all__ = [
    "CACHE_FILE_NAME",
    "DEADLINE_SECONDS",
    "DEFAULT_RESOURCE",
    "ENV_KEY",
    "ENV_RESOURCE",
    "MAX_ANSWER_BYTES",
    "MAX_REMEMBER_SECONDS",
    "REUSE_MARGIN_SECONDS",
    "ConnectorTokenError",
    "authorization_header",
    "connector_token",
]

#: The environment variable the connector key is read from.
ENV_KEY = "KEEL_CONNECTOR_KEY"
#: The hosted connector a token is for, when it is not Keel's own.
ENV_RESOURCE = "KEEL_CONNECTOR_RESOURCE"
#: Keel's hosted connector: the audience of a token from Keel's own API.
DEFAULT_RESOURCE = "https://mcp.usekeel.io/mcp"
TOKEN_PATH = "/v1/auth/oauth/token"
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
#: A remembered token is reused until this long before it ends.
REUSE_MARGIN_SECONDS = 300
#: The longest a token is remembered: the documented hour, whatever the answer's
#: ``expires_in`` claims.
MAX_REMEMBER_SECONDS = 3600
#: The most of an answer that is read. A token answer is under 2 KB.
MAX_ANSWER_BYTES = 65_536
#: The whole request, from the first byte sent to the last byte read.
DEADLINE_SECONDS = 30.0
CACHE_FILE_NAME = "connector-token.json"
#: A connector key's secret starts ``nb_ck_``; an API key's starts ``nb_ag_``
#: (``platform_auth.credentials``). An API key is never sent to the token
#: address from here: it is refused by its shape.
_KEY_PREFIX = "nb_ck_"
_API_KEY_PREFIX = "nb_ag_"
_TIMEOUT = httpx.Timeout(connect=5.0, read=15.0, write=5.0, pool=5.0)
#: One connector key: the prefix, then URL-safe characters (43 of them as minted).
_KEY_RE = re.compile(r"nb_ck_[A-Za-z0-9_\-]{20,128}")
#: A JWT as text: three runs of URL-safe characters. Nothing else is a token.
_JWT_RE = re.compile(r"[A-Za-z0-9_\-]{2,4096}\.[A-Za-z0-9_\-]{2,8192}\.[A-Za-z0-9_\-]{1,2048}")
#: An address's or a resource's characters: printable ASCII with no space.
_PLAIN_URL_RE = re.compile(r"[\x21-\x7e]{1,2048}")
_HOST_RE = re.compile(r"[A-Za-z0-9.\-]{1,253}|[0-9A-Fa-f:]{2,45}")


#: What reading an answer nobody vetted can raise: not JSON, the wrong shape, an
#: integer too large for a float (``10**400`` is legal JSON), nesting past the
#: recursion limit. Each is "this is not a token answer", never a traceback.
_UNREADABLE = (ValueError, KeyError, TypeError, AttributeError, ArithmeticError, RecursionError)


def _one_line(text: object, *, limit: int = 300) -> str:
    """``text`` as it may be printed: no control or formatting characters, white space
    run together, cut at ``limit``. For anything that came from the network."""
    import unicodedata

    cleaned = "".join(
        " " if ch.isspace() else ch
        for ch in str(text)[: limit * 4]
        if ch.isspace() or unicodedata.category(ch)[0] != "C"
    )
    cleaned = " ".join(cleaned.split())
    return cleaned if len(cleaned) <= limit else cleaned[:limit].rstrip() + "…"


class ConnectorTokenError(KeelError):
    """No token could be had. ``str()`` is one line a person can act on; it never holds the key."""

    error_code = "connector_token_error"
    exit_code = 1


def _api_url(api_url: str | None) -> str:
    """Keel's address for this request: the argument, else ``KEEL_API_URL``, else Keel's own.

    Never the stored login's (module docstring). ``https`` only, or ``http`` to this
    computer; refused otherwise, before anything is sent.
    """
    from urllib.parse import urlsplit

    from keel.config import DEFAULT_API_URL

    chosen = str(api_url or os.environ.get("KEEL_API_URL") or DEFAULT_API_URL).strip()
    chosen = chosen.rstrip("/")
    try:
        if not _PLAIN_URL_RE.fullmatch(chosen):
            raise ValueError("not plain")
        parts = urlsplit(chosen)
        host = parts.hostname or ""
        port_ok = parts.port is None or 0 < parts.port < 65536
        if not _HOST_RE.fullmatch(host):
            raise ValueError("host")
    except ValueError:
        parts, host, port_ok = None, "", False
    secure = parts is not None and parts.scheme == "https" and bool(host)
    local = parts is not None and parts.scheme == "http" and host in _LOOPBACK_HOSTS
    plain = (
        parts is not None
        and not parts.username
        and not parts.password
        and not parts.query
        and not parts.fragment
    )
    if not ((secure or local) and port_ok and plain):
        raise ConnectorTokenError(
            "The connector key is only sent to an https address (http is accepted for this "
            "computer alone). Check --api-url and KEEL_API_URL."
        )
    return chosen


def _is_this_computer(api_url: str) -> bool:
    """Whether a (validated) API address names this computer."""
    from urllib.parse import urlsplit

    return (urlsplit(api_url).hostname or "") in _LOOPBACK_HOSTS


def _resource(resource: str | None, api_url: str) -> str:
    """The hosted connector the token must be for."""
    from urllib.parse import urlsplit

    from keel.config import DEFAULT_API_URL

    chosen = str(resource or os.environ.get(ENV_RESOURCE) or "").strip()
    if chosen:
        try:
            ok = bool(_PLAIN_URL_RE.fullmatch(chosen)) and len(chosen) <= 1024
            parts = urlsplit(chosen)
            ok = ok and parts.scheme in ("https", "http") and bool(parts.hostname)
        except ValueError:
            ok = False
        if not ok:
            raise ConnectorTokenError(
                "The hosted connector address is not a plain http(s) URL. "
                f"Check --resource and {ENV_RESOURCE}."
            )
        return chosen
    if api_url == DEFAULT_API_URL:
        return DEFAULT_RESOURCE
    raise ConnectorTokenError(
        f"{api_url} is not Keel's own API, so name the hosted connector the token is for: "
        f"--resource <url> or {ENV_RESOURCE}."
    )


def _claims(token: str) -> dict:
    """The claims of a JWT-shaped token, unverified; ``{}`` when it is not one."""
    import base64

    # Plain JWT text or nothing: the decoder below drops characters that are not
    # base64, so without this an answer carrying an escape, a space or a line break
    # in its other segments read as a token and was printed.
    if not _JWT_RE.fullmatch(token):
        return {}
    parts = token.split(".")
    try:
        body = parts[1] + "=" * (-len(parts[1]) % 4)
        claims = json.loads(base64.urlsafe_b64decode(body))
    except (ValueError, TypeError, RecursionError):
        return {}
    return claims if isinstance(claims, dict) else {}


def _token_exp(token: str) -> float:
    """The token's own ``exp`` (0 when it has none that is a finite number)."""
    exp = _claims(token).get("exp")
    try:
        if isinstance(exp, bool) or not isinstance(exp, (int, float)) or not math.isfinite(exp):
            return 0.0
        return float(exp)
    except OverflowError:  # an integer too large for a float: not a time
        return 0.0


def _is_token_for(token: object, resource: str, now: float) -> bool:
    """Whether ``token`` reads as a live access token for ``resource`` (module docstring)."""
    if not isinstance(token, str) or not token:
        return False
    claims = _claims(token)
    aud = claims.get("aud")
    audiences = [aud] if isinstance(aud, str) else aud if isinstance(aud, list) else []
    exp = claims.get("exp")
    try:
        return (
            resource in audiences
            and claims.get("token_use") == "access"
            and isinstance(exp, (int, float))
            and not isinstance(exp, bool)
            and math.isfinite(exp)
            and exp > now
        )
    except OverflowError:  # an ``exp`` too large for a float is not a time
        return False


def _create_url(api_url: str) -> str:
    from keel.config import app_origin_for_api

    return f"{app_origin_for_api(api_url)}/settings?tab=api-keys"


def _cache_file() -> Path:
    from keel import config

    return config.CONFIG_DIR / CACHE_FILE_NAME


def _key_hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _private_directory(directory: Path, *, create: bool = False) -> bool:
    """Whether ``directory`` may hold the remembered token: a real directory (never a
    symbolic link: the token would be written into, and believed from, wherever it
    points), made owner-only. A new one is created 0700 whatever the umask; an existing
    one this user owns is tightened to 0700; one that is someone else's is not used."""
    try:
        if directory.is_symlink():
            return False
        if not directory.exists():
            if not create:
                return False
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.chmod(directory, 0o700)  # the mode above is cut by the umask; this is not
            return True
        info = os.lstat(directory)
        if not stat.S_ISDIR(info.st_mode):
            return False
        if hasattr(os, "getuid"):
            if info.st_uid != os.getuid():
                return False
            if info.st_mode & 0o077:
                os.chmod(directory, 0o700)
        return True
    except OSError:
        return False


def _read_private(path: Path) -> str | None:
    """The file's text, only if it is a regular file (not a link), this user's, and
    closed to everyone else. Anything looser was writable by someone else and is not
    believed; the next write replaces it with an owner-only file."""
    if not _private_directory(path.parent):
        return None
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_ANSWER_BYTES:
            return None
        if hasattr(os, "getuid") and (info.st_uid != os.getuid() or info.st_mode & 0o077):
            return None
        with os.fdopen(fd, "r", closefd=False) as handle:
            return handle.read(MAX_ANSWER_BYTES + 1)
    except (OSError, ValueError):
        return None
    finally:
        os.close(fd)


def _remembered(key: str, api_url: str, resource: str, now: float) -> str | None:
    """The remembered token for exactly this key, API and hosted connector, if it is still
    good for the margin: by the file's own ``expires_at`` AND by the token's own ``exp``."""
    text = _read_private(_cache_file())
    if text is None:
        return None
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    try:
        return _remembered_token(data, key, api_url, resource, now)
    except _UNREADABLE:
        return None


def _remembered_token(data: dict, key: str, api_url: str, resource: str, now: float) -> str | None:
    if (
        data.get("key_sha256") != _key_hash(key)
        or data.get("api_url") != api_url
        or data.get("resource") != resource
    ):
        return None
    token, expires_at = data.get("access_token"), data.get("expires_at")
    if not isinstance(token, str) or not token:
        return None
    if isinstance(expires_at, bool) or not isinstance(expires_at, (int, float)):
        return None
    if not math.isfinite(expires_at) or expires_at > now + MAX_REMEMBER_SECONDS:
        return None  # no honest writer remembers past the hour
    # A file is only as good as what wrote it: the same check as a fresh answer.
    if not _is_token_for(token, resource, now):
        return None
    if min(expires_at, _token_exp(token)) - now <= REUSE_MARGIN_SECONDS:
        return None
    return token


def _remember(key: str, api_url: str, resource: str, token: str, expires_at: float) -> None:
    """Write the token for the next run: an owner-only file in an owner-only directory,
    written whole to a temporary file of an unguessable name and moved into place. Never
    through a symbolic link. A failure to write is not an error (the token in hand is
    still good); the next run just asks again."""
    path = _cache_file()
    body = json.dumps(
        {
            "key_sha256": _key_hash(key),
            "api_url": api_url,
            "resource": resource,
            "access_token": token,
            "expires_at": expires_at,
        }
    )
    tmp: str | None = None
    try:
        if not _private_directory(path.parent, create=True) or path.is_symlink():
            return
        # mkstemp: a name nobody can plant a link at, O_EXCL, mode 0600.
        fd, tmp = tempfile.mkstemp(prefix=f"{path.name}.", suffix=".tmp", dir=path.parent)
        with os.fdopen(fd, "w") as handle:
            handle.write(body)
        os.replace(tmp, path)
        tmp = None
    except OSError:
        pass
    finally:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass


class _Answer:
    """What came back: the status, the headers, and at most ``MAX_ANSWER_BYTES`` of body."""

    def __init__(self, status_code: int, headers: httpx.Headers, content: bytes):
        self.status_code, self.headers, self.content = status_code, headers, content

    def json(self) -> object:
        return json.loads(self.content.decode("utf-8"))


def _ask_once(
    client: httpx.Client, api_url: str, form: dict[str, str], client_name: str
) -> _Answer:
    """One POST to the token address: the body read raw (never decompressed) up to the cap."""
    with client.stream(
        "POST",
        f"{api_url}{TOKEN_PATH}",
        data=form,
        headers={
            "User-Agent": client_name,
            "Accept": "application/json",
            "Accept-Encoding": "identity",
        },
    ) as resp:
        encoding = resp.headers.get("content-encoding", "identity").strip().lower()
        if encoding not in ("", "identity"):
            raise ConnectorTokenError(
                f"The answer from {api_url} was compressed, which a token answer never "
                "is, so it was not read."
            )
        chunks: list[bytes] = []
        size = 0
        for chunk in resp.iter_raw():
            size += len(chunk)
            if size > MAX_ANSWER_BYTES:
                raise ConnectorTokenError(
                    f"The answer from {api_url} was too large to be a token answer, so "
                    "it was not read."
                )
            chunks.append(chunk)
        return _Answer(resp.status_code, resp.headers, b"".join(chunks))


def _ask(api_url: str, form: dict[str, str], client_name: str) -> _Answer:
    """The token request, whole, inside :data:`DEADLINE_SECONDS`: connect, the response's
    headers and its body. No redirects, no proxy for this computer.

    The client's own timeouts bound each STAGE (each read), not the request: a server
    that sends one byte of its headers every two seconds is inside every one of them for
    as long as it likes (third security review, F2; the deadline used to be checked only
    between body chunks). So the request runs on a daemon thread that is joined for the
    deadline. On expiry the caller gets its one-line error at once; the client is closed
    under the worker so it stops soon, and being a daemon it cannot keep the process
    alive if it does not.
    """
    import threading

    client = httpx.Client(
        # An address on this computer is reached directly, never through the
        # environment's or the system's proxy: with HTTP_PROXY or ALL_PROXY set,
        # "http for this computer alone" would hand the key to the proxy in the
        # clear. For https the environment is honoured as usual (proxies, CA files).
        trust_env=not _is_this_computer(api_url),
        # Never carry the key to an address a response names.
        follow_redirects=False,
        timeout=_TIMEOUT,
    )
    outcome: dict[str, object] = {}

    def work() -> None:
        try:
            outcome["answer"] = _ask_once(client, api_url, form, client_name)
        except BaseException as exc:  # noqa: BLE001 — handed to the caller's thread below
            outcome["error"] = exc

    worker = threading.Thread(target=work, name="keel-connector-token", daemon=True)
    worker.start()
    worker.join(DEADLINE_SECONDS)
    expired = worker.is_alive()
    try:
        client.close()
    except Exception:  # noqa: BLE001, S110 — closing under a stuck worker is best effort
        pass
    if expired:
        raise ConnectorTokenError(
            f"The answer from {api_url} took too long (more than {DEADLINE_SECONDS:g} seconds), "
            "so the request was ended."
        )
    error = outcome.get("error")
    if isinstance(error, ConnectorTokenError):
        raise error
    if error is not None or "answer" not in outcome:
        raise ConnectorTokenError(
            f"Could not reach Keel at {api_url} ({type(error).__name__})."
        ) from None
    return outcome["answer"]  # type: ignore[return-value]


def _refusal(resp: _Answer, api_url: str) -> ConnectorTokenError:
    """One line for a refused request, from Keel's own answer (which never repeats the key).
    Its words are printed plain: no control characters, one line, cut short."""
    try:
        body = resp.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    error = body.get("error")
    description = _one_line(body.get("error_description") or "")
    if resp.status_code == 429:
        wait = resp.headers.get("Retry-After")
        counted = bool(wait) and wait.isascii() and wait.isdigit() and len(wait) <= 5
        when = f" Try again in {wait} seconds." if counted else " Try again later."
        return ConnectorTokenError(
            "Too many token requests for this connector key (a token lasts an hour; reuse it)."
            + when
        )
    if error == "unauthorized_client":
        return ConnectorTokenError(
            f"{ENV_KEY} holds an API key, not a connector key. Create a connector key at "
            f'{_create_url(api_url)} (choose "Hosted connector").'
        )
    if error == "invalid_target":
        return ConnectorTokenError(
            "Keel does not issue tokens for that hosted connector address. "
            f"Check --resource and {ENV_RESOURCE}."
        )
    if error == "invalid_client":
        if body.get("code") == "token_expired":
            return ConnectorTokenError(
                f"The connector key has expired. Create a new one at {_create_url(api_url)}."
            )
        detail = f" {description}" if description else ""
        return ConnectorTokenError(
            f"Keel refused the connector key.{detail} Keys are at {_create_url(api_url)}."
        )
    detail = f": {description}" if description else ""
    return ConnectorTokenError(
        f"Keel answered {resp.status_code} to the token request{detail}".rstrip(".") + "."
    )


def connector_token(
    *,
    key: str | None = None,
    api_url: str | None = None,
    fresh: bool = False,
    resource: str | None = None,
) -> str:
    """A token for the hosted connector, good for at least five more minutes.

    ``key`` defaults to ``KEEL_CONNECTOR_KEY``; ``api_url`` to ``KEEL_API_URL``, else
    Keel's own API (never the stored login's); ``resource`` (the hosted connector the token
    is for) to ``KEEL_CONNECTOR_RESOURCE``, else Keel's hosted connector when the API is
    Keel's own. ``fresh`` asks Keel even when a remembered token is still good. Raises
    :class:`ConnectorTokenError` with a one-line reason.
    """
    key = key if key is not None else os.environ.get(ENV_KEY, "")
    if not isinstance(key, str):
        raise ConnectorTokenError("The connector key must be text.")
    # White space around ONE key is trimmed (a key read from a file ends in a
    # newline). Anything else in the value is refused below, never sent.
    key = key.strip(" \t\r\n")
    resolved = _api_url(api_url)
    if not key:
        raise ConnectorTokenError(
            f"{ENV_KEY} is not set. Create a connector key at {_create_url(resolved)} "
            f'(choose "Hosted connector") and export it as {ENV_KEY}.'
        )
    if key.startswith(_API_KEY_PREFIX):
        raise ConnectorTokenError(
            f"{ENV_KEY} holds an API key, not a connector key. Create a connector key at "
            f'{_create_url(resolved)} (choose "Hosted connector").'
        )
    if not _KEY_RE.fullmatch(key):
        # A second line, quotes, a "Bearer " prefix, another secret: never sent, never
        # echoed. A value that is two keys would otherwise put both on the wire.
        raise ConnectorTokenError(
            f"{ENV_KEY} must hold one connector key and nothing else (it starts with "
            f"{_KEY_PREFIX}; no quotes, no second line)."
        )
    wanted = _resource(resource, resolved)
    now = time.time()
    if not fresh:
        remembered = _remembered(key, resolved, wanted, now)
        if remembered is not None:
            return remembered

    from keel.auth import _default_client_name

    resp = _ask(
        resolved,
        {"grant_type": "client_credentials", "client_secret": key, "resource": wanted},
        _default_client_name(),
    )
    if resp.status_code != 200:
        raise _refusal(resp, resolved)
    try:
        body = resp.json()
        token = body["access_token"]
        expires_in = body.get("expires_in")
    except _UNREADABLE:
        raise ConnectorTokenError("Keel's answer to the token request held no token.") from None
    if not isinstance(token, str) or not token:
        raise ConnectorTokenError("Keel's answer to the token request held no token.")
    try:
        return _accept(key, resolved, wanted, token, expires_in, now)
    except _UNREADABLE:
        # An integer too large for a float, claims nested past the recursion limit: a
        # caller catches ConnectorTokenError, and nothing else may come out of here.
        raise ConnectorTokenError(
            f"The answer from {resolved} was not a token for the hosted connector, so it was "
            "not used or remembered."
        ) from None


def _accept(
    key: str, resolved: str, wanted: str, token: str, expires_in: object, now: float
) -> str:
    """``token`` once it reads as a live token for ``wanted``, remembered when it has the
    life for it. Raises :class:`ConnectorTokenError` otherwise."""
    if not _is_token_for(token, wanted, now):
        raise ConnectorTokenError(
            f"The answer from {resolved} was not a token for the hosted connector, so it was "
            "not used or remembered."
        )
    # Remembered for the documented hour at most, whatever ``expires_in`` claims
    # (``1e400`` is legal JSON), and never past the token's own ``exp``; and only
    # when that leaves more than the margin, so the file never serves a token
    # about to end.
    if isinstance(expires_in, str):
        try:
            expires_in = float(expires_in)
        except ValueError:
            expires_in = 0
    if isinstance(expires_in, bool) or not isinstance(expires_in, (int, float)):
        expires_in = 0
    # Clamped BEFORE it becomes a float: ``10**400`` is a legal JSON integer and
    # is too large for one. ``x == x`` is false for NaN.
    life = (
        float(min(expires_in, MAX_REMEMBER_SECONDS))
        if expires_in == expires_in and expires_in > 0
        else 0.0
    )
    until = min(now + life, _token_exp(token))
    if until - now > REUSE_MARGIN_SECONDS:
        _remember(key, resolved, wanted, token, until)
    return token


def authorization_header(token: str) -> dict[str, str]:
    """The one header the hosted connector reads, as Claude Code's ``headersHelper`` and
    Codex's ``http_headers_helper`` want it printed."""
    return {"Authorization": f"Bearer {token}"}
