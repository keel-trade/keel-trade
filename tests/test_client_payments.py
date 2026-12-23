"""The client's compute calls: one key per call, one payment per key, and when nothing is paid."""

from __future__ import annotations

import httpx
import pytest
import respx
from keel.client import KeelClient
from keel.config import KeelConfig, load_file_config
from keel.errors import AuthError, KeelError
from keel.signer import CallbackSigner, use_signer
from keel.token_store import store_wallet_session
from keel.wallet_session import wallet_client
from keel.x402_payer import PaymentRequiredError

from ._wallet_fakes import (
    ADDRESS,
    API,
    TOKEN,
    WALLET_ENV,
    FakeKeel,
    StubWallet,
    decode,
    payment_required,
    session_answer,
    stored_session,
)


RUN = "/v1/backtests"


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for name in WALLET_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("KEEL_API_URL", API)
    monkeypatch.setattr("keel.client.time.sleep", lambda s: None)
    yield
    use_signer(None)


@pytest.fixture
def keel():
    with respx.mock(assert_all_called=False) as router:
        yield FakeKeel(router)


def ok(**body):
    return httpx.Response(200, json=body or {"run_id": "btr_1"})


def priced(amount="20000", **kwargs):
    return httpx.Response(402, json=payment_required(amount, **kwargs))


def account(**config) -> tuple[KeelClient, StubWallet]:
    wallet = StubWallet()
    return KeelClient(
        KeelConfig(api_key="acct", api_url=API, **config), signer=wallet.signer
    ), wallet


# ── the key and the funding header ───────────────────────────────────────────


@pytest.mark.parametrize(
    "path",
    [
        "/v1/backtests",
        "/v1/backtests/variations",
        "/v1/research/runs",
        "/v1/research/studies/stu_1/versions/2/run",
        "/v1/screeners/scr_1/runs",
        "/v1/paper",
        "/v1/paper/dep_1/renew",
    ],
)
def test_every_compute_post_carries_a_fresh_key(keel, path):
    client, _ = account()
    keel.script = [ok(), ok()]
    client.post(path, json={})
    client.post(path, json={})
    first, second = (r.headers["idempotency-key"] for r in keel.sent(path))
    assert first and second and first != second
    assert "x-keel-funding" not in keel.requests[0].headers


def test_control_another_write_carries_no_key(keel):
    client, _ = account(funding="plan")
    keel.script = [ok()]
    client.post("/v1/strategies", json={})
    assert not {"idempotency-key", "x-keel-funding"} & set(keel.requests[0].headers)


def test_one_key_covers_every_attempt_and_the_callers_own_key_is_kept(keel):
    client, _ = account()
    keel.script = [httpx.ConnectError("down"), httpx.Response(429), ok()]
    client.post(RUN, json={})
    assert len({r.headers["idempotency-key"] for r in keel.requests}) == 1
    keel.requests.clear()
    keel.script = [ok()]
    client.post(RUN, json={}, headers={"idempotency-key": "mine"})
    assert keel.requests[0].headers.get_list("idempotency-key") == ["mine"]


def test_a_lost_compute_answer_is_still_not_resent_by_the_client(keel):
    client, _ = account()
    keel.script = [httpx.ReadTimeout("slow")]
    with pytest.raises(KeelError, match="may still have been applied"):
        client.post(RUN, json={})
    assert len(keel.requests) == 1


def test_the_funding_is_the_calls_then_the_configurations(keel):
    client, _ = account(funding="plan")
    keel.script = [ok(), ok()]
    client.post(RUN, json={})
    client.get("/v1/indicators/rsi", funding="x402", asset="BTC")
    assert [r.headers["x-keel-funding"] for r in keel.requests] == ["plan", "x402"]
    assert keel.requests[1].url.params == httpx.QueryParams(asset="BTC")
    with pytest.raises(KeelError, match="plan or x402"):
        client.post(RUN, json={}, funding="card")


# ── paying ───────────────────────────────────────────────────────────────────


def test_a_402_is_paid_once_under_the_same_key(keel):
    client, wallet = account(funding="x402")
    keel.script = [priced(), ok(order_id="ord_1")]
    assert client.post(RUN, json={"strategy_id": "str_1"}) == {"order_id": "ord_1"}
    asked, paid = keel.requests
    assert "payment-signature" not in asked.headers
    assert asked.headers["idempotency-key"] == paid.headers["idempotency-key"]
    assert asked.read() == paid.read()
    assert decode(paid.headers["payment-signature"])["payload"]["authorization"]["from"] == ADDRESS
    assert "sign-in-with-x" not in paid.headers and len(wallet.typed) == 1
    assert client.last_payment == {
        "price_usd": "0.02",
        "network": "eip155:84532",
        "quote_id": "quo_1",
        "payer": "0xe239…5BC6",
        "idempotency_key": paid.headers["idempotency-key"],
    }


def test_a_refused_payment_is_never_signed_again(keel):
    client, wallet = account(funding="x402")
    keel.script = [priced(), priced()]
    with pytest.raises(PaymentRequiredError, match="not paid a second time"):
        client.post(RUN, json={})
    assert len(wallet.typed) == 1 and len(keel.requests) == 2 and client.last_payment is None


def test_a_resend_under_the_key_carries_the_same_authorization(keel):
    client, wallet = account(funding="x402")
    keel.script = [priced(), httpx.ReadTimeout("slow"), ok()]
    with pytest.raises(KeelError):
        client.post(RUN, json={}, headers={"Idempotency-Key": "k1"})
    client.post(RUN, json={}, headers={"Idempotency-Key": "k1"})
    _, lost, resent = keel.requests
    assert lost.headers["payment-signature"] == resent.headers["payment-signature"]
    assert len(wallet.typed) == 1 and client.last_payment["idempotency_key"] == "k1"


@pytest.mark.parametrize(
    "call",
    [
        {"json": {"dry_run": True}},
        {"json": {}, "dry_run": "true"},
        {"json": {"dry_run": "yes"}},
    ],
)
def test_a_dry_run_is_never_paid(keel, call):
    client, wallet = account(funding="x402")
    keel.script = [priced()]
    with pytest.raises(PaymentRequiredError, match=r"\$0\.02.*Nothing was paid"):
        client.post(RUN, **call)
    assert wallet.typed == [] and len(keel.requests) == 1


def test_control_dry_run_false_is_paid(keel):
    client, wallet = account(funding="x402")
    keel.script = [priced(), ok()]
    client.post(RUN, json={"dry_run": False})
    assert len(wallet.typed) == 1


@pytest.mark.parametrize("funding", [None, "plan"])
def test_the_funding_source_is_never_switched(keel, funding):
    client, wallet = account(funding=funding)
    keel.script = [priced()]
    with pytest.raises(PaymentRequiredError) as caught:
        client.post(RUN, json={})
    assert wallet.typed == [] and len(keel.requests) == 1
    assert caught.value.error_code == "payment_required"


def test_a_price_above_the_limit_is_not_sent(keel):
    client, wallet = account(funding="x402", x402_max_usd="0.01")
    keel.script = [priced()]
    with pytest.raises(PaymentRequiredError, match="above the"):
        client.post(RUN, json={})
    assert wallet.typed == [] and len(keel.requests) == 1


def test_real_money_is_never_paid_to_a_server_that_is_not_production(keel, monkeypatch):
    """A wallet set to Base, and a staging server whose 402 offers Base's USDC: nothing is signed. The server is
    the one THIS client calls, not the one the process is configured for (production here)."""
    monkeypatch.setenv("KEEL_API_URL", "https://api.usekeel.io")
    stub = StubWallet()
    base = CallbackSigner(address=ADDRESS, chain_id=8453, sign_typed_data=stub._typed)
    client = KeelClient(KeelConfig(api_key="acct", api_url=API, funding="x402"), signer=base)
    offer = {
        "network": "eip155:8453",
        "asset": "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",
        "extra": {"name": "USD Coin", "version": "2"},
    }
    keel.script = [priced(**offer)]
    with pytest.raises(PaymentRequiredError, match="takes payment on Base Sepolia") as caught:
        client.post(RUN, json={})
    assert caught.value.error_code == "payment_not_supported"
    assert stub.typed == [] and len(keel.requests) == 1 and client.last_payment is None
    # control: the same wallet set to the staging server's chain pays its Base Sepolia offer
    paying, wallet = account(funding="x402")
    keel.script = [priced(), ok()]
    paying.post(RUN, json={})
    assert len(wallet.typed) == 1


def test_no_wallet_says_how_to_configure_one(keel):
    keel.script = [priced()]
    client = KeelClient(KeelConfig(api_key="acct", api_url=API, funding="x402"))
    with pytest.raises(PaymentRequiredError, match="no wallet is configured"):
        client.post(RUN, json={})


def test_only_a_compute_route_is_paid(keel):
    client, wallet = account(funding="x402")
    keel.script = [priced()]
    with pytest.raises(PaymentRequiredError):
        client.post("/v1/strategies", json={})
    assert wallet.typed == []


def test_a_402_that_is_not_x402_reads_as_before(keel):
    client, wallet = account(funding="x402")
    keel.script = [httpx.Response(402, json={"status": 402, "detail": "Add a card first."})]
    with pytest.raises(KeelError) as caught:
        client.post(RUN, json={})
    assert not isinstance(caught.value, PaymentRequiredError) and wallet.typed == []


# ── a wallet owner ───────────────────────────────────────────────────────────


def test_a_cold_wallet_signs_in_with_its_payment_and_keeps_the_session(keel):
    wallet = StubWallet()
    client = wallet_client(wallet.signer)
    keel.script = [priced(cold=True), ok(order_id="ord_1", session=session_answer()), ok()]
    answer = client.post(RUN, json={})
    assert answer == {"order_id": "ord_1"}  # the token never reaches a tool result
    asked, paid = keel.requests
    assert "authorization" not in asked.headers and asked.headers["x-keel-funding"] == "x402"
    proof = decode(paid.headers["sign-in-with-x"])
    assert (proof["nonce"], proof["address"]) == ("0123456789abcdef", ADDRESS)
    assert load_file_config().wallet_session["access_token"] == TOKEN
    client.get("/v1/me")
    assert keel.requests[-1].headers["authorization"] == f"Bearer {TOKEN}"
    assert len(wallet.messages) == 1


def test_a_cold_wallet_asking_for_something_private_signs_in_then_pays(keel):
    wallet = StubWallet()
    refused = httpx.Response(
        401, json={"status": 401, "code": "auth_required", "detail": "Sign in."}
    )
    keel.script = [refused, priced(), ok()]
    wallet_client(wallet.signer).post(RUN, json={"strategy_id": "str_1"})
    asked, priced_call, paid = keel.sent(RUN)
    assert "authorization" not in asked.headers
    assert (
        priced_call.headers["authorization"] == paid.headers["authorization"] == f"Bearer {TOKEN}"
    )
    assert "sign-in-with-x" not in paid.headers
    assert len({r.headers["idempotency-key"] for r in keel.sent(RUN)}) == 1


def test_a_cold_wallet_never_pays_for_work_it_could_not_read_back(keel):
    wallet = StubWallet()
    keel.script = [priced()]  # no sign-in challenge
    with pytest.raises(KeelError) as caught:
        wallet_client(wallet.signer).post(RUN, json={})
    assert caught.value.error_code == "return_auth_required" and wallet.typed == []

    cannot = StubWallet(sign_in=False)
    keel.script = [priced(cold=True)]
    with pytest.raises(KeelError) as caught:
        wallet_client(cannot.signer).post(RUN, json={})
    assert caught.value.error_code == "return_auth_required" and cannot.typed == []


def test_a_cold_challenge_for_another_site_is_not_answered(keel):
    challenge = payment_required(cold=True)
    challenge["extensions"]["sign-in-with-x"]["info"] |= {
        "domain": "evil.example",
        "uri": "https://evil.example",
    }
    wallet = StubWallet()
    keel.script = [httpx.Response(402, json=challenge)]
    with pytest.raises(AuthError, match="was not signed"):
        wallet_client(wallet.signer).post(RUN, json={})
    assert wallet.messages == [] and wallet.typed == []


def test_a_signed_in_wallet_pays_by_default(keel):
    store_wallet_session(stored_session())
    wallet = StubWallet()
    use_signer(wallet.signer)
    keel.script = [priced(), ok()]
    KeelClient().post(RUN, json={})
    asked, paid = keel.requests
    assert asked.headers["authorization"] == f"Bearer {TOKEN}"
    assert "x-keel-funding" not in asked.headers  # the server's own default for a wallet is x402
    assert "payment-signature" in paid.headers and wallet.messages == []


def test_a_cold_wallets_resend_signs_in_and_carries_the_same_payment(keel):
    wallet = StubWallet()
    client = wallet_client(wallet.signer)
    keel.script = [priced(cold=True), httpx.ReadTimeout("slow"), ok()]
    with pytest.raises(KeelError):
        client.post(RUN, json={}, headers={"Idempotency-Key": "k1"})
    client.post(RUN, json={}, headers={"Idempotency-Key": "k1"})
    _, lost, resent = keel.sent(RUN)
    assert lost.headers["payment-signature"] == resent.headers["payment-signature"]
    assert resent.headers["authorization"] == f"Bearer {TOKEN}" and len(wallet.typed) == 1


def test_a_paid_answer_survives_a_session_that_cannot_be_stored(keel, caplog):
    keel.script = [priced(cold=True), ok(order_id="ord_1", session={"access_token": "t-secret"})]
    client = wallet_client(StubWallet().signer)
    assert client.post(RUN, json={}) == {"order_id": "ord_1"}
    assert "could not be stored" in caplog.text and "t-secret" not in caplog.text
