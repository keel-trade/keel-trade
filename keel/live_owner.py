"""What only an account's owner may do before an agent trades live: set the limit and accept the terms.

keel-api refuses both to an API key or a CLI login (``owner_credential_required``), so these work for a signed-in
wallet (``KEEL_OWNER=wallet``) and nothing else that this SDK holds. A person does them in the Keel web app.

Neither is a tool: an agent that trades under a limit is not offered the call that raises it.

Quick Start:
    >>> from datetime import datetime, timedelta, timezone
    >>> from keel.client import KeelClient
    >>> from keel.live_owner import accept_terms, current_terms, set_live_limit
    >>> client = KeelClient()
    >>> ends = datetime.now(timezone.utc) + timedelta(days=30)
    >>> set_live_limit(client, max_notional_usd="500", expires_at=ends)
    >>> terms = current_terms(client)              # read terms["documents"] first
    >>> accept_terms(client, terms_version=terms["terms_version"])
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import TYPE_CHECKING, Any

from keel.errors import KeelError


if TYPE_CHECKING:
    from keel.client import KeelClient
    from keel.signer import Signer

__all__ = ["accept_terms", "current_terms", "live_limits", "set_live_limit"]

LIVE_ACTIONS = ("deploy", "update", "resume", "trigger")


def live_limits(client: KeelClient) -> Any:
    """The live trading limits that bind this caller."""
    return client.get("/v1/live/limits")


def set_live_limit(
    client: KeelClient,
    *,
    max_notional_usd: str | int,
    expires_at: datetime,
    permitted_actions: Iterable[str] = LIVE_ACTIONS,
    credential_id: str | None = None,
) -> Any:
    """Set the most that may run live, for the whole organization or for one of its keys."""
    if expires_at.tzinfo is None:
        raise ValueError("expires_at needs a time zone")
    body: dict[str, Any] = {
        "scope": "org" if credential_id is None else "credential",
        "max_notional_usd": str(max_notional_usd),
        "permitted_actions": list(permitted_actions),
        "expires_at": expires_at.isoformat(),
    }
    if credential_id is not None:
        body["credential_id"] = credential_id
    return client.put("/v1/live/limits", json=body)


def current_terms(client: KeelClient) -> dict[str, Any]:
    """The terms going live needs: their text, version and whether the owner accepted them."""
    return client.get("/v1/terms/current")


def accept_terms(
    client: KeelClient, *, terms_version: str, signer: Signer | None = None
) -> dict[str, Any]:
    """Accept exactly ``terms_version`` with the wallet's signature. ``signer`` defaults to the configured wallet.

    The message signed names that version, this wallet and the Keel server ``client`` calls; one that does not is
    refused unsigned."""
    if signer is None:
        from keel.signer import load_signer

        signer = load_signer()
    if signer is None:
        raise KeelError(
            "Accepting Keel's terms from here takes a configured wallet.",
            error_code="wallet_signer_unavailable",
            exit_code=4,
            suggestion="Configure the owner's wallet, or accept the terms in the Keel web app.",
        )
    challenge = client.post("/v1/terms/challenge")
    message = challenge.get("message")
    if (
        challenge.get("terms_version") != terms_version
        or not isinstance(message, str)
        or terms_version not in message
    ):
        raise KeelError(
            "Keel's current terms are not the version you read, so nothing was signed.",
            error_code="terms_version_not_current",
            exit_code=6,
            suggestion="Read the current terms (`keel.live_owner.current_terms`) and accept that version.",
        )
    from keel.wallet_session import check_message

    nonce = next((line[7:] for line in message.split("\n") if line.startswith("Nonce: ")), "")
    check_message(message, signer=signer, api_url=client.api_url, nonce=nonce)
    return client.post(
        "/v1/terms/accept",
        json={
            "terms_version": terms_version,
            "message": message,
            "signature": signer.sign_message(message),
        },
    )
