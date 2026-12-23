"""`keel_backtest_run` — submit a backtest, optionally wait for completion.

Per spec §4 #7 (lines 281): submits via `POST /v1/backtests`, optionally
polls `GET /v1/backtests/{id}` until terminal, and surfaces final metrics
+ tearsheet URL.

Consolidates legacy `backtest_run`, `backtest_status` (when called for
live polling), and parts of `backtest_list`. Each call queues a NEW run
— this tool is non-idempotent.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError

from keel.api_path import seg
from keel.errors import (
    BACKTEST_ALLOWANCE_CLAUSE,
    MORE_CLAUSE_TIERS,
    EntitlementError,
    KeelError,
    NotFoundError,
    assert_plan_copy,
    block_tier,
    floor_notice,
    more_plan_names,
    notice_more_clause,
    project_first_week,
    render_quota_notice,
)
from keel.hosting import record_outcome
from keel.limit_copy import TIER_NO_NEAR_UNITS
from pipeline_engine.backtest_config import (
    KEEL_FEE,
    BacktestConfig,
    adapt_legacy_initial_capital,
)

from . import register
from ._backtest_view import (
    WINDOW_APPROACH_TEXT,
    attach_run_config,
    build_backtest_view,
    era_metrics,
    fetch_curve_and_reference,
    is_success,
    notes_block,
    signed_drawdown,
)
from ._base import (
    OutcomeResult,
    OutcomeTool,
    ToolContext,
    listed_schema,
    present_choice,
    present_param_schema,
    require_applied,
)
from ._orders import (
    DRY_RUN_INPUT,
    FUNDING_INPUT,
    asked_dry_run,
    dry_run_answer,
    funding_given,
    order_fields,
)
from ._ownership import run_readiness_fields
from ._surface_hints import tool_ref
from .open_in_app import app_url_for


#: Q-8761 part 1 (agent-tool audit F6; research spec 14 §3.7): the two facts a backtest answer states when keel-api
#: serves ``sweep`` (this submit is at least the 5th user run of the strategy by the org in 30 minutes). Each is what
#: a study does, with the plan call of the run's own strategy version (a plan call spends nothing). No plan is named
#: on either: a backtest answer is not a limit (spec 14 SC-6).
SWEEP_MAP_WORDS = "A settings map runs variations like these as one study"
SWEEP_CHECK_WORDS = "A Check tests this strategy against costs and delay as one study"
#: L1-02 (R8-W.md:176, Q-9806's other half): what a plan call spends, said on the offer as every `more` entry says it
#: (`_backtest_view.PLAN_SPENDS_WORDS`), in words the plan-copy guard admits (it refuses "only" as pitch language).
SWEEP_SPENDS_WORDS = (
    "Planning spends nothing; a run of the plan is what counts toward the studies allowance."
)


def sweep_note(block: Any, strategy_id: Any, sequence: Any) -> str | None:
    """``sweep_note`` for an accepted run (Q-8761 part 1), from keel-api's served ``sweep`` block
    (``{runs, minutes, settings_map}``, ``routers/backtests._sweep_heads_up``)::

        A settings map runs variations like these as one study: keel_research_plan(template="map", subjects=[…]).
        A Check tests this strategy against costs and delay as one study: keel_research_plan(template="check",
        subjects=[…]). Settings maps are not on this account's plan.

    The first when the account's plan includes Settings maps (``settings_map: true``), the second when it does not.
    The subject is the run's own version (``Strategy("str_…@3")``, :func:`strategy_get.study_ref`). ``None``, and so
    no field and no line, when keel-api served no block (the count is keel-api's, the SDK keeps no state across
    calls), when Research is not served for this request (the study tools are not on the caller's list), or when the
    run names no version a study can read."""
    if not isinstance(block, dict) or not isinstance(block.get("settings_map"), bool):
        return None
    from ._toolsets import research_served

    if not research_served():
        return None
    from ._research_view import next_call
    from .research_get import MAPS_NOT_ON_PLAN
    from .strategy_get import study_ref

    subject = study_ref(strategy_id, sequence)
    if subject is None:
        return None
    spends = SWEEP_SPENDS_WORDS
    if block["settings_map"]:
        made = next_call("keel_research_plan", {"template": "map", "subjects": [subject]})
        return f"{SWEEP_MAP_WORDS}: {made}. {spends}"
    made = next_call("keel_research_plan", {"template": "check", "subjects": [subject]})
    return f"{SWEEP_CHECK_WORDS}: {made}. {spends} {MAPS_NOT_ON_PLAN}"


def _served_sweep_note(
    client: Any, submission: Any, backtest_id: Any, strategy_id: Any, read: Any = None
) -> str | None:
    """:func:`sweep_note` for one accepted submit, on every answer that reports the run as accepted: not waited
    for, still running when the wait ended, or completed (Q-8999 item 1; a failed or cancelled run says nothing).

    The line names the run's own version, and keel-api's submit answer carries ``sweep`` but not the version's
    ``sequence_number`` (only the run read does, ``routers/backtests._model_to_response``). So the number is taken
    from ``read`` (the run read a waited call already made), else from the submit answer when a keel-api serves it
    there, else from ONE run read made only when a ``sweep`` block was served and Research is served for the
    request: the fifth run of one strategy in 30 minutes, not every submit. That read failing leaves the answer
    without the line; it is a fact about the account's runs, never a reason to fail a run that was accepted."""
    block = submission.get("sweep") if isinstance(submission, dict) else None
    if not isinstance(block, dict) or not isinstance(block.get("settings_map"), bool):
        return None
    sequence = read.get("sequence_number") if isinstance(read, dict) else None
    if sequence is None:
        sequence = submission.get("sequence_number")
    if sequence is None and read is None:
        from ._toolsets import research_served

        if not research_served():
            return None
        try:
            fetched = client.get(f"/v1/backtests/{seg(backtest_id)}")
        except KeelError:
            return None
        sequence = fetched.get("sequence_number") if isinstance(fetched, dict) else None
    return sweep_note(block, strategy_id, sequence)


# Terminal API statuses (lowercased — the API returns lowercase). "timeout" is the worker's hard-timeout TIMEOUT
# (Q-2424): a run that stopped there is over, never "still running".
_TERMINAL_STATUSES = {"succeeded", "completed", "failed", "cancelled", "timeout"}

#: Q-2424: what a run that stopped at the worker's time limit says (it has no results). A fact; what a shorter run
#: takes is the reader's call (QD-103).
TIMEOUT_INFO = (
    "Backtest terminated with status=timeout: it ran past the time one backtest may take, and it has no results. "
    "A shorter window or fewer coins takes less time."
)
_SUCCESS_STATUSES = {"succeeded", "completed"}
# A run that ENDED badly within the call (Q-2293). The audit records the run's
# verdict as `outcome.is_error` even though the CALL succeeded and returns a
# normal envelope: "failed" is the worker's FAILED, "timeout" its hard-timeout
# TIMEOUT (served lowercased; terminal since Q-2424).
# "cancelled" is deliberately absent -- a cancel is the user's act, not a
# failure -- and so is every non-terminal status: a run still queued or
# running when the poll budget ends is not an error.
_RUN_FAILED_STATUSES = frozenset({"failed", "timeout"})

# Polling cadence (Q-0573 / cli-backtest-wait-budget-too-short): the two
# surfaces get different wall-clock budgets when `wait=true`. Non-interactive
# callers (MCP tools, `--format json` agents) keep ~90s — a blocking tool
# call inside an agent turn must return promptly, and the envelope's
# status_url handoff covers the rest. Interactive terminals (ctx.is_tty)
# poll up to 5 minutes with a progress line: observed healthy runs take
# ~141s, and a human watching a progress line can always Ctrl-C.
_POLL_INTERVAL_S = 3.0
# The first seconds poll FAST (Q-1870): a healthy run is queued for
# 0.1-0.8 s and executes in 2.4-5.7 s (staging, 2026-09-23), so a flat 3 s
# cadence found a 3.2 s run at 6 s — up to a whole interval of dead wait on
# every call, twice the run itself. Inside `_POLL_FAST_WINDOW_S` the cadence
# is `_POLL_FAST_INTERVAL_S` (never slower than `_POLL_INTERVAL_S`); a GET of
# one run row costs keel-api ~20 ms, so the extra polls are free.
_POLL_FAST_INTERVAL_S = 0.5
_POLL_FAST_WINDOW_S = 12.0
_POLL_MAX_S = 90.0
_POLL_MAX_INTERACTIVE_S = 300.0


def _poll_budget_s(ctx: ToolContext) -> float:
    """Wall-clock polling budget for this surface."""
    return _POLL_MAX_INTERACTIVE_S if ctx.is_tty else _POLL_MAX_S


def run_wait_s(ctx: ToolContext) -> float:
    """The wait a backtest run spends inside its call (round L2, the coordinator's ruling beside L2-81): the hosted
    connector's 50 s (``research_run.HOSTED_WAIT_S``: ChatGPT ends any tool call after one minute, and an answer a
    host cuts after the run was started and charged is lost), else :func:`_poll_budget_s` (the local server's and the
    CLI's JSON 90 s, a terminal's 300 s), unchanged. Every account: the wait is not an answer shape, and a cut answer
    after a charged start is the defect."""
    from keel.hosting import is_hosted

    from .research_run import HOSTED_WAIT_S

    if not ctx.is_tty and is_hosted():
        return min(HOSTED_WAIT_S, _poll_budget_s(ctx))
    return _poll_budget_s(ctx)


#: This tool's `present` default, as its parameter description states it.
PRESENT_DEFAULT = "`receipt`"


def _view_size(args: dict) -> str:
    """`receipt` unless the caller asked to present the whole thing.

    A submitted run is a STEP — the default is the one-line receipt that
    opens in place. `present="view"` is the caller saying "this is the
    run we are about to discuss" (BUILD §2.4).
    """
    return "evidence" if present_choice(args) == "view" else "receipt"


#: The submit warnings that mean "the window that ran is not the one asked
#: for" (keel-api `utils/backtest_window.clamp_warning`).
WINDOW_ADJUSTED_CODES = frozenset({"WINDOW_CLAMPED_TO_COVERAGE", "WINDOW_CLAMPED_TO_SERIES_ERA"})

#: What `window_adjusted` carries, when the server sent it.
_WINDOW_ADJUSTED_KEYS = (
    "requested_start",
    "requested_end",
    "effective_start",
    "effective_end",
    "start_reason",
    "series_era_loader",
)


def window_adjusted(submission: Any) -> dict[str, Any] | None:
    """The submit response's window-moved warning, or None (Q-1842).

    keel-api has always sent it — `warnings: [{code: WINDOW_CLAMPED_…,
    message}]` on the 201 — and this tool dropped the whole `warnings` list,
    so a `start_date=2024-01-01` request that ran from 2024-07-27 came back
    as a result over a window nobody asked for, with nothing saying so. The
    message is the server's (it owns the reason); this only relays it.
    """
    warnings = submission.get("warnings") if isinstance(submission, dict) else None
    for warning in warnings or []:
        if not isinstance(warning, dict) or warning.get("code") not in WINDOW_ADJUSTED_CODES:
            continue
        message = warning.get("message")
        if not isinstance(message, str) or not message.strip():
            continue
        out: dict[str, Any] = {"code": warning["code"], "message": message.strip()}
        out.update({k: warning[k] for k in _WINDOW_ADJUSTED_KEYS if warning.get(k) is not None})
        return out
    return None


def _attach_view(
    extra: dict[str, Any],
    detail: dict,
    *,
    size: str,
    hero_url: str | None,
    ctx: ToolContext,
    adjusted: dict[str, Any] | None = None,
    reference: dict[str, Any] | None = None,
    prefetched: dict[str, Any] | None = None,
) -> dict | None:
    """Put the backtest `view` + `render` hints on an envelope in progress.

    `prefetched` carries reads the caller already made concurrently
    (Q-1870) — `config` is `run_config`'s answer; absent, it is read here.

    `adjusted` (the window-moved warning) rides three ways, because each
    reader looks in one place: `window_adjusted` (structured), `window_note`
    (the text block's `window:` line — the model's only channel on
    claude.ai) and `view.window_note` (the card's receipt line).

    The run's served facts (the window object; on a completed run the
    reference, realism, sample-size and good-result data) attach here too,
    so every exit of this tool carries the same set (spec 02 §2.4).
    """
    from ._backtest_view import attach_run_facts
    from ._render import card_render_block

    attach_run_facts(extra, detail, client=ctx.get_client(), reference=reference)
    view = build_backtest_view(detail, size=size, url=hero_url, reference=reference)
    if view is not None:
        extra["view"] = view
        if prefetched is not None and "config" in prefetched:
            attach_run_config(extra, view, ctx.get_client(), detail, config=prefetched["config"])
        else:
            attach_run_config(extra, view, ctx.get_client(), detail)
    if adjusted is not None:
        extra["window_adjusted"] = adjusted
        extra["window_note"] = adjusted["message"]
        if view is not None:
            view["window_note"] = adjusted["message"]
    extra["render"] = card_render_block(
        "backtest", fallback_url=hero_url, ctx=ctx, note=extra.get("deploy")
    )
    return view


#: `config`'s description, one template for both profiles: the full profile's default-fee clause names the builder
#: fee; the listed connector's names :data:`pipeline_engine.backtest_config.KEEL_FEE` (Q-10985, lane FIXCI3: D-12 keeps
#: "builder fee" off the listed surface, the SDK's G4 scan). Hosted text, so neither grows past Q-10940's 124 characters.
_CONFIG_DESCRIPTION = "This run's starting capital, fee and slippage. Omitted, saved costs and cash apply, else the defaults ({})."
CONFIG_DESCRIPTION = _CONFIG_DESCRIPTION.format("no Keel builder fee")
LISTED_CONFIG_DESCRIPTION = _CONFIG_DESCRIPTION.format(f"without {KEEL_FEE}")


def _sdk_backtest_config_schema() -> dict[str, Any]:
    """Canonical schema plus the one exact deprecated SDK alias.

    `leverage`'s wording is the model's own (spec 03 §2.8: ONE owner, so the
    CLI, the API docs and this schema say the same); the listed profile
    omits the parameter (`_base.LISTED_SCHEMA_OMISSIONS`).
    """
    schema = BacktestConfig.model_json_schema()
    # Omitted, keel-api applies the account's saved costs and cash first (`saved_defaults`, RW-41), so
    # "the platform defaults apply" was false for an account with a saved preference (Q-10940, L4-10).
    # Q-10985 (lane FEEWORDS2): and the defaults carry no Keel builder fee, which paper and live add; one
    # character shorter than before (hosted text, no growth).
    schema["description"] = CONFIG_DESCRIPTION
    schema["properties"]["initial_capital"] = {
        **schema["properties"]["init_cash"],
        "description": "Deprecated alias for init_cash; do not provide both.",
        "deprecated": True,
    }
    return schema


def _version_ref(value: Any) -> str | None:
    """`version` as the wire wants it: a decimal string (spec 03 §2.1).

    keel-api's request models are strict, so a JSON integer would 422; an
    integer (or a `#N`-free digit string) is sent as its decimal string, a
    tag / `HEAD~N` / commit id as given. Empty ⇒ not pinned.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value)
    text = str(value).strip()
    return text or None


def _sequence_range(client: Any, strategy_id: Any) -> str:
    """` (1…7)` — the strategy's version range, or empty.

    Advisory: one read of the strategy row on a refusal path; a failure
    costs the range, never the error the caller is about to see.
    """
    try:
        meta = client.get(f"/v1/strategies/{seg(strategy_id)}")
    except Exception:  # noqa: BLE001 — the range is a nicety on an error path
        return ""
    head = meta.get("current_sequence") if isinstance(meta, dict) else None
    if isinstance(head, int) and not isinstance(head, bool) and head >= 1:
        return f" (1…{head})"
    return ""


def _is_pinned(args: dict) -> bool:
    """Whether the caller pinned what runs — `commit_id` OR `version`.

    One predicate for the write-through guard: a pinned run never
    auto-pushes, whichever of the two named the pin (spec 03 §2.1).
    """
    return bool(args.get("commit_id")) or _version_ref(args.get("version")) is not None


def _default_end_date() -> str:
    """Return today's UTC date for open-ended backtest ranges."""
    return datetime.now(UTC).date().isoformat()


# NO hardcoded start (Q-1701). An omitted `start_date` is sent as OMITTED so
# keel-api applies its own floor, which this side cannot compute:
# `max(universe_floor, series_era(timeframe))`
# (services/keel-api/src/utils/backtest_window.py). 15min and coarser are
# served from the venue capture and reach back to 2024 (platform depth floor
# 2024-07-27); a clock finer than the capture is built from the 1m grid and
# can only start at its era (2025-03-22). The per-clock default window is the
# founder's spec-06 ruling (5min 60d, 15min 90d, coarser 5,000 bars,
# era-capped) and likewise belongs to the API. A constant here would arrive as
# an EXPLICIT start and silently defeat all of it.


def _extract_summary_metrics(metrics: dict | None) -> dict | None:
    """Pull canonical metric keys out of the freeform `metrics` blob.

    The API returns `metrics` as a `dict | None`; backtest workers write
    a variety of keys. We surface the standard set the agent cares about
    and drop everything else into `extra.metrics_raw` so nothing is lost.
    """
    if not metrics:
        return None

    canonical_keys = (
        "sharpe",
        "sharpe_ratio",
        "total_return_pct",
        "total_return",
        "max_drawdown_pct",
        "max_drawdown",
        "win_rate_pct",
        "win_rate",
        # The positions view (trade-metrics spec 01 §3); an Era B run's win
        # rate arrives here, never under `win_rate`.
        "position_win_rate",
        "turnover",
        "annual_return_pct",
        "annual_return",
        "volatility",
        "calmar",
        "sortino",
        "trades",
        "num_trades",
    )
    # The trade keys by era (spec 01 §4.2, `era_metrics`).
    read = era_metrics(metrics)
    summary = {k: read[k] for k in canonical_keys if k in read}
    # One drawdown sign on every model-visible block (Q-1805).
    return signed_drawdown(summary) if summary else None


#: Most urgent first — the block whose sentence the agent reads. Every
#: notable unit still rides in `quota`; this only picks the headline.
_TIER_ORDER = ("exhausted", "critical", "warn", "notice")


#: The quota block keys an agent surface passes through (D-14, 04 §4.4):
#: the caller's own numbers and reset, and `more_plans` — the NAMES of the
#: plans that include more of this unit, projected from keel-api's
#: `higher_plans` (which also carries their limits: never passed, founder
#: Q1). An allow-list — not a strip-list — means a future server field can
#: never reach a surface whose policy was not reviewed for it. `first_week`
#: (connect-onboarding spec 01 §1.8) is present only while a first-week
#: allowance is active, and is itself projected to `errors.FIRST_WEEK_KEYS`.
QUOTA_BLOCK_KEYS: tuple[str, ...] = (
    "unit",
    "limit",
    "used",
    "remaining",
    "resets_at",
    "first_week",
    "more_plans",
)


def project_quota_block(block: dict[str, Any]) -> dict[str, Any]:
    """One served quota block projected to :data:`QUOTA_BLOCK_KEYS`. ``more_plans`` rides only at the tiers whose
    notice names them (:data:`keel.errors.MORE_CLAUSE_TIERS`: 75%, 90%, a small meter's last unit, none left): a
    block at the 50% notice is a ready answer, a bare count, in its data as in its words (mcp-conversion D-15, "Not
    on a ready answer"; Q-9811: a backtest at 10 of 20 carried ``more_plans`` beside a notice that names none)."""
    derived = ("first_week", "more_plans")
    out = {k: block[k] for k in QUOTA_BLOCK_KEYS if k in block and k not in derived}
    first_week = project_first_week(block.get("first_week"))
    if first_week:
        out["first_week"] = first_week
    if block_tier(block) not in MORE_CLAUSE_TIERS:
        return out
    if isinstance(block.get("higher_plans"), list) or isinstance(block.get("more_plans"), list):
        names = more_plan_names(block)
        if names:
            out["more_plans"] = names
    return out


def _quota_envelope_fields(blocks: Any) -> dict[str, Any]:
    """`quota` (projected) + `quota_notice` (the rendered line), or nothing.

    The sentence is rendered from the MOST URGENT block — a run that is
    both 90% through its compute and 50% through its run count should read
    the compute line — and every block rides in `quota`, projected to
    :data:`QUOTA_BLOCK_KEYS`, so the agent can still report every unit.
    Returns an empty dict when the server reported nothing notable, so the
    keys are absent rather than null (an empty quota key reads as "you have
    none").

    The notice (doc 07 §5): ``4 of 25 backtests left; resets Sat 5 Dec.``,
    plus, at the warn/critical/exhausted tiers, the served names of the
    plans that include more: ``Trader and Pro include more.`` Never their
    numbers, a price or a link (Q-2080).
    """
    if not isinstance(blocks, list) or not blocks:
        return {}
    # An unlimited unit has no allowance to report (the headroom arm skips
    # it for the same reason), and its projection would be a bare `unit`.
    # A silent unit (compute, PLANS-REVIEW R7) is never a count: its block
    # rides only once it is spent.
    notable = [
        b
        for b in blocks
        if isinstance(b, dict)
        and not b.get("unlimited")
        and (str(b.get("unit") or "") not in TIER_NO_NEAR_UNITS or block_tier(b) == "exhausted")
    ]
    if not notable:
        return {}
    fields: dict[str, Any] = {"quota": [project_quota_block(b) for b in notable]}
    # Ranked by THE near rule (block_tier, R17), not an older server's tier.
    ranked = sorted(
        notable,
        key=lambda b: (
            _TIER_ORDER.index(block_tier(b)) if block_tier(b) in _TIER_ORDER else len(_TIER_ORDER)
        ),
    )
    # The first week rides the line it counts, in the row's own first-week
    # words (R16): the allowance never makes a response carry a quota line,
    # and it is never a `next` step. The most urgent block that HAS a line
    # speaks (a spent silent unit rides `quota` with none).
    spoken = next(((b, t) for b in ranked for t in (render_quota_notice(b),) if t), None)
    if spoken:
        block, sentence = spoken
        # Q-10612: the date the first-week part ends, after the count and before the more clause.
        from ._status_view import first_week_end_sentence

        end = first_week_end_sentence(block)
        if end:
            more = notice_more_clause(block)
            if more and sentence.endswith(" " + more):
                sentence = f"{sentence[: -len(more) - 1]} {end} {more}"
            else:
                sentence = f"{sentence} {end}"
            sentence = assert_plan_copy(sentence)
        fields["quota_notice"] = sentence
    return fields


def served_quota_fields(served: Any) -> dict[str, Any]:
    """:func:`_quota_envelope_fields` over a deploy route's `quota`: one
    object when that deploy took the last slot (paper create/restart, live
    deploy), else null; a list reads the same way."""
    return _quota_envelope_fields([served] if isinstance(served, dict) else served)


#: The units a backtest run spends — the ones the headroom block reports.
_BACKTEST_UNITS = ("backtest_runs", "backtest_compute_seconds")


def _headroom_blocks(client: Any) -> list[dict[str, Any]]:
    """The backtest units' headroom as quota blocks, for the compare-hint arm
    (spec 03 §2.3): ONE advisory `GET /v1/entitlements` read, made only
    when the submit carried no ladder. Advisory — a failure costs the block,
    never the run; an unlimited unit has nothing to report.
    """
    try:
        payload = client.get("/v1/entitlements")
    except Exception:  # noqa: BLE001 — headroom is advisory
        return []
    balances = payload.get("balances") if isinstance(payload, dict) else None
    blocks: list[dict[str, Any]] = []
    for balance in balances or []:
        if not isinstance(balance, dict) or balance.get("unit") not in _BACKTEST_UNITS:
            continue
        granted, available = balance.get("granted"), balance.get("available")
        if not isinstance(granted, int) or not isinstance(available, int):
            continue
        if granted >= 2147483647:
            continue  # unlimited: "N of ∞" is not a fact worth a line
        block: dict[str, Any] = {
            "unit": balance["unit"],
            "limit": granted,
            "used": balance.get("spent"),
            "remaining": available,
        }
        for key in ("period", "resets_at", "tier", "first_week", "higher_plans"):
            if balance.get(key) is not None:
                block[key] = balance[key]
        blocks.append(block)
    return blocks


def _poll_delay(elapsed_s: float) -> float:
    """Seconds to wait before the next status read, `elapsed_s` into the poll."""
    if elapsed_s < _POLL_FAST_WINDOW_S:
        return min(_POLL_FAST_INTERVAL_S, _POLL_INTERVAL_S)
    return _POLL_INTERVAL_S


def _poll_until_terminal(
    client, backtest_id: str, *, budget_s: float, progress: bool = False
) -> dict:
    """Poll `GET /v1/backtests/{id}` until status is terminal or `budget_s`
    is exhausted. Returns the last status snapshot regardless.

    With `progress=True` (interactive terminals) a single self-overwriting
    status line is written to stderr each poll so the user sees liveness
    and knows Ctrl-C is available."""
    import sys

    started = time.monotonic()
    deadline = started + budget_s
    snapshot: dict = {}
    wrote_progress = False
    try:
        while time.monotonic() < deadline:
            snapshot = client.get(f"/v1/backtests/{seg(backtest_id)}")
            status = (snapshot.get("status") or "").lower()
            if status in _TERMINAL_STATUSES:
                return snapshot
            if progress:
                elapsed = int(time.monotonic() - started)
                print(
                    f"\r  backtest {backtest_id}: {status or 'queued'} — "
                    f"{elapsed}s elapsed (Ctrl-C to stop waiting)",
                    end="",
                    file=sys.stderr,
                    flush=True,
                )
                wrote_progress = True
            time.sleep(_poll_delay(time.monotonic() - started))
        return snapshot
    finally:
        if wrote_progress:
            print(file=sys.stderr)


def _retry_args(args: dict) -> dict[str, Any]:
    """The blocked call, as a call that reruns EXACTLY it (Q-1807).

    Every argument the caller passed that this tool declares — the pinned
    ``commit_id`` (including one the write-through guard just pinned),
    ``start_date``, ``end_date``, ``config``, ``present`` … — and nothing
    the caller did not pass. The resume used to carry only strategy_id and
    the dates, so a wall hit on a pinned v3 would, once followed after the
    reset, backtest HEAD: a different version from the one the user asked
    for. Filtered by the tool's own schema so adapter-internal keys never
    leak into an executable call.

    An omitted date stays omitted (Q-2012 / Q-2029). The resume used to add
    the ``end_date`` this call resolved to (the day of the wall), so a call
    made without dates came back as one WITH a date the user never named —
    stale by the reset the resume waits for. Rerun without it, the platform
    applies its default window again.
    """
    from . import get as get_tool

    declared = get_tool("keel_backtest_run").input_schema["properties"]
    return {k: v for k, v in args.items() if k in declared and v is not None}


# ── Level 1 run inputs (tool spec T8, T10; lanes B-5 and A5) ──────────────────────────────────────────────────────

#: The capability of "on the conditions of", "with its coins" and "the same, to today" (handoffs/B-5.md §5).
RUN_CONDITIONS_CAPABILITY = "conditions_of"
#: The capability of a run of a variation (handoffs/A5.md §1).
VARIATIONS_CAPABILITY = "variations"
#: Lane A5's route: a run of a named version with a list of settings applied, without saving a version.
VARIATIONS_PATH = "/v1/backtests/variations"
#: The four groups "on the conditions of" copies (handoffs/B-5.md §3), in the service's order.
CONDITION_GROUPS = ("period", "pick_day", "frictions", "cash")
_CONDITION_INPUTS = ("conditions_of", "groups", "with_coins", "continue_of")
_VARIATION_INPUTS = ("set", "pick_day")


def _copies_period(args: dict) -> bool:
    """The run's period comes from another result: "the same, to today", or "on the conditions of" with the
    period among its groups (all four when `groups` is not given)."""
    if args.get("continue_of"):
        return True
    if not args.get("conditions_of"):
        return False
    groups = args.get("groups")
    return groups is None or "period" in groups


def _run_inputs(args: dict) -> tuple[dict[str, Any], dict[str, Any]]:
    """``(the condition inputs to send to POST /v1/backtests, the variation inputs for lane A5's route)``.

    By the time the handler runs, lane D1's guard has refused any of these the service does not list, so what is
    here is sent. A variation runs on another result's footing too (round 3b item 20, RW-23): with `set` or
    `pick_day`, `conditions_of` / `continue_of` (and `groups`) ride lane A5's route, which copies the period, the
    costs and the cash and keeps the variation's own pick day. `with_coins` makes the run a variation itself, so
    beside `set` / `pick_day` it is refused here, before anything is sent or charged."""
    from ._base import level1_given

    given = level1_given(INPUT_SCHEMA, args)
    conditions = {k: given[k] for k in _CONDITION_INPUTS if k in given}
    varied = {k: given[k] for k in _VARIATION_INPUTS if k in given}
    if varied and "with_coins" in conditions:
        raise KeelError(
            "A run of a variation (`set`, `pick_day`) and `with_coins` are two calls: `with_coins` makes the "
            "run a variation of its own; nothing was sent.",
            error_code="usage_error",
            exit_code=2,
            suggestion=(
                "One call: the variation with `set` (its coins as `universe.*` settings) on "
                "`conditions_of`, or `conditions_of` with `with_coins` and no `set` or `pick_day`."
            ),
        )
    if varied.get("set") is not None and not isinstance(varied["set"], dict):
        raise KeelError(
            '`set` is an object of settings and values, e.g. {"step[2].period": 14}.',
            error_code="usage_error",
            exit_code=2,
        )
    if "groups" in conditions:
        conditions["groups"] = list(conditions["groups"])
    return conditions, varied


def _variation_body(body: dict[str, Any], varied: dict[str, Any]) -> dict[str, Any]:
    """Lane A5's request from today's submit body: the base is the pinned version or commit, else HEAD.

    A continuation (``continue_of``) with no version named sends no base: the route then varies the source's own
    version, as ``continue_of`` promises (handoffs/R3b-E.md). ``conditions_of``, ``continue_of`` and ``groups``
    ride as sent."""
    out: dict[str, Any] = {"strategy_id": body["strategy_id"]}
    pinned = body.get("version") or body.get("commit_id")
    if pinned or not body.get("continue_of"):
        out["base"] = str(pinned or "HEAD")
    out["set"] = dict(varied.get("set") or {})
    if varied.get("pick_day"):
        out["pick_day"] = varied["pick_day"]
    for key in ("conditions_of", "continue_of", "groups"):
        if body.get(key) is not None:
            out[key] = body[key]
    for key in ("start_date", "end_date", "backtest_config"):
        if body.get(key) is not None:
            out[key] = body[key]
    return out


def _variation_echo(submission: Any, varied: dict[str, Any]) -> dict[str, Any]:
    """What lane A5's answer says it applied, as ``{input: value}`` for ``require_applied``.

    ``set`` is confirmed when every setting named is in ``variation.applied`` or named by one of
    ``variation.settings``; ``pick_day`` when ``variation.pick_day`` holds the day applied."""
    variation = submission.get("variation") if isinstance(submission, dict) else None
    if not isinstance(variation, dict):
        return {}
    echo: dict[str, Any] = {}
    if "set" in varied:
        applied = variation.get("applied") if isinstance(variation.get("applied"), dict) else {}
        named = {
            str(row.get("named"))
            for row in variation.get("settings") or []
            if isinstance(row, dict) and row.get("named") is not None
        }
        if all(key in applied or key in named for key in varied["set"]):
            echo["set"] = applied
    pick = variation.get("pick_day")
    if "pick_day" in varied and isinstance(pick, dict) and pick.get("applied"):
        echo["pick_day"] = pick["applied"]
    return echo


def _applied_words(applied: Any) -> str | None:
    """One line from ``applied``: each copied group and what became of it (the service's own statuses)."""
    if not isinstance(applied, dict):
        return None
    for key, verb in (("continue_of", "Continued"), ("conditions_of", "On the conditions of")):
        block = applied.get(key)
        if not isinstance(block, dict):
            continue
        groups = block.get("groups") if isinstance(block.get("groups"), dict) else {}
        parts = []
        said: list[str] = []
        for name in CONDITION_GROUPS:
            group = groups.get(name)
            if not isinstance(group, dict):
                continue
            status = str(group.get("status") or "").replace("_", " ")
            if name == "period" and group.get("start_date"):
                status += f" ({group.get('start_date')} to {group.get('end_date')})"
                if group.get("moved"):
                    status += ", moved by the window's clamps"
            if group.get("defaulted"):
                status += f", defaulted: {', '.join(str(d) for d in group['defaulted'])}"
            parts.append(f"{name.replace('_', ' ')} {status}")
            if name == "pick_day" and isinstance(group.get("words"), str) and group["words"]:
                # 3D-16 (level 1, the variation route): the day this run's coins were picked and the source's
                said.append(group["words"])
        head = f"{verb} {block.get('source')}"
        if key == "continue_of":
            head += f" to {block.get('end_date')}"
            span = block.get("span") if isinstance(block.get("span"), dict) else {}
            if span.get("carried") is False and span.get("why"):
                head += f"; the traded start may move: {span['why']}"
        return " ".join([head + (": " + "; ".join(parts) if parts else "") + ".", *said])
    return None


def _pick_day_call(applied: Any) -> dict[str, Any] | None:
    """3D-16 (level 1, the variation route): when this run's pick day differs from its source's, the service's
    ``by`` (this request again on the source's day, filled in) as the answer's next call. None otherwise."""
    if not isinstance(applied, dict):
        return None
    for key in ("continue_of", "conditions_of"):
        block = applied.get(key)
        groups = block.get("groups") if isinstance(block, dict) else None
        group = groups.get("pick_day") if isinstance(groups, dict) else None
        by = group.get("by") if isinstance(group, dict) else None
        if isinstance(by, dict) and by.get("tool") and isinstance(by.get("input"), dict):
            return {
                "tool": by["tool"],
                "args": dict(by["input"]),
                "reason": f"the same run on {block.get('source')}'s pick day, so the two compare",
            }
    return None


def reused_fields(submission: Any) -> dict[str, Any]:
    """D-04 (Q-2439, keel-api ``038de74dfb``): an identical re-run is answered from the stored run (``200``) with
    ``reused: {ref, at, words}`` and a ``RUN_REUSED`` warning in the same words: "Same as btr_…, finished … UTC: …
    No backtest was used." Relayed with its sentence as ``line`` (keel-api's words, never re-worded), for every account:
    the service serves it to every account, and the run it names is the answer, so the count did not move. Nothing
    when the service sent none (a new run, or an older keel-api)."""
    reused = submission.get("reused") if isinstance(submission, dict) else None
    if not isinstance(reused, dict) or not reused.get("ref"):
        return {}
    words = reused.get("words")
    line = (
        words
        if isinstance(words, str) and words.strip()
        else f"Same as {reused['ref']}; no backtest was used."
    )
    return {"reused": {**reused, "line": line}}


def repeat_fields(submission: Any) -> dict[str, Any]:
    """3C-8 (level 1): ``repeat_of`` as the service sent it (``{ref, at}``: the account already holds a finished
    result of this version on these conditions, grade "same"), with the sentence the answer prints. The run still
    ran and spent one backtest. Nothing when level 1 is off or the service sent none.

    L2-28 (T12, audit A-10): keel-api grades the match (lane B1's L2-13, ``repeat_of.grade``): ``same_asked`` when
    the window asked and the costs match but the days covered do not (W35: a run that added the Dec 14 bar read
    "repeats it"), so the line says what matched and never "repeats". ``same``, or no grade (an older keel-api),
    keeps today's line (handoffs/RL2-B1.md §4)."""
    from ._toolsets import level1_on

    repeat = submission.get("repeat_of") if isinstance(submission, dict) else None
    if not isinstance(repeat, dict) or not repeat.get("ref") or not level1_on():
        return {}
    ref = str(repeat["ref"])
    # 3D-9: a variation's run repeats a run of the same variation, not of a saved version
    what = "variation" if isinstance(submission.get("variation"), dict) else "version"
    if (repeat.get("grade") or "same") == "same_asked":
        at = _minute_utc(repeat.get("at"))
        when = f" ({at})" if at else ""
        line = f"Same {what}, window asked and costs as {ref}{when}; this run spent one backtest."
    else:
        line = (
            f"This {what} already has a result on these conditions ({ref}). This run spent one backtest and "
            "repeats it."
        )
    return {"repeat_of": {**repeat, "line": line}}


def _minute_utc(instant: Any) -> str | None:
    """An ISO instant as ``YYYY-MM-DD HH:MM UTC``; the value as served when it does not parse; ``None`` for none."""
    if not isinstance(instant, str) or not instant.strip():
        return None
    try:
        stamp = datetime.fromisoformat(instant.strip().replace("Z", "+00:00"))
    except ValueError:
        return instant.strip()
    if stamp.tzinfo is not None:
        stamp = stamp.astimezone(UTC)
    return stamp.strftime("%Y-%m-%d %H:%M UTC")


def _applied_fields(submission: Any, *, conditions: bool, varied: bool) -> dict[str, Any]:
    """The answer's echo of the run inputs, in the answer the model reads: nothing when none was sent."""
    if not isinstance(submission, dict):
        return {}
    out: dict[str, Any] = {}
    served = submission.get("applied") if isinstance(submission.get("applied"), dict) else None
    # The saved costs and cash a run neither gave nor copied (round 3b item 17, handoffs/R3b-E.md): keel-api
    # serves `applied.defaults` only with level 1 on, so off nothing here is read.
    defaults = served.get("defaults") if served is not None else None
    if served is not None and (conditions or isinstance(defaults, dict)):
        out["applied"] = served
        line = _applied_words(served) if conditions else None
        if line:
            out["applied_line"] = line
        call = _pick_day_call(served) if conditions else None
        if call is not None:
            out["next_call"] = call
    if varied and isinstance(submission.get("variation"), dict):
        variation = submission["variation"]
        out["variation"] = variation
        if variation.get("description"):
            # A variation on another result's footing (round 3b item 20) says both: what varied, then what was
            # copied.
            said = f"A variation of {(variation.get('base') or {}).get('ref')}: {variation['description']}."
            out["applied_line"] = (
                f"{said} {out['applied_line']}" if out.get("applied_line") else said
            )
        # Agent-surface-quality D3: a pick day before the earliest the coin rule allows ran as of that earliest day;
        # keel-api's words say which day the coins were picked as of and which day was asked.
        pick = variation.get("pick_day")
        clamped = pick.get("words") if isinstance(pick, dict) and pick.get("clamped") else None
        if isinstance(clamped, str) and clamped:
            out["applied_line"] = (
                f"{out['applied_line']} {clamped}" if out.get("applied_line") else clamped
            )
    if isinstance(defaults, dict) and isinstance(defaults.get("words"), str) and defaults["words"]:
        out["applied_line"] = (
            f"{out['applied_line']} {defaults['words']}"
            if out.get("applied_line")
            else defaults["words"]
        )
    return out


def _level1_run_reads(client: Any, backtest_id: str, detail: dict) -> list[Any]:
    """The two reads a finished run's own answer adds at level 1 (round 3b item 25, RW-45): its record (the
    conditions in Keel's words, the pick day, the first trading day) and what was tried. Made beside the finished
    run's other reads, so the answer waits for none of them in sequence. None while ``series`` is not listed."""
    from ._backtest_view import SERIES_CAPABILITY, level1_on_for, run_read, tried_block

    if not level1_on_for(SERIES_CAPABILITY):
        return []
    strategy_id, version = detail.get("strategy_id"), detail.get("sequence_number")
    ref = f"{strategy_id}@{version}" if strategy_id and version is not None else strategy_id
    return [
        lambda: run_read(client, backtest_id, "record"),
        lambda: tried_block(client, ref),
    ]


def _settings_reads(client: Any, detail: dict, varied: Any) -> list[Any]:
    """L2-90 (audit A-19), lane C1's call of lane C3's helper: a finished run of a version carries that version's
    settings, each address with its value and what it is (``_settings_view.settings_block``), so the next run's
    ``set`` needs no read of the 35 to 47 KB strategy (W17). One read, beside the finished run's others, only with
    level 1 on and Research served (the address list is a Research read).

    F119 (open list L3-08): a variation's run carries its BASE version's settings (its run row names the base's
    version, and every address a ``set`` takes is the base's), said as the base's, with what this run applied over
    them in ``variation.applied``."""
    from ._toolsets import level1_on, research_served

    if not level1_on() or not research_served():
        return []
    from ._settings_view import settings_block
    from .strategy_get import study_ref

    subject = study_ref(detail.get("strategy_id"), detail.get("sequence_number"))
    if subject is None:
        return []
    if not (varied or detail.get("variation")):
        return [lambda: settings_block(client, subject)]
    version = detail.get("sequence_number")

    def base_settings():
        block = settings_block(client, subject)
        if block is not None:
            block = {
                **block,
                "of": f"v{version}, this variation's base; the values this run applied over them are in "
                "variation.applied",
            }
        return block

    return [base_settings]


def _attach_level1_run_facts(extra: dict[str, Any], record: Any, tried: Any) -> None:
    """The run's conditions and coverage and the tried sentence, as summarize serves them; a read that failed is
    named in ``level1_not_read``, never guessed."""
    from ._backtest_view import conditions_block

    conditions = conditions_block(record)
    if conditions is not None:
        extra["conditions"] = conditions
    else:
        extra["level1_not_read"] = ["conditions"]
    if tried is not None:
        extra["tried"] = tried


def _view_variation(submission: Any, varied: dict[str, Any]) -> dict[str, Any]:
    """``{"variation": …}`` for the view's detail when this run is a variation (round 3b item 3, RW-2): the run's
    own variation fields, so its headline and config line name it as that variation, never as the base version.
    Empty for every other run (off, the detail is today's)."""
    variation = submission.get("variation") if isinstance(submission, dict) else None
    if not varied or not isinstance(variation, dict):
        return {}
    ref = variation.get("ref")
    if not isinstance(ref, str) or not ref:
        # An answer that names only its base: the reference is that base with the settings applied.
        base = variation.get("base") if isinstance(variation.get("base"), dict) else {}
        ref = base.get("ref")
    if not isinstance(ref, str) or not ref:
        return {}
    return {"variation": {"ref": ref, "description": variation.get("description")}}


def _answered(extra: dict[str, Any]) -> dict[str, Any]:
    """The run's answer as served: L2-26 (audit A-5) leaves out what restates another key or names an internal hash
    while level 1 is on (:func:`_backtest_view.without_restatements`); off, ``extra`` itself. Read from the module at
    call time, on every exit of the tool."""
    from . import _backtest_steps, _backtest_view

    # agent-surface-quality (lane K2): `next` leads the answer's own keys, and a step it makes leaves `more`.
    return _backtest_steps.answered(_backtest_view.without_restatements(extra))


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    from ._backtest_view import ReadPool

    with ReadPool() as reads:
        return _run(args, ctx, reads)


def _prefetch_finished_reads(reads: Any, client: Any, submission: Any, strategy_id: Any) -> Any:
    """S2 (report M: the tool took 3.2 s around a 1.6 s run): while the run is polled, start the finished run's reads
    of things that do not change while it runs: the version's source by its commit id (the config line) and the
    version's settings (L2-90). The finished run's own reads then make them through the returned client, which
    answers exactly those requests from what was started and sends any other (a different commit, a version the
    run row names otherwise) as before. Only what the finished run would read on this account is started."""
    from ._backtest_view import PrefetchClient
    from ._settings_view import ADDRESSES_PATH, SETTINGS_ROWS_MAX
    from ._toolsets import level1_on, research_served
    from .strategy_get import study_ref

    memo = PrefetchClient(client, reads)
    if not isinstance(submission, dict):
        return memo
    commit_id = submission.get("commit_id")
    if strategy_id and commit_id:
        memo.prefetch_get(f"/v1/strategies/{seg(strategy_id)}/versions/{seg(commit_id)}/source")
    if level1_on() and research_served():
        subject = study_ref(strategy_id, submission.get("sequence_number"))
        if subject is not None:
            memo.prefetch_get(ADDRESSES_PATH, subject=subject, limit=SETTINGS_ROWS_MAX)
    return memo


def _run(args: dict, ctx: ToolContext, reads: Any) -> OutcomeResult:
    strategy_id = args.get("strategy_id")
    # `start_date` stays None when the caller omitted it: the platform's
    # timeframe-aware floor decides (Q-1701). `end_date` still defaults to
    # today because "now" is not a platform fact the API computes.
    start_date = args.get("start_date")
    # A run "on the conditions of" another result copies its period, and "the same, to today" sets its own end:
    # today's default end is then not sent, or the service would refuse the pair (RUN_INPUT_CONFLICT).
    end_date = args.get("end_date") or (None if _copies_period(args) else _default_end_date())

    if not strategy_id:
        raise KeelError(
            "Missing required `strategy_id`.",
            error_code="missing_strategy_id",
            exit_code=2,
            suggestion=f"Pass a strategy_id ({tool_ref('keel_strategy_search')} lists them).",
        )

    # Validate before the divergence guard can reach workspace.push().
    canonical_config: dict[str, float] | None = None
    if args.get("config") is not None:
        try:
            config_input = args["config"]
            if not isinstance(config_input, dict):
                raise TypeError("config must be an object")
            canonical_input = adapt_legacy_initial_capital(config_input)
            canonical_config = BacktestConfig.model_validate(canonical_input).as_overrides()
        except (TypeError, ValueError, ValidationError) as exc:
            # pydantic's str() carries `input_value=…`, the error type and an
            # errors.pydantic.dev URL (Q-2273 L3): name the field and the
            # problem only.
            from keel.errors import readable_validation_errors

            problems = (
                readable_validation_errors(exc.errors())
                if isinstance(exc, ValidationError)
                else f"{exc}."
            )
            raise KeelError(
                f"Invalid backtest config: {problems}",
                error_code="invalid_backtest_config",
                exit_code=2,
                suggestion=(
                    "Use only init_cash, fees, slippage, and leverage; leverage must be "
                    "greater than 0 and at most 100."
                ),
            ) from exc

    # ── Write-through guard (spec 08 R2) ──────────────────────────────
    # Backtests run against SERVER HEAD. If the strategy is checked out
    # locally AND the working copy has unpushed edits, the backtest would
    # silently test the OLD code — the most surprising kind of bug. The
    # DEFAULT is write-through: push the local edits (generated message),
    # pin to the pushed commit, then run. `auto_push=False` is the
    # opt-out (raises `local_ahead` so the agent decides). A true
    # conflict (server moved too) always stops — never force-overwrites.
    #
    #   * If explicit `commit_id` set → user pinned a version, skip check.
    #   * Hosted server → no caller filesystem, guard no-ops (spec 01 R2).
    #   * A dry run writes nothing, so it never pushes: it stops at `local_ahead`.
    run_inputs, varied = _run_inputs(args)
    funding = funding_given("keel_backtest_run", args)
    dry_run = asked_dry_run("keel_backtest_run", args, ctx)
    if dry_run and varied:
        # The variation route has no dry run (contracts.md names POST /v1/backtests alone): sent there, it would run.
        named = " and ".join(f"`{k}`" for k in varied)
        raise KeelError(
            f"A dry run cannot include {named} yet; nothing was sent and nothing was run.",
            error_code="usage_error",
            exit_code=2,
            suggestion=(
                f"The dry run without {named} says what the same run of the saved version would use."
            ),
        )
    divergence_warning: str | None = None
    if not _is_pinned(args) and not args.get("continue_of"):
        from ._sync_guard import write_through_guard

        push_result = write_through_guard(
            args,
            strategy_id=strategy_id,
            action="backtest",
            default_message="Auto-push before backtest",
            check_only=dry_run,
            check_only_suggestion=(
                "Push the checkout first (keel strategy push), or name the saved version with `version`, then "
                "send the dry run again."
            ),
        )
        if push_result is not None and push_result.get("status") == "pushed":
            # `push()` propagates commit_id via a follow-up GET on
            # /versions?limit=1. Pin the backtest to it explicitly so even
            # if HEAD moves between push and POST /v1/backtests we test
            # the version we just committed — not whatever happens to be
            # HEAD.
            pushed_seq = push_result.get("sequence")
            pushed_hash = (push_result.get("source_hash") or "")[:12]
            pushed_commit = push_result.get("commit_id")
            if pushed_commit:
                args["commit_id"] = pushed_commit
            commit_str = f"commit_id={pushed_commit}, " if pushed_commit else ""
            divergence_warning = (
                f"Local was ahead — auto-pushed (sequence={pushed_seq}, "
                f"{commit_str}hash={pushed_hash}). Backtest pinned to the "
                "new commit."
            )

    body: dict[str, Any] = {"strategy_id": strategy_id}
    if end_date:
        body["end_date"] = end_date
    if start_date:
        body["start_date"] = start_date
    if args.get("commit_id"):
        body["commit_id"] = args["commit_id"]
    version_ref = _version_ref(args.get("version"))
    if version_ref is not None:
        # keel-api resolves it (sequence first, experiment commits excluded)
        # and refuses `version` beside `commit_id` — never picked silently.
        body["version"] = version_ref
    if canonical_config is not None:
        body["backtest_config"] = canonical_config

    body.update(run_inputs)
    path = "/v1/backtests"
    if varied:
        # A run of a variation (lane A5): the named version with `set` applied for this run only, and its coins
        # picked as of `pick_day`, on its own route. Today's submit fields ride along; `version`/`commit_id` name
        # the base.
        path = VARIATIONS_PATH
        body = _variation_body(body, varied)
    if dry_run:
        body["dry_run"] = True

    client = ctx.get_client()
    try:
        # One Idempotency-Key per call (L2-27, Q-6799): `POST /v1/backtests` answers a resend under it with the run
        # it made, so an uncoded failure is resent once and a run is never made or charged twice. The variation
        # route takes no key yet, so a failure there is never resent.
        from ._idempotent import post_keyed

        submission = post_keyed(
            client,
            path,
            json=body,
            kind="backtest",
            resend=path != VARIATIONS_PATH,
            **funding,
        )
    except EntitlementError as e:
        # Quota wall (spec 03 R1): plan-limit 403s become the shared
        # handoff envelope — exact numbers from the API, the caller's own
        # limit and reset, no plan destination (D-12). Scope-shaped 403s
        # re-raise unchanged (re-auth is agent-recoverable).
        from ._handoff import maybe_quota_handoff

        handoff = maybe_quota_handoff(
            e,
            blocked_action="backtest_run",
            retry_call={"tool": "keel_backtest_run", "args": _retry_args(args)},
        )
        if handoff is not None:
            raise handoff from e
        raise
    except KeelError as e:
        # An inverted window (Q-1741) is the one refusal whose fix is
        # mechanical: the server names both dates, so the next action IS the
        # same call with them swapped. Every other refusal re-raises as sent.
        detail = e.detail or {}
        if detail.get("code") == "WINDOW_INVERTED":
            e.recovery_tool = "keel_backtest_run"
            e.recovery_tool_args = {
                "strategy_id": strategy_id,
                **({"commit_id": args["commit_id"]} if args.get("commit_id") else {}),
                **({"version": args["version"]} if version_ref is not None else {}),
                "start_date": detail.get("requested_end") or end_date,
                "end_date": detail.get("requested_start") or start_date,
            }
            e.suggestion = (
                "start_date must be before end_date. The dates look swapped — "
                "re-run with them the other way round."
            )
        elif detail.get("code") == "BACKTEST_TOO_LARGE":
            # Q-3316: of the three fits the server names (fewer symbols, a
            # coarser clock, a shorter window), only the window is a change to
            # THIS call — the other two edit the strategy. So the mechanical
            # next action is the same run over the longest window that fits,
            # taken verbatim from the server's remedy; with no such window the
            # refusal re-raises with no tool named.
            remedy = detail.get("remedy") if isinstance(detail.get("remedy"), dict) else {}
            fit_start = remedy.get("max_window_start_date")
            fit_end = remedy.get("max_window_end_date")
            if isinstance(fit_start, str) and isinstance(fit_end, str):
                e.recovery_tool = "keel_backtest_run"
                e.recovery_tool_args = {
                    "strategy_id": strategy_id,
                    **({"commit_id": args["commit_id"]} if args.get("commit_id") else {}),
                    **({"version": args["version"]} if version_ref is not None else {}),
                    "start_date": fit_start,
                    "end_date": fit_end,
                }
        elif detail.get("code") == "VERSION_NOT_FOUND":
            # SDK-envelope fields (spec 03 §2.1), never keel-api body fields:
            # what a ref may be, and the one call that lists the real ones.
            e.recovery_tool = "keel_strategy_history"
            e.recovery_tool_args = {"strategy_id": strategy_id}
            e.suggestion = (
                f"a sequence number{_sequence_range(client, strategy_id)}, a tag, HEAD, "
                "or a commit id of this strategy"
            )
        elif detail.get("code") == "VERSION_AND_COMMIT_ID":
            e.suggestion = "One of `version` or `commit_id`, not both."
        elif detail.get("code") in (
            "RUN_INPUT_USE_VARIATIONS",
            "PICK_DAY_TOO_EARLY",
            "VARIATION_RUN_UNCHANGED",
            "VARIATION_RUN_COINS_MISSING",
        ) and isinstance(detail.get("by"), dict):
            # The run is a variation: the next call is the same tool with `set` / `pick_day`, filled in by
            # keel-api (handoffs/R3-A.md §1). The groups that work stay a second way for a pick day. A pick day
            # before the rule's earliest names the same call at that day (handoffs/R3b-E.md, RW-38). L2-29 (T9):
            # a variation that changes nothing names the run of the version itself, and one whose coins drop a coin
            # a step names its fix (lane B1's L2-12 and L2-14, handoffs/RL2-B1.md §4).
            e.recovery_tool = detail["by"].get("tool") or "keel_backtest_run"
            e.recovery_tool_args = dict(detail["by"].get("input") or {})
        elif varied and isinstance(e, NotFoundError) and not detail.get("code"):
            # An uncoded 404 on the variation route is a service without it (an older keel-api).
            raise KeelError(
                "This Keel service cannot run a variation yet (`set`, `pick_day`); nothing was run.",
                error_code="usage_error",
                exit_code=2,
                suggestion="Re-call keel_backtest_run without `set` and `pick_day`.",
            ) from e
        raise

    if dry_run:
        return OutcomeResult(
            extra=dry_run_answer(
                "keel_backtest_run", submission, _retry_args(args), unit="backtest_runs"
            )
        )

    # The echo (lane D1's rule): every run input sent must be one the service says it applied.
    if run_inputs:
        require_applied("keel_backtest_run", run_inputs, submission.get("applied"))
    if varied:
        require_applied("keel_backtest_run", varied, _variation_echo(submission, varied))

    backtest_id = submission.get("id") or submission.get("backtest_id")
    # The window the platform moved, if it did (Q-1842) — relayed, never inferred.
    adjusted = window_adjusted(submission)
    if not backtest_id:
        raise KeelError(
            "API did not return a backtest id.",
            error_code="invalid_response",
            suggestion=f"{tool_ref('keel_connection_check')} checks the connection to Keel.",
        )

    hero_url = app_url_for("backtest", backtest_id, ctx)
    resource_uri = f"keel://backtest/{backtest_id}/results"
    applied_fields = _applied_fields(submission, conditions=bool(run_inputs), varied=bool(varied))
    # 3C-8 (level 1): a run that repeats a stored result of this version still runs (QD-86); the answer says so.
    applied_fields.update(repeat_fields(submission))
    # D-04 (Q-2439): an identical re-run answered from the stored run says so, for every account.
    applied_fields.update(reused_fields(submission))
    applied_fields.update(order_fields(submission, client))
    # 3C-27: a readiness read that fails says so, and that the run is complete, rather than dropping the fields.
    # S2: read beside the wait (it needs nothing the run says), taken where it was always used.
    ownership_read = (
        reads.start(run_readiness_fields, ctx, strategy_id)
        if not args.get("skip_readiness", False)
        else None
    )

    # Quota visibility (spec 04 R5 + mcp-conversion M1.1/M1.2). Two keys
    # ride the submit response:
    #
    #   `remaining` — the pre-existing sub-20% counters. Unchanged.
    #   `quota`     — one block per consumed unit that has left the `ok`
    #                 tier (50/75/90%/exhausted), projected to its unit,
    #                 limit, used, remaining and reset instant (D-12: the
    #                 server's `plan`/`higher_plans` never pass through).
    #
    # The API carries numbers and never copy (D-10); the SDK renders the
    # one factual sentence from them (`quota_notice`). Before this, the
    # only signal was a bare `{"backtest_runs": 4}` with no denominator
    # and no reset — an agent could not answer "how many are left?" until
    # it had almost none.
    remaining_quota = submission.get("remaining") if isinstance(submission, dict) else None
    quota_blocks = submission.get("quota") if isinstance(submission, dict) else None
    quota_fields = _quota_envelope_fields(quota_blocks)
    # The paper/live timeframe heads-up (doc 07 §5, founder Q4): keel-api
    # sends `serving_floor` only when this strategy's clock is faster than
    # the caller's paper/live floor. Backtests run at every timeframe.
    floor_line = (
        floor_notice(submission.get("serving_floor")) if isinstance(submission, dict) else None
    )
    if floor_line:
        quota_fields["floor_notice"] = floor_line

    # NOTE(M1.4, spec 01 R5 — MCP Tasks shape): this immediate-return
    # envelope (run_id + status + status_url, polled via
    # keel_backtest_watch / keel_backtest_summarize) is where
    # spec-conformant task metadata would attach once the MCP Tasks
    # extension (io.modelcontextprotocol/tasks, SEP-2663) finalizes in
    # the 2026-07-28 release. Do NOT add draft-spec fields before the
    # final spec lands — recheck against the published extension on
    # 2026-07-28 (open item recorded in
    # projects/fable/agent-first-build/orchestration/progress.md).
    wait = args.get("wait", True)
    if not wait:
        ownership_fields = reads.take(ownership_read) if ownership_read is not None else {}
        info = "Submitted; not waiting (wait=false). Poll status_url or use keel_backtest_summarize when done."
        if divergence_warning:
            info = f"{divergence_warning} {info}"
        extra = {
            "status_url": hero_url,
            "status": (submission.get("status") or "queued").lower(),
            "strategy_id": strategy_id,
            "info": info,
        }
        if divergence_warning:
            # A local-only fact (the write-through pushed first): absent, not
            # null, when nothing was pushed — the listed schema omits it.
            extra["auto_pushed_commit_id"] = args.get("commit_id")
        extra.update(ownership_fields)
        extra.update(applied_fields)
        if remaining_quota:
            extra["remaining"] = remaining_quota
        extra.update(quota_fields)
        # Q-8999 item 1: a sweep is mostly unwaited submits, so the study line rides this answer too.
        study_line = _served_sweep_note(client, submission, backtest_id, strategy_id)
        if study_line:
            extra["sweep_note"] = study_line
        # A queued run still renders: one line that names the strategy,
        # the window and the fact that it was not finished when checked.
        _attach_view(
            extra,
            {
                "id": backtest_id,
                "status": extra["status"],
                "strategy_id": strategy_id,
                "strategy_name": submission.get("strategy_name"),
                "sequence_number": submission.get("sequence_number"),
                "start_date": submission.get("start_date") or start_date,
                "end_date": submission.get("end_date") or end_date,
                # The overrides keel-api stored (the cost model, Q-2270);
                # the ones sent when an older keel-api echoes none.
                "backtest_config": (
                    submission.get("backtest_config")
                    if isinstance(submission.get("backtest_config"), dict)
                    else body.get("backtest_config")
                ),
                **_view_variation(submission, varied),
            },
            size=_view_size(args),
            hero_url=hero_url,
            ctx=ctx,
            adjusted=adjusted,
        )
        return OutcomeResult(
            run_id=backtest_id,
            hero_url=hero_url,
            share_url=None,
            resource_uri=resource_uri,
            extra=_answered(extra),
        )

    budget_s = run_wait_s(ctx)
    finished_client = _prefetch_finished_reads(reads, client, submission, strategy_id)
    final = _poll_until_terminal(client, backtest_id, budget_s=budget_s, progress=ctx.is_tty)
    ownership_fields = reads.take(ownership_read) if ownership_read is not None else {}
    final_status = (final.get("status") or "").lower()
    # The run's verdict, onto the request outcome slot ONLY (Q-1617 / Q-2293):
    # the audit row and mcp_tool_call_total then show a failed run as a
    # failure. Nothing reaches the agent -- the envelope below is unchanged,
    # and mcp-server keeps MCP `isError` off for a success envelope. Outside
    # a hosted request there is no slot and this is a no-op.
    if final_status in _RUN_FAILED_STATUSES:
        record_outcome(is_error=True)
    # The detail the view reads: whatever the poll returned, plus the
    # window this call asked for (a snapshot mid-flight may carry
    # neither date, and the receipt's window is not a guess — it is the
    # range this run was submitted over).
    view_detail: dict[str, Any] = {
        **final,
        "id": backtest_id,
        "strategy_id": strategy_id,
        # The RESOLVED window the platform ran, not the request (Q-1701):
        # an omitted start is filled by the coverage floor, and a fine clock
        # is clamped to its grid era. `None` is honest when neither is known.
        "start_date": final.get("start_date") or start_date,
        "end_date": final.get("end_date") or end_date,
        **_view_variation(submission, varied),
    }
    size = _view_size(args)

    extra: dict[str, Any] = {
        "status_url": hero_url,
        "status": final_status or "unknown",
        "strategy_id": strategy_id,
    }
    extra.update(ownership_fields)
    extra.update(applied_fields)
    if remaining_quota:
        extra["remaining"] = remaining_quota
    extra.update(quota_fields)
    if divergence_warning:
        extra["sync_note"] = divergence_warning
        extra["auto_pushed_commit_id"] = args.get("commit_id")

    if final_status not in _TERMINAL_STATUSES:
        # Timed out — return cleanly with status_url so the agent can
        # come back later. Do NOT raise: the run is still progressing.
        extra["info"] = (
            f"Backtest still running after {int(budget_s)}s. "
            "Poll status_url or call `keel_backtest_summarize` once complete."
        )
        study_line = _served_sweep_note(client, submission, backtest_id, strategy_id, final)
        if study_line:
            extra["sweep_note"] = study_line
        # No curve on a run that has not finished: there is nothing to
        # draw, and the fetch would cost a round trip per timeout.
        _attach_view(extra, view_detail, size=size, hero_url=hero_url, ctx=ctx, adjusted=adjusted)
        return OutcomeResult(
            run_id=backtest_id,
            hero_url=hero_url,
            share_url=None,
            resource_uri=resource_uri,
            extra=_answered(extra),
        )

    if final_status not in _SUCCESS_STATUSES:
        # Terminal but not successful — failed or cancelled. Surface the
        # error message but return rather than raising so the agent sees
        # the structured envelope.
        extra["error_message"] = final.get("error_message")
        extra["info"] = (
            TIMEOUT_INFO
            if final_status == "timeout"
            else f"Backtest terminated with status={final_status}."
        )
        _attach_view(extra, view_detail, size=size, hero_url=hero_url, ctx=ctx, adjusted=adjusted)
        return OutcomeResult(
            run_id=backtest_id,
            hero_url=hero_url,
            share_url=None,
            resource_uri=resource_uri,
            extra=_answered(extra),
        )

    # Success — populate summary_metrics + tearsheet URL.
    extra["tearsheet_url"] = hero_url
    # Q-8761 part 1: the fifth run of one strategy in 30 minutes is what one study runs; keel-api counts, this says.
    study_line = _served_sweep_note(client, submission, backtest_id, strategy_id, final)
    if study_line:
        extra["sweep_note"] = study_line
    # The full worker metrics dict, verbatim (the docstring's promised
    # escape hatch): the canonical list above is ordering/labeling only,
    # so new stored keys are never silently dropped from the envelope.
    if final.get("metrics"):
        from ._backtest_view import fee_share_block, unrepeated_metrics, without_store_path

        # Level 1 (round 3b item 34, L2-26): no server store path or build id in the answer; and (L1-05, Q-10362) no
        # member `summary_metrics` already says, so a stored metric is sent once.
        extra["metrics_raw"] = unrepeated_metrics(
            without_store_path(final["metrics"]), _extract_summary_metrics(final["metrics"])
        )
        # L2-25: what the fee share is a share of, beside the stored fields (level 1 only).
        fee_share = fee_share_block(final["metrics"])
        if fee_share is not None:
            extra["fee_share"] = fee_share
        # Round L2, L2-24 (T5): which way the stored carry figure went, in words (level 1 only).
        from ._backtest_view import funding_words

        carry_words = funding_words(final["metrics"])
        if carry_words is not None:
            extra["funding_words"] = carry_words
        # What the run has to SAY beside its numbers (Q-1716): the
        # non-result label and the per-asset hygiene notes. The card
        # reads `env.notes` on every backtest-shaped result, and only
        # `keel_backtest_summarize` was attaching it.
        notes = notes_block(final["metrics"])
        if notes:
            extra["notes"] = notes
    if final.get("completed_at"):
        extra["completed_at"] = final["completed_at"]
    if final.get("execution_time") is not None:
        extra["execution_time_s"] = final["execution_time"]

    # The full-profile `deploy:` line (spec 02 §2.4 — the nudge is retired;
    # every profile carries the `good_result:` fact line instead).
    from ._nudge import deploy_line

    deploy = deploy_line(final, strategy_id=strategy_id, ctx=ctx)
    if deploy:
        extra["deploy"] = deploy

    # The card's chart AND the BTC hold reference, fetched ONCE on
    # completion from one `/curve` read and carried at the top level
    # (§2.1) — the run that just finished is the one a user most wants to
    # see drawn, and asking them to call `summarize` for the picture is the
    # extra turn this build removes.
    #
    # The three reads a finished run needs — `/curve` (+ reference), the
    # commit's source (the config line) and the recent-runs listing (the
    # compare hint) — are independent, so they run at once (Q-1870): in
    # sequence they sat between the worker finishing and the result.
    from ._backtest_view import run_config

    reference = None
    prefetched: dict[str, Any] = {}
    line = None
    # agent-surface-quality (lane K2, spec 01 §4 K): with level 1 on the listing read answers the account's newest
    # runs (`recent`), from which the finished run's next step is worded below; the settings read is made through a
    # pass-through tap that keeps the plan's study types from the answer it is given. No request is added.
    from . import _backtest_steps as steps

    recent = None
    plan_tap = steps.PlanTap(finished_client)
    if is_success(view_detail):
        finished_reads = [
            lambda: fetch_curve_and_reference(client, backtest_id),
            # The source and the settings were started during the wait (S2): `finished_client` answers them.
            lambda: run_config(finished_client, view_detail),
            # The one conditional `next` line (spec 02 §2.4 #1(a)): the
            # compare hint when this run joins a set from the last hour.
            lambda: steps.run_listing_read(client, view_detail, strategy_id),
        ]
        level1_reads = _level1_run_reads(client, backtest_id, view_detail)
        settings_reads = _settings_reads(plan_tap, view_detail, varied)
        # On the call's one pool (S2), taken in order, so the first failure in that order is the one raised.
        started = [reads.start(read) for read in [*finished_reads, *level1_reads, *settings_reads]]
        (curve, reference), prefetched["config"], (line, recent), *level1_answers = [
            reads.take(read) for read in started
        ]
        settings = level1_answers.pop() if settings_reads else None
        if curve:
            extra["curve"] = curve
        if level1_reads:
            _attach_level1_run_facts(extra, *level1_answers)
        if settings is not None:
            extra["settings"] = settings

    _attach_view(
        extra,
        view_detail,
        size=size,
        hero_url=hero_url,
        ctx=ctx,
        adjusted=adjusted,
        reference=reference,
        prefetched=prefetched,
    )
    # Q-9169 (L3-33): a run that trades builder-dex markets says their fee is per market.
    from ._backtest_view import note_builder_dex_fees

    note_builder_dex_fees(extra)

    # agent-surface-quality (lane K2): level 1 on, the finished run's next step by what this result is
    # (`_backtest_steps.run_next`): the dollar line of a run fees destroyed, the compare call for runs of one
    # strategy or of several (with `set` and the settings map after a row of one-off strategies), a first backtest's
    # Check, later half and paper start, or the paper start of a run that meets the bar. Off, `line` is today's
    # compare hint and nothing else.
    if line is None and is_success(view_detail):
        line = steps.finished_run_next(
            extra,
            recent=recent,
            # The stored figures by their era's names (`era_metrics`): the fee and holding figures the dollar line
            # reads are not among this tool's `summary_metrics`.
            metrics=era_metrics(final["metrics"]) if final.get("metrics") else None,
            backtest_id=backtest_id,
            strategy_id=strategy_id,
            sequence=view_detail.get("sequence_number"),
            floor=floor_line,
            templates_included=plan_tap.included,
            varied=varied or view_detail.get("variation"),
            # Review C M4: the id of the version this run measured, which a paper start names.
            commit_id=view_detail.get("commit_id"),
        )
    # When the compare hint fires, the headroom data rides too (spec 03
    # §2.3, R-7): the 201's ladder when the server sent one, else ONE
    # advisory entitlements read.
    if line:
        extra["next"] = line
        if "keel_backtest_compare(" in line and "quota" not in extra:
            extra.update(_quota_envelope_fields(_headroom_blocks(client)))
    # L2-21 (A-9; level 1): a finished run's P&L by source (the funding split), its volatility, the measure behind
    # each number and its periods are one summarize away (3D-32, a1 w16-01). That read only adds, so it is offered in
    # `more`: 3D-32 named it as the next call, and Opus follows a next call (audit F-1; a grid of 24 runs would read
    # 24 summaries). A next call another rule set (3D-16's pick day) stays. Off: today's answer.
    # L2-23 (T16): the tried count and the cost block hold a question a Check answers; its plan call rides `more` too.
    if is_success(view_detail):
        from ._backtest_view import SUMMARIZE_ADDS, add_more, check_more, more_entry

        add_more(
            extra,
            more_entry("keel_backtest_summarize", {"backtest_id": backtest_id}, SUMMARIZE_ADDS),
            check_more(
                strategy_id,
                view_detail.get("sequence_number"),
                tried=extra.get("tried"),
                # F119: the served variation (its `applied`), else the inputs that made it.
                varied=(
                    submission.get("variation")
                    if isinstance(submission, dict)
                    and isinstance(submission.get("variation"), dict)
                    else None
                )
                or varied
                or view_detail.get("variation"),
            ),
        )

    return OutcomeResult(
        run_id=backtest_id,
        hero_url=hero_url,
        share_url=None,
        summary_metrics=_extract_summary_metrics(final.get("metrics")),
        resource_uri=resource_uri,
        extra=_answered(extra),
    )


#: spec 07 §5 (D13), the approved `start_date` text. The default window is
#: keel-api's (`utils/backtest_window.default_window_days`, spec 06); the
#: short-window history is the worker's minimum weights span (spec 07 §3).
#: The listed copy differs by one phrase: "trades" is a listed-banned token
#: (tests/test_policy_scan.py FORBIDDEN_TEXT_RE).
START_DATE_TEXT = (
    "Inclusive start date, YYYY-MM-DD. Optional; when omitted the run uses the default "
    "window for the strategy's timeframe (5min 60 days, 15min 90 days, coarser 5,000 "
    "bars, capped at available data). Any window works, including the last day or "
    "week: a short window's indicators are computed over enough earlier history "
    "automatically, so the strategy trades from the first bar."
)
LISTED_START_DATE_TEXT = START_DATE_TEXT.replace(
    "the strategy trades from the first bar", "the strategy can hold positions from the first bar"
)

#: spec 07 §5 (D13): the two warm-up lines of the tool description. Facts
#: about warm-up only (05 R-L4, Q-2012 / Q-2029): the text used to end
#: "re-run with an earlier `start_date`" — a further spend and a date the
#: user never named.
WARMUP_TEXT = (
    "Warm-up: indicators need history before they produce signals. Short windows get it "
    "automatically, but a strategy with long lookbacks, or a window near the start of "
    "our data, can still spend part of the window warming up. In `exposure`, a first "
    "position late in the window, or few bars held, may be warm-up (or the strategy "
    "choosing to stay flat). `notes` flags a window that was all warm-up."
)

#: The tool's input schema — the shared one; the listed profile serves
#: `LISTED_INPUT_SCHEMA` (R-8: one helper, `_base.listed_schema`).
INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["strategy_id"],
    "properties": {
        "strategy_id": {
            "type": "string",
            "description": "The strategy to backtest: a `str_...` id, as `keel_strategy_search` returns.",
            "x-cli-positional": True,
        },
        "start_date": {
            "type": "string",
            "format": "date",
            "description": START_DATE_TEXT,
        },
        "end_date": {
            "type": "string",
            "format": "date",
            "description": (
                "End date, YYYY-MM-DD, exclusive: the run covers bars "
                "before it. Optional; defaults to today's UTC date — "
                "through the last complete UTC day. The default moves "
                "at 00:00 UTC, so runs share one window when each "
                "carries the same end_date."
            ),
        },
        "commit_id": {
            "type": "string",
            "description": (
                "Pin to a specific commit; defaults to strategy HEAD. One of `version` "
                "or `commit_id`: a call carrying both is refused. Historical commits are "
                "listed by `keel_strategy_history`."
            ),
        },
        # Spec 03 §2.1 / spec 01 §2.5's wording. keel-api resolves the ref
        # (sequence number first, experiment commits excluded) and refuses it
        # beside `commit_id`; the SDK sends an integer as its decimal string.
        # The listed schema omits `commit_id` (Q-2080): one selector there.
        "version": {
            "type": ["integer", "string"],
            "minLength": 1,
            "maxLength": 200,
            "description": (
                "Pins the version that runs: a sequence number, tag or commit id. "
                "Omitted: server HEAD. One of `version` or `commit_id`, never both."
            ),
        },
        "config": _sdk_backtest_config_schema(),
        "wait": {
            "type": "boolean",
            "default": True,
            "description": (
                "Block polling for completion — up to ~90s from "
                "non-interactive surfaces (MCP tools, --format json), "
                "up to ~300s in an interactive terminal (with a "
                "progress line; Ctrl-C to stop waiting). On timeout "
                "the result still returns, with `status_url` set for "
                "checking the run later."
            ),
        },
        "auto_push": {
            "type": "boolean",
            "default": True,
            "description": (
                "Write-through default (true): if the local workspace "
                "has unpushed edits, push them first and backtest the "
                "resulting commit. Set false to opt out — an unpushed "
                "local copy then raises `local_ahead` instead of "
                "silently testing old server code. Conflicts (server "
                "moved too) always stop regardless."
            ),
        },
        "push_message": {
            "type": "string",
            "description": (
                "Commit message to use when the write-through guard "
                "pushes before the backtest. Defaults to 'Auto-push "
                "before backtest'."
            ),
        },
        "skip_readiness": {
            "type": "boolean",
            "default": False,
            "description": (
                "Leave the strategy's readiness fields (next step, missing evidence) out "
                "of the result."
            ),
        },
        "present": present_param_schema(PRESENT_DEFAULT),
        # Level 1 (tool spec T8, handoffs/B-5.md §3): published and sent only while the service lists the
        # capability; the answer's `applied` is checked against what was sent. No word here is a listed-banned
        # token: these descriptions are also the hosted connector's.
        "conditions_of": {
            "type": "string",
            "minLength": 1,
            "maxLength": 400,
            "description": (
                "A completed backtest (btr_…) whose conditions this run copies: its period with its warm-up rule, "
                "its pick day, its costs (fees, slippage, carry, delay) and its cash, each group as `groups` says. "
                "The answer's `applied` says, group by group, what was copied, already the same, or defaulted. "
                "Beside `set` or `pick_day` the variation runs on its period, costs and cash; its pick day "
                "stays the variation's."
            ),
            "x-level1": RUN_CONDITIONS_CAPABILITY,
        },
        "groups": {
            "type": "array",
            "items": {"type": "string", "enum": list(CONDITION_GROUPS)},
            "minItems": 1,
            "uniqueItems": True,
            "description": (
                "With `conditions_of`: which groups to copy. Omitted: all four. A field this call also sets "
                "(`start_date` with `period`, a cost in `config` with `frictions`) is refused, never picked."
            ),
            "x-level1": RUN_CONDITIONS_CAPABILITY,
        },
        "with_coins": {
            "type": "boolean",
            "description": (
                "With `conditions_of`: that result's coin list becomes this run's coins, a variation of this "
                "strategy. A service that cannot run it yet refuses with what it resolved."
            ),
            "x-level1": RUN_CONDITIONS_CAPABILITY,
        },
        "continue_of": {
            "type": "string",
            "minLength": 1,
            "maxLength": 400,
            "description": (
                "A completed backtest of this strategy (btr_…): the same run, to today. It copies every "
                "condition, runs that run's version unless `version` names another, and keeps its first "
                "position bar where the data allows; the answer says when it cannot."
            ),
            "x-level1": RUN_CONDITIONS_CAPABILITY,
        },
        # Level 1 (tool spec T9, T10, handoffs/A5.md): a run of a variation, on lane A5's route.
        "set": {
            "type": "object",
            "description": (
                "Settings for this run only, as {address: value} (`step[2].period`, `universe.top_n`, "
                "`execution.rebalance`): the version that runs (`version`, else HEAD) with these applied, and "
                "no version saved. Each address with its current value is in `settings` on a finished run's "
                "answer and on `keel_strategy_get`. The result is labelled as that version with those values."
            ),
            "x-level1": VARIATIONS_CAPABILITY,
        },
        "pick_day": {
            "type": "string",
            "description": (
                "Pick the coin rule's coins as of this day (YYYY-MM-DD, as of 00:00 UTC) for this run only. "
                "A day earlier than the first the rule allows runs as of that first day, and the answer says so."
            ),
            "x-level1": VARIATIONS_CAPABILITY,
        },
        "dry_run": DRY_RUN_INPUT,
        "funding": FUNDING_INPUT,
    },
}

#: No write-through on the file-free hosted server, and no margin cap or
#: deprecated capital alias on the listed schema (spec 01 §2.5, spec 03 §2.8).
#: The listed profile carries the two warm-up lines and the window approach
#: sentence (Q-2422) on `start_date` rather than in the tool description: the
#: listed descriptions are at their ratified 13,000-character total
#: (assemble.LISTED_TOTAL_CEILING_CHARS), and parameter copy is outside it.
#: Same words, one place over.
LISTED_INPUT_SCHEMA: dict[str, Any] = listed_schema(
    "keel_backtest_run",
    INPUT_SCHEMA,
    descriptions={
        "start_date": f"{LISTED_START_DATE_TEXT} {WINDOW_APPROACH_TEXT} {WARMUP_TEXT}",
        # One selector on the listed schema (`commit_id` is omitted there).
        "version": (
            "Pins the version that runs: a sequence number, tag or commit id. Omitted: server HEAD."
        ),
        # The default-fee clause by the listed name (Q-10985, lane FIXCI3).
        "config": LISTED_CONFIG_DESCRIPTION,
        # No terminal on the hosted server: no progress line, no Ctrl-C.
        "wait": (
            "Block polling for completion, up to ~90s. On timeout the result still "
            "returns, with `status_url` set for checking the run later."
        ),
    },
)


#: Level 1, every host (agent-surface-quality spec 01 §3, lane K2; ASQ-7, ASQ-10, ASQ-18): what the tool does, in
#: the person's words, with the tools it is not for in the first line (Q-1798: a host shows one line a tool), then
#: when to use it, then the facts earlier rounds proved, every name the reviewed copy named kept. One text for the
#: hosted connector's new definitions and for the CLI and local server with level 1 on.
#: Sources: the backtest-and-analyze skill ("what a strategy would have done … to run or test it, or to try it on
#: a period or coins it has not seen"; "one run → summarize; several → compare once"), the strategy-fork-and-iterate
#: skill and the research_recipes topic ("values tried without a new version": `set`; many values are the map).
_LISTED_LEVEL1_BACKTEST_RUN = (
    "Tests how a saved strategy would have done, by one backtest on Hyperliquid history; not for reading a "
    "finished run (`keel_backtest_summarize`) or waiting on a running one (`keel_backtest_watch`). Use this "
    "when the person wants to test a strategy, a new version, another period, or one setting changed (`set` "
    "applies settings to that run alone, with no new strategy or version). Runs side by side are "
    "`keel_backtest_compare`; a range of settings, or a test against costs and chance, is a study "
    "(`keel_research_plan`). Runs the newest version unless `version` pins one, over the default window for "
    "the strategy's timeframe to today UTC (`end_date` exclusive), at about 4.5 bps fees and 4.5 bps slippage "
    "a fill; the result names the window, any start move, the costs and the pipeline that ran. Returns "
    "`run_id`; with `wait=true` also `summary_metrics` and a tearsheet link, or `status_url` on a timeout. "
    "Uses one backtest (`keel_plan_usage`), none if an identical re-run returns the stored run."
)

BACKTEST_RUN = register(
    OutcomeTool(
        name="keel_backtest_run",
        listed_level1_description=_LISTED_LEVEL1_BACKTEST_RUN,
        # The CLI and the local server, level 1 on: the same text, then the facts that are theirs alone (what a
        # `version` may be there, the window approach and warm-up lines the hosted schema carries on `start_date`,
        # and the write-through of a checkout's unpushed edits), each as the level 1 off text words it.
        level1_description=(
            _LISTED_LEVEL1_BACKTEST_RUN
            + " `version` is a sequence number, tag or commit id. "
            + WINDOW_APPROACH_TEXT
            + "\n\n"
            + WARMUP_TEXT
            + "\n\n"
            "Write-through on the local server and the CLI (server HEAD is the source of "
            "truth): a checkout's unpushed edits are pushed first (a generated message, or "
            "`push_message`) and the run pins to that commit, so the code tested is the "
            "code held; `auto_push=false` opts out and raises `local_ahead`; a true "
            "conflict (local edited and server moved) stops with recovery options and "
            "nothing is overwritten."
        ),
        required_action="backtest.create",
        rate_tier="backtest",
        cli_path=("backtest", "run"),
        toolset="backtest",
        # grounded-in: system/backtest_costs.md:9-18 ("Backtest cost defaults"
        # — 4.5 bps taker + 4.5 bps slippage, ~9 bps per order);
        # the platform's own window floor (Q-1701: no constant here);
        # context-architecture-design §1.1(1) (apply platform defaults
        # without asking unless the user asks or you have a stated reason).
        description=(
            "Submit a NEW backtest run of a saved strategy's newest version unless "
            "`version` pins one — a finished run's result is `keel_backtest_summarize`, "
            "a running one's wait `keel_backtest_watch`. `version` is a sequence number, "
            "tag or commit id. "
            "Defaults: the window is the platform's default for the strategy's "
            "timeframe (see `start_date`), to today UTC "
            "(`end_date` exclusive) — and a realistic cost model (starting capital, ~4.5 "
            "bps fees + ~4.5 bps slippage); the result names the window, any start move, "
            "and the declarations and pipeline that ran. " + WINDOW_APPROACH_TEXT + " "
            "Returns `run_id`; with "
            "`wait=true` (the default) also "
            "`summary_metrics` and the tearsheet link, or `status_url` on a polling "
            "timeout. " + BACKTEST_ALLOWANCE_CLAUSE + " None is used if an identical re-run "
            "returns the stored run.\n"
            "\n" + WARMUP_TEXT + "\n"
            "\n"
            "Write-through on the local server and the CLI (server HEAD is the source of "
            "truth): a checkout's unpushed edits are pushed first (a generated message, or "
            "`push_message`) and the run pins to that commit, so the code tested is the "
            "code held; `auto_push=false` opts out and raises `local_ahead`; a true "
            "conflict (local edited and server moved) stops with recovery options and "
            "nothing is overwritten."
        ),
        # Listed-profile copy (agent-surface-cleanup spec 01 §2.5, R-4): the same
        # text minus one surface fact — the hosted server is file-free, so the write-through paragraph (a
        # full-profile fact) is not a fact about the tool that reader holds.
        listed_description=(
            "Submit a NEW backtest run of a saved strategy's newest version unless "
            "`version` pins one — a finished run's result is `keel_backtest_summarize`, "
            "a running one's wait `keel_backtest_watch`. "
            "Defaults: the window is the platform's default for the strategy's "
            "timeframe, to today UTC "
            "(`end_date` exclusive) — and a realistic cost model (starting capital, ~4.5 "
            "bps fees + ~4.5 bps slippage); the result names the window, any start move, "
            "and the declarations and pipeline that ran. Returns `run_id`; with "
            "`wait=true` (the default) also "
            "`summary_metrics` and the tearsheet link, or `status_url` on a polling "
            "timeout. " + BACKTEST_ALLOWANCE_CLAUSE
        ),
        input_schema=INPUT_SCHEMA,
        listed_input_schema=LISTED_INPUT_SCHEMA,
        annotations={
            "title": "Run Backtest",
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
            "openWorldHint": False,
        },
        handler=_handler,
    )
)
