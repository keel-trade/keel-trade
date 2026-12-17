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

from . import register
from ._base import Level1, OutcomeResult, OutcomeTool, ToolContext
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
}
#: The inputs passed to ``POST /v1/find`` as given; the service decides which a question takes.
FIND_INPUTS = ("where", "ref", "since", "config", "on", "family", "limit", "cursor")
#: What each question this tool answers itself takes.
OWN_INPUTS = {
    "overview": frozenset({"since"}),
    "get": frozenset({"refs"}),
    "markets": frozenset({*MARKETS_PROPERTIES, "limit", "cursor"}),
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
        input={k: args[k] for k in extra},
    )


def _with_next(answer: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    cursor = answer.get("next_cursor")
    if isinstance(cursor, str) and cursor:
        call = {**_given(args), "question": args["question"], "cursor": cursor}
        answer["next"] = {"tool": "keel_find", "args": call}
    return answer


def _ask_service(client: Any, question: str, args: dict[str, Any]) -> dict[str, Any]:
    unknown = sorted(set(_given(args)) - set(FIND_INPUTS))
    if unknown:
        # The service checks which of FIND_INPUTS a question takes; anything outside them is refused here.
        raise _refuse_extra(question, unknown, args, FIND_INPUTS)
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
            input={"question": question},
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
    if question == "measures" and not _given(args):
        from ._toolsets import level1_on

        if level1_on(MEASURES_CAPABILITY):
            # L2-92: every id, its unit and what it reads, in one page; with a family, today's full definitions
            return measures_index(client)
    return _with_next(_ask_service(client, question, args), args)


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
                "overview (`since`); get (`refs`); facets (`where`); like, near, tried, runs (`ref`); since (`since`); "
                "exists (`config`, `on`); measures (`family`); markets (`as_of`, `pick`, …)."
            ),
        },
        "refs": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 1,
            "maxItems": 25,
            "description": "get: 1 to 25 references, each as an answer returned it.",
        },
        "ref": {
            "type": "string",
            "description": (
                "like, near, tried, runs: the reference asked about (a strategy or version for like, runs)."
            ),
        },
        "where": {
            "type": "object",
            "description": (
                "facets: any of kind (strategy, signal, screen, book, study, record, project), stage, sitting, "
                "clock, coin_rule, components, project, family, shape, had_book, record_kind, choice."
            ),
        },
        "since": {
            "type": "string",
            "description": (
                "overview, since: a time with its zone or any reference. Without it, the account's last write."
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
            "description": "Cards a page (default 25).",
        },
        "cursor": {
            "type": "string",
            "description": "The `next_cursor` of the answer before.",
        },
    },
}

DESCRIPTION = (
    "One question about the account's things, chosen by `question`: `overview` (the account in one 8 KB read: "
    "running strategies first (paper or live), those that once ran, the rest grouped, open records, preferences, "
    "what is left of each allowance, what changed); "
    "`get` (1 to 25 `refs`, one card each); `facets` (things by kind, stage, work session, timeframe, coin rule, component, "
    "project, family, shape, with a count per value); `like` (same shape, or one part different); `near` (what a "
    "thing came from, what derives from it, rests on it, uses it, follows it); `since` (saves, runs, starts, "
    "stops and records in order); `exists` (a config's results on given conditions, by grade); `tried` (the tries "
    "behind a config or a choice); `runs` (a version's own backtests, newest first); `measures` (each measure's id, definition and the minimum data it needs); `markets` (volume and "
    "listing day; the coins a rule picks as of a day). 25 cards a page with `cursor`. A read: it stores nothing."
)

LISTED_DESCRIPTION = (
    "Reads this account, 25 a page; stores nothing. Questions: overview (running strategies, paper or live, "
    "first; the rest grouped; open records; preferences; allowances left; changes since `since`); get (up to 25 "
    "`refs`); facets (counts by kind, stage, work session, timeframe, coin rule, component, project, family, "
    "shape); like (same shape or one part different); near (what a thing came from, rests on, uses); since (events "
    "in order); exists (a config's results on given conditions); tried (the attempts behind one), runs; measures "
    "(ids, minimum data); markets (volume, listing day, a rule's coins on a day)."
)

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
