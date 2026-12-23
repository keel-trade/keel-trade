"""`keel_accounts_connect`: connect a Hyperliquid account with the caller's own wallet.

Agentic-finance spec 08. Two approvals connect an account: Keel's trading agent
and Keel's builder fee. Both are typed data the account's main wallet signs.

* ``readiness`` reads the venue and the configured wallet and changes nothing.
* ``sign`` asks keel-api for the two approvals, checks each one is exactly that
  and nothing else, signs them in this process, and sends them back. The answer
  names what was approved; a signature or key never leaves this module.
* ``reauthorize`` renews the agent approval of an account Keel already has, once it expired or is about to. It signs
  that one approval. Strategies the expiry paused start again where the owner's live limit allows; the answer lists
  the ones that did not and why.
* ``status`` reads what the venue holds against what Keel holds, and says how to
  finish or undo a half-made connection.

Never on a hosted server: it needs the caller's own wallet. Keel never
deposits, bridges or changes an account's mode.
"""

from __future__ import annotations

import re
from typing import Any

from keel.api_path import seg
from keel.errors import KeelError
from keel.signer import Signer, load_signer, mask_address, signer_capabilities

from . import register
from ._base import OutcomeResult, OutcomeTool, ToolContext


_STEPS = ("readiness", "sign", "reauthorize", "status")
_ADDRESS = re.compile(r"0x[0-9a-fA-F]{40}")
_CONNECTED = frozenset({"authorized", "expiring_soon"})
_PENDING = "pending_authorization"
_EXPIRED = "expired"
#: The states keel-api renews an approval from.
_RENEWABLE = _CONNECTED | {_EXPIRED}
#: What renewing does beyond the approval, said before it is signed.
_RENEWAL_EFFECT = (
    "Live strategies that were paused because the approval expired start trading again, where the owner's live limit "
    "allows it."
)
_REVOKE = (
    "To undo it: disconnect the account in Keel (`DELETE /v1/accounts/{account_id}`, or the accounts page), which "
    "destroys Keel's key, and remove the \"Keel Trading\" API wallet on Hyperliquid's API page."
)

#: The Hyperliquid approval domain and the exact fields of each approval. A payload that is anything else, a
#: transfer above all, is never signed.
_DOMAIN = {
    "name": "HyperliquidSignTransaction",
    "version": "1",
    "chainId": 42161,
    "verifyingContract": "0x0000000000000000000000000000000000000000",
}
_STRING, _HL_ADDRESS, _UINT64 = "string", "address", "uint64"
_FIELDS = {
    "ApproveAgent": [
        ("hyperliquidChain", _STRING),
        ("agentAddress", _HL_ADDRESS),
        ("agentName", _STRING),
        ("nonce", _UINT64),
    ],
    "ApproveBuilderFee": [
        ("hyperliquidChain", _STRING),
        ("maxFeeRate", _STRING),
        ("builder", _HL_ADDRESS),
        ("nonce", _UINT64),
    ],
}


def _signer() -> Signer:
    """The configured wallet, refused before anything about funds when it cannot sign an approval."""
    signer = load_signer()
    if signer is None or not signer_capabilities(signer)["sign_typed_data"]:
        raise KeelError(
            "No wallet that can sign Hyperliquid's approvals is configured here."
            if signer is None
            else "The configured wallet cannot sign typed data, so it cannot approve a Hyperliquid connection.",
            error_code="provider_unsupported",
            exit_code=4,
            suggestion=(
                "Configure the account's main wallet, one that signs EIP-712 typed data (`KEEL_WALLET_KEY_FILE`, "
                "or `keel.signer.use_signer` for a wallet your host holds). A person can connect the account in the "
                "Keel web app instead."
            ),
        )
    return signer


def _checked(payload: Any, kind: str, expected: dict[str, str]) -> dict:
    """``payload``, only when it is the Hyperliquid approval ``kind`` with the ``expected`` values."""
    name = f"HyperliquidTransaction:{kind}"
    fields = [{"name": n, "type": t} for n, t in _FIELDS[kind]]
    message = payload.get("message") if isinstance(payload, dict) else None
    ok = (
        isinstance(message, dict)
        and payload.get("domain") == _DOMAIN
        and payload.get("primaryType") == name
        and payload.get("types") == {name: fields}
        and set(message) == {n for n, _ in _FIELDS[kind]}
        and all(str(message[k]).lower() == v.lower() for k, v in expected.items())
        and (kind != "ApproveAgent" or str(message["agentName"]).startswith("Keel Trading"))
    )
    if not ok:
        raise KeelError(
            "Keel sent something other than the approval it described, so nothing was signed.",
            error_code="approval_not_recognized",
            exit_code=6,
            suggestion="Update keel-trade and try again; if it repeats, report it with `keel feedback`.",
        )
    return payload


def _fee_words(fee: dict) -> str:
    return (
        f"Keel's builder fee, at most {fee['max_bps']:g} basis points ({fee['max_percent']}) of each fill, "
        f"${fee['max_bps']:g} on $10,000 traded"
    )


def _is_main(signer: Signer, address: str) -> None:
    """Refuse a wallet that is not the account's own, before anything is asked of keel-api."""
    if signer.address.lower() != address.lower():
        raise KeelError(
            f"The configured wallet {mask_address(signer.address)} is not this account's main wallet, so nothing was "
            "signed.",
            error_code="signer_not_main_wallet",
            exit_code=6,
            suggestion="Configure the account's main wallet: Hyperliquid takes both approvals only from it.",
        )


def _step(address: str, step: str, reason: str, **args: Any) -> dict:
    return {
        "tool": "keel_accounts_connect",
        "args": {"account_address": address, "step": step, **args},
        "reason": reason,
    }


def _renew_step(address: str) -> dict:
    return _step(
        address,
        "reauthorize",
        f"Renews the agent approval, once the wallet's owner agrees. {_RENEWAL_EFFECT}",
    )


def _refuse_displacement(displaced: str | None, replace_existing: bool) -> None:
    if displaced and not replace_existing:
        raise KeelError(
            f"{displaced} Nothing was signed.",
            error_code="would_displace_agent",
            exit_code=6,
            suggestion="If the wallet's owner wants that, repeat the call with `replace_existing=true`.",
        )


def _read(client: Any, address: str) -> dict:
    return client.get("/v1/accounts/check-deposit", wallet_address=address, include_approvals=True)


def _displaces(approvals: dict) -> str | None:
    """What a new approval would end, or None when the wallet holds no Keel agent."""
    if approvals["keel_agent"] is None and approvals["displaces"] is None:
        return None
    return _displacement_words(approvals["displaces"] or {})


def _displacement_words(named: dict) -> str:
    if named.get("live_strategy_affected"):
        which = named.get("strategy_name")
        return f"The Keel agent this wallet has now runs a live strategy{f' ({which})' if which else ''}; it would stop trading."
    return "This wallet already has a Keel agent on Hyperliquid; a new approval replaces it and that connection stops working."


def _readiness(client: Any, address: str) -> dict[str, Any]:
    signer = _signer()
    check = _read(client, address)
    approvals = check["approvals"]
    main = signer.address.lower() == address.lower()
    connection = approvals["connection"]
    connected = connection is not None and connection["status"] in _CONNECTED
    expired = connection is not None and connection["status"] == _EXPIRED
    displaced = None if connection is not None else _displaces(approvals)
    blocked: list[str] = []
    if not main:
        blocked.append(
            f"The configured wallet {mask_address(signer.address)} is not this account's main wallet. Hyperliquid "
            "takes the builder-fee approval, and the agent approval, only from the main wallet: configure that one."
        )
    if check["verdict"] == "unseen":
        blocked.append(
            "Hyperliquid has never seen this wallet: it needs a first deposit there, made by you. Keel never moves "
            "funds."
        )
    elif check["verdict"] == "mode_unsupported":
        blocked.append(
            f"The account is in {check['account_mode']} mode, which Keel cannot trade. Change it on Hyperliquid; Keel "
            "does not change it."
        )
    ready = not blocked and not connected
    return {
        "ready": ready,
        "connected": connected,
        "blocked_by": blocked,
        "venue": {
            "seen": check["venue_seen"],
            "account_mode": check["account_mode"],
            "collateral_usd": check["account_value_usd"],
        },
        "wallet": {
            "address": mask_address(signer.address),
            "is_main_wallet": main,
            "can_sign_approvals": True,
        },
        "existing": {
            "connection": connection,
            "keel_agent": approvals["keel_agent"],
            "other_agents": approvals["other_agents"],
            "builder_fee_approved_bps": approvals["builder_fee"]["approved_bps"],
        },
        "would_approve": [
            "A Keel trading agent that can place and cancel orders on this account, and cannot withdraw.",
            *([] if expired else [f"{_fee_words(approvals['builder_fee'])}."]),
        ],
        "would_displace": displaced,
        **(
            {
                "next_action": _renew_step(address)
                if expired
                else _step(
                    address,
                    "sign",
                    "Signs the two approvals above, once the wallet's owner agrees to them.",
                    **({"replace_existing": True} if displaced else {}),
                )
            }
            if ready
            else {}
        ),
    }


def _sign(client: Any, address: str, *, replace_existing: bool) -> dict[str, Any]:
    signer = _signer()
    _is_main(signer, address)
    approvals = _read(client, address)["approvals"]
    connection = approvals["connection"]
    if connection is not None and connection["status"] == _EXPIRED:
        raise KeelError(
            "This account is already in Keel and its approval expired. Nothing was signed.",
            error_code="account_approval_expired",
            exit_code=6,
            suggestion=f"Renew it with `step=reauthorize`. {_RENEWAL_EFFECT}",
        )
    if connection is not None and connection["status"] in _CONNECTED:
        return {
            "status": "connected",
            "account_id": connection["account_id"],
            "approved": [],
            "note": "This account is already connected. Nothing was signed.",
        }
    pending = connection is not None and connection["status"] == _PENDING
    displaced = _displaces(approvals)
    if not pending:
        _refuse_displacement(displaced, replace_existing)  # before keel-api makes a key for it
        issued = client.post("/v1/accounts", json={"wallet_address": address})
    else:
        issued = client.post(f"/v1/accounts/{seg(connection['account_id'])}/resume")
    account_id = issued["account_id"]
    path = f"/v1/accounts/{seg(account_id)}"
    fee = approvals["builder_fee"]
    builder = {
        "hyperliquidChain": "Mainnet",
        "builder": fee["builder_address"],
        "maxFeeRate": fee["max_percent"],
    }

    def sign_builder(payload: Any) -> str:
        return signer.sign_typed_data(_checked(payload, "ApproveBuilderFee", builder))

    if issued.get("agent_key_pending"):
        _refuse_displacement(displaced, replace_existing)
        issued = client.post(
            f"{path}/agent-key",
            json={
                "approve_builder_fee_signature": sign_builder(issued["eip712_approve_builder_fee"])
            },
        )
    agent = issued["agent_address"]
    held = approvals["keel_agent"]
    if held is not None and held["address"].lower() != agent.lower():
        _refuse_displacement(displaced, replace_existing)
    agent_payload = _checked(
        issued["eip712_approve_agent"],
        "ApproveAgent",
        {"hyperliquidChain": "Mainnet", "agentAddress": agent},
    )
    done = client.post(
        f"{path}/authorize",
        json={
            "approve_agent_signature": signer.sign_typed_data(agent_payload),
            "approve_builder_fee_signature": sign_builder(issued["eip712_approve_builder_fee"]),
        },
    )
    return {
        "status": "connected",
        "account_id": account_id,
        "approved": [
            f"Keel's trading agent {agent}, until {done['expires_at']}.",
            f"{_fee_words(fee)}.",
        ],
        **({"replaced": displaced} if displaced and not pending else {}),
        "note": _REVOKE.format(account_id=account_id),
        "next_action": {
            "tool": "keel_live_deploy",
            "args": {"account_id": account_id},
            "reason": "Preview a saved strategy (`strategy_id`) on this account; a preview starts nothing.",
        },
    }


def _reauthorize(client: Any, address: str, *, replace_existing: bool) -> dict[str, Any]:
    """Renew the agent approval of an account Keel has. The builder fee does not expire, so it is not signed again."""
    from .live_control import OWNER_STEPS

    signer = _signer()
    _is_main(signer, address)
    approvals = _read(client, address)["approvals"]
    connection = approvals["connection"]
    if connection is None or connection["status"] not in _RENEWABLE:
        raise KeelError(
            "This account has no approval to renew, so nothing was signed.",
            error_code="nothing_to_reauthorize",
            exit_code=6,
            suggestion="`step=readiness` says what connecting it takes; `step=sign` connects it or finishes connecting.",
        )
    account_id = connection["account_id"]
    if connection["status"] == "authorized" and approvals["keel_agent"] is not None:
        return {
            "status": "connected",
            "account_id": account_id,
            "approved": [],
            "note": "This account's approval is not close to expiring. Nothing was signed.",
        }
    if not approvals["builder_fee"]["approved"]:
        raise KeelError(
            "Hyperliquid no longer holds Keel's builder fee for this account, and renewing does not restore it. "
            "Nothing was signed.",
            error_code="builder_fee_not_approved",
            exit_code=6,
            suggestion=(
                f"Disconnect the account in Keel (`DELETE /v1/accounts/{account_id}`, or the accounts page), then "
                "connect it again with `step=sign`."
            ),
        )
    path = f"/v1/accounts/{seg(account_id)}"
    issued = client.post(f"{path}/reauthorize")
    warning = issued.get("displacement_warning")
    displaced = None if warning is None else _displacement_words(warning)
    _refuse_displacement(displaced, replace_existing)
    agent = issued["new_agent_address"]
    payload = _checked(
        issued["eip712_approve_agent"],
        "ApproveAgent",
        {"hyperliquidChain": "Mainnet", "agentAddress": agent},
    )
    done = client.post(
        f"{path}/authorize", json={"approve_agent_signature": signer.sign_typed_data(payload)}
    )
    paused = [
        {
            "deployment_id": one["deployment_id"],
            "code": one["code"],
            "reason": one["detail"],
            **({"next_step": OWNER_STEPS[one["code"]]} if one["code"] in OWNER_STEPS else {}),
        }
        for one in done.get("still_paused") or []
    ]
    return {
        "status": "connected",
        "account_id": account_id,
        "approved": [f"Keel's trading agent {agent}, until {done['expires_at']}."],
        **({"replaced": displaced} if displaced else {}),
        "still_paused": paused,
        "note": (
            f"The approval is renewed. {len(paused)} of the strategies it had paused did not start again: "
            "`still_paused` says why."
            if paused
            else f"The approval is renewed. {_RENEWAL_EFFECT}"
        ),
        "next_action": {
            "tool": "keel_live_monitor",
            "args": {"deployment_id": "all"},
            "reason": "Shows which live strategies run now.",
        },
    }


def _status(client: Any, address: str) -> dict[str, Any]:
    approvals = _read(client, address)["approvals"]
    connection, agent = approvals["connection"], approvals["keel_agent"]
    fee = approvals["builder_fee"]
    base = {
        "account_id": None if connection is None else connection["account_id"],
        "keel_status": None if connection is None else connection["status"],
        "agent_on_hyperliquid": agent,
        "builder_fee_approved": fee["approved"],
    }
    if connection is not None and connection["status"] in _CONNECTED:
        if agent is not None and fee["approved"]:
            return {
                **base,
                "status": "connected",
                "note": _REVOKE.format(account_id=connection["account_id"]),
                **(
                    {"next_action": _renew_step(address)}
                    if connection["status"] == "expiring_soon"
                    else {}
                ),
            }
        if fee["approved"]:
            return {
                **base,
                "status": "broken",
                "note": (
                    "Keel has this account as connected, but Hyperliquid no longer holds Keel's agent, so its orders "
                    f"will fail. Approve it again. {_REVOKE.format(account_id=connection['account_id'])}"
                ),
                "next_action": _renew_step(address),
            }
        return {
            **base,
            "status": "broken",
            "note": (
                "Keel has this account as connected, but Hyperliquid no longer holds Keel's builder fee, so its "
                f"orders will fail. Disconnect it and connect again. {_REVOKE.format(account_id=connection['account_id'])}"
            ),
        }
    if connection is not None and connection["status"] == _EXPIRED:
        return {
            **base,
            "status": "expired",
            "note": (
                "Keel's approval to trade this account expired, so its live strategies are paused. "
                f"{_REVOKE.format(account_id=connection['account_id'])}"
            ),
            "next_action": _renew_step(address),
        }
    held = [
        words
        for words, there in (
            ("a Keel trading agent", agent),
            ("Keel's builder fee", fee["approved"]),
        )
        if there
    ]
    if connection is not None and connection["status"] == _PENDING:
        so_far = (
            f"Hyperliquid already holds {' and '.join(held)}" if held else "Nothing is approved yet"
        )
        return {
            **base,
            "status": "partial",
            "note": f"The connection is not finished. {so_far}. {_REVOKE.format(account_id=connection['account_id'])}",
            "next_action": _step(
                address, "sign", "Finishes it: only what is still missing is submitted."
            ),
        }
    return {
        **base,
        "status": "not_connected",
        "note": (
            f"This workspace has no connection to the account. Hyperliquid holds {' and '.join(held)} from another or "
            'an earlier one; remove the "Keel Trading" API wallet on Hyperliquid\'s API page to end it.'
            if held
            else "This account is not connected to Keel, and Hyperliquid holds no Keel approval for it."
        ),
    }


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    from keel.hosting import is_hosted

    if is_hosted():
        raise KeelError(
            "Accounts are connected in the Keel web app from this connection.",
            error_code="not_available_here",
            exit_code=2,
        )
    address = (args.get("account_address") or "").strip()
    step = args.get("step") or "readiness"
    if not _ADDRESS.fullmatch(address):
        raise KeelError(
            "`account_address` is not a Hyperliquid account address.",
            error_code="invalid_account_address",
            exit_code=2,
            suggestion="Pass the account's main wallet address: 0x and 40 hex characters.",
        )
    if step not in _STEPS:
        raise KeelError(
            f"Unknown step {step!r}.",
            error_code="invalid_step",
            exit_code=2,
            suggestion=f"Use one of: {', '.join(_STEPS)}.",
        )
    client = ctx.get_client()
    if step == "sign":
        answer = _sign(client, address, replace_existing=args.get("replace_existing") is True)
    elif step == "reauthorize":
        answer = _reauthorize(
            client, address, replace_existing=args.get("replace_existing") is True
        )
    elif step == "status":
        answer = _status(client, address)
    else:
        answer = _readiness(client, address)
    return OutcomeResult(
        run_id=None,
        hero_url=None,
        share_url=None,
        extra={"step": step, "account_address": address, **answer},
    )


ACCOUNTS_CONNECT = register(
    OutcomeTool(
        name="keel_accounts_connect",
        required_action="account.create",
        cli_path=("accounts", "connect"),
        toolset="live-write",
        local_only=True,  # it signs with the caller's own wallet, which no hosted server holds
        # grounded-in: agentic-finance/specs/08-operation.md (Live, connecting an account) + this module's docstring.
        description=(
            "Connect a Hyperliquid account to Keel with the account's own wallet, so a strategy can trade it. "
            "`step=readiness` (default) reads and changes nothing: whether Hyperliquid knows the account, its mode and "
            "collateral, whether the configured wallet can sign, what would be approved (a trading agent that cannot "
            "withdraw, and Keel's builder fee), and any connection a new approval would replace. "
            "`step=sign` signs those two approvals with the configured wallet and connects the account; it is for "
            "after the wallet's owner has agreed to what readiness listed. "
            "`step=reauthorize` renews the agent approval of an account whose approval expired or soon will. Live "
            "strategies the expiry paused start again where the owner's live limit allows, and `still_paused` lists "
            "the others and why. "
            "`step=status` compares Hyperliquid with Keel and says how to finish or undo a half-made connection. "
            "It never deposits, bridges, withdraws or changes the account's mode, and never shows a key or signature. "
            "`keel_accounts_list` lists accounts already connected."
        ),
        input_schema={
            "type": "object",
            "required": ["account_address"],
            "properties": {
                "account_address": {
                    "type": "string",
                    "x-cli-positional": True,
                    "description": "The Hyperliquid account's main wallet address (0x…).",
                },
                "step": {
                    "type": "string",
                    "enum": list(_STEPS),
                    "default": "readiness",
                    "description": (
                        "readiness: read only. sign: approve and connect. reauthorize: renew an expired approval, "
                        "which also resumes the strategies it paused. status: what is connected, partly connected, "
                        "expired or left over."
                    ),
                },
                "replace_existing": {
                    "type": "boolean",
                    "description": (
                        "With `step=sign` or `step=reauthorize`: go on although the approval replaces a Keel agent "
                        "the wallet already has for another connection. Without it that is refused."
                    ),
                },
            },
        },
        annotations={
            "title": "Connect Hyperliquid Account",
            "readOnlyHint": False,
            "destructiveHint": True,
            "idempotentHint": False,
            "openWorldHint": True,
        },
        handler=_handler,
    )
)
