"""`keel_shares_end`: end one share link of any kind, by its id or by the link itself (level 1, tool spec §3.2, T14;
RW-33, round 3b item 14).

`keel_shares_list` names, on every row, the call that ends that link (`end`), but that call was a raw `DELETE` route
that no tool made, so a person who found a link they wanted gone had no way to end it here. This tool makes that
call.

How it finds the call: each kind of link is ended by its own route (`services/account_shares.py`'s `_END_PATHS`:
strategy and backtest `DELETE /v1/share-links/{id}`, live `DELETE /v1/live-share-links/{id}`, paper
`DELETE /v1/paper/share-links/{id}`, study `DELETE /v1/research/shares/{id}`, screen `DELETE /v1/screener-shares/{id}`).
The tool reads the one link (`GET /v1/share-links/{id}`, L1-48, Q-10360: its row of the list, in one read) and sends
that row's own `end` call. Nothing here keeps a second table of end routes: the row the service serves is the one
source, and a row whose `end` is not a `DELETE` of that same link is refused unsent. A service from before that read
(the route absent: a bare 404, never the route's coded `SHARE_LINK_NOT_FOUND`) is read the old way, the account's
list page by page until the id is met; the two reads serve the same row. Drop that path once every service serves
the one read.

- An id, a share link (`https://…/share/<id>?ref=…`) or `share/<id>` is accepted (`_share_ref.share_id_of`).
- A link that is already ended answers so and sends nothing (the call is safe to repeat).
- Ending does not retract what a recipient already opened or copied (`share_create.py`'s sharing model).
- Local only (``Level1("shares", local_only=True)``): the CLI and the local server, never the hosted connector. Its
  gate action, ``sharing.revoke``, is out of the hosted connector's scopes by rule (S-7), so Q-11050 put
  ``keel_shares_list`` on hosted and kept this one off (the hosted list's answer sends the person to the shares page
  instead). It exists only while level 1 is on and the service lists `shares`. It ends only a link the caller's own
  org made: the row it reads is the org's own (``GET /v1/share-links/{id}`` answers ``SHARE_LINK_NOT_FOUND`` for
  another org's link, and then nothing is sent), and it sends only that row's own ``DELETE`` of the same id.

REGISTRATION (the integrator's, `handoffs/R3b-H.md`): the module's line in `OUT/__init__.py::_bootstrap`, its row in
`_tool_classes.py` and in `_annotation_justifications.py` (destructive), and the local tool-count fixtures.
"""

# grounded-in: system/tool_usage.md — a write states what it changed; share_create.py's module docstring (the sharing
# model: a link is public, and ending it does not retract what a recipient copied).

from __future__ import annotations

from typing import Any

from keel.api_path import seg
from keel.errors import KeelError, NotFoundError

from . import register
from ._base import Level1, OutcomeResult, OutcomeTool, ToolContext
from ._share_ref import share_id_of
from .share_create import SHARES_CAPABILITY
from .shares_list import link_line


#: Rows asked for per page of the account's list while looking for the link (the route's own maximum).
PAGE = 100
#: Pages read before the tool stops looking: 2,000 links, newest first. Past that the tool says it did not find the
#: link among them, never that the link does not exist.
MAX_PAGES = 20


#: keel-api's refusal of the one link read for an id the workspace has no link under (``routers/account_shares.py``).
LINK_NOT_FOUND = "SHARE_LINK_NOT_FOUND"


def find_link(client: Any, share_id: str) -> tuple[dict | None, bool]:
    """``(row, looked_through_all)``: the account's row for ``share_id``, from ``GET /v1/share-links/{id}`` (one
    read; ``looked_through_all`` is True). A service without that route answers a bare 404, and is read through
    :func:`_page_for`."""
    try:
        row = client.get(f"/v1/share-links/{seg(share_id)}")
    except NotFoundError as exc:
        detail = exc.detail if isinstance(exc.detail, dict) else {}
        if detail.get("code") == LINK_NOT_FOUND:
            return None, True
        return _page_for(client, share_id)
    if not isinstance(row, dict) or row.get("share_id") != share_id:
        raise KeelError(
            "The share link answer has an unsupported shape.", error_code="invalid_response"
        )
    return row, True


def _page_for(client: Any, share_id: str) -> tuple[dict | None, bool]:
    """The old read: ``GET /v1/share-links`` page by page until the id is met; ``looked_through_all`` is False when
    the tool stopped at :data:`MAX_PAGES` with pages left."""
    cursor = None
    for _ in range(MAX_PAGES):
        params: dict[str, Any] = {"limit": PAGE}
        if cursor:
            params["cursor"] = cursor
        answer = client.get("/v1/share-links", **params)
        rows = answer.get("data") if isinstance(answer, dict) else None
        if not isinstance(rows, list):
            raise KeelError(
                "The share links answer has an unsupported shape.", error_code="invalid_response"
            )
        for row in rows:
            if isinstance(row, dict) and row.get("share_id") == share_id:
                return row, True
        cursor = answer.get("next_cursor")
        if not cursor:
            return None, True
    return None, False


def _end_path(row: dict, share_id: str) -> str:
    """The row's own end call, as a path; refused when it is not a ``DELETE`` of this same link."""
    end = row.get("end") if isinstance(row.get("end"), dict) else {}
    path = end.get("path")
    if (
        str(end.get("method") or "").upper() != "DELETE"
        or not isinstance(path, str)
        or not path.startswith("/v1/")
        or not path.endswith("/" + seg(share_id))
    ):
        raise KeelError(
            f"Keel's list names no end call for the share link {share_id} that this tool can make; nothing was "
            "sent.",
            error_code="unexpected_response",
        )
    return path


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    given = args.get("share_id")
    share_id = share_id_of(given) if isinstance(given, str) else given
    if not isinstance(share_id, str) or not share_id.strip() or "/" in share_id:
        raise KeelError(
            "Pass the share link, or its id, as `share_id`; nothing was ended.",
            error_code="invalid_arguments",
            exit_code=2,
            suggestion="keel_shares_list lists this workspace's links with their ids.",
        )
    share_id = share_id.strip()
    client = ctx.get_client()
    row, looked_through_all = find_link(client, share_id)
    if row is None:
        where = (
            "this workspace's share links"
            if looked_through_all
            else f"this workspace's newest {PAGE * MAX_PAGES} share links"
        )
        raise NotFoundError(
            f"There is no share link {share_id} in {where}; nothing was ended.",
            suggestion="keel_shares_list lists this workspace's links with their ids.",
        )
    kind = row.get("kind")
    if row.get("state") == "ended":
        line = link_line(row)
        return OutcomeResult(
            extra={
                "share_id": share_id,
                "kind": kind,
                "target": row.get("target"),
                "state": "ended",
                "ended_now": False,
                "view": {
                    "kind": "shares",
                    "markdown": f"This link was already ended; nothing was sent.\n{line}",
                },
            }
        )
    path = _end_path(row, share_id)
    client.delete(path)
    ended = {**row, "state": "ended"}
    target = row.get("target") if isinstance(row.get("target"), dict) else {}
    name = target.get("name") or target.get("id") or share_id
    return OutcomeResult(
        extra={
            "share_id": share_id,
            "kind": kind,
            "target": row.get("target"),
            "state": "ended",
            "ended_now": True,
            "view": {
                "kind": "shares",
                "markdown": "\n".join(
                    [
                        f"Ended the share link to {name}: it no longer opens.",
                        "What a recipient already opened or copied stays theirs.",
                        f"{ended.get('url') or share_id}",
                    ]
                ),
            },
        }
    )


INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["share_id"],
    "properties": {
        "share_id": {
            "type": "string",
            "x-cli-positional": True,
            "description": (
                "The link to end: its id, or the share link itself (`https://…/share/<id>`). On the command line an "
                "id that begins with `-` goes after `--`."
            ),
        },
    },
}

DESCRIPTION = (
    "End one share link this workspace made, of any kind (strategy, backtest, live run, paper run, study, screen), "
    "by its id or by the link itself: the link stops opening. What a recipient already opened or copied stays "
    "theirs. A link already ended is answered as ended and nothing is sent. `keel_shares_list` lists the links."
)

TOOL = register(
    OutcomeTool(
        name="keel_shares_end",
        cli_path=("share", "end"),
        toolset="share",
        description=DESCRIPTION,
        input_schema=INPUT_SCHEMA,
        annotations={
            "title": "End Share Link",
            "readOnlyHint": False,
            "destructiveHint": True,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        handler=_handler,
        required_action="sharing.revoke",
        confirm_in_cli=True,
        # Exists only while level 1 is on and the service lists `shares`; never on the hosted connector: its
        # sharing.revoke is out of the connector set by rule (S-7, Q-11050).
        level1=Level1(SHARES_CAPABILITY, local_only=True),
    )
)
