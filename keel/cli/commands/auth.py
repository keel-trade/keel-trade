"""Auth commands — login, wallet, use, logout, whoami, status."""

from __future__ import annotations

import click

from keel.cli.agent_mode import is_agent_mode
from keel.cli.main import _get_format
from keel.errors import KeelError
from keel.output import emit, emit_error
from keel.tools.outcomes._cli_adapter import HandWrittenCardGroup


def _login_summary(info: dict) -> dict:
    """Concise login confirmation. Same shape across human + JSON so
    agents can parse without dealing with the full /v1/me dump.

    The exhaustive view (entitlements, full scope list, principal
    metadata, etc.) is still one command away: `keel auth status`.
    """
    # Imported here: `keel.tools.outcomes` imports the CLI adapter, which imports `keel.cli.main` (a cycle at
    # module import).
    from keel.tools.outcomes._status_view import served_org_name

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
            "keel status                              # see entitlements + scopes",
            "keel components search <topic>           # discover components by intent",
            "keel strategy compose --source-file ...  # author a new strategy",
            "keel strategy checkout <id>              # pull existing strategy into local workspace",
        ],
    }
    # Spec 09: surface the claim outcome so the user sees what moved (CL-4)
    # or what is waiting on their decision (CL-8).
    if info.get("claimed_anon_org"):
        summary["claimed_anon_org"] = info["claimed_anon_org"]
    if info.get("pending_claim"):
        pending = info["pending_claim"]
        summary["pending_claim"] = pending
        summary["next"].insert(
            0,
            "keel auth login --attach-anon            # attach your anonymous workspace to this account",
        )
    later = _later_commands_line()
    if later:
        summary["next"].insert(0, later)
    return summary


def _signed_in_line(who: str, name: str | None, plan: str | None) -> str:
    return f"Signed in with {who}{f': {name} ({plan} plan)' if name else ''}."


def _emit_login(info: dict, fmt: str) -> None:
    """:func:`_login_summary`; at a prompt, one sentence and the commands that come next."""
    summary = _login_summary(info)
    if fmt != "human":
        emit(summary, fmt)
        return
    said = {k: v for k, v in summary.items() if k in ("claimed_anon_org", "pending_claim")}
    click.echo(
        _signed_in_line(
            "your Keel account", summary["org_name"] or summary["org_id"], summary["plan"]
        )
    )
    if summary["tier"] == "live":
        click.echo("It may trade live, within the limits set in the Keel app.")
    if said:
        emit(said, fmt)
    click.echo("\nNext:")
    for line in summary["next"]:
        click.echo(f"  {line}")


def _later_commands_line() -> str | None:
    """The command that makes later commands act as the account just signed in, when they would not: a wallet is set
    up here too, and either it is chosen or nothing is. None when they already do."""
    from keel.config import OWNER_WALLET, load_config

    config = load_config()
    if not config.owner_conflict and config.selected_owner != OWNER_WALLET:
        return None
    return "keel auth use account                    # act as this account; a wallet is set up here too"


_PAIR_NEVER_LIVE = "Signing in with a code never grants live trading. Sign in with --scope live on a machine with a browser."


@click.group(cls=HandWrittenCardGroup)
def auth() -> None:
    """Authenticate with the Keel platform.

    Where no browser opens (SSH, a cloud agent), sign in with a code you
    approve on another device, or with a key from the Keel app's Settings, API
    keys tab. An agent with its own wallet signs in with that instead:

    \b
        keel auth login --pair
        keel auth login --key <your-api-key>
        keel auth wallet
    """


@auth.command()
@click.option(
    "--key",
    help="API key — skip the browser and paste a token (CI / SSH / Codespaces / WSL).",
)
@click.option(
    "--scope",
    type=click.Choice(["base", "live"]),
    default="base",
    show_default=True,
    help="OAuth scope tier. 'live' pre-checks the live-trading consent box.",
)
@click.option(
    "--api-url",
    help="Override Keel API URL (e.g. staging, self-hosted).",
)
@click.option(
    "--attach-anon/--no-attach-anon",
    "attach_anon",
    default=None,
    help=(
        "Attach (or skip attaching) the anonymous workspace to the "
        "signed-in account without prompting. With a deferred claim "
        "pending, resolves it directly — no browser flow."
    ),
)
@click.option(
    "--pair",
    "--no-browser",
    "pair",
    is_flag=True,
    default=False,
    help=(
        "Sign in with a short code approved on another device. The default where no browser "
        "can open (SSH, no display). At a terminal it waits for the approval; in a script or an "
        "agent's shell it answers at once with the link and the code, and running it again "
        "finishes the sign-in. Never grants live trading."
    ),
)
@click.pass_context
def login(
    ctx: click.Context,
    key: str | None,
    scope: str,
    api_url: str | None,
    attach_anon: bool | None,
    pair: bool,
) -> None:
    """Log in to Keel.

    Default: opens a browser, runs the OAuth flow, persists tokens locally.
    Over SSH, or with no display, it shows a code to approve on another device
    instead (--pair). For CI: use --key with a token from
    https://app.usekeel.io/settings?tab=api-keys.
    """
    from keel.auth import browser_login, pair_login, pair_login_in_steps
    from keel.browser_login import browser_can_open

    if pair and key:
        raise click.UsageError("Use --pair or --key, not both.")
    if pair and scope == "live":
        raise click.UsageError(_PAIR_NEVER_LIVE)

    # Spec 09 CL-8: a deferred claim resolves WITHOUT re-running OAuth when
    # the flag is explicit and credentials already exist.
    if attach_anon is not None:
        from keel.anon import is_anon, resolve_pending_claim
        from keel.config import load_file_config

        # The pending claim belongs to the stored login (Q-2579).
        stored = load_file_config()
        if stored.pending_claim and not is_anon(stored):
            result = resolve_pending_claim(attach_anon)
            emit(result or {"pending_claim": None}, _get_format(ctx))
            return

    # Explicit --key wins regardless of mode.
    if key:
        _do_api_key_login(ctx, key, api_url)
        return

    # Agent mode without --key: legacy stdin paste path (back-compat).
    if is_agent_mode() and not pair:
        import sys

        stdin_key = sys.stdin.readline().strip()
        if not stdin_key:
            emit_error(
                {
                    "error": "usage_error",
                    "message": (
                        "No API key on stdin. To sign a person in, run `keel auth login --pair`: it answers "
                        "with a link and a code for them to approve. To use a key, pipe it in or pass --key <token>."
                    ),
                },
                _get_format(ctx),
            )
            ctx.exit(2)
            return
        _do_api_key_login(ctx, stdin_key, api_url)
        return

    # Interactive default: browser-OAuth loopback flow.
    def _confirm_attach(counts):
        # Spec 09 CL-8 TTY prompt, default Y. Only offered on a real
        # terminal — non-TTY runs defer like MCP.
        from keel.anon import _prompt_counts_line

        return click.confirm(
            f"You have {_prompt_counts_line(counts)} in this anonymous "
            "workspace — attach them to your account?",
            default=True,
            err=True,
        )

    import sys as _sys

    interactive = _sys.stdin.isatty() and _sys.stderr.isatty()
    confirm = _confirm_attach if (interactive and attach_anon is None) else None
    if not pair and not browser_can_open():
        if scope == "live":
            raise click.UsageError(f"No browser can open here. {_PAIR_NEVER_LIVE}")
        pair = True
    try:
        if pair and not _sys.stderr.isatty():
            info = pair_login_in_steps(api_url=api_url, attach_decision=attach_anon)
            if info.get("sign_in") == "waiting":
                emit(info, _get_format(ctx))
                return
        elif pair:
            info = pair_login(api_url=api_url, attach_decision=attach_anon, confirm_attach=confirm)
        else:
            info = browser_login(
                api_url=api_url,
                include_live=(scope == "live"),
                attach_decision=attach_anon,
                confirm_attach=confirm,
            )
        _emit_login(info, _get_format(ctx))
    except KeelError as e:
        emit_error(e, _get_format(ctx))
        ctx.exit(e.exit_code)
    except Exception as e:  # noqa: BLE001
        emit_error(e, _get_format(ctx))
        ctx.exit(4)


def _do_api_key_login(ctx: click.Context, key: str, api_url: str | None) -> None:
    """The classic PAT paste path — shared by --key and agent-mode stdin."""
    from keel.auth import store_api_key

    try:
        info = store_api_key(key, api_url=api_url)
        _emit_login(info, _get_format(ctx))
    except KeelError as e:
        emit_error(e, _get_format(ctx))
        ctx.exit(e.exit_code)
    except Exception as e:  # noqa: BLE001
        emit_error(e, _get_format(ctx))
        ctx.exit(4)


@auth.command()
@click.option("--api-url", help="Override Keel API URL (e.g. staging, self-hosted).")
@click.pass_context
def wallet(ctx: click.Context, api_url: str | None) -> None:
    """Sign in with the configured wallet.

    Reads the key from the file KEEL_WALLET_KEY_FILE names, or from
    KEEL_WALLET_KEY. The key is never an argument, and it stays on this
    machine: only a signature is sent. The wallet owns its own workspace,
    separate from any account you are logged in to.
    """
    from keel.auth import credential_view, wallet_login
    from keel.signer import mask_address

    try:
        session = wallet_login(api_url)
        view = credential_view()
        chain, address = session["account"].rsplit(":", 1)
        answer = {
            "signed_in": True,
            "owner": "wallet",
            "address": mask_address(address),
            "network": chain,
            "org_id": session["org_id"],
            # False until the wallet's first saved work creates that workspace.
            "org_created": session["org_created"],
            "expires_at": session["expires_at"],
            "selected": view["owner"] == "wallet",
        }
        if view["owner"] != "wallet":
            answer["next"] = (
                "keel auth use wallet    # act as this wallet; your account login stays stored"
            )
        emit(answer, _get_format(ctx))
    except KeelError as e:
        emit_error(e, _get_format(ctx))
        ctx.exit(e.exit_code)


@auth.command()
@click.argument("owner", type=click.Choice(["account", "wallet"]))
@click.pass_context
def use(ctx: click.Context, owner: str) -> None:
    """Choose which workspace commands act for: your account's or the wallet's.

    KEEL_OWNER overrides this choice for one process.
    """
    import os

    from keel.auth import use_owner
    from keel.config import OWNER_ENV

    use_owner(owner)
    answer = {"owner": owner}
    stated = os.environ.get(OWNER_ENV, "").strip().lower()
    if stated and stated != owner:
        answer["note"] = f"{OWNER_ENV}={stated} is set here and still decides for this shell."
    emit(answer, _get_format(ctx))


@auth.command()
@click.pass_context
def logout(ctx: click.Context) -> None:
    """End this login and clear stored credentials: the login and the wallet session.

    A browser or paired login ends on the server too, with every key it made.
    An API key you pasted in is only removed from this machine.
    """
    from keel.auth import logout as end_login

    emit(end_login(), _get_format(ctx))


@auth.command()
@click.pass_context
def whoami(ctx: click.Context) -> None:
    """Show current identity, org, and plan."""
    from keel.auth import get_identity

    try:
        info = get_identity()
        emit(info, _get_format(ctx))
    except KeelError as e:
        emit_error(e, _get_format(ctx))
        ctx.exit(e.exit_code)


def _status_lines(info: dict) -> list[str]:
    """`keel auth status` at a prompt: who this terminal acts as, and what to run when it cannot act. Every field is in
    ``--format json``; the limits are in `keel status`."""
    from keel.tools.outcomes._status_view import served_org_name

    credential = info["credential"]
    wallet = credential["wallet"]
    lines = []
    if credential.get("choice_required"):
        lines += ["A Keel account and a wallet are both set up here.", credential["choose"]]
    elif info.get("authenticated") is False:
        lines += ["The wallet is not signed in. Run `keel auth wallet`."]
    else:
        org = info.get("org") or {}
        name = served_org_name(org.get("name")) or org.get("id")
        who = "the wallet" if credential["owner"] == "wallet" else "your Keel account"
        lines += [_signed_in_line(who, name, org.get("plan"))]
        lines += [f"Credential: {info['credential_source']} ({credential['selected_by']})."]
    if wallet:
        can = [
            word
            for key, word in (("sign_in", "sign in"), ("pay_x402", "pay"))
            if wallet["can"].get(key)
        ]
        lines += [
            f"Wallet: {wallet['address'] or 'unknown address'}, "
            + (f"can {' and '.join(can)}." if can else "cannot sign here.")
        ]
        if wallet.get("problem"):
            lines += [wallet["problem"]]
    return [
        *lines,
        "Limits and running work: `keel status`. Every field: `keel --format json auth status`.",
    ]


@auth.command()
@click.pass_context
def status(ctx: click.Context) -> None:
    """Show the owner and credential in use, the wallet, and entitlement balances."""
    from keel.auth import get_status

    try:
        info = get_status()
        if _get_format(ctx) == "human":
            click.echo("\n".join(_status_lines(info)))
        else:
            emit(info, _get_format(ctx))
    except KeelError as e:
        emit_error(e, _get_format(ctx))
        ctx.exit(e.exit_code)
