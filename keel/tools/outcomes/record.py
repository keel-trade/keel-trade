"""`keel_record`: one record about a thing Keel holds, or a preference on the account (level 1, tool spec T1, T13;
lane D7).

A note hung only on a study or a project; nothing could be written on a run, a comparison or a book, and "decided"
and "still open" were not fields. This writes one row through keel-api's ``POST /v1/records`` (lane C1,
``handoffs/C1.md`` §6.1): a hypothesis, terms, a finding, a decision, a review, a stated fact, or a preference.

- **Append-only.** Each call adds one record; nothing is edited or removed by any tool. A correction is a new record
  that ``answers`` the old one. The person can delete their own records in the app.
- **The records page** (level 3, spec 03 §7.8 item 1; F-A1, F-T2): the answer's ``hero_url`` (and so its
  ``url_line``) is keel-app's ``/records``, narrowed to what the record is about (``?about=``) or, for a preference,
  to the preferences (``?kind=preference``). There the person sees every record, preference version and note, changes
  a preference and deletes their own (keel-api's person-only ``DELETE /v1/records/{id}``). :func:`records_url` and
  :data:`RECORDS_LINE` are the one author of that link, which ``keel_find`` and the strategy-notes tools carry too.
- **Who wrote it** comes from the credential, never from the call (C1 §6).
- **The answer is the stored record**, which is also the service's echo of what it applied: ``about.kind`` is the
  kind the reference names and every reference is in its canonical text. ``where`` says where it went; for a
  preference the answer also carries the preferences in force after the write (``GET /v1/records/preferences``).
- **A decision that sets a strategy aside or retires it changes the stage Keel shows** (lane C4 derives the stage
  at read from the newest decision; nothing else is stored for it).
- **No repeat-safe key.** keel-api's write takes none (C1 §10), so a retried call adds a second record; the tool
  offers no key it could not honour.
- It exists only while level 1 is on and the service lists ``records``. It is one of the two hosted level 1 tools
  (QD-85): its listed copy is :data:`LISTED_DESCRIPTION`.

REGISTRATION (the coordinator's, ``handoffs/D7.md``): the module's line in ``OUT/__init__.py::_bootstrap``, its
rows in ``_tool_classes.py`` and ``_annotation_justifications.py``, and ``keel_record`` in
``_toolsets.LISTED_LEVEL1_TOOLS``.
"""

# grounded-in: handoffs/C1.md §4 to §6 (the fixed lists, what each kind takes, the route and its echo); tool spec T1.

from __future__ import annotations

from typing import Any

from keel.errors import KeelError, UsageError

from . import register
from ._base import Level1, OutcomeResult, OutcomeTool, ToolContext, listed_schema
from .open_in_app import _with_query, app_base


#: The capability that gates ``/v1/records`` in keel-api.
RECORDS_CAPABILITY = "records"

#: C1's fixed lists (``research.records``): the kinds a call may write and the choices of a decision or review.
KINDS = ("hypothesis", "terms", "finding", "decision", "review", "stated_fact", "preference")
CHOICES = ("keep", "change", "replace", "go_live", "set_aside", "retire", "no_change")
PREFERENCE_NAMES = ("costs", "cash", "period", "universe", "measures", "bars", "report")
FACT_MAX = 500
RESTS_ON_MAX = 5
#: The choices that change the stage Keel shows for the strategy a decision is about (C4 §2, "Stage").
STAGE_CHOICES = {"set_aside": "set aside", "retire": "retired"}

#: The body keys passed through as given, when given (C1 §6.1). ``about`` is the one the tool reshapes.
_PASSED = ("choice", "review_next_on", "terms", "tests", "stated", "prefers", "answers", "fact")


def body_of(args: dict[str, Any], *, tool: str = "keel_record") -> dict[str, Any]:
    """The ``POST /v1/records`` body for ``args``. Only what was given is sent; the service refuses what a kind does
    not take (never dropped). The fact's length and the count of ``rests_on`` are refused here first, before any
    request, with C1's own bounds."""
    body: dict[str, Any] = {"kind": args.get("kind")}
    about = args.get("about")
    if about is not None:
        body["about"] = {"ref": about.strip() if isinstance(about, str) else about}
    for key in _PASSED:
        if args.get(key) is not None:
            body[key] = args[key]
    fact = body.get("fact")
    if isinstance(fact, str) and len(fact) > FACT_MAX:
        raise UsageError(
            f"`fact` is {len(fact)} characters; a record's fact is at most {FACT_MAX}: one short fact about the "
            "thing, such as a measure and a threshold. Nothing was written.",
            suggestion="The one fact; the evidence goes in `rests_on` as references.",
            input={"fact": f"{fact[:60]}…"},
        )
    rests_on = args.get("rests_on")
    if rests_on is not None:
        refs = [rests_on] if isinstance(rests_on, str) else list(rests_on)
        if len(refs) > RESTS_ON_MAX:
            raise UsageError(
                f"`rests_on` holds {len(refs)} references; a record rests on at most {RESTS_ON_MAX}. "
                "Nothing was written.",
                suggestion=f"The {RESTS_ON_MAX} that carry the evidence.",
                input={"rests_on": refs},
            )
        body["rests_on"] = refs
    return body


def where_of(record: dict[str, Any]) -> str:
    """One sentence: where the record went, and what it changes."""
    about = record.get("about") if isinstance(record.get("about"), dict) else None
    kind = record.get("kind")
    if kind == "preference":
        name = (
            (record.get("prefers") or {}).get("name")
            if isinstance(record.get("prefers"), dict)
            else None
        )
        said = f"Saved on the account as the {name or 'named'} preference; earlier versions stay."
        applied = (record.get("prefers") or {}).get("applied_words")
        # 3D-15 (records are level 1): whether Keel applies this preference today, as the service words it
        return f"{said} {applied}" if isinstance(applied, str) and applied else said
    if about is None:
        return "Saved as a hypothesis about nothing yet; it is listed with the account's records."
    head = f"Saved on {about.get('ref')} ({about.get('kind')})."
    stage = STAGE_CHOICES.get(str(record.get("choice"))) if kind == "decision" else None
    if stage:
        head += f" The stage Keel shows for its strategy is now {stage}."
    terms = record.get("terms") if kind == "terms" else None
    bars = terms.get("bar_words") if isinstance(terms, dict) else None
    if isinstance(bars, list) and bars:
        # 3D-17 (records are level 1): each bar restated in its measure's unit, one line a bar
        head += "".join(f"\n{line}" for line in bars if isinstance(line, str))
    if kind == "terms" and about.get("kind") == "book":
        head += "\n" + TERMS_ON_A_BOOK.format(
            record_id=record.get("record_id"), book=about.get("ref")
        )
    return head


#: Q-9735 (W22: terms recorded about a running book read as binding it; its card kept `terms: []`): which terms a book
#: is held to is set when it starts or is replaced, never by a record written later.
#: Q-10633 (L4-03 ON, both models): the line named the start and the replace as the only thing to do with the record,
#: so agents offered to restart a running book, which the person had not asked for. It now says where the record is
#: read back (keel_find's `near` lists the records about a book, this one included), that the running book keeps
#: running on the terms it started with, and what a replace costs (it stops this book and starts a new record).
TERMS_ON_A_BOOK = (
    "Kept as a record about this book: keel_find with question='near' and ref='{book}' lists it with the book's other "
    "records. The running book keeps running on the terms it started with (its `terms` on keel_find's card of it); "
    "this record does not change them. Terms are set only when a book starts: keel_paper_deploy, or keel_paper_control "
    "with action='replace', which stops this book and starts a new one with its own record, each with terms=[\"{record_id}\"]."
)


#: agent-surface-quality (lane K1): what a later conversation reads a record back with. The overview holds the open
#: records, the newest decisions and findings and the preferences in force; `near` lists the records about one thing
#: (the read :data:`TERMS_ON_A_BOOK` names).
FIND_LINE_ABOUT = (
    'In a later conversation keel_find returns this record: question="overview" lists the account\'s open records, '
    'newest decisions and findings, and question="near" with ref="{about}" lists the records about it.'
)
FIND_LINE_ACCOUNT = (
    'In a later conversation keel_find with question="overview" returns it, with the account\'s open records and the '
    "preferences in force."
)


def find_line_of(record: dict[str, Any]) -> str:
    """One sentence: the read that returns ``record`` in a later conversation, with its reference filled in."""
    about = record.get("about") if isinstance(record.get("about"), dict) else None
    ref = about.get("ref") if about else None
    if record.get("kind") == "preference" or not isinstance(ref, str) or not ref:
        return FIND_LINE_ACCOUNT
    return FIND_LINE_ABOUT.format(about=ref)


def records_url(ctx: ToolContext, *, about: str | None = None, kind: str | None = None) -> str:
    """keel-app's records page for ``ctx``, narrowed to what a record is ``about`` (a reference) or to a ``kind``."""
    return _with_query(f"{app_base(ctx)}/records", {"about": about, "kind": kind})


#: The one line ``keel_find`` and the strategy-notes tools carry (QD-103: it says what the page holds, nothing more).
RECORDS_LINE = (
    "Records, preferences and notes are listed in Keel, where a preference is changed and a record or note is "
    "deleted: {url}"
)


def records_line(ctx: ToolContext, **narrow: str | None) -> str:
    """:data:`RECORDS_LINE` with the records page's link."""
    return RECORDS_LINE.format(url=records_url(ctx, **narrow))


def _narrow_for(record: dict[str, Any]) -> dict[str, str | None]:
    """The records page's narrowing for one stored record: its preferences, or what it is about."""
    about = record.get("about") if isinstance(record.get("about"), dict) else None
    if record.get("kind") == "preference":
        return {"kind": "preference"}
    return {"about": about.get("ref") if about else None}


def _page_for(record: dict[str, Any], ctx: ToolContext) -> str:
    return records_url(ctx, **_narrow_for(record))


def _with_served_example(err: KeelError, body: dict[str, Any]) -> KeelError:
    """L1-44 (W01, J12; Q-10238): a refused preference value's ``example`` (keel-api's one whole ``prefers`` the write
    takes, L2-19) as the refusal's own ``example``, in this tool's input form (``{"kind": "preference", "prefers":
    …}``). It sat inside ``detail`` beside an empty top-level ``example``, the field an agent reads for the call that
    works. Any other refusal is returned as it came."""
    detail = err.detail if isinstance(getattr(err, "detail", None), dict) else {}
    served = detail.get("example")
    if err.input or body.get("kind") != "preference" or not isinstance(served, dict):
        return err
    err.input = {"kind": "preference", "prefers": served}
    return err


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    body = body_of(args)
    client = ctx.get_client()
    # One Idempotency-Key per call (L2-13, Q-9913): a write resent after a lost answer adds one record, not two.
    from ._idempotent import post_keyed

    try:
        record = post_keyed(client, "/v1/records", json=body, kind="record")
    except KeelError as err:
        raise _with_served_example(err, body) from None
    if not isinstance(record, dict) or not isinstance(record.get("record_id"), str):
        raise KeelError(
            "The record answer has an unsupported shape, so it does not show the record as written.",
            error_code="invalid_response",
        )
    extra: dict[str, Any] = {
        # agent-surface-quality (lane K1; report I §2.7: nothing at the end of a session said what the next one
        # finds): where it went and the read that returns it later lead the answer, ahead of the stored record.
        "where": where_of(record),
        "find_line": find_line_of(record),
        "record": record,
        # R8W item 6 (host walk 2026-12-16b P6: after a decision record, "Where do I see my notes?" -> "I can't see
        # the app's layout"): the answer names the page it links, as keel_find and the notes tools already do.
        "records_line": records_line(ctx, **_narrow_for(record)),
        "next": {"tool": "keel_find", "args": {"question": "get", "refs": [record["record_id"]]}},
    }
    if record.get("kind") == "preference":
        prefs = client.get("/v1/records/preferences")
        if isinstance(prefs, dict) and isinstance(prefs.get("preferences"), list):
            extra["preferences_in_force"] = prefs["preferences"]
    return OutcomeResult(hero_url=_page_for(record, ctx), extra=extra)


FACT_WORDS = (
    "One short fact about the thing, at most 500 characters: a measure and a threshold, for example. Not a "
    "transcript, not what was said, not reasoning."
)

INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["kind"],
    "properties": {
        "kind": {
            "type": "string",
            "enum": list(KINDS),
            "description": (
                "finding: what a result showed (`fact`). decision: what was chosen about a strategy (`choice`). "
                "review: a later look at one, with its `choice` and the next date (`review_next_on`). hypothesis: "
                "what a change is expected to do, said before its test (`tests` or `fact`). terms: the bars a run is "
                "judged by (`terms`). stated_fact: a figure from outside Keel (`stated`). preference: a standing "
                "choice for later runs (`prefers`; no `about`: it is the account)."
            ),
        },
        "about": {
            "type": "string",
            "description": (
                "The reference of the thing it is about, as an answer returned it (`str_…@3`, `btr_…`, `stu_…`, "
                "`dep_…`): a strategy, a version, a run, a comparison, a study or its output, a book, a slot, a "
                "portfolio, a project. A version that can move (`@HEAD`, a tag) is refused."
            ),
        },
        "choice": {
            "type": "string",
            "enum": list(CHOICES),
            "description": "A decision's or a review's choice. set_aside and retire change the strategy's stage.",
        },
        "review_next_on": {
            "type": "string",
            "format": "date",
            "description": "A review's next date, YYYY-MM-DD.",
        },
        "terms": {
            "type": "object",
            "description": (
                'Terms: {"bars": [1 to 8 of {"measure": <measure id>, "op": "at_least" | "at_most" | "between", '
                '"value" or "low" and "high", "baseline"?: <a config reference>}], "judged": {"when": "date", '
                '"date": …} | {"when": "after_bars" | "after_trades", "count": n} | {"when": "every_review"}}. '
                'Measure ids are `keel_find` question="measures".'
            ),
        },
        "tests": {
            "type": "object",
            "description": (
                'A hypothesis\'s test: {"changes": {"address": <a setting\'s address>} | {"part": <a part>}, '
                '"direction": "higher" | "lower" | "unchanged", "measure": <a measure id or family>}.'
            ),
        },
        "stated": {
            "type": "object",
            "description": (
                'A fact from outside Keel, marked as stated, never measured: {"figure": {"measure": <family>, '
                '"value": n}} | {"tried_elsewhere": n} | {"table": {"columns": ["date", "coin", "weight" or '
                '"quantity", "price"], "rows": [...]}} (at most 500 rows).'
            ),
        },
        "prefers": {
            "type": "object",
            "description": (
                'A preference: {"name": one of costs, cash, period, universe, measures, bars, report, "value": …}. '
                "Each save adds a version; the newest is in force."
            ),
        },
        "rests_on": {
            "type": "array",
            "items": {"type": "string"},
            "maxItems": RESTS_ON_MAX,
            "description": "Up to 5 references to the evidence (`btr_…`, `stu_…@1/out:…`, …).",
        },
        "answers": {
            "type": "string",
            "description": "The earlier record this one answers (`rec_…`, or an old note's id); a correction.",
        },
        "fact": {"type": "string", "maxLength": FACT_MAX, "description": FACT_WORDS},
    },
}

#: The hosted (listed) parameter copy: the same facts without the money-semantics tokens the listed scan refuses
#: (a stated table's columns are named in the full copy only).
LISTED_INPUT_SCHEMA = listed_schema(
    "keel_record",
    INPUT_SCHEMA,
    descriptions={
        "stated": (
            'A fact from outside Keel, marked as stated, never measured: {"figure": {"measure": <family>, '
            '"value": n}}, {"tried_elsewhere": n} or {"table": {"columns": [...], "rows": [...]}} with fixed '
            "columns, at most 500 rows."
        ),
    },
)

#: The hosted copy (agent-surface-quality spec 01 §3, lane K1): what the person would call it first, then when a
#: record is worth writing, then the sibling tools it is not, then the facts the December copy carried.
LISTED_DESCRIPTION = (
    "Saves what was learned or decided so a later conversation can pick it up: a finding, a decision with its "
    "`choice`, a hypothesis, terms, a stated outside fact or an account preference. Use this when a "
    "comparison, check or study has reached a conclusion (keep, change, set aside, retire), when the person "
    "says what they expect or what bar a result has to clear before a test, or when they state a rule for "
    "every later run (costs, period, coins). `about` names the strategy, version, run, study or book; "
    "`keel_find` returns records as the account's history. A decision that sets a strategy aside or retires "
    "it changes the stage Keel shows. Not for changing a strategy (`keel_strategy_compose`) or a free-text "
    "note on one (`keel_strategy_notes_add`). Append-only: a correction `answers` the earlier record."
)

#: The CLI and the local server read the same text (ASQ-18), then the two facts that are theirs: a retried call
#: is a second record, and `keel_get` (not on the hosted connector) reads one.
DESCRIPTION = (
    LISTED_DESCRIPTION
    + " A retried call adds a second record. Records are found with `keel_find` and read "
    "with `keel_get`."
)

TOOL = register(
    OutcomeTool(
        name="keel_record",
        cli_path=("record",),
        toolset="backtest",
        description=DESCRIPTION,
        listed_description=LISTED_DESCRIPTION,
        input_schema=INPUT_SCHEMA,
        listed_input_schema=LISTED_INPUT_SCHEMA,
        annotations={
            "title": "Add a Record",
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
            "openWorldHint": False,
        },
        handler=_handler,
        required_action="backtest.research.update",
        rate_tier="mutation",
        # Exists only while level 1 is on and the service lists `records`. On the hosted connector it is listed
        # once `keel_record` is in LISTED_LEVEL1_TOOLS (QD-85; the coordinator's line).
        level1=Level1(RECORDS_CAPABILITY),
    )
)
