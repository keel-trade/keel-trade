"""Sign in to Keel with a wallet, and stay signed in by signing again.

``POST /v1/auth/wallet/challenge`` returns a single-use EIP-4361 message; the wallet signs it; ``POST
/v1/auth/wallet/session`` answers a one-hour Keel token for the organization that address owns. There is no refresh
token: an expired session is renewed with a new challenge and a new signature.

Before anything is signed, the message must be the one this process asked for: this API's own host, this wallet's
address, its chain and the challenge's nonce. A server that relays another site's challenge gets no signature.

The session is stored beside the login, in its own slot (:func:`keel.token_store.store_wallet_session`).

Quick Start:
    >>> from keel.wallet_session import wallet_client
    >>> client = wallet_client()                      # KEEL_WALLET_KEY, signs in on the first call
    >>> client.get("/v1/me")
"""

from __future__ import annotations

import base64
import dataclasses
import json
import re
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

import httpx

from keel.config import (
    CREDENTIAL_SOURCE_WALLET,
    OWNER_WALLET,
    KeelConfig,
    _parse_expires_at,
    load_config,
)
from keel.errors import AuthError, _refusal_detail, server_words
from keel.signer import (
    Signer,
    SignerError,
    caip10,
    checksum_address,
    load_signer,
    signer_capabilities,
)


if TYPE_CHECKING:
    from keel.client import KeelClient

__all__ = [
    "RENEW_WITHIN_SECONDS",
    "SIGN_IN_EXTENSION",
    "SIGN_IN_HEADER",
    "accept_session",
    "check_message",
    "is_live",
    "needs_wallet_error",
    "renew",
    "sign_in",
    "signed_challenge_header",
    "wallet_client",
    "with_session",
]

CHALLENGE_PATH = "/v1/auth/wallet/challenge"
SESSION_PATH = "/v1/auth/wallet/session"
#: The sign-in challenge a 402 carries for a caller with no session, and the header that answers it (x402's
#: Sign-In-With-X extension).
SIGN_IN_EXTENSION = "sign-in-with-x"
SIGN_IN_HEADER = "SIGN-IN-WITH-X"
#: A session with this little time left is renewed before a call uses it.
RENEW_WITHIN_SECONDS = 60
_TIMEOUT = httpx.Timeout(connect=5.0, read=30.0, write=5.0, pool=5.0)

_HEADER = re.compile(r"^(?P<domain>[^\s/]+) wants you to sign in with your Ethereum account:$")
#: The EIP-4361 fields read back from the message; each must appear exactly once.
_FIELDS = ("URI", "Chain ID", "Nonce")


def _refused(message: str, *, code: str, suggestion: str, retryable: bool = False) -> AuthError:
    err = AuthError(message, error_code=code, suggestion=suggestion, retryable=retryable)
    err.recovery_tool = None  # `keel_auth_login` signs a person in, not a wallet
    return err


def needs_wallet_error() -> AuthError:
    """A wallet sign-in, asked for or needed by the selected owner, with no wallet to do it."""
    return _refused(
        "No wallet is set up here to sign in with.",
        code="wallet_not_configured",
        suggestion=(
            "Set KEEL_WALLET_KEY_FILE to a file holding the wallet's key (or KEEL_WALLET_KEY), then run "
            "`keel auth wallet`. To use a Keel account instead, run `keel auth use account`."
        ),
    )


def _cannot_sign_in() -> SignerError:
    return SignerError(
        "This wallet can pay but cannot sign in, so it cannot own private work at Keel. Nothing was paid.",
        error_code="return_auth_required",
        suggestion="Configure a wallet that signs messages, or sign in with `keel auth login`.",
    )


# ── the challenge ────────────────────────────────────────────────────────────


def check_message(message: str, *, signer: Signer, api_url: str, nonce: str) -> None:
    """Refuse to sign ``message`` unless it signs THIS wallet in to THIS Keel server, once."""
    lines = message.split("\n")
    header = _HEADER.fullmatch(lines[0]) if lines else None
    found: dict[str, list[str]] = {name: [] for name in _FIELDS}
    for line in lines[2:]:
        name, sep, value = line.partition(": ")
        if sep and name in found:
            found[name].append(value)
    api = urlsplit(api_url)
    expected = {
        "URI": (api.scheme, api.netloc.lower()),
        "Chain ID": str(signer.chain_id),
        "Nonce": nonce,
    }
    ok = (
        header is not None
        and header["domain"].lower() == api.netloc.lower()
        and len(lines) > 2
        and lines[1].lower() == signer.address.lower()
        and all(len(values) == 1 for values in found.values())
    )
    if ok:
        uri = urlsplit(found["URI"][0])
        got = {
            "URI": (uri.scheme, uri.netloc.lower()),
            "Chain ID": found["Chain ID"][0],
            "Nonce": found["Nonce"][0],
        }
        ok = got == expected
    if not ok:
        raise _refused(
            "The message to sign does not match this wallet and this Keel server, so it was not signed.",
            code="wallet_challenge_invalid",
            suggestion="Check that KEEL_API_URL is Keel's address and that the wallet is on its chain.",
        )


def _post(api_url: str, path: str, body: Mapping[str, Any]) -> dict[str, Any]:
    from keel.client import CLIENT_HEADER, client_header_value
    from keel.surface import current_surface

    try:
        response = httpx.post(
            api_url.rstrip("/") + path,
            json=dict(body),
            headers={CLIENT_HEADER: client_header_value(), "x-keel-surface": current_surface()},
            timeout=_TIMEOUT,
        )
    except httpx.HTTPError:
        raise _refused(
            "Keel could not be reached to sign the wallet in.",
            code="error",
            suggestion="Retry in a few seconds.",
            retryable=True,
        ) from None
    if not response.is_success:
        code, _ = _refusal_detail(response.text)
        words = server_words(response.text)
        raise _refused(
            words or "Keel did not accept the wallet sign-in.",
            code=code or "wallet_sign_in_failed",
            suggestion="Run `keel auth wallet` to try again with a new challenge.",
            retryable=response.status_code >= 500 or response.status_code == 429,
        )
    try:
        answer = response.json()
    except ValueError:
        answer = None
    if not isinstance(answer, dict):
        raise _refused(
            "Keel's answer to the wallet sign-in could not be read.",
            code="server_error",
            suggestion="Retry in a few seconds.",
            retryable=True,
        )
    return answer


def _session_slot(answer: Mapping[str, Any], *, account: str, api_url: str) -> dict[str, Any]:
    """The stored slot for a session answer: ``{access_token, token_type, expires_in, scope, principal_id, org_id,
    org_created}``. The organization is created by the wallet's first write; its id is the same before and after."""
    token, lifetime = answer.get("access_token"), answer.get("expires_in")
    if (
        not isinstance(token, str)
        or not token
        or isinstance(lifetime, bool)
        or not isinstance(lifetime, int)
    ):
        raise _refused(
            "Keel's answer to the wallet sign-in could not be read.",
            code="server_error",
            suggestion="Retry in a few seconds.",
            retryable=True,
        )
    expires = datetime.now(timezone.utc) + timedelta(seconds=lifetime)
    return {
        "account": account,
        "access_token": token,
        "expires_at": expires.isoformat(),
        "api_url": api_url.rstrip("/"),
        "principal_id": answer.get("principal_id"),
        "org_id": answer.get("org_id"),
        "org_created": answer.get("org_created"),
        "scope": answer.get("scope"),
    }


def _eip4361(info: Mapping[str, Any], *, address: str, chain_id: int) -> str:
    """The EIP-4361 text of a Sign-In-With-X challenge: the server rebuilds it from the same fields and recovers the
    signer from it, so every line and blank line is fixed by the standard."""
    statement = info.get("statement")
    lines = [f"{info['domain']} wants you to sign in with your Ethereum account:", address, ""]
    if statement is not None:
        lines += [str(statement), ""]
    else:
        lines.append("")
    lines += [
        f"URI: {info['uri']}",
        f"Version: {info['version']}",
        f"Chain ID: {chain_id}",
        f"Nonce: {info['nonce']}",
        f"Issued At: {info['issuedAt']}",
    ]
    if info.get("expirationTime"):
        lines.append(f"Expiration Time: {info['expirationTime']}")
    if info.get("notBefore"):
        lines.append(f"Not Before: {info['notBefore']}")
    if info.get("requestId") is not None:
        lines.append(f"Request ID: {info['requestId']}")
    if info.get("resources") is not None:
        lines += ["Resources:", *(f"- {resource}" for resource in info["resources"])]
    return "\n".join(lines)


def signed_challenge_header(extension: Any, *, signer: Signer, api_url: str) -> str:
    """The ``SIGN-IN-WITH-X`` value answering a 402's sign-in challenge: base64 JSON of its fields and the signature.

    ``extension`` is ``extensions["sign-in-with-x"]``: ``{info, supportedChains}``."""
    if not signer_capabilities(signer)["sign_in"]:
        raise _cannot_sign_in()
    info = extension.get("info") if isinstance(extension, dict) else None
    chains = extension.get("supportedChains") if isinstance(extension, dict) else None
    chain = f"eip155:{signer.chain_id}"
    offered = isinstance(chains, list) and any(
        isinstance(c, dict) and c.get("chainId") == chain and c.get("type") == "eip191"
        for c in chains
    )
    required = ("domain", "uri", "version", "nonce", "issuedAt")
    if not isinstance(info, dict) or not all(isinstance(info.get(k), str) for k in required):
        offered = False
    if not offered:
        raise _refused(
            "Keel's sign-in challenge does not fit this wallet, so it was not signed.",
            code="wallet_challenge_invalid",
            suggestion="Check that the wallet is on Keel's chain: Base, or Base Sepolia on staging.",
        )
    address = checksum_address(signer.address)
    message = _eip4361(info, address=address, chain_id=signer.chain_id)
    check_message(message, signer=signer, api_url=api_url, nonce=info["nonce"])
    known = (*required, "statement", "expirationTime", "notBefore", "requestId", "resources")
    payload = {k: info[k] for k in known if info.get(k) is not None}
    payload |= {
        "address": address,
        "chainId": chain,
        "type": "eip191",
        "signature": signer.sign_message(message),
    }
    return base64.b64encode(json.dumps(payload).encode()).decode("ascii")


def sign_in(signer: Signer, api_url: str) -> dict[str, Any]:
    """Sign ``signer`` in at ``api_url``, store the session and return its slot (which holds the token)."""
    if not signer_capabilities(signer)["sign_in"]:
        raise _cannot_sign_in()
    account = caip10(signer)
    challenge = _post(api_url, CHALLENGE_PATH, {"account": account})
    message, nonce = challenge.get("message"), challenge.get("nonce")
    if not isinstance(message, str) or not isinstance(nonce, str) or not nonce:
        raise _refused(
            "Keel's sign-in challenge could not be read.",
            code="wallet_challenge_invalid",
            suggestion="Retry in a few seconds.",
            retryable=True,
        )
    check_message(message, signer=signer, api_url=api_url, nonce=nonce)
    signature = signer.sign_message(message)
    answer = _post(
        api_url, SESSION_PATH, {"account": account, "message": message, "signature": signature}
    )
    return accept_session(answer, signer=signer, api_url=api_url)


def accept_session(answer: Mapping[str, Any], *, signer: Signer, api_url: str) -> dict[str, Any]:
    """Store a session Keel returned (the session route, or a paid response to a caller with none)."""
    from keel.token_store import store_wallet_session

    slot = _session_slot(answer, account=caip10(signer), api_url=api_url)
    store_wallet_session(slot)
    return slot


# ── the client's side ────────────────────────────────────────────────────────


def is_live(config: KeelConfig, signer: Signer | None) -> bool:
    """Whether ``config`` holds a session for ``signer`` with enough time left to use.

    Another wallet's session is not this one's, however fresh."""
    session = config.wallet_session or {}
    if not config.api_key or config.token_expires_at is None:
        return False
    if signer is not None and session.get("account") != caip10(signer):
        return False
    deadline = datetime.now(timezone.utc) + timedelta(seconds=RENEW_WITHIN_SECONDS)
    return config.token_expires_at > deadline


def with_session(config: KeelConfig, slot: dict[str, Any]) -> KeelConfig:
    """``config`` acting on the session in ``slot``."""
    return dataclasses.replace(
        config,
        api_key=slot["access_token"],
        token_expires_at=_parse_expires_at(slot["expires_at"]),
        wallet_session=slot,
    )


def renew(config: KeelConfig, signer: Signer | None) -> KeelConfig:
    """``config`` with a new session, from a new challenge and signature."""
    if signer is None:
        if config.wallet_session is None:
            raise needs_wallet_error()
        raise _refused(
            "The wallet session has expired, and no wallet is configured to renew it.",
            code="wallet_session_expired",
            suggestion="Set KEEL_WALLET_KEY_FILE (or KEEL_WALLET_KEY), then run `keel auth wallet`.",
        )
    return with_session(config, sign_in(signer, config.api_url))


def wallet_client(
    signer: Signer | None = None,
    *,
    api_url: str | None = None,
    funding: str | None = None,
    max_usd: str | None = None,
) -> KeelClient:
    """A client that acts as a wallet owner, whatever ``KEEL_OWNER`` says: it signs in on its first call and pays by
    x402 within ``max_usd`` (else ``KEEL_X402_MAX_USD``). ``signer`` defaults to the configured one."""
    from keel.client import KeelClient
    from keel.hosting import hosted_auth_error, is_hosted

    if is_hosted():
        raise hosted_auth_error()
    loaded = load_config()
    config = KeelConfig(
        api_url=api_url or loaded.api_url,
        credential_source=CREDENTIAL_SOURCE_WALLET,
        selected_owner=OWNER_WALLET,
        selected_by="wallet_client",
        funding=funding or loaded.funding,
        x402_max_usd=max_usd or loaded.x402_max_usd,
        wallet_key_file=loaded.wallet_key_file,
    )
    signer = signer or load_signer(config)
    if signer is None:
        raise needs_wallet_error()
    from keel.config import load_file_config

    stored = load_file_config().wallet_session
    if (
        stored
        and stored.get("account") == caip10(signer)
        and stored.get("api_url") == config.api_url.rstrip("/")
    ):
        config = with_session(config, stored)
    return KeelClient(config=config, signer=signer)
