"""`keel_paper_deploy` — start a simulated paper run of a saved strategy.

paper-trading-v2 S06 §3.2 (IC-06-1). The only deploy verb on the platform
that completes in band (§3.1): one call to keel-api's ``POST /v1/paper``
(S01 IC-01-9) under the caller's normal auth, with no account enumeration,
no preview, no confirmation phase and no local state. Every fill is
simulated; no real order is placed and nothing is armed. Going live stays a
web handoff (``keel_live_deploy``).

The module registers only while the paper SDK is released
(``_toolsets.PAPER_SDK_RELEASED``, S06 §3.11 item 1, PT2-28): it is listed in
``outcomes._PAPER_MODULES`` and imported by ``_register_paper_modules``.

Every runtime line it renders comes from ``_paper_strings`` (§3.4.6), so the
listed connector, once its flag flips, renders the listed forms.

The response (IC-06-1): ``deployment_id``, ``venue`` (the route's block,
verbatim), ``status`` (keel-app's word for it, never the raw ``LIVE``),
``strategy_id``, ``schedule``, ``simulated_capital``,
``url`` (``{app}/paper/{id}``), ``remaining`` (the route's object, relayed only
when the route sends it: below 20% of the plan's paper slots) and
``disclosures`` (IC-01-10's two constants), plus ``run_notes``: the two
disclosure lines and the ladder, as the text a reader sees.
"""

from __future__ import annotations

from typing import Any

from keel.errors import EntitlementError, KeelError

from . import _toolsets, register
from ._base import OutcomeResult, OutcomeTool, ToolContext, level1_given, require_applied
from ._paper_book import start_notes
from ._paper_status import paper_status_word
from ._paper_strings import (
    CONTROL_RUNS_POINTER,
    DEPLOY_AUTO_PAUSE_DISCLOSURE,
    DEPLOY_FILL_DISCLOSURE,
    DEPLOY_RUNNING_LINE,
    DEPLOY_SERVER_ERROR_SUGGESTION,
    LADDER_LINE,
)
from .backtest_run import served_quota_fields
from .open_in_app import app_url_for


#: IC-02-2 item 5's simulated-capital presets. The route is the one validator
#: (§3.2.4: it answers 422 to any other value); the declared enum lets every
#: surface refuse one before a request is sent (the declared-choices wrapper,
#: the CLI's Choice), and the handler adds no check of its own.
SIMULATED_CAPITAL_PRESETS: tuple[int, ...] = (1000, 10000, 100000)
DEFAULT_SIMULATED_CAPITAL = 10000

#: IC-01-10's auto-pause constants, disclosed at deploy time (S01 §3.13).
IDLE_AUTO_PAUSE_DAYS = 28
OVER_CAP_GRACE_DAYS = 7

PAPER_CREATE_PATH = "/v1/paper"

#: Level 1 (tool spec T2; lane C2's start inputs): the capability every new input and the ``book`` block need.
BOOKS_CAPABILITY = "books_events"
#: The input that is sent as the ``Idempotency-Key`` header, never in the body (the route has taken the header since
#: spec 01 §5.5; it is published, like the others, only while the service lists ``books_events``).
REPEAT_KEY = "repeat_key"
#: D-09 (founder 2026-12-16, "default to trade now and not wait for the rebalance"): when the run first acts, sent
#: as the live deploy's ``start_now``. Sent only when the caller chose; omitted is keel-api's default, now (every
#: paper start has had its first run at the start: the eager eval, or the deploy request with the run-on-start
#: switch on). The input is ``first_run`` (``now`` / ``next_scheduled_run``), an enum so the CLI flag keeps
#: "omitted" apart from either choice.
FIRST_RUN = "first_run"
FIRST_RUN_NOW = "now"
#: keel-api's ``first_trade`` on the 201 when the caller chose; absent means now.
FIRST_TRADE_NEXT_RUN = "next_scheduled_run"


def first_trade_block(response: Any) -> dict[str, Any]:
    """When the new run first acts, as served: ``{"when": "now" | "next_scheduled_run", "at"?, "text"}``.

    ``now`` (keel-api's ``first_trade`` absent or ``now``): its first run decides on the latest closed bar and its
    fills are priced at live prices (the minute it decided, Q-5830), so its P&L including open positions is measured
    from those fills, written with them. ``next_scheduled_run``: nothing runs before ``next_run_at``."""
    from .live_monitor import _utc_words

    row = response if isinstance(response, dict) else {}
    if row.get("first_trade") == FIRST_TRADE_NEXT_RUN:
        when = _utc_words(row.get("next_run_at"))
        out: dict[str, Any] = {"when": FIRST_TRADE_NEXT_RUN}
        if when:
            out["at"] = row.get("next_run_at")
        out["text"] = (
            f"First run: its next scheduled run{f', {when}' if when else ''}. Nothing runs or fills before it, so "
            "its P&L is not measured until then."
        )
        return out
    return {
        "when": "now",
        "text": (
            "First run: now. It decides on the latest closed bar and fills, simulated at live prices, within about a "
            "minute; its P&L including open positions is measured from those fills."
        ),
    }


#: RW-57: a keyed start the route had already made (keel-api's `repeat: true` on the replayed answer).
REPEAT_WORDS = (
    "A repeat: an earlier start with the same {key} already started {deployment_id}; this is that run, and nothing "
    "new was started."
)


def _simulated_capital(args: dict) -> int:
    value = args.get("simulated_capital")
    return DEFAULT_SIMULATED_CAPITAL if value is None else value


def _run_notes(disclosures: dict[str, int]) -> str:
    """The text a reader sees: what the run is (on paper, not live; R8W item 3), both disclosure lines, then the
    ladder."""
    lines = [
        DEPLOY_RUNNING_LINE.for_profile(),
        DEPLOY_FILL_DISCLOSURE.for_profile(),
        (DEPLOY_AUTO_PAUSE_DISCLOSURE.for_profile() or "").format(
            idle_days=disclosures["idle_auto_pause_days"],
            grace_days=disclosures["over_cap_grace_days"],
        ),
        LADDER_LINE.for_profile(),
    ]
    return "\n".join(line for line in lines if line)


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    strategy_id = str(args.get("strategy_id") or "").strip()
    if not strategy_id:
        raise KeelError(
            "Missing required `strategy_id` argument.",
            error_code="missing_strategy_id",
            exit_code=2,
            suggestion="Pass strategy_id as the positional argument (from keel_strategy_search).",
        )
    simulated_capital = _simulated_capital(args)
    body: dict[str, Any] = {"strategy_id": strategy_id, "simulated_capital": simulated_capital}
    for optional in ("schedule", "config_id"):
        value = args.get(optional)
        if value not in (None, ""):
            body[optional] = value
    # Level 1: the version, what the book rests on, its terms and the book it follows go in the body; the repeat key
    # goes in the Idempotency-Key header. With level 1 on the answer is asked for its `book` block; with it off the
    # request is today's, byte for byte.
    sent = level1_given(PAPER_DEPLOY_INPUT_SCHEMA, args)
    repeat_key = sent.pop(REPEAT_KEY, None)
    # D-09: the first run's choice rides the body, never the book's echo (keel-api answers it as `first_trade`).
    first_run = sent.pop(FIRST_RUN, None)
    body.update(sent)
    if first_run is not None:
        body["start_now"] = first_run == FIRST_RUN_NOW
    kwargs: dict[str, Any] = {}
    if repeat_key:
        kwargs["headers"] = {"Idempotency-Key": str(repeat_key)}
    if _toolsets.level1_on(BOOKS_CAPABILITY):
        kwargs["include"] = "book"

    try:
        response = ctx.get_client().post(PAPER_CREATE_PATH, json=body, **kwargs)
    except EntitlementError as e:
        # §3.2.4: the claim arm (a local anonymous session), the permission
        # arm (a credential that may not run backtests) and HEAD's neutral
        # plan-limit wall for a slot denial with limit ≥ 1 (R-59: no
        # action_url, no other plan, no slot-freeing point; stopping a run
        # lives in the description). Anything else re-raises unchanged.
        from ._paper_walls import paper_wall

        handoff = paper_wall(
            e,
            blocked_action="paper_deploy",
            retry_call={"tool": "keel_paper_deploy", "args": dict(args)},
        )
        if handoff is not None:
            raise handoff from e
        raise
    except KeelError as e:
        # The paper/live timeframe floor (doc 07 §5, D-14): a plan limit, so
        # the plan-limit handoff with a card, not a validation error.
        from ._handoff import maybe_floor_handoff

        floor = maybe_floor_handoff(
            e,
            blocked_action="paper_deploy",
            retry_call={"tool": "keel_paper_deploy", "args": dict(args)},
        )
        if floor is not None:
            raise floor from e
        # A 5xx may have started the run (no idempotency key): the read-back
        # is the run list on this profile, never a blind resend (S10 review F3).
        from ._paper_guard import paper_server_error

        suggestion = DEPLOY_SERVER_ERROR_SUGGESTION.for_profile() or ""
        if repeat_key:
            # The route stores a keyed start's answer: the same call with the same key starts nothing new.
            suggestion = (
                f"The same call with the same {REPEAT_KEY} starts nothing new: it answers with the run the "
                "first call started, if one started."
            )
        server = paper_server_error(e, suggestion=suggestion, keep_message=True)
        if server is not None:
            raise server from e
        raise
    if not isinstance(response, dict) or not response.get("deployment_id"):
        raise KeelError(
            "keel-api answered POST /v1/paper without a deployment_id.",
            error_code="unexpected_response",
            exit_code=1,
            suggestion=f"The run may have started: {CONTROL_RUNS_POINTER.for_profile()}",
        )

    book = response.get("book")
    # The service's echo of the level 1 inputs it applied (`book.applied`); the repeat key rides a header the route
    # has always honoured, so it is not part of the echo.
    require_applied(
        "keel_paper_deploy", sent, book.get("applied") if isinstance(book, dict) else None
    )
    deployment_id = str(response["deployment_id"])
    url = app_url_for("paper", deployment_id, ctx)
    disclosures = {
        "idle_auto_pause_days": IDLE_AUTO_PAUSE_DAYS,
        "over_cap_grace_days": OVER_CAP_GRACE_DAYS,
    }
    extra: dict[str, Any] = {
        "deployment_id": deployment_id,
        "venue": response.get("venue"),
        # keel-app's word for the run's status (Deploying / Paper / Paused /
        # Stopped), never the raw `LIVE` a reader takes for real capital (QA-W2).
        "status": paper_status_word(
            response.get("status"),
            health=response.get("health"),
            pause_reason=response.get("pause_reason"),
        ),
        "strategy_id": response.get("strategy_id") or strategy_id,
        "schedule": response.get("schedule"),
        "simulated_capital": response.get("simulated_capital", simulated_capital),
        "url": url,
    }
    remaining = response.get("remaining")
    if remaining:
        extra["remaining"] = remaining
    # Taking the LAST slot (doc 07 §5): keel-api sends the paper cap's quota
    # block at the exhausted tier, and the run says so — "Last paper slot in
    # use (1 of 1). Trader and Pro run more." — the same renderer and
    # projection as a backtest's notice.
    # keel-api sends that block as one object (null otherwise).
    extra.update(served_quota_fields(response.get("quota")))
    extra["disclosures"] = disclosures
    extra["run_notes"] = _run_notes(disclosures)
    # D-09 (level 1): when the first run is, served and in words. Off: today's answer.
    first = first_trade_block(response) if _toolsets.level1_on(BOOKS_CAPABILITY) else None
    if first is not None:
        extra["first_trade"] = first
        extra["run_notes"] += "\n" + first["text"]
    if isinstance(book, dict):
        # Level 1 (T2): what the book rests on, its terms, the book it follows, as served and in words.
        extra["book"] = book
        notes = start_notes(book)
        if repeat_key and response.get("repeat") is True:
            # RW-57 (round 3b item 26): the route answered a keyed start it had already made with that start's own
            # answer, and keel-api marks the replay (`repeat`, level 1); said first, so a repeat is never read as a
            # second run. An older service that does not mark it says nothing here, as before.
            extra["repeat"] = True
            notes = [
                REPEAT_WORDS.format(key=REPEAT_KEY, deployment_id=response["deployment_id"]),
                *notes,
            ]
        if notes:
            extra["book_notes"] = notes
    # The card's receipt (Q-7603): name, clock, next run, starting balance,
    # from the route's own row. Card-only: under the card-meta arm it leaves
    # the text block for `_meta["keel/card"]`.
    from ._paper_card import paper_card_block

    extra["render"] = paper_card_block(
        response, state=extra["status"], simulated_capital=extra["simulated_capital"]
    )
    if first is not None:
        # D-09: the receipt's first line says when the first run is (the card reads `first_trade`).
        extra["render"]["paper"]["first_trade"] = first["when"]
    return OutcomeResult(run_id=deployment_id, hero_url=url, share_url=None, extra=extra)


PAPER_DEPLOY_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["strategy_id"],
    "properties": {
        "strategy_id": {
            "type": "string",
            "x-cli-positional": True,
            "description": "Strategy to paper-trade. From `keel_strategy_search`.",
        },
        "schedule": {
            "type": "string",
            "description": (
                "Cron schedule for the run's evaluations, derived the same way as a live "
                "run's. Omit for the platform default."
            ),
        },
        "simulated_capital": {
            "type": "integer",
            "enum": list(SIMULATED_CAPITAL_PRESETS),
            "default": DEFAULT_SIMULATED_CAPITAL,
            "x-cli-flag": "--capital",
            "description": (
                "Simulated starting capital preset: 1000, 10000, or 100000 (US dollars)."
            ),
        },
        "config_id": {
            "type": "string",
            "description": "Execution configuration to run with; omit for the strategy's default.",
        },
        # ── Level 1 (T2), each published and sent only while the service lists books_events ──
        "commit_id": {
            "type": "string",
            "description": ("A version id of this strategy to start. Omitted: its newest version."),
            "x-level1": BOOKS_CAPABILITY,
        },
        "rests_on": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 1,
            "maxItems": 5,
            "description": (
                "One to five results or studies (btr_…, stu_…) the run rests on. Omitted: Keel records the "
                "account's latest result for that version at the start, else a fork's source, else that nothing was "
                "promised. It never moves."
            ),
            "x-level1": BOOKS_CAPABILITY,
        },
        "terms": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 1,
            "maxItems": 5,
            "description": "One to five ids of this account's terms records (rec_…) the run is held to.",
            "x-level1": BOOKS_CAPABILITY,
        },
        "follows_book": {
            "type": "string",
            "description": (
                "A paper run of this account (dep_…) this one follows in its slot. A reference only: "
                "nothing is stopped or moved."
            ),
            "x-level1": BOOKS_CAPABILITY,
        },
        # D-09; guidelines (Q-10446): its description is paid for by the other level 1 inputs' words, so the hosted
        # lists' pinned input descriptions do not grow (test_level1_hosted_budget).
        "first_run": {
            "type": "string",
            "enum": [FIRST_RUN_NOW, FIRST_TRADE_NEXT_RUN],
            "description": (
                "Omitted or `now`: the first run acts at once on the latest closed bar. `next_scheduled_run`: at "
                "the next scheduled run."
            ),
            "x-level1": BOOKS_CAPABILITY,
        },
        "repeat_key": {
            "type": "string",
            "minLength": 1,
            "maxLength": 255,
            "description": (
                "The same call with the same key starts one run; a repeat answers with that run. The same key with "
                "other inputs is refused."
            ),
            "x-level1": BOOKS_CAPABILITY,
        },
    },
}

#: Full profile (§3.2.5): what it does, autonomy, the web-handoff half and the
#: lifecycle pointer. The slot sentence is the one place an agent learns how a
#: full slot clears; the quota wall states facts only (§3.2.4b, R-59).
PAPER_DEPLOY_DESCRIPTION = (
    "Start a paper-trading run of a saved strategy: fills are simulated at live "
    "Hyperliquid prices under Keel's published fill model, no real orders are placed "
    "and no funds are at risk. It completes here, in band, without a confirmation step, "
    "and needs no exchange account, wallet or live opt-in. Plans limit how many run at "
    "once and the fastest timeframe; see `keel_plan_usage`. Going live is a separate human step in the Keel web app; `keel_live_deploy` "
    "returns that handoff. The response carries the auto-pause disclosures; manage the "
    "run with `keel_paper_control` and watch it with `keel_live_monitor`. When every slot "
    "is in use, stopping a run frees its slot and ends that run's record. For a newer version of a running strategy, `update` that run instead, which "
    "keeps its record. On a timeout, read `keel_deployments_list` with "
    "`capital_class=practice` before calling again: a second call starts a second run "
    "and takes (or is refused) another slot."
)

#: Listed profile (§3.2.5, §3.4.4; the control sentence and retry sentence,
#: S10 §4-5, PT2-90): served only while the listed flag is on for the caller's
#: host (§3.4.2, FDR-10). Paper compounds plus "simulated", the live half in the listed
#: register, only listed tool names, declarative.
PAPER_DEPLOY_LISTED_DESCRIPTION = (
    "Starts a paper-trading run of a saved strategy: fills are simulated at live "
    "Hyperliquid prices under Keel's published fill model, no real orders are placed "
    "and no real capital is at risk. The run starts here without a confirmation step "
    "and needs no exchange account. Plans limit how many run at once and the fastest "
    "timeframe; see `keel_plan_usage`. Running it with real capital is a step you "
    "take in the Keel web app. The response carries the auto-pause rules; "
    "`keel_live_monitor` reads the run, and `keel_paper_control` pauses, updates or stops "
    "it; stopping frees its slot and ends its record. Each call starts "
    "another run; after a timeout "
    "`keel_live_monitor` shows whether one started."
)


#: Level 1's description (the CLI and the local server, while level 1 is on): facts only, and no tool that a
#: full-profile surface may not list (Q-9642: the default local server does not list the live tools).
PAPER_DEPLOY_LEVEL1_DESCRIPTION = (
    "Starts a paper-trading run of a saved strategy: fills are simulated at live Hyperliquid prices under Keel's "
    "published fill model, no real orders are placed and no funds are at risk. It completes here, in band, without "
    "a confirmation step, and needs no exchange account. It starts `commit_id` (omitted: the newest version); "
    "`rests_on` names the result or study it rests on (omitted: Keel records the account's latest result for that "
    "version, else a fork's source, else that nothing was promised); `terms` names the terms records it is held "
    "to; `follows_book` puts it after another paper run in that run's slot without stopping it. Its first run acts "
    "at once on the latest closed bar unless `first_run` is `next_scheduled_run`. The answer's "
    "`book` says what it rests on and what it follows. `repeat_key` makes the call repeat-safe: the same key starts "
    "one run. Without a key each call starts another run and takes (or is refused) another slot; "
    "`keel_deployments_list` with `capital_class=practice` shows whether one started. Plans limit how many run at "
    "once and the fastest timeframe; `keel_plan_usage` reads them. Every run takes a paper slot until it is "
    "stopped. `keel_paper_control` pauses, stops, updates or replaces a run, and `keel_live_monitor` reads it. "
    "Running a strategy with real capital is a separate step in the Keel web app. The response carries the "
    "auto-pause rules."
)


#: Level 1, the hosted connector (QD-85): the reviewed listed copy with its instructions to the model
#: taken out and no fact cut, served only to a caller whose block says `hosted_definitions: "new"`.
_LISTED_LEVEL1_PAPER_DEPLOY = (
    "Starts a paper run of a saved strategy, simulated at live Hyperliquid prices under Keel's "
    "published fill model; no real orders are placed and no real capital is at risk. It starts, and by "
    "default first acts, at once (`first_run`), with no confirmation or exchange account. Plans "
    "limit how many run at once and the fastest timeframe (`keel_plan_usage`). Real capital is set up in "
    "the web app. "
    "The response carries the auto-pause rules; `keel_live_monitor` reads the run and "
    "`keel_paper_control` pauses, updates or stops it (a stop frees its slot and ends its record). Each call starts "
    "another run; after a timeout `keel_live_monitor` shows whether one started."
)

PAPER_DEPLOY = register(
    OutcomeTool(
        name="keel_paper_deploy",
        listed_level1_description=_LISTED_LEVEL1_PAPER_DEPLOY,
        required_action="backtest.create",
        rate_tier="backtest",
        cli_path=("paper", "deploy"),
        toolset="paper",
        # grounded-in: system/operating_core.md:116-125 (the `live` section:
        # going live hands off to the web app, the description's live half)
        # + paper-trading-v2 specs/06 §3.2.5 (description as policy) and
        # specs/01 §3.13 (the auto-pause rules disclosed at deploy).
        description=PAPER_DEPLOY_DESCRIPTION,
        level1_description=PAPER_DEPLOY_LEVEL1_DESCRIPTION,
        listed_description=PAPER_DEPLOY_LISTED_DESCRIPTION,
        listed_title="Start a Paper Run (Simulated)",
        input_schema=PAPER_DEPLOY_INPUT_SCHEMA,
        annotations={
            "title": "Start a Paper Run (Simulated)",
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
            # Bounded to the caller's own Keel workspace: a simulated run on
            # Keel's market data; it contacts no exchange account and publishes
            # nothing (the annotation policy, _annotation_justifications.py;
            # S10 / PT2-90 alignment with keel_backtest_run).
            "openWorldHint": False,
        },
        handler=_handler,
        confirm_in_cli=False,
    )
)
