"""`keel_components_search` — discover pipeline components.

Per spec §4 (lines 280-281): collapses
`strategy_components_search` + `strategy_components_after` +
`strategy_components_before` + `strategy_components_dump` and the
`keel components list/search/after/before` CLI verbs into one
outcome.

The handler tries the server's `GET /v1/components` (it exists; it needs
`component.list`) and falls back to the bundled `keel/data/registry.json` on failure. The bundle is the
snapshot this wheel shipped with, so it can trail the server's current
component versions (Q-2500); the server answer is the current one.

Do NOT use this tool to fetch the full param schema for ONE
component — call `keel_components_get` instead.
"""

from __future__ import annotations

import re
from typing import Any

from keel.errors import KeelError
from keel.hosting import record_measured, record_outcome

from . import register
from ._base import OutcomeResult, OutcomeTool, ToolContext


# Categories derived from the bundled registry. Keeping this static
# avoids importing the registry just to populate the MCP inputSchema
# enum — every host paying that cost on tool list would be wasteful.
# If a new category lands the schema is updated alongside the registry
# regeneration (see CLAUDE.md "Generated Artifacts").
_CATEGORIES: tuple[str, ...] = (
    "data_loader",
    "data_transform",
    "forecast_composer",
    "forecast_mapper",
    "indicator",
    "position_manager",
    "position_sizer",
    "regime_detector",
    "risk_manager",
    "signal_composer",
    "signal_transform",
    "slot_op",
    "universe_filter",
)


def _clock_direction_enum() -> tuple[str, ...]:
    """The `clock_direction` vocabulary, read from the one definition.

    Unlike `_CATEGORIES` above this is NOT restated here: importing
    `keel.data.registry` costs nothing at tool-list time (the module only
    loads JSON lazily), and a second copy of a four-word enum is a second
    thing to forget to update.
    """
    from keel.data.registry import CLOCK_DIRECTIONS

    return CLOCK_DIRECTIONS


def _format_entry(comp: dict) -> dict:
    """Shape one registry record into the search-result entry."""
    from keel.data.registry import clock_direction_of, position_search_fields

    entry: dict[str, Any] = {
        "name": comp.get("name"),
        "category": comp.get("category"),
        "description": (comp.get("description") or "").strip().split("\n\n")[0].strip()[:200],
        "input_type": comp.get("input_type", "Any"),
        "output_type": comp.get("output_type", "Any"),
    }
    if comp.get("sub_category"):
        entry["sub_category"] = comp["sub_category"]
    entry.update(position_search_fields(comp))
    from pipeline_engine.component_ranking import deprecation_fields

    entry.update(deprecation_fields(comp))
    direction = clock_direction_of(comp)
    if direction != "keep":
        entry["clock_direction"] = direction
    return _with_branches(entry, comp)


def _with_branches(entry: dict, comp: dict | None = None) -> dict:
    """K2 (L2-71): a composer's entry says what each branch carries (level 1 only; about 60 bytes a composer). Read
    from the record the entry came from when it carries ``composer_inputs`` (the API's row), else from the bundled
    record (the bundled search's rows are a projection that leaves it out). Off: the entry as it is."""
    from ._toolsets import level1_on

    if "branches" in entry or not level1_on():
        return entry
    from .components_help import branch_types_line

    source = comp if isinstance(comp, dict) and "composer_inputs" in comp else None
    if source is None and entry.get("name"):
        from keel.data.registry import get_component_detail

        try:
            source = get_component_detail(str(entry["name"]))
        except KeyError:
            source = None
    line = branch_types_line(source) if source is not None else None
    return {**entry, "branches": line} if line else entry


def _search_bundled(args: dict) -> list[dict]:
    """Fallback path: read from the bundled registry.

    The bundled `search_components` handles the category / type filters of a
    search with no words. `after` / `before` are layered on top here because
    they require traversing the type graph. A `keyword` narrows by
    :func:`keel.search.score.keyword_matches` (the name with its capitals split
    as well as the name, R32) and the one index orders what it kept, for every
    account; with level 1 on, a `query` is ranked by the index too (spec
    08-search §5.2). Off, a `query` is ranked by today's scorer.
    """
    from keel.data.registry import (
        CLOCK_DIRECTIONS,
        get_components_after,
        get_components_before,
        get_components_dump,
        rank_components,
        search_components,
    )

    from ._toolsets import level1_on

    limit = int(args.get("limit") or 20)

    after_name = args.get("after")
    before_name = args.get("before")
    if after_name and before_name:
        raise KeelError(
            "`after` and `before` are mutually exclusive.",
            error_code="usage_error",
            exit_code=2,
            suggestion="Pass either `after` or `before`, not both.",
        )

    if args.get("clock_direction") and args["clock_direction"] not in CLOCK_DIRECTIONS:
        raise KeelError(
            f"Unknown clock_direction {args['clock_direction']!r}.",
            error_code="usage_error",
            exit_code=2,
            suggestion=f"Pass one of {list(CLOCK_DIRECTIONS)}.",
        )

    # Type-flow scoping first — narrows the candidate pool, then we
    # apply the rest of the filters (keyword, category, input/output)
    # in-Python so the agent can combine them naturally.
    candidates: list[dict] | None = None
    if after_name:
        try:
            candidates = get_components_after(after_name)
        except KeyError as e:
            # `str(KeyError)` is the repr of its argument — the message came
            # back wrapped in quotes (Q-2273); its first argument is the text.
            raise KeelError(
                str(e.args[0]) if e.args else "Component not found.",
                error_code="not_found",
                exit_code=3,
                suggestion="Pass a valid component name (see `keel_components_search`).",
            ) from None
    elif before_name:
        try:
            candidates = get_components_before(before_name)
        except KeyError as e:
            # `str(KeyError)` is the repr of its argument — the message came
            # back wrapped in quotes (Q-2273); its first argument is the text.
            raise KeelError(
                str(e.args[0]) if e.args else "Component not found.",
                error_code="not_found",
                exit_code=3,
                suggestion="Pass a valid component name (see `keel_components_search`).",
            ) from None

    include_deprecated = bool(args.get("include_deprecated", False))
    keyword = args.get("keyword")
    query = args.get("query")
    indexed = bool(keyword) or (bool(query) and level1_on())

    if candidates is None and not indexed:
        # No after/before and no index ordering — today's bundled helper.
        kwargs: dict[str, Any] = {"top_k": limit, "include_deprecated": include_deprecated}
        for key in (
            "category",
            "sub_category",
            "input_type",
            "output_type",
            "clock_direction",
            "query",
        ):
            if args.get(key):
                kwargs[key] = args[key]
        # `search_components` already returns the compact format we need.
        return search_components(**kwargs)

    pool = _filtered(get_components_dump() if candidates is None else candidates, args)
    results = pool
    if keyword:
        from keel.search.score import keyword_matches

        results = keyword_matches(pool, keyword)
        if not results and level1_on():
            # Level 1: a keyword no name or description contains answers with what its words rank highest, and
            # the answer says so (KEYWORD_WIDENED); off, an empty answer with its hint and next call, as today
            return [
                _format_entry(c) for c in _index_order(pool, keyword, keep_unranked=False)[:limit]
            ]
    if query and not level1_on():
        # THE one scorer (spec 02 §9.2 item 3) — this overlay used to
        # carry a verbatim copy of the scoring block, which is exactly
        # how two ranking paths drift.
        results = rank_components(results, query)
    elif indexed:
        results = _index_order(results, query or keyword, keep_unranked=not query)
    return [_format_entry(c) for c in results[:limit]]


def _filtered(pool: list[dict], args: dict) -> list[dict]:
    """``pool`` with deprecation visibility (spec 04-R28) and every narrowing filter but ``keyword`` applied."""
    from keel.data.registry import clock_direction_of
    from pipeline_engine.component_ranking import visible

    results = [c for c in pool if visible(c, bool(args.get("include_deprecated", False)))]
    if args.get("category"):
        cat = args["category"].lower()
        results = [c for c in results if (c.get("category") or "").lower() == cat]
    if args.get("sub_category"):
        # spec 03-R63: case-insensitive exact match, as the bundled helper.
        sc = args["sub_category"].lower()
        results = [c for c in results if (c.get("sub_category") or "").lower() == sc]
    if args.get("input_type"):
        results = [c for c in results if c.get("input_type") == args["input_type"]]
    if args.get("output_type"):
        results = [c for c in results if c.get("output_type") == args["output_type"]]
    if args.get("clock_direction"):
        results = [c for c in results if clock_direction_of(c) == args["clock_direction"]]
    return results


#: A ranked answer keeps the components scoring at least this share of the best one (or pinned by name). Measured on
#: the gate's query set (tests/test_search_gate.py), development half: no rank lost at any floor up to 0.5, and the
#: answer 17% smaller in total at 0.4 against today's; 0.5 would drop plausible alternatives (``MOM`` for momentum,
#: ``EWMA`` and ``TEMA`` for a moving average), so 0.4 (QD-94: quality first).
RELATIVE_FLOOR = 0.4


def _index_order(components: list[dict], text: str, *, keep_unranked: bool) -> list[dict]:
    """``components`` in the index's order for ``text`` (spec 08-search §5.1): a name the words say in full first,
    then by score. ``keep_unranked`` (a ``keyword``, which narrows) keeps the ones sharing no word with ``text`` after
    the ranked ones, in their narrowed order; a ``query`` serves only what it ranks, as today's scorer does."""
    from keel.search import rank

    by_name = {c.get("name"): c for c in components}
    hits = [
        h
        for h in rank(text, components=by_name, include_deprecated=True)
        if h.kind == "component" and h.id in by_name
    ]
    if not keep_unranked and hits:
        # the loose tail: a component scoring under this share of the best shares a word or two by chance
        best = max(h.score for h in hits)
        hits = [h for h in hits if h.why or h.score >= RELATIVE_FLOOR * best]
    ranked = [by_name[h.id] for h in hits]
    if keep_unranked:
        seen = {id(c) for c in ranked}
        ranked += [c for c in components if id(c) not in seen]
    return ranked


def _search_via_api(ctx: ToolContext, args: dict) -> list[dict] | None:
    """Try the keel-api endpoint; return None when filter support is
    insufficient so the caller falls back to the bundled path.

    keel-api's `GET /v1/components` (see the API components router
    components.py:165) currently only honors `category`. If the caller
    asked for any other filter — `keyword`, `query`, `input_type`,
    `output_type`, `after`, `before` — the API would silently return
    all 182 components, breaking the agent's search. So we return None
    here and let `_search_bundled` (which implements every filter
    correctly via `keel.data.registry.search_components`) handle it.

    The API endpoint was never extended to the full filter set, so this
    guard is the steady state rather than a temporary one.

    Also returns None on any client-side or transport failure so
    unauthenticated / offline callers keep working unchanged.
    """
    # Server-side support is `category`-only today. Defer to bundled
    # for anything richer.
    unsupported_filters = {
        "keyword",
        "query",
        "input_type",
        "output_type",
        "clock_direction",
        "sub_category",
        "after",
        "before",
    }
    if any(args.get(k) for k in unsupported_filters):
        return None

    try:
        client = ctx.get_client()
    except Exception:  # noqa: BLE001
        return None
    if not client.has_credentials:
        # Signed out, the call would only be refused: the bundle answers.
        return None

    # `GET /v1/components` takes `category` only; `limit` is applied by
    # `_handler` to whichever source answered (Q-2270 — it used to ride as a
    # query param the route never declared, so the API path returned the
    # whole catalogue under a result saying `limit: 20`).
    params: dict[str, Any] = {}
    if args.get("category"):
        params["category"] = args["category"]

    try:
        # `KeelClient.get` splats kwargs into the httpx params dict —
        # passing `params=params` would send a single literal `params`
        # query string. Unpack.
        resp = client.get("/v1/components", **params)
    except KeelError as exc:
        if exc.error_code == "rate_limited":
            raise  # Q-2494: a 429 is the caller's to see, never a silent fallback
        return None
    except Exception:  # noqa: BLE001 — component search fetch best-effort → None on failure
        return None

    # API contract: either {"results": [...]} or a bare list. Normalize
    # to a list of compact entries. `GET /v1/components` returns EVERY
    # component (the library resolves blocks through it), so deprecation
    # visibility is applied here, client-side (spec 04-R28).
    from pipeline_engine.component_ranking import visible

    include_deprecated = bool(args.get("include_deprecated", False))
    if isinstance(resp, dict) and "results" in resp:
        rows = resp["results"]
    elif isinstance(resp, list):
        rows = resp
    else:
        return None
    return [
        _format_entry(c) for c in rows if isinstance(c, dict) and visible(c, include_deprecated)
    ]


#: The inputs that filter a component search without any words (``query_class`` ``facet``).
_FILTER_INPUTS = (
    "category",
    "sub_category",
    "input_type",
    "output_type",
    "clock_direction",
    "after",
    "before",
)


def query_class_of(args: dict) -> str:
    """How a component search read what it was sent, as the audit fact names it (``keel.hosting.
    OUTCOME_QUERY_CLASSES``): ``words`` for a ``query`` (ranked word by word), ``name`` for a ``keyword`` alone (one
    substring of a name or description), ``facet`` for filters alone, ``none`` for none of them."""
    if str(args.get("query") or "").strip():
        return "words"
    if str(args.get("keyword") or "").strip():
        return "name"
    return "facet" if any(args.get(key) for key in _FILTER_INPUTS) else "none"


def record_search_outcome(asked: dict, extra: dict[str, Any]) -> None:
    """Agent-surface-quality M3 (wired by lane K1): the audit row's closed-set facts of one component search: how many
    components it answered (stored as a band), how the call was read, and whether the search was widened to find
    them (a word corrected at one edit, or a keyword widened to its words). Never the text sent. A no-op outside a
    hosted request; the answer is not read or changed."""
    note = extra.get("note")
    keyword_widened = isinstance(note, str) and note == KEYWORD_WIDENED.format(
        keyword=str(asked.get("keyword") or "").strip()
    )
    record_outcome(
        result_count=len(extra.get("results") or ()),
        query_class=query_class_of(asked),
        widened=bool(extra.get("corrected")) or keyword_widened,
    )


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    limit = int(args.get("limit") or 20)
    asked = args  # as sent: a corrected retry below replaces `args`

    # Future-proof structure: try API first, fall back to bundled.
    results = _search_via_api(ctx, args)
    if results is None:
        results = _search_bundled(args)
    corrected = _corrected_retry(args) if not results else None
    if corrected is not None:
        args, results, corrected = corrected
    # ONE place applies `limit`, whichever source answered: the bundled
    # search already stops at it, the API returns its whole list (Q-2270).
    results = [_with_branches(r) if isinstance(r, dict) else r for r in results[:limit]]

    # Level 1 (K4, L2-73, widened by spec 08-search §5.2): the composition or section that answers leads, before the
    # components; what cannot be built says why; a filter that hid a better component says so
    answer = search_answer(args, results)
    more = answer.pop("more", None)
    extra: dict[str, Any] = {**answer, "results": results, "total": len(results), "limit": limit}
    if more:
        extra["more"] = more
    if corrected:
        extra["corrected"] = corrected
        extra["note"] = CORRECTED_NOTE.format(
            asked=", ".join(repr(a) for a in corrected),
            used=", ".join(repr(u) for u in corrected.values()),
        )
    elif not results:
        extra.update(_empty_guidance(args))
    elif _keyword_widened(args, results):
        extra["note"] = KEYWORD_WIDENED.format(keyword=str(args["keyword"]).strip())
    elif args.get("query") and _weak_match(args, results):
        extra["note"] = NEAREST_NOTE
    record_measured(record_search_outcome, asked, extra)
    return OutcomeResult(
        run_id=None,
        hero_url=f"{ctx.app_url}/components",
        share_url=None,
        resource_uri="keel://components/catalog",
        extra=extra,
    )


# ── What a search answers beyond its components (K4, L2-73, widened by spec 08-search §5.2; level 1 only) ───────
#
# J01 Opus spent 11 and 13 searches, and W38 never reached a dry run on any tier, hunting single components for what
# is a composition (a running low, a square root, a value area); "buffer" needed a risk_management section and
# "forward return" a research recipe, neither of which a component search could see. The one index (keel.search)
# ranks components and knowledge sections together, so the answer leads with the section that answers, each a call.

#: The composition patterns topic (``build_data.py`` copies ``REF/patterns``).
COMPOSITION_TOPIC = "composition_patterns"
#: At most this many compositions, and this many other sections, are named (the answer stays under 1 KB more).
MAX_COMPOSITIONS = 2
MAX_READS = 2
#: A composition section ranked this high answers the search (``compose``); another section this high is a read.
COMPOSE_DEPTH = 3
READ_DEPTH = 5
#: A section leads (before the components) when its concept phrase is named or it outscores the best served
#: component by this factor; otherwise it is named after them (``more``). At 1.0 a section a hair above the right
#: component took single-component searches' first place (top 1 below today's: 53 against 55); 1.2 was chosen on the
#: development half and holds on the held-out half (single-component searches 66 / 88 / 95 against today's 52 / 80 /
#: 89).
LEAD_MARGIN = 1.2
_WORDS = re.compile(r"[a-z0-9]+")


def _served_topics() -> set[str]:
    """The doc topics this caller is served (``keel_help``'s own index), so no answer points at a withheld doc."""
    from .help import _bundled_index

    return set(_bundled_index())


#: Q-9756: a query word at least this long that begins a phrase's LAST word names it, the stem an agent types as a
#: keyword (``liquidat`` for ``liquidation``); a shorter word (``liquid``) and every word before the last stay whole.
STEM_MIN = 7


def _names(phrase: str, words: list[str]) -> bool:
    """``phrase`` is named by the query: its words appear in it, in order and side by side, the last one whole or as
    a stem of at least :data:`STEM_MIN` letters (Q-9756)."""
    want = _WORDS.findall(phrase)
    if not want:
        return False
    head, last = want[:-1], want[-1]
    for i in range(len(words) - len(want) + 1):
        got = words[i : i + len(want)]
        if got[:-1] == head and (
            got[-1] == last or (len(got[-1]) >= STEM_MIN and last.startswith(got[-1]))
        ):
            return True
    return False


def _cannot_entry(gap: dict, topics: set[str]) -> dict[str, Any]:
    """One ``cannot`` answer: why, the nearest, and (Q-9755) the read of the section whose strategy builds the
    nearest, in a ``compose`` entry's shape, when the line names one this caller is served.

    FR4-S (BATCH-11): on the CLI the read also says what it ``carries``, the sentence the MCP text line renders
    (``_reading_markdown.CANNOT_READ_WORDS``), and ``next`` is the dry run that takes the section's source (a
    whole-strategy section's own next, ``help.next_reads``): the CLI answers in JSON and renders no text line, so its
    ``cannot[]`` had only why, nearest and the read's command. The CLI writes each call as its command. An MCP answer
    is today's: its text line carries the sentence, and a structured copy put c137 over the search gate's 1 KB
    added-lines limit. The compose takes ``source`` or ``source_file`` only, so the dry run cannot name the section's
    strategy by reference; ``fill`` says the source is the one to supply."""
    entry: dict[str, Any] = {"why": gap["why"], "nearest": gap["nearest"]}
    read = gap.get("read")
    if isinstance(read, str) and read.partition("#")[0] in topics:
        entry.update(standin_read(read))
    return entry


def standin_read(section: str) -> dict[str, Any]:
    """``{read}`` for a section whose strategy builds a ``cannot:`` line's nearest, in a ``compose`` entry's shape; on
    the CLI also ``read.carries`` (the sentence the MCP text line renders, ``_reading_markdown.CANNOT_READ_WORDS``)
    and ``next``, the dry run that takes the section's source (FR4-S). One writer for the components search's
    ``cannot[]`` and, FR6-S6, the CLI ``keel help "<words>"`` matches that are such sections."""
    from keel.surface import current_surface

    from ._reading_markdown import CANNOT_READ_WORDS

    out: dict[str, Any] = {"read": {"tool": "keel_help", "args": {"topic": section}}}
    if current_surface() == "cli":
        out["read"]["carries"] = CANNOT_READ_WORDS.removeprefix("carries ").rstrip(".")
        out["next"] = {
            "tool": "keel_strategy_compose",
            "args": {"dry_run": True},
            "fill": ["source"],
        }
    return out


def search_answer(args: dict, results: list[dict] | None = None) -> dict[str, Any]:
    """Level 1 on only, for a search with words (spec 08-search §5.2):

    * ``compose``: up to two compositions that answer it (the query names a concept phrase, or the index ranks the
      section in its top 3), each with its parts and the read of that SECTION of ``composition_patterns``;
    * ``cannot``: a concept no part builds (the query names it), with why and the nearest, and ``read``, the section
      whose strategy builds the nearest, when the topic names one (Q-9755);
    * ``read``: up to two other knowledge sections the index ranks in its top 5 AND above every served component, as
      the ``keel_help`` topics that read them (``risk_management#buffered-execution-turnover`` for "buffer");
    * ``outside``: the component the words rank first when the ``keyword`` or a filter left it out, and what it takes;
    * ``more`` (served after the components): up to two more sections of the top 5 that rank below the best component,
      an optional read (QD-91: optional reads never ride ``next_call``).

    Empty when off, with no ``query`` or ``keyword``, or when the index ranks no section near the top ("rate of
    change" is a component)."""
    from ._toolsets import level1_on

    asked = " ".join(str(args.get(k) or "") for k in ("query", "keyword")).strip()
    if not asked or not level1_on():
        return {}
    from keel.search import load_index, rank
    from keel.search.build import CANNOT_SECTION

    index = load_index()
    topics = _served_topics()
    served = {r.get("name") for r in results or () if isinstance(r, dict)}
    hits = rank(asked, index=index, topics=topics, components=served, include_deprecated=True)
    out: dict[str, Any] = {}
    # What leads: a pinned composition, or a section the index ranks above every served component
    first = next((n for n, h in enumerate(hits) if h.kind == "component"), len(hits))
    bar = hits[first].score * LEAD_MARGIN if first < len(hits) else 0.0
    leads = {
        h.id
        for n, h in enumerate(hits)
        if h.kind == "section" and (h.why == "concept" or (n < first and h.score >= bar))
    }
    compose = [
        h.id
        for n, h in enumerate(hits)
        if h.id in index.builds and h.id in leads and n < max(COMPOSE_DEPTH, first)
    ][:MAX_COMPOSITIONS]
    if compose:
        out["compose"] = [
            {
                "builds": index.document(sid)["title"],
                "parts": index.builds[sid]["parts"],
                "read": {"tool": "keel_help", "args": {"topic": sid}},
            }
            for sid in compose
        ]
    words = _WORDS.findall(asked.lower())
    gaps = [c for c in index.cannot if any(_names(p, words) for p in c["phrases"])]
    if gaps and COMPOSITION_TOPIC in topics:
        out["cannot"] = [_cannot_entry(c, topics) for c in gaps[:1]]
    others = [
        h.id
        for h in hits[:READ_DEPTH]
        if h.kind == "section"
        and h.id not in compose
        and not (h.id == CANNOT_SECTION and "cannot" in out)
    ]
    reads = [sid for sid in others if sid in leads][:MAX_READS]
    if reads:
        out["read"] = {"tool": "keel_help", "topics": reads}
    outside = _outside(args, asked, served)
    if outside:
        out["outside"] = outside
    more = [sid for sid in others if sid not in reads][:MAX_READS]
    if more:
        # after the components: sections the index ranks below the best component (an optional read, QD-91)
        out["more"] = {"tool": "keel_help", "topics": more}
    return out


def _outside(args: dict, asked: str, served: set) -> str | None:
    """One line when the ``keyword`` or a narrowing filter left out the component the index ranks first for the
    search's words (spec 08-search §3.2: agents pick the wrong category or type more often than the filter helps, and
    "momentum" as a keyword shut out what its words name): the component, what it takes and gives, and what left it
    out. Absent when the best component is served."""
    given = [k for k in ("keyword", *_NARROWING_ARGS) if args.get(k)]
    if not given:
        return None
    from keel.data.registry import get_component_detail, get_components_dump
    from keel.search import rank
    from pipeline_engine.component_ranking import visible

    pool = [c for c in get_components_dump() if visible(c, bool(args.get("include_deprecated")))]
    hits = [
        h
        for h in rank(asked, components={c["name"] for c in pool}, topics=())
        if h.kind == "component"
    ]
    if not hits or hits[0].id in served:
        return None
    comp = get_component_detail(hits[0].id)
    if _passes(comp, args):
        return None  # the narrowing kept it; the page's limit is what left it out
    filters = ", ".join(f"{k}={args[k]!r}" for k in given)
    return (
        f"{comp['name']} ({comp.get('category')}: {comp.get('input_type')} → {comp.get('output_type')}) ranks above "
        f"every result; {filters} left it out."
    )


def _passes(comp: dict, args: dict) -> bool:
    """Whether ``comp`` survives the search's ``keyword`` and narrowing filters (the type-flow ``after`` / ``before``
    included)."""
    from keel.data.registry import get_components_after, get_components_before
    from keel.search.score import keyword_matches

    if not _filtered([comp], args):
        return False
    if args.get("keyword") and not keyword_matches([comp], args["keyword"]):
        return False
    for key, neighbours in (("after", get_components_after), ("before", get_components_before)):
        if args.get(key):
            try:
                if comp["name"] not in {c["name"] for c in neighbours(args[key])}:
                    return False
            except KeyError:
                return False
    return True


#: Q4: a search that found nothing whose word is one edit from one component name answers that name, saying so.
CORRECTED_NOTE = "No component matched {asked}; these are for {used}, one letter away."


def _corrected_retry(args: dict) -> tuple[dict, list[dict], dict[str, str]] | None:
    """Q4 (report N: "rsii" found nothing in either mode): a ``query`` or ``keyword`` that found nothing is searched
    again with each word the index holds nowhere replaced by the one component name (or indexed word) one edit
    away (:func:`keel.search.score.correct`). ``(args, results, {asked: used})`` when that finds components, else
    None (the empty answer stands)."""
    from keel.search.score import correct

    for key in ("query", "keyword"):
        text = str(args.get(key) or "").strip()
        if not text:
            continue
        fixes = correct(text)
        if not fixes:
            continue
        fixed = " ".join(fixes.get(w.lower(), w) for w in text.split())
        retried = {**args, key: fixed}
        results = _search_bundled(retried)
        if results:
            return retried, results, fixes
    return None


#: Level 1: a ``keyword`` no component's name or description contains is answered by its words' ranking, saying so.
KEYWORD_WIDENED = (
    "No component's name or description contains {keyword!r}; these rank highest for its words."
)


def _keyword_widened(args: dict, results: list[dict]) -> bool:
    """Whether the served components are the widened answer to a ``keyword`` that matched none (level 1 only)."""
    keyword = str(args.get("keyword") or "").strip()
    if not keyword or not results:
        return False
    from keel.data.registry import get_component_detail
    from keel.search.score import keyword_matches

    from ._toolsets import level1_on

    if not level1_on():
        return False
    full = []
    for r in results:
        try:
            full.append(get_component_detail(str(r.get("name"))))
        except KeyError:
            return False  # an API row the bundle does not hold: no claim either way
    return not keyword_matches(full, keyword)


#: 3C-37: a ranked search whose best result is a loose match says so first (J01: absence took four to five searches).
NEAREST_NOTE = "Nothing matches closely; these are the nearest."

#: The floor of a close match, in points of :func:`pipeline_engine.component_ranking.score_component` per word of the
#: query: one point is one description mention, so a best result under it shares fewer than one description word per
#: query word. Measured 2026-12-15 on the bundled catalogue: every query naming a component Keel has scored 1.0 or more
#: ("rsi" 4.0, "risk parity" 3.6, "funding rate" 2.2, "price above 50 day moving average bullish filter" 1.0); the
#: searches for parts Keel lacks scored under it ("volume profile" 0.95, "order book imbalance" 0.93, the J01 value
#: area query 0.49).
CLOSE_MATCH_FLOOR = 1.0

_TEXT_ARGS = ("keyword", "query")
_NARROWING_ARGS = (
    "category",
    "sub_category",
    "input_type",
    "output_type",
    "clock_direction",
    "after",
    "before",
)


def _weak_match(args: dict, results: list[dict]) -> bool:
    """Whether the best served result scores under :data:`CLOSE_MATCH_FLOOR` per query word, scored against the
    whole visible catalogue (the bundle every ranked search reads), so one measure holds whatever filters narrowed
    the page."""
    from keel.data.registry import get_components_dump
    from pipeline_engine.component_ranking import rank_components_scored, tokenize_text, visible

    words = tokenize_text(args["query"])
    if not words:
        return False
    include_deprecated = bool(args.get("include_deprecated", False))
    catalogue = [c for c in get_components_dump() if visible(c, include_deprecated)]
    scores = {c.get("name"): s for c, s in rank_components_scored(catalogue, args["query"])}
    best = max((scores.get(r.get("name"), 0.0) for r in results), default=0.0)
    return best / len(words) < CLOSE_MATCH_FLOOR


def _empty_guidance(args: dict) -> dict[str, Any]:
    """``hint`` and ``next_call`` for a search that found nothing (3C-37): what each input does, the categories, and
    the same words as a ranked search with the narrowing filters dropped. No next call when that is the call made."""
    given = [k for k in (*_TEXT_ARGS, *_NARROWING_ARGS) if args.get(k)]
    searched = ", ".join(f"{k}={args[k]!r}" for k in given) if given else "this search"
    hint = (
        f"No component matched {searched}. `keyword` keeps a component whose name contains it or whose description "
        "has a word starting with it; `query` ranks every component by the words it shares with its name, category "
        "and description, leaving out only those that share none; `category`, `sub_category`, `input_type`, "
        "`output_type`, `clock_direction`, `after` and `before` each narrow. Categories: "
        + ", ".join(_CATEGORIES)
        + "."
    )
    out: dict[str, Any] = {"hint": hint}
    words = " ".join(str(args[k]).strip() for k in _TEXT_ARGS if args.get(k))
    if words and {k: args[k] for k in given} != {"query": words}:
        out["next_call"] = {"tool": "keel_components_search", "args": {"query": words}}
    return out


#: Level 1, the hosted connector (QD-85): the reviewed listed copy with its instructions to the model
#: taken out and no fact cut, served only to a caller whose block says `hosted_definitions: "new"`.
#: agent-surface-quality (spec 01 §3, lane K1): the hosted copy says when the tool applies and what it is not for.
_LISTED_LEVEL1_COMPONENTS_SEARCH = (
    "Finds Keel's building blocks for a strategy or screen by keyword, question, category, type or pipeline "
    "position; full contracts, types and slots verified, are `keel_components_get_many` (several). Use this "
    "when building or changing a strategy and looking for the part that does something; domain concepts (beta "
    "hedge, regime) are components. `keyword` narrows, `query` ranks; `category`, `input_type` / "
    "`output_type`, `after` / `before`; `clock_direction` filters to one re-clocking direction. Entries: name, "
    "category, description, input/output type; one in full is `keel_components_get`. Not for how the language "
    "works or worked patterns (`keel_help`)."
)

COMPONENTS_SEARCH = register(
    OutcomeTool(
        name="keel_components_search",
        listed_level1_description=_LISTED_LEVEL1_COMPONENTS_SEARCH,
        # The CLI and the local server, level 1 on: the same text (ASQ-18).
        level1_description=_LISTED_LEVEL1_COMPONENTS_SEARCH,
        required_action="component.list",
        cli_path=("components", "search"),
        toolset="read-only",
        # grounded-in: system/chat/tool_usage.md:21-25 (two-step discovery,
        # new + iterative); system/chat/collaboration.md:39-47 (plan from
        # real types/slots, not names or pattern memory — and :45, search a
        # named domain concept BEFORE selecting; a manual ConstantForecast
        # is not a beta hedge).
        description=(
            "Search Keel's pipeline components by keyword, question, "
            "category, type or pipeline position; the chosen candidates go to "
            "`keel_components_get_many`, which verifies their types and slots. It "
            "matches `keyword` (narrows), a "
            "natural-language `query` (ranks), `category`, `input_type` / `output_type`, "
            "or `after` / `before`; "
            "`clock_direction` "
            "filters to one re-clocking direction (resample raw data fine → coarse, "
            "project signals coarse → fine). Domain concepts (beta hedge, regime) are "
            "components, found here. Returns compact entries (name, "
            "category, description, input/output type); one component's full contract is "
            "`keel_components_get`."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "keyword": {
                    "type": "string",
                    "x-cli-positional": True,
                    "description": (
                        "Case-insensitive substring match against name or description, "
                        "e.g. `momentum` keeps the components mentioning it. `query` adds "
                        "weighted token scoring across name/category/description."
                    ),
                },
                "query": {
                    "type": "string",
                    "description": (
                        "Free-text semantic query — tokens are matched against name, "
                        "category, and description with weighted scoring (name ×3, category "
                        "×2, description ×1); components scored > 0 return ranked by "
                        "relevance. Combined with `keyword` (or the CLI positional "
                        "keyword), the substring narrows first and the query ranks."
                    ),
                },
                "category": {
                    "type": "string",
                    "enum": list(_CATEGORIES),
                    "description": "Restrict to one component category.",
                },
                "sub_category": {
                    "type": "string",
                    "description": (
                        "Restrict to one sub-category, case-insensitive exact match "
                        "(e.g. `trade_reader`, `trade_action`, `trade_factory`)."
                    ),
                },
                "input_type": {
                    "type": "string",
                    "description": (
                        "Restrict to components consuming this type (e.g. `SignalSeries`)."
                    ),
                },
                "output_type": {
                    "type": "string",
                    "description": (
                        "Restrict to components producing this type (e.g. `ForecastSeries`)."
                    ),
                },
                "clock_direction": {
                    "type": "string",
                    "enum": list(_clock_direction_enum()),
                    "description": (
                        "Restrict to components that change the bar clock in one direction. "
                        "`resample` = fine → coarse aggregation of raw data (e.g. 1h OHLCV "
                        "→ 1d). `project` = coarse → fine, holding the last COMPLETED "
                        "coarse bar across the finer grid (e.g. a 1d regime signal driving "
                        "1h execution) — the only safe way to move a signal down. `synth` = "
                        "a data loader minting the entry clock. `keep` = leaves the clock "
                        "untouched (most components)."
                    ),
                },
                "after": {
                    "type": "string",
                    "description": (
                        "Return components that can FOLLOW the named component (their input "
                        "type accepts that component's output)."
                    ),
                },
                "before": {
                    "type": "string",
                    "description": (
                        "Return components that can PRECEDE the named component (their "
                        "output type matches that component's input)."
                    ),
                },
                "include_deprecated": {
                    "type": "boolean",
                    "default": False,
                    "description": (
                        "Also return deprecated components (hidden by default); each "
                        "carries `status` and `replacement_text`. A lookup by name "
                        "(`keel_components_get`) always answers."
                    ),
                },
                "limit": {
                    "type": "integer",
                    "default": 20,
                    "minimum": 1,
                    "description": (
                        "Maximum number of results (default 20); `total` is the number returned."
                    ),
                },
            },
            "required": [],
        },
        annotations={
            "title": "Search Strategy Components",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        handler=_handler,
    )
)
