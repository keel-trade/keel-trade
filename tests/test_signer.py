"""keel.signer: loading, what a wallet can do, and that the key never shows."""

from __future__ import annotations

import copy
import pickle
import traceback

import pytest
from keel import signer as signer_module
from keel.config import KeelConfig
from keel.signer import (
    CallbackSigner,
    LocalKeySigner,
    Signer,
    SignerError,
    caip10,
    load_signer,
    settlement_chain_id,
    signer_capabilities,
    signer_configured,
    use_signer,
)

from ._wallet_fakes import ACCOUNT, ADDRESS, API, KEY, WALLET_ENV, needs_eth_account


STAGING = KeelConfig(api_url=API)


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for name in WALLET_ENV:
        monkeypatch.delenv(name, raising=False)
    yield
    use_signer(None)


def test_nothing_configured_is_no_signer():
    assert load_signer(STAGING) is None and not signer_configured(STAGING)
    assert signer_capabilities(None) == {
        "sign_in": False,
        "pay_x402": False,
        "sign_typed_data": False,
    }


def test_the_key_comes_from_the_environment(monkeypatch):
    needs_eth_account()
    monkeypatch.setenv("KEEL_WALLET_KEY", KEY)
    signer = load_signer(STAGING)
    assert (signer.address, signer.chain_id, caip10(signer)) == (ADDRESS, 84532, ACCOUNT)
    assert isinstance(signer, Signer)
    assert signer_capabilities(signer) == {
        "sign_in": True,
        "pay_x402": True,
        "sign_typed_data": True,
    }


@pytest.mark.parametrize("how", ["env", "config"])
def test_the_key_comes_from_a_file(monkeypatch, tmp_path, how):
    needs_eth_account()
    file = tmp_path / "wallet.key"
    file.write_text(KEY + "\n")
    config = KeelConfig(api_url=API)
    if how == "env":
        monkeypatch.setenv("KEEL_WALLET_KEY_FILE", str(file))
    else:
        config.wallet_key_file = str(file)
    assert signer_configured(config) and load_signer(config).address == ADDRESS


def test_a_key_and_a_key_file_together_are_refused(monkeypatch, tmp_path):
    monkeypatch.setenv("KEEL_WALLET_KEY", KEY)
    monkeypatch.setenv("KEEL_WALLET_KEY_FILE", str(tmp_path / "k"))
    with pytest.raises(SignerError, match="both set"):
        load_signer(STAGING)


def test_an_unreadable_key_file_is_an_error_not_no_wallet(monkeypatch, tmp_path):
    monkeypatch.setenv("KEEL_WALLET_KEY_FILE", str(tmp_path / "absent"))
    with pytest.raises(SignerError, match="could not be read"):
        load_signer(STAGING)


def test_a_hosted_server_never_has_a_signer(monkeypatch):
    monkeypatch.setenv("KEEL_WALLET_KEY", KEY)
    monkeypatch.setattr("keel.hosting.is_hosted", lambda: True)
    assert load_signer(STAGING) is None and not signer_configured(STAGING)


def test_a_host_signer_wins_over_the_environment(monkeypatch):
    monkeypatch.setenv("KEEL_WALLET_KEY", KEY)
    host = CallbackSigner(address=ADDRESS, chain_id=8453)
    use_signer(host)
    assert load_signer(STAGING) is host


@pytest.mark.parametrize(
    ("url", "chain"),
    [
        ("https://api.usekeel.io", 8453),
        ("https://staging-api.example.ts.net", 84532),
        ("http://localhost:8080", 84532),
    ],
)
def test_the_chain_follows_the_server(url, chain):
    assert settlement_chain_id(url) == chain


@pytest.mark.parametrize(
    ("url", "stated"),
    [
        ("https://staging-api.example.ts.net", "8453"),  # real money, at a test server
        ("http://localhost:8080", "8453"),
        ("https://api.usekeel.io", "84532"),
    ],
)
def test_the_setting_cannot_move_a_known_server_to_another_chain(monkeypatch, url, stated):
    known = settlement_chain_id(url)
    monkeypatch.setenv("KEEL_WALLET_CHAIN_ID", stated)
    with pytest.raises(SignerError, match="names another chain") as caught:
        settlement_chain_id(url)
    assert str(known) in caught.value.suggestion
    monkeypatch.setenv(
        "KEEL_WALLET_CHAIN_ID", str(known)
    )  # control: repeating the server's chain is fine
    assert settlement_chain_id(url) == known


def test_an_unknown_server_names_the_setting(monkeypatch):
    # A production look-alike must not be read as either environment.
    for url in ("https://keel.example.com", "https://api.usekeel.io.example.com"):
        with pytest.raises(SignerError) as caught:
            settlement_chain_id(url)
        assert "KEEL_WALLET_CHAIN_ID" in caught.value.suggestion
    monkeypatch.setenv("KEEL_WALLET_CHAIN_ID", "8453")
    assert settlement_chain_id("https://keel.example.com") == 8453


def test_a_callback_signer_says_what_it_cannot_do():
    signer = CallbackSigner(
        address=ADDRESS, chain_id=84532, sign_typed_data=lambda data: "0x" + "22" * 65
    )
    assert signer_capabilities(signer) == {
        "sign_in": False,
        "pay_x402": True,
        "sign_typed_data": True,
    }
    assert signer.sign_typed_data({}) == "0x" + "22" * 65
    with pytest.raises(SignerError, match="cannot sign messages"):
        signer.sign_message("x")


def test_a_callback_must_return_a_signature():
    signer = CallbackSigner(address=ADDRESS, chain_id=84532, sign_message=lambda m: b"raw")
    with pytest.raises(SignerError, match="did not return a signature"):
        signer.sign_message("x")


def test_local_signatures_recover_to_the_address():
    needs_eth_account()
    from eth_account import Account
    from eth_account.messages import encode_defunct

    signature = LocalKeySigner(KEY, chain_id=84532).sign_message("hello")
    assert Account.recover_message(encode_defunct(text="hello"), signature=signature) == ADDRESS


def test_without_eth_account_the_error_says_what_to_install(monkeypatch):
    monkeypatch.setitem(__import__("sys").modules, "eth_account", None)
    with pytest.raises(SignerError) as caught:
        LocalKeySigner(KEY, chain_id=84532)
    assert caught.value.error_code == "wallet_support_not_installed"
    assert "keel-trade[wallet]" in caught.value.suggestion


# ── the key never shows ──────────────────────────────────────────────────────


def _shown(error: BaseException) -> str:
    text = "".join(traceback.format_exception(error))
    envelope = str(error.to_envelope()) if hasattr(error, "to_envelope") else ""
    return text + repr(error) + envelope


def test_no_repr_copy_or_pickle_carries_the_key():
    needs_eth_account()
    signer = LocalKeySigner(KEY, chain_id=84532)
    assert KEY[2:] not in repr(signer) and ADDRESS not in repr(signer)
    for leak in (pickle.dumps, copy.copy, copy.deepcopy):
        with pytest.raises(TypeError) as caught:
            leak(signer)
        assert KEY[2:] not in _shown(caught.value)


@pytest.mark.parametrize(
    "bad", [KEY + "0", KEY[:-1] + "z", "0x" + "0" * 64, "f" * 64, "seed words here"]
)
def test_a_bad_key_is_refused_without_repeating_it(bad):
    with pytest.raises(SignerError, match="not a valid private key") as caught:
        LocalKeySigner(bad, chain_id=84532)
    # The source line of the frame names the variable, never its value.
    assert bad not in _shown(caught.value) and bad.removeprefix("0x") not in _shown(caught.value)


def test_control_the_scan_finds_a_key_that_is_there():
    assert KEY[2:] in _shown(ValueError(KEY))


def test_the_module_lists_what_it_exports():
    assert all(hasattr(signer_module, name) for name in signer_module.__all__)
