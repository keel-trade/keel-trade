"""Submit one run, wait within the shared budget, then read selected facts."""

# grounded-in: reference/screener.md; reference/view_language.md;
# system/tool_usage.md — stored evidence, exact preview pins, separate views.

import time
import uuid
from pathlib import Path

from keel.api_path import seg
from keel.errors import BACKTEST_ALLOWANCE_CLAUSE, KeelError

from . import register
from ._base import OutcomeTool, listed_schema, present_param_schema
from ._handoff import answer_next_call
from ._plan_fit import (
    NARROW_PARAM,
    apply_narrow_recovery,
    narrowed_fields,
)
from ._screener_commands import _with_refusals, refusal_code
from ._screener_view import (
    SUBJECT,
    TERMINAL,
    VIEW,
    build_result,
    invalid,
    read_envelope,
    read_rows,
)
from .backtest_run import _poll_budget_s, _quota_envelope_fields


LISTED_DESCRIPTION = (
    "Run a screen — a Keel file with `Outputs(...)` in place of `Execution(...)` — and "
    "return its outputs ranked across its universe at the last closed bar, the coins its "
    "view passes, and one series; a strategy runs through `keel_backtest_run`. Top movers, "
    "carry extremes, who pays while losing: questions like these are screens. `strategy_id` "
    "runs a saved screen; `source` (with an optional `view`) an unsaved one. "
    + BACKTEST_ALLOWANCE_CLAUSE
)
#: The full profile adds the one local-file fact a hosted caller cannot act on.
DESCRIPTION = LISTED_DESCRIPTION + " `source_file` reads the source from a local file."
REQUIRED_ACTION = "backtest.screener.run"

#: S2 (report M): the loop slept 2 s before its first status read, so a screen done in 1 s was seen at 2 s. The
#: first seconds read every half second (a run row read is ~24 ms in prod), then every 2 s as before.
_POLL_FAST_S = 0.5
_POLL_FAST_WINDOW_S = 10.0
_POLL_S = 2.0


def _poll_delay(elapsed_s: float) -> float:
    """Seconds before the next status read, ``elapsed_s`` into the wait."""
    return _POLL_FAST_S if elapsed_s < _POLL_FAST_WINDOW_S else _POLL_S


def _handler(args, ctx):
    if sum(bool(args.get(k)) for k in ("strategy_id", "source", "source_file")) != 1:
        invalid("Exactly one strategy_id, source or source_file is required.")
    if args.get("version") is not None and not args.get("strategy_id"):
        invalid("version requires strategy_id.")
    if args.get("name") is not None and args.get("strategy_id"):
        invalid("name titles an unsaved source; a saved screen is shown by its own name.")
    body = {
        wire: args[key]
        for key, wire in [("start_date", "start"), ("end_date", "end")]
        if args.get(key) is not None
    }
    if args.get("version") is not None:
        # The API SubmitRun contract accepts a string version, while the
        # public CLI/MCP argument remains a positive integer.
        body["version"] = str(args["version"])
    if args.get("narrow_to_plan"):
        # The acceptance of a coin-limit refusal's remedy (spec 02 §C4.3a): an unsaved source runs narrowed and is
        # not saved; a saved screen saves the narrowed next version first. Absent, nothing narrows.
        body["narrow_to_plan"] = True
    if args.get("strategy_id"):
        path = f"/v1/screeners/{seg(args['strategy_id'])}/runs"
    else:
        source = (
            Path(args["source_file"]).read_text() if args.get("source_file") else args["source"]
        )
        if len(source.encode()) > 262144:
            invalid("Source exceeds 262144 bytes.")
        body["source"] = source
        path = "/v1/result-runs"
    client = ctx.get_client()
    # One key per call: keel-api answers a resent submit with the run it
    # already queued (one charge, one run), so a submit whose answer was lost
    # (a timeout, a 5xx) is resent once instead of being reported as unknown.
    headers = {"Idempotency-Key": f"sdk-screener-run-{uuid.uuid4()}"}
    try:
        try:
            run = client.post(path, json=body, headers=headers)
        except KeelError as err:
            if refusal_code(err) not in (None, "server_error", "error"):
                raise  # a coded refusal: the run was not queued
            run = client.post(path, json=body, headers=headers)
    except KeelError as err:
        # The coin cap (spec 02 §C4.3): the next action is this same run with the remedy's `apply`.
        apply_narrow_recovery(err, "keel_screener_run", args)
        raise
    submitted = run
    rid = run.get("run_id") or run.get("result_run_id")
    if not rid:
        invalid("Run response omitted run_id.")
    # A screen run spends a backtest run (contract 5): the submit carries the
    # same `remaining` / `quota` a backtest submit does, rendered the same way
    # (`quota:` line) — read off the SUBMIT, before polling replaces `run`.
    quota = _quota_envelope_fields(run.get("quota"))
    if run.get("remaining"):
        quota["remaining"] = run["remaining"]
    started = time.monotonic()
    # After the submit, a failed read never fails the call: the run is queued
    # (and charged once), so the caller gets it in flight with its run_id to
    # read later, never an error that invites a second submit.
    try:
        if args.get("wait", True):
            while str(
                run.get("status", "")
            ).upper() not in TERMINAL and time.monotonic() - started < _poll_budget_s(ctx):
                time.sleep(_poll_delay(time.monotonic() - started))
                run = client.get(f"/v1/result-runs/{seg(rid)}")
        if str(run.get("status", "")).upper() in TERMINAL:
            envelope = read_envelope(
                {
                    k: v
                    for k, v in {**args, "run_id": rid}.items()
                    if k in ("run_id", "ranked_by", "order", "view")
                },
                ctx,
            )
        else:
            envelope = _in_flight(run, rid, args)
    except KeelError:
        envelope = _in_flight(run, rid, args)
    if args.get("name") and not args.get("strategy_id"):
        # Q-10710 (level 1): the caller's title for an unsaved source, shown on its card and answer; nothing saves it.
        envelope = {
            **envelope,
            "screener": {**(envelope.get("screener") or {}), "name": args["name"]},
        }
    # Level 1 (T20): the first page of rows and what is left of the meter. None while level 1 is off; a read that
    # fails here never fails the call (the run is queued and charged once), as for the envelope above.
    try:
        page = read_rows(envelope, {k: v for k, v in args.items() if k != "cursor"}, ctx)
    except KeelError:
        page = None
    result = build_result(envelope, ctx, size=args.get("present") or "receipt", page=page)
    if envelope.get("completed") is None:
        # Q-9726 (level 1): a run still queued or running when the wait ends says when to read it and with what
        # (J06, W07: agents read a queued run too early, or guessed their waits). None while level 1 is off.
        waited = int(time.monotonic() - started)
        words = str(run.get("status_words") or run.get("status") or "queued").lower()
        nxt = answer_next_call(
            "keel_screener_view",
            {"run_id": rid},
            f"The run is {words}"
            + (f" after {waited} s of waiting" if waited else "")
            + "; this reads its values once it finishes.",
        )
        if nxt is not None:
            nxt["after_s"] = IN_FLIGHT_AFTER_S
            result.extra["next_call"] = nxt
    elif not args.get("strategy_id"):
        # Q-9727 (level 1): a run of unsaved source keeps nothing; the save is the next call (the reverse of L2-6's
        # saved screen's run). The source is the one just run (named, not repeated: ``fill``).
        source_arg = (
            {"source_file": args["source_file"]} if args.get("source_file") else {"source": None}
        )
        nxt = answer_next_call(
            "keel_strategy_compose",
            {**source_arg, "name": args.get("name")},
            "Saves this source as a screen: a saved screen keeps its runs and refreshes on the plan's pace, its "
            "sort and columns are a saved view, and an edit is a new version.",
        )
        if nxt is not None:
            result.extra["next_call"] = nxt
    result.extra.update(quota)
    # What the plan kept, said once (spec 02 §C4.3a): the submit's own answer.
    result.extra.update(narrowed_fields(submitted))
    return result


#: Seconds before an in-flight screen run is worth reading again: staging's queue held runs 32 to 116 s (level 2
#: wave 2), and the call already waited its budget.
IN_FLIGHT_AFTER_S = 30


def _in_flight(run, rid, args):
    return {
        "run": {**run, "run_id": rid},
        "screener": {"strategy_id": args.get("strategy_id"), "name": run.get("name")},
        "completed": None,
    }


PROPERTIES = {k: v for k, v in SUBJECT.items() if k not in ("run_id", "share_id")}
PROPERTIES.update(
    {
        "source": {
            "type": "string",
            "maxLength": 262144,
            "description": 'Screener DSL source with Globals and Universe, e.g. Globals(target_timeframe="1d", bar_offset="12h"). Grammar: keel_help(topic="screener").',
        },
        "source_file": {"type": "string", "description": "Local screener DSL path."},
        "start_date": {
            "type": "string",
            "format": "date",
            "description": "Inclusive first day (YYYY-MM-DD); omitted, 120 days of history plus the outputs' warm-up.",
        },
        "end_date": {
            "type": "string",
            "format": "date",
            "description": "Exclusive last day (YYYY-MM-DD); omitted, the last closed bar.",
        },
        "view": VIEW,
        # Q-10710 (level 1, published only while the caller's service lists `screens`): a one-off run's title.
        "name": {
            "type": "string",
            "minLength": 1,
            "maxLength": 120,
            "description": "A one-off `source`'s title, not saved.",
            "x-level1": "screens",
        },
        "wait": {
            "type": "boolean",
            "default": True,
            "description": (
                "Wait for the run up to the poll budget (default true); a run still going answers with the "
                "keel_screener_view call that reads it."
            ),
        },
        "narrow_to_plan": NARROW_PARAM,
        "present": present_param_schema("`receipt`"),
    }
)
#: Level 1, the hosted connector (the copy every account is served, QD-115): one text for every host
#: (agent-surface-quality spec 01 §3, lane K3; ASQ-18). It says the person's question, when the tool applies and
#: what it is not for, and keeps every name the reviewed copies carry. Each line's source: handoffs/K3.md.
_LISTED_LEVEL1_SCREENER_RUN = (
    "Which coins rank highest or lowest right now: runs a screen, a Keel file with `Outputs(...)` in "
    "place of `Execution(...)`, and returns its outputs ranked across its coins at the last closed bar. "
    "Top movers, funding extremes, open-interest changes: questions like these are screens. Use this when "
    "the person asks which coins are highest or lowest on something now. `strategy_id` runs a saved "
    "screen (`keel_screener_list` has the ids); `source` (with an optional `view`) runs an unsaved one. "
    "Not for a strategy backtest (`keel_backtest_run`), and not for re-sorting or filtering a run already "
    "made (`keel_screener_view`, `keel_screener_view_set`). A ranking is data, not a recommendation. Uses "
    "one backtest from the plan's allowance (`keel_plan_usage`)."
)


TOOL = register(
    OutcomeTool(
        name="keel_screener_run",
        listed_level1_description=_LISTED_LEVEL1_SCREENER_RUN,
        # The CLI and the local server (level 1 on) read the same text, with the one local-file fact after it.
        level1_description=_LISTED_LEVEL1_SCREENER_RUN
        + " `source_file` reads the source from a local file.",
        cli_path=("screener", "run"),
        toolset="backtest",
        description=DESCRIPTION,
        listed_description=LISTED_DESCRIPTION,
        input_schema={"type": "object", "properties": PROPERTIES},
        listed_input_schema=listed_schema(
            "keel_screener_run", {"type": "object", "properties": PROPERTIES}
        ),
        annotations={
            "title": "Run Screen",
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
            "openWorldHint": False,
        },
        handler=_with_refusals(_handler, screen=True),
        required_action=REQUIRED_ACTION,
        rate_tier="backtest",
    )
)
