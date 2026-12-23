"""`keel_shares_list`: the account's share links, of every kind (level 1, tool spec T14; lane S2).

A link could be ended, but not found: links were listed per strategy, per deployment and per study, and nowhere
for the account. This reads keel-api's `GET /v1/share-links`: every link the workspace made (strategy, backtest,
live run, paper run, study, screen), newest first, with what it points at, when it was made, its expiry, whether it
is ended, and the call that ends it.

- A read: nothing is published, changed or ended here. `keel_share_create` publishes; `keel_shares_end` ends a
  link (each row's `end` is the service's route that tool makes; round 3b item 14).
- Hosted since Q-11050 (it was ``local_only``, tool spec §3.2): the CLI, the local server and the hosted connector
  (``_toolsets.LISTED_LEVEL1_TOOLS``; on hosted, for a caller served the new definitions). It exists only while
  level 1 is on and the service lists `shares`. Its route checks ``sharing.read``, which the connector holds.
  ``keel_shares_end`` is local only (``sharing.revoke`` is out of the connector set, S-7), so on hosted the answer's
  last line names the shares page in the Keel web app instead of that tool, and the hosted copy names no end call.
- Paged: 25 a page; `cursor` is the `next_cursor` of the answer before.

REGISTRATION (the coordinator's, `handoffs/S2.md` §6): the module's line in `OUT/__init__.py::_bootstrap` and its
row in `_tool_classes.py`. `shares` is a capability `_toolsets.LEVEL1_CAPABILITIES` knows, so the import is safe;
until keel-api's `/v1/me` lists it for a caller, the tool does not exist for that caller.
"""

# grounded-in: system/tool_usage.md — a read returns stored state and changes nothing; share_create.py's module
# docstring (the sharing model: a link is public, and ending it does not retract what a recipient copied).

from __future__ import annotations

from typing import Any

from keel.errors import KeelError

from . import register
from ._base import Level1, OutcomeResult, OutcomeTool, ToolContext
from .share_create import SHARES_CAPABILITY


PAGE = 25

_KIND_WORDS = {
    "strategy": "strategy",
    "backtest": "backtest",
    "live": "live run",
    "paper": "paper run",
    "study": "study",
    "screener": "screen",
}
_STATE_WORDS = {"active": "active", "expired": "expired", "ended": "ended"}


def _day(value: Any) -> str | None:
    """`2026-12-14` from an ISO instant; None when there is none."""
    return value[:10] if isinstance(value, str) and len(value) >= 10 else None


def link_line(link: dict) -> str:
    """One link as a person reads it: its kind and target, its state, its dates, its link."""
    target = link.get("target") if isinstance(link.get("target"), dict) else {}
    kind = _KIND_WORDS.get(str(link.get("kind")), str(link.get("kind")))
    name = target.get("name") or target.get("id") or "—"
    state = _STATE_WORDS.get(str(link.get("state")), str(link.get("state")))
    parts = [f"{kind}: {name}", state, f"made {_day(link.get('created_at')) or '—'}"]
    if link.get("state") == "ended":
        parts.append(f"ended {_day(link.get('ended_at')) or '—'}")
    elif link.get("expires_at"):
        parts.append(f"expires {_day(link['expires_at'])}")
    else:
        parts.append("no expiry")
    return " · ".join(parts) + f" · {link.get('url') or link.get('share_id')}"


def on_share_root(link: Any, ctx: ToolContext) -> Any:
    """3D-25: a listed link's ``url`` on the share root ``keel_share_create`` answers on this surface
    (``open_in_app.share_root``: ``KEEL_SHARE_URL_ROOT`` where it is set, else the app's ``/share``), so one share
    has one link. keel-api builds the url from its own app base (``{app}/share/{share_id}``), which on hosted staging
    is the tailnet app while the create answers the public staging root. A url that is not a ``/share/{share_id}``
    page is left as served."""
    if not isinstance(link, dict):
        return link
    share_id, url = link.get("share_id"), link.get("url")
    if not isinstance(share_id, str) or not share_id or not isinstance(url, str):
        return link
    if not url.rstrip("/").endswith(f"/share/{share_id}"):
        return link
    from .open_in_app import app_url_for

    return {**link, "url": app_url_for("share", share_id, ctx)}


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    params: dict[str, Any] = {"limit": PAGE}
    if args.get("cursor"):
        params["cursor"] = args["cursor"]
    answer = ctx.get_client().get("/v1/share-links", **params)
    links = answer.get("data") if isinstance(answer, dict) else None
    if not isinstance(links, list):
        raise KeelError(
            "The share links answer has an unsupported shape.", error_code="invalid_response"
        )
    next_cursor = answer.get("next_cursor")
    links = [on_share_root(link, ctx) for link in links]
    lines = [link_line(link) for link in links if isinstance(link, dict)]
    if not lines:
        lines = ["No share links." if not args.get("cursor") else "No more share links."]
    active = sum(1 for link in links if isinstance(link, dict) and link.get("state") == "active")
    head = f"{len(links)} share link{'' if len(links) == 1 else 's'} on this page, {active} active."
    # RW-33 (round 3b item 14): a link is ended by `keel_shares_end` on the CLI and the local server; on hosted, where it
    # is not served (Q-11050), on the shares page. Each row's `end` stays the service's route for it.
    from ._toolsets import local_tools_registered

    end_line = (
        'keel_shares_end(share_id="…") ends one by its id or its link; what a recipient already copied stays theirs.'
        if local_tools_registered()
        else HOSTED_END_LINE  # Q-11050: keel_shares_end is local only, never on hosted
    )
    tail = ([f'More: keel_shares_list with cursor="{next_cursor}".'] if next_cursor else []) + [
        end_line
    ]
    return OutcomeResult(
        extra={
            "links": links,
            "next_cursor": next_cursor,
            "view": {"kind": "shares", "markdown": "\n".join([head, *lines, *tail])},
        }
    )


INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "cursor": {
            "type": "string",
            "description": "The next page: the `next_cursor` of the answer before. Without it, the newest 25.",
        },
    },
}

#: The hosted copy (Q-11050): the same facts in fewer words, for the hosted description budget. No end call: on hosted
#: a link is ended on the shares page (the answer says so), since keel_shares_end is local only.
#: agent-surface-quality (spec 01 §3, lane K1): the hosted copy says when the tool applies and what it is not for.
LISTED_DESCRIPTION = (
    "This workspace's share links of every kind (strategy, backtest, live run, paper run, study, screen), "
    "newest first, 25 a page: what each points at, its dates and whether it is ended. Use this when the "
    "person asks what they have shared or looks for a link to end. Not for making a link "
    "(`keel_share_create`). A read."
)

#: The CLI and the local server read the same text (ASQ-18), then the fact that is theirs: each link's end call
#: (`keel_shares_end` is not on the hosted connector).
DESCRIPTION = LISTED_DESCRIPTION + " Each has the call that ends it; `cursor` reads the next page."

#: The answer's last line where ``keel_shares_end`` is not served (the hosted connector): the shares page ends a link.
HOSTED_END_LINE = (
    "A link is ended on the shares page in the Keel web app (/share-links); what a recipient already copied stays "
    "theirs."
)

TOOL = register(
    OutcomeTool(
        name="keel_shares_list",
        cli_path=("share", "list"),
        toolset="share",
        description=DESCRIPTION,
        listed_description=LISTED_DESCRIPTION,
        input_schema=INPUT_SCHEMA,
        listed_input_schema={"type": "object", "properties": {"cursor": {"type": "string"}}},
        annotations={
            "title": "List Share Links",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        handler=_handler,
        required_action="sharing.read",
        # Exists only while level 1 is on and the service lists `shares`; hosted through LISTED_LEVEL1_TOOLS (Q-11050).
        level1=Level1(SHARES_CAPABILITY),
    )
)
