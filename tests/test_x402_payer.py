"""keel.x402_payer: what is signed, what is refused, and that both match the official client."""

from __future__ import annotations

import base64
import json
from decimal import Decimal

import httpx
import pytest
from keel import x402_payer
from keel.errors import UsageError
from keel.signer import CallbackSigner, LocalKeySigner, SignerError
from keel.wallet_session import signed_challenge_header
from keel.x402_payer import PaymentRequiredError, pay, read_challenge, select_offer, spend_limit

from ._wallet_fakes import (
    ADDRESS,
    API,
    KEY,
    StubWallet,
    decode,
    needs_eth_account,
    payment_required,
)


PRODUCTION = "https://api.usekeel.io"
#: The Keel server each chain's payment is made to.
SERVER = {84532: API, 8453: PRODUCTION}


@pytest.fixture(autouse=True)
def _a_staging_server(monkeypatch):
    """This process talks to a staging server, as the client tests' does: a payment with no ``api_url`` is held to
    the configured server's chain."""
    monkeypatch.setenv("KEEL_API_URL", API)


# Recorded from the x402 package 2.30.0 (its EVM `exact` client and its Sign-In-With-X client) for KEY, the challenge
# below, nonce 0x01…01 and clock 1_800_000_000.
PAYMENT_VECTORS = {
    84532: (
        "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
        "USDC",
        "0x3bb32aa4ff940bfdd69e4c5a83f55086daf12132e5b1d60dad53aae1d5145f1a"
        "4fc5cfc5ac242cd355aa179b2cc043a1b7d55ae0e98654c253aaf8af139a44331c",
    ),
    8453: (
        "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",
        "USD Coin",
        "0x23410b2568f67dd8a350fad04e28255c719a349befc4b3f89c5bf77e926a2b5c"
        "0506f9283f9f3f60f98ee2c447f0624afbf9129250d01f2455d600b98876512d1c",
    ),
}
SIGN_IN_VECTORS = {
    "statement": (
        {"statement": "Sign in to Keel."},
        "0xa354d9c39d5482a600881ecc0e95fe9dfe488a8ed0393281822dae37aa0224e0"
        "2c028cf0da86accbb2af5abd2982bcb91240e68f5d44325255ae823eb4da8fe61b",
    ),
    "no statement": (
        {},
        "0x1035ad3165dfbfcf54676d0199e8e1e7a9479409004e8be4ac4d7c8ac7258fda"
        "090bd6375b8e4cf2cf85877cf255966e1815da0451d7a97b424f6bf0ac2d1d191c",
    ),
    "resources": (
        {"statement": "Sign in to Keel.", "resources": ["https://api.example.test/terms"]},
        "0x544a6501a87a9a491541c6c30427a5ca43ae256f5a43544a296175e8ec3f9ee0"
        "2e8edb1c939e7fd121c7176cbbdd457d1e43253ada2eec82a22992839c6202241b",
    ),
}


@pytest.mark.parametrize("chain", sorted(PAYMENT_VECTORS))
def test_a_payment_is_what_the_official_client_signs(monkeypatch, chain):
    needs_eth_account()
    asset, name, signature = PAYMENT_VECTORS[chain]
    challenge = payment_required(
        network=f"eip155:{chain}", asset=asset, extra={"name": name, "version": "2"}
    )
    monkeypatch.setattr(x402_payer.time, "time", lambda: 1_800_000_000.0)
    monkeypatch.setattr(x402_payer.secrets, "token_hex", lambda n: "01" * n)
    sent = decode(
        pay(challenge, LocalKeySigner(KEY, chain_id=chain), max_usd="1", api_url=SERVER[chain])
    )
    assert sent == {
        "x402Version": 2,
        "payload": {
            "authorization": {
                "from": ADDRESS,
                "to": "0x" + "22" * 20,
                "value": "20000",
                "validAfter": "0",
                "validBefore": "1800000300",
                "nonce": "0x" + "01" * 32,
            },
            "signature": signature,
        },
        "accepted": challenge["accepts"][0],
        "resource": challenge["resource"],
        "extensions": challenge["extensions"],
    }


@pytest.mark.parametrize("case", sorted(SIGN_IN_VECTORS))
def test_a_sign_in_is_what_the_official_client_signs(case):
    needs_eth_account()
    extra, signature = SIGN_IN_VECTORS[case]
    info = {
        "domain": "api.example.test",
        "uri": "https://api.example.test/v1/backtests",
        "version": "1",
        "nonce": "0123456789abcdef",
        "issuedAt": "2027-01-15T08:00:00Z",
        "expirationTime": "2027-01-15T08:05:00Z",
        **extra,
    }
    header = signed_challenge_header(
        {"info": info, "supportedChains": [{"chainId": "eip155:84532", "type": "eip191"}]},
        signer=LocalKeySigner(KEY, chain_id=84532),
        api_url="https://api.example.test",
    )
    assert decode(header) == {
        **info,
        "address": ADDRESS,
        "chainId": "eip155:84532",
        "type": "eip191",
        "signature": signature,
    }


# ── the limit ────────────────────────────────────────────────────────────────


def test_a_price_above_the_limit_signs_nothing():
    wallet = StubWallet()
    with pytest.raises(
        PaymentRequiredError, match=r"costs \$1\.50, above the \$1\.00 limit"
    ) as caught:
        pay(payment_required("1500000"), wallet.signer, max_usd="1.00")
    assert wallet.typed == [] and caught.value.error_code == "spend_limit_exceeded"
    assert caught.value.detail["price_usd"] == "1.5" and caught.value.detail["quote_id"] == "quo_1"


def test_control_a_price_at_the_limit_is_paid():
    wallet = StubWallet()
    pay(payment_required("1000000"), wallet.signer, max_usd="1.00")
    assert len(wallet.typed) == 1


def test_the_limit_reads_the_environment_and_defaults_to_a_dollar(monkeypatch):
    monkeypatch.delenv("KEEL_X402_MAX_USD", raising=False)
    assert x402_payer.configured_limit() == Decimal("1.00")
    monkeypatch.setenv("KEEL_X402_MAX_USD", "0.01")
    with pytest.raises(PaymentRequiredError, match="limit"):
        pay(payment_required(), StubWallet().signer)


@pytest.mark.parametrize("bad", ["lots", "NaN", "Infinity", "-1", ""])
def test_a_limit_that_is_not_an_amount_is_refused(bad):
    with pytest.raises(UsageError):
        spend_limit(bad)


# ── what is never signed ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "offer",
    [
        {"scheme": "upto"},
        {"network": "eip155:8453"},
        {"network": "solana:mainnet"},
        {"asset": "0x" + "33" * 20},
        {"payTo": "keel.eth"},
        {"amount": "0"},
        {"amount": "1e6"},
        {"amount": 20000},
        {"maxTimeoutSeconds": 0},
        {"extra": {"assetTransferMethod": "permit2"}},
    ],
)
def test_an_offer_that_is_not_usdc_on_this_chain_is_refused(offer):
    wallet = StubWallet()
    with pytest.raises(PaymentRequiredError, match="nothing was paid"):
        pay(payment_required(**offer), wallet.signer, max_usd="1")
    assert wallet.typed == []


def _on(chain: int) -> tuple[StubWallet, dict]:
    """A wallet on ``chain`` and a well-formed offer in that chain's USDC."""
    wallet = StubWallet()
    wallet.signer = CallbackSigner(
        address=ADDRESS, chain_id=chain, sign_typed_data=wallet._typed, sign_message=wallet._message
    )
    asset, name, _ = PAYMENT_VECTORS[chain]
    offered = payment_required(
        network=f"eip155:{chain}", asset=asset, extra={"name": name, "version": "2"}
    )
    return wallet, offered


@pytest.mark.parametrize(
    ("server", "chain", "takes"),
    [
        # real money offered by a server that is not production: the case that costs something
        (API, 8453, "Base Sepolia"),
        ("https://staging.example.test", 8453, "Base Sepolia"),
        ("http://localhost:8080", 8453, "Base Sepolia"),
        (PRODUCTION, 84532, "Base"),
    ],
)
def test_a_wallet_on_another_chain_than_the_server_settles_on_signs_nothing(server, chain, takes):
    """Money review 2026-12-22, suspected item: the payer paid whatever a 402 named, on whatever chain the wallet
    was set to. A wallet set to Base (KEEL_WALLET_CHAIN_ID, or a host wallet) paid real USDC to a staging server."""
    wallet, offered = _on(chain)
    with pytest.raises(PaymentRequiredError, match=f"takes payment on {takes},") as caught:
        pay(offered, wallet.signer, max_usd="1", api_url=server)
    assert wallet.typed == [] and caught.value.error_code == "payment_not_supported"
    # control: the same wallet and the same offer, sent by the server that settles on that chain
    pay(offered, wallet.signer, max_usd="1", api_url=SERVER[chain])
    assert len(wallet.typed) == 1


def test_the_server_is_the_configured_one_when_none_is_named(monkeypatch):
    wallet, offered = _on(8453)
    with pytest.raises(PaymentRequiredError, match="takes payment on Base Sepolia"):
        pay(offered, wallet.signer, max_usd="1")  # KEEL_API_URL is the staging server
    monkeypatch.setenv("KEEL_API_URL", PRODUCTION)
    pay(offered, wallet.signer, max_usd="1")
    assert len(wallet.typed) == 1


def test_a_server_keel_does_not_know_is_paid_on_the_wallets_own_chain():
    """Another server's chain is the operator's to state (KEEL_WALLET_CHAIN_ID); the payer adds no rule there."""
    wallet, offered = _on(8453)
    pay(offered, wallet.signer, max_usd="1", api_url="https://keel.example.com")
    assert len(wallet.typed) == 1


def test_the_token_domain_is_pinned_and_the_validity_capped(monkeypatch):
    monkeypatch.setattr(x402_payer.time, "time", lambda: 1000.0)
    wallet = StubWallet()
    challenge = payment_required(
        extra={"name": "Other Coin", "version": "9"}, maxTimeoutSeconds=10**9
    )
    pay(challenge, wallet.signer, max_usd="1")
    (typed,) = wallet.typed
    assert (typed["domain"]["name"], typed["domain"]["version"]) == ("USDC", "2")
    assert typed["message"]["validBefore"] == 1000 + 3600


def test_each_payment_has_its_own_nonce():
    wallet = StubWallet()
    for _ in range(2):
        pay(payment_required(), wallet.signer, max_usd="1")
    first, second = (t["message"]["nonce"] for t in wallet.typed)
    assert first != second


def test_a_wallet_that_cannot_pay_says_so():
    with pytest.raises(SignerError, match="cannot pay"):
        pay(payment_required(), StubWallet(pays=False).signer, max_usd="1")


def test_a_wallet_with_its_own_payment_function_must_pay_the_quote():
    def host(value):
        def pays(request):
            document = {
                "accepted": request["accepted"],
                "payload": {"authorization": {"value": value, "to": "0x" + "22" * 20}},
            }
            return base64.b64encode(json.dumps(document).encode()).decode()

        return CallbackSigner(address=ADDRESS, chain_id=84532, pay_x402=pays)

    assert decode(pay(payment_required(), host("20000"), max_usd="1"))["accepted"]
    with pytest.raises(SignerError, match="does not match the price"):
        pay(payment_required(), host("20001"), max_usd="1")


# ── reading a 402 ────────────────────────────────────────────────────────────


def test_a_402_is_read_from_its_header_then_its_body():
    document = payment_required()
    header = base64.b64encode(json.dumps(document).encode()).decode()
    assert read_challenge(httpx.Response(402, json=document)) == document
    assert read_challenge(httpx.Response(402, headers={"PAYMENT-REQUIRED": header})) == document


@pytest.mark.parametrize("body", [{"detail": "Add a card."}, {"x402Version": 1, "accepts": []}, []])
def test_a_402_that_is_not_x402_is_not_a_challenge(body):
    assert read_challenge(httpx.Response(402, json=body)) is None


def test_the_first_payable_offer_is_chosen():
    challenge = payment_required()
    challenge["accepts"].insert(0, {"scheme": "upto"})
    assert select_offer(challenge, StubWallet().signer).amount == 20000
