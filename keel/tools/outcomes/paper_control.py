"""`keel_paper_control` — pause, resume, stop, restart or update a paper (simulated) run.

paper-trading-v2 S06 §3.6 (IC-06-2). Paper lifecycle verbs get their own tool:
every paper write authorizes ``backtest.create`` (S01 §3.12, PT2-21), outside
the live-management actions, while ``keel_live_control`` declares
``runner.pause`` on the default-off ``live-write`` toolset and asserts local
arming. Folding paper in would force arming onto simulated actions.

Routes (S01 IC-01-9):
  - pause   → POST   /v1/paper/{id}/pause
  - resume  → POST   /v1/paper/{id}/resume
  - stop    → DELETE /v1/paper/{id}
  - restart → POST   /v1/paper/{id}/restart (201: the NEW run, plus
              ``restarted_from``, PT2-9)
  - update  → POST   /v1/paper/{id}/update, no body (S10 §4, PT2-90): moves a
              LIVE or PAUSED run onto the strategy's newest saved version
              (S01 §3.13); the run is relabelled ``v{N}`` and keeps its id
              and record, no release tag is minted (SOAK-S2), and the
              server's artifact gates apply. The result carries ``version``.

No ``trigger`` (S02's eager first eval fires on deploy). No local arming. A resume or restart
refused for the plan's paper slots relays §3.2.4b's neutral quota envelope
with ``blocked_action: "paper_control"``. On a 404 the guard reads the
detail once with the telemetry marker and answers ``invalid_target`` naming
``keel_live_control`` for a live deployment (``_paper_guard``); an id that is
no run of this org gets paper advice (list the paper runs), never the generic
strategy/commit/backtest hint (QA-W4). A refused transition (409: stop on a
stopped run, pause on a paused one, resume on a running one) is answered in
paper words with ``paper_run_state_conflict``, never live's "pull, then retry"
(QA-W4). An update onto the version the run already runs is
``paper_run_up_to_date``; a version the server's known-issue gate refuses is
``known_issue_upgrade_required`` (the live update's mapping, D-42); every
other server refusal (validation, a 503 with the run paused safely) passes
through with the server's own message.

On the listed profile (served with the listed flag on, S10 §3) every pointer
names a listed tool only: run ids come from ``keel_live_monitor``, and a
real-capital id is refused in listed words with the web app as the place it
is managed (``_paper_strings``' CONTROL_* rows).

Every outcome carries the paper label (``MONITOR_PAPER_LABEL``, QA-W3), and
every status it relays is keel-app's word for it (Deploying / Paper / Paused /
Stopped), never the raw ``LIVE`` (QA-W2).

Registers only while the paper SDK is released (``_PAPER_MODULES``, S06
§3.11 item 1, PT2-28).
"""

from __future__ import annotations

import re
from typing import Any

from keel.api_path import seg
from keel.errors import (
    PAPER_NOT_ENABLED_CODE,
    ConflictError,
    EntitlementError,
    KeelError,
    NotFoundError,
    UsageError,
    ValidationError,
)

from . import _toolsets, register
from ._base import OutcomeResult, OutcomeTool, ToolContext, level1_given, require_applied
from ._paper_book import replace_notes, stop_notes
from ._paper_card import paper_card_block
from ._paper_guard import other_class_refusal, paper_server_error
from ._paper_next import control_tool_words
from ._paper_status import paper_status_word
from ._paper_strings import (
    CONTROL_REAL_ID_REFUSAL,
    CONTROL_REAL_ID_SUGGESTION,
    CONTROL_RUNS_POINTER,
    DEPLOY_RUNNING_LINE,
    MONITOR_PAPER_LABEL,
)
from ._toolsets import is_listed_profile
from .backtest_run import served_quota_fields
from .live_control import carries_run_block, run_block
from .open_in_app import app_url_for


# action → (method, path suffix)
_ACTIONS: dict[str, tuple[str, str]] = {
    "pause": ("POST", "/pause"),
    "resume": ("POST", "/resume"),
    "stop": ("DELETE", ""),
    "restart": ("POST", "/restart"),
    "update": ("POST", "/update"),
}

#: The actions, in the order every description and the enum name them.
ACTIONS: tuple[str, ...] = ("pause", "resume", "stop", "restart", "update")

# ── Level 1 (quant-direction-and-plans T2; lane C2's routes, capability ``books_events``) ──
#
# ``replace`` stops this book and starts a chosen version in one act, or does neither
# (``POST /v1/paper/{id}/replace``, one transaction). It exists only while level 1 is on for the caller and the
# service lists ``books_events``; for anyone else it is refused exactly as an unknown action is today. A stop with
# level 1 on goes to the ``POST …/stop`` alias with ``?include=final_state`` (and a ``reason`` when given), so its
# answer carries the book's final state; with level 1 off it is today's ``DELETE``.
BOOKS_CAPABILITY = "books_events"
REPLACE_ACTION = "replace"
_REPLACE_PATH = ("POST", "/replace")

#: Which level 1 inputs each action takes; any other pairing is refused before a request.
_LEVEL1_INPUTS_BY_ACTION: dict[str, frozenset[str]] = {
    "replace": frozenset(
        {
            "commit_id",
            "schedule",
            "config_id",
            "simulated_capital",
            "rests_on",
            "terms",
            "reason",
            "first_run",
        }
    ),
    "stop": frozenset({"reason"}),
    "update": frozenset({"reason"}),
}

# The status each action leaves the run in, when the route's answer carries
# none (a stop answers 204). A restart ends this record and starts a fresh
# run; the state named is the new run's. Rendered through keel-app's words.
_NEW_STATUS: dict[str, str] = {
    "pause": "PAUSED",
    "resume": "LIVE",
    "stop": "STOPPED",
    "restart": "LIVE",
    # An update restores the status the run had (LIVE or PAUSED); the route
    # always answers with the row, so this is only the documented default.
    "update": "LIVE",
}

#: The machine code of a refused transition (QA-W4).
PAPER_RUN_STATE_CONFLICT_CODE = "paper_run_state_conflict"
#: What an update keeps (level 1): the id and record, nothing reset toward the go-live check (R-27,
#: ``paper_parity.criteria``), and the start's promise (``rests_on`` and terms are start facts).
UPDATE_NOTE = (
    "Updated in place: the run now trades {version} and keeps its id and record. An update resets nothing toward "
    "the go-live check (its days and evaluations so far still count), and it still rests on, and is held to the "
    "terms, it started with."
)

#: The machine code of an update onto the version the run already runs (S10 §4).
PAPER_RUN_UP_TO_DATE_CODE = "paper_run_up_to_date"
#: keel-api's sentence for it (routers/paper.py, update_paper_deployment).
_UP_TO_DATE_RE = re.compile(r"already at the latest version", re.IGNORECASE)

# keel-api's refused-transition sentences (strategy_registry/lifecycle.py and
# routers/paper.py's restart): the run's CURRENT status is the first capture.
_TRANSITION_RES = (
    re.compile(r"Invalid deployment transition: ([A-Z_]+) -> [A-Z_]+"),
    re.compile(r"Cannot restart a paper run in status '([A-Z_]+)'"),
    re.compile(r"Cannot update a paper run in status '([A-Z_]+)'"),
)

# What the call meant, in the sentence's words.
_ACTION_PHRASE: dict[str, str] = {
    "pause": "paused",
    "resume": "resumed",
    "stop": "stopped",
    "restart": "restarted",
    "update": "updated",
}

_READ_STATE = "`keel_live_monitor` reads the run's current state."


def _runs_pointer() -> str:
    """Where this org's paper run ids are listed, in this profile's tools."""
    return CONTROL_RUNS_POINTER.for_profile() or ""


def _listed_real_id_refusal(deployment_id: str) -> KeelError:
    """The guard's refusal of a real-capital id, in listed words (S10 §4.3).

    The full profile's text names ``keel_live_control``, which the listed
    connector does not serve; the listed connector has no live write path at
    all, so the suggestion is the web app (``keel_app_link`` is listed).
    """
    return KeelError(
        (CONTROL_REAL_ID_REFUSAL.form(listed=True) or "").format(deployment_id=deployment_id),
        error_code="invalid_target",
        exit_code=2,
        suggestion=CONTROL_REAL_ID_SUGGESTION.form(listed=True),
    )


def _up_to_date(deployment_id: str) -> KeelError:
    """An update onto the version the run already runs (S10 §4): nothing moved."""
    return KeelError(
        f"Paper run {deployment_id} (simulated) already runs the strategy's newest saved "
        "version; nothing was changed.",
        error_code=PAPER_RUN_UP_TO_DATE_CODE,
        exit_code=2,
        suggestion=(
            "Nothing to do. `update` moves a run onto a newer saved version: save one "
            "with `keel_strategy_compose`, then update."
        ),
        input={"deployment_id": deployment_id, "action": "update"},
    )


def _status_fields(row: Any) -> Any:
    """``row`` with its ``status`` in keel-app's words (QA-W2).

    The CLI and the local server keep the route's whole row. On the listed
    profile the row is the listed deployment allow-list with the paper fields
    (``_listed_projection.listed_deployment_fields``, Q-2268): no org,
    account, config or storage identifiers reach a directory connector.
    """
    if not isinstance(row, dict):
        return row
    if is_listed_profile():
        from ._listed_projection import listed_deployment_fields, pick

        row = pick(row, listed_deployment_fields(paper=True))
    elif _toolsets.level1_on(BOOKS_CAPABILITY):
        # 3D-23: the level 1 row without internals (3C-13's, as the monitor serves it): no storage key, org,
        # account, content hash, config id or cron string on the CLI and the local server either.
        from ._paper_book import row_without_internals

        row = row_without_internals(row)
    if "status" not in row:
        return row
    word = paper_status_word(
        row.get("status"), health=row.get("health"), pause_reason=row.get("pause_reason")
    )
    return {**row, "status": word}


def _new_state(action: str, result: Any) -> str:
    """keel-app's word for where the action left the run: the route's own row
    when it sent one, else the action's documented outcome."""
    if isinstance(result, dict) and result.get("status"):
        return paper_status_word(
            result.get("status"),
            health=result.get("health"),
            pause_reason=result.get("pause_reason"),
        )
    return paper_status_word(_NEW_STATUS[action])


def _current_status(message: str) -> str | None:
    for pattern in _TRANSITION_RES:
        match = pattern.search(message)
        if match:
            return match.group(1)
    return None


def _state_conflict(e: ConflictError, deployment_id: str, action: str) -> KeelError:
    """A refused transition, in paper words (QA-W4).

    keel-api answers ``Invalid deployment transition: STOPPED -> STOPPED`` (or
    the restart route's ``Cannot restart a paper run in status 'STOPPED'``),
    and the SDK's generic 409 advice is live's "pull, then retry", which no
    paper run needs. The run's status is read off the sentence; a sentence
    without one keeps keel-api's text with the read-the-run advice.
    """
    if action == "update" and _UP_TO_DATE_RE.search(str(e)):
        return _up_to_date(deployment_id)
    current = _current_status(str(e))
    if current is None:
        err = KeelError(
            str(e),
            error_code=PAPER_RUN_STATE_CONFLICT_CODE,
            exit_code=2,
            suggestion=f"Nothing was changed. {_READ_STATE}",
        )
        err.detail = getattr(e, "detail", None)
        return err
    word = paper_status_word(current)
    if current == "STOPPED":
        message = (
            f"Paper run {deployment_id} (simulated) is already stopped; nothing was changed."
            if action == "stop"
            else (
                f"Paper run {deployment_id} (simulated) is stopped and cannot be "
                f"{_ACTION_PHRASE[action]}; nothing was changed."
            )
        )
        suggestion = (
            "Nothing to do: a stopped paper run stays stopped and its record is kept. "
            "To run the strategy again, start a new paper run with `keel_paper_deploy`."
        )
    elif current == "PAUSED" and action == "pause":
        message = f"Paper run {deployment_id} (simulated) is already paused; nothing was changed."
        suggestion = "Nothing to do. `action='resume'` restarts its evaluations."
    elif current == "LIVE" and action == "resume":
        message = (
            f"Paper run {deployment_id} (simulated) is already running ({word}); "
            "nothing was changed."
        )
        suggestion = f"Nothing to do. {_READ_STATE}"
    else:
        message = (
            f"Paper run {deployment_id} (simulated) is {word} and cannot be "
            f"{_ACTION_PHRASE[action]} now; nothing was changed."
        )
        suggestion = _READ_STATE
    err = KeelError(
        message,
        error_code=PAPER_RUN_STATE_CONFLICT_CODE,
        exit_code=2,
        suggestion=suggestion,
        input={"deployment_id": deployment_id, "action": action, "status": word},
    )
    return err


def _refuse_inputs_for_action(sent: dict[str, Any], action: str) -> None:
    """A level 1 input given with an action that does not take it is refused before any request: a reason on a
    pause, a version on a stop. Nothing given refuses nothing, so today's calls are untouched."""
    allowed = _LEVEL1_INPUTS_BY_ACTION.get(action, frozenset())
    stray = sorted(name for name in sent if name not in allowed)
    if not stray:
        return
    takers = {
        name: sorted(a for a, inputs in _LEVEL1_INPUTS_BY_ACTION.items() if name in inputs)
        for name in stray
    }
    said = "; ".join(
        f"`{name}` goes with action " + " or ".join(f"'{a}'" for a in takers[name])
        for name in stray
    )
    raise UsageError(
        f"{said}, not '{action}'. Nothing was sent.",
        suggestion=f"Re-call keel_paper_control without {', '.join(f'`{n}`' for n in stray)}.",
        input={name: sent[name] for name in stray},
    )


def _call(client: Any, method: str, path: str) -> Any:
    if method == "POST":
        return client.post(path)
    if method == "DELETE":
        return client.delete(path)
    raise KeelError(  # pragma: no cover — _ACTIONS is closed
        f"Internal error: unsupported method {method!r}.",
        error_code="internal_error",
        exit_code=1,
        suggestion="This is a bug in the SDK: the action table is closed.",
    )


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    deployment_id = str(args.get("deployment_id") or "").strip()
    action = str(args.get("action") or "").strip()
    if not deployment_id:
        raise KeelError(
            "Missing required `deployment_id` argument.",
            error_code="missing_deployment_id",
            exit_code=2,
            suggestion="Pass deployment_id as the positional argument.",
        )
    # `replace` is an action only while level 1 is on and the service lists books_events; otherwise it is refused
    # exactly as any unknown action is today (the switch is read only for that word).
    replace_on = action == REPLACE_ACTION and _toolsets.level1_on(BOOKS_CAPABILITY)
    if action not in _ACTIONS and not replace_on:
        raise ValidationError(
            f"Unknown action {action!r}. Valid actions: {list(ACTIONS)}",
            suggestion=f"Pass `action` as one of: {', '.join(ACTIONS)}.",
        )
    sent = level1_given(PAPER_CONTROL_INPUT_SCHEMA, args)
    _refuse_inputs_for_action(sent, action)
    # D-09: a replace's first run, sent as keel-api's `start_now` (omitted: now, today's); never part of the echo.
    first_run = sent.pop("first_run", None)
    # Level 1 on: a stop reads the book's final state, whether or not a reason was given.
    final_state = action == "stop" and _toolsets.level1_on(BOOKS_CAPABILITY)

    client = ctx.get_client()
    path = f"/v1/paper/{seg(deployment_id)}"
    try:
        if action == REPLACE_ACTION:
            body = dict(sent)
            if first_run is not None:
                body["start_now"] = first_run == "now"
            result = client.post(f"/v1/paper/{seg(deployment_id)}/replace", json=body)
        elif final_state:
            result = client.post(
                f"/v1/paper/{seg(deployment_id)}/stop",
                json=dict(sent) or None,
                include="final_state",
            )
        elif action == "update" and sent:
            result = client.post(f"/v1/paper/{seg(deployment_id)}/update", json=dict(sent))
        else:
            method, suffix = _ACTIONS[action]
            result = _call(client, method, f"{path}{suffix}")
    except EntitlementError as e:
        # The permission arm and the neutral quota wall (§3.2.4, §3.6).
        from ._paper_walls import paper_wall

        handoff = paper_wall(
            e,
            blocked_action="paper_control",
            retry_call={
                "tool": "keel_paper_control",
                "args": {"deployment_id": deployment_id, "action": action, **sent},
            },
        )
        if handoff is not None:
            raise handoff from e
        raise
    except NotFoundError as e:
        if e.error_code == PAPER_NOT_ENABLED_CODE:
            # Paper is off on this environment (§3.2.4 (c)): relayed as typed,
            # with no guard read (the row's class cannot change the answer).
            raise
        refusal = other_class_refusal(client, deployment_id, this_class="practice")
        if refusal is not None:
            if is_listed_profile():
                raise _listed_real_id_refusal(deployment_id) from e
            # Q-9642 (X11): the guard names keel_live_control, which the default local server does not list;
            # there the suggestion names where live deployments are acted on instead.
            refusal.suggestion = control_tool_words("keel_live_control")
            raise refusal from e
        # No run of this org has this id: paper advice, never the generic
        # strategies/commits/backtests hint (QA-W4).
        err = NotFoundError(str(e), suggestion=f"Check the id: {_runs_pointer()}")
        err.detail = getattr(e, "detail", None)
        raise err from e
    except ConflictError as e:
        if e.error_code != ConflictError.error_code:
            raise  # a coded conflict speaks for itself
        raise _state_conflict(e, deployment_id, action) from e
    except KeelError as e:
        # D-42 / 04-R34, as keel_live_update maps it: an update onto a version
        # that pins a known-issue component is refused until the strategy is
        # upgraded, and the refusal names the upgrade route on this profile.
        # Every other refusal propagates with the server's own text.
        # A 5xx keeps keel-api's own sentence ("The run is paused safely;
        # retry the same update.") with the paper read-back (S10 review F3).
        server = paper_server_error(e, suggestion=_READ_STATE, keep_message=False)
        if server is not None:
            raise server from e
        from ._known_issue import known_issue_refusal

        refusal = known_issue_refusal(e)
        if refusal is not None:
            raise refusal from e
        raise

    book = result.get("book") if isinstance(result, dict) else None
    # The service's echo of what it applied (its `book.applied`): a level 1 input it did not confirm is never read
    # as applied. A 204 to a stop that sent a reason (an older service) is caught here too.
    require_applied(
        "keel_paper_control", sent, book.get("applied") if isinstance(book, dict) else None
    )

    if action in ("restart", REPLACE_ACTION):
        new_id = str((result or {}).get("deployment_id") or "")
        if not new_id:
            raise KeelError(
                f"keel-api answered a paper {action} without the new run's deployment_id.",
                error_code="unexpected_response",
                exit_code=1,
                suggestion=f"The new run may have started: {_runs_pointer()}",
            )
        url = app_url_for("paper", new_id, ctx)
        new_extra: dict[str, Any] = {
            "label": MONITOR_PAPER_LABEL.for_profile(),
            "action": action,
            "new_state": _new_state("restart", result),
            "deployment_id": new_id,
            "url": url,
            "venue": result.get("venue"),
            # The id this call restarted (PT2-9); the route echoes it too.
            "restarted_from": deployment_id,
            "result": _status_fields({k: v for k, v in result.items() if k != "book"}),
            # RF-80.4: the restart trades at once; present only when the route sent it.
            **({"run": run_block(result)} if carries_run_block(result) else {}),
            # The last paper slot taken (doc 07 §5): the notice, names only.
            **served_quota_fields(result.get("quota")),
            # L1-01 (Q-9805's other half): a restart or replace starts a new run, so it says what the run is (on
            # paper, not live) exactly as a start does; the label alone left the model to call it "live".
            "run_notes": DEPLOY_RUNNING_LINE.for_profile(),
        }
        if action == REPLACE_ACTION:
            new_extra["replaced"] = deployment_id
            # D-09: when the new run first runs, as the start says it (keel-api's `first_trade`; absent is now).
            from .paper_deploy import first_trade_block

            first = first_trade_block(result)
            new_extra["first_trade"] = first
            new_extra["run_notes"] = "\n".join(
                line for line in (new_extra.get("run_notes"), first["text"]) if line
            )
            if isinstance(book, dict):
                new_extra["book"] = book
                new_extra["book_notes"] = replace_notes(deployment_id, new_id, book)
        # The card's receipt (Q-7603), card-only under the card-meta arm.
        new_extra["render"] = paper_card_block(result, state=_new_state("restart", result))
        return OutcomeResult(run_id=new_id, hero_url=url, share_url=None, extra=new_extra)

    url = app_url_for("paper", deployment_id, ctx)
    extra: dict[str, Any] = {
        "label": MONITOR_PAPER_LABEL.for_profile(),
        "action": action,
        "new_state": _new_state(action, result),
        "deployment_id": deployment_id,
        "url": url,
    }
    if action == "update":
        # The run's new label (``v{N}``, the target commit's sequence; SOAK-S2),
        # as the route sent it.
        extra["version"] = (result or {}).get("deployed_version_string")
    if isinstance(book, dict):
        # Level 1: the book block beside today's row (the reason as applied; a stop's final state).
        extra["book"] = book
        notes = stop_notes(book) if action == "stop" else []
        if sent.get("reason"):
            notes.append(f"Reason recorded: {sent['reason']}")
        if notes:
            extra["book_notes"] = notes
        result = {k: v for k, v in result.items() if k != "book"}
    elif final_state:
        # A stop asked for its final state and the service sent none (a 204: an older service).
        extra["book_notes"] = ["The service did not return the run's final state."]
    if action == "update":
        from ._toolsets import level1_on

        if level1_on():
            # Q-9737 (J07: the update's answer said nothing of the record or the promise; the agent guessed twice)
            extra["book_notes"] = [
                UPDATE_NOTE.format(version=extra.get("version") or "the newest version"),
                *extra.get("book_notes", []),
            ]
    extra["result"] = _status_fields(result)
    if action == "resume" and carries_run_block(result):
        # RF-80.4: the resume trades at once; the run it requested.
        extra["run"] = run_block(result)
    # The card's receipt (Q-7603), card-only under the card-meta arm. A stop
    # answers 204, so its receipt carries the state alone.
    extra["render"] = paper_card_block(result, state=extra["new_state"])
    return OutcomeResult(run_id=deployment_id, hero_url=url, share_url=None, extra=extra)


PAPER_CONTROL_DESCRIPTION = (
    "Pause, resume, stop, restart or update a paper (simulated) run. `stop` is permanent "
    "for that record: the record is kept and its line stops. `restart` ends this record "
    "and starts a fresh run of the same version with the same simulated capital, and "
    "returns the new run's id and URL. `update` moves a running or paused run onto the "
    "strategy's newest saved version: the run keeps its id and record, is relabelled "
    "with the new version, and the result carries `version`; an update onto the version "
    "it already runs is refused with paper_run_up_to_date. Stopping frees the run's paper "
    "slot and ends its record, also when it makes room for another. Restarting reuses it. Each call changes the run once; a repeated call is "
    "refused with paper_run_state_conflict when the run is already in that state. This "
    "tool never touches live deployments: a live deployment is refused with "
    "invalid_target, and `keel_live_control` controls those. Get the `deployment_id` from "
    "`keel_paper_deploy` or `keel_deployments_list`; read the run with "
    "`keel_live_monitor`."
)

#: Listed profile (S10 §4, PT2-90): served only while the listed flag is on for
#: the caller's host. Third person, simulated in the first sentence, every
#: action named, only listed tools named, the neighbour stated as a fact
#: (Q-1804), and the live half in S06 §3.4.4's listed register.
PAPER_CONTROL_LISTED_DESCRIPTION = (
    "Pauses, resumes, stops, restarts or updates one simulated paper-trading run; no "
    "real orders are placed and no real capital is at risk. `update` moves the run onto "
    "the strategy's newest saved version and keeps its record; `restart` starts a fresh "
    "record of the same version; `stop` ends the record for good and frees its paper "
    "slot. A repeated call is refused when the run is already in that state. Running a "
    "strategy with real capital is a step you take in the Keel web app. The run's id "
    "comes from `keel_paper_deploy` or `keel_live_monitor`, which also reads the run."
)

#: Level 1's description (the CLI and the local server, while level 1 is on): every action stated as a fact, replace
#: said plainly to start a run as well as end one, and only tools every full-profile surface lists (Q-9642: the
#: default local server does not list the live tools).
PAPER_CONTROL_LEVEL1_DESCRIPTION = (
    "Pauses, resumes, stops, restarts, updates or replaces one paper (simulated) run. `stop` ends the run's record "
    "for good, keeps the record, frees its paper slot, and answers with its final state: days run, return, and the "
    "last gap to its test. `restart` ends this record and starts a fresh run of the same version with the same "
    "simulated capital. `replace` stops this run and starts a new paper run, in one act that does both or neither: "
    "the new run starts on `commit_id` (omitted: the version running now), with this run's schedule, configuration "
    "and capital unless given, what it rests on (`rests_on`) and its terms (`terms`); it follows this run in its "
    "slot, and the answer carries the new run's id. `update` moves a running or paused run onto the strategy's "
    "newest saved version: it keeps its id and record and the result carries `version`; an update onto the version "
    "it already runs is refused with paper_run_up_to_date. `stop`, `update` and `replace` take a `reason`, which "
    "the slot's line shows as why the run changed. A repeated call is refused with paper_run_state_conflict when "
    "the run is already in that state; a replace of a run already replaced is refused naming the run that "
    "replaced it. A live deployment's id is refused with invalid_target: live deployments are changed in the Keel "
    "web app or by the opt-in live tools. The `deployment_id` comes from `keel_paper_deploy`, "
    "`keel_deployments_list` or `keel_live_monitor`, which reads the run."
)

_ACTION_DESCRIPTION = (
    "Lifecycle action: 'pause' (halt the schedule), 'resume' (re-enable it), 'stop' (end "
    "the run; permanent for this record), 'restart' (end this record and start a fresh "
    "run), 'update' (move the run onto the strategy's newest saved version)."
)


#: For lane D1's level 1 enum value (handed off in the build's ``handoffs/D6.md``): the ``action`` enum's level 1
#: value and its capability, and the action's description while it is served. Read by ``_level1_enums`` (the
#: declared-choices check, the CLI's choices and the served schema): ``replace`` is published and accepted only while
#: the caller's service lists ``books_events``.
PAPER_CONTROL_LEVEL1_ACTIONS: dict[str, str] = {REPLACE_ACTION: BOOKS_CAPABILITY}
PAPER_CONTROL_LEVEL1_ACTION_DESCRIPTION = _ACTION_DESCRIPTION.removesuffix(".") + (
    ", 'replace' (stop this run and start a new paper run on `commit_id`, in one act that does both or neither)."
)


def _input_schema(deployment_id_description: str) -> dict[str, Any]:
    return {
        "type": "object",
        "required": ["deployment_id", "action"],
        "properties": {
            "deployment_id": {"type": "string", "description": deployment_id_description},
            "action": {
                "type": "string",
                "enum": list(ACTIONS),
                "description": _ACTION_DESCRIPTION,
            },
        },
    }


#: Level 1 inputs (capability ``books_events``): published, and sent, only while the caller's service lists it
#: (``_base.level1_schema_view``, ``level1_guard``). ``replace`` takes every one; ``stop`` and ``update`` take
#: ``reason``. They ride the full schema only: the listed connector keeps its reviewed schema.
PAPER_CONTROL_LEVEL1_INPUTS: dict[str, dict[str, Any]] = {
    "commit_id": {
        "type": "string",
        "description": (
            "action='replace': the version the new run starts on, a version id of this strategy. Omitted: the "
            "version the run runs now."
        ),
        "x-level1": BOOKS_CAPABILITY,
    },
    "schedule": {
        "type": "string",
        "description": (
            "action='replace': the new run's cron schedule. Omitted: this run's when the version is the same, "
            "else that version's own clock."
        ),
        "x-level1": BOOKS_CAPABILITY,
    },
    "config_id": {
        "type": "string",
        "description": (
            "action='replace': the new run's execution configuration. Omitted: this run's when the version is the "
            "same, else a new one."
        ),
        "x-level1": BOOKS_CAPABILITY,
    },
    "simulated_capital": {
        "type": "integer",
        "enum": [1000, 10000, 100000],
        "description": (
            "action='replace': the new run's simulated starting capital, 1000, 10000 or 100000 (US dollars). "
            "Omitted: this run's starting capital."
        ),
        "x-level1": BOOKS_CAPABILITY,
    },
    "rests_on": {
        "type": "array",
        "items": {"type": "string"},
        "minItems": 1,
        "maxItems": 5,
        "description": (
            "action='replace': one to five references to the result or study the new run rests on (btr_…, "
            "stu_…). Omitted: Keel records the account's latest result for that version as of the start, else a "
            "fork's source, else that nothing was promised."
        ),
        "x-level1": BOOKS_CAPABILITY,
    },
    "terms": {
        "type": "array",
        "items": {"type": "string"},
        "minItems": 1,
        "maxItems": 5,
        "description": (
            "action='replace': one to five ids of this account's terms records (rec_…) the new run is held to."
        ),
        "x-level1": BOOKS_CAPABILITY,
    },
    "first_run": {
        "type": "string",
        "enum": ["now", "next_scheduled_run"],
        "description": "action='replace': when the new run first runs. Omitted: now.",
        "x-level1": BOOKS_CAPABILITY,
    },
    "reason": {
        "type": "string",
        "minLength": 1,
        "maxLength": 500,
        "description": (
            "action='stop', 'update' or 'replace': why, in up to 500 characters. The slot's line shows it as why "
            "the run changed."
        ),
        "x-level1": BOOKS_CAPABILITY,
    },
}

_FULL_INPUT_SCHEMA = _input_schema(
    "Paper run to control. From `keel_paper_deploy` or `keel_deployments_list`."
)
PAPER_CONTROL_INPUT_SCHEMA = {
    **_FULL_INPUT_SCHEMA,
    "properties": {**_FULL_INPUT_SCHEMA["properties"], **PAPER_CONTROL_LEVEL1_INPUTS},
}
#: The listed form names only listed tools (S06 §3.4.4).
PAPER_CONTROL_LISTED_INPUT_SCHEMA = _input_schema(
    "Paper run to control. From `keel_paper_deploy` or `keel_live_monitor`."
)


#: Level 1, the hosted connector (QD-85): the reviewed listed copy with its instructions to the model
#: taken out and no fact cut, served only to a caller whose block says `hosted_definitions: "new"`.
_LISTED_LEVEL1_PAPER_CONTROL = (
    "Pauses, resumes, stops, restarts or updates one simulated paper-trading run; no real orders are "
    "placed and no real capital is at risk. `update` moves the run onto the strategy's newest saved "
    "version and keeps its record; `restart` starts a fresh record of the same version; `stop` ends "
    "the record for good and frees its paper slot. A repeated call is refused when the run is already"
    " in that state. Real capital is set up in the Keel web app. The run's id comes from "
    "`keel_paper_deploy` or `keel_live_monitor`, which also reads the run."
)

PAPER_CONTROL = register(
    OutcomeTool(
        name="keel_paper_control",
        listed_level1_description=_LISTED_LEVEL1_PAPER_CONTROL,
        required_action="backtest.create",
        rate_tier="mutation",
        cli_path=("paper", "control"),
        toolset="paper",
        # grounded-in: system/operating_core.md:116-125 (the `live` section:
        # live control is a separate, armed surface) + paper-trading-v2
        # specs/06 §3.6 (one action per paper write, no arming, the guard)
        # + specs/10 §4 (`update`, the listed form; PT2-90).
        description=PAPER_CONTROL_DESCRIPTION,
        level1_description=PAPER_CONTROL_LEVEL1_DESCRIPTION,
        listed_description=PAPER_CONTROL_LISTED_DESCRIPTION,
        input_schema=PAPER_CONTROL_INPUT_SCHEMA,
        listed_input_schema=PAPER_CONTROL_LISTED_INPUT_SCHEMA,
        annotations={
            "title": "Change a Paper Run (Simulated)",
            "readOnlyHint": False,
            # `stop` is irreversible for its record and `update` replaces the
            # version the run executes in place (OpenAI: "even in only select
            # modes"), so the tool is destructive and hosts confirm each call.
            "destructiveHint": True,
            "idempotentHint": False,
            # Bounded to the caller's own Keel workspace: a simulated run on
            # Keel's market data; it contacts no exchange account and publishes
            # nothing (the annotation policy, _annotation_justifications.py).
            "openWorldHint": False,
        },
        handler=_handler,
        confirm_in_cli=True,
    )
)
