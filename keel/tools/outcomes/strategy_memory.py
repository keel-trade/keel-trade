"""`keel_strategy_notes_read` / `keel_strategy_notes_add` — notes on a strategy.

Renamed from `keel_strategy_memory_read` / `keel_strategy_memory_write` on
2026-10-01 (Q-2080): "memory" named the table, not what a user keeps; the
old names are callable aliases (`_toolsets.TOOL_ALIASES`).

Both tools live in one module because they're tightly coupled — read and
write of the same underlying `platform.strategy_memory` table.

The API endpoints `GET/POST /v1/strategies/{id}/memory` are shipped as
part of Phase 2E. 404s now mean the strategy itself isn't visible to the
caller (cross-org or missing), not "endpoint pending" — surface them
as `NotFoundError` so the agent gets a precise error.

Do NOT use these to mutate strategy source — call `keel_strategy_compose`.

**Level 1 (tool spec T1; lane D7).** ``keel_strategy_notes_add`` gains one level 1 input, ``about`` (capability
``records``): a reference to any thing Keel holds. Given, the note is written into the one list of records (lane
C1's ``POST /v1/records``) as a ``finding`` about that thing, its text the record's fact (at most 500 characters),
and the answer is the stored record. Not given, the call is today's, byte for byte, and the note lands in
``platform.strategy_memory`` as before; the records list already reads those notes in place (C1 §7), so every note
is in the one list either way. ``role`` cannot ride a record (a record's author comes from the login), so
``role="user"`` beside ``about`` is refused before any request.

**The records page (level 3, spec 03 §7.8 item 1; F-T2).** Asked "where do I see my notes", an agent could only say
it could not confirm the app shows them anywhere: it did not. keel-app's ``/records`` now lists them (both stores).
With level 1 on and ``records`` listed, every answer of both tools carries ``records_line``
(``record.RECORDS_LINE``), the records page narrowed to this strategy. Off, the answers are today's, byte for byte
(the page is the 404 for that account, as ``/v1/records`` is).
"""

from __future__ import annotations

import time
from typing import Any

from keel.api_path import seg
from keel.errors import KeelError, NotFoundError

from . import register
from ._base import (
    OutcomeResult,
    OutcomeTool,
    ToolContext,
    level1_given,
    listed_schema,
    require_applied,
)
from ._surface_hints import strategy_ids_hint
from .open_in_app import app_url_for


#: Fields a served note NEVER carries (Q-2080 / FINDINGS F5): the id of the
#: conversation another surface wrote the note from identifies that
#: conversation, not the note, and recalling the note needs none of it.
_NOTE_PRIVATE_FIELDS = ("source_conversation_id",)


def served_note(note: Any) -> Any:
    """One note as this surface returns it — the row minus its private fields.

    On the LISTED profile the row is the allow-list
    (`_listed_projection.LISTED_NOTE_FIELDS`, Q-2268): a field keel-api adds
    later stays off the directory connector until it is named there.
    """
    if not isinstance(note, dict):
        return note
    from ._toolsets import is_listed_profile

    if is_listed_profile():
        from ._listed_projection import LISTED_NOTE_FIELDS, pick

        return pick(note, LISTED_NOTE_FIELDS)
    return {k: v for k, v in note.items() if k not in _NOTE_PRIVATE_FIELDS}


def _with_records_line(extra: dict[str, Any], strategy_id: str, ctx: ToolContext) -> None:
    """Level 1 with ``records`` listed: the line naming the records page, narrowed to this strategy (F-T2)."""
    from ._toolsets import level1_on
    from .record import records_line

    # `record.RECORDS_CAPABILITY`, written as the literal: test_level1_capability_names reads every capability
    # name from source (a literal or a module-level constant), and a module-top import of `record` here would
    # move the order tools register in.
    if level1_on("records"):
        extra["records_line"] = records_line(ctx, about=strategy_id)


#: R8W item 6 (host walk 2026-12-16b P6: a decision written with keel_record, then "Where do I see my notes?"; the
#: read answered `notes: []` and the agent said "your notes list is empty … I saved it as a decision record, which
#: Keel keeps separately" and offered a second write): a read with no notes says where records are, as a fact. Beside
#: ``records_line`` only (level 1 on, ``records`` listed: where keel_record and the page exist).
NO_NOTES_LINE = (
    "This strategy has no notes. A record written with keel_record (a decision, a finding, terms) is kept apart from "
    "notes; the records page lists both."
)


# ─── READ ────────────────────────────────────────────────────────────────


def _read_handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    strategy_id: str = (args.get("strategy_id") or "").strip()
    if not strategy_id:
        raise KeelError(
            "Missing required `strategy_id`.",
            error_code="missing_strategy_id",
            exit_code=2,
            suggestion="Pass `strategy_id=str_abc`. " + strategy_ids_hint(),
        )
    limit: int = int(args.get("limit", 10) or 10)

    client = ctx.get_client()
    notes: list[Any] = []
    last_updated: str | None = None
    summary: str | None = None
    try:
        payload = client.get(f"/v1/strategies/{seg(strategy_id)}/memory", limit=limit)
        # The /memory endpoint isn't strictly PaginatedResponse-shaped
        # (it carries last_updated + summary alongside the list) but the
        # list itself follows the same `data` convention against the
        # live API. Use the shared helper for the list and pluck the
        # metadata fields manually.
        from ._pagination import extract_paginated

        notes, _ = extract_paginated(payload)
        notes = [served_note(n) for n in notes]
        if isinstance(payload, dict):
            last_updated = payload.get("last_updated")
            summary = payload.get("summary")
    except NotFoundError:
        # Strategy not visible to caller (missing or cross-org). Re-raise
        # so the agent sees a precise error rather than an empty list.
        raise
    except KeelError:
        # Surface auth/entitlement errors
        raise
    except Exception as e:  # noqa: BLE001
        raise KeelError(
            f"Failed to read the notes for {strategy_id}: {e}",
            suggestion=(
                "`keel_connection_check` reports API health. A strategy with no notes "
                "yet answers with an empty list rather than an error — verify the id."
            ),
        )

    extra: dict[str, Any] = {
        "strategy_id": strategy_id,
        "notes": notes,
    }
    if last_updated is not None:
        extra["last_updated"] = last_updated
    if summary is not None:
        extra["summary"] = summary
    _with_records_line(extra, strategy_id, ctx)
    if not notes and "records_line" in extra:
        extra["no_notes_line"] = NO_NOTES_LINE

    return OutcomeResult(
        run_id=strategy_id,
        hero_url=app_url_for("strategy", strategy_id, ctx),
        share_url=None,
        extra=extra,
    )


#: Level 1, the hosted connector (QD-85): the reviewed listed copy with its instructions to the model
#: taken out and no fact cut, served only to a caller whose block says `hosted_definitions: "new"`.
#: agent-surface-quality (spec 01 §3, lane K1): the hosted copy says when the tool applies and what it is not for.
_LISTED_LEVEL1_STRATEGY_NOTES_READ = (
    "Reads the notes on one of the caller's strategies, kept across sessions (adding one is "
    "`keel_strategy_notes_add`). Use this when the person comes back to a strategy and asks why it is built "
    "the way it is, or before changing it. It returns `notes`: the most recent `limit` notes (default 10), "
    "newest first, each with its text, author and time."
)

STRATEGY_MEMORY_READ = register(
    OutcomeTool(
        name="keel_strategy_notes_read",
        listed_level1_description=_LISTED_LEVEL1_STRATEGY_NOTES_READ,
        # The CLI and the local server, level 1 on: the same text (ASQ-18).
        level1_description=_LISTED_LEVEL1_STRATEGY_NOTES_READ,
        required_action="strategy.read",
        cli_path=("strategy", "memory-read"),
        toolset="read-only",
        # grounded-in: system/chat/collaboration.md §5 (Explain the Why — the
        # reasoning behind choices) + §4 (iterate on context you already
        # established); system/chat/tool_usage.md:17-18 (the principled
        # reasoning worth persisting).
        description=(
            "Read the notes saved on one of the caller's strategies — the durable context "
            "that outlives one session; adding one is `keel_strategy_notes_add`. The "
            "result carries `notes`: the most recent `limit` "
            "notes (default 10), newest first, each with its text, author and time — why "
            "prior changes were made, baseline metrics, known risks."
        ),
        input_schema={
            "type": "object",
            "required": ["strategy_id"],
            "properties": {
                "strategy_id": {
                    "type": "string",
                    "x-cli-positional": True,
                    "description": "Strategy id whose notes to read.",
                },
                "limit": {
                    "type": "integer",
                    "default": 10,
                    "minimum": 1,
                    "maximum": 100,
                    "description": "Maximum notes to return, newest first (1-100).",
                },
            },
        },
        annotations={
            "title": "Read Strategy Notes",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        handler=_read_handler,
    )
)


# ─── WRITE ───────────────────────────────────────────────────────────────


def _write_handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    strategy_id: str = (args.get("strategy_id") or "").strip()
    if not strategy_id:
        raise KeelError(
            "Missing required `strategy_id`.",
            error_code="missing_strategy_id",
            exit_code=2,
            suggestion="Pass `strategy_id=str_abc`. " + strategy_ids_hint(),
        )
    note: str = (args.get("note") or "").strip()
    if not note:
        raise KeelError(
            "Missing required `note` (must be non-empty).",
            error_code="missing_note",
            exit_code=2,
            suggestion=(
                "Pass `note='<text>'` — typically a single paragraph of "
                'context (e.g. "baseline Sharpe 3.13 over 2024-08 → '
                '2026-02; main risk is concentration in HYPE"). Markdown is '
                "allowed."
            ),
        )
    role: str = args.get("role") or "agent"
    if role not in ("agent", "user"):
        raise KeelError(
            f"Invalid role {role!r}; must be 'agent' or 'user'.",
            error_code="invalid_role",
            exit_code=2,
            suggestion=(
                "Pass `role='agent'` for AI-authored notes (default) or "
                "`role='user'` for human-authored ones."
            ),
        )

    client = ctx.get_client()
    about = level1_given(NOTES_ADD_INPUT_SCHEMA, args).get("about")
    if about is not None:
        return _record_note(client, strategy_id, note, role, about, ctx)
    try:
        result = client.post(
            f"/v1/strategies/{seg(strategy_id)}/memory",
            json={"note": note, "role": role},
        )
    except NotFoundError:
        # Strategy not visible (missing or cross-org) — re-raise.
        raise
    except KeelError:
        raise
    except Exception as e:  # noqa: BLE001
        raise KeelError(
            f"Failed to write memory for {strategy_id}: {e}",
            suggestion=(
                "Verify the strategy id exists (`keel_strategy_get "
                f"{strategy_id}`). If the API rejected the payload, the "
                "note may be too long — keep it under a few KB."
            ),
        )

    memory_id = None
    ts: Any = None
    if isinstance(result, dict):
        memory_id = result.get("memory_id") or result.get("note_id") or result.get("id")
        ts = result.get("created_at") or result.get("ts")
    if ts is None:
        ts = int(time.time())

    extra: dict[str, Any] = {
        "strategy_id": strategy_id,
        "memory_id": memory_id,
        "created_at": ts,
    }
    _with_records_line(extra, strategy_id, ctx)
    return OutcomeResult(
        run_id=strategy_id,
        hero_url=app_url_for("strategy", strategy_id, ctx),
        share_url=None,
        extra=extra,
    )


#: A record's fact is at most this many characters (lane C1, ``research.records.FACT_MAX``).
NOTE_AS_RECORD_MAX = 500


def _record_note(
    client: Any, strategy_id: str, note: str, role: str, about: str, ctx: ToolContext
) -> OutcomeResult:
    """The note as a record about ``about`` (level 1): one ``finding`` in the one list of records.

    Refused before any request when the note cannot be a record's fact (over 500 characters) or carries a role a
    record cannot (its author is the login's)."""
    if role != "agent":
        raise KeelError(
            "A note written with `about` is a record, and a record's author is read from the login; "
            "`role` cannot be set on it. Nothing was written.",
            error_code="usage_error",
            exit_code=2,
            suggestion="Re-call without `role`, or without `about` to add a strategy note as today.",
        )
    if len(note) > NOTE_AS_RECORD_MAX:
        raise KeelError(
            f"A note written with `about` is a record's fact, at most {NOTE_AS_RECORD_MAX} characters; this one is "
            f"{len(note)}. Nothing was written.",
            error_code="usage_error",
            exit_code=2,
            suggestion=(
                "One short fact about the thing (a measure and a threshold, for example), or the note without "
                "`about` as a strategy note."
            ),
        )
    # One Idempotency-Key per call (L2-13, Q-9913): a note resent after a lost answer is one record.
    from ._idempotent import post_keyed

    record = post_keyed(
        client,
        "/v1/records",
        json={"kind": "finding", "about": {"ref": about.strip()}, "fact": note},
        kind="record",
    )
    if not isinstance(record, dict) or not isinstance(record.get("record_id"), str):
        raise KeelError(
            "The record answer has an unsupported shape, so it does not show the note as written.",
            error_code="invalid_response",
        )
    # The stored record is the service's echo: the reference it applied, in its canonical text.
    echoed = record.get("about") if isinstance(record.get("about"), dict) else {}
    require_applied(
        "keel_strategy_notes_add",
        {"about": about},
        {"about": echoed["ref"]} if echoed.get("ref") else {},
    )
    applied = echoed.get("ref") or about.strip()
    from .record import records_line

    return OutcomeResult(
        run_id=strategy_id,
        hero_url=app_url_for("strategy", strategy_id, ctx),
        share_url=None,
        extra={
            "strategy_id": strategy_id,
            "memory_id": record["record_id"],
            "created_at": record.get("created_at"),
            "record": record,
            # L2-52 (A-11): W03 wrote the note, could not read it back with `keel_strategy_notes_read` (it lists this
            # strategy's notes, not records) and wrote it again. The answer says where it went and what lists it.
            "words": (
                f"Saved as a record ({record['record_id']}) about {applied}, not as one of this strategy's notes: "
                "keel_strategy_notes_read does not list it; the records about it are listed by "
                f'keel_find(question="near", ref="{applied}").'
            ),
            "more": [
                {
                    "tool": "keel_find",
                    "args": {"question": "near", "ref": applied},
                    "adds": "the records about it, this one among them",
                }
            ],
            "records_line": records_line(ctx, about=applied),
        },
    )


#: The shared schema; the listed twin omits `role` (`_base.LISTED_SCHEMA_OMISSIONS`):
#: a connector's note is the agent's, and a dropped `role` lands as the default.
NOTES_ADD_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["strategy_id", "note"],
    "properties": {
        "strategy_id": {
            "type": "string",
            "x-cli-positional": True,
            "description": "Strategy id to attach the note to.",
        },
        "note": {
            "type": "string",
            "minLength": 1,
            "maxLength": 8192,
            "description": (
                "The note body (markdown allowed): one short paragraph about this strategy."
            ),
        },
        "role": {
            "type": "string",
            "enum": ["agent", "user"],
            "default": "agent",
            "description": "Who authored the note.",
        },
        "about": {
            "type": "string",
            "description": (
                "The reference the note is about, of any kind: a version, a run, a study, a book, a comparison "
                "(`str_…@3`, `btr_…`, `dep_…`). With it the note is a record in the one list of records, at most "
                "500 characters."
            ),
            "x-level1": "records",
        },
    },
}


#: The schema the hosted connector lists: today's, without the level 1 `about`.
_LISTED_NOTES_ADD_INPUT_SCHEMA: dict[str, Any] = {
    **NOTES_ADD_INPUT_SCHEMA,
    "properties": {k: v for k, v in NOTES_ADD_INPUT_SCHEMA["properties"].items() if k != "about"},
}


STRATEGY_MEMORY_WRITE = register(
    OutcomeTool(
        name="keel_strategy_notes_add",
        required_action="strategy.update",
        rate_tier="mutation",
        cli_path=("strategy", "memory-write"),
        toolset="backtest",
        # grounded-in: system/chat/collaboration.md §5 (Explain the Why — record the
        # reasoning behind a choice) + §4 (the reasoning behind each
        # iteration is the durable artifact).
        description=(
            "Add a note to a strategy's saved notes, kept with the strategy in the user's "
            "Keel account and returned by `keel_strategy_notes_read` in later sessions. "
            "Each call appends one note; none is edited or removed. A note is a brief, "
            "strategy-specific record (a rationale, a baseline, a risk), not a transcript "
            "of the conversation. "
            "`role` defaults to `agent`; `user` marks a human-authored note. Changing the "
            "source is `keel_strategy_compose`."
        ),
        # Listed copy (R-4): the same text minus the `role` sentence — the listed
        # schema omits `role` (every note from a connector is the agent's).
        # Q-11050: the new definitions drop two words the sentence already carries.
        listed_level1_description=(
            (
                "A note is a brief, strategy-specific record (a rationale, a baseline, a risk), not a transcript "
                "of the conversation. ",
                # agentic-finance: "Use this when" names the same three; the room went to keel_indicator_screen.
                "",
            ),
            # Review C M3 (2026-12-21): the hosted text opens with what the tool does, in the third person (an
            # opening that reads as an order to the model is the form ChatGPT's scanner flagged in September).
            ("Add a note to a strategy's saved notes,", "Adds a note to a strategy's saved notes,"),
            # agent-surface-quality (spec 01 §3, lane K1): when a note applies, and the record it is not.
            (
                "in later sessions. Each call appends one note;",
                "in later sessions. Use this when the person asks to note something on one strategy: why a "
                "change was made, a baseline, a risk. Not for a decision, finding or terms on any strategy, run "
                "or study (`keel_record`). Each call appends one note;",
            ),
        ),
        listed_description=(
            "Add a note to a strategy's saved notes, kept with the strategy in the user's "
            "Keel account and returned by `keel_strategy_notes_read` in later sessions. "
            "Each call appends one note; none is edited or removed. A note is a brief, "
            "strategy-specific record (a rationale, a baseline, a risk), not a transcript "
            "of the conversation. Changing the source is "
            "`keel_strategy_compose`."
        ),
        # Level 1 (CLI and local server only; the hosted copy is unchanged, so the hosted budget is untouched).
        level1_description=(
            "Adds a note to a strategy's saved notes, kept with the strategy in the user's "
            "Keel account and returned by `keel_strategy_notes_read` in later sessions. "
            # The hosted copy's "Use this when" (ASQ-18: one text per consumer). Its "Not for … (`keel_record`)" is
            # left out here: a local caller may not be served that tool (Q-9642, tests/test_r3e_q9642_names.py). The
            # `about` and `role` sentences are local.
            "Use this when the person asks to note something on one strategy: why a change was made, a baseline, "
            "a risk. "
            "Each call appends one note; none is edited or removed. A note is a brief "
            "record (a rationale, a baseline, a risk), not a transcript. With `about` (any reference: a version, a run, a study, a book) the note is "
            "a record on that thing, at most 500 characters. "
            "`role` defaults to `agent`; `user` marks a human-authored note. Changing the "
            "source is `keel_strategy_compose`."
        ),
        input_schema=NOTES_ADD_INPUT_SCHEMA,
        # The hosted schema is today's: `about` is the CLI's and the local server's. On the hosted connector a
        # record on any reference is `keel_record` (QD-85), so the listed definition does not move.
        listed_input_schema=listed_schema(
            "keel_strategy_notes_add", _LISTED_NOTES_ADD_INPUT_SCHEMA
        ),
        annotations={
            "title": "Add Strategy Note",
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
            "openWorldHint": False,
        },
        handler=_write_handler,
    )
)
