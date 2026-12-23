"""`keel_strategy_fork` — fork a strategy by id or share-link id.

Replaces: `sharing_fork`, `sharing_fork_by_id`, and the write portion of
`strategy_import_share`.

The single positional `source` arg auto-detects: values that look like a
Keel strategy id (`str_*`) hit `POST /v1/strategies/{id}/fork`; everything
else is treated as a share-link id and goes through
`POST /v1/strategies/fork-with-edits`. An id no strategy share link has is
read as a screen's share id (Keel's screens, a screen shared with the caller)
and copied through `POST /public/screener-shares/{id}/fork` (Q-8395: a host
lists no other copy tool, and the founder ruled on 2026-11-24 that a copy is
this tool's work, "it should use fork and same approach there").

A copy is fitted to the caller's plan in one call (Q-8395, founder 2026-11-24,
replacing D-40's refuse-then-repeat for copies): `narrow_to_plan` defaults to
true here, so a screen over the plan's coins per screen is copied with the
most traded coins the plan covers, and the result says what was kept and which
plans screen more (`plan_narrowed_notice`, keel-api's own words). False keeps
the refusal.

`description` (optional, ≤2000 chars) is the fork's thesis in the user's
own words, written onto the NEW strategy through the update endpoint after
the fork (the fork endpoints take no description) and shown on its
strategy page (Q-1617). Never the conversation — the thesis only.

Do NOT use to compose a new strategy from scratch — call `keel_strategy_compose`.
"""

from __future__ import annotations

from typing import Any

from keel.api_path import seg
from keel.errors import KeelError, NotFoundError

from . import register
from ._base import (
    STRATEGY_NAME_FACT,
    OutcomeResult,
    OutcomeTool,
    ToolContext,
    listed_schema,
    present_choice,
    present_param_schema,
)
from ._plan_fit import COPY_NARROW_PARAM, apply_narrow_recovery, narrow_asked, narrowed_fields
from ._screener_commands import screen_copy_next


#: This tool's `present` default, as its parameter description states it.
PRESENT_DEFAULT = "`view`"

#: keel-api's code for "no shared screen has this id" (`screeners.copy.REFUSAL_WORDS`).
SCREEN_SHARE_NOT_FOUND = "SCREENER_SHARE_NOT_FOUND"


def _looks_like_strategy_id(value: str) -> bool:
    return value.startswith("str_")


def copy_shared_screen(client: Any, share_id: str, body: dict[str, Any]) -> dict[str, Any] | None:
    """The caller's own copy of a shared screen, or ``None`` when no shared screen has this id.

    A screen's share id is its own key (Keel's screens and a followed screen: the `share_id` `keel_screener_list`
    and `keel_screener_view` give); the strategy share-link route does not know it. The route takes a name and
    `narrow_to_plan` and nothing else (`ForkScreenerRequest` is closed). Any refusal but "no such shared screen"
    is the caller's answer and is raised as served."""
    payload = {k: body[k] for k in ("name", "narrow_to_plan") if k in body}
    try:
        return client.post(f"/public/screener-shares/{seg(share_id)}/fork", json=payload)
    except KeelError as e:
        detail = e.detail if isinstance(getattr(e, "detail", None), dict) else {}
        if detail.get("code") == SCREEN_SHARE_NOT_FOUND:
            return None
        raise


def fork_note(result: Any, *, source: str) -> dict[str, Any] | None:
    """`{parent_strategy_id}` exactly when the caller forked its OWN org's
    strategy (spec 03 §2.9, R-2), else None.

    The condition is the org, never the id shape: `/fork` admits ANY org's
    PUBLIC strategy by `str_` id, so "a `str_` fork succeeded" says nothing
    about ownership. keel-api's `source_org_id` beside the new strategy's
    `org_id` is the one fact; a response without both (an older keel-api,
    the share-link path) carries no note — never a guess.

    Spec 03 §2.9 also named a `parent_name`; keel-api's
    `ForkStrategyResponse` carries no source name (only `source_org_id`), so
    that key could only ever be `null` — a field that is always empty reads
    as a fact about the parent. It is not emitted (review 2 #4).
    """
    if not _looks_like_strategy_id(source) or not isinstance(result, dict):
        return None
    source_org, target_org = result.get("source_org_id"), result.get("org_id")
    if not isinstance(source_org, str) or not source_org or source_org != target_org:
        return None
    return {"parent_strategy_id": source}


def fork_next(note: dict[str, Any]) -> str:
    """Spec 02 §2.4 #1(g): a fact, then the call — the phrase "a version,
    not a fork" is the one spec 01 §7 pins."""
    parent = note.get("parent_strategy_id")
    return (
        f'This is your own strategy — a new version is keel_strategy_compose(strategy_id="{parent}"); '
        "this fork is a separate copy. A variant is a version, not a fork."
    )


#: What a fork never takes from its source: it starts as one version, and the source keeps its own
#: history (``strategy_registry.fork.fork_strategy`` writes one strategy row and one commit).
NOT_CARRIED: tuple[str, ...] = ("earlier versions", "backtests", "studies", "books", "notes")


def fork_family_fields(client: Any, new_sid: Any, carried: dict[str, Any]) -> dict[str, Any]:
    """Which family a fork is in, and what it carried from its source (level 1, T18).

    The family is derivation and nothing else (lane C4's card of the new strategy, ``POST /v1/get``): a
    fork of the account's own strategy joins its family; a fork from the library, a share or another
    account's public strategy starts a new family that records its source. ``carried`` is what the fork
    route answered about the source. Only when level 1 is on and the service lists ``find``; ``{}``
    otherwise. Advisory: the fork has happened, so a failed read is said under ``family_error``."""
    from ._toolsets import level1_on

    if not new_sid or not (level1_on() and level1_on("find")):
        return {}
    from .strategy_get import graph_card

    try:
        card = graph_card(client, str(new_sid))
    except KeelError as e:
        return {"family_error": f"The fork's family was not read ({e})."}
    if card.get("found") is False:
        return {"family_error": str(card.get("detail") or f"{new_sid} was not found.")}
    family = card.get("family")
    return {
        "family": {
            "ref": family,
            # A family named after the fork itself is a new one: its source is outside the account's tree.
            "new": family == f"fam:{new_sid}",
            "forked_from": card.get("forked_from"),
            "library": card.get("library"),
        },
        "carried": {k: v for k, v in carried.items() if v is not None},
        "not_carried": list(NOT_CARRIED),
    }


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    source: str = (args.get("source") or "").strip()
    if not source:
        raise KeelError(
            "Missing required `source` (strategy_id or share_id).",
            error_code="missing_source",
            exit_code=2,
            suggestion=(
                "Pass `source=str_abc` to fork an existing strategy, OR "
                "`source=<share_link_id>` from a `keel://share/<id>` URL. "
                "Find ids via `keel_strategy_search`."
            ),
        )

    name: str | None = args.get("name")
    target_workspace_id: str | None = args.get("target_workspace_id")

    client = ctx.get_client()
    #: The source was a screen's share id: the copy is a screen, read and run by the screen tools.
    shared_screen = False

    body: dict[str, Any] = {}
    if name:
        body["name"] = name
    if target_workspace_id:
        body["target_workspace_id"] = target_workspace_id
    if narrow_asked(args):
        # A screen over the plan's coins per screen (spec 02 §C4.3a): the copy's first version keeps the most
        # traded coins the plan covers. On unless the call says false (Q-8395); a strategy carries no coin cap, so
        # keel-api reads it for a screen and for nothing else.
        body["narrow_to_plan"] = True
    # The call as it was made, default included: a coin-cap refusal's "same call, narrowed" is the next step only
    # for a call that said false. A copy that asked and was still refused has no such step to repeat.
    asked = {**args, "narrow_to_plan": narrow_asked(args)}

    if _looks_like_strategy_id(source):
        try:
            # Always send an object body (even if empty). The
            # /v1/strategies/{id}/fork endpoint requires a JSON body
            # (ForkStrategyRequest); passing `None` causes the API to
            # 422 with `Field required` since the body is missing
            # entirely. {} is accepted (all fields optional).
            result = client.post(f"/v1/strategies/{seg(source)}/fork", json=body)
        except KeelError as e:
            apply_narrow_recovery(e, "keel_strategy_fork", asked)
            raise
        except Exception as e:  # noqa: BLE001
            raise KeelError(
                f"Failed to fork strategy {source}: {e}",
                suggestion=(
                    "Verify the strategy id is correct + you have read access "
                    "(`keel_strategy_get {source}`). If the source strategy "
                    "is in another org, you need a share link instead — "
                    "pass `source=<share_link_id>`."
                ),
            )
    else:
        # share-id path: fork-with-edits
        try:
            # `ForkWithEditsRequest` keys the link by `share_id` — the share
            # link's own primary key. /fork calls the same id `share_link_id`;
            # sending that name here 422'd every share-link fork (Q-1621).
            payload = dict(body)
            payload["share_id"] = source
            result = client.post("/v1/strategies/fork-with-edits", json=payload)
        except NotFoundError as not_a_strategy_share:
            # No strategy share link has this id. A screen's share id is a different key with its own route
            # (Q-8395), tried second so a strategy share link's fork sends exactly what it sent before.
            try:
                result = copy_shared_screen(client, source, body)
            except KeelError as e:
                apply_narrow_recovery(e, "keel_strategy_fork", asked)
                raise
            except Exception as e:  # noqa: BLE001
                raise KeelError(
                    f"Failed to copy shared screen {source}: {e}",
                    suggestion="Verify the screen's share id; `keel_screener_view` reads a shared screen by it.",
                )
            if result is None:
                # Neither key space knows the id. keel-api answers a shared screen whose owner hides its
                # source the same way it answers an unknown id, so the words cover both.
                raise NotFoundError(
                    f"No strategy share link has the id {source}, and no shared screen with its source shown does.",
                    suggestion=(
                        "Verify the id: a strategy's is the token in its `usekeel.io/share/<id>` URL, a "
                        "screen's is the `share_id` `keel_screener_list` gives. A shared screen whose owner "
                        "hides its source is read with `keel_screener_view` and cannot be copied."
                    ),
                ) from not_a_strategy_share
            shared_screen = True
        except KeelError as e:
            apply_narrow_recovery(e, "keel_strategy_fork", asked)
            raise
        except Exception as e:  # noqa: BLE001
            raise KeelError(
                f"Failed to fork share {source}: {e}",
                suggestion=(
                    "Verify the share link is still valid and not expired. "
                    "Share links can also be revoked by the creator. If you "
                    "have a strategy id instead, pass it as `source=str_...`."
                ),
            )

    new_sid = result.get("strategy_id") or result.get("id")
    extra: dict[str, Any] = {
        "strategy_id": new_sid,
        "parent": source,
    }
    if target_workspace_id:
        # What was applied, as keel-api reports it (Q-2270: the share route
        # used to drop the workspace without a word).
        extra["workspace_id"] = result.get("workspace_id")
    extra.update(narrowed_fields(result))
    note = fork_note(result, source=source)
    if note is not None:
        extra["fork_note"] = note
        extra["next"] = fork_next(note)
    if shared_screen:
        extra["next"] = screen_copy_next(result, new_sid)
    else:
        # Level 1 (RW-52; round 3b item 22; Q-10684): the backtest of the copy, and the paper slots. A copied screen
        # is run, never started on paper: its `next` says how.
        from ._handoff import fork_next_call

        nxt, slots = fork_next_call(ctx, new_sid)
        if nxt is not None:
            extra["next_call"] = nxt
        if slots is not None:
            extra["paper_slots"] = slots
    extra.update(
        fork_family_fields(
            client,
            new_sid,
            {
                "source": source if _looks_like_strategy_id(source) else f"share/{source}",
                # The source's version as forked (the fork's first version), and the name it was given.
                "version_hash": result.get("forked_from_version_hash"),
                "name": result.get("name"),
                "edits": result.get("has_edits"),
            },
        )
    )

    # The thesis line (Q-1617). Neither fork endpoint takes a description
    # (`ForkStrategyRequest` / `ForkWithEditsRequest` carry none), so it is
    # written through the update endpoint that already accepts it — a
    # second call, on the new strategy only. The fork has already happened
    # by now, so a failure here is reported beside the new id rather than
    # turning a created strategy into an error response.
    description: str | None = args.get("description")
    if description is not None and new_sid:
        try:
            client.patch(f"/v1/strategies/{seg(new_sid)}", json={"description": description})
        except KeelError as e:
            extra["description_error"] = str(e)

    # What the user now has, drawn the way the editor draws it (PLAN
    # §4.2). The moment after a fork is exactly the moment an id and a
    # link say nothing (Q-1619), so the fork reads its new strategy back
    # and carries the view. Advisory — the fork has already happened.
    from .open_in_app import app_url_for
    from .strategy_get import _is_screen, view_for_strategy

    if new_sid:
        view = view_for_strategy(client, new_sid, ctx)
        if (
            not shared_screen
            and isinstance(view, dict)
            and (view.get("outputs") or _is_screen(view.get("structure")))
        ):
            # R3b-int:266 (open list L1-47): a screen forked by its strategy id (not through a
            # share) is a screen too: it is run, never started on paper, so the paper start and the slots give way
            # to the screen's own next step, as a copied shared screen's do.
            extra.pop("next_call", None)
            extra.pop("paper_slots", None)
            extra["next"] = screen_copy_next(result, new_sid)
        if view is not None:
            # A fork is a thing the user now HAS, so the default is the
            # whole structure (BUILD §2.4). `present="receipt"` is the
            # caller saying this fork is an intermediate step — forking
            # eight library entries to compare them, say.
            if present_choice(args) == "receipt":
                from ._strategy_view import resize_view

                view = resize_view(view, "receipt")
            extra["view"] = view

    return OutcomeResult(
        run_id=new_sid,
        # No fork id means there is nothing to open. Pointing at the
        # strategy LIST invents a destination the reader did not ask for —
        # the same defect Q-1686 fixed in compose, and this is the other
        # card tool carrying it. `app_url_for` has no "no target" output, so
        # a caller that improvises one is always inventing. Every consumer
        # already reads None correctly (`_base.py`, `card-strategy.js`
        # linkUrl, `host-adapter.js` renderLinkRow).
        hero_url=app_url_for("strategy", new_sid, ctx) if new_sid else None,
        share_url=None,
        extra=extra,
    )


#: `source`, where no screen can be named (the listed profile with the screens flag off).
SOURCE_COPY = "Strategy id (`str_*`) or share-link id (the token in a `usekeel.io/share/<id>` URL)."

#: `source`, where screens are served: a screen's share id is a source too (Q-8395).
SCREENS_SOURCE_COPY = (
    "Strategy id (`str_*`), share-link id (the token in a `usekeel.io/share/<id>` URL), or a screen's "
    "`share_id` from `keel_screener_list` or `keel_screener_view` (Keel's screens, or one shared with the "
    "user): that copy is the user's own screen."
)

FORK_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["source"],
    "properties": {
        "source": {
            "type": "string",
            "x-cli-positional": True,
            "description": SCREENS_SOURCE_COPY,
        },
        "name": {
            "type": "string",
            "minLength": 1,
            "maxLength": 255,
            "description": f"Optional new name for the fork. {STRATEGY_NAME_FACT}",
        },
        "target_workspace_id": {
            "type": "string",
            "description": (
                "Workspace to place the fork in (default: org default); it must "
                "belong to the caller's org, and the result's `workspace_id` names "
                "where the fork landed."
            ),
        },
        "present": present_param_schema(PRESENT_DEFAULT),
        "narrow_to_plan": COPY_NARROW_PARAM,
        "description": {
            "type": "string",
            "maxLength": 2000,
            "description": (
                "The fork's thesis in the user's own words — one or two sentences "
                "on what this copy is for and what it changes (not a transcript of "
                "the conversation). Shown on the strategy page in the Keel app, "
                "where the user can edit it."
            ),
        },
    },
}


# Q-1961: facts about what a fork IS, never a purpose to reach for —
# "or one to develop apart from the original" read as "fork to keep
# the original clean for comparison", which versions already do.
_DESCRIPTION_BASE = (
    "Copy a strategy into this account as a separate strategy with its own "
    "history; the original's source and versions are unchanged (saving a new "
    "version of a strategy is `keel_strategy_compose`). The copy starts with one "
    "version and no backtests; the original keeps its versions and their "
    "backtests. `source` is a strategy id (`str_*`) or the id in a "
    "`usekeel.io/share/<id>` URL showing its source, any organisation's; "
    "forking one adds to its public fork count. Sharing is `keel_share_create`."
)

#: The one sentence that names a screen as a source (Q-8395): the full profile always
#: carries it. The listed profile publishes the base's bytes (its descriptions are at
#: their character ceiling) and names the screen source in the `source` parameter.
SCREEN_SOURCE_SENTENCE = (
    "`source` is also a screen's `share_id` from `keel_screener_list` or "
    "`keel_screener_view` (Keel's screens, or one shared with the user): the copy is the "
    "user's own screen, which `keel_screener_run` runs by its strategy id."
)


#: Level 1, the hosted connector (QD-85): the reviewed listed copy with its instructions to the model
#: taken out and no fact cut, served only to a caller whose block says `hosted_definitions: "new"`.
#: agent-surface-quality (spec 01 §3, lane K1): the hosted copy says when the tool applies and what it is not for.
_LISTED_LEVEL1_STRATEGY_FORK = (
    "Copies a strategy into this account as a separate strategy with its own history (a new version of a "
    "strategy is `keel_strategy_compose`). Use this when the person wants their own copy of a shared strategy "
    "or share link, or a separate variant of one of theirs. Not for a Keel Library entry "
    "(`keel_library_fork`). Starts with one version and no backtests; the original, its versions and their "
    "backtests are unchanged. `source` is a strategy id (`str_*`) or the id in a `usekeel.io/share/<id>` URL "
    "showing its source, any organisation's; forking one adds to its public fork count. Sharing is "
    "`keel_share_create`."
)

STRATEGY_FORK = register(
    OutcomeTool(
        name="keel_strategy_fork",
        listed_level1_description=_LISTED_LEVEL1_STRATEGY_FORK,
        # The CLI and the local server, level 1 on: the same text (ASQ-18), then the screen source the full profile always serves.
        level1_description=_LISTED_LEVEL1_STRATEGY_FORK + " " + SCREEN_SOURCE_SENTENCE,
        required_action="strategy.create",
        rate_tier="mutation",
        cli_path=("strategy", "fork"),
        toolset="backtest",
        # grounded-in: system/chat/collaboration.md §4 (iterate, don't rewrite —
        # the SMALLEST change, one at a time; never rearchitect a working
        # strategy without asking); system/chat/tool_usage.md:21-25 (discovery applies
        # to every edit); context-architecture-design Part F (fork to
        # iterate on a copy).
        # The full profile always serves screens, so its copy names one as a source.
        description=_DESCRIPTION_BASE + " " + SCREEN_SOURCE_SENTENCE,
        # The listed profile publishes the base's bytes under either flag: with screens on
        # the listed descriptions are at their 15,000-character ceiling (F4,
        # tests/test_listed_screens.py), so a host reads the screen source in the `source`
        # parameter, which that budget does not count.
        listed_description=_DESCRIPTION_BASE,
        input_schema=FORK_INPUT_SCHEMA,
        # The listed twin omits `target_workspace_id` (`_base.LISTED_SCHEMA_OMISSIONS`):
        # the share-link route never reads it, and the hosted server has no workspace.
        # With the screens flag off its `source` names no screen (it lists no screen tool).
        listed_input_schema=listed_schema(
            "keel_strategy_fork", FORK_INPUT_SCHEMA, descriptions={"source": SOURCE_COPY}
        ),
        # The listed screens flag's `source` (Q-8395): a screen's share id, so a host's agent
        # makes a Keel screen or a screen shared with the user their own here (a host lists
        # no other copy tool).
        listed_screens_input_schema=listed_schema("keel_strategy_fork", FORK_INPUT_SCHEMA),
        annotations={
            "title": "Copy a Strategy",
            "readOnlyHint": False,
            "destructiveHint": False,
            # Every call creates a NEW strategy (Q-1748) — calling it twice
            # with the same arguments leaves two forks.
            "idempotentHint": False,
            # `source` accepts a share link whose source is shown (keel-api
            # refuses one with `include_source` false), so the strategy copied
            # can be another organisation's (Q-2080, 2026-10-01): the input
            # side is open-ended even though the copy lands in the caller's
            # own workspace.
            "openWorldHint": True,
        },
        handler=_handler,
    )
)
