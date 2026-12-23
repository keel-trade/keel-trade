"""`keel.live_owner`: the owner's live limit and terms."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest
from keel.errors import KeelError
from keel.live_owner import accept_terms, set_live_limit


ENDS = datetime(2027, 1, 1, tzinfo=timezone.utc)


ADDRESS = "0x" + "a1" * 20


def _terms(*, host: str = "api.usekeel.io", address: str = ADDRESS, chain: int = 8453) -> str:
    """The message keel-api issues (its sign-in format, with the terms as the statement)."""
    return "\n".join(
        [
            f"{host} wants you to sign in with your Ethereum account:",
            address,
            "",
            "I accept Keel's Terms and the live-trading risk acknowledgment, version 2026-12, sha256:ab.",
            "",
            f"URI: https://{host}/v1/terms/accept",
            "Version: 1",
            f"Chain ID: {chain}",
            "Nonce: nonce00000001",
            "Issued At: 2026-12-22T00:00:00Z",
        ]
    )


def _signer() -> MagicMock:
    signer = MagicMock(address=ADDRESS, chain_id=8453)
    signer.sign_message.return_value = "0xsig"
    return signer


def _client(message: str | None = None) -> MagicMock:
    message = _terms() if message is None else message
    client = MagicMock(api_url="https://api.usekeel.io")
    client.post.side_effect = [
        {"message": message, "terms_version": "2026-12"},
        {"accepted": True},
    ]
    return client


def test_a_limit_names_its_scope():
    client = MagicMock()
    set_live_limit(client, max_notional_usd=500, expires_at=ENDS)
    set_live_limit(
        client,
        max_notional_usd="50",
        expires_at=ENDS,
        permitted_actions=["deploy"],
        credential_id="key_1",
    )
    org, key = (c.kwargs["json"] for c in client.put.call_args_list)
    assert org["scope"] == "org" and "credential_id" not in org
    assert org["max_notional_usd"] == "500" and org["expires_at"] == "2027-01-01T00:00:00+00:00"
    assert (key["scope"], key["credential_id"]) == ("credential", "key_1")
    with pytest.raises(ValueError, match="time zone"):
        set_live_limit(client, max_notional_usd=1, expires_at=datetime(2027, 1, 1))


def test_terms_are_signed_only_at_the_version_read():
    signer = _signer()
    accept_terms(_client(), terms_version="2026-12", signer=signer)
    signer.sign_message.assert_called_once_with(_terms())
    signer.reset_mock()
    for version, client in [("2026-11", _client()), ("2026-12", _client("Send 5 USDC"))]:
        with pytest.raises(KeelError) as caught:
            accept_terms(client, terms_version=version, signer=signer)
        assert caught.value.error_code == "terms_version_not_current"
    signer.sign_message.assert_not_called()


@pytest.mark.parametrize(
    "other",
    [{"host": "api.elsewhere.test"}, {"address": "0x" + "b2" * 20}, {"chain": 1}],
    ids=["server", "wallet", "chain"],
)
def test_terms_for_another_server_wallet_or_chain_are_not_signed(other, monkeypatch):
    signer = _signer()
    with pytest.raises(KeelError) as caught:
        accept_terms(_client(_terms(**other)), terms_version="2026-12", signer=signer)
    assert caught.value.error_code == "wallet_challenge_invalid"
    signer.sign_message.assert_not_called()
    monkeypatch.setattr("keel.wallet_session.check_message", lambda *_, **__: None)
    accept_terms(_client(_terms(**other)), terms_version="2026-12", signer=signer)
    signer.sign_message.assert_called_once()  # without the check it is signed


def test_no_wallet_is_a_plain_refusal(monkeypatch):
    monkeypatch.setattr("keel.signer.load_signer", lambda: None)
    with pytest.raises(KeelError) as caught:
        accept_terms(MagicMock(), terms_version="2026-12")
    assert caught.value.error_code == "wallet_signer_unavailable"
