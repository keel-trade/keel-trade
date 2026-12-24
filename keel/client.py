"""Sync HTTP client for the Keel API.

Handles authentication, retries with exponential backoff, and error translation.

Retries are idempotency-aware (Q-2273 L1): most keel-api writes take no
client idempotency key, so a write whose response was lost may already have
been applied, and resending it creates a second strategy, backtest or share
link.
A GET/HEAD is retried on a 5xx, a timeout or a transport error; a write is
retried ONLY when the connection failed before anything was sent
(`httpx.ConnectError` / `ConnectTimeout` / `PoolTimeout`). A write that fails
after sending raises with ``retryable=False`` and says it may have been
applied (`errors.write_unconfirmed`).

Which credential a call uses is decided once, by ``load_config``, and never by
trying one after the other: a hosted request's own credential; else the owner
``KEEL_OWNER`` (or ``owner`` in the file) names; else the only one configured.
An account acts with ``KEEL_API_KEY``, else the stored login. A wallet acts
with its session, renewed by signing (:mod:`keel.wallet_session`). An account
credential and a wallet with no choice between them is an error that names the
choice.

Compute routes (:data:`_COMPUTE`) carry an ``Idempotency-Key``: one per logical
call, the caller's own when it sends one, the same on every attempt. They are
the only routes this client pays for, and only when all of these hold: the
funding is x402 (named, or a wallet owner's default), a wallet is configured,
the server answered 402 with a price, the call is not a dry run, and the price
is within ``KEEL_X402_MAX_USD``. One key gets one payment: a resend under it
carries the same authorization, and a refused payment is never signed again.
The funding source is never switched.
"""

from __future__ import annotations

import logging
import re
import time
import uuid
from typing import TYPE_CHECKING, Any

import httpx

from keel.config import (
    CREDENTIAL_SOURCE_ENV,
    CREDENTIAL_SOURCE_WALLET,
    FUNDING_PLAN,
    FUNDING_X402,
    KeelConfig,
    funding_choice,
    load_config,
    owner_conflict_error,
)
from keel.errors import (
    AuthError,
    KeelError,
    rate_limited_error,
    retry_after_seconds,
    server_words,
    translate_http_error,
    transport_error,
    write_unconfirmed,
)


if TYPE_CHECKING:
    from keel.signer import Signer
    from keel.x402_payer import PaymentRequiredError

logger = logging.getLogger(__name__)

#: The header naming the client package + version (Q-2500).
CLIENT_HEADER = "X-Keel-Client"


def client_header_value() -> str:
    """``keel-trade/<version>`` — the value of :data:`CLIENT_HEADER`."""
    from keel import __version__

    return f"keel-trade/{__version__}"


_DEFAULT_TIMEOUT = httpx.Timeout(connect=5.0, read=30.0, write=5.0, pool=5.0)
_MAX_RETRIES = 3
_BACKOFF_BASE = 1.0  # 1s, 2s, 4s
#: Methods safe to resend after a lost response (RFC 9110 §9.2.2 —
#: keel-api's PUT/DELETE are not relied on as idempotent here).
_IDEMPOTENT_METHODS = frozenset({"GET", "HEAD"})
#: Transport failures that happen BEFORE the request is sent — the one
#: failure a write may be resent after.
_NOT_SENT = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)
#: The longest a 429's Retry-After is waited out INSIDE one call; a longer
#: wait is returned to the caller as `retry_after_s` instead of blocking it.
_RETRY_AFTER_CAP_S = 5.0

IDEMPOTENCY_HEADER = "Idempotency-Key"
FUNDING_HEADER = "X-Keel-Funding"
#: The routes that spend an allowance or cost money (contracts.md, HTTP shapes).
_COMPUTE = (
    ("POST", re.compile(r"/v1/backtests(?:/variations)?")),
    ("POST", re.compile(r"/v1/research/runs")),
    ("POST", re.compile(r"/v1/research/studies/[^/]+/versions/[^/]+/run")),
    ("POST", re.compile(r"/v1/screeners/[^/]+/runs")),
    ("POST", re.compile(r"/v1/paper")),
    ("POST", re.compile(r"/v1/paper/[^/]+/renew")),
    ("GET", re.compile(r"/v1/indicators/[^/]+")),
)


def _is_compute(method: str, path: str) -> bool:
    return any(method == m and route.fullmatch(path) for m, route in _COMPUTE)


def _header(headers: dict[str, str], name: str) -> str | None:
    return next((v for k, v in headers.items() if k.lower() == name.lower()), None)


def _is_dry_run(kwargs: dict[str, Any]) -> bool:
    """Whether the request says ``dry_run``, in its body or its query. Anything but a plain no counts as yes:
    the cost of a wrong yes is an unpaid call."""
    for source in (kwargs.get("json"), kwargs.get("params")):
        value = source.get("dry_run") if isinstance(source, dict) else None
        if value is not None and str(value).strip().lower() not in ("", "0", "false", "no"):
            return True
    return False


def _env_key_rejected(api_url: str) -> AuthError:
    """A 401 on ``KEEL_API_KEY`` (Q-2579): the key is the whole credential,
    so it fails as a rejected key — never retried as the stored login."""
    err = AuthError(
        f"Your API key was rejected: {api_url} answered 401 to the key in the "
        "KEEL_API_KEY environment variable (expired, revoked, or minted for "
        "another Keel environment). While KEEL_API_KEY is set this process "
        "uses only that key; the stored login in ~/.keel/config.yaml is not "
        "used. Set a valid key, or unset KEEL_API_KEY to use `keel auth login`.",
        suggestion="Replace KEEL_API_KEY with a valid key, or unset it to use the stored login.",
        docs_url=_api_keys_url(),
    )
    # `keel_auth_login` writes the stored login, which this process ignores
    # while KEEL_API_KEY is set — pointing an agent at it would loop.
    err.recovery_tool = None
    err.recovery_tool_args = None
    return err


class KeelClient:
    """Sync httpx wrapper with auth, retries, and error translation."""

    def __init__(self, config: KeelConfig | None = None, *, signer: Signer | None = None) -> None:
        self._config = config or load_config()
        #: The wallet this client signs with; else the configured one, loaded when first needed.
        self._signer = signer
        #: Idempotency-Key -> the one payment signed for it and its facts: resent as is, never signed twice.
        self._payments: dict[str, tuple[str, dict[str, Any]]] = {}
        #: The last payment this client made: ``{price_usd, network, payer, idempotency_key, quote_id}``, the payer
        #: masked. ``None`` until one is accepted.
        self.last_payment: dict[str, Any] | None = None
        self._client = httpx.Client(
            base_url=self._config.api_url,
            timeout=_DEFAULT_TIMEOUT,
            headers=self._auth_headers(),
        )

    def _auth_headers(self) -> dict[str, str]:
        headers: dict[str, str] = {}
        if self._config.api_key:
            headers["Authorization"] = f"Bearer {self._config.api_key}"
        # Surface self-identification (spec 08 R5): tell keel-api which
        # surface is calling so commit attribution / telemetry classify
        # correctly regardless of which client minted the token.
        from keel.surface import current_surface

        headers["x-keel-surface"] = current_surface()
        # Q-2500: the wheel names its own version. keel-api treats component
        # pins from a wheel WITHOUT this header (≤ 0.7.0, whose bundled lock
        # predates the server's catalogue) as advisory; with it, the pins are
        # the caller's (Q-2270). Also attributes every write to a version.
        headers[CLIENT_HEADER] = client_header_value()
        # Spec 09 CL-9: post-claim org context. OAuth tokens are org-bound
        # at mint (pre-claim), so after a claim the client targets the
        # claimed org explicitly via the API's existing X-Org-Id mechanism
        # (membership was granted by the re-own). Only ever set by a
        # successful claim; never in hosted mode (bound configs carry none).
        if self._config.active_org_id:
            headers["X-Org-Id"] = self._config.active_org_id
        return headers

    @property
    def has_credentials(self) -> bool:
        """Whether this client already holds credentials (never mints)."""
        return bool(self._config.api_key)

    @property
    def api_url(self) -> str:
        """The Keel server this client calls."""
        return self._config.api_url

    # ── the wallet owner ─────────────────────────────────────────────────

    def _wallet(self) -> Signer | None:
        if self._signer is None:
            from keel.signer import load_signer

            self._signer = load_signer(self._config)
        return self._signer

    @property
    def _is_wallet(self) -> bool:
        return self._config.credential_source == CREDENTIAL_SOURCE_WALLET

    def _use_session(self, config: KeelConfig) -> None:
        self._config = config
        self._client.headers["Authorization"] = f"Bearer {config.api_key}"

    def _sign_in_wallet(self) -> None:
        from keel.wallet_session import renew

        self._use_session(renew(self._config, self._wallet()))

    def _require_wallet_session(self) -> None:
        from keel.wallet_session import is_live

        if not is_live(self._config, self._wallet()):
            self._sign_in_wallet()

    def _require_auth(self) -> None:
        if self._config.owner_conflict:
            raise owner_conflict_error()
        if self._is_wallet:
            self._require_wallet_session()
            return
        if not self._config.api_key:
            raise _not_signed_in()

    @property
    def configured_funding(self) -> str | None:
        """What this process is set to pay with (``KEEL_FUNDING``, or ``funding`` in the file); None when unset."""
        return self._config.funding

    # ── compute: one key per call, one payment per key ───────────────────

    def _compute(
        self, method: str, path: str, *, headers: dict[str, str], funding: str | None, **kwargs: Any
    ) -> Any:
        """A call to a compute route: keyed, with its funding named, paid once when the server asks and it may be."""
        from keel.x402_payer import PAYMENT_HEADER, PaymentRequiredError

        cold = self._starts_cold()
        if not cold:
            self._require_auth()
        headers = dict(headers)
        funding = funding_choice(
            funding or _header(headers, FUNDING_HEADER) or self._config.funding
        ) or (FUNDING_X402 if cold else None)
        headers = {k: v for k, v in headers.items() if k.lower() != FUNDING_HEADER.lower()}
        if funding is not None:
            headers[FUNDING_HEADER] = funding
        if cold and funding == FUNDING_PLAN:
            self._require_wallet_session()  # an allowance belongs to an owner Keel knows
            cold = False
        key = _header(headers, IDEMPOTENCY_HEADER)
        if key is None:
            key = headers[IDEMPOTENCY_HEADER] = str(uuid.uuid4())
        dry_run = _is_dry_run(kwargs)
        proof: dict[str, str] = {}
        if key in self._payments and not dry_run:
            # A resend of a paid call. Its first attempt may have spent the sign-in it carried.
            if cold:
                self._require_wallet_session()
            proof[PAYMENT_HEADER] = self._payments[key][0]
        if not proof:
            try:
                return self._keep_session(self._request(method, path, headers=headers, **kwargs))
            except PaymentRequiredError as required:
                pays = funding == FUNDING_X402 or (funding is None and self._is_wallet)
                if not pays or dry_run or key in self._payments:
                    raise
                proof = self._pay(key, required, cold=cold)
        try:
            answer = self._request(method, path, headers=headers | proof, **kwargs)
        except PaymentRequiredError as again:
            raise self._payment_refused(again) from None
        self.last_payment = self._payments[key][1]
        return self._keep_session(answer)

    def _starts_cold(self) -> bool:
        """A wallet that has never signed in here: the price is asked for first, and the sign-in rides the payment."""
        return (
            self._is_wallet
            and self._config.wallet_session is None
            and not self._config.owner_conflict
            and self._wallet() is not None
        )

    def _pay(self, key: str, required: PaymentRequiredError, *, cold: bool) -> dict[str, str]:
        """The headers that pay ``required``: the payment, and for a caller with no session its signed sign-in."""
        from keel.signer import mask_address
        from keel.wallet_session import SIGN_IN_EXTENSION, SIGN_IN_HEADER, signed_challenge_header
        from keel.x402_payer import PAYMENT_HEADER, PaymentRequiredError, pay, spend_limit

        signer = self._wallet()
        if signer is None:
            raise PaymentRequiredError(
                f"{str(required).rstrip('.')}, and no wallet is configured to pay it.",
                challenge=required.challenge,
                suggestion="Set KEEL_WALLET_KEY_FILE to a file holding the wallet's key, or use funding plan.",
            )
        proof: dict[str, str] = {}
        # Still no session: a 401 on the way here would have signed in.
        if cold and not self._config.api_key:
            offered = (required.challenge.get("extensions") or {}).get(SIGN_IN_EXTENSION)
            if offered is None:
                # Paid work belongs to somebody: without a sign-in nobody could read it back.
                raise KeelError(
                    "Keel asked for a payment without a way to sign in, so nothing was paid.",
                    error_code="return_auth_required",
                    exit_code=4,
                    suggestion="Run `keel auth wallet` to sign in, then send the call again.",
                )
            proof[SIGN_IN_HEADER] = signed_challenge_header(
                offered, signer=signer, api_url=self._config.api_url
            )
        payment = pay(
            required.challenge,
            signer,
            max_usd=spend_limit(self._config.x402_max_usd),
            api_url=self._config.api_url,  # the server THIS client calls: its chain is the only one paid on
        )
        price = required.detail or {}
        self._payments[key] = (
            payment,
            {
                **{k: price[k] for k in ("price_usd", "network", "quote_id") if k in price},
                "payer": mask_address(signer.address),
                "idempotency_key": key,
            },
        )
        return {**proof, PAYMENT_HEADER: payment}

    @staticmethod
    def _payment_refused(required: PaymentRequiredError) -> PaymentRequiredError:
        from keel.x402_payer import PaymentRequiredError

        return PaymentRequiredError(
            "Keel did not accept the payment for this call, and it was not paid a second time.",
            challenge=required.challenge,
            error_code="payment_not_accepted",
            suggestion="Check the wallet's USDC balance on this network, then make the call again as a new call.",
        )

    def _keep_session(self, answer: Any) -> Any:
        """``answer`` without the session a paid call may return: it is stored, and never reaches a tool result."""
        session = answer.get("session") if isinstance(answer, dict) else None
        if not isinstance(session, dict) or "access_token" not in session:
            return answer
        answer = {k: v for k, v in answer.items() if k != "session"}
        signer = self._wallet()
        if not self._is_wallet or signer is None:
            return answer
        from keel.wallet_session import accept_session, with_session

        try:
            slot = accept_session(session, signer=signer, api_url=self._config.api_url)
        except (KeelError, OSError):
            # The work is paid for and answered: the next call signs in instead.
            logger.warning("The wallet session on a paid response could not be stored.")
            return answer
        self._use_session(with_session(self._config, slot))
        return answer

    # ── verbs ────────────────────────────────────────────────────────────

    def get(
        self,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        funding: str | None = None,
        **params: Any,
    ) -> Any:
        """GET request with retries and error handling.

        ``headers`` are merged over the client-wide headers for this request
        only (paper-trading-v2 S06 §3.5.1: the agent-telemetry marker a read
        carries when it is not an owner visit). ``funding`` (``plan`` or
        ``x402``) says what pays, on a compute route only.
        """
        if _is_compute("GET", path):
            return self._compute(
                "GET", path, headers=headers or {}, funding=funding, params=params or None
            )
        self._refuse_funding(funding)
        self._require_auth()
        if headers:
            return self._request("GET", path, params=params or None, headers=headers)
        return self._request("GET", path, params=params or None)

    def get_public(self, path: str, **params: Any) -> Any:
        """GET a public endpoint that does not require authentication.

        Used for share-resolve / share-graph endpoints under `/s/...`. Skips
        the auth precheck; if the user happens to be logged in the auth
        header still goes through but the public endpoints ignore it.
        """
        return self._request("GET", path, params=params or None)

    def post(
        self,
        path: str,
        json: dict | None = None,
        *,
        headers: dict[str, str] | None = None,
        funding: str | None = None,
        **params: Any,
    ) -> Any:
        """POST request with retries and error handling.

        ``headers`` are merged over the client-wide headers for this request
        only (S06 §3.5.1). ``funding`` (``plan`` or ``x402``) says what pays,
        on a compute route only; absent, the configured choice, else the
        server's default for the owner.
        """
        if _is_compute("POST", path):
            return self._compute(
                "POST",
                path,
                headers=headers or {},
                funding=funding,
                json=json,
                params=params or None,
            )
        self._refuse_funding(funding)
        self._require_auth()
        if headers:
            return self._request("POST", path, json=json, params=params or None, headers=headers)
        return self._request("POST", path, json=json, params=params or None)

    @staticmethod
    def _refuse_funding(funding: str | None) -> None:
        if funding is not None:
            raise ValueError("funding applies to compute routes only")

    def patch(self, path: str, json: dict | None = None, **params: Any) -> Any:
        """PATCH request with retries and error handling. ``params`` are the query, as on :meth:`post`
        (level 1: the save's ``include=similar``, lane D3)."""
        self._require_auth()
        return self._request("PATCH", path, json=json, params=params or None)

    def put(self, path: str, json: dict | None = None) -> Any:
        """PUT request with retries and error handling."""
        self._require_auth()
        return self._request("PUT", path, json=json)

    def delete(self, path: str, **params: Any) -> Any:
        """DELETE request with retries and error handling."""
        self._require_auth()
        return self._request("DELETE", path, params=params or None)

    def _maybe_refresh_proactively(self) -> None:
        """Refresh the access token if it expires within ~60s.

        Only acts when ``refresh_token`` is set (OAuth flow). Legacy PAT
        users with just ``api_key`` see no behavior change. Refresh
        failures bubble up as AuthError; transient (5xx / network)
        failures are silently absorbed here — the in-flight request will
        try anyway and hit 401 if the access token is truly dead.
        """
        from keel.token_store import attempt_refresh, needs_refresh

        if not needs_refresh(self._config):
            return
        try:
            updated = attempt_refresh(self._config)
        except AuthError as e:
            if e.retryable:
                logger.debug("Proactive refresh transient failure: %s", e)
                return
            raise
        self._config = updated
        self._client.headers["Authorization"] = f"Bearer {updated.api_key}"

    def _attempt_reactive_refresh(self) -> bool:
        """Refresh-on-401. Returns True on success (caller should retry).

        Raises AuthError on hard refresh failure (lineage burn / invalid
        grant). Local OAuth fields are cleared by attempt_refresh on hard
        failure. Returns False if there's no refresh_token to use.
        """
        from keel.token_store import attempt_refresh

        if not self._config.refresh_token:
            return False
        updated = attempt_refresh(self._config)
        self._config = updated
        self._client.headers["Authorization"] = f"Bearer {updated.api_key}"
        return True

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        from keel import account_performance as performance
        from keel.api_path import check_request_path

        # Every SDK request passes this door: a path a caller-supplied value
        # could have re-routed (`..`, `?`, `#`, `%`, a backslash, an empty segment)
        # is refused here, before anything is sent (Q-3352).
        check_request_path(path)
        if method.upper() != "GET" or performance.ROUTES.fullmatch(path) is None:
            return self._request_http(method, path, **kwargs)
        # Selection needs the server witness, never a caller's supplied header.
        headers = {
            k: v
            for k, v in kwargs.pop("headers", {}).items()
            if k.lower() != performance.HEADER.lower()
        }
        if performance.practice_read(kwargs.get("params")):
            # Q-9507: the contract reports real accounts only. A practice
            # (paper) read never negotiates, whatever this origin selected:
            # sent without the header and read as keel-api's ordinary body.
            # Until 2026-12-10 a selected origin sent the header here too, and
            # every paper portfolio read failed once the contract was active.
            return self._request_http(method, path, headers=headers, **kwargs)
        if not performance.selected(self._config.api_url):
            try:
                value = self._request_http(
                    method, path, headers=headers, _performance=True, **kwargs
                )
                # A different outstanding read may have selected the contract.
                if not performance.selected(self._config.api_url):
                    if performance.is_performance(value):
                        raise performance.unavailable()
                    return value
            except performance.ActivationWitness:
                performance.select(self._config.api_url)
        try:
            value = self._request_http(
                method,
                path,
                headers={**headers, performance.HEADER: performance.CONTRACT},
                _versioned=True,
                **kwargs,
            )
            return performance.validate(value)
        except KeelError as error:
            performance.finite(error)
            raise

    def _request_http(
        self, method: str, path: str, *, _performance=False, _versioned=False, **kwargs: Any
    ) -> Any:
        """Execute request with retry logic + transparent OAuth refresh.

        Refresh fires in two places when an OAuth refresh_token is set:
          1. Proactively before sending if the access token is within
             the refresh threshold of expiry.
          2. Reactively on 401, exactly once per request.
        """
        self._maybe_refresh_proactively()

        idempotent = method.upper() in _IDEMPOTENT_METHODS
        refresh_already_attempted = False
        # A successful OAuth refresh owns one auth replay independently of
        # contract negotiation. Versioned transport/status errors never retry.
        for attempt in range(2 if _versioned else _MAX_RETRIES):
            last = _versioned or attempt == _MAX_RETRIES - 1
            delay = _BACKOFF_BASE * (2**attempt)
            try:
                response = self._client.request(method, path, **kwargs)
            except _NOT_SENT as e:
                # Nothing reached the server: safe to resend on any method.
                if not last:
                    logger.warning("Connection failed, retrying in %.1fs", delay)
                    time.sleep(delay)
                    continue
                raise transport_error(e, sent=False) from e
            except httpx.HTTPError as e:
                # Sent (or possibly sent) and no response read: a write may
                # have been applied, so only a read is resent.
                if idempotent and not last:
                    logger.warning(
                        "Request failed (%s), retrying in %.1fs", type(e).__name__, delay
                    )
                    time.sleep(delay)
                    continue
                if idempotent:
                    raise transport_error(e, sent=True) from e
                raise write_unconfirmed(method, transport_error(e, sent=True)) from e
            # Log rate limit info at verbose level
            remaining = response.headers.get("X-RateLimit-Remaining")
            if remaining is not None:
                logger.debug("Rate limit remaining: %s", remaining)
            if (
                response.status_code == 401
                and not refresh_already_attempted
                and self._config.refresh_token
            ):
                refresh_already_attempted = True
                try:
                    if self._attempt_reactive_refresh():
                        logger.debug("Refreshed access token after 401; retrying request.")
                        continue
                except AuthError:
                    # Refresh failed hard (lineage burn / invalid grant) —
                    # OAuth fields cleared; fall through to normal 401.
                    pass
            if (
                response.status_code == 401
                and self._is_wallet
                and not refresh_already_attempted
                and self._wallet() is not None
            ):
                # The wallet's one way back in, once per request: a new
                # challenge, signed. A 401 is refused before it is processed,
                # so a write may be resent; its key and payment ride along.
                refresh_already_attempted = True
                self._sign_in_wallet()
                continue
            if response.status_code == 402:
                from keel.x402_payer import priced_refusal

                priced = priced_refusal(response)
                if priced is not None:
                    raise priced
            if response.status_code == 429:
                # Rate limited (Q-2273 L2): wait what the server asks — either
                # Retry-After form — but never past `_RETRY_AFTER_CAP_S` inside
                # a call and never after the last attempt; otherwise hand the
                # wait back to the caller in the `rate_limited` envelope. A 429
                # is refused before it is processed, so a write may be resent.
                wait = retry_after_seconds(response.headers.get("Retry-After"))
                if last or (wait is not None and wait > _RETRY_AFTER_CAP_S):
                    raise rate_limited_error(wait, server_words(response.text))
                wait = delay if wait is None else wait
                logger.warning("Rate limited, retrying after %.1fs", wait)
                time.sleep(wait)
                continue
            if response.status_code >= 500:
                if idempotent and not last:
                    logger.warning(
                        "Server error %d, retrying in %.1fs", response.status_code, delay
                    )
                    time.sleep(delay)
                    continue
                err = translate_http_error(response.status_code, response.text)
                # A coded 5xx refused the write; it was not applied.
                refused = getattr(err, "refused", False)
                raise err if idempotent or refused else write_unconfirmed(method, err)
            if (
                response.status_code == 401
                and self._config.credential_source == CREDENTIAL_SOURCE_ENV
            ):
                raise _env_key_rejected(self._config.api_url)
            if _performance and response.status_code == 409:
                from keel import account_performance as performance

                try:
                    body = response.json()
                except ValueError:
                    body = None
                if performance.activation(response.status_code, body):
                    raise performance.ActivationWitness()
            if response.status_code >= 400:
                raise translate_http_error(response.status_code, response.text)
            if response.status_code == 204:
                # No Content: the success shape of keel-api's stop and delete
                # routes, which carry no body by definition (Q-3133). Only
                # a 2xx that SHOULD carry a body is read as JSON below.
                return None
            try:
                return response.json()
            except ValueError:
                # A 2xx whose body is not JSON (a proxy page, a truncated
                # body): the parser's "Expecting value: line 1 column 1" is
                # not a message (Q-2273 L3). A write answered 2xx was most
                # likely applied, so it is never presented as safe to resend.
                err = KeelError(
                    f"Keel answered (HTTP {response.status_code}) with a response "
                    "that could not be read.",
                    error_code="server_error",
                    retryable=True,
                    suggestion="Retry in a few seconds. If it keeps failing, Keel may be unavailable.",
                )
                raise err if idempotent else write_unconfirmed(method, err) from None
        raise KeelError(f"Request failed after {_MAX_RETRIES} attempts.")

    def close(self) -> None:
        """Close the underlying httpx client."""
        self._client.close()

    def __enter__(self) -> KeelClient:
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()


def _not_signed_in() -> AuthError:
    """The refusal of a call that needs an owner when no credential is configured: every way to sign in, and nothing
    sent. A workspace is never made for a caller who did not sign in."""
    from keel.surface import current_surface

    agent = (
        ""
        if current_surface() == "cli"
        else "From an MCP agent, call `keel_auth_login`, which opens a browser. From a terminal: "
    )
    return AuthError(
        f"Not signed in. {agent}`keel auth login` signs in with a browser, `keel auth login --pair` with a short code "
        f"you approve on another device, and `keel auth login --key <key>` with an API key from {_api_keys_url()}. "
        "A wallet that pays for each run signs in with `keel auth wallet`.",
        suggestion=(
            "Run `keel doctor` for the shortest sign-in that works on this machine."
            if not agent
            else "Call `keel_auth_login`, or run `keel doctor` in a terminal for the shortest sign-in that works there."
        ),
        docs_url=_api_keys_url(),
    )


def _api_keys_url() -> str:
    """The API-keys page on the app this process links (``keel.config.api_keys_url``)."""
    from keel.config import api_keys_url

    return api_keys_url()
