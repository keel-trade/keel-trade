"""`keel_strategy_search` — enumerate strategies (remote + optional local).

Replaces the legacy `strategy_list` + `strategy_find_local` primitives.
Filterable by `query`; when no filter is supplied and the call is
interactive (CLI/TTY), also surfaces locally-checked-out workspaces.

`tag`, `owner` and `share_id` left on 2026-10-01 (Q-2080 / FINDINGS F8):
they were client-side filters over fields keel-api's `StrategyResponse`
never carries (`tags`, `share_id`, `owner`), so any value matched nothing
and returned an empty page that read as "no such strategy".

Do NOT use to fetch a strategy's full source — call `keel_strategy_get`.
"""

from __future__ import annotations

from typing import Any

from keel.errors import KeelError
from keel.hosting import record_measured, record_outcome

from . import register
from ._base import OutcomeResult, OutcomeTool, ToolContext, with_edits
from ._surface_hints import tool_ref
from .open_in_app import app_url_for
from .strategy_get import study_ref


def _local_workspaces() -> list[dict[str, Any]]:
    """Best-effort list of local checked-out strategies."""
    try:
        from keel.workspace import list_workspaces

        items = list_workspaces() or []
    except Exception:  # noqa: BLE001 — workspace listing unavailable → empty list
        return []
    out: list[dict[str, Any]] = []
    for ws in items:
        out.append(
            {
                "strategy_id": ws.strategy_id,
                "name": getattr(ws, "name", None),
                "owner": "local",
                "hero_url": None,
                "updated_at": getattr(ws, "checked_out_at", None),
                "source": "local",
            }
        )
    return out


#: L2-51 (T22): how many signals the second read asks for. keel-api's list answers no total, so a full page reads
#: "at least".
SIGNALS_ASKED = 20


def signals_held(client: Any, query: str | None) -> dict[str, Any] | None:
    """L2-51 (T22), level 1 on: this account's signals the search leaves out. ``keel_strategy_search`` lists
    ``kind=strategy`` (keel-api's default) and the screen list ``kind=screener``, so a signal the account made was
    listed nowhere outside Research (W11 Sonnet). One more read, ``GET /v1/strategies?kind=signal`` with the same
    words: ``{"words", "more"}`` naming the read that lists them, or None when it finds none or fails."""
    from ._pagination import extract_paginated

    params: dict[str, Any] = {"kind": "signal", "limit": SIGNALS_ASKED}
    if query:
        params["search"] = query
    try:
        items, next_cursor = extract_paginated(client.get("/v1/strategies", **params))
    except Exception:  # noqa: BLE001 - an optional line: the search stands without it
        return None
    if not items:
        return None
    count = f"at least {len(items)}" if next_cursor else str(len(items))
    matching = f" matching {query!r}" if query else ""
    noun = "signal" if len(items) == 1 and not next_cursor else "signals"
    return {
        "words": (
            f"This account also holds {count} {noun}{matching}, which this list leaves out: "
            'keel_research_get(library="mine") lists them.'
        ),
        "more": [
            {
                "tool": "keel_research_get",
                "args": {"library": "mine"},
                "adds": "this account's signals",
            }
        ],
    }


def latest_run_of(item: dict[str, Any]) -> dict[str, Any] | None:
    """Q-10636: a strategy's newest full-window backtest from the list's own fields (keel-api's ``headline_runs``,
    already computed for every row): its run id, version, window and three headline numbers. None with no run."""
    run_id = item.get("latest_backtest_id")
    if not run_id:
        return None
    raw = item.get("latest_backtest_metrics")
    metrics = raw if isinstance(raw, dict) else {}
    drawdown = metrics.get("max_drawdown")
    if isinstance(drawdown, (int, float)) and not isinstance(drawdown, bool) and drawdown > 0:
        drawdown = -drawdown  # one sign for a fall, as every view states it
    out = {
        "run_id": run_id,
        "version": item.get("latest_backtest_sequence"),
        "start": str(item.get("latest_backtest_start_date") or "")[:10] or None,
        "end": str(item.get("latest_backtest_end_date") or "")[:10] or None,
        "sharpe": metrics.get("sharpe_ratio"),
        "total_return_pct": metrics.get("total_return"),
        "max_drawdown_pct": drawdown,
    }
    return {k: v for k, v in out.items() if v is not None}


def _paper_books_by_strategy(client: Any) -> dict[str, list[dict[str, Any]]]:
    """Q-10636: the org's running paper books by strategy, from ONE read (``strategy_get.paper_books``'s), so a list
    of strategies says which run on paper. ``{}`` where paper is not served or the read fails (the list stands)."""
    from .strategy_get import paper_books

    books, _error = paper_books(client, None)
    by: dict[str, list[dict[str, Any]]] = {}
    for book in books:
        sid = book.pop("strategy_id", None)
        if sid:
            by.setdefault(sid, []).append(book)
    return by


#: What a search reads, as the empty answer names it (keel-api ``services/strategy_search.py``, Q1).
SEARCHED_FIELDS = "name, description, library entry, components, timeframe or coin rule"


def _find_reason(args: dict[str, Any]) -> str:
    """Why the ``keel_find`` call an empty search names answers it, in words of its own arguments."""
    where = args.get("where") if isinstance(args.get("where"), dict) else {}
    if where.get("components"):
        return f"The strategies whose components include {where['components']}, with their stage and runs."
    if where.get("clock"):
        return f"The strategies on the {where['clock']} clock, with their stage and runs."
    if where.get("stage"):
        return f"The strategies at stage {where['stage']}, with their runs."
    return "The account in one read: running strategies first, then the rest grouped by stage."


def empty_search_next(query: str | None, searched: dict[str, Any] | None = None) -> dict[str, Any]:
    """Q-10943, Q3: what an empty first page says and the call it names (level 1 on; nothing off, today's answer).

    An empty ``results`` list read as "no such strategy" or as nothing at all (L4-C4). Without ``query`` the account
    holds no strategy yet, so the next call is the library. With one, keel-api's search (Q1) answers ``searched``:
    how many strategies the account holds, the three nearest names and the ``keel_find`` call that reads the account
    by the field a word names; the answer states those and names that call (``nearest`` carries the ids). A keel-api
    that answers no ``searched`` matched names only, and the answer says so, as before."""
    from ._handoff import answer_next_call

    if query and isinstance(searched, dict) and isinstance(searched.get("total"), int):
        total = searched["total"]
        nearest = [
            n for n in searched.get("nearest") or () if isinstance(n, dict) and n.get("name")
        ]
        noun = "strategy" if total == 1 else "strategies"
        hint = f"No strategy on this account matches {query!r} by {SEARCHED_FIELDS}. It holds {total} {noun}"
        hint += (
            "; the nearest names: " + ", ".join(str(n["name"]) for n in nearest) + "."
            if nearest
            else "."
        )
        find = searched.get("find") if isinstance(searched.get("find"), dict) else None
        nxt = None
        if find and find.get("question"):
            from ._toolsets import level1_on

            if level1_on("find") and (find["question"] != "overview" or level1_on("overview")):
                nxt = answer_next_call("keel_find", find, _find_reason(find))
        if nxt is None:
            nxt = answer_next_call(
                "keel_strategy_search", {}, "Lists every strategy on this account."
            )
        if nxt is None:
            return {}
        out: dict[str, Any] = {"hint": hint, "next_call": nxt}
        if nearest:
            out["nearest"] = [
                {"strategy_id": n.get("strategy_id"), "name": n.get("name")} for n in nearest
            ]
        return out
    if query:
        hint = (
            f"No strategy name on this account contains {query!r}: the search matches names only, and without "
            "`query` it lists every strategy."
        )
        nxt = answer_next_call("keel_strategy_search", {}, "Lists every strategy on this account.")
    else:
        hint = (
            f"This account holds no strategy yet. {tool_ref('keel_library_list')} lists Keel's library, and "
            f"{tool_ref('keel_library_fork')} copies an entry into the account, ready to backtest."
        )
        nxt = answer_next_call(
            "keel_library_list", {}, "Keel's library entries, each one fork from a backtest."
        )
    if nxt is None:
        return {}
    return {"hint": hint, "next_call": nxt}


def searched_note(query: str | None, searched: dict[str, Any] | None) -> str | None:
    """Q1: one line when a search with rows read the words otherwise than as given: a word corrected at one edit
    (``mcad`` read as ``macd``), or no strategy matching every word so the rows match some (``widened``)."""
    if not query or not isinstance(searched, dict) or not searched.get("widened"):
        return None
    corrected = searched.get("corrected") if isinstance(searched.get("corrected"), dict) else {}
    if corrected:
        # A fact about what the rows match, never an order to read the word (agent-surface-quality spec 01 §3, K1).
        used = ", ".join(repr(u) for u in corrected.values())
        return (
            f"No strategy on this account holds {', '.join(repr(a) for a in corrected)}; these match {used}, "
            "one letter away."
        )
    return f"No strategy on this account matches every word of {query!r}; these match some of them."


def outcome_fields(
    query: str | None, extra: dict[str, Any], searched: dict[str, Any] | None
) -> dict[str, Any]:
    """The audit outcome fields of one search (report F's closed sets, for lane M): ``zero_result``, ``result_count``
    (a bucket: 0, 1, 2-5, 6-20, 21+), ``query_class`` (none, name, words, id, filter) and ``widened``. Read from the
    result's ``extra`` and keel-api's ``searched`` block; pure."""
    count = len(extra.get("results") or ())
    bucket = (
        "0"
        if count == 0
        else "1"
        if count == 1
        else "2-5"
        if count <= 5
        else "6-20"
        if count <= 20
        else "21+"
    )
    searched = searched if isinstance(searched, dict) else {}
    query_class = searched.get("query_class") or ("name" if query else "none")
    return {
        "zero_result": count == 0,
        "result_count": bucket,
        "query_class": query_class,
        "widened": bool(searched.get("widened")),
    }


#: keel-api's search classes as the audit fact names them (``keel.hosting.OUTCOME_QUERY_CLASSES``): its ``filter`` is
#: a state word read as a filter (running, on paper, never run, yesterday), the fact's ``state``.
QUERY_CLASS_FACTS = {"filter": "state"}


def record_search_outcome(
    query: str | None, extra: dict[str, Any], searched: dict[str, Any] | None
) -> None:
    """Agent-surface-quality M3 (wired by lane K1): the audit row's closed-set facts of one search, from
    :func:`outcome_fields`: how many rows it answered (stored as a band), how the query was read and whether it was
    widened. Never the query's text. A no-op outside a hosted request; the answer is not read or changed."""
    fields = outcome_fields(query, extra, searched)
    query_class = fields["query_class"]
    record_outcome(
        result_count=len(extra.get("results") or ()),
        query_class=QUERY_CLASS_FACTS.get(query_class, query_class),
        widened=fields["widened"],
    )


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    query: str | None = args.get("query")
    limit: int = int(args.get("limit", 20) or 20)
    cursor: str | None = args.get("cursor")

    # Build remote query. The keel-api list endpoint accepts
    # cursor/limit/sort/search/status.
    params: dict[str, Any] = {"limit": limit}
    if query:
        params["search"] = query
    if cursor:
        params["cursor"] = cursor

    client = ctx.get_client()
    try:
        payload = client.get("/v1/strategies", **params)
    except KeelError:
        raise
    except Exception as e:  # noqa: BLE001
        raise KeelError(
            f"Failed to list strategies: {e}",
            suggestion=f"{tool_ref('keel_connection_check')} checks the connection to Keel.",
        )

    from ._pagination import extract_paginated

    items_raw, next_cursor = extract_paginated(payload)
    # Q1 to Q3: what keel-api's search did (query class, widened, and when nothing matched the count, the nearest names
    # and the keel_find call); absent from a plain list and from a keel-api that matches names only.
    searched = payload.get("search") if isinstance(payload, dict) else None

    from ._toolsets import is_listed_profile

    # `owner` is the owning org's id: every result is the caller's own org,
    # so on the LISTED profile it is an internal identifier that says
    # nothing (Q-2268); the CLI keeps it.
    with_owner = not is_listed_profile()
    # Q-10636 (L4-11q: ranking ten paper books took ten strategy reads): each row's newest backtest and its paper
    # books, so one search answers "which of my running strategies tested weakest".
    on_paper = _paper_books_by_strategy(client) if items_raw else {}
    results: list[dict[str, Any]] = []
    for it in items_raw:
        sid = it.get("strategy_id") or it.get("id")
        row: dict[str, Any] = {"strategy_id": sid, "name": it.get("name")}
        if with_owner:
            row["owner"] = it.get("owner") or it.get("org_id")
        row["hero_url"] = app_url_for("strategy", sid, ctx) if sid else None
        row["updated_at"] = it.get("updated_at")
        # Q-8741: its current version as a study names it (a strategy only; absent for a screen or signal)
        ref = study_ref(sid, it.get("current_sequence"), it.get("kind"))
        if ref is not None:
            row["study_ref"] = ref
        latest = latest_run_of(it)
        if latest is not None:
            row["latest_run"] = latest
        if on_paper.get(sid):
            row["paper_books"] = on_paper[sid]
        results.append(row)

    # Merge local workspaces only on CLI when no remote filters specified.
    # Hosted servers have no caller filesystem — explicit no-op there
    # (is_tty is already False on MCP, this makes the invariant local).
    from keel.hosting import is_hosted

    if not query and ctx.is_tty and not is_hosted():
        seen_ids = {r["strategy_id"] for r in results}
        for local in _local_workspaces():
            if local["strategy_id"] not in seen_ids:
                results.append(local)

    # agent-surface-quality (lane K1; report H §3.3): `left_off` leads a first page, ahead of its rows, so the read
    # a return visit needs is near the top of the text the model reads (the answer is one JSON text block).
    extra: dict[str, Any] = {}
    if not cursor:
        from ._handoff import left_off_call

        left_off = left_off_call()
        if left_off is not None:
            extra["left_off"] = left_off
    extra["results"] = results
    if next_cursor:
        extra["next_cursor"] = next_cursor
    if not results and not cursor:
        extra.update(empty_search_next(query, searched))
    note = searched_note(query, searched) if results else None
    if note:
        extra["note"] = note
    # Q-10634: the search is how a return visit often opens (10 of 40 day-2 sessions); the first page names the
    # overview, which also carries the records kept with their reasons (`left_off`, set first, above).
    from ._toolsets import level1_on, research_served

    if (
        not next_cursor
        and not cursor
        and len(items_raw) < limit
        and level1_on()
        and research_served()
    ):
        # L2-51, level 1 on: a search that found fewer than it asked for says what signals it left out.
        held = signals_held(client, query)
        if held is not None:
            extra.update(held)

    record_measured(record_search_outcome, query, extra, searched)
    return OutcomeResult(
        run_id=None,
        hero_url=f"{ctx.app_url}/strategies",
        share_url=None,
        extra=extra,
    )


#: Level 1, the hosted connector (QD-85): the reviewed listed copy with its instructions to the model
#: taken out and no fact cut, served only to a caller whose block says `hosted_definitions: "new"`.
#: agent-surface-quality (spec 01 §3, lane K1): the hosted copy says when the tool applies and what it is not for.
_LISTED_LEVEL1_STRATEGY_SEARCH = (
    "Lists or searches the strategies saved on this account, newest first; one in full is "
    "`keel_strategy_get`. Use this when the person refers to a strategy they already have or asks what "
    "strategies exist. `query` matches words in the name, description, library entry, components, timeframe "
    "and coin rule; `limit` and `cursor` page (the prior result's `next_cursor`; none on the last page). "
    "Not for Keel's public library (`keel_library_list`), "
    "building blocks (`keel_components_search`) or the account's studies, runs and records (`keel_find`)."
)

#: The local copy's "Not for" clause: the hosted one without `keel_find` (a level 1 tool a local caller may not have).
_LOCAL_NOT_FOR_EDIT = (
    "Keel's public library (`keel_library_list`), building blocks (`keel_components_search`) or the account's "
    "studies, runs and records (`keel_find`).",
    "Keel's public library (`keel_library_list`) or building blocks (`keel_components_search`).",
)

STRATEGY_SEARCH = register(
    OutcomeTool(
        name="keel_strategy_search",
        listed_level1_description=_LISTED_LEVEL1_STRATEGY_SEARCH,
        # The CLI and the local server, level 1 on: the same text (ASQ-18), then the local workspaces a CLI call lists.
        # It does not name `keel_find`, which a local caller may not be served (Q-9642, test_r3e_q9642_names.py).
        level1_description=(
            with_edits(_LISTED_LEVEL1_STRATEGY_SEARCH, (_LOCAL_NOT_FOR_EDIT,))
            + " On CLI (TTY) calls with no query, locally checked-out workspaces are included."
        ),
        required_action="strategy.read",
        cli_path=("strategy", "search"),
        toolset="read-only",
        # grounded-in: context-architecture-design Part F (existing strategy:
        # search → get → fork to iterate on a copy); system/chat/collaboration.md §4
        # (iterate on an existing strategy, don't rewrite); system/chat/tool_usage.md:8
        # (state analysis — inspect the current pipeline before changing it).
        description=(
            "Lists this account's strategies, the entry point for an existing one before "
            "`keel_strategy_get`. It matches `query` (words in the name, description, library entry, "
            "components, timeframe or coin rule) and pages with `limit` and `cursor` (the prior "
            "result's `next_cursor`; none on the last page). Each result carries id, name, last-updated time, its newest "
            "backtest (`latest_run`) and its paper books. On "
            "CLI (TTY) calls with no query, locally checked-out workspaces are "
            "included. Library entries are `keel_library_list`; components are "
            "`keel_components_search`."
        ),
        # Listed-profile copy (agent-surface-cleanup spec 01 §2.5, R-4): the same
        # text minus one surface fact — the hosted server has no local workspaces to include.
        # The `next_cursor` clause (a user request, R-010) fits the 2026-09-23 listed
        # ceiling only because this description was tightened by as much as it added.
        listed_description=(
            "Lists this account's strategies, the entry point for an existing one before "
            "`keel_strategy_get`. It matches `query` (words across its fields) and pages with "
            "`limit` and `cursor` (the prior result's `next_cursor`; none on the "
            "last page). Each result carries id, name and last-updated time. "
            "Library entries are `keel_library_list`; components are "
            "`keel_components_search`."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": (
                        "Words to match in the name, description, library entry, components, timeframe or coin "
                        "rule, or a state (running, on paper, never run, yesterday). Omitted: every strategy."
                    ),
                },
                "limit": {
                    "type": "integer",
                    "default": 20,
                    "minimum": 1,
                    "maximum": 100,
                    "description": "Maximum results (1-100, default 20).",
                },
                "cursor": {"type": "string", "description": "Pagination cursor from prior call."},
            },
            "required": [],
        },
        annotations={
            "title": "Search Strategies",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        handler=_handler,
    )
)
