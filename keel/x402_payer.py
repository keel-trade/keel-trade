"""Pay an x402 challenge: one signed USDC transfer authorization, within a limit the operator sets.

A Keel route that is paid by x402 answers HTTP 402 with the x402 v2 ``PaymentRequired`` document. :func:`pay` picks
the offer it can pay, checks its price against the limit, signs an EIP-3009 ``transferWithAuthorization`` and returns
the ``PAYMENT-SIGNATURE`` header value for the retry. Nothing moves until Keel settles that one authorization, and it
can be used once.

What it signs is fixed here, never taken from the challenge: the ``exact`` scheme only, the USDC contract and its
EIP-712 domain pinned per chain, the signer's own chain, the quoted amount, and a validity of at most one hour.
The chain is also held to the Keel server being called: Base for the production API, Base Sepolia for staging and
a local server (:func:`keel.signer.known_settlement_chain`). A wallet on another chain signs nothing, so a test
server is never paid real money, whatever its 402 offers.

What is NOT checked: the address the 402 names (``payTo``). The amount limit bounds what a wrong address can cost.

This module signs with the :class:`~keel.signer.Signer` directly and never uses the ``x402`` package, installed or
not: its EVM client imports web3, and two signers of one payment would be two behaviors to keep equal. Its output is
held to that package's by recorded vectors (``tests/test_x402_payer.py``).

Quick Start:
    >>> from keel.x402_payer import pay
    >>> header = pay(challenge, signer)              # refuses above KEEL_X402_MAX_USD (default $1.00)
"""

from __future__ import annotations

import base64
import binascii
import json
import re
import secrets
import time
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any

from keel.config import X402_MAX_USD_ENV
from keel.errors import KeelError, UsageError
from keel.signer import Signer, SignerError, known_settlement_chain, signer_capabilities


if TYPE_CHECKING:
    import httpx

    from keel.config import KeelConfig

__all__ = [
    "DEFAULT_MAX_USD",
    "PAYMENT_HEADER",
    "Offer",
    "PaymentRequiredError",
    "pay",
    "price_facts",
    "priced_refusal",
    "read_challenge",
    "select_offer",
    "spend_limit",
]

PAYMENT_HEADER = "PAYMENT-SIGNATURE"
PAYMENT_REQUIRED_HEADER = "PAYMENT-REQUIRED"
#: The most one call may cost unless the operator sets ``KEEL_X402_MAX_USD``.
DEFAULT_MAX_USD = Decimal("1.00")
#: The longest an authorization is left valid, whatever the challenge asks.
MAX_VALIDITY_SECONDS = 3600


@dataclass(frozen=True)
class _Usdc:
    address: str
    name: str
    version: str


#: The only money this signs for (services/indicator-api settings.NETWORK_PINS): Circle's USDC on each chain.
_USDC = {
    8453: _Usdc("0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913", "USD Coin", "2"),
    84532: _Usdc("0x036CbD53842c5426634e7929541eC2318f3dCF7e", "USDC", "2"),
}
_CHAIN_NAMES = {8453: "Base", 84532: "Base Sepolia"}
_USDC_UNITS = Decimal(10) ** 6
_ADDRESS = re.compile(r"0x[0-9a-fA-F]{40}")
_UINT = re.compile(r"[0-9]{1,30}")


class PaymentRequiredError(KeelError):
    """A call that costs money was not paid for. ``detail`` has the price and quote; ``challenge`` the 402 itself."""

    error_code = "payment_required"
    exit_code = 6

    def __init__(self, message: str, *, challenge: Mapping[str, Any], **kwargs: Any) -> None:
        super().__init__(message, **kwargs)
        self.challenge = dict(challenge)
        self.detail = {"code": self.error_code, **price_facts(challenge)}


# ── reading the 402 ──────────────────────────────────────────────────────────


def read_challenge(response: httpx.Response) -> dict[str, Any] | None:
    """The x402 v2 document of a 402: its ``PAYMENT-REQUIRED`` header, where the standard puts it, else its body.

    ``None`` when the 402 is not an x402 challenge (keel-api's "add a card first" is one)."""
    header = response.headers.get(PAYMENT_REQUIRED_HEADER)
    try:
        document = (
            json.loads(base64.b64decode(header, validate=True)) if header else response.json()
        )
    except (binascii.Error, ValueError):
        return None
    if not isinstance(document, dict) or document.get("x402Version") != 2:
        return None
    return document if isinstance(document.get("accepts"), list) else None


def _usd(amount: object) -> Decimal | None:
    return (
        Decimal(amount) / _USDC_UNITS
        if isinstance(amount, str) and _UINT.fullmatch(amount)
        else None
    )


def _money(amount: Decimal) -> str:
    """``$0.02``, ``$0.0125``: at least cents, never rounded."""
    text = format(amount.normalize(), "f")
    whole, _, cents = text.partition(".")
    return f"${whole}.{cents.ljust(2, '0')}"


def price_facts(challenge: Mapping[str, Any]) -> dict[str, Any]:
    """The facts of a 402 a caller can be shown: price, network, and Keel's quote id, expiry and retention."""
    extensions = challenge.get("extensions")
    keel = extensions.get("keel") if isinstance(extensions, dict) else None
    facts: dict[str, Any] = {}
    for offer in challenge.get("accepts") or []:
        price = _usd(offer.get("amount")) if isinstance(offer, dict) else None
        if price is not None:
            facts |= {"price_usd": format(price, "f"), "network": offer.get("network")}
            break
    if isinstance(keel, dict):
        for name in ("quote_id", "input_fingerprint", "expires_at", "retention_days"):
            if keel.get(name) is not None:
                facts[name] = keel[name]
    return facts


def priced_refusal(response: httpx.Response) -> PaymentRequiredError | None:
    """A 402 that names an x402 price, as the error for a call nobody paid for. ``None`` for any other 402."""
    challenge = read_challenge(response)
    if challenge is None:
        return None
    price = price_facts(challenge).get("price_usd")
    cost = (
        f"This call costs {_money(Decimal(price))} by x402"
        if price
        else "This call is paid by x402"
    )
    return PaymentRequiredError(
        f"{cost}. Nothing was paid.",
        challenge=challenge,
        suggestion="Send the call with funding x402 and a configured wallet to pay for it.",
    )


# ── the limit ────────────────────────────────────────────────────────────────


def spend_limit(value: str | Decimal | None = None) -> Decimal:
    """The most one payment may be: ``value``, else :data:`DEFAULT_MAX_USD`. A limit that is not an amount is refused."""
    if value is None:
        return DEFAULT_MAX_USD
    try:
        limit = Decimal(str(value).strip().removeprefix("$"))
    except InvalidOperation:
        limit = Decimal("NaN")
    if not limit.is_finite() or limit < 0:
        raise UsageError(
            f"{X402_MAX_USD_ENV} is not an amount in US dollars.",
            suggestion=f"Set {X402_MAX_USD_ENV} to a number such as 1.00.",
        )
    return limit


def configured_limit(config: KeelConfig | None = None) -> Decimal:
    if config is None:
        from keel.config import load_config

        config = load_config()
    return spend_limit(config.x402_max_usd)


# ── paying ───────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Offer:
    """The one offer of a challenge this wallet can pay. ``accepted`` is the offer exactly as the server sent it."""

    accepted: dict[str, Any]
    pay_to: str
    amount: int
    valid_for_seconds: int
    chain_id: int

    @property
    def price_usd(self) -> Decimal:
        return Decimal(self.amount) / _USDC_UNITS


def _payable(offer: Any, chain_id: int) -> Offer | None:
    usdc = _USDC.get(chain_id)
    if usdc is None or not isinstance(offer, dict):
        return None
    extra = offer.get("extra") if isinstance(offer.get("extra"), dict) else {}
    amount, pay_to, timeout = (
        offer.get("amount"),
        offer.get("payTo"),
        offer.get("maxTimeoutSeconds"),
    )
    if (
        offer.get("scheme") != "exact"
        or offer.get("network") != f"eip155:{chain_id}"
        or str(offer.get("asset", "")).lower() != usdc.address.lower()
        or extra.get("assetTransferMethod", "eip3009") != "eip3009"
        or not (isinstance(amount, str) and _UINT.fullmatch(amount) and int(amount) > 0)
        or not (isinstance(pay_to, str) and _ADDRESS.fullmatch(pay_to))
        or isinstance(timeout, bool)
        or not isinstance(timeout, int)
        or timeout <= 0
    ):
        return None
    return Offer(offer, pay_to, int(amount), min(timeout, MAX_VALIDITY_SECONDS), chain_id)


def select_offer(challenge: Mapping[str, Any], signer: Signer) -> Offer:
    """The first offer in USDC on the signer's chain, or a refusal naming the chain."""
    for offer in challenge.get("accepts") or []:
        found = _payable(offer, signer.chain_id)
        if found is not None:
            return found
    raise PaymentRequiredError(
        "This call is not offered in USDC on this wallet's chain, so nothing was paid.",
        challenge=challenge,
        error_code="payment_not_supported",
        suggestion="Use a wallet on the network the price names (Base, or Base Sepolia on staging).",
    )


def _typed_data(offer: Offer, authorization: Mapping[str, str]) -> dict[str, Any]:
    usdc = _USDC[offer.chain_id]
    return {
        "types": {
            "EIP712Domain": [
                {"name": "name", "type": "string"},
                {"name": "version", "type": "string"},
                {"name": "chainId", "type": "uint256"},
                {"name": "verifyingContract", "type": "address"},
            ],
            "TransferWithAuthorization": [
                {"name": "from", "type": "address"},
                {"name": "to", "type": "address"},
                {"name": "value", "type": "uint256"},
                {"name": "validAfter", "type": "uint256"},
                {"name": "validBefore", "type": "uint256"},
                {"name": "nonce", "type": "bytes32"},
            ],
        },
        "primaryType": "TransferWithAuthorization",
        "domain": {
            "name": usdc.name,
            "version": usdc.version,
            "chainId": offer.chain_id,
            "verifyingContract": usdc.address,
        },
        "message": {
            "from": authorization["from"],
            "to": authorization["to"],
            "value": int(authorization["value"]),
            "validAfter": int(authorization["validAfter"]),
            "validBefore": int(authorization["validBefore"]),
            "nonce": authorization["nonce"],
        },
    }


def _host_payment(challenge: Mapping[str, Any], offer: Offer, signer: Any) -> str:
    """A payment made by the wallet's own function, accepted only if it pays this offer and no more."""
    header = signer.pay_x402({"challenge": dict(challenge), "accepted": dict(offer.accepted)})
    try:
        document = json.loads(base64.b64decode(header, validate=True))
        paid = document["payload"]["authorization"]
        ok = (
            document["accepted"] == offer.accepted
            and int(paid["value"]) == offer.amount
            and str(paid["to"]).lower() == offer.pay_to.lower()
        )
    except (binascii.Error, ValueError, KeyError, TypeError):
        ok = False
    if not ok:
        raise SignerError(
            "The wallet's payment does not match the price Keel quoted, so it was not sent."
        )
    return header


def _require_server_chain(challenge: Mapping[str, Any], signer: Signer, api_url: str) -> None:
    """Refuse a wallet set to another chain than the Keel server at ``api_url`` settles on."""
    expected = known_settlement_chain(api_url)
    if expected is None or signer.chain_id == expected:
        return
    raise PaymentRequiredError(
        f"This Keel server takes payment on {_CHAIN_NAMES[expected]}, and this wallet is set to another chain, "
        "so nothing was paid.",
        challenge=challenge,
        error_code="payment_not_supported",
        suggestion=f"Use a wallet set to chain {expected} ({_CHAIN_NAMES[expected]}) with this server.",
    )


def pay(
    challenge: Mapping[str, Any],
    signer: Signer,
    *,
    max_usd: str | Decimal | None = None,
    api_url: str | None = None,
) -> str:
    """The ``PAYMENT-SIGNATURE`` value paying ``challenge`` once with ``signer``.

    ``api_url`` is the Keel server that sent the challenge (default: the one this process is configured for).

    Refuses, signing nothing, when the wallet's chain is not the one that server settles on, when the price is above
    ``max_usd`` (else ``KEEL_X402_MAX_USD``, else $1.00), when no offer is USDC on the signer's chain, or when the
    wallet cannot pay."""
    if api_url is None:
        from keel.config import configured_api_url

        api_url = configured_api_url()
    _require_server_chain(challenge, signer, api_url)
    offer = select_offer(challenge, signer)
    limit = spend_limit(max_usd) if max_usd is not None else configured_limit()
    if offer.price_usd > limit:
        raise PaymentRequiredError(
            f"This call costs {_money(offer.price_usd)}, above the {_money(limit)} limit for one call. "
            "Nothing was paid.",
            challenge=challenge,
            error_code="spend_limit_exceeded",
            suggestion=f"Raise {X402_MAX_USD_ENV} to at least {format(offer.price_usd, 'f')}, or ask for less work.",
        )
    if not signer_capabilities(signer)["pay_x402"]:
        raise SignerError(
            "This wallet cannot pay by x402. Nothing was paid.",
            suggestion="Configure a wallet that signs EIP-712 typed data.",
        )
    if getattr(signer, "pays_itself", False):
        return _host_payment(challenge, offer, signer)
    authorization = {
        "from": signer.address,
        "to": offer.pay_to,
        "value": str(offer.amount),
        "validAfter": "0",
        "validBefore": str(int(time.time()) + offer.valid_for_seconds),
        "nonce": "0x" + secrets.token_hex(32),
    }
    signature = signer.sign_typed_data(_typed_data(offer, authorization))
    document: dict[str, Any] = {
        "x402Version": 2,
        "payload": {"authorization": authorization, "signature": signature},
        "accepted": offer.accepted,
    }
    # Echoed back as sent: Keel reads its quote id from `extensions.keel`.
    for name in ("resource", "extensions"):
        if challenge.get(name) is not None:
            document[name] = challenge[name]
    return base64.b64encode(json.dumps(document, separators=(",", ":")).encode()).decode("ascii")
