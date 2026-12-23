"""`keel_find`: one required question about the account's things (level 1, tool spec T4, T7, T10, T17; lane D7).

Nothing answered "what have I tried like this", "what does this rest on", "what changed since Tuesday" or "do I
already have this result": each was the agent's own search across lists. The hosted connector also had no read
for "where things stand" or for the markets.

**One hosted read (QD-85).** The hosted description budget has room for two level 1 tools, so this one read also
answers what ``keel_overview``, ``keel_get`` and ``keel_markets`` answer. ``question`` is required, one of:

=============  ===========================================  =====================================================
``question``   Takes                                        Reads
=============  ===========================================  =====================================================
``overview``   ``since``                                    ``GET /v1/overview`` (:func:`overview.read_overview`)
``get``        ``refs``                                     ``POST /v1/get`` (:func:`get.read_cards`)
``facets``     ``where``, ``limit``, ``cursor``             ``POST /v1/find``, question ``facets``
``like``       ``ref``, ``limit``, ``cursor``               ``POST /v1/find``, question ``like``
``near``       ``ref``, ``limit``, ``cursor``               ``POST /v1/find``, question ``near``
``since``      ``since``, ``limit``, ``cursor``             ``POST /v1/find``, question ``since``
``exists``     ``config``, ``on``, ``limit``, ``cursor``    ``POST /v1/find``, question ``result_exists``
``tried``      ``ref``, ``limit``, ``cursor``               ``POST /v1/find``, question ``tried`` (lane C3's block)
``runs``       ``ref``, ``limit``, ``cursor``               ``POST /v1/find``, question ``runs`` (L2-16, Q-10076)
``measures``   ``family``, ``limit``, ``cursor``            ``POST /v1/find``, question ``measures`` (lane B-4)
``work``       ``where``, ``limit``, ``cursor``             ``POST /v1/find``, question ``work`` (``_work.py``)
``markets``    ``as_of``, ``pick``, ``asset_classes``, …    The universe routes (:func:`markets.read_markets`)
=============  ===========================================  =====================================================

- The seven ``POST /v1/find`` questions are lane C4's (``handoffs/C4.md`` §4): the service checks what each takes
  and refuses the rest (``FIND_BAD_INPUT``). The three questions this tool answers itself (overview, get, markets)
  refuse here, before any request, any input they do not take: an input is never dropped.
- ``overview`` needs the service to list ``overview`` as well as ``find``; asked of a service that does not, it is
  refused before any request.
- Every answer's ``question`` is the tool's name for it (``exists``, never the service's ``result_exists``). A paged
  answer carries ``next``: the call for the next page, filled in.
- A read: nothing is fixed or stored by asking.
- **The records page** (level 3, spec 03 §7.8 item 1): an overview, and any answer that holds a record or a note,
  carries ``records_line``, the line that says where the person sees, changes and deletes them
  (``record.RECORDS_LINE``).
- It exists only while level 1 is on and the service lists ``find``. It is one of the two hosted level 1 tools: its
  listed copy is :data:`LISTED_DESCRIPTION`.

REGISTRATION (the coordinator's, ``handoffs/D7.md``): the module's line in ``OUT/__init__.py::_bootstrap``, its
rows in ``_tool_classes.py`` and ``_annotation_justifications.py``, and ``keel_find`` in
``_toolsets.LISTED_LEVEL1_TOOLS``.
"""

# grounded-in: handoffs/C4.md §3 to §5 (the routes and every question's inputs); QD-85 (one hosted read).

from __future__ import annotations

from typing import Any

from keel.errors import KeelError, UsageError
from keel.hosting import record_measured, record_outcome

from . import register
from ._base import Level1, OutcomeResult, OutcomeTool, ToolContext
from ._work import work_rows, work_supported, work_unsupported
from .get_by_ref import FIND_CAPABILITY, misses_line, normalise_refs, read_cards
from .markets import MARKETS_PROPERTIES, read_markets
from .overview import OVERVIEW_CAPABILITY, SERVICE_TO_TOOL_QUESTION, check_since, read_overview


#: The tool's questions, in the order its description names them.
QUESTIONS = (
    "overview",
    "get",
    "facets",
    "like",
    "near",
    "since",
    "exists",
    "tried",
    "runs",
    "measures",
    "markets",
    "strategies",
    "work",
)
#: The tool's names for the service's ``POST /v1/find`` questions (only ``exists`` differs).
SERVICE_QUESTIONS = {
    "facets": "facets",
    "like": "like",
    "near": "near",
    "since": "since",
    "exists": "result_exists",
    "tried": "tried",
    # L2-16 (Q-10076): one version's own backtests, newest first, paged (never a variation's or Keel's own).
    "runs": "runs",
    "measures": "measures",
    # agentic-finance: jobs in progress and finished, whoever started them, and paper runs about to end.
    "work": "work",
}
#: The inputs passed to ``POST /v1/find`` as given; the service decides which a question takes (``refs``: ``runs`` and
#: ``tried`` take several references in one call, Q5).
FIND_INPUTS = ("where", "ref", "refs", "since", "config", "on", "family", "limit", "cursor")
#: What each question this tool answers itself takes.
OWN_INPUTS = {
    "overview": frozenset({"since"}),
    "get": frozenset({"refs"}),
    "markets": frozenset({*MARKETS_PROPERTIES, "limit", "cursor"}),
    "strategies": frozenset({"where", "limit", "cursor"}),
    "work": frozenset({"where", "limit", "cursor"}),
}
#: Cards a page holds at most (``POST /v1/find``'s bound; a markets page through this tool too).
PAGE_MAX = 25

#: L2-92 (A-21): the capability of keel-api's ``GET /v1/measures`` (every measure in one read, lane B-4).
MEASURES_CAPABILITY = "measures"
#: L2-92: the one line that says where each measure's full definition is read.
MEASURES_INDEX_WORDS = (
    "Every measure: its id, its unit and what it reads. Each one's full definition (which days it counts, how it "
    'annualises, its floor): keel_find(question="measures", family="sharpe"), the family being the first part of '
    "its id."
)


def _reads_line(definition: Any) -> str | None:
    """The first part of a served definition, what the measure reads (``research.measures.Measure.definition`` is
    ``"{reads}; {counts}; {annualised}."``, and only ``reads`` may hold a ``;``)."""
    if not isinstance(definition, str) or not definition:
        return None
    parts = definition.rsplit("; ", 2)
    return parts[0] if len(parts) == 3 else definition


def measures_index(client: Any) -> dict[str, Any]:
    """L2-92 (A-21), level 1 with ``measures`` listed: ``question="measures"`` with no family paged its 37 ids over
    two reads (25 a page), and the unit a terms bar needs sat in each full definition (J03, J05, J11, W22: 7 calls).
    One page now holds every id with its unit and what it reads (``GET /v1/measures``, the list ``POST /v1/find``
    pages), under 8 KB; ``family`` still answers each measure's full definition and floor, as today."""
    served = client.get("/v1/measures")
    rows = served.get("measures") if isinstance(served, dict) else None
    if not isinstance(rows, list):
        raise KeelError(
            "The measures answer has an unsupported shape; nothing was read from it.",
            error_code="invalid_response",
        )
    cards = [
        {
            "ref": row.get("id"),
            "unit": row.get("unit"),
            "reads": _reads_line(row.get("definition")),
        }
        for row in rows
        if isinstance(row, dict)
    ]
    return {
        "question": "measures",
        "cards": cards,
        "total": len(cards),
        "next_cursor": None,
        "families": served.get("families"),
        "words": MEASURES_INDEX_WORDS,
    }


def _given(args: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in args.items() if k != "question" and v is not None and v is not False}


def _refuse_extra(
    question: str, extra: list[str], args: dict[str, Any], takes: frozenset[str] | tuple[str, ...]
) -> UsageError:
    said = ", ".join(f"`{k}`" for k in extra)
    named = ", ".join(f"`{k}`" for k in sorted(takes))
    return UsageError(
        f'question="{question}" does not take {said} (it takes {named}); nothing was read.',
        suggestion=f'keel_find with question="{question}" without {said}.',
        input=valid_example(question, args, takes),
    )


def valid_example(question: str, args: dict[str, Any], takes: Any) -> dict[str, Any]:
    """Q5 (report J §2(c): the refusal's ``example`` repeated the wrong value): the call that works, from what was sent.
    The inputs the question takes are kept; ``ref`` sent to ``get`` is ``refs`` (a list) and ``refs`` sent to a
    one-reference question is its first ``ref``."""
    call: dict[str, Any] = {"question": question}
    for key, value in _given(args).items():
        if key in takes:
            call[key] = value
        elif key == "ref" and "refs" in takes and isinstance(value, str):
            call["refs"] = [value]
        elif key == "refs" and "ref" in takes and isinstance(value, list) and value:
            call["ref"] = value[0]
    return call


def _with_next(answer: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    cursor = answer.get("next_cursor")
    if isinstance(cursor, str) and cursor:
        call = {**_given(args), "question": args["question"], "cursor": cursor}
        answer["next"] = {"tool": "keel_find", "args": call}
    return answer


#: The service questions that take ``refs`` (Q5); any other refuses it here, before a request.
REFS_QUESTIONS = frozenset({"runs", "tried"})


def _ask_service(client: Any, question: str, args: dict[str, Any]) -> dict[str, Any]:
    unknown = sorted(set(_given(args)) - set(FIND_INPUTS))
    if args.get("refs") is not None and question not in REFS_QUESTIONS:
        unknown = sorted({*unknown, "refs"})
    if unknown:
        # The service checks which of FIND_INPUTS a question takes; anything outside them is refused here.
        takes = set(FIND_INPUTS) - (set() if question in REFS_QUESTIONS else {"refs"})
        raise _refuse_extra(question, unknown, args, frozenset(takes))
    body: dict[str, Any] = {"question": SERVICE_QUESTIONS[question]}
    for key in FIND_INPUTS:
        if args.get(key) is not None:
            body[key] = args[key]
    answer = client.post("/v1/find", json=body)
    if not isinstance(answer, dict) or not isinstance(answer.get("cards"), list):
        raise KeelError(
            "The find answer has an unsupported shape; nothing was read from it.",
            error_code="invalid_response",
        )
    served = answer.get("question")
    answer["question"] = (
        SERVICE_TO_TOOL_QUESTION.get(served, served) if isinstance(served, str) else question
    )
    return answer


def overview_unsupported() -> UsageError:
    """``question="overview"`` asked of a service that does not list ``overview``: refused before any request, in
    the shape of every level 1 input refusal (``_base.level1_input_refusal``)."""
    err = UsageError(
        'question="overview" is not supported by this Keel service for this account yet; nothing was sent and '
        "nothing was run.",
        suggestion='keel_find with question="since" lists what changed.',
        input={"question": "overview"},
    )
    err.detail = {
        "reason": "level1_input_unsupported",
        "inputs": ["question"],
        "capabilities": [OVERVIEW_CAPABILITY],
    }
    return err


def answer_question(client: Any, args: dict[str, Any]) -> dict[str, Any]:
    """The answer to ``args["question"]``: the one dispatch both the CLI's and every server's call use."""
    question = args.get("question")
    if question not in QUESTIONS:
        raise UsageError(
            f"`question` is one of {', '.join(QUESTIONS)}; {question!r} is not. Nothing was read.",
            suggestion='keel_find with question="overview".',
            input={"question": "overview"},
        )
    if question in OWN_INPUTS:
        extra = sorted(set(_given(args)) - OWN_INPUTS[question])
        if extra:
            raise _refuse_extra(question, extra, args, OWN_INPUTS[question])
    if question == "overview":
        from ._toolsets import level1_on

        if not level1_on(OVERVIEW_CAPABILITY):
            raise overview_unsupported()
        body = read_overview(client, check_since(args.get("since"), tool="keel_find"))
        return {"question": "overview", **body}
    if question == "get":
        body = read_cards(client, normalise_refs(args.get("refs"), tool="keel_find"))
        words = misses_line(body["cards"])
        return {"question": "get", **body, **({"words": words} if words else {})}
    if question == "markets":
        asked = {k: v for k, v in args.items() if k != "question"}
        body = read_markets(client, asked, tool="keel_find", page_max=PAGE_MAX)
        if body.get("next_cursor"):
            call = {**_given(args), "question": "markets", "cursor": body["next_cursor"]}
            body["next"] = {"tool": "keel_find", "args": call}
        return {"question": "markets", **body}
    if question == "strategies":
        return _strategies(client, args)
    if question == "work":
        if not work_supported():
            raise work_unsupported('question="work"', {"question": "overview"})
        answer = _ask_service(client, question, args)
        answer["cards"] = work_rows(answer["cards"])
        return _with_next(answer, args)
    if question == "measures" and not _given(args):
        from ._toolsets import level1_on

        if level1_on(MEASURES_CAPABILITY):
            # L2-92: every id, its unit and what it reads, in one page; with a family, today's full definitions
            return measures_index(client)
    return _with_next(_ask_service(client, question, args), args)


def _strategies(client: Any, args: dict[str, Any]) -> dict[str, Any]:
    """Q5 (report J §2(g): an agent read the overview, then walked 281 strategies one call at a time): the account's
    strategies as one flat list, 25 a page, each card with its stage, clock, coin rule, components, run count and
    newest runs. The service's ``facets`` with ``kind: strategy`` (and any other ``where`` given); its counts ride
    beside the cards."""
    where = args.get("where")
    if where is not None and not isinstance(where, dict):
        raise UsageError(
            "`where` is an object of facets; nothing was read.",
            suggestion='keel_find with question="strategies" and where={"stage": "tested"}.',
            input={"question": "strategies", "where": {"stage": "tested"}},
        )
    asked = {**args, "question": "facets", "where": {**(where or {}), "kind": "strategy"}}
    answer = _ask_service(client, "facets", asked)
    answer["question"] = "strategies"
    return _with_next(answer, args)


#: Q5: words a free-text ``question`` uses for the flat list of strategies (report J §2(c): ``question: "list"`` and
#: ``"strategies"`` were refused with the eleven names).
STRATEGY_LIST_WORDS = frozenset(
    {"list", "strategy", "my strategies", "all strategies", "list strategies", "all", "everything"}
)
#: What a free-text question answering the overview says (``{asked}`` is the text sent).
FREE_TEXT_WORDS = (
    "{asked!r} is not one of keel_find's questions, so this is the overview. keel_find's questions: {questions}. "
    "A strategy by its words is keel_strategy_search(query={asked!r})."
)


def routed_question(args: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    """Q5: ``args`` with a ``question`` the tool answers: one of :data:`QUESTIONS` in any case as itself; words for the
    strategies list (:data:`STRATEGY_LIST_WORDS`, with nothing sent that ``strategies`` does not take) as
    ``strategies``; any other text, or none, as ``overview`` when
    nothing else was sent but ``since`` (an input is never dropped: with others the call stands and is refused with
    a valid example). Returns the args and the text asked when it was rerouted, else None."""
    question = args.get("question")
    if isinstance(question, str) and question.strip().lower() in QUESTIONS:
        return {**args, "question": question.strip().lower()}, None
    text = question.strip() if isinstance(question, str) else ""
    if text.lower() in STRATEGY_LIST_WORDS and set(_given(args)) <= OWN_INPUTS["strategies"]:
        return {**args, "question": "strategies"}, text
    others = set(_given(args)) - {"since"}
    if others or question is not None and not isinstance(question, str):
        return args, None
    return {**args, "question": "overview"}, text or None


#: A card's kind (``kind``, or ``what`` on a since card) that is a record or an old note, and their ids' prefixes.
_RECORD_KINDS = frozenset({"record", "note"})
_RECORD_PREFIXES = ("rec_", "nte_", "mem_")


def holds_records(answer: dict[str, Any]) -> bool:
    """Whether ``answer`` is about records: an overview (its open records and preferences), or a card that is one."""
    if answer.get("question") == "overview":
        return True
    for card in answer.get("cards") or ():
        if not isinstance(card, dict):
            continue
        if card.get("kind") in _RECORD_KINDS or card.get("what") in _RECORD_KINDS:
            return True
        ref = card.get("ref") or card.get("record_id")
        if isinstance(ref, str) and ref.startswith(_RECORD_PREFIXES):
            return True
    return False


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    from .record import records_line

    answer = answer_question(ctx.get_client(), args)
    if holds_records(answer) and "records_line" not in answer:
        answer["records_line"] = records_line(ctx)
    return OutcomeResult(extra=answer)


INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["question"],
    "properties": {
        "question": {
            "type": "string",
            "enum": list(QUESTIONS),
            "description": (
                "overview (`since`); get (`refs`); facets, strategies, work (`where`); like, near, tried, runs (`ref`); "
                "since (`since`); exists (`config`, `on`); measures (`family`); markets (`as_of`, `pick`, …)."
            ),
        },
        "refs": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 1,
            "maxItems": 25,
            "description": "get, tried, runs: references as answers gave them.",
        },
        "ref": {
            "type": "string",
            "description": (
                "like, near, tried, runs: one reference (a strategy or version for like, runs)."
            ),
        },
        "where": {
            "type": "object",
            "description": (
                "facets: any of kind (strategy, signal, screen, book, study, record, project), stage, sitting, "
                "clock, coin_rule, components, project, family, shape, had_book, record_kind, choice. work: "
                "state (open, recent), type."
            ),
        },
        "since": {
            "type": "string",
            "description": (
                "overview, since: a time with its zone or a reference. Without it, the last write."
            ),
        },
        "config": {
            "type": "string",
            "description": "exists: a version (a strategy reads as its newest).",
        },
        "on": {
            "type": "object",
            "description": (
                'exists: {"conditions_of": "btr_…"} or {"period": {"start", "end"}, "fees"?, "slippage"?, '
                '"init_cash"?}.'
            ),
        },
        "family": {
            "type": "string",
            "description": "measures: one family (sharpe, return, drawdown, …).",
        },
        **{
            name: {**schema, "description": f"markets: {schema['description']}"}
            for name, schema in MARKETS_PROPERTIES.items()
        },
        "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": PAGE_MAX,
            "description": "Cards a page.",
        },
        "cursor": {
            "type": "string",
            "description": "The `next_cursor` of the answer before.",
        },
    },
}

#: agent-surface-quality (spec 01 §3, lane K1): the hosted copy says when the tool applies and what it is not for.
LISTED_DESCRIPTION = (
    "Finds what this Keel account already holds: strategies, backtests, studies, paper and live runs, and the "
    "records kept about them. Use this when the person asks what they have, where they left off or what "
    'changed, or wants to continue earlier work: `question="overview"` answers that in one read. Also: jobs still '
    "open and paper runs about to end (`work`), every strategy as one flat list (`strategies`), one thing or up to 25 by `refs` (`get`), things by kind or "
    "stage (`facets`), similar strategies (`like`), what a result came from and rests on (`near`), events in "
    "order (`since`), whether a setup was already run (`exists`, `tried`), a version's backtests (`runs`), "
    "measure definitions (`measures`), and markets with the coins a rule picks on a day (`markets`). Not for "
    "Keel's building blocks (`keel_components_search`) or how Keel works (`keel_help`). Reads only, 25 a "
    "page."
)

#: The CLI and the local server read the same text (ASQ-18: one text per consumer).
DESCRIPTION = LISTED_DESCRIPTION

TOOL = register(
    OutcomeTool(
        name="keel_find",
        cli_path=("find",),
        toolset="read-only",
        description=DESCRIPTION,
        listed_description=LISTED_DESCRIPTION,
        input_schema=INPUT_SCHEMA,
        annotations={
            "title": "Find in the Account",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        handler=_handler,
        required_action="backtest.research.read",
        # Exists only while level 1 is on and the service lists `find`. On the hosted connector it is listed once
        # `keel_find` is in LISTED_LEVEL1_TOOLS (QD-85; the coordinator's line).
        level1=Level1(FIND_CAPABILITY),
    )
)


#: The lists a find answer holds, first found: what ``result_count`` counts (an overview is one object, not a list,
#: so it records no count).
_ANSWER_LISTS = ("cards", "markets", "coins", "measures")
#: The inputs that name a thing by reference (``query_class`` ``id``) and those that filter (``facet``).
_REFERENCE_INPUTS = ("ref", "refs", "config")
_FILTER_INPUTS = ("where", "family", "pick", "on", "asset_classes")


def record_find_outcome(args: dict[str, Any], extra: dict[str, Any], asked: str | None) -> None:
    """Agent-surface-quality M3 (wired by lane K1): the audit row's closed-set facts of one find: how many things a
    listing answer holds (stored as a band), how the call was read (``words``: free text rerouted to the overview or
    the strategies list; ``id``: a reference; ``facet``: a filter; else ``none``) and whether free text was rerouted
    (``widened``). Never the text sent. A no-op outside a hosted request; the answer is not read or changed."""
    count = next(
        (len(extra[key]) for key in _ANSWER_LISTS if isinstance(extra.get(key), list)), None
    )
    if asked is not None:
        query_class = "words"
    elif any(args.get(key) for key in _REFERENCE_INPUTS):
        query_class = "id"
    elif any(args.get(key) for key in _FILTER_INPUTS):
        query_class = "facet"
    else:
        query_class = "none"
    record_outcome(result_count=count, query_class=query_class, widened=asked is not None)


def _free_text_entry(checked: Any) -> Any:
    """Q5: route the ``question`` (:func:`routed_question`) before the declared-enum check, so free text answers the
    overview (or the strategies list) instead of a refusal; the answer says what was asked and which questions
    exist. Every other call reaches the checked handler unchanged."""
    import functools

    @functools.wraps(checked)
    def entry(args: dict, ctx: ToolContext) -> OutcomeResult:
        routed, asked = routed_question(args or {})
        result = checked(routed, ctx)
        if asked is not None and isinstance(result, OutcomeResult):
            result.extra["asked"] = asked
            if routed["question"] == "overview":
                line = FREE_TEXT_WORDS.format(asked=asked, questions=", ".join(QUESTIONS))
                kept = result.extra.get("words")
                result.extra["words"] = f"{line} {kept}" if isinstance(kept, str) and kept else line
        if isinstance(result, OutcomeResult) and isinstance(result.extra, dict):
            record_measured(record_find_outcome, routed, result.extra, asked)
        return result

    return entry


object.__setattr__(TOOL, "handler", _free_text_entry(TOOL.handler))
