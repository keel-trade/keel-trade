"""Run a study's plan: save under RL-29, run what is new, wait briefly (07 §4.3)."""

# grounded-in: libs/research/reference/research.md (keel_help topic "research").
#
# One Idempotency-Key per call, resent once on an uncoded error (the
# `screener_run.py` rule): keel-api answers a resent submit with the run set it
# already made, so a submit whose answer was lost is never charged twice. After
# the submit a failed read never fails the call (a charged run is never
# reported as an error that invites a second run).

import time
import uuid

from keel.api_path import seg
from keel.errors import RESEARCH_ALLOWANCE_CLAUSE, KeelError

from ._base import present_choice, present_param_schema
from ._orders import FUNDING_INPUT, funding_given
from ._output_schemas import RESEARCH_INPUT_SCHEMAS
from ._research_commands import (
    CARD_FULL,
    START_ONE,
    START_ONE_REASON,
    STUDY_ROLES_INPUT,
    asked_fields,
    call,
    line_before_link,
    refusal_code,
    register_research,
    study_result,
)
from ._research_view import study_text
from .research_plan import plan_body, plan_envelope, plan_result


REQUIRED_ACTION = "backtest.research.run"
# Q-8389: the description is what an agent reads before its first call, so it carries the direct form's one rule.
# Until 2026-11-24 only the max_runs field said so, and a direct run without it was the first research call, refused,
# in both of one person's ChatGPT sessions. The budget is 255 characters (test_listed_screens, D-344), so "returns the
# study or its progress" made room: the output schema says it. Q-8430: the rule is now what such a call gets (the
# plan, nothing run), not a refusal; a host that froze the older text still gets the plan. Research spec 14 SC-12
# (Q-8791's batch): a small study sent that way now runs (:func:`runs_unasked`), so the clause says so; a larger one
# still answers with its plan.
# Agent-surface-quality (spec 01 §3, lane K3; the budget is 600 since lane R's item 4): it says what comes back (the
# result, or the progress of a study that outlasts the wait, and the read that returns it later), when the tool
# applies and what it is not for; the Q-8389 and SC-12 clauses are kept word for word. Sources: handoffs/K3.md.
LISTED_DESCRIPTION = (
    "Runs a study and returns its result, or its progress when it takes longer than the wait. It takes a "
    "planned study (a plan_id from keel_research_plan), or a template and subjects sent directly: with no "
    "max_runs a small study runs. A larger one answers with its plan. Use this when a plan exists and "
    "the person wants the study run. Not for one backtest (`keel_backtest_run`). `keel_research_get` "
    "reads the study in this or a later conversation. " + RESEARCH_ALLOWANCE_CLAUSE
)
DESCRIPTION = LISTED_DESCRIPTION + " `source_file` reads a study document from a local file."

_SCHEMA = RESEARCH_INPUT_SCHEMAS["keel_research_run"]
PROPERTIES = {
    **_SCHEMA["properties"],
    "source_file": {"type": "string", "description": "A local study/1 document path."},
    # Level 1 (T11, lane R2): each subject's study role, on the direct form; checked on its plan before anything runs.
    "study_roles": STUDY_ROLES_INPUT,
    "funding": FUNDING_INPUT,
}
PROPERTIES["present"] = present_param_schema(
    "`receipt`: one short card that shows the run's progress, then its result"
)

#: 00 §A.3's run-set states from which nothing more runs.
TERMINAL = frozenset({"completed", "completed_partial", "cancelled", "failed"})


def _poll_budget_s(ctx) -> float:
    from .backtest_run import _poll_budget_s as budget

    return budget(ctx)


#: L2-81 (A-18): the longest a study run, or a level 1 read of a running study, waits inside its call on the hosted
#: connector. Each host ends a tool call that runs past its own limit, and an answer it cuts is lost after the run was
#: started and charged (a host that retries starts it again). Found 2026-12-15: ChatGPT ends any tool call after one
#: minute (an Apps SDK forum answer, community.openai.com/t/1379834, and every report there); claude.ai and Claude
#: Desktop document 240 s a call (claude.com/docs/connectors/building), with reports of remote calls dropped at 60 s;
#: Claude Code gives an HTTP server 60 s to start answering (MCP_TIMEOUT), then 5 min idle, and moves a call past two
#: minutes to a background task. The hosted server's own bound is 120 s (``TimeoutMiddleware``) behind a 600 s ALB
#: idle. 50 s is under every one of them; the backtest run's 90 s (borrowed here until now) was over ChatGPT's.
HOSTED_WAIT_S = 50.0


def study_wait_s(ctx) -> float:
    """L2-81: the wait a study run (and a level 1 read of a running study) spends inside its call, by surface: a
    terminal's 300 s, the hosted connector's :data:`HOSTED_WAIT_S`, and elsewhere the backtest run's 90 s (the local
    server's hosts: Claude Code keeps a call inline for two minutes and Claude Desktop documents 240 s; the CLI's JSON
    runs inside the caller's shell tool, two minutes by default in Claude Code)."""
    from keel.hosting import is_hosted

    if not getattr(ctx, "is_tty", False) and is_hosted():
        return HOSTED_WAIT_S
    return _poll_budget_s(ctx)


def submit(ctx, body: dict, *, funding: str | None = None) -> dict:
    """POST the run once, resent once on an uncoded error under the same key."""
    headers = {"Idempotency-Key": f"sdk-research-run-{uuid.uuid4()}"}
    # SERVE WL-SV-21: a done run's answer serves card_data when the card asks (``?card=full``), as a study read does.

    def send() -> dict:
        return call(
            ctx,
            "post",
            "/v1/research/runs",
            body=body,
            params=CARD_FULL,
            headers=headers,
            funding=funding,
        )

    try:
        return send()
    except KeelError as err:
        if refusal_code(err) not in (None, "server_error", "error"):
            raise  # a coded refusal: nothing ran
        return send()


def state_of(env: dict) -> str:
    return str((env.get("study") or {}).get("state") or "")


def wait_for(ctx, env: dict, *, wait: bool) -> dict:
    """Poll the study within the shared budget; a failed read keeps what we had.

    JOURNEYS J6 (SDK-FIX): a run that is done at its answer (every run reused) still answers with the study read's
    result. keel-api's run answer serves no headline or bars (it reads no outputs), so a Map whose 28 runs were all
    reused answered "28 of 28 runs done" and nothing else: the one final read below runs for it too."""
    study_id = (env.get("study") or {}).get("study_id")
    version = (env.get("study") or {}).get("version")
    if not wait or not study_id:
        return env
    if state_of(env) in TERMINAL and (env.get("headline") or env.get("checks")):
        return env
    started = time.monotonic()
    path = f"/v1/research/studies/{seg(study_id)}"

    def read(params: dict) -> dict:
        # The submit's quota stays the call's answer about what it spent.
        got = call(ctx, "get", path, params=params)
        return {**got, **{k: env[k] for k in ("quota", "quota_notice") if k in env}}

    # Level 1 (lanes R2, C3): the last read also asks for the set's table and what was tried, each only when /v1/me
    # lists its capability; with level 1 off the read is today's.
    asked = asked_fields("config_set", "tried", "next_call")
    try:
        # AUDIT S3 #9: the polls read the state only; keel-api builds `card_data` (the chart, the check words) only on
        # the one read the answer draws, the last. A ?card=full poll every 2 s rebuilt it ~45 times a call.
        while state_of(env) not in TERMINAL and time.monotonic() - started < study_wait_s(ctx):
            time.sleep(2)
            env = read({"version": version})
        env = read({"version": version, **CARD_FULL, **({"include": asked} if asked else {})})
    except KeelError:
        pass
    return env


def running_result(env: dict, *, waited_s: float | None, size: str, mode: str):
    """L2-81, level 1: a study still running at the end of the call's wait answers its state, progress, estimate and
    the read that waits for it (``_research_view.running_answer``, about 1 KB); None otherwise (a finished study, or
    level 1 off: today's answer)."""
    from ._research_view import running_answer, still_running
    from ._toolsets import level1_on

    if not level1_on() or not still_running(env):
        return None
    small, text = running_answer(env, waited_s=waited_s)
    return study_result(small, text, size=size, mode=mode)


#: Q-8430: the first line of the plan a direct run sent without max_runs answers with.
PLANNED_NOT_RUN = (
    "Nothing ran yet: this is the study's plan, with what it would run and what it spends."
)

#: Q-8430: a run call that names no study, and the plan call that starts one (the study list's "Start one" form).
NOTHING_TO_RUN = (
    "There is no study to run: send the plan_id from keel_research_plan, or the study itself (its template and "
    "subjects)."
)
# START_ONE and its reason live in _research_commands (Q-8739: an argument refusal names the same call).


def _number(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def runs_unasked(plan: dict) -> bool:
    """Research spec 14 SC-12, §3.8: whether a direct run sent without ``max_runs`` runs its plan. Only a small
    study does: the plan is ready (``_research_view.plan_ready``), within the allowance
    (``allowance.within_allowance``), and at or under the size the app previews without asking, as keel-api serves
    it (``preview.auto_preview_max_runs`` and ``preview.auto_preview_max_seconds``, 20 runs and 60 seconds today)
    against the runs it would start (``runs.to_run + runs.after``) and the estimate's high seconds. Every fact is
    served; one that is missing (an older keel-api) means the plan is answered, as before. A rule is not first learned
    at run: until this, a ChatGPT agent's first study call was a direct run that guessed ``max_runs``, and a low
    guess was refused (seen 2026-12-03 00:08)."""
    from ._research_view import plan_ready

    if not plan_ready(plan) or not plan.get("plan_id"):
        return False
    if (plan.get("allowance") or {}).get("within_allowance") is not True:
        return False
    preview = plan.get("preview") if isinstance(plan.get("preview"), dict) else {}
    runs = plan.get("runs") if isinstance(plan.get("runs"), dict) else {}
    estimate = plan.get("estimate") if isinstance(plan.get("estimate"), dict) else {}
    most_runs = _number(preview.get("auto_preview_max_runs"))
    most_seconds = _number(preview.get("auto_preview_max_seconds"))
    to_run, after = _number(runs.get("to_run")), _number(runs.get("after"))
    seconds = _number(estimate.get("seconds_high"))
    if None in (most_runs, most_seconds, to_run, seconds):
        return False
    return to_run + (after or 0) <= most_runs and seconds <= most_seconds


def _refusal(message: str, tool: str, args: dict, reason: str):
    """A usage refusal that names the call that works (07 §3.4), never ``{"tool": null}``."""
    from keel.errors import UsageError

    err = UsageError(message)
    err.recovery_tool = tool
    err.recovery_tool_args = args
    err.suggestion = reason
    return err


def _handler(args, ctx):
    form = plan_body(args)
    funding = funding_given("keel_research_run", args, ctx).get("funding")
    if args.get("plan_id"):
        if form or args.get("max_runs") is not None:
            raise _refusal(
                "A plan_id runs that plan as it was planned, so it is sent alone. To change the study, plan it "
                "again with keel_research_plan.",
                "keel_research_run",
                {"plan_id": args["plan_id"]},
                "The plan as planned:",
            )
        body = {"plan_id": args["plan_id"]}
    else:
        if not form:
            raise _refusal(
                NOTHING_TO_RUN,
                "keel_research_plan",
                dict(START_ONE),
                START_ONE_REASON,
            )
        checked = None
        if form.get("study_roles"):
            # Level 1 (T11): the roles are checked on the plan of this same form before anything runs or is charged
            # (the run answer serves no set table); planning binds nothing and adds no try.
            checked = plan_envelope(args, ctx, tool="keel_research_run")
        if args.get("max_runs") is None:
            # Q-8430: a direct run with no ceiling answers with the plan of the same form, not a refusal. Until
            # 2026-11-26 it was refused (usage_error, retryable false) and the refusal was the first research answer
            # in every ChatGPT session: ChatGPT agents start from this tool, never from keel_research_plan (0 of 25
            # calls, prod 2026-11-23..26), and one stopped there. A plan runs nothing and spends nothing, so the
            # study's size is still seen before anything is spent (07 §4.3), and its answer carries the run call.
            # Research spec 14 SC-12: a small study (ready, within the allowance, at or under the app's preview
            # size) runs by the plan just made; anything else answers with its plan, as before.
            planned = checked if checked is not None else plan_envelope(args, ctx)
            if not runs_unasked(planned):
                return plan_result(planned, lead=PLANNED_NOT_RUN)
            body = {"plan_id": planned["plan_id"]}
        else:
            body = {"plan": form, "max_runs": args["max_runs"]}
    started = time.monotonic()
    env = wait_for(ctx, submit(ctx, body, funding=funding), wait=args.get("wait", True))
    # D-328 D5 (13 §2.1, §2.6): a run answers as the fixed-height run card, its progress or its compact result;
    # the full study card comes from keel_research_get (or the card's Expand), never by itself.
    # D-344 (9), CONFORM-MCP F12: only the enum's two sizes can be asked for (present_choice). A run's compact
    # form is the run card (D-328 D5), so `receipt` and the default both draw it; `view` asks for the full study.
    size = "view" if present_choice(args) == "view" else "progress"
    waited = time.monotonic() - started if args.get("wait", True) else None
    running = running_result(env, waited_s=waited, size=size, mode="run")
    if running is not None:
        return running
    from ._toolsets import level1_on

    text = line_before_link(study_text(env, level1=level1_on()), env.get("quota_notice"))
    return study_result(env, text, size=size, mode="run")


TOOL = register_research(
    "research_run",
    ("research", "run"),
    DESCRIPTION,
    PROPERTIES,
    list(_SCHEMA["required"]),
    REQUIRED_ACTION,
    _handler,
    read=False,
    rate_tier="backtest",
    title="Run Study",
    listed_description=LISTED_DESCRIPTION,
    listed_omit=("source_file",),
)


# 3D-31 (round 3d integrator): a pasted share link is cut to its id before the declared length (23) is checked, as on
# ``keel_research_get``. The handler only: no schema or description changes.
from .research_get import _share_link_first  # noqa: E402


object.__setattr__(TOOL, "handler", _share_link_first(TOOL.handler))
