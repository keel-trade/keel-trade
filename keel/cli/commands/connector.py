"""``keel connector token``: a token for the hosted connector, with no browser."""

from __future__ import annotations

import json

import click


@click.group()
def connector() -> None:
    """The hosted connector with no browser (CI, a server, another company's API).

    \b
    The hosted connector (https://mcp.usekeel.io/mcp) takes a one-hour token.
    Create a connector key in the Keel app (Settings, API keys, "Hosted
    connector"), export it as KEEL_CONNECTOR_KEY, then:

    \b
        keel connector token
    """


@connector.command()
@click.option(
    "--header",
    "as_header",
    is_flag=True,
    help='Print {"Authorization": "Bearer <token>"}, for Claude Code\'s headersHelper and '
    "Codex's http_headers_helper.",
)
@click.option(
    "--fresh",
    is_flag=True,
    help="Ask Keel for a new token even if the remembered one is still good.",
)
@click.option(
    "--api-url",
    help="Keel API address (default: KEEL_API_URL, else Keel's own). https only; the stored "
    "login's address is never used for a connector key.",
)
@click.option(
    "--resource",
    help="The hosted connector the token is for (default: KEEL_CONNECTOR_RESOURCE, else Keel's "
    "hosted connector). Needed with any API address that is not Keel's own.",
)
@click.pass_context
def token(
    ctx: click.Context, as_header: bool, fresh: bool, api_url: str | None, resource: str | None
) -> None:
    """Print a one-hour token for the hosted connector, and nothing else.

    Reads the connector key from KEEL_CONNECTOR_KEY. The token is remembered in
    ~/.keel (an owner-only file) for at most one hour and reused until five
    minutes before it ends, so running this on every connection asks Keel about
    once an hour. An error is one line on standard error, with exit code 1 and
    nothing on standard output.

    The command checks that the answer reads as a token for the hosted
    connector, but it cannot verify the token's signature (it holds no key for
    that): the hosted connector does, when the token is used. Send the key only
    to an address you trust.

    \b
        claude mcp add --transport http --scope user keel https://mcp.usekeel.io/mcp \\
          --header "Authorization: Bearer $(keel connector token)"
    """
    from keel import connector as connector_module
    from keel.connector import ConnectorTokenError, authorization_header

    try:
        value = connector_module.connector_token(api_url=api_url, fresh=fresh, resource=resource)
    except ConnectorTokenError as exc:
        click.echo(f"keel connector token: {exc}", err=True)
        ctx.exit(exc.exit_code)
        return
    except Exception as exc:  # noqa: BLE001 — a helper's output is parsed: one line, never a traceback
        click.echo(f"keel connector token: unexpected error ({type(exc).__name__}).", err=True)
        ctx.exit(1)
        return
    click.echo(json.dumps(authorization_header(value)) if as_header else value)
