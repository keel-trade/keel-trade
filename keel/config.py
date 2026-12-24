"""Configuration management — ~/.keel/config.yaml + env vars."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import yaml


CONFIG_DIR = (
    Path(os.environ["KEEL_CONFIG_DIR"]).expanduser()
    if os.environ.get("KEEL_CONFIG_DIR")
    else Path.home() / ".keel"
)
CONFIG_FILE = CONFIG_DIR / "config.yaml"

#: Where the active credential came from (Q-2579) — never persisted.
#: ``env``: ``KEEL_API_KEY`` is the WHOLE credential for this process: no
#: stored refresh token, org context or claim state rides with it, and
#: nothing it does writes the stored login.
#: ``stored``: the login in ``~/.keel/config.yaml`` (``keel auth login`` or
#: the anonymous workspace), refreshed as it always was.
#: ``hosted``: the per-request credential a hosted server bound.
#: ``wallet``: a wallet session (:mod:`keel.wallet_session`), renewed by signing
#: again. No refresh token, org context or claim state rides with it.
CREDENTIAL_SOURCE_ENV = "env"
CREDENTIAL_SOURCE_STORED = "stored"
CREDENTIAL_SOURCE_HOSTED = "hosted"
CREDENTIAL_SOURCE_WALLET = "wallet"

#: Which workspace this process acts for when it holds both an account
#: credential (``KEEL_API_KEY`` or the stored login) and a wallet:
#: ``KEEL_OWNER``, else ``owner`` in the config file. Never inferred, and one
#: is never tried after the other.
OWNER_ENV = "KEEL_OWNER"
OWNER_ACCOUNT = "account"
OWNER_WALLET = "wallet"
OWNERS = (OWNER_ACCOUNT, OWNER_WALLET)
#: What pays for a call: the plan's allowance or an x402 payment. Absent, the
#: server's default for the owner applies (plan for a person, x402 for a wallet).
FUNDING_ENV = "KEEL_FUNDING"
FUNDING_PLAN = "plan"
FUNDING_X402 = "x402"
FUNDINGS = (FUNDING_PLAN, FUNDING_X402)
#: The most one x402 payment may be, in US dollars.
X402_MAX_USD_ENV = "KEEL_X402_MAX_USD"
DEFAULT_API_URL = "https://api.usekeel.io"
#: The web app's origin for the default API (``app_origin_for_api``).
DEFAULT_APP_URL = "https://app.usekeel.io"


def app_origin_for_api(api_url: str | None) -> str:
    """The web app's origin twin of an API URL: ``api.…`` → ``app.…``, ``staging-api.…`` → ``staging-app.…``
    (STG-SURFACES #18, DATA: a CLI pointed at staging linked prod). An API host with no app twin, a non-https URL or
    none at all reads the default app."""
    from urllib.parse import urlsplit

    if not isinstance(api_url, str) or not api_url:
        return DEFAULT_APP_URL
    api = urlsplit(api_url)
    first, _, rest = (api.hostname or "").partition(".")
    if not rest or api.scheme != "https":
        return DEFAULT_APP_URL
    if first == "api":
        return f"https://app.{rest}"
    if first.endswith("-api"):
        return f"https://{first[: -len('-api')]}-app.{rest}"
    return DEFAULT_APP_URL


def configured_api_url() -> str:
    """The API this process talks to (:func:`load_config`'s), read without failing: a hosted process with no bound
    request, or an unreadable config, reads ``KEEL_API_URL`` else the stored login's URL."""
    try:
        return load_config().api_url
    except Exception:  # noqa: BLE001 - no credential bound here: the URL alone is what is asked
        return stored_login_api_url()


def configured_app_origin() -> str:
    """The web app's origin every link this process prints starts with: ``KEEL_APP_URL`` (a hosted server always
    sets it), else the configured API's app twin (:func:`app_origin_for_api`)."""
    explicit = os.environ.get("KEEL_APP_URL")
    if explicit:
        return explicit.rstrip("/")
    return app_origin_for_api(configured_api_url())


def api_keys_url() -> str:
    """Where a person makes an API key, on the app this process links (:func:`configured_app_origin`)."""
    return f"{configured_app_origin()}/settings?tab=api-keys"


def configured_api_is_default() -> bool:
    """Whether this process talks to Keel's production API (the only one ``status.usekeel.io`` reports on)."""
    return configured_api_url().rstrip("/") == DEFAULT_API_URL


@dataclass
class KeelConfig:
    # Every field that holds a secret stays out of the repr.
    api_key: str | None = field(default=None, repr=False)
    api_url: str = DEFAULT_API_URL
    # OAuth flow state — all optional, backwards-compatible with v0.3.x configs.
    # When refresh_token is set, KeelClient performs transparent refresh.
    refresh_token: str | None = field(default=None, repr=False)
    token_expires_at: datetime | None = None
    client_name: str | None = None
    # Anonymous claim-later tier (spec 05 R4): set when the stored tokens
    # came from an anonymous grant, which an older version of this SDK
    # made. `keel auth login` reads it to offer/execute the claim;
    # cleared on claim or logout.
    anon_org_id: str | None = None
    # Spec 09 CL-3c: the anon org's GC instant (grant response
    # `org_expires_at`) + the last time the <48h expiry notice printed.
    anon_org_expires_at: datetime | None = None
    anon_expiry_notice_at: datetime | None = None
    # Spec 09 CL-9: org context for post-claim continuation. When set,
    # KeelClient sends `X-Org-Id` so requests act on the claimed org even
    # though the OAuth tokens were org-bound before the claim. Set only by
    # a successful claim; cleared on logout and at each new login. NOT an
    # org switcher — no user-facing command writes it.
    active_org_id: str | None = None
    # Spec 09 CL-8: deferred existing-account claim material (anon org id,
    # anon refresh token, api_url, counts, org expiry, declined flag).
    # Same file/permission class that held the anon credentials pre-login.
    pending_claim: dict | None = field(default=None, repr=False)
    # Q-2579: which credential this config carries (CREDENTIAL_SOURCE_*).
    # Set by the loaders, never written to the file.
    credential_source: str | None = None
    # The stored wallet session (keel.wallet_session), beside the login so
    # both can exist: {account, access_token, expires_at, api_url,
    # principal_id, org_id, scope}. A login or a logout of one never touches
    # the other's slot.
    wallet_session: dict | None = field(default=None, repr=False)
    # Preferences, in the file or the environment (OWNER_ENV, FUNDING_ENV,
    # X402_MAX_USD_ENV, KEEL_WALLET_KEY_FILE). The key file is named, never read here.
    owner: str | None = None
    funding: str | None = None
    x402_max_usd: str | None = None
    wallet_key_file: str | None = None
    # Which owner this process resolved to and what decided it. Set by
    # load_config, never written to the file. `owner_conflict` is an account
    # credential and a wallet with no choice between them: no credential is
    # selected, and the first authenticated call says so (owner_conflict_error).
    selected_owner: str | None = None
    selected_by: str | None = None
    owner_conflict: bool = False


def credential_source_label(config: KeelConfig) -> str | None:
    """The user-facing name of the active credential source, or None when
    there is no credential: ``env KEEL_API_KEY`` / ``stored login`` /
    ``wallet``."""
    if config.credential_source == CREDENTIAL_SOURCE_WALLET:
        return "wallet"  # named before its first sign-in too: it is what a call will use
    if not config.api_key:
        return None
    return {
        CREDENTIAL_SOURCE_ENV: "env KEEL_API_KEY",
        CREDENTIAL_SOURCE_STORED: "stored login",
        CREDENTIAL_SOURCE_HOSTED: "hosted connector",
    }.get(config.credential_source or "", "explicit")


def _parse_expires_at(raw: object) -> datetime | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    if isinstance(raw, str):
        try:
            dt = datetime.fromisoformat(raw)
        except ValueError:
            return None
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return None


def load_file_config() -> KeelConfig:
    """The stored login exactly as ``~/.keel/config.yaml`` holds it.

    No environment variable is applied. Every writer of the file
    read-modify-writes through THIS, never through :func:`load_config`, so
    a process running on ``KEEL_API_KEY`` / ``KEEL_API_URL`` can never copy
    its environment into the stored login another process uses (Q-2579).
    """
    config = KeelConfig()
    if CONFIG_FILE.exists():
        try:
            data = yaml.safe_load(CONFIG_FILE.read_text()) or {}
            config.api_key = data.get("api_key", config.api_key)
            config.api_url = data.get("api_url", config.api_url)
            config.refresh_token = data.get("refresh_token", config.refresh_token)
            config.token_expires_at = _parse_expires_at(data.get("token_expires_at"))
            config.client_name = data.get("client_name", config.client_name)
            config.anon_org_id = data.get("anon_org_id", config.anon_org_id)
            config.anon_org_expires_at = _parse_expires_at(data.get("anon_org_expires_at"))
            config.anon_expiry_notice_at = _parse_expires_at(data.get("anon_expiry_notice_at"))
            config.active_org_id = data.get("active_org_id", config.active_org_id)
            raw_pending = data.get("pending_claim")
            config.pending_claim = raw_pending if isinstance(raw_pending, dict) else None
            raw_session = data.get("wallet_session")
            config.wallet_session = raw_session if isinstance(raw_session, dict) else None
            for name in ("owner", "funding", "x402_max_usd", "wallet_key_file"):
                value = data.get(name)
                setattr(config, name, None if value is None else str(value))
        except Exception:  # noqa: BLE001, S110 — corrupt/absent config falls back to defaults
            pass  # Corrupt config — use defaults
    if config.api_key:
        config.credential_source = CREDENTIAL_SOURCE_STORED
    return config


def stored_login_api_url() -> str:
    """The API a stored-login action (login, claim) targets when no
    ``--api-url`` is given: ``KEEL_API_URL``, else the file's, else prod."""
    import os

    return os.environ.get("KEEL_API_URL") or load_file_config().api_url


def _choice(name: str, value: str | None, allowed: tuple[str, ...]) -> str | None:
    """``value`` when it is one of ``allowed``; ``None`` when unset; anything else is refused by name."""
    said = (value or "").strip().lower()
    if not said:
        return None
    if said not in allowed:
        from keel.errors import UsageError

        raise UsageError(
            f"{name} must be {' or '.join(allowed)}.",
            suggestion=f"Set {name} to {' or '.join(allowed)}, or unset it.",
        )
    return said


def funding_choice(value: str | None, *, name: str = "funding") -> str | None:
    """A funding source as ``plan`` or ``x402``, ``None`` when none is named; anything else is refused."""
    return _choice(name, value, FUNDINGS)


#: How to choose, in every place that asks for it: the command that settles it, then the per-process setting.
OWNER_CHOICE = (
    "Run `keel auth use account` to act as your Keel account, or `keel auth use wallet` to act as the wallet. "
    f"{OWNER_ENV}=account or {OWNER_ENV}=wallet chooses for one process."
)


def owner_conflict_error():
    """An account credential and a wallet are both configured, and nothing says which one to act as."""
    from keel.errors import AuthError

    err = AuthError(
        "A Keel account and a wallet are both set up here, and each owns its own workspace.",
        error_code="owner_choice_required",
        suggestion=OWNER_CHOICE,
    )
    err.recovery_tool = None  # signing in again would not choose
    return err


def _select_owner(config: KeelConfig, *, account: bool, wallet: bool) -> KeelConfig:
    """Resolve which owner ``config`` acts as and say what decided it.

    A named owner wins, with no look at whether the other exists. With none named, the only one configured is used;
    both is a conflict, and no credential is selected. A stored login that is only an anonymous workspace is nobody's
    account, so beside a wallet it is no conflict and the wallet is used. Nothing is lost: ``account`` still reaches
    that workspace, its tokens stay in the file, and signing in still moves its work into the account."""
    stated = os.environ.get(OWNER_ENV)
    if stated and stated.strip():
        config.selected_owner, config.selected_by = _choice(OWNER_ENV, stated, OWNERS), OWNER_ENV
    elif config.owner:
        config.selected_owner = _choice("owner in config.yaml", config.owner, OWNERS)
        config.selected_by = "config.yaml"
    elif account and wallet and config.anon_org_id:
        config.selected_owner = OWNER_WALLET
        config.selected_by = "the wallet, before an anonymous workspace"
    elif account and wallet:
        config.owner_conflict = True
    elif account or wallet:
        config.selected_owner = OWNER_WALLET if wallet else OWNER_ACCOUNT
        config.selected_by = "the only credential configured"
    return config


def _act_as_wallet(config: KeelConfig) -> KeelConfig:
    """``config`` as the wallet owner: the wallet session is the whole credential, nothing of the login rides."""
    session = config.wallet_session or {}
    stated_url = os.environ.get("KEEL_API_URL")
    config.api_url = stated_url or session.get("api_url") or config.api_url
    config.credential_source = CREDENTIAL_SOURCE_WALLET
    same_server = str(session.get("api_url", "")).rstrip("/") == config.api_url.rstrip("/")
    config.api_key = session.get("access_token") if same_server else None
    config.token_expires_at = _parse_expires_at(session.get("expires_at")) if same_server else None
    config.refresh_token = None
    config.client_name = None
    config.anon_org_id = config.anon_org_expires_at = config.anon_expiry_notice_at = None
    config.active_org_id = None
    config.pending_claim = None
    return config


def _without_credential(config: KeelConfig) -> KeelConfig:
    """``config`` with no credential at all (an unresolved owner conflict)."""
    config.api_key = config.refresh_token = config.token_expires_at = None
    config.active_org_id = config.credential_source = None
    return config


def _apply_env_preferences(config: KeelConfig) -> KeelConfig:
    config.funding = funding_choice(os.environ.get(FUNDING_ENV) or config.funding, name=FUNDING_ENV)
    config.x402_max_usd = os.environ.get(X402_MAX_USD_ENV) or config.x402_max_usd
    return config


def load_config() -> KeelConfig:
    """The credential this process acts as.

    Precedence (Q-2579): ``KEEL_API_KEY`` set → it is the whole credential,
    against ``KEEL_API_URL`` (else the default API). The stored login's
    refresh token, org context (``X-Org-Id``), anonymous/claim state and
    ``api_url`` are NOT read, so they can neither refresh nor redirect the
    key, and a 401 on the key fails as a rejected key. No key → the stored
    login in ``~/.keel/config.yaml``, with ``KEEL_API_URL`` overriding its
    URL, refreshed as before. Callers that PERSIST use
    :func:`load_file_config` instead.

    A wallet is a second kind of owner. ``KEEL_OWNER`` (else ``owner`` in the
    file) names which one this process acts for; with only one configured, it
    is that one; with both and no choice, NO credential is selected and
    ``owner_conflict`` is set, so the first authenticated call names the
    choice. One is never tried after the other. With ``KEEL_API_KEY`` set the
    file's choice and wallet session are not read (they belong to the stored
    login's world); a wallet then counts only when this process holds a signer.

    Hosted mode (``KEEL_EXECUTION_MODE=hosted``): the ONLY credential
    source is the per-request binding made by the hosting process
    (`keel.hosting.bind_request_credentials`). The config file and env
    vars are never consulted — a hosted request without a binding raises
    an instructive auth error rather than silently acting as the pod.
    """
    import os

    from keel.hosting import current_request_credentials, hosted_auth_error, is_hosted

    bound = current_request_credentials()
    if bound is not None:
        return KeelConfig(
            api_key=bound.token,
            api_url=bound.api_url,
            credential_source=CREDENTIAL_SOURCE_HOSTED,
        )
    if is_hosted():
        raise hosted_auth_error()

    env_key = os.environ.get("KEEL_API_KEY")
    env_url = os.environ.get("KEEL_API_URL")
    from keel.signer import signer_configured

    if env_key:
        keyed = KeelConfig(
            api_key=env_key,
            api_url=env_url or DEFAULT_API_URL,
            credential_source=CREDENTIAL_SOURCE_ENV,
        )
        keyed = _select_owner(keyed, account=True, wallet=signer_configured())
        if keyed.owner_conflict:
            return _apply_env_preferences(_without_credential(keyed))
        if keyed.selected_owner == OWNER_ACCOUNT:
            return _apply_env_preferences(keyed)
        # KEEL_OWNER=wallet: the key is not used at all.
        stored = load_file_config()
        stored.selected_owner, stored.selected_by = keyed.selected_owner, keyed.selected_by
        return _apply_env_preferences(_act_as_wallet(stored))

    config = load_file_config()
    if env_url:
        config.api_url = env_url
    _select_owner(
        config,
        account=bool(config.api_key),
        wallet=signer_configured(config) or config.wallet_session is not None,
    )
    if config.owner_conflict:
        _without_credential(config)
    elif config.selected_owner == OWNER_WALLET:
        _act_as_wallet(config)
    return _apply_env_preferences(config)


def save_config(config: KeelConfig) -> None:
    """Write config to ~/.keel/config.yaml, readable by its owner only."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    data: dict = {}
    if config.api_key:
        data["api_key"] = config.api_key
    if config.api_url != DEFAULT_API_URL:
        data["api_url"] = config.api_url
    if config.refresh_token:
        data["refresh_token"] = config.refresh_token
    if config.token_expires_at:
        expires = config.token_expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        data["token_expires_at"] = expires.isoformat()
    if config.client_name:
        data["client_name"] = config.client_name
    if config.anon_org_id:
        data["anon_org_id"] = config.anon_org_id
    for dt_field in ("anon_org_expires_at", "anon_expiry_notice_at"):
        value = getattr(config, dt_field)
        if value:
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            data[dt_field] = value.isoformat()
    if config.active_org_id:
        data["active_org_id"] = config.active_org_id
    if config.pending_claim:
        data["pending_claim"] = config.pending_claim
    if config.wallet_session:
        data["wallet_session"] = config.wallet_session
    for name in ("owner", "funding", "x402_max_usd", "wallet_key_file"):
        value = getattr(config, name)
        if value:
            data[name] = value
    # The file holds bearer tokens. Created 0600, and an older file (written
    # with the umask's mode, usually 0644) is tightened before it is written.
    fd = os.open(CONFIG_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        if hasattr(os, "fchmod"):
            os.fchmod(f.fileno(), 0o600)
        f.write(yaml.dump(data, default_flow_style=False))
