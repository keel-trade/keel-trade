"""`keel live limits` and `keel live terms`: what an account's owner does before an agent trades live.

A wallet owner does both here. keel-api refuses the two writes to an API key or a CLI login
(``owner_credential_required``); a person does them in the Keel web app, on the Agents page. Terminal only, never an
MCP tool: an agent that trades under a limit is not offered the call that raises it. The calls are ``keel.live_owner``.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

import click

from keel.errors import KeelError
from keel.live_owner import LIVE_ACTIONS, accept_terms, current_terms, live_limits, set_live_limit
from keel.output import emit, emit_error
from keel.tools.outcomes._cli_adapter import HandWrittenCardGroup


def _client():
    from keel.client import KeelClient

    return KeelClient()


def _run(ctx: click.Context, call) -> None:
    """Print what ``call`` returns, or its refusal with the refusal's exit code."""
    from keel.cli.main import _get_format  # main imports this module

    try:
        answer: Any = call(_client())
    except KeelError as e:
        emit_error(e, _get_format(ctx))
        ctx.exit(e.exit_code)
    emit(answer, _get_format(ctx))


def _usd(_ctx: click.Context, _param: click.Parameter, value: str) -> str:
    try:
        usd = Decimal(value)
    except InvalidOperation:
        usd = None
    if usd is None or not usd.is_finite() or usd < 0:
        raise click.BadParameter(f"{value!r} is not a dollar amount, for example 500.")
    return f"{usd:f}"


@click.group(cls=HandWrittenCardGroup, invoke_without_command=True)
@click.pass_context
def limits(ctx: click.Context) -> None:
    """The live trading limits for API keys, CLI logins and agents. Alone: show them."""
    if ctx.invoked_subcommand is None:
        ctx.invoke(limits_show)


@limits.command("show")
@click.pass_context
def limits_show(ctx: click.Context) -> None:
    """Show the limits that apply. None means nothing may start live from here."""
    _run(ctx, live_limits)


@limits.command("set")
@click.option(
    "--max-usd",
    required=True,
    callback=_usd,
    help="The most all live strategies may hold together, in US dollars, leverage included.",
)
@click.option(
    "--days",
    type=click.IntRange(1, 3650),
    required=True,
    help="Days from now until the limit ends. Nothing new starts after that.",
)
@click.option(
    "--allow",
    "actions",
    type=click.Choice(LIVE_ACTIONS),
    multiple=True,
    help="Repeat for each action to permit. Default: all of them. Pausing and stopping always work.",
)
@click.option(
    "--key",
    "credential_id",
    help="Set the limit of one API key (its credential id) instead of the whole organization's.",
)
@click.pass_context
def limits_set(
    ctx: click.Context,
    max_usd: str,
    days: int,
    actions: tuple[str, ...],
    credential_id: str | None,
) -> None:
    """Set or replace a live trading limit. For the account's owner: a signed-in wallet."""
    ends = datetime.now(timezone.utc) + timedelta(days=days)
    _run(
        ctx,
        lambda client: set_live_limit(
            client,
            max_notional_usd=max_usd,
            expires_at=ends,
            permitted_actions=actions or LIVE_ACTIONS,
            credential_id=credential_id,
        ),
    )


@click.group(cls=HandWrittenCardGroup, invoke_without_command=True)
@click.pass_context
def terms(ctx: click.Context) -> None:
    """The terms a live start from here needs. Alone: show them."""
    if ctx.invoked_subcommand is None:
        ctx.invoke(terms_show)


@terms.command("show")
@click.pass_context
def terms_show(ctx: click.Context) -> None:
    """Show the current terms, their version and whether they are accepted."""
    _run(ctx, current_terms)


@terms.command("accept")
@click.option(
    "--version",
    "terms_version",
    required=True,
    help="The terms_version you read in `keel live terms show`. Any other is refused, unsigned.",
)
@click.pass_context
def terms_accept(ctx: click.Context, terms_version: str) -> None:
    """Accept the terms you read, with the owner wallet's signature."""
    _run(ctx, lambda client: accept_terms(client, terms_version=terms_version))
