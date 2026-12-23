"""`keel_strategy_get` — fetch one strategy (metadata, optional source/versions).

Replaces: `strategy_show`, `strategy_versions`, `strategy_source`, and the
read side of `strategy_import_share`.

Do NOT use to enumerate strategies — call `keel_strategy_search`.
Do NOT use to mutate the strategy — call `keel_strategy_compose`.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

from keel.api_path import seg
from keel.errors import KeelError, NotFoundError

from . import register
from ._base import OutcomeResult, OutcomeTool, ToolContext, with_edits
from ._listed_projection import LISTED_SOURCE_FIELDS, listed_strategy_metadata, pick
from ._ownership import fetch_ownership_projection, ownership_envelope_fields
from ._surface_hints import tool_ref


def read_source(client: Any, strategy_id: str, version: str = "HEAD") -> str | None:
    """One strategy version's DSL source, best-effort.

    Advisory like the graph read beside it: the Code tab is a rendering
    nicety, so a source that will not read returns None and the envelope is
    simply built without it. Never raises into a caller that already wrote.
    """
    try:
        payload = client.get(f"/v1/strategies/{seg(strategy_id)}/versions/{seg(version)}/source")
    except Exception:  # noqa: BLE001 — a render nicety never fails a tool call
        return None
    if not isinstance(payload, dict):
        return None
    text = payload.get("source")
    return text if isinstance(text, str) and text.strip() else None


#: A strategy id a study reference can name: keel-api's ``str_`` ids, the class its subject reader takes
#: (``research.subject_refs.BARE_REF``), so every reference served here is one a plan reads.
_STUDY_ID = re.compile(r"str_[0-9A-Za-z_]+")


def study_ref(strategy_id: Any, version: Any, kind: Any = None) -> str | None:
    """Q-8741: the subject call a study names this version by, ``Strategy("str_…@7")``, served so an agent copies it
    into ``keel_research_plan(subjects=[…])`` instead of composing it from the id and the version. The app composes
    the same text from the same two facts (keel-app's ``strategyCall``). A strategy's only: a screen or a signal is
    studied by one of its outputs (``Output(…, output=…)``), so ``kind`` other than ``strategy`` has none; nor has a
    version that is not a whole number from 1, or an id a study cannot name."""
    if kind not in (None, "strategy"):
        return None
    if not isinstance(strategy_id, str) or not _STUDY_ID.fullmatch(strategy_id):
        return None
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        return None
    return f'Strategy("{strategy_id}@{version}")'


def _is_head(version: Any) -> bool:
    return str(version).upper() == "HEAD"


def _version_read_params(version: str) -> dict[str, str]:
    """The version read's query: a non-HEAD version also asks for ITS OWN
    validation verdict (Q-7610), which keel-api judges at that commit's lock.
    HEAD's verdict rides the `include=graph` GET already (Q-7605), so a HEAD
    read asks for nothing more."""
    return {} if _is_head(version) else {"include": "validation"}


def _read_version(client: Any, strategy_id: str, version: str) -> tuple[dict | None, str | None]:
    """keel-api's `{source, sequence_number, commit_id, ...}` for `version`,
    as `(payload, None)`, or `(None, why it was not read)`.

    HEAD is best-effort: its view stands on the strategy GET, so a source
    that will not read costs the Code tab only. A non-HEAD version is the
    subject of the answer, so it is never silently replaced (Q-7657:
    `version="v1"` 404'd here and the view drew HEAD under the request):
    a ref that names no version raises `NotFoundError`, as
    `keel_strategy_diff` and `keel_strategy_restore` let keel-api's 404
    through; any other failure returns the reason, and the caller draws no
    view and says the version was not read.
    """
    try:
        payload = client.get(
            f"/v1/strategies/{seg(strategy_id)}/versions/{seg(version)}/source",
            **_version_read_params(version),
        )
    except NotFoundError as e:
        if _is_head(version):
            return None, str(e)
        err = NotFoundError(
            f"Version {version!r} of strategy {strategy_id} could not be read: {e}",
            suggestion=(
                f"{tool_ref('keel_strategy_get')} with `include_versions=true` lists this "
                "strategy's versions; pass one as `version` (`v3`, `3`, a tag or a commit id)."
            ),
        )
        err.recovery_tool = "keel_strategy_get"
        err.recovery_tool_args = {"strategy_id": strategy_id, "include_versions": True}
        raise err from e
    except Exception as e:  # noqa: BLE001 — a failed read is reported, never raised past the metadata
        return None, str(e) or type(e).__name__
    if not isinstance(payload, dict):
        return None, "the version read returned no payload"
    text = payload.get("source")
    if not (isinstance(text, str) and text.strip()):
        return None, "the version read returned no source"
    return payload, None


def _graph_for_source(source: Any) -> dict | None:
    """The graph keel-api would derive for `source` — the SAME two calls its
    `include=graph` makes (`parse_strategy` → `spec_to_graph`), run here
    because the server derives a graph for HEAD only. None when it will not
    parse: the view is then absent, never HEAD's structure wearing the
    requested version's label."""
    if not isinstance(source, str) or not source.strip():
        return None
    try:
        from pipeline_engine.dsl import parse_strategy
        from pipeline_engine.dsl.emitter import spec_to_graph

        return spec_to_graph(parse_strategy(source)).to_dict()
    except Exception:  # noqa: BLE001 — an unparseable old dialect costs the view
        return None


def _version_view_inputs(
    meta: Any, version: str, payload: Any, source_text: Any
) -> tuple[dict | None, dict, Any]:
    """`(graph, view metadata, head version or None)` for the view.

    `version` at HEAD (or resolving to HEAD's sequence) is the server's graph
    and row, unchanged. Any other version is described WHOLLY as that version
    (ChatGPT R4 #1: `version=1` returned v1's source inside a view labelled
    v4 drawing HEAD's structure and evidence): its own graph, its own sequence,
    no HEAD-only fields (status, the latest run), and HEAD returned apart. Its
    verdict is its OWN, from the version read (`include=validation`, Q-7610):
    HEAD's would judge the wrong source, and none at all reads "valid".
    """
    row = meta if isinstance(meta, dict) else {}
    head = row.get("current_sequence")
    requested = payload.get("sequence_number") if isinstance(payload, dict) else None
    if (
        str(version).upper() == "HEAD"
        or not isinstance(requested, int)
        or isinstance(requested, bool)
        or requested == head
    ):
        return row.get("graph"), row, None
    view_meta = {
        key: row.get(key)
        for key in ("id", "strategy_id", "name", "strategy_name")
        if row.get(key) is not None
    }
    view_meta["current_sequence"] = requested
    validation = payload.get("validation") if isinstance(payload, dict) else None
    if isinstance(validation, dict):
        view_meta["validation"] = validation
    return _graph_for_source(source_text), view_meta, head


def screen_units(client: Any, strategy_id: Any, fallback: Any = None) -> Any:
    """The saved screen's output units, as keel-api states them.

    ``GET /v1/screeners/{id}/views`` answers ``units`` from the STORED
    commit's descriptors (the screens-in-chat contract, item 3), each row
    with the saved view's column ``label`` (Q-3638); the local validator's
    ``validation.units`` is the same derivation over the same source
    (``pipeline_engine.units``), so a caller that holds it passes it as
    ``fallback`` for when that read fails or carries no ``units`` — two
    equivalent sources, never a guess. Read by compose's save and by
    ``keel_strategy_get`` on a screen (Q-3639).
    """
    try:
        views = client.get(f"/v1/screeners/{seg(strategy_id)}/views")
    except Exception:  # noqa: BLE001 — a render nicety never fails a tool call
        return fallback
    units = views.get("units") if isinstance(views, dict) else None
    if isinstance(units, list) and any(isinstance(u, dict) for u in units):
        return units
    return fallback


def _is_screen(graph: Any) -> bool:
    """A screen's graph carries its `Outputs(...)` slots; a strategy's none."""
    return isinstance(graph, dict) and bool(graph.get("outputs"))


#: Completed runs the evidence choice reads (newest first by queue time).
EVIDENCE_LISTING_LIMIT = 50

#: Runs `recent_runs` names (Q-2269) — enough to answer "my latest run" and
#: "my last two" without a second tool.
RECENT_RUNS_LIMIT = 5


#: The listing's per-run answer to "is this run a variation" (agent-surface-quality S2), asked with
#: ``include=variation``: ``true``/``false`` with level 1 on, ``null`` off, exactly what
#: ``GET /v1/backtests/{id}?include=variation`` says of the run. Popped off every row, so the rows are today's.
LISTING_VARIATION_KEY = "is_variation"


def _list_runs_marked(client: Any, strategy_id: str) -> tuple[list[dict] | None, dict[str, Any]]:
    """``(rows, marks)``: one strategy's `/v1/backtests` listing rows (newest first by queue time), or None when the
    listing fails — advisory like every render read — and each listed run's variation answer by run id.

    The listing is asked ``include=variation``; keel-api then states on every row what the run's own
    ``?include=variation`` read would (:data:`LISTING_VARIATION_KEY`), so :func:`variation_check` needs no read per
    run (report M: one read per listed run whose hash is not the version's, up to 50). The key is popped, so the rows
    are byte for byte the listing without the ask. An older keel-api marks nothing: ``marks`` is empty and every run
    is read about as before."""
    from ._pagination import extract_paginated

    try:
        payload = client.get(
            "/v1/backtests",
            strategy_id=strategy_id,
            limit=EVIDENCE_LISTING_LIMIT,
            include="variation",
        )
    except Exception:  # noqa: BLE001 — a render nicety never fails a tool call
        return None, {}
    rows, _ = extract_paginated(payload)
    out: list[dict] = []
    marks: dict[str, Any] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        if LISTING_VARIATION_KEY in row:
            row = dict(row)
            mark = row.pop(LISTING_VARIATION_KEY)
            run_id = row.get("id")
            if isinstance(run_id, str) and run_id and (mark is None or isinstance(mark, bool)):
                marks[run_id] = mark
        out.append(row)
    return out, marks


def _list_runs(client: Any, strategy_id: str) -> list[dict] | None:
    """One strategy's `/v1/backtests` listing rows (newest first by queue
    time), or None when the listing fails — advisory like every render read."""
    return _list_runs_marked(client, strategy_id)[0]


def variation_check(client: Any, known: dict[str, str], marks: dict[str, Any] | None = None) -> Any:
    """`is_variation(row)` for `choose_evidence` (L1-17): is this listed run a variation?

    keel-api's listing marks no variation run (a `set` or pick-day run records
    its base version's commit, with the varied text's `source_hash`). A run
    whose commit is one of `known` (commit id → that version's own source hash,
    from the reads already made) and whose hash is that version's is a run of
    the version as saved, with no read. Any other run is asked about once with
    `GET /v1/backtests/{id}?include=variation` (level 1): True when it serves a
    variation, False when it serves null, None when the read fails or serves no
    `variation` key (level 1 off): the run is then taken as before L1-17.

    `marks` (the listing's own answer per run, :func:`_list_runs_marked`) answers in place of that read: the same
    True, False or None, with no request. A run the listing did not mark is read as before."""

    def is_variation(row: dict) -> bool | None:
        commit = row.get("commit_id")
        if isinstance(commit, str) and commit in known and row.get("source_hash") == known[commit]:
            return False
        run_id = row.get("id")
        if not isinstance(run_id, str) or not run_id:
            return None
        if marks and run_id in marks:
            return marks[run_id]
        try:
            payload = client.get(f"/v1/backtests/{seg(run_id)}", include="variation")
        except Exception:  # noqa: BLE001 — a render nicety never fails a tool call
            return None
        if not isinstance(payload, dict) or "variation" not in payload:
            return None
        return payload["variation"] is not None

    return is_variation


def known_hashes(*rows: Any) -> dict[str, str]:
    """commit id → source hash from the strategy row (`head_commit_id`, `head_source_hash`) and a version read
    (`commit_id`, `source_hash`), for `variation_check`."""
    out: dict[str, str] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        for commit_key, hash_key in (
            ("head_commit_id", "head_source_hash"),
            ("commit_id", "source_hash"),
        ):
            commit, digest = row.get(commit_key), row.get(hash_key)
            if isinstance(commit, str) and commit and isinstance(digest, str) and digest:
                out[commit] = digest
    return out


def _representative_evidence(
    rows: list[dict] | None, view_meta: dict, is_variation: Any = None
) -> dict | None:
    """The run the view quotes (Q-1879): the requested version's newest
    full-window run, else the newest full-window run of any version, else a
    sub-window run marked as one; never a variation run (L1-17). None ⇒
    `build_view` keeps the metadata's latest-run answer (the listing failed,
    held nothing completed, or a variation check could not tell)."""
    from ._strategy_view import choose_evidence

    if rows is None:
        return None
    evidence, decided = choose_evidence(
        rows, version=view_meta.get("current_sequence"), is_variation=is_variation
    )
    return evidence if decided else None


def recent_runs(rows: list[dict] | None, *, limit: int = RECENT_RUNS_LIMIT) -> list[dict]:
    """`recent_runs` (Q-2269): the strategy's newest runs, every status, newest
    first — `run_id`, `status`, `version`, its commit `message` (Q-2505:
    which variant that version is; null when the commit has none),
    `window`, `completed_at` and the
    headline metrics as the backtest card quotes them (`view_metrics`, so the
    drawdown sign and the active-period Sharpe agree with
    `keel_backtest_summarize`). No listed tool listed a strategy's runs, so
    "summarize my latest backtest" and "compare my last two" had no run id
    to start from. Empty when the listing failed or held nothing."""
    from ._backtest_view import HEADLINE_TILES, _completed_at, view_metrics, window_block

    def when(row: dict) -> Any:
        from datetime import datetime

        stamp = _completed_at(row)
        return stamp.replace(tzinfo=None) if stamp is not None else datetime.min

    out: list[dict] = []
    for row in sorted(rows or [], key=when, reverse=True)[:limit]:
        run_id = row.get("id") or row.get("backtest_run_id")
        if not isinstance(run_id, str) or not run_id:
            continue
        metrics = view_metrics(row.get("metrics"))
        headline = {k: metrics[k] for k, _label in HEADLINE_TILES if k in metrics}
        out.append(
            {
                "run_id": run_id,
                "status": row.get("status"),
                "version": row.get("sequence_number"),
                # keel-api's run row carries the version's commit message
                # (Q-2505); empty is null, never invented.
                "message": row.get("commit_message") or None,
                "window": window_block(
                    row.get("start_date"), row.get("end_date"), row.get("window")
                ),
                "completed_at": row.get("completed_at"),
                "metrics": headline,
            }
        )
    return out


def own_runs(rows: list[dict] | None) -> tuple[list[dict] | None, list[dict]]:
    """Q-11063: ``(the user's own runs, the variation runs)`` of a listing. keel-api marks a run of a variation
    (a study's nearby settings, or a variation run: a ``strategy.run_variations`` row) ``variation: true`` since
    release-v1.220 (D-03); such a run records its base version's commit, so ``recent_runs`` showed it as one more
    "v1" run and "compare my last two" picked a study's run. Level 1 off, or a listing with no mark: today's rows,
    none left out."""
    from ._toolsets import level1_on

    if rows is None or not level1_on():
        return rows, []
    return [r for r in rows if r.get("variation") is not True], [
        r for r in rows if r.get("variation") is True
    ]


def runs_left_out(varied: list[dict], listed: int) -> dict | None:
    """``recent_runs_left_out``: how many of the listing's runs were variations, their ids (newest first, up to
    :data:`RECENT_RUNS_LIMIT`) and one sentence that says where they went and how one is read. None when none was."""
    if not varied:
        return None
    from ._surface_hints import tool_ref

    ids = [r["run_id"] for r in recent_runs(varied)]
    n = len(varied)
    runs = "run" if n == 1 else "runs"
    words = (
        f"recent_runs lists this strategy's own runs. {n} of its last {listed} {runs} ran varied settings (a "
        f"study's nearby settings or a variation) and {'is' if n == 1 else 'are'} left out; "
        f"{tool_ref('keel_backtest_summarize')} reads one by its run_id: {', '.join(ids)}."
    )
    return {"count": n, "run_ids": ids, "words": words}


def view_for_strategy(
    client: Any,
    strategy_id: str,
    ctx: ToolContext,
    *,
    diff: Any = None,
    from_version: Any = None,
    source: Any = None,
    validation: dict | None = None,
) -> dict | None:
    """Read one strategy's server-derived graph and build its `view`.

    The ONE place a tool that just WROTE a strategy (fork, library fork,
    a persisted compose) reads back what the server now holds. `diff` is
    a raw `strategy_diff.diff_sources` result, keyed to THIS graph's
    block ids here — the only place both halves are in hand. Advisory by
    construction: a read that fails, or a source the server could not
    parse, returns None and the caller's envelope is unchanged — the
    write already succeeded and a rendering must never undo it.

    `validation` is a caller's own verdict on the stored source (compose's
    `validation` block). keel-api's GET serves none, and `validation_block`
    reads an absent verdict as valid, so a saved compose whose source
    carries an error read "valid" in its header beside that error (Q-7602).
    Given, it replaces whatever the read carried; the other callers (fork,
    library fork, restore) hold no verdict and pass none.
    """
    from ._strategy_view import build_view, change_from_diff
    from .open_in_app import app_url_for

    try:
        meta = client.get(f"/v1/strategies/{seg(strategy_id)}", include="graph")
    except Exception:  # noqa: BLE001 — a render nicety never fails a tool call
        return None
    if not isinstance(meta, dict):
        return None
    if isinstance(validation, dict):
        meta = {**meta, "validation": validation}
    graph = meta.get("graph")
    change = (
        change_from_diff(
            diff,
            graph,
            from_version=from_version,
            to_version=meta.get("current_sequence"),
        )
        if diff is not None
        else None
    )
    # A caller that just WROTE the source already holds it — compose passes
    # what it sent rather than paying for a read-back of its own bytes.
    if source is None:
        source = read_source(client, strategy_id)
    return build_view(
        graph,
        meta,
        change=change,
        url=app_url_for("strategy", strategy_id, ctx),
        source=source,
        # The same evidence choice `keel_strategy_get` makes (Q-1879), so a
        # save's card and the next read's card quote the same run.
        evidence=_evidence_for(client, strategy_id, meta, known_hashes(meta)),
    )


def _evidence_for(
    client: Any, strategy_id: str, view_meta: dict, known: dict[str, str]
) -> dict | None:
    """:func:`_representative_evidence` over one marked listing (no read per listed run)."""
    rows, marks = _list_runs_marked(client, strategy_id)
    return _representative_evidence(rows, view_meta, variation_check(client, known, marks))


def _listed_versions(payload: Any) -> dict[str, Any]:
    """`include_versions` on listed: each row as `keel_strategy_history`
    returns it there (`strategy_log.version_entry`), under the same `data`
    key keel-api's listing uses."""
    from keel.workspace import _normalize_paginated_versions

    from .strategy_log import version_entry

    return {"data": [version_entry(v, listed=True) for v in _normalize_paginated_versions(payload)]}


def graph_card(client: Any, ref: str) -> dict[str, Any]:
    """Lane C4's card for one reference (``POST /v1/get``, capability ``find``). A miss is a card with
    ``found: false``; a failed read raises, for the caller to say."""
    answer = client.post("/v1/get", json={"refs": [ref]})
    cards = answer.get("cards") if isinstance(answer, dict) else None
    if not isinstance(cards, list) or len(cards) != 1 or not isinstance(cards[0], dict):
        raise KeelError(
            "Keel answered the read without its card.", error_code="unexpected_response"
        )
    return cards[0]


def standing_fields(client: Any, strategy_id: str, version: str) -> dict[str, Any]:
    """Where the strategy stands (level 1, T3/T4): its stage, its books, its family and its parts.

    Read from lane C4's card of the version (``str_…@<version>``) only when level 1 is on and the service
    lists ``find``; ``{}`` otherwise, so today's answer is unchanged and nothing new is requested. Advisory:
    a read that fails is said under ``standing_error`` and the rest of the answer stands."""
    from ._toolsets import level1_on

    if not (level1_on() and level1_on("find")):
        return {}
    ref = f"{strategy_id}@{quote(version, safe='~')}"
    try:
        card = graph_card(client, ref)
    except KeelError as e:
        return {"standing_error": f"Where {ref} stands was not read ({e})."}
    if card.get("found") is False:
        return {"standing_error": str(card.get("detail") or f"{ref} was not found.")}
    return {
        # live, on_paper, set_aside, retired, tested or never_run (handoffs/C4.md §2).
        "stage": card.get("stage"),
        # The strategy's running books, as references; `had_book` says whether it ever had one.
        "books": list(card.get("books") or []),
        "had_book": bool(card.get("had_book")),
        "family": {
            "ref": card.get("family"),
            "forked_from": card.get("forked_from"),
            "library": card.get("library"),
        },
        "parts": {
            "clock": card.get("clock"),
            "coin_rule": card.get("coin_rule"),
            "components": list(card.get("components") or []),
            "shape": card.get("shape"),
            # The version's identity (`computation`, `form`, `shape`), or null when not stored.
            "identity": card.get("identity"),
        },
        "ref": card.get("ref"),
    }


#: Q-10630: a paper book's deployment status in words (the deployments list's active set).
_PAPER_STATE_WORDS = {"LIVE": "running", "DEPLOYING": "starting", "PAUSED": "paused"}
#: The most paper books one read lists (the route's cap; Pro runs 20).
_PAPER_BOOKS_READ = 100


def paper_books(client: Any, strategy_id: str | None) -> tuple[list[dict[str, Any]], str | None]:
    """Q-10630 (L4-09 Sonnet's fail): the strategy's running paper books, ``[{book, version, state, since}]``.

    keel-api's strategy row counts real-capital deployments only (S01 §3.7): a strategy whose only books are paper
    reads ``status: DRAFT``, ``deployed_*: null`` and ``is_live: false``, and an agent told the person the book "isn't
    running as a paper strategy". One read of the org's running paper books, kept to this strategy's. ``([], None)``
    where paper is not served here; a failed read is said, never raised (the strategy read stands without it).

    ``strategy_id`` None (Q-10636, the strategy search): every running paper book, each with its ``strategy_id``."""
    from . import _toolsets
    from ._pagination import extract_paginated

    if not _toolsets.PAPER_SDK_RELEASED or (
        _toolsets.is_listed_profile() and not _toolsets.listed_paper_enabled()
    ):
        return [], None
    # One strategy's books are asked for by its id (agent-surface-quality S2: the read was the account's first 100
    # books, kept to this one's). The rows are still kept to it below: a keel-api that does not know the filter
    # answers the account's page, as before.
    narrow = {} if strategy_id is None else {"strategy_id": strategy_id}
    try:
        answer = client.get(
            "/v1/deployments", capital_class="practice", limit=_PAPER_BOOKS_READ, **narrow
        )
    except Exception as e:  # noqa: BLE001 — an advisory read never fails the answer it rides
        return [], f"This strategy's paper books were not read ({e})."
    items, _cursor = extract_paginated(answer)
    books: list[dict[str, Any]] = []
    for row in items:
        if not isinstance(row, dict) or (
            strategy_id is not None and row.get("strategy_id") != strategy_id
        ):
            continue
        status = str(row.get("status") or "").upper()
        books.append(
            {
                **({} if strategy_id is not None else {"strategy_id": row.get("strategy_id")}),
                "book": row.get("deployment_id"),
                "version": row.get("deployed_version_string"),
                "state": _PAPER_STATE_WORDS.get(status, status.lower() or None),
                "since": row.get("deployed_at"),
            }
        )
    return books, None


def paper_line(books: list[dict[str, Any]], newest: Any) -> str | None:
    """One line for the strategy's paper books, or None with none. Names each book's version, and the newest version
    when a book runs an older one (a book keeps its version until it is updated)."""
    if not books:
        return None
    from ._strategy_view import _short_date

    def one(book: dict[str, Any]) -> str:
        bits = [str(book.get("version") or "a version"), str(book.get("state") or "running")]
        since = _short_date(book.get("since"))
        if since:
            bits.append(f"since {since}")
        return f"{book.get('book')} ({', '.join(bits)})"

    head = "On paper (simulated): " + (
        f"book {one(books[0])}"
        if len(books) == 1
        else f"{len(books)} books, " + "; ".join(one(b) for b in books)
    )
    older = sorted(
        {str(b.get("version")) for b in books if b.get("version") and newest is not None}
        - {f"v{newest}"}
    )
    if older:
        head += f". The newest version is v{newest}; a book keeps its version until it is updated"
    return head + "."


#: What the answer's `paper.words` adds to the line: which fields count real capital only, and the book's own read.
PAPER_FIELDS_WORDS = (
    "`metadata.status`, `deployed_*` and `is_live` describe real-capital deployments only; "
    "keel_live_monitor with a book's deployment_id reads that book."
)


def _library_read(client: Any, strategy_id: str, version: str) -> OutcomeResult | None:
    """L2-86 (A-25), level 1 on: a ``str_…`` id this account's strategy read does not find, read as the block the
    blocks read serves (a Keel library signal: ``signals search`` returns it by this id, and it lives in Keel's own
    account). The answer is that block read, as ``keel_blocks_get`` answers it, with one line saying what it is. None
    when level 1 is off or the blocks read finds nothing either (the refusal is then today's)."""
    from ._toolsets import level1_on

    if not level1_on():
        return None
    from .get_by_ref import library_block

    ref = strategy_id if _is_head(version) else f"{strategy_id}@{version}"
    block = library_block(client, ref)
    if block is None:
        return None
    what = "a Keel library" if block.get("scope") == "library" else "a shared"
    kind = block.get("kind") or "block"
    words = (
        f"{strategy_id} is {what} {kind}, not a strategy of this account: this is its block read "
        f'(keel_blocks_get(block="{strategy_id}")), its source included when shown.'
    )
    return OutcomeResult(run_id=strategy_id, share_url=None, extra={**block, "words": words})


def _reads() -> Any:
    """The call's read pool (:class:`._backtest_view.ReadPool`, agent-surface-quality S2; report M: six sequential
    requests, 731 ms p50, since v1.220). None of the strategy read's first reads needs another's answer."""
    from ._backtest_view import ReadPool

    return ReadPool()


def _addresses_call(ref: str) -> dict[str, Any] | None:
    """Level 1 (RW-44, L2-16; round 3b item 24): where this version's settings are read with their addresses, the
    names `settings` on keel_strategy_compose takes. On the answer, never in the hosted description (QD-85)."""
    from ._handoff import answer_next_call

    return answer_next_call(
        "keel_research_get",
        {"subject": ref},
        "Lists this version's settings with their addresses, the names `settings` on keel_strategy_compose takes.",
    )


def _start_settings(reads: Any, client: Any, ref: str | None) -> Any:
    """The settings read (L2-90), started as soon as the version is known, when the answer will carry it: a study
    reference and a served addresses call, exactly when the sequential handler made it. None otherwise."""
    if ref is None or _addresses_call(ref) is None:
        return None
    from ._settings_view import settings_block

    return reads.start(settings_block, client, ref)


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    with _reads() as reads:
        return _read_strategy(args, ctx, reads)


def _read_strategy(args: dict, ctx: ToolContext, reads: Any) -> OutcomeResult:
    strategy_id: str = (args.get("strategy_id") or "").strip()
    if not strategy_id:
        raise KeelError(
            "Missing required `strategy_id`.",
            error_code="missing_strategy_id",
            exit_code=2,
            suggestion="Pass the strategy id as the positional argument.",
        )

    version: str = (args.get("version") or "HEAD").strip() or "HEAD"
    include_source: bool = bool(args.get("include_source", False))
    include_versions: bool = bool(args.get("include_versions", False))
    include_ownership_hint: bool = not bool(args.get("skip_readiness", False))

    client = ctx.get_client()

    # Every read the answer needs that waits on no other answer, started together (S2); taken below in the order
    # they were always made. `include=graph` asks keel-api for the derived graph model (pipeline blocks, universe,
    # globals, execution) beside the metadata — the strategy card's glass box renders from it (Q-1505, D2.2
    # render-only: the server derives, the card draws). Best-effort on the server side: a source that will not
    # parse comes back without `graph`, never as an error.
    meta_read = reads.start(client.get, f"/v1/strategies/{seg(strategy_id)}", include="graph")
    versions_read = (
        reads.start(client.get, f"/v1/strategies/{seg(strategy_id)}/versions")
        if include_versions
        else None
    )
    version_read = reads.start(_read_version, client, strategy_id, version)
    ownership_read = (
        reads.start(fetch_ownership_projection, ctx, strategy_id)
        if include_ownership_hint
        else None
    )
    books_read = reads.start(paper_books, client, strategy_id)
    runs_read = reads.start(_list_runs_marked, client, strategy_id)
    standing_read = reads.start(standing_fields, client, strategy_id, version)

    try:
        meta = reads.take(meta_read)
    except NotFoundError:
        library = _library_read(client, strategy_id, version)
        if library is not None:
            return library
        raise NotFoundError(
            f"Strategy not found: {strategy_id}",
            suggestion=f"{tool_ref('keel_strategy_search')} lists the available strategies.",
        )

    from ._toolsets import is_listed_profile

    # The LISTED result carries allow-listed projections of keel-api's rows
    # (Q-2268, `_listed_projection`): no org id, storage key, content or
    # lock hash, deployment id or raw commit provenance. The view below is
    # built from the whole row either way; the CLI keeps the whole row.
    listed = is_listed_profile()
    # Round 3b item 34 (L2-26): the latest run's metrics without the store path while level 1 is on (the same
    # object, so today's bytes, while it is off).
    if isinstance(meta, dict) and isinstance(meta.get("latest_backtest_metrics"), dict):
        from ._backtest_view import without_store_path

        trimmed = without_store_path(meta["latest_backtest_metrics"])
        if trimmed is not meta["latest_backtest_metrics"]:
            meta = {**meta, "latest_backtest_metrics": trimmed}
    body: dict[str, Any] = {"metadata": listed_strategy_metadata(meta) if listed else meta}

    if versions_read is not None:
        try:
            versions = reads.take(versions_read)
            body["versions"] = _listed_versions(versions) if listed else versions
        except KeelError as e:
            body["versions_error"] = str(e)

    # ONE read of the version serves `include_source`, the view and the
    # Code tab. A non-HEAD ref that names no version raises here (Q-7657).
    version_payload, version_unread = reads.take(version_read)
    source_text: str | None = version_payload.get("source") if version_payload else None
    if include_source and version_payload is not None:
        body["source"] = pick(version_payload, LISTED_SOURCE_FIELDS) if listed else version_payload
        body["version"] = version
    elif version_unread is not None and (include_source or not _is_head(version)):
        body["source_error"] = (
            version_unread
            if _is_head(version)
            # Said in the result, because the view is absent: HEAD's is never
            # drawn under a request for another version.
            else f"Version {version!r} was not read ({version_unread}), so no view of it is "
            "shown; HEAD's is not shown in its place."
        )

    body["resource_uri"] = f"keel://strategy/{strategy_id}/source"
    if ownership_read is not None:
        body.update(ownership_envelope_fields(reads.take(ownership_read)))

    # V-6 (ratified 2026-09-19): every strategy link lands in the editor.
    # Routed through the ONE owner of app-URL shape, never an f-string.
    from .open_in_app import app_url_for

    hero_url = app_url_for("strategy", strategy_id, ctx)

    # The derived view (PLAN §4.2) — the structure, the header, the size
    # and the markdown every text host relays. Best-effort: a source the
    # server could not parse comes back without `graph`, and the envelope
    # simply carries no view rather than failing the read.
    from ._strategy_view import build_view

    # Q-10630: the strategy's running paper books, which the row's `status` and `deployed_*` (real capital) do not say.
    books, paper_error = reads.take(books_read)
    newest = meta.get("current_sequence") if isinstance(meta, dict) else None
    on_paper = paper_line(books, newest)
    if on_paper is not None:
        body["paper"] = {"books": books, "words": f"{on_paper} {PAPER_FIELDS_WORDS}"}
    elif paper_error is not None:
        body["paper"] = {"books": [], "error": paper_error}

    runs, marks = reads.take(runs_read)
    # The strategy's newest runs, every status (Q-2269): the run ids
    # `keel_backtest_summarize`, `keel_backtest_compare` and
    # `keel_share_create` take, so "my latest backtest" resolves from here.
    # Q-11063: the user's own runs; the variation runs left out are counted beside them.
    own, varied = own_runs(runs)
    body["recent_runs"] = recent_runs(own)
    left_out = runs_left_out(varied, len(runs or []))
    if left_out is not None:
        body["recent_runs_left_out"] = left_out
    view = None
    ref = None
    settings_read = None
    if version_payload is None and not _is_head(version):
        # The requested version was not read: no view, and HEAD apart.
        head = meta.get("current_sequence") if isinstance(meta, dict) else None
    else:
        # The Code tab renders the strategy's own source, so the view carries it.
        graph, view_meta, head = _version_view_inputs(meta, version, version_payload, source_text)
        # Q-8741: the version the card describes, as a study names it (a screen's graph declares outputs: none)
        if not _is_screen(graph):
            ref = study_ref(
                strategy_id,
                view_meta.get("current_sequence"),
                meta.get("kind") if isinstance(meta, dict) else None,
            )
        # The two reads that need the version's answer start now, beside the evidence choice (S2).
        settings_read = _start_settings(reads, client, ref)
        units_read = reads.start(screen_units, client, strategy_id) if _is_screen(graph) else None
        evidence = _representative_evidence(
            runs, view_meta, variation_check(client, known_hashes(meta, version_payload), marks)
        )
        view = build_view(
            graph,
            view_meta,
            url=hero_url,
            source=source_text,
            evidence=evidence,
            head_version=head,
            # A screen names its outputs in their units and view labels, as
            # compose's save does (Q-3639); a strategy makes no extra read.
            units=reads.take(units_read) if units_read is not None else None,
            paper_line=on_paper,
        )
    if view is not None:
        body["view"] = view
    if ref is not None:
        body["study_ref"] = ref
        addresses = _addresses_call(ref)
        if addresses is not None:
            body["addresses"] = addresses
            # L2-90 (A-19), level 1 on: the settings themselves, each address with its value and what it is, from
            # the same address list (agents read the 35 to 47 KB strategy, a study or a diff to find them).
            settings = reads.take(settings_read) if settings_read is not None else None
            if settings is not None:
                body["settings"] = settings
    if head is not None:
        # HEAD's context, beside the requested version's view — never in it
        # (ChatGPT R4 #1).
        body["head_summary"] = {
            "version": head,
            "name": meta.get("name") if isinstance(meta, dict) else None,
        }

    body.update(reads.take(standing_read))

    # Card + per-surface render hints (spec 06 R2/R3) — render-only.
    from ._render import card_render_block

    body["render"] = card_render_block(
        "strategy",
        fallback_url=hero_url,
        ctx=ctx,
        embed_id=strategy_id,
    )

    return OutcomeResult(
        run_id=strategy_id,
        hero_url=hero_url,
        share_url=None,
        resource_uri=f"keel://strategy/{strategy_id}/source",
        extra=body,
    )


DESCRIPTION = (
    "Render a saved strategy as its structure card — a version's commit id alone "
    "is `keel_strategy_history`, with no card. `version` (HEAD, tag, sequence number or "
    "commit id) selects the version the card's structure, evidence and Code tab "
    "describe and `include_source=true` returns (a non-HEAD read names HEAD apart, "
    "as `head_summary`); `include_versions=true` lists recent versions; "
    "`recent_runs` lists its newest runs (up to 5) by the `run_id` "
    "`keel_backtest_summarize`, `keel_backtest_compare` and `keel_share_create` "
    "take. Changing it is `keel_strategy_compose`."
)

#: L2-48 (T29): W15, W33, W34 and J14 Sonnet passed `recent_runs` as an argument: named beside the `include_*` inputs,
#: it read as one. With level 1 on it is the answer's, reworded in place at the same length (QD-85: no hosted
#: characters added): the CLI's and local server's copy, and the hosted copy for the new definitions.
RECENT_RUNS_EDIT = (
    "`recent_runs` lists its newest runs (up to 5) by the `run_id` `keel_backtest_summarize`, "
    "`keel_backtest_compare` and `keel_share_create` take.",
    "the answer's `recent_runs` has up to 5 last runs by the `run_id` `keel_backtest_summarize`, "
    "`keel_backtest_compare`, `keel_share_create` take.",
)
if (
    len(RECENT_RUNS_EDIT[0]) != len(RECENT_RUNS_EDIT[1])
    or DESCRIPTION.count(RECENT_RUNS_EDIT[0]) != 1
):
    raise ValueError(
        "L2-48: the recent_runs edit must apply once to the description, at the same length"
    )

#: What the CLI and the local server add while level 1 is on (`standing_fields`).
LEVEL1_SENTENCE = (
    " `stage` (never_run, tested, on_paper, live, set_aside, retired), its running `books`, its "
    "`family` and its `parts` (clock, coin rule, components, shape) say where it stands."
)

#: The level 1 copy as edits of :data:`DESCRIPTION` (the hosted connector's reviewed copy and the local one alike).
#: agent-surface-quality (spec 01 §3, lane K1): the opening says what the person gets and when the read applies; the
#: closing names the sibling it is not.
LEVEL1_EDITS = (
    RECENT_RUNS_EDIT,
    (
        "Render a saved strategy as its structure card — a version's commit id alone is "
        "`keel_strategy_history`, with no card.",
        "Shows one saved strategy as its card: its rules, settings, where it stands and its newest "
        "backtests; a version's commit id alone is `keel_strategy_history`. Use this when the person asks "
        "what a strategy does or how it stands, or before changing or testing it, so the change starts "
        "from the saved version.",
    ),
    (
        "Changing it is `keel_strategy_compose`.",
        "Not for changing it (`keel_strategy_compose`).",
    ),
)


STRATEGY_GET = register(
    OutcomeTool(
        name="keel_strategy_get",
        required_action="strategy.read",
        cli_path=("strategy", "get"),
        toolset="read-only",
        # grounded-in: system/chat/tool_usage.md:8 (state analysis — what does
        # the current pipeline produce, is the change compatible with its
        # structure); system/chat/collaboration.md §4/§7 (plan the change from the real types/slots,
        # not memory); context-architecture-design Part F (search → get → fork).
        description=DESCRIPTION,
        # The CLI and the local server, level 1 on: the hosted text (ASQ-18), then where a strategy stands.
        level1_description=with_edits(DESCRIPTION, LEVEL1_EDITS) + LEVEL1_SENTENCE,
        listed_level1_description=LEVEL1_EDITS,
        input_schema={
            "type": "object",
            "required": ["strategy_id"],
            "properties": {
                "strategy_id": {
                    "type": "string",
                    "x-cli-positional": True,
                    "description": "Strategy id (e.g. `str_abc123`).",
                },
                "version": {
                    "type": "string",
                    "default": "HEAD",
                    "description": "Version ref (HEAD, tag, sequence number, or commit id).",
                },
                "include_source": {
                    "type": "boolean",
                    "default": False,
                    "description": "Also fetch the DSL source at `version`.",
                },
                "include_versions": {
                    "type": "boolean",
                    "default": False,
                    "description": "Also list the most recent versions (up to 50, newest first).",
                },
                "skip_readiness": {
                    "type": "boolean",
                    "default": False,
                    "description": (
                        "Leave the strategy's readiness fields (next step, missing "
                        "evidence) out of the result."
                    ),
                },
            },
        },
        annotations={
            "title": "Show a Strategy",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        handler=_handler,
    )
)
