"""Read an existing screen result through the shared API envelope."""

# grounded-in: reference/screener.md; reference/view_language.md;
# system/tool_usage.md — stored evidence, exact preview pins, separate views.

from keel.api_path import seg
from keel.errors import KeelError

from . import register
from ._base import OutcomeTool, present_choice, present_param_schema
from ._screener_commands import NOT_RUN_CODES, _with_refusals, refusal_code
from ._screener_view import (
    SUBJECT,
    VIEW,
    build_result,
    invalid,
    paged_properties,
    read_envelope,
    read_rows,
)


DESCRIPTION = (
    "Show a screen's latest completed run without starting one: outputs ranked at the last "
    "closed bar, the coins its view passes, those that entered or left, and one series; a "
    "backtest is `keel_backtest_summarize`. Pass `strategy_id`, `run_id` or a published "
    "`share_id`; with none, your newest run. `view` previews control values without saving; "
    "`include_view_source=true` adds the saved view source and revision for "
    "`keel_screener_view_set`."
)

#: Level 1, the hosted connector (the copy every account is served, QD-115): one text for every host
#: (agent-surface-quality spec 01 §3, lane K3; ASQ-18). It says the person's question, when the tool applies and
#: what it is not for, and keeps every name the reviewed copies carry. Each line's source: handoffs/K3.md.
_LISTED_LEVEL1_SCREENER_VIEW = (
    "Shows a screen's latest results without running it: its outputs ranked at the last closed bar, from "
    "its newest completed run or one still in flight. Use this when the person asks to see a screen "
    "again, to rank it by another output or the other way round (`ranked_by`, `order`), or for the next "
    "page of rows; none of these starts a run or uses the allowance. `strategy_id`, `run_id` or a "
    "published `share_id` names the screen; with none, the account's newest run. `view` previews control "
    "values without saving. Not for a fresh ranking (`keel_screener_run`) or a backtest's result "
    "(`keel_backtest_summarize`). `include_view_source=true` adds the saved view and its revision for "
    "`keel_screener_view_set`."
)

REQUIRED_ACTION = "backtest.screener.read"


def view_source(client, sid):
    """The saved view source, its revision and the recent revisions.

    Read from GET /views, which needs no run: a screen that has never run
    still has a view (Keel's default, revision 0) to edit (contract 4).
    """
    stored = client.get(f"/v1/screeners/{seg(str(sid))}/views")
    history = client.get(f"/v1/screeners/{seg(str(sid))}/views/revisions")
    return {
        "strategy_id": sid,
        "source": stored.get("source"),
        "revision": stored.get("revision", 0),
        "persisted": stored.get("persisted", False),
        # Earlier revisions `keel_screener_view_set(revert_to=…)` restores:
        # numbers and dates only (who saved each is not the agent's to read).
        "revisions": [
            {
                "revision": r.get("revision"),
                "saved_at": r.get("updated_at"),
                "label": r.get("label"),
                "origin": r.get("origin"),
            }
            for r in (history if isinstance(history, list) else [])[:10]
        ],
    }


def _shared_view_source_refusal(share_id):
    """Q-8399: the view source of a screen shared with the caller is its owner's, and the answer says so.

    Until this arm the refusal was the unsaved-source one ("pass its strategy_id (a run of an unsaved source has no
    saved view)"), which is wrong for a share and names nothing to do next: an agent that had listed a followed
    screen and viewed it asked for its view source, was told that, tried once more and stopped (prod, 2026-11-19).
    The way forward is the person's own copy. On a host that is `keel_strategy_fork` with the share's id (Q-8395,
    founder 2026-11-24: a host's agent copies a screen through the fork tool; until then a host had no copy and
    this pointed at the screen's page in the app); the CLI has `keel screener copy`."""
    from keel.surface import current_surface

    from ._toolsets import is_listed_profile

    err = KeelError(
        "This screen is shared with you, so its view source is its owner's and is not read here. "
        "A copy of the screen is yours: its view can be read and changed.",
        error_code="invalid_arguments",
        exit_code=2,
    )
    # 3C-17: every MCP surface (the local server too, J06) copies through `keel_strategy_fork`, with it as the next
    # call; the CLI (and direct library use) is given its command.
    if is_listed_profile() or current_surface() in ("local-mcp", "hosted-mcp"):
        err.suggestion = (
            f'`keel_strategy_fork(source="{share_id}")` makes the user their own copy; then call this again with '
            "the copy's strategy_id."
        )
        err.recovery_tool = "keel_strategy_fork"
        err.recovery_tool_args = {"source": share_id}
    else:
        # Round 3b item 14 (Q-9644's class): an id that begins with "-" is read as an option unless it follows "--".
        copy_id = f"-- {share_id}" if str(share_id).startswith("-") else share_id
        err.suggestion = f"Copy it with `keel screener copy {copy_id}`, then call this again with the copy's strategy_id."
    raise err


def _handler(args, ctx):
    size = "receipt" if present_choice(args) == "receipt" else "view"
    try:
        envelope = read_envelope(args, ctx)
        # Level 1 (T20): the page of rows the caller asked for, and the meter. None while level 1 is off.
        result = build_result(envelope, ctx, size=size, page=read_rows(envelope, args, ctx))
    except KeelError as err:
        # A screen that has not run yet still has a view to edit: the
        # refusal carries its source and revision when they were asked for.
        if (
            args.get("include_view_source")
            and args.get("strategy_id")
            and refusal_code(err) in NOT_RUN_CODES
        ):
            detail = err.detail if isinstance(getattr(err, "detail", None), dict) else {}
            try:
                source = view_source(ctx.get_client(), args["strategy_id"])
            except KeelError:
                source = None  # the refusal itself is the answer; never mask it
            if source is not None:
                err.detail = {**detail, "code": refusal_code(err), "view_source": source}
        raise
    if args.get("include_view_source"):
        sid = args.get("strategy_id") or (result.extra.get("screener") or {}).get("strategy_id")
        if not sid and args.get("share_id"):
            _shared_view_source_refusal(str(args["share_id"]))
        if not sid:
            invalid(
                "include_view_source needs a saved screen: pass its strategy_id "
                "(a run of an unsaved source has no saved view)."
            )
        result.extra["view_source"] = view_source(ctx.get_client(), sid)
    return result


INCLUDE_VIEW_SOURCE = {
    "type": "boolean",
    "default": False,
    "description": (
        "Also return the saved view source and its revision (a saved screen only), "
        "to edit with keel_screener_view_set."
    ),
}
PROPERTIES = {
    **SUBJECT,
    "view": VIEW,
    "include_view_source": INCLUDE_VIEW_SOURCE,
    "present": present_param_schema("`view`"),
    # Level 1 (T20): `cursor`, published only while the caller's service lists `screens` (lane D1's switch).
    **paged_properties(),
}


TOOL = register(
    OutcomeTool(
        name="keel_screener_view",
        listed_level1_description=_LISTED_LEVEL1_SCREENER_VIEW,
        level1_description=_LISTED_LEVEL1_SCREENER_VIEW,
        cli_path=("screener", "view"),
        toolset="read-only",
        description=DESCRIPTION,
        input_schema={"type": "object", "properties": PROPERTIES},
        annotations={
            "title": "Show Screen Results",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        handler=_with_refusals(_handler, screen=True),
        required_action=REQUIRED_ACTION,
    )
)
