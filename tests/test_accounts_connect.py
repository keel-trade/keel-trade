"""`keel_accounts_connect`: readiness, signing with the caller's wallet, and a half-made connection.

The payloads come from keel-api's own builders (``services/keel-api/src/utils/eip712.py``), so a change there that
the tool would refuse to sign is red here. No venue and no network: ``Keel`` answers the routes from memory.
"""

from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path

import keel.tools.outcomes.accounts_connect as tool_module
import pytest
from keel.errors import KeelError
from keel.signer import CallbackSigner
from keel.tools.outcomes._base import ToolContext


MAIN = "0x" + "a1" * 20
OTHER = "0x" + "b2" * 20
AGENT = "0x" + "c3" * 20
BUILDER = "0x" + "d4" * 20
SIGNATURE = "0x" + "5e" * 65
FEE = {"builder_address": BUILDER, "max_percent": "0.05%", "max_bps": 5.0}

_EIP712 = Path(__file__).resolve().parents[4] / "services/keel-api/src/utils/eip712.py"


def _builders():
    if not _EIP712.exists():  # pragma: no cover - the SDK published alone
        pytest.skip("monorepo only")
    spec = importlib.util.spec_from_file_location("keel_api_eip712", _EIP712)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Wallet:
    """A host's wallet that records what it was asked to sign."""

    def __init__(self, address: str = MAIN, *, typed: bool = True) -> None:
        self.signed: list[dict] = []
        self.signer = CallbackSigner(
            address=address,
            chain_id=8453,
            sign_message=lambda _: SIGNATURE,
            sign_typed_data=self._sign if typed else None,
        )

    def _sign(self, typed: dict) -> str:
        self.signed.append(typed)
        return SIGNATURE


class Keel:
    """keel-api's account routes for one wallet."""

    def __init__(self, *, key_pending: bool = False) -> None:
        eip = _builders()
        self.fee_payload = eip.build_approve_builder_fee_payload(BUILDER, "0.05%", 2)
        self.agent_payload = eip.build_approve_agent_payload(AGENT, 1, eip.agent_valid_until_ms(1))
        self.key_pending = key_pending
        self.check = {
            "verdict": "seen",
            "venue_seen": True,
            "account_value_usd": "120.00",
            "account_mode": "unifiedAccount",
            "approvals": {
                "connection": None,
                "keel_agent": None,
                "other_agents": 1,
                "displaces": None,
                "builder_fee": {**FEE, "approved_bps": 0.0, "approved": False},
            },
        }
        self.writes: list[tuple[str, dict | None]] = []
        self.fail_authorize = False
        self.still_paused: list[dict] | None = None
        self.displacement: dict | None = None

    @property
    def approvals(self) -> dict:
        return self.check["approvals"]

    def get(self, path, **params):
        assert path == "/v1/accounts/check-deposit"
        assert params == {"wallet_address": MAIN, "include_approvals": True}
        return copy.deepcopy(self.check)

    def _issued(self) -> dict:
        return {
            "account_id": "acct_1",
            "agent_address": AGENT,
            "eip712_approve_agent": None if self.key_pending else self.agent_payload,
            "eip712_approve_builder_fee": self.fee_payload,
            "agent_key_pending": self.key_pending,
        }

    def post(self, path, json=None):
        self.writes.append((path, json))
        if path in ("/v1/accounts", "/v1/accounts/acct_1/resume"):
            self.approvals["connection"] = {
                "account_id": "acct_1",
                "status": "pending_authorization",
            }
            return self._issued()
        if path == "/v1/accounts/acct_1/agent-key":
            self.key_pending = False
            return self._issued()
        if path == "/v1/accounts/acct_1/reauthorize":
            return {
                "account_id": "acct_1",
                "new_agent_address": AGENT,
                "eip712_approve_agent": self.agent_payload,
                "displacement_warning": self.displacement,
            }
        assert path == "/v1/accounts/acct_1/authorize"
        if self.fail_authorize:
            self.fail_authorize = False
            self.approvals["keel_agent"] = {"address": AGENT, "valid_until": None}
            raise KeelError("The venue did not answer.", error_code="server_error")
        self.approvals["connection"]["status"] = "authorized"
        self.approvals["keel_agent"] = {"address": AGENT, "valid_until": None}
        self.approvals["builder_fee"]["approved"] = True
        return {
            "account_id": "acct_1",
            "status": "authorized",
            "agent_address": AGENT,
            "expires_at": "2027-06-20T00:00:00Z",
            "still_paused": self.still_paused,
        }

    @property
    def paths(self) -> list[str]:
        return [path for path, _ in self.writes]


@pytest.fixture
def keel():
    return Keel()


@pytest.fixture
def configured(monkeypatch):
    """The wallet configured on this machine; ``configured(None)`` for none."""

    def use(wallet: Wallet | None) -> Wallet | None:
        monkeypatch.setattr(tool_module, "load_signer", lambda: wallet and wallet.signer)
        return wallet

    return use


def run(keel: Keel, step: str | None = None, **args) -> dict:
    given = {"account_address": MAIN, **({"step": step} if step else {}), **args}
    ctx = ToolContext(api_client=keel, app_url="https://app.usekeel.io")
    return tool_module.ACCOUNTS_CONNECT.handler(given, ctx).to_envelope()


def refused(keel: Keel, step: str | None = None, **args) -> KeelError:
    with pytest.raises(KeelError) as caught:
        run(keel, step, **args)
    return caught.value


# ── readiness ──


def test_readiness_reads_and_changes_nothing(keel, configured):
    wallet = configured(Wallet())
    ready = run(keel)
    assert (ready["ready"], ready["connected"], ready["blocked_by"]) == (True, False, [])
    assert ready["venue"]["collateral_usd"] == "120.00"
    assert ready["wallet"]["is_main_wallet"] is True
    assert "cannot withdraw" in ready["would_approve"][0]
    assert "5 basis points (0.05%)" in ready["would_approve"][1]
    assert "$5 on $10,000" in ready["would_approve"][1]
    assert ready["would_displace"] is None
    assert ready["next_action"]["args"] == {"account_address": MAIN, "step": "sign"}
    assert keel.writes == [] and wallet.signed == []


@pytest.mark.parametrize("step", ["readiness", "sign"])
@pytest.mark.parametrize("wallet", [None, "no typed data"])
def test_a_wallet_that_cannot_sign_is_refused_before_any_funding_words(
    keel, configured, step, wallet
):
    """Fails when `_signer` is not asked first: the unfunded account's words would come back instead."""
    configured(None if wallet is None else Wallet(typed=False))
    keel.check.update(verdict="unseen", venue_seen=False)
    err = refused(keel, step)
    assert err.error_code == "provider_unsupported"
    assert "deposit" not in f"{err} {err.suggestion}".lower()
    assert keel.writes == []
    configured(Wallet())
    assert "deposit" in run(keel)["blocked_by"][0]  # control: the same account, a wallet that can


def test_readiness_names_the_main_wallet_and_the_mode(keel, configured):
    configured(Wallet(OTHER))
    keel.check.update(verdict="mode_unsupported", account_mode="portfolioMargin")
    blocked = run(keel)
    assert blocked["ready"] is False and "next_action" not in blocked
    main, mode = blocked["blocked_by"]
    assert "builder-fee approval" in main and "only from the main wallet" in main
    assert "portfolioMargin" in mode and "Keel does not change it" in mode


# ── signing ──


def test_sign_connects_and_shows_no_signature(keel, configured):
    wallet = configured(Wallet())
    done = run(keel, "sign")
    assert done["status"] == "connected" and done["account_id"] == "acct_1"
    assert AGENT in done["approved"][0] and "0.05%" in done["approved"][1]
    assert keel.paths == ["/v1/accounts", "/v1/accounts/acct_1/authorize"]
    assert [t["primaryType"].split(":")[1] for t in wallet.signed] == [
        "ApproveAgent",
        "ApproveBuilderFee",
    ]
    assert SIGNATURE not in json.dumps(done)
    assert keel.writes[-1][1]["approve_agent_signature"] == SIGNATURE  # it was signed (non-vacuity)
    again = run(keel, "sign")
    assert again["approved"] == [] and len(wallet.signed) == 2


def test_the_builder_fee_is_signed_before_a_pending_key(configured):
    keel = Keel(key_pending=True)
    configured(Wallet())
    assert run(keel, "sign")["status"] == "connected"
    assert keel.paths[1:] == ["/v1/accounts/acct_1/agent-key", "/v1/accounts/acct_1/authorize"]


def test_another_wallet_signs_nothing(keel, configured, monkeypatch):
    """A stranger's approval spends the new key on the stranger's own account. The seed removes the check."""
    wallet = configured(Wallet(OTHER))
    assert refused(keel, "sign").error_code == "signer_not_main_wallet"
    assert keel.writes == [] and wallet.signed == []

    class Lying(str):
        def lower(self):
            return MAIN

    class Unchecked:
        address = Lying(OTHER)
        sign_typed_data = staticmethod(wallet.signer.sign_typed_data)

    monkeypatch.setattr(tool_module, "_signer", Unchecked)
    run(keel, "sign")
    assert wallet.signed  # with the comparison defeated the stranger does sign


def _usd_send(payload):
    return {
        **payload,
        "primaryType": "HyperliquidTransaction:UsdSend",
        "types": {"HyperliquidTransaction:UsdSend": [{"name": "destination", "type": "string"}]},
        "message": {"destination": OTHER, "amount": "120"},
    }


def _with(**message):
    return lambda payload: {**payload, "message": {**payload["message"], **message}}


@pytest.mark.parametrize(
    ("which", "change"),
    [
        ("agent_payload", _usd_send),
        ("agent_payload", _with(agentAddress=OTHER)),
        ("agent_payload", _with(amount="120")),
        ("agent_payload", _with(agentName="")),
        ("agent_payload", lambda p: {**p, "domain": {**p["domain"], "chainId": 1}}),
        ("fee_payload", _usd_send),
        ("fee_payload", _with(maxFeeRate="0.1%")),
        ("fee_payload", _with(builder=OTHER)),
    ],
)
def test_only_the_approval_that_was_described_is_signed(
    keel, configured, monkeypatch, which, change
):
    """A server that sends a transfer, or another fee, builder or agent, gets no signature on it."""
    wallet = configured(Wallet())
    bad = change(getattr(keel, which))
    setattr(keel, which, bad)
    assert refused(keel, "sign").error_code == "approval_not_recognized"
    assert bad not in wallet.signed
    assert "/v1/accounts/acct_1/authorize" not in keel.paths
    monkeypatch.setattr(tool_module, "_checked", lambda payload, *_: payload)
    run(keel, "sign")
    assert bad in wallet.signed  # without the check it is signed


def test_a_displaced_agent_needs_the_owners_word(keel, configured):
    wallet = configured(Wallet())
    keel.approvals["keel_agent"] = {"address": OTHER, "valid_until": None}
    keel.approvals["displaces"] = {
        "scope": "existing_agent",
        "live_strategy_affected": True,
        "strategy_name": "Carry",
    }
    ready = run(keel)
    assert "Carry" in ready["would_displace"] and "stop trading" in ready["would_displace"]
    assert ready["next_action"]["args"]["replace_existing"] is True
    err = refused(keel, "sign")
    assert err.error_code == "would_displace_agent"
    assert keel.writes == [] and wallet.signed == []  # refused before a key was made
    done = run(keel, "sign", replace_existing=True)
    assert "Carry" in done["replaced"]


# ── a half-made connection ──


def test_a_partial_setup_is_reported_and_finished_once(keel, configured):
    configured(Wallet())
    keel.fail_authorize = True
    refused(keel, "sign")
    partial = run(keel, "status")
    assert partial["status"] == "partial"
    assert "already holds a Keel trading agent" in partial["note"]
    assert "To undo it" in partial["note"] and "acct_1" in partial["note"]
    done = run(keel, partial["next_action"]["args"]["step"])
    assert done["status"] == "connected"
    # Its own agent, already at the venue, is not a displacement; and no second account was made.
    assert keel.paths.count("/v1/accounts") == 1
    assert keel.paths.count("/v1/accounts/acct_1/resume") == 1
    assert run(keel, "status")["status"] == "connected"


def test_status_tells_a_dead_connection_from_a_leftover(keel, configured):
    configured(None)  # a read: no wallet needed
    assert run(keel, "status")["status"] == "not_connected"
    keel.approvals["keel_agent"] = {"address": OTHER, "valid_until": None}
    left = run(keel, "status")
    assert left["status"] == "not_connected" and "remove" in left["note"]
    keel.approvals["connection"] = {"account_id": "acct_1", "status": "authorized"}
    keel.approvals["keel_agent"] = None
    broken = run(keel, "status")
    assert broken["status"] == "broken" and "no longer holds Keel's builder fee" in broken["note"]
    assert "next_action" not in broken  # renewing would not bring the fee back
    keel.approvals["builder_fee"]["approved"] = True
    broken = run(keel, "status")
    assert broken["status"] == "broken" and "no longer holds Keel's agent" in broken["note"]
    configured(Wallet())
    assert run(keel, broken["next_action"]["args"]["step"])["status"] == "connected"


# ── an approval that expired ──


def expired(keel: Keel, status: str = "expired") -> None:
    keel.approvals["connection"] = {"account_id": "acct_1", "status": status}
    keel.approvals["builder_fee"]["approved"] = True


def test_an_expired_account_is_named_and_renewed_with_one_signature(keel, configured):
    wallet = configured(Wallet())
    expired(keel)
    ready, status = run(keel), run(keel, "status")
    assert status["status"] == "expired" and ready["ready"] is True
    assert len(ready["would_approve"]) == 1  # the builder fee does not expire
    for answer in (ready, status):
        assert answer["next_action"]["args"]["step"] == "reauthorize"
        assert "start trading again" in answer["next_action"]["reason"]
    assert keel.writes == [] and wallet.signed == []

    done = run(keel, "reauthorize")
    assert done["status"] == "connected" and done["still_paused"] == []
    assert keel.paths == ["/v1/accounts/acct_1/reauthorize", "/v1/accounts/acct_1/authorize"]
    assert wallet.signed == [keel.agent_payload]
    assert keel.writes[-1][1] == {"approve_agent_signature": SIGNATURE}
    assert SIGNATURE not in json.dumps(done)
    assert run(keel, "reauthorize")["approved"] == [] and len(wallet.signed) == 1


def test_sign_leaves_an_expired_account_to_reauthorize(keel, configured):
    """`sign` would make a second connection; and renewing restarts strategies, which `sign` never said."""
    wallet = configured(Wallet())
    expired(keel)
    err = refused(keel, "sign")
    assert err.error_code == "account_approval_expired" and "reauthorize" in err.suggestion
    assert keel.writes == [] and wallet.signed == []


def test_a_strategy_left_paused_is_named_with_its_reason(keel, configured):
    configured(Wallet())
    expired(keel, "expiring_soon")
    keel.still_paused = [
        {"deployment_id": "dep_1", "code": "live_limit_exceeded", "detail": "Over the limit."},
        {"deployment_id": "dep_2", "code": "resume_not_permitted", "detail": "Not permitted."},
    ]
    done = run(keel, "reauthorize")
    first, second = done["still_paused"]
    assert (first["deployment_id"], first["reason"]) == ("dep_1", "Over the limit.")
    assert "keel live limits set" in first["next_step"] and "next_step" not in second
    assert "2 of the strategies" in done["note"]


@pytest.mark.parametrize(
    "change",
    [
        _usd_send,
        _with(agentAddress=OTHER),
        _with(amount="120"),
        _with(hyperliquidChain="Testnet"),
        lambda p: _builders().build_approve_builder_fee_payload(BUILDER, "0.05%", 2),
    ],
)
def test_renewing_signs_nothing_but_the_agent_approval(keel, configured, monkeypatch, change):
    wallet = configured(Wallet())
    expired(keel)
    keel.agent_payload = change(keel.agent_payload)
    assert refused(keel, "reauthorize").error_code == "approval_not_recognized"
    assert wallet.signed == [] and "/v1/accounts/acct_1/authorize" not in keel.paths
    monkeypatch.setattr(tool_module, "_checked", lambda payload, *_: payload)
    run(keel, "reauthorize")
    assert wallet.signed == [keel.agent_payload]  # without the check it is signed


@pytest.mark.parametrize(
    ("case", "code"),
    [
        ("stranger", "signer_not_main_wallet"),
        ("not_connected", "nothing_to_reauthorize"),
        ("pending", "nothing_to_reauthorize"),
        ("no_fee", "builder_fee_not_approved"),
    ],
)
def test_renewing_is_refused_before_a_key_is_made(keel, configured, case, code):
    wallet = configured(Wallet(OTHER if case == "stranger" else MAIN))
    expired(keel, "pending_authorization" if case == "pending" else "expired")
    if case == "not_connected":
        keel.approvals["connection"] = None
    if case == "no_fee":
        keel.approvals["builder_fee"]["approved"] = False
    assert refused(keel, "reauthorize").error_code == code
    assert keel.writes == [] and wallet.signed == []


def test_renewing_over_another_connections_agent_needs_the_owners_word(keel, configured):
    wallet = configured(Wallet())
    expired(keel)
    keel.displacement = {"live_strategy_affected": True, "strategy_name": "Carry"}
    assert refused(keel, "reauthorize").error_code == "would_displace_agent"
    assert wallet.signed == [] and "/v1/accounts/acct_1/authorize" not in keel.paths
    assert "Carry" in run(keel, "reauthorize", replace_existing=True)["replaced"]


# ── where it runs ──


def test_never_on_a_hosted_server(keel, configured, monkeypatch):
    configured(Wallet())
    assert tool_module.ACCOUNTS_CONNECT.local_only is True
    monkeypatch.setenv("KEEL_EXECUTION_MODE", "hosted")
    assert refused(keel, "sign").error_code == "not_available_here"
    assert keel.writes == []


@pytest.mark.parametrize("address", ["", "0x12", "acct_1", MAIN + "0"])
def test_an_address_that_is_not_one_is_refused(keel, configured, address):
    configured(Wallet())
    assert refused(keel, account_address=address).error_code == "invalid_account_address"
