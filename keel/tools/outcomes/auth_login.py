"""`keel_auth_login` — MCP-only tool that signs a person in: the loopback OAuth flow, or a code where no browser opens.

Stdio MCP servers (Keel's v1 surface) cannot use Claude Code's built-in
HTTP-MCP auth ceremony — that ceremony is HTTP-transport-only. So we
expose login as an outcome tool the agent calls directly. The agent
runs this when `keel_account_status` returns `authenticated: false`, or when
any other tool fails with an auth error pointing here.

UX flow:

  1. Agent calls `keel_auth_login` (optionally with `scope="live"` or
     `api_url=...`).
  2. This handler binds a loopback listener, opens the sign-in page in
     the user's browser via `webbrowser.open()`, and ANSWERS AT ONCE
     with the page's URL (Q-9818): the agent can show it, so the person
     can open it when the browser did not. The wait for the redirect
     (up to 5 minutes) goes on in a background thread.
  3. The user completes sign-in in the browser tab; the page says
     "you can close this tab and return to your terminal".
  4. The background flow exchanges the auth code for tokens, persists
     them to `~/.keel/config.yaml`; `keel_account_status` then reads the
     signed-in account, and a call to this tool returns the same concise
     summary as the CLI's `keel auth login` (authenticated/principal_id/
     org_id/plan/tier + next-hint).

Until Q-9818 the handler ran the whole flow inside the call: the agent got
nothing for up to 5 minutes and the URL went only to the server's
stderr, which hosts hide. The auth is unchanged: the same PKCE pair,
loopback redirect, client name, token exchange and token store
(`keel.auth.browser_login`); only where the wait happens moved.

Where no browser can finish that redirect (SSH, no display), the same call
starts a pairing instead (`keel.auth.pair_login`, RFC 8628) and answers with a
link and the code to compare; the person approves it on any device. A pairing
never grants live trading, so `scope="live"` keeps the loopback flow.

No CLI binding — `keel auth login` is already hand-rolled in
`keel.cli.commands.auth`. Setting `mcp_only=True` keeps the CLI
adapter from registering a duplicate command.
"""

from __future__ import annotations

import threading
import time

from . import register
from ._base import OutcomeResult, OutcomeTool, ToolContext
from ._status_view import served_org_name


#: How long a call that starts a sign-in waits for its page URL (discovery and the loopback bind come first).
URL_WAIT_SECONDS = 15.0
#: How long a call made while a sign-in is open waits for it to finish before answering with its page again.
FINISH_WAIT_SECONDS = 20.0
#: How long the sign-in page stays good: `keel.auth.browser_login`'s own wait.
SIGN_IN_WINDOW_SECONDS = 300


class _SignIn:
    """One browser sign-in running in the background: its page URL, then its result or error."""

    def __init__(self, key: tuple) -> None:
        self.key = key
        self.url: str | None = None
        #: The code to compare, and how long it lasts, when this sign-in is a pairing.
        self.code: str | None = None
        self.window = SIGN_IN_WINDOW_SECONDS
        self.info: dict | None = None
        self.error: BaseException | None = None
        self.started = time.monotonic()
        self.url_ready = threading.Event()
        self.done = threading.Event()


_LOCK = threading.Lock()
_OPEN: _SignIn | None = None


def _start(key: tuple, *, api_url, include_live: bool, attach) -> _SignIn:
    from keel.auth import browser_login, pair_login
    from keel.browser_login import browser_can_open

    sign_in = _SignIn(key)
    pairs = not include_live and not browser_can_open()

    def on_url(url: str) -> None:
        sign_in.url = url
        sign_in.url_ready.set()

    def on_code(shown) -> None:
        sign_in.code, sign_in.window = shown.user_code, shown.expires_in
        on_url(shown.verification_uri_complete)

    def run() -> None:
        try:
            if pairs:
                sign_in.info = pair_login(api_url=api_url, attach_decision=attach, on_code=on_code)
                return
            sign_in.info = browser_login(
                api_url=api_url,
                include_live=include_live,
                auth_surface="mcp",
                attach_decision=attach,
                on_url=on_url,
            )
        except BaseException as exc:  # noqa: BLE001 - handed to the next call, which raises it
            sign_in.error = exc
        finally:
            sign_in.done.set()
            sign_in.url_ready.set()

    threading.Thread(target=run, name="keel-auth-login", daemon=True).start()
    return sign_in


def _waiting(sign_in: _SignIn) -> dict:
    """The answer while the sign-in page is open: its URL, as facts (QD-103)."""
    left = max(0, int(sign_in.window - (time.monotonic() - sign_in.started)))
    out: dict = {"authenticated": False, "sign_in": "waiting", "sign_in_seconds_left": left}
    if sign_in.url:
        out["sign_in_url"] = sign_in.url
        out["url_line"] = f"Sign in to Keel: {sign_in.url}"
        if sign_in.code:
            out["code"] = sign_in.code
            out["sign_in_line"] = (
                f"Open {sign_in.url} on any device, check that the page shows the code {sign_in.code}, and approve. "
                f"The code works for about {max(1, left // 60)} more minute(s); keel_account_status reads the "
                "signed-in account once it is approved."
            )
            return out
        out["sign_in_line"] = (
            f"The sign-in page is {sign_in.url} (Keel asked this computer's browser to open it). It stays good for "
            f"about {max(1, left // 60)} more minute(s); the login finishes when the sign-in there completes, and "
            "keel_account_status then reads the signed-in account."
        )
    return out


def _login_summary(info: dict) -> dict:
    """Mirror the CLI login summary so CLI + MCP agree."""
    principal = info.get("principal") or {}
    org = info.get("org") or {}
    scopes = info.get("credential_scopes") or []
    is_live = "runner.*" in scopes
    summary = {
        "authenticated": True,
        "principal_id": principal.get("id"),
        "org_id": org.get("id"),
        "org_name": served_org_name(org.get("name")),  # 3C-38
        "plan": org.get("plan"),
        "tier": "live" if is_live else "base",
        "next": [
            "keel_account_status                 # see entitlements + visible tools",
            "prompts/list                # load strategy-creation before composing",
            "keel_components_search      # discover component candidates",
            "keel_components_get_many # fetch full schemas before drafting",
            "keel_strategy_compose       # dry-run first, then save",
        ],
    }
    # Spec 09: what moved (CL-4) or what awaits the user's decision (CL-8).
    if info.get("claimed_anon_org"):
        summary["claimed_anon_org"] = info["claimed_anon_org"]
    if info.get("pending_claim"):
        summary["pending_claim"] = info["pending_claim"]
        summary["pending_claim_instruction"] = (
            "This account already has strategies. keel_auth_login with "
            "attach_anonymous_work=true moves the anonymous workspace's work "
            "into it; false keeps that work aside, claimable for 7 days. "
            "Either resolves the pending claim without re-opening the browser."
        )
    return summary


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    scope = args.get("scope", "base")
    api_url = args.get("api_url")
    attach = args.get("attach_anonymous_work")

    # Spec 09 CL-8: with a deferred claim pending and an explicit decision,
    # resolve it directly — no browser flow.
    if attach is not None:
        from keel.anon import is_anon, resolve_pending_claim
        from keel.config import load_file_config

        # The pending claim belongs to the stored login (Q-2579).
        stored = load_file_config()
        if stored.pending_claim and not is_anon(stored):
            result = resolve_pending_claim(bool(attach), quiet=True) or {}
            return OutcomeResult(
                run_id=None,
                hero_url=f"{ctx.app_url}/settings",
                share_url=None,
                extra={"pending_claim_resolved": True, **result},
            )

    # Q-9818: the flow runs in the background and this call answers with the page's URL; a call while it is open waits
    # a short while for it, then answers with the page again; the first call after it ends returns its summary (or
    # raises its error, the timeout's included).
    global _OPEN
    key = (api_url, scope == "live", attach)
    with _LOCK:
        sign_in = _OPEN
        fresh = sign_in is None or sign_in.key != key
        if fresh:
            sign_in = _start(key, api_url=api_url, include_live=(scope == "live"), attach=attach)
            _OPEN = sign_in
    if fresh:
        sign_in.url_ready.wait(URL_WAIT_SECONDS)
    else:
        sign_in.done.wait(FINISH_WAIT_SECONDS)
    if not sign_in.done.is_set():
        return OutcomeResult(run_id=None, hero_url=None, share_url=None, extra=_waiting(sign_in))
    with _LOCK:
        if _OPEN is sign_in:
            _OPEN = None
    if sign_in.error is not None:
        raise sign_in.error
    return OutcomeResult(
        run_id=None,
        hero_url=f"{ctx.app_url}/settings",
        share_url=None,
        extra=_login_summary(sign_in.info or {}),
    )


AUTH_LOGIN = register(
    OutcomeTool(
        name="keel_auth_login",
        required_action="",  # no auth required to call this!
        cli_path=("auth", "login"),  # informational only; mcp_only skips registration
        toolset="always",
        local_only=True,  # opens the user's browser + writes ~/.keel/config.yaml; hosted auth is the client's OAuth flow
        mcp_only=True,
        # grounded-in: keel/auth.py:45-46,101-135 (post-login the prior
        # anonymous grant is auto-claimed into the new account, best-effort);
        # config.py:25-27 (anon claim-later tier); auth_login.py docstring
        # (loopback flow, when-to-call, headless caveat).
        description=(
            "Run the OAuth 2.1 + PKCE browser-loopback login flow against Keel "
            "and persist tokens to ~/.keel/config.yaml so subsequent tool "
            "calls are authenticated. Opens the sign-in page in the user's "
            "browser and answers at once with the page's URL (`sign_in_url`); "
            "the login finishes in the background when that sign-in completes, "
            "within 5 minutes, and a call while it is open answers with the "
            "same page, or with the signed-in summary once it has finished. "
            "Call this when `keel_account_status` returns "
            "`authenticated: false`, or whenever another tool's error "
            "envelope points here as the next action. If the current session "
            "was an anonymous grant, its workspace is auto-claimed into the "
            "signed-in account (best-effort — a failed claim degrades to a "
            "notice, never a failed login). Optional `scope='live'` pre-checks "
            "the live-trading consent box; optional `api_url=...` targets a "
            "non-default Keel deployment such as staging. The signed-in "
            "summary is the same as the CLI's `keel auth login`. "
            "Do NOT use to refresh an existing session (the client refreshes "
            "transparently). Where no browser can open (SSH, no display) the "
            "answer is a link and a `code` instead: the person opens the link "
            "on any device and approves if the page shows that code. A code "
            "never grants live trading. "
            "If the result carries `pending_claim`, the signed-in account "
            "already has strategies and the anonymous workspace's work is "
            "not in it yet: this tool called again with "
            "`attach_anonymous_work` true moves that work into the account, "
            "false keeps it aside, and either resolves the pending claim "
            "without re-opening the browser."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "scope": {
                    "type": "string",
                    "enum": ["base", "live"],
                    "default": "base",
                    "description": (
                        "OAuth scope tier. 'live' pre-checks the live-trading "
                        "consent on the browser page; the user can still untick it."
                    ),
                },
                "api_url": {
                    "type": "string",
                    "description": (
                        "Override Keel API URL (e.g. a self-hosted instance "
                        "or staging). Default reads from ~/.keel/config.yaml "
                        "or env KEEL_API_URL."
                    ),
                },
                "attach_anonymous_work": {
                    "type": "boolean",
                    "description": (
                        "Spec 09 CL-8: attaching the anonymous workspace to "
                        "an account that already has strategies. true moves "
                        "its work in; false keeps it aside, claimable for 7 "
                        "days; with a pending claim stored, either resolves it "
                        "without re-running the browser flow. Omit on a first "
                        "login: fresh accounts claim themselves."
                    ),
                },
            },
            "required": [],
        },
        annotations={
            "title": "Log In to Keel",
            "readOnlyHint": False,  # writes ~/.keel/config.yaml
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": True,  # opens a browser + hits an external IdP
        },
        handler=_handler,
    )
)
