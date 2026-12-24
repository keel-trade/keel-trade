"""Authentication helpers — login, logout, identity.

Login paths:

* ``store_api_key`` — long-lived PAT pasted by the user (`keel auth login
  --key <token>`). Backwards-compatible with v0.3.x.
* ``browser_login`` — interactive OAuth 2.1 + PKCE loopback flow (the
  default on `keel auth login`).
* ``pair_login`` — a short code approved on another device (RFC 8628), for a
  machine with no browser.
* ``wallet_login`` — a wallet signature; its session is stored beside the
  account's login, never over it.

The account paths end at ``GET /v1/me`` to confirm the credential works before
returning identity to the caller.
"""

from __future__ import annotations

from keel.client import KeelClient
from keel.config import (
    KeelConfig,
    credential_source_label,
    load_config,
    load_file_config,
    save_config,
    stored_login_api_url,
)


def _default_client_name() -> str:
    """Return ``Keel CLI/<version>``. Falls back if metadata is missing."""
    try:
        from importlib.metadata import version

        return f"Keel CLI/{version('keel-trade')}"
    except Exception:  # noqa: BLE001
        return "Keel CLI"


def validate_api_key(api_key: str, api_url: str | None = None) -> dict:
    """Validate an API key by calling GET /v1/me. Returns principal info."""
    config = KeelConfig(api_key=api_key)
    if api_url:
        config.api_url = api_url
    client = KeelClient(config=config)
    try:
        return client.get("/v1/me")
    finally:
        client.close()


def store_api_key(api_key: str, api_url: str | None = None) -> dict:
    """Validate and store an API key. Returns principal info.

    If the previous credentials were an anonymous grant (spec 05 R3/R4),
    the anonymous workspace is auto-claimed into the key's account —
    same behavior as the browser login path.
    """
    # Q-2579: a login writes the STORED login — read and write the file,
    # never the env view (KEEL_API_KEY / KEEL_API_URL belong to the process).
    prior_config = load_file_config()
    resolved_url = api_url or stored_login_api_url()
    info = validate_api_key(api_key, resolved_url)
    config = load_file_config()
    config.api_key = api_key
    # A PAT has no refresh capability — leaving a stale (anon/OAuth)
    # refresh token behind would trigger proactive-refresh 401s that
    # clear_oauth_tokens() the PAT away.
    config.refresh_token = None
    config.token_expires_at = None
    # Spec 09 CL-9: fresh credentials start with a clean org context.
    config.active_org_id = None
    config.api_url = resolved_url
    save_config(config)

    from keel.anon import maybe_claim_after_login

    claim_result = maybe_claim_after_login(prior_config)
    if claim_result is not None:
        if "pending_claim" in claim_result:
            info = {**info, "pending_claim": claim_result["pending_claim"]}
        else:
            info = {**info, "claimed_anon_org": claim_result}
    return info


def logout() -> dict:
    """End the stored login on the server, then clear what :func:`clear_credentials` clears.

    Returns what to tell the person. The file is cleared whatever the server answers. ``login_ended`` is there only for a login the server can end
    (a browser or paired sign-in): False means it did not confirm, and ``warning`` says where to end it. ``note``
    names what a logout cannot end: a pasted API key, which others may use, and a wallet's session.
    ``KEEL_API_KEY`` is not a stored credential and is not touched."""
    from datetime import datetime, timezone

    from keel.config import _parse_expires_at, app_origin_for_api
    from keel.token_store import clear_oauth_tokens, revoke_login, stored_login_lock

    answer: dict = {"logged_out": True}
    notes = []
    try:
        # Held so that no other process refreshes the login between the revoke and the clear.
        with stored_login_lock(10.0):
            stored = load_file_config()
            try:
                app = app_origin_for_api(stored.api_url)
                if stored.refresh_token:
                    answer["login_ended"] = revoke_login(stored)
                    if not answer["login_ended"]:
                        answer["warning"] = (
                            "Keel's server did not confirm the logout, so this login and any key it made may "
                            f"still work. Disconnect it on the Agents page: {app}/agents"
                        )
                elif stored.api_key:
                    notes.append(
                        "The API key was removed from this machine and still works elsewhere. "
                        f"To end it, revoke it at {app}/settings?tab=api-keys"
                    )
            finally:
                clear_oauth_tokens()
        ends = _parse_expires_at((stored.wallet_session or {}).get("expires_at"))
        if ends is not None and ends > datetime.now(timezone.utc):
            notes.append(f"The wallet's session ends by itself at {ends:%Y-%m-%d %H:%M} UTC.")
    finally:
        _clear_wallet_and_pairing()
    if notes:
        answer["note"] = " ".join(notes)
    return answer


def clear_credentials() -> None:
    """Remove stored credentials: the login (legacy PAT and OAuth state) and the wallet session. Local only."""
    from keel.token_store import clear_oauth_tokens

    # clear_oauth_tokens wipes api_key + refresh_token + token_expires_at
    # + client_name; leaves api_url. That's exactly logout behavior.
    clear_oauth_tokens()
    _clear_wallet_and_pairing()


def _clear_wallet_and_pairing() -> None:
    from keel import pending_pairing
    from keel.token_store import clear_wallet_session

    clear_wallet_session()
    pending_pairing.clear()


def browser_login(
    api_url: str | None = None,
    *,
    include_live: bool = False,
    client_name: str | None = None,
    auth_surface: str | None = None,
    timeout_seconds: int = 300,
    open_browser: bool = True,
    attach_decision: bool | None = None,
    confirm_attach=None,
    on_url=None,
) -> dict:
    """Drive the OAuth loopback flow + persist tokens + return identity.

    Steps:
      1. Resolve api_url (arg → current config → default).
      2. Run the loopback PKCE flow via ``browser_login.run``.
      3. Persist tokens via ``token_store.store_oauth_tokens``.
      4. Validate with ``GET /v1/me`` and return the principal info.

    Returns the principal info as ``GET /v1/me`` returns it.
    """
    from keel import browser_login as bl

    # Snapshot BEFORE login: if the stored credentials are an anonymous
    # grant (spec 05 R3/R4), the post-OAuth step claims that workspace
    # into the new account (auto-claim). store_oauth_tokens overwrites
    # the anon tokens, so the proof material must be captured now.
    # Q-2579: the stored login, not the env view — KEEL_API_KEY never
    # decides what a login claims or which identity it reports.
    prior_config = load_file_config()

    resolved_url = api_url or stored_login_api_url()
    resolved_name = client_name or _default_client_name()

    result = bl.run(
        api_url=resolved_url,
        include_live=include_live,
        client_name=resolved_name,
        auth_surface=auth_surface,
        timeout_seconds=timeout_seconds,
        open_browser=open_browser,
        on_url=on_url,
    )
    return _finish_login(
        result,
        prior_config,
        api_url=resolved_url,
        client_name=resolved_name,
        attach_decision=attach_decision,
        confirm_attach=confirm_attach,
    )


def pair_login(
    api_url: str | None = None,
    *,
    client_name: str | None = None,
    attach_decision: bool | None = None,
    confirm_attach=None,
    on_code=None,
) -> dict:
    """Sign in by a short code approved on another device, then exactly as :func:`browser_login`.

    ``on_code`` receives the :class:`keel.browser_login.PairingCode` to show; by default it is printed to stderr.
    A pairing never grants live trading."""
    from keel import browser_login as bl

    prior_config = load_file_config()
    resolved_url = api_url or stored_login_api_url()
    result = bl.run_pairing(api_url=resolved_url, on_code=on_code or bl.print_pairing_code)
    return _finish_login(
        result,
        prior_config,
        api_url=resolved_url,
        client_name=client_name or _default_client_name(),
        attach_decision=attach_decision,
        confirm_attach=confirm_attach,
    )


def pair_login_in_steps(api_url: str | None = None, *, attach_decision: bool | None = None) -> dict:
    """:func:`pair_login` for a caller whose output is read only when it ends (an agent's shell).

    The first call answers at once with ``sign_in: "waiting"``, the link and the code; a later one waits a short while
    and returns the identity once a person has approved it (:mod:`keel.pending_pairing`)."""
    from keel.pending_pairing import start_or_finish

    prior_config = load_file_config()
    resolved_url = api_url or stored_login_api_url()
    result, waiting = start_or_finish(resolved_url)
    if waiting is not None:
        return waiting
    return _finish_login(
        result,
        prior_config,
        api_url=resolved_url,
        client_name=_default_client_name(),
        attach_decision=attach_decision,
        confirm_attach=None,
    )


def _finish_login(
    result,
    prior_config: KeelConfig,
    *,
    api_url: str,
    client_name: str,
    attach_decision,
    confirm_attach,
) -> dict:
    """Store an account's tokens, attach the anonymous workspace, and return the identity."""
    from keel.token_store import store_oauth_tokens

    store_oauth_tokens(
        access_token=result.access_token,
        refresh_token=result.refresh_token,
        expires_in=result.expires_in,
        scope=result.scope,
        client_name=client_name,
        api_url=api_url,
    )

    # Auto-claim the anonymous workspace under the new account. Best-effort:
    # a failed/expired claim degrades to a notice, never a failed login.
    # Spec 09 CL-8: a fresh/empty account claims silently; an account that
    # already has work confirms first — `attach_decision` (explicit) or
    # `confirm_attach` (TTY prompt) decide, else the claim defers and the
    # result carries `pending_claim` for the caller to surface.
    from keel.anon import maybe_claim_after_login

    claim_result = maybe_claim_after_login(
        prior_config, attach_decision=attach_decision, confirm=confirm_attach
    )

    from keel.anon import _stored_login_config

    identity = get_identity(config=_stored_login_config())
    if claim_result is not None:
        if "pending_claim" in claim_result:
            identity = {**identity, "pending_claim": claim_result["pending_claim"]}
        else:
            identity = {**identity, "claimed_anon_org": claim_result}
    return identity


def get_identity(config: KeelConfig | None = None) -> dict:
    """Get current identity via GET /v1/me (the active credential unless
    ``config`` names another)."""
    client = KeelClient(config=config)
    try:
        return client.get("/v1/me")
    finally:
        client.close()


def wallet_login(api_url: str | None = None) -> dict:
    """Sign in with the configured wallet and store its session. Returns ``{account, org_id, expires_at, …}``,
    never the token."""
    from dataclasses import replace

    from keel.hosting import hosted_auth_error, is_hosted
    from keel.signer import load_signer
    from keel.wallet_session import needs_wallet_error, sign_in

    if is_hosted():
        raise hosted_auth_error()
    config = load_config()
    if api_url:
        config = replace(config, api_url=api_url)
    signer = load_signer(config)
    if signer is None:
        raise needs_wallet_error()
    slot = sign_in(signer, config.api_url)
    return {k: v for k, v in slot.items() if k != "access_token"}


def use_owner(owner: str) -> None:
    """Choose ``account`` or ``wallet`` for every later command (``owner`` in the config file)."""
    from keel.config import OWNERS

    if owner not in OWNERS:
        raise ValueError(f"owner must be one of {OWNERS}")
    config = load_file_config()
    config.owner = owner
    save_config(config)


def credential_view(config: KeelConfig | None = None) -> dict:
    """Which owner and credential this process acts with, and what its wallet can do. Local: calls nothing.

    ``{owner, selected_by, credential_source, funding, x402_max_usd, wallet}``. ``owner`` is ``None`` when nothing is
    configured, and when ``choice_required`` is true because an account credential and a wallet are both configured
    and nothing chooses. ``wallet`` is ``None`` with no wallet; its address is masked."""
    from keel.config import OWNER_CHOICE
    from keel.errors import KeelError
    from keel.signer import load_signer, mask_address, signer_capabilities, signer_configured
    from keel.wallet_session import is_live
    from keel.x402_payer import spend_limit

    config = config or load_config()
    session = config.wallet_session
    wallet = None
    if signer_configured(config) or session is not None:
        signer, problem = None, None
        try:
            signer = load_signer(config)
        except KeelError as error:
            problem = str(error)
        address = (
            signer.address if signer else ((session or {}).get("account") or "").split(":")[-1]
        )
        wallet = {
            "address": mask_address(address) if address else None,
            "chain_id": signer.chain_id if signer else None,
            "can": signer_capabilities(signer),
            # Known only for the selected owner: the other one's session is not read.
            "signed_in": is_live(config, signer) if config.selected_owner == "wallet" else None,
        }
        if problem:
            wallet["problem"] = problem
    view = {
        "owner": config.selected_owner,
        "selected_by": config.selected_by,
        "credential_source": credential_source_label(config),
        "funding": config.funding,
        "x402_max_usd": format(spend_limit(config.x402_max_usd), "f"),
        "wallet": wallet,
    }
    if config.owner_conflict:
        view["choice_required"] = True
        view["choose"] = OWNER_CHOICE
    return view


def get_status() -> dict:
    """Get identity + entitlements via GET /v1/me and GET /v1/entitlements.

    ``credential_source`` names which credential answered (Q-2579):
    ``env KEEL_API_KEY``, ``stored login`` or ``wallet``; ``org`` is the org
    it acts in; ``credential`` is :func:`credential_view`. With no owner
    chosen, or a wallet that is not signed in, only the local view is
    returned: a status never signs anything.
    """
    config = load_config()
    view = credential_view(config)
    label = credential_source_label(config)
    unsigned = config.selected_owner == "wallet" and not (view["wallet"] or {}).get("signed_in")
    if config.owner_conflict or unsigned:
        return {"authenticated": False, "credential_source": label, "credential": view}
    client = KeelClient(config=config)
    try:
        me = client.get("/v1/me")
        status = {**me, "credential_source": label, "credential": view}
        # A wallet has no organization until its first saved work, so nothing to be entitled to.
        if config.selected_owner != "wallet" or (me.get("org") or {}).get("id"):
            status["entitlements"] = client.get("/v1/entitlements")
        return status
    finally:
        client.close()
