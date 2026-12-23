"""`keel_backtest_summarize` — summarize a completed backtest.

Per spec §4 #8 (line 282): read-only summary of a terminal-state
backtest. Returns Sharpe/DD/turnover/funding-attribution + share URL
with deep-link to the equity-curve view.

Consolidates legacy `backtest_results`, `backtest_status` (terminal
state), and parts of `backtest_list`.
"""

from __future__ import annotations

import re
from typing import Any

from keel.api_path import seg
from keel.errors import KeelError, NotFoundError

from . import register
from ._backtest_view import PERIOD_GRAINS, notes_block
from ._base import OutcomeResult, OutcomeTool, ToolContext, listed_schema
from ._surface_hints import tool_ref
from .open_in_app import app_url_for


# Canonical metric keys we surface from the freeform `metrics` blob.
_CANONICAL_METRIC_KEYS = (
    "sharpe",
    "sharpe_ratio",
    "total_return_pct",
    "total_return",
    "max_drawdown_pct",
    "max_drawdown",
    "win_rate_pct",
    "win_rate",
    # Trade-metrics spec 01 §3, §4.2: the positions view beside the trade
    # view. `summary_metrics` reads the stored block through the era read
    # model (`era_metrics`), so an Era B run's position count arrives HERE,
    # as `positions`, never under `total_trades`. `rebalance_legs` stays
    # readable for Era B runs (it is `resizes` under its old name).
    "positions",
    "position_win_rate",
    "position_profit_factor",
    # The two halves of total_trades (R-009): closed_trades == 0 is why a
    # run with trades has no win rate.
    "closed_trades",
    "open_trades",
    # The positions split by side (R-003): positions_long + positions_short
    # == positions; flips; each side's P&L after fees, before funding.
    "positions_long",
    "positions_short",
    "flips",
    "pnl_long",
    "pnl_short",
    "resizes",
    "avg_holding_duration",
    "turnover",
    "rebalance_legs",
    # Fee drag as a first-class line on every run (Q-0581 / register key
    # no-turnover-cost-feedback): % of capital + % of gross PnL, values
    # copied verbatim from the worker's sealed metrics.
    "total_fees_paid",
    "fees_pct_of_initial",
    "fees_pct_of_gross_profit",
    "fees_pct_of_net_profit",
    "annual_return_pct",
    "annual_return",
    "volatility",
    "calmar",
    "sortino",
    "trades",
    "num_trades",
    "funding_attribution",
    # The worker's own spellings for the ratio/trade keys the tearsheet
    # shows (Q-1505): the card renders these when present.
    "sortino_ratio",
    "calmar_ratio",
    "profit_factor",
    "total_trades",
)

# Points the card chart carries (Q-1505). Small enough to ride inside the
# tool envelope (~240 x 3 numbers), large enough to keep every peak and
# the deepest trough — keel-api's downsample is extreme-preserving.
CURVE_POINTS = 240


def _compact_curve(curve: Any) -> dict | None:
    """``GET /v1/backtests/{id}/curve`` → the envelope's ``curve`` block.

    Columnar triples ``[t, equity, drawdown_pct]`` instead of objects: a
    third the bytes for the same series, and the card reads positions.
    ``None`` when the run stored no curve (the card says so).
    """
    if not isinstance(curve, dict):
        return None
    points = curve.get("points")
    if not isinstance(points, list) or not points:
        return None
    triples = []
    for pt in points:
        if not isinstance(pt, dict):
            continue
        t, eq, dd = pt.get("t"), pt.get("equity"), pt.get("drawdown_pct")
        if not isinstance(t, str) or not isinstance(eq, (int, float)):
            continue
        triples.append([t, eq, dd if isinstance(dd, (int, float)) else 0.0])
    if not triples:
        return None
    return {
        "points": triples,
        "start": curve.get("start"),
        "end": curve.get("end"),
        "source_points": curve.get("source_points"),
    }


#: Moved to `_backtest_view` at Q-1716: `keel_backtest_run` and
#: `keel_backtest_watch` draw the SAME card, which reads `env.notes`,
#: and neither attached the block. One owner, three consumers.
_notes_block = notes_block


def _extract_summary_metrics(metrics: dict | None) -> dict | None:
    if not metrics:
        return None
    from ._backtest_view import era_metrics, signed_drawdown

    # The trade keys by era (spec 01 §4.2): `metrics_raw` stays verbatim
    # (the Q-0415 contract); this block names each count for what it is.
    read = era_metrics(metrics)
    summary = {k: read[k] for k in _CANONICAL_METRIC_KEYS if k in read}
    # One drawdown sign on every model-visible block (Q-1805).
    return signed_drawdown(summary) if summary else None


_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _slice_params(args: dict) -> dict[str, Any] | None:
    """`start` / `end` / `capital` as the `/slice` query, or None when the
    caller asked for none of them (the whole-run summary, unchanged)."""
    params: dict[str, Any] = {}
    for key in ("start", "end"):
        value = args.get(key)
        if value in (None, ""):
            continue
        if not isinstance(value, str) or not _DAY.match(value):
            raise KeelError(
                f"`{key}` must be a date, YYYY-MM-DD (got {value!r}).",
                error_code="invalid_slice_bound",
                exit_code=2,
                suggestion="Pass start/end as YYYY-MM-DD days inside the run's window.",
            )
        params[key] = value
    capital = args.get("capital")
    if capital is not None:
        if isinstance(capital, bool) or not isinstance(capital, (int, float)) or capital <= 0:
            raise KeelError(
                f"`capital` must be a number greater than 0 (got {capital!r}).",
                error_code="invalid_slice_capital",
                exit_code=2,
                suggestion="Pass the starting value to scale the slice to, e.g. 3000.",
            )
        params["capital"] = capital
    return params or None


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    from ._backtest_view import ReadPool

    with ReadPool() as reads:
        return _summarize(args, ctx, reads)


def _summarize(args: dict, ctx: ToolContext, reads: Any) -> OutcomeResult:
    backtest_id = args.get("backtest_id")
    if not backtest_id:
        raise KeelError(
            "Missing required `backtest_id`.",
            error_code="missing_backtest_id",
            exit_code=2,
            suggestion="Pass the backtest_id returned by `keel_backtest_run`.",
        )

    slice_params = _slice_params(args)
    client = ctx.get_client()

    # The `/results` endpoint only works once status == COMPLETED; the
    # backtest-detail GET works at any state. We fetch the detail first
    # so we can surface metrics + period info without a presigned-URL
    # round trip, then attach the presigned `results.json` URL when
    # available.
    try:
        from ._backtest_view import detail_params

        detail = client.get(f"/v1/backtests/{seg(backtest_id)}", **detail_params())
    except NotFoundError:
        raise NotFoundError(
            f"Backtest {backtest_id} not found.",
            suggestion=(
                "Verify the backtest_id — it is the backtest_run_id returned when "
                f"the backtest was submitted ({tool_ref('keel_backtest_run')} creates one)."
            ),
        )

    status = (detail.get("status") or "").lower()
    hero_url = app_url_for("backtest", backtest_id, ctx)
    resource_uri = f"keel://backtest/{backtest_id}/results"

    # S2 (report M: 8 requests, 973 ms p50 since v1.220): the reads that need only the run's row start now, together,
    # and are taken below where they were always made: the card's curve, the level 1 reads (the series first, the
    # slowest) and the config's version source.
    from ._backtest_view import fetch_curve_and_reference, run_config

    completed = status in {"completed", "succeeded"}
    curve_read = (
        reads.start(fetch_curve_and_reference, client, backtest_id, points=CURVE_POINTS)
        if completed
        else None
    )
    level1_started = (
        start_level1_reads(reads, client, backtest_id, detail, args)
        if completed or args.get("series")
        else None
    )
    config_read = reads.start(run_config, client, detail)

    extra: dict[str, Any] = {
        "status": status,
        "strategy_id": detail.get("strategy_id"),
        "strategy_name": detail.get("strategy_name"),
        "commit_id": detail.get("commit_id"),
        "sequence_number": detail.get("sequence_number"),
        "engine": detail.get("engine"),
        "period": {
            "start_date": detail.get("start_date"),
            "end_date": detail.get("end_date"),
        },
        "queued_at": detail.get("queued_at"),
        "started_at": detail.get("started_at"),
        "completed_at": detail.get("completed_at"),
        "execution_time_s": detail.get("execution_time"),
    }
    if detail.get("error_message"):
        extra["error_message"] = detail["error_message"]

    summary_metrics = _extract_summary_metrics(detail.get("metrics"))

    # Full worker metrics dict, verbatim — the canonical list is
    # ordering/labeling only, so stored keys (fee ratios, warnings,
    # wipeout markers, ...) are never silently dropped from the envelope.
    if detail.get("metrics"):
        from ._backtest_view import fee_share_block, unrepeated_metrics, without_store_path

        # Round 3b item 34 (L2-26, L2-25): no store path, and the fee share said, while level 1 is on; off, today's.
        # L1-05 (Q-10362): nor a member `summary_metrics` already says, so a stored metric is sent once.
        extra["metrics_raw"] = unrepeated_metrics(
            without_store_path(detail["metrics"]), summary_metrics
        )
        fee_share = fee_share_block(detail["metrics"])
        if fee_share is not None:
            extra["fee_share"] = fee_share
        # Round L2, L2-24 (T5): which way the stored carry figure went, in words (level 1 only).
        from ._backtest_view import funding_words

        carry_words = funding_words(detail["metrics"])
        if carry_words is not None:
            extra["funding_words"] = carry_words
        # Q-1583 step 4: what the run has to SAY beside its numbers — the
        # non-result label (warm-up consumed the window / no position opened)
        # and the per-asset notes (delisted, unavailable across a recorded
        # gap, absent from the window, data ended, our copy lags) — lifted to
        # a first-class `notes` block so an agent reads them without digging
        # through metrics_raw. Copied verbatim from the worker's durable
        # metrics; nothing is re-derived here.
        notes = _notes_block(detail["metrics"])
        if notes:
            extra["notes"] = notes

    # Best-effort presigned URL for the full results.json — only available
    # post-completion. Don't raise on failure (the summary is still useful).
    # Not on the LISTED profile (Q-2268): a one-hour signed storage URL is
    # internal plumbing no card reads and a chat host cannot use; the
    # tearsheet link is the user's way to the full result.
    from ._toolsets import is_listed_profile

    # 3C-26 (level 1): the signed link (an hour) is served only when `results_url` asks; otherwise the answer says it
    # can be asked for. An agent saved the whole link as if it were the result (W23, W16).
    withheld = results_link_withheld(args)
    if withheld and status in {"completed", "succeeded"} and not is_listed_profile():
        extra["results_url_note"] = results_url_note()
    if status in {"completed", "succeeded"} and not is_listed_profile() and not withheld:
        try:
            results = client.get(f"/v1/backtests/{seg(backtest_id)}/results")
            if isinstance(results, dict):
                if results.get("presigned_url"):
                    extra["results_url"] = results["presigned_url"]
                    extra["results_url_expires_in_s"] = results.get("expires_in", 3600)
        except KeelError:
            # Surface no fatal — we already have the headline metrics.
            pass
    # The card chart's series (Q-1505) and the BTC hold reference (spec 03
    # §2.2) ride ONE `/curve` read: best-effort, same boundary as the
    # presigned URL — a KeelError degrades to "no curve" (the card shows a
    # note), programming errors propagate.
    from ._backtest_view import (
        attach_run_config,
        attach_run_facts,
        build_backtest_view,
    )

    reference = None
    if curve_read is not None:
        compact, reference = reads.take(curve_read)
        if compact:
            extra["curve"] = compact
    if slice_params is not None:
        # Part of the run (spec 07 §6): keel-api's `/slice` is the one owner of
        # the numbers. Asked for explicitly, so a refusal (a bound outside the
        # run names its window; a run still running) is the result, not a
        # silently dropped clause.
        answer = client.get(f"/v1/backtests/{seg(backtest_id)}/slice", **slice_params)
        if isinstance(answer, dict) and isinstance(answer.get("slice"), dict):
            extra["slice"] = answer["slice"]
        # 3C-33: this tool's `end` is inclusive where keel_backtest_positions' is exclusive; the answer says which.
        window = slice_window_line(slice_params)
        if window:
            extra["window_line"] = window
    if args.get("periods"):
        # The slice per calendar period as ONE table (Q-2565): keel-api's
        # `/periods` calls the same owner once per month or quarter, so a
        # month-by-month read of a run is one call and no backtest unit,
        # not one summarize per month. Asked for explicitly: a refusal (a
        # run still running, more periods than a table carries) is the result.
        from ._backtest_view import fetch_periods

        periods = fetch_periods(client, backtest_id, args["periods"])
        if periods is not None:
            extra["periods"] = periods

    # The run's served facts: the window object, and on a completed run the
    # reference, realism, sample-size and good-result data (spec 02 §2.4).
    attach_run_facts(extra, detail, client=client, reference=reference)

    # Level 1 (tool spec §3.1, T6 T7 T8): the conditions and coverage in words, where trading starts, realised
    # volatility, carry apart from price, the measure behind each number and what was tried. Read only when level 1
    # is on and the service lists `series`; off, the answer is today's and none of these reads is made.
    # A `series` asked of a run that has not completed is read too, so the service's refusal is the answer.
    if status in {"completed", "succeeded"} or args.get("series"):
        attach_level1_reads(extra, client, backtest_id, detail, args, started=level1_started)
        # Q-9169 (L3-33): a run that trades builder-dex markets says their fee is per market.
        from ._backtest_view import note_builder_dex_fees

        note_builder_dex_fees(extra)
    if status in {"completed", "succeeded"}:
        # L2-22 (T15, W16 all three tiers): the reads by coin and by period, each with what it adds, as optional
        # reads (`more`); a summary named neither. The period read is not offered when this call asked for it.
        # L2-23 (T16): the tried count and the cost block hold a question a Check answers; its plan call too.
        # Fix round 2 (skill test 2, W16): the breakdown entry names the totals read by coin beside the month table.
        from ._backtest_view import (
            POSITIONS_ADDS,
            add_more,
            breakdown_more,
            check_more,
            more_entry,
        )

        add_more(
            extra,
            more_entry("keel_backtest_positions", {"backtest_id": backtest_id}, POSITIONS_ADDS),
            breakdown_more(backtest_id, args),
            check_more(
                detail.get("strategy_id"),
                detail.get("sequence_number"),
                tried=extra.get("tried"),
                varied=detail.get("variation"),
            ),
        )

    # The full-profile `deploy:` line (spec 02 §2.4 — the nudge is retired;
    # the listed profile carries the `good_result:` fact line only).
    from ._nudge import deploy_line

    deploy = deploy_line(detail, strategy_id=detail.get("strategy_id"), ctx=ctx)
    if deploy:
        extra["deploy"] = deploy

    # Card + per-surface render hints (spec 06 R2/R3) — render-only,
    # derived from fields already in this envelope.
    from ._render import card_render_block

    extra["render"] = card_render_block(
        "backtest", fallback_url=hero_url, ctx=ctx, note=extra.get("deploy")
    )

    # `summarize` is the rendering for the run being DISCUSSED, so its
    # view is the evidence block by default (BUILD §2.1) — the one
    # backtest surface that does not take `present`, because a summarize
    # that renders a receipt is a call with no reason to exist. It carries
    # no `next`: the sample-size fact is its own data line now.
    view = build_backtest_view(
        {**detail, "id": backtest_id}, size="evidence", url=hero_url, reference=reference
    )
    if view is not None:
        extra["view"] = view
        attach_run_config(extra, view, client, detail, config=reads.take(config_read))

    # 3C-25 (level 1): the unit beside each return field served, percent or fraction; no value changes.
    from ._backtest_view import return_units

    units = return_units({**extra, "summary_metrics": summary_metrics})
    if units:
        extra["units"] = units

    # L2-26 (audit A-5, level 1): what restates another key or names an internal hash leaves the answer; off, today's.
    # agent-surface-quality (lane K2, spec 01 §4 K): level 1 on, a completed run's summary leads with its next step
    # when one applies (`_backtest_steps.summary_next`): the dollar line when fees and slippage are larger than the
    # price move, with the Check's plan call; else the paper start of a run that meets the bar. A step `next` makes
    # leaves `more`. Off, the answer is today's.
    from . import _backtest_steps, _backtest_view

    result = OutcomeResult(
        run_id=backtest_id,
        hero_url=hero_url,
        share_url=None,
        summary_metrics=summary_metrics,
        resource_uri=resource_uri,
        extra=_backtest_steps.summary_answered(
            _backtest_view.without_restatements(extra),
            summary_metrics=summary_metrics,
            completed=status in {"completed", "succeeded"},
            varied=detail.get("variation"),
        ),
    )
    # L2-30 (T19, A-7; level 1): a daily series that makes the answer longer than the host cuts is paged by size,
    # with `next_start` and the page in words (W17 Opus: 149 KB, cut whole). A short series is today's.
    _backtest_view.page_series_to_fit(result)
    return result


def slice_window_line(params: dict[str, Any]) -> str | None:
    """3C-33: the slice's days as asked, in words: both ends included (``end`` defaults to the run's last day)."""
    start, end = params.get("start"), params.get("end")
    if start and end:
        return f"The slice runs from {start} through {end}, both days included."
    if start:
        return f"The slice runs from {start} (included) through the run's last day."
    if end:
        return f"The slice runs from the run's first day through {end}, which is included."
    return None


def results_url_note() -> str:
    """3C-26: what a level 1 answer says in place of the signed results link, naming the call on this surface."""
    from ._surface_hints import usage_hint

    how = usage_hint(
        "`keel backtest summarize <backtest_id> --results-url`",
        "`keel_backtest_summarize` with `results_url: true`",
    )
    return (
        f"The run's full results file is served as a signed link, valid an hour, only when asked: {how}. "
        "The numbers in this answer are the result."
    )


def results_link_withheld(args: dict) -> bool:
    """3C-26: whether this answer leaves the signed results link out: level 1 is on with ``series`` listed (the
    capability of the ``results_url`` input that asks for it) and the caller did not ask."""
    from ._backtest_view import SERIES_CAPABILITY, level1_on_for

    return level1_on_for(SERIES_CAPABILITY) and not args.get("results_url")


def _level1_reads(client: Any, backtest_id: str, detail: dict, args: dict) -> list[Any] | None:
    """The level 1 reads of :func:`attach_level1_reads`, in their order (record, series, totals, tried, then the
    asked totals), each a call with no argument; None while the service does not list ``series``."""
    from ._backtest_view import SERIES_CAPABILITY, level1_on_for, run_read, tried_block

    if not level1_on_for(SERIES_CAPABILITY):
        return None
    asked = args.get("series")
    stretch = {"start": args.get("start"), "end": args.get("end")}
    include = ",".join(args.get("series_include") or []) or None
    strategy_id = detail.get("strategy_id")
    version = detail.get("sequence_number")
    ref = f"{strategy_id}@{version}" if strategy_id and version is not None else strategy_id
    reads = [
        lambda: run_read(client, backtest_id, "record"),
        lambda: run_read(
            client,
            backtest_id,
            "series",
            strict=asked == "daily",
            **(stretch if asked == "daily" else {}),
            include=include if asked == "daily" else None,
            # S2: unasked, the series is read for its volatility and its days with an order, which the turnover
            # of each day carries (`activity_block`); keel-api leaves the rest of each row out (an older one
            # serves the whole rows, and the answer is the same).
            days=None if asked == "daily" else "turnover",
        ),
        lambda: run_read(client, backtest_id, "totals"),
        lambda: tried_block(client, ref),
    ]
    if asked == "totals":
        reads.append(lambda: run_read(client, backtest_id, "totals", strict=True, **stretch))
    return reads


def start_level1_reads(
    pool: Any, client: Any, backtest_id: str, detail: dict, args: dict
) -> list[Any] | None:
    """The level 1 reads started on the call's :class:`._backtest_view.ReadPool` (S2: beside the curve and config
    reads, not after them), for :func:`attach_level1_reads`'s ``started``. The series read goes first: it is the
    slowest (report M: 406 ms on staging)."""
    reads = _level1_reads(client, backtest_id, detail, args)
    if reads is None:
        return None
    order = [1, 0, 2, 3, *range(4, len(reads))]
    started = {i: pool.start(reads[i]) for i in order}
    return [started[i] for i in range(len(reads))]


def attach_level1_reads(
    extra: dict[str, Any],
    client: Any,
    backtest_id: str,
    detail: dict,
    args: dict,
    *,
    started: list[Any] | None = None,
) -> None:
    """The level 1 additions to a completed run's answer (lanes B-5, B-4, C3), each in the answer the model reads.

    ``series`` (an input, so its refusal is the result): ``daily`` puts ``GET /series`` under ``series``,
    ``totals`` puts ``GET /totals`` under ``totals``, both over ``start``/``end`` (days, inclusive). Every other
    read is an addition: one that fails is named in ``level1_not_read``, never guessed.

    ``started``: the same reads already running (:func:`start_level1_reads`), taken in their order, so the first
    failure in that order is the one raised, as the concurrent map raised it."""
    from ._backtest_view import (
        SERIES_CAPABILITY,
        by_source_block,
        conditions_block,
        level1_on_for,
        measures_block,
        parallel_map,
        series_answer,
        volatility_block,
    )

    if not level1_on_for(SERIES_CAPABILITY):
        return
    asked = args.get("series")
    if started is not None:
        answers = [future.result() for future in started]
    else:
        answers = parallel_map(
            lambda read: read(), _level1_reads(client, backtest_id, detail, args)
        )
    record, series, totals, tried, *asked_totals = answers
    missing: list[str] = []
    conditions = conditions_block(record)
    if conditions is not None:
        extra["conditions"] = conditions
    else:
        missing.append("conditions")
    volatility = volatility_block(series)
    if volatility is not None:
        extra["volatility"] = volatility
    else:
        missing.append("volatility")
    by_source = by_source_block(totals)
    if by_source is not None:
        extra["by_source"] = by_source
    else:
        missing.append("by_source")
    # L2-22 (A-25, W23): the days with an order and the orders a day, from the series this read already made.
    from ._backtest_view import activity_block

    activity = activity_block(series, detail.get("metrics"), conditions)
    if activity is not None:
        extra["activity"] = activity
    extra["measures"] = measures_block(record, series)
    # Round 3b item 34 (L2-14): where two measures of one family meet, each one's definition.
    from ._backtest_view import measure_lines

    # L2-27: only the ids of numbers this answer quotes: a `series.*` id names a series column, quoted only when the
    # daily series is served (the volatility the series read gives rides under its own key).
    quoted = [
        measure
        for key, measure in extra["measures"]["ids"].items()
        if not str(key).startswith("series.") or asked == "daily"
    ]
    said = measure_lines(client, quoted)
    if said:
        extra["measure_lines"] = said
    if tried is not None:
        extra["tried"] = tried
    if asked == "daily" and series is not None:
        extra["series"] = series_answer(series)
    if asked == "totals" and asked_totals and asked_totals[0] is not None:
        extra["totals"] = {**asked_totals[0], **(by_source_block(asked_totals[0]) or {})}
    if missing:
        extra["level1_not_read"] = missing


#: Tool spec T6 (level 1, capability ``series``): the series a caller reads for its own analysis, riding on this
#: tool on the hosted connector (QD-85). No word in it is a listed-banned token.
SERIES_PARAM_TEXT = (
    "Optional: `daily` adds the run's daily series (equity, return, exposure, price, carry and cost by day, "
    "turnover; warm-up days included and marked), paged by days with `next_start`; `totals` "
    "adds its P&L over the stretch by coin, by source (price, carry, fees, slippage) and by side, the parts summing "
    "to the whole. Both read `start`/`end` as days, inclusive."
)

#: spec 07 §5 (D13), the approved text for the new parameters. The listed
#: profile's copy differs by ONE word: "trading" is a listed-banned token
#: (tests/test_policy_scan.py FORBIDDEN_TEXT_RE), so it reads "running".
SLICE_PARAM_TEXT = (
    "Optional: report only part of this run (YYYY-MM-DD bounds), scaled to a starting "
    "`capital`, e.g. its last week on $3,000. This is a slice of the run as it was "
    'already trading. For "if I had started on X", run a backtest from X instead.'
)
LISTED_SLICE_PARAM_TEXT = SLICE_PARAM_TEXT.replace("already trading", "already running")

#: Q-2565: the period table, on both profiles in the listed word rules' terms
#: (no count noun but "positions"; "warm-up" is the run's own label).
PERIODS_PARAM_TEXT = (
    "Optional: add a period table — `monthly` or `quarterly` rows of return, max "
    "drawdown, positions opened and bars over this run, plus the whole run. Each period "
    "is a slice of the run as it ran, so the rows compound to the run's return; a period "
    "before the first equity move reads warm-up. Omitted, no table."
)

INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["backtest_id"],
    "properties": {
        "backtest_id": {
            "type": "string",
            "description": "The run's id — the `run_id` that `keel_backtest_run` returns.",
            "x-cli-positional": True,
        },
        "start": {"type": "string", "format": "date", "description": SLICE_PARAM_TEXT},
        "end": {
            "type": "string",
            "format": "date",
            "description": (
                "Last day of the slice, YYYY-MM-DD, inclusive. Optional; defaults to the "
                "run's last day."
            ),
        },
        "capital": {
            "type": "number",
            "exclusiveMinimum": 0,
            "description": (
                "Starting value the slice is scaled to, e.g. 3000. Optional; defaults to "
                "the run's own starting capital."
            ),
        },
        "periods": {
            "type": "string",
            "enum": list(PERIOD_GRAINS),
            "description": PERIODS_PARAM_TEXT,
        },
        "series": {
            "type": "string",
            "enum": ["daily", "totals"],
            "description": SERIES_PARAM_TEXT,
            "x-level1": "series",
        },
        "series_include": {
            "type": "array",
            "items": {"type": "string", "enum": ["weights", "by_coin"]},
            "uniqueItems": True,
            "description": (
                "With `series=daily`: `weights` adds the weights held at each day's last bar (92 days a read), "
                "`by_coin` the orders, value and fees by coin."
            ),
            "x-level1": "series",
        },
        # 3C-26: the signed link to the full results file, served only when asked while level 1 is on.
        "results_url": {
            "type": "boolean",
            "description": "Adds the signed link to the run's full results file (valid an hour).",
            "x-level1": "series",
        },
    },
}
#: The listed profile never serves the signed link (Q-2268), so `results_url` is not one of its inputs.
LISTED_INPUT_SCHEMA: dict[str, Any] = listed_schema(
    "keel_backtest_summarize",
    {
        **INPUT_SCHEMA,
        "properties": {k: v for k, v in INPUT_SCHEMA["properties"].items() if k != "results_url"},
    },
    descriptions={"start": LISTED_SLICE_PARAM_TEXT},
)

#: Level 1, every host (agent-surface-quality spec 01 §3, lane K2; ASQ-7, ASQ-10, ASQ-18): what the tool does, in
#: the person's words, with the tools it is not for in the first line (Q-1798: a host shows one line a tool), then
#: when to use it, then the facts earlier rounds proved, every name the reviewed copy named kept. One text for the
#: hosted connector's new definitions and for the CLI and local server with level 1 on.
#: Sources: the backtest-and-analyze skill ("the mechanism, not the outcome"; "by coin and month by month":
#: `series="totals"` with `periods="monthly"`, the read that turned W16 to a pass in skill test 2) and the
#: research_recipes topic ("a stored run's fees paid, their share of its profit and its funding are read with
#: keel_backtest_summarize, at no cost").
_LEVEL1_BACKTEST_SUMMARIZE = (
    "Reads one finished backtest in full, how it did and why; not for several runs side by side "
    "(`keel_backtest_compare`) or a run still in progress (`keel_backtest_watch`). Use this when the person "
    "asks how a run did, why it made or lost money, what costs took, or for a breakdown by month or quarter "
    "(`periods`), by coin and side or day by day (`series`), or of part of the run (`start`, `end`, `capital`, "
    "reported as `slice`). Returns the return, max drawdown, Sharpe, win rate, turnover, dollars by source "
    "(price, carry, fees, slippage), the window and the equity curve; `exposure` says how much of the window "
    "held positions. Also its conditions in words, its realised volatility and what was tried. Reads a stored "
    "run and uses no backtest; complete only at a terminal status."
)

BACKTEST_SUMMARIZE = register(
    OutcomeTool(
        name="keel_backtest_summarize",
        required_action="backtest.read",
        cli_path=("backtest", "summarize"),
        toolset="backtest",
        # grounded-in: system/chat/trading_domain.md:1-7 (post-backtest
        # reasoning — diagnose the mechanism not the outcome; changes need a
        # principled reason independent of the backtest; prefer robustness
        # over removing exposure); system/chat/tool_usage.md:17;
        # system/reasoning_principles.md.
        description=(
            "Shows one completed backtest in full, drawn as its card; several runs "
            "together are `keel_backtest_compare`, a still-running one "
            "`keel_backtest_watch`. Return, max drawdown, Sharpe, win "
            "rate, turnover, carry, the window, the equity curve and the tearsheet link. "
            "Complete only at a "
            "terminal status. `exposure` "
            "says how much of the window held positions; `start` / `end` / `capital` "
            "report part of the run as `slice`."
        ),
        level1_description=_LEVEL1_BACKTEST_SUMMARIZE,
        listed_level1_description=_LEVEL1_BACKTEST_SUMMARIZE,
        input_schema=INPUT_SCHEMA,
        listed_input_schema=LISTED_INPUT_SCHEMA,
        annotations={
            "title": "Show Backtest Results",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        handler=_handler,
        # No listed override (agent-surface-cleanup spec 01 §2.5, R-4): the
        # base text is the same on every profile, so it is written in the
        # listed word rules' terms — "carry", and no count word: the count's
        # label is "Trades" (Q-1906) and "trades" is a listed-banned token.
    )
)
