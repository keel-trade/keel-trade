"""A wallet and a Keel server for the wallet tests, in the shapes of agentic-finance contracts.md."""

from __future__ import annotations

import base64
import json
import os
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from keel.signer import CallbackSigner


API = "https://staging-api.example.test"
HOST = "staging-api.example.test"
#: A throwaway test key (0xab repeated), never funded, and its address.
KEY = "0x" + "ab" * 32
ADDRESS = "0xe239cdc5fbe977a8a141B72194D3CF8c41bC5BC6"
ACCOUNT = f"eip155:84532:{ADDRESS.lower()}"
USDC = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
TOKEN = "kwt_session-token-one"
WALLET_ENV = (
    "KEEL_WALLET_KEY",
    "KEEL_WALLET_KEY_FILE",
    "KEEL_WALLET_CHAIN_ID",
    "KEEL_OWNER",
    "KEEL_FUNDING",
    "KEEL_X402_MAX_USD",
    "KEEL_API_KEY",
    "KEEL_API_URL",
)


def needs_eth_account():
    """Skip where eth-account is not installed, except in CI, where a skip would hide every local-key test."""
    try:
        import eth_account  # noqa: F401
    except ImportError:
        if os.environ.get("CI"):
            pytest.fail("eth-account is not installed: add it to the SDK's dev extra")
        pytest.skip("eth-account is not installed")


class StubWallet:
    """A host wallet: signs with fixed bytes and records everything it was asked to sign."""

    def __init__(self, *, sign_in: bool = True, pays: bool = True):
        self.messages: list[str] = []
        self.typed: list[dict] = []
        self.signer = CallbackSigner(
            address=ADDRESS,
            chain_id=84532,
            sign_message=self._message if sign_in else None,
            sign_typed_data=self._typed if pays else None,
        )

    def _message(self, message):
        self.messages.append(message)
        return "0x" + "11" * 65

    def _typed(self, typed):
        self.typed.append(typed)
        return "0x" + "22" * 65


def challenge_message(
    nonce: str, *, domain: str = HOST, address: str = ADDRESS, chain: int = 84532
):
    return (
        f"{domain} wants you to sign in with your Ethereum account:\n{address}\n\nSign in to Keel.\n\n"
        f"URI: https://{domain}\nVersion: 1\nChain ID: {chain}\nNonce: {nonce}\n"
        "Issued At: 2027-01-15T08:00:00Z\nExpiration Time: 2027-01-15T08:05:00Z"
    )


def payment_required(amount: str = "20000", *, cold: bool = False, **offer) -> dict:
    extensions: dict = {
        "keel": {
            "quote_id": "quo_1",
            "input_fingerprint": "fp",
            "expires_at": "2027-01-15T08:05:00Z",
            "retention_days": 90,
            "order_hint": "backtest",
        }
    }
    if cold:
        extensions["sign-in-with-x"] = {
            "info": {
                "domain": HOST,
                "uri": API,
                "statement": "Sign in to Keel.",
                "version": "1",
                "nonce": "0123456789abcdef",
                "issuedAt": "2027-01-15T08:00:00Z",
                "expirationTime": "2027-01-15T08:05:00Z",
            },
            "supportedChains": [{"chainId": "eip155:84532", "type": "eip191"}],
        }
    return {
        "x402Version": 2,
        "error": "payment_required",
        "resource": {"url": f"{API}/v1/backtests", "mimeType": "application/json"},
        "accepts": [
            {
                "scheme": "exact",
                "network": "eip155:84532",
                "asset": USDC,
                "amount": amount,
                "payTo": "0x" + "22" * 20,
                "maxTimeoutSeconds": 300,
                "extra": {"name": "USDC", "version": "2"},
                **offer,
            }
        ],
        "extensions": extensions,
    }


def session_answer(token: str = TOKEN, expires_in: int = 3600) -> dict:
    return {
        "access_token": token,
        "token_type": "Bearer",
        "expires_in": expires_in,
        "scope": "strategy.read",
        "principal_id": "prn_w",
        "org_id": "org_w",
        "org_created": False,
    }


def stored_session(*, minutes: float = 30, token: str = TOKEN, account: str = ACCOUNT) -> dict:
    return {
        "account": account,
        "access_token": token,
        "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat(),
        "api_url": API,
        "principal_id": "prn_w",
        "org_id": None,
        "scope": None,
    }


def decode(header: str) -> dict:
    return json.loads(base64.b64decode(header))


class FakeKeel:
    """Every request to :data:`API`, answered by the contract. ``script`` answers the compute routes in turn."""

    def __init__(self, router):
        self.requests: list[httpx.Request] = []
        self.script: list = []
        self.issued = 0
        router.route(host=HOST).mock(side_effect=self._answer)

    def sent(self, path: str) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.path == path]

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/v1/auth/wallet/challenge":
            self.issued += 1
            nonce = f"nonce{self.issued:08d}"
            return httpx.Response(200, json={"nonce": nonce, "message": challenge_message(nonce)})
        if path == "/v1/auth/wallet/session":
            return httpx.Response(200, json=session_answer())
        answer = self.script.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer
