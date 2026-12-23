"""`keel_accounts_list` — enumerate (or detail) Hyperliquid accounts.

Replaces three legacy CLI/MCP commands: `accounts list`, `accounts show`,
and `accounts check-deposit`. The collapsed surface picks the right
endpoint based on whether `account_id` was supplied.

Per spec §4 row 11 + §4 auxiliary table:

- Read-only, idempotent.
- Returns the authenticated `app.usekeel.io/accounts` URL as `hero_url`
  so the user can click straight into the wallet management page.
- `share_url` is always `None` — sharing accounts is intentionally
  unsupported (privacy / security).
- Do NOT use to connect a new account — `keel_accounts_connect` does that with
  the account's own wallet, and a person can do it in the web app.
"""

from __future__ import annotations

from typing import Any

from keel.api_path import seg
from keel.errors import KeelError

from . import register
from ._base import OutcomeResult, OutcomeTool, ToolContext


#: The refusal reason keel-api gives a credential made without the account scope (every default API key:
#: ``platform_auth.actions.DEFAULT_API_KEY_SCOPES`` has no ``account.read``).
_NO_ACCOUNT_SCOPE = "credential:scope_denied:account.read"


def _unreadable(err: KeelError, ctx: ToolContext) -> OutcomeResult | None:
    """Q-9725 (level 1): a key with no account scope reads no accounts, which is a fact about the key, not a failed
    call. With level 1 on the answer says so, names where the accounts are seen (the app's accounts page) and where
    paper books are read, and carries no ``accounts`` list (an empty one would read as "no accounts"). Off: today's
    refusal. Anything else: None, and the refusal stands."""
    from ._toolsets import level1_on

    if not level1_on() or _NO_ACCOUNT_SCOPE not in (getattr(err, "server_reasons", None) or []):
        return None
    return OutcomeResult(
        run_id=None,
        hero_url=f"{ctx.app_url}/accounts",
        share_url=None,
        extra={
            "accounts_readable": False,
            "note": (
                "This key cannot read accounts: it was made without the account scope (account.read), as API keys "
                "are by default. The Hyperliquid accounts are listed on the accounts page (hero_url). Paper books "
                "are read with keel_live_monitor."
            ),
            "next_call": {
                "tool": "keel_live_monitor",
                "args": {},
                "reason": "Paper books and their records.",
            },
        },
    )


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    account_id: str | None = args.get("account_id")
    client = ctx.get_client()

    # Detail mode — one account.
    if account_id:
        try:
            account = client.get(f"/v1/accounts/{seg(account_id)}")
        except KeelError as err:
            unreadable = _unreadable(err, ctx)
            if unreadable is None:
                raise
            return unreadable
        except Exception as e:  # noqa: BLE001
            raise KeelError(
                f"Failed to fetch account {account_id}: {e}",
                suggestion=(
                    "Verify the account_id with `keel_accounts_list` "
                    "(no argument) to see all available accounts."
                ),
            )
        return OutcomeResult(
            run_id=None,
            # F-A1: the app has no per-account page (`/accounts/{id}` was a 404); the accounts page lists it.
            hero_url=f"{ctx.app_url}/accounts",
            share_url=None,
            extra={"account": account},
        )

    # List mode — the org's exchange accounts. The paper account is never a
    # user-facing object (paper-trading-v2 PT2-3), so the list asks for `real`
    # by name (S06 §3.5.1, PT2-16): the route reads an absent class as `real`
    # too (PT2-28), so the rows are today's; the client says what it means.
    # No public text, so not held behind PAPER_SDK_RELEASED.
    params: dict[str, Any] = {"capital_class": "real"}
    limit = args.get("limit")
    if limit is not None:
        params["limit"] = limit
    cursor = args.get("cursor")
    if cursor:
        params["cursor"] = cursor

    try:
        result = client.get("/v1/accounts", **params)
    except KeelError as err:
        unreadable = _unreadable(err, ctx)
        if unreadable is None:
            raise
        return unreadable
    except Exception as e:  # noqa: BLE001
        raise KeelError(
            f"Failed to list accounts: {e}",
            suggestion="Run `keel_connection_check` to check auth / API reachability.",
        )

    # API canonical shape is {data: [...], pagination: {cursor, has_more}}
    # — same PaginatedResponse used by every list endpoint.
    from ._pagination import extract_paginated

    items, next_cursor = extract_paginated(result)
    extra: dict[str, Any] = {"accounts": items}
    if next_cursor:
        extra["next_cursor"] = next_cursor

    return OutcomeResult(
        run_id=None,
        hero_url=f"{ctx.app_url}/accounts",
        share_url=None,
        extra=extra,
    )


#: Q-9642 (level 1, the CLI and the local server): the default local server does not list the live tools, so the
#: level 1 copy names where live deployments are made instead of `keel_live_deploy`. Everything else is today's.
_LEVEL1_DESCRIPTION = (
    "List your Hyperliquid accounts (id, label, wallet_address, "
    "status, account_mode, agent_address, expires_at, attached "
    "strategy/deployment) — read-only enumeration to find the account "
    "you need. Pass an `account_id` to fetch detail for a single "
    "account; omit it to list them all. "
    "When present, pm reports independent reporting NAV, eligible capital, "
    "and order-specific capacity availability. Preserve null as unknown "
    "and decimal strings exactly; these values do not authorize trading. "
    "It does not connect a new account: a person does that in the Keel web app, and the opt-in live "
    "tools do it with the account's own wallet. "
    "It does not deploy to a live account: live deployments are started and changed in the Keel web app or by the opt-in live tools."
)

ACCOUNTS_LIST = register(
    OutcomeTool(
        name="keel_accounts_list",
        level1_description=_LEVEL1_DESCRIPTION,
        required_action="account.read",
        cli_path=("accounts", "list"),
        toolset="read-only",
        # grounded-in: accounts.py module docstring (spec §4 row 11 —
        # read-only enumeration; connecting an account is `keel_accounts_connect`
        # or the web app) + _handler (list vs single-account detail on
        # `account_id`).
        description=(
            "List your Hyperliquid accounts (id, label, wallet_address, "
            "status, account_mode, agent_address, expires_at, attached "
            "strategy/deployment) — read-only enumeration to find the account "
            "you need. Pass an `account_id` to fetch detail for a single "
            "account; omit it to list them all. "
            "When present, pm reports independent reporting NAV, eligible capital, "
            "and order-specific capacity availability. Preserve null as unknown "
            "and decimal strings exactly; these values do not authorize trading. "
            "Do NOT use to connect a new account — `keel_accounts_connect` does that with the "
            "account's own wallet, or a person does it in the Keel web app. "
            "Do NOT use to deploy to a live account — call "
            "`keel_live_deploy` with the chosen account_id."
        ),
        input_schema={
            "type": "object",
            "required": [],
            "properties": {
                "account_id": {
                    "type": "string",
                    "x-cli-positional": True,
                    "description": (
                        "Optional account id. When set, returns the "
                        "single account's detail; otherwise lists all."
                    ),
                },
                "limit": {
                    "type": "integer",
                    "default": 20,
                    "description": "Max results when listing (default 20).",
                },
                "cursor": {
                    "type": "string",
                    "description": ("Pagination cursor returned by a previous list call."),
                },
            },
        },
        annotations={
            "title": "List Hyperliquid Accounts",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        handler=_handler,
    )
)
