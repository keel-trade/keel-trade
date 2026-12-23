"""keel.wallet_session: sign in, renew, and what is never signed."""

from __future__ import annotations

import logging
import traceback

import httpx
import pytest
import respx
from keel import config as config_module
from keel.config import KeelConfig, load_file_config
from keel.errors import AuthError, KeelError
from keel.token_store import clear_oauth_tokens, clear_wallet_session, store_oauth_tokens
from keel.wallet_session import check_message, sign_in, wallet_client

from ._wallet_fakes import (
    ACCOUNT,
    ADDRESS,
    API,
    KEY,
    TOKEN,
    WALLET_ENV,
    FakeKeel,
    StubWallet,
    challenge_message,
    needs_eth_account,
    stored_session,
)


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for name in WALLET_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("KEEL_API_URL", API)


@pytest.fixture
def keel():
    with respx.mock(assert_all_called=False) as router:
        yield FakeKeel(router)


def test_signing_in_sends_the_contract_and_stores_the_session(keel):
    wallet = StubWallet()
    slot = sign_in(wallet.signer, API)
    challenge, session = keel.requests
    assert challenge.read() == b'{"account":"%s"}' % ACCOUNT.encode()
    sent = httpx.Response(200, content=session.read()).json()
    assert sent == {
        "account": ACCOUNT,
        "message": challenge_message("nonce00000001"),
        "signature": "0x" + "11" * 65,
    }
    assert wallet.messages == [sent["message"]]
    assert load_file_config().wallet_session == slot and slot["access_token"] == TOKEN


def test_an_account_login_and_a_wallet_session_coexist(keel):
    store_oauth_tokens(access_token="acct", refresh_token="r", expires_in=3600, api_url=API)
    sign_in(StubWallet().signer, API)
    stored = load_file_config()
    assert (stored.api_key, stored.wallet_session["access_token"]) == ("acct", TOKEN)
    clear_oauth_tokens()
    assert load_file_config().wallet_session is not None
    store_oauth_tokens(access_token="acct2", refresh_token="r", expires_in=3600, api_url=API)
    clear_wallet_session()
    stored = load_file_config()
    assert (stored.api_key, stored.wallet_session) == ("acct2", None)


def test_the_session_file_is_readable_by_its_owner_only(keel):
    path = config_module.CONFIG_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("api_url: x\n")
    path.chmod(0o644)  # what every earlier version wrote
    sign_in(StubWallet().signer, API)
    assert path.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize(
    "change",
    [
        {"domain": "evil.example"},
        {"address": "0x" + "44" * 20},
        {"chain": 1},
        {"nonce": "anothernonce"},
    ],
)
def test_a_message_that_is_not_ours_is_never_signed(change):
    message = challenge_message(change.pop("nonce", "nonce00000001"), **change)
    with pytest.raises(AuthError, match="was not signed"):
        check_message(message, signer=StubWallet().signer, api_url=API, nonce="nonce00000001")


def test_a_smuggled_second_field_is_never_signed():
    message = challenge_message("nonce00000001") + "\nChain ID: 1"
    with pytest.raises(AuthError):
        check_message(message, signer=StubWallet().signer, api_url=API, nonce="nonce00000001")


def test_control_our_message_is_signed():
    check_message(
        challenge_message("nonce00000001"),
        signer=StubWallet().signer,
        api_url=API,
        nonce="nonce00000001",
    )


def test_a_refusal_keeps_the_servers_code_and_offers_no_browser_login():
    with respx.mock:
        respx.post(f"{API}/v1/auth/wallet/challenge").respond(
            400,
            json={
                "status": 400,
                "detail": "This wallet cannot sign in.",
                "code": "wallet_account_unsupported",
            },
        )
        with pytest.raises(AuthError, match="This wallet cannot sign in") as caught:
            sign_in(StubWallet().signer, API)
    assert caught.value.error_code == "wallet_account_unsupported"
    assert caught.value.recovery_tool is None


def test_a_wallet_client_signs_in_once_and_reuses_the_session(keel):
    wallet = StubWallet()
    keel.script = [httpx.Response(200, json={}), httpx.Response(200, json={})]
    client = wallet_client(wallet.signer)
    client.get("/v1/me")
    client.get("/v1/me")
    assert len(wallet.messages) == 1
    assert {r.headers["authorization"] for r in keel.sent("/v1/me")} == {f"Bearer {TOKEN}"}


def test_an_expiring_session_is_renewed_by_signing(keel):
    from keel.token_store import store_wallet_session

    store_wallet_session(stored_session(minutes=0.5, token="old"))
    keel.script = [httpx.Response(200, json={})]
    wallet = StubWallet()
    wallet_client(wallet.signer).get("/v1/me")
    assert len(wallet.messages) == 1
    assert keel.sent("/v1/me")[0].headers["authorization"] == f"Bearer {TOKEN}"


def test_another_wallets_session_is_not_used(keel):
    from keel.token_store import store_wallet_session

    store_wallet_session(stored_session(token="theirs", account="eip155:84532:0x" + "44" * 20))
    keel.script = [httpx.Response(200, json={})]
    wallet_client(StubWallet().signer).get("/v1/me")
    assert keel.sent("/v1/me")[0].headers["authorization"] == f"Bearer {TOKEN}"


def test_a_revoked_session_is_renewed_once_then_the_401_is_returned(keel):
    from keel.token_store import store_wallet_session

    store_wallet_session(stored_session(token="old"))
    refused = httpx.Response(401, json={"status": 401, "detail": "Authentication required"})
    wallet = StubWallet()
    keel.script = [refused, httpx.Response(200, json={"ok": 1})]
    assert wallet_client(wallet.signer).get("/v1/me") == {"ok": 1}
    keel.script = [refused, refused]
    with pytest.raises(AuthError):
        wallet_client(wallet.signer).get("/v1/me")
    assert len(wallet.messages) == 2


def test_an_expired_session_without_its_wallet_says_so(monkeypatch):
    from keel.client import KeelClient
    from keel.token_store import store_wallet_session

    store_wallet_session(stored_session(minutes=-1))
    with pytest.raises(AuthError, match="has expired") as caught:
        KeelClient().get("/v1/me")
    assert caught.value.error_code == "wallet_session_expired"


def test_no_secret_reaches_a_log_an_error_or_a_repr(keel, monkeypatch, caplog, capsys):
    needs_eth_account()
    monkeypatch.setenv("KEEL_WALLET_KEY", KEY)
    caplog.set_level(logging.DEBUG)
    keel.script = [
        httpx.Response(200, json={}),
        httpx.Response(500),
        httpx.Response(500),
        httpx.Response(500),
    ]
    monkeypatch.setattr("keel.client.time.sleep", lambda s: None)
    client = wallet_client()
    client.get("/v1/me")
    with pytest.raises(KeelError) as caught:
        client.get("/v1/me")
    config = client._config
    assert config.api_key == TOKEN  # the scan has something to find
    printed = capsys.readouterr()
    shown = "".join(
        [
            caplog.text,
            printed.out,
            printed.err,
            "".join(traceback.format_exception(caught.value)),
            str(caught.value.to_envelope()),
            repr(config),
            repr(client._signer),
        ]
    )
    assert ADDRESS not in shown
    for secret in (KEY, KEY[2:], TOKEN):
        assert secret not in shown


def test_no_token_is_in_a_config_repr():
    config = KeelConfig(
        api_key="k-secret", refresh_token="r-secret", pending_claim={"refresh_token": "p-secret"}
    )
    assert "secret" not in repr(config) and "api_url" in repr(config)
