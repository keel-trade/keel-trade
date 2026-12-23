"""`keel_live_monitor` — unified read-only observability for live deployments.

Per spec §4 #13: one tool, one positional `deployment_id`, one `view`
filter that selects which slice to fetch. Collapses the previous
~13 read-only `live_*` CLI commands behind a single `view=` enum.

Do NOT use to mutate state — call `keel_live_control` instead.
Do NOT use to deploy a new strategy — call `keel_live_deploy`.
"""

from __future__ import annotations

import logging
from typing import Any

from keel.api_path import seg
from keel.errors import KeelError, ValidationError

from . import _toolsets, register
from ._base import (
    LISTED_ENUM_RENAMES,
    OutcomeResult,
    OutcomeTool,
    ToolContext,
    listed_enum,
)
from ._paper_book import (
    GRADUATION_MEANS,
    TOO_YOUNG,
    age_line,
    eval_counts_line,
    evaluations_of,
    gap_not_traded,
    instant_words,
    one_book_return_line,
    parse_instant,
    paused_line,
    read_notes,
    reference_not_traded,
    row_age,
    row_without_internals,
)
from ._paper_guard import AGENT_TELEMETRY_HEADERS
from ._paper_pnl import BOOK_RETURN_MEANS, book_return_measure, curve_measure
from ._paper_strings import (
    GRADUATION_CARRY_OVER_LINE,
    GRADUATION_CRITERIA_LINE,
    GRADUATION_KEEP_PAPER_LINE,
    GRADUATION_LIVE_CALL_LINE,
    HEALTH_LINE_ROWS,
    MONITOR_PAPER_ID_REFUSAL,
    MONITOR_PAPER_LABEL,
    PORTFOLIO_PAPER_SECTION_LABEL,
    PORTFOLIO_PAPER_UNAVAILABLE_LINE,
)
from .open_in_app import app_url_for


_LOGGER = logging.getLogger(__name__)


# view → (method, path-template, supports-trade-filters)
# path-template uses "{id}" placeholder; "portfolio" ignores deployment_id.
_VIEWS: dict[str, tuple[str, str]] = {
    "overview": ("GET", "/v1/deployments/{id}"),
    "positions": ("GET", "/v1/deployments/{id}/positions"),
    "equity": ("GET", "/v1/deployments/{id}/equity"),
    "pnl": ("GET", "/v1/deployments/{id}/daily-pnl"),
    "stats": ("GET", "/v1/deployments/{id}/stats"),
    "weights": ("GET", "/v1/deployments/{id}/weights"),
    "weights-history": ("GET", "/v1/deployments/{id}/weights/history"),
    "executions": ("GET", "/v1/deployments/{id}/executions"),
    "orders": ("GET", "/v1/deployments/{id}/orders"),
    "trades": ("GET", "/v1/deployments/{id}/trades"),
    "funding": ("GET", "/v1/deployments/{id}/funding"),
    "portfolio": ("GET", "/v1/deployments/portfolio/summary"),
}

#: The per-run performance views whose read names a paper run's money class
#: (Q-9167; keel-api's stats, equity and daily-pnl routes take ``capital_class``).
_CLASSED_VIEWS = frozenset({"equity", "pnl", "stats"})

# Views that take an optional `limit` query param, and keel-api's bound on
# it (`routers/live.py`: `Query(50, ge=1, le=200)` on orders / trades /
# executions, `Query(500, ge=1, le=5000)` on weights/history). The schema
# declares the widest (1-5000); a value past the view's own cap is read at the
# cap and the answer says so (`limit_note`, Q-11068: `{view: "trades", limit:
# 500}` was refused 18 times for one ChatGPT user, where 200 rows answered).
_PAGINATED_VIEWS: dict[str, int] = {
    "orders": 200,
    "trades": 200,
    "executions": 200,
    "weights-history": 5000,
}
_LIMIT_MAX = max(_PAGINATED_VIEWS.values())

#: The listed schema's spellings of three views (`_base.LISTED_ENUM_RENAMES`),
#: accepted on every profile and mapped back to the API's view names here.
_LISTED_VIEW_ALIASES: dict[str, str] = {
    listed: shared for shared, listed in LISTED_ENUM_RENAMES[("keel_live_monitor", "view")].items()
}


def canonical_view(view: str) -> str:
    """The API's view name for either spelling (`trade_history` → `trades`)."""
    return _LISTED_VIEW_ALIASES.get(view, view)


# Trade-specific filters (only forwarded when view="trades").
_TRADE_FILTERS = ("symbol", "side", "start_time", "sort_by", "sort_dir", "cursor")

#: The trades endpoint's closed sort vocabularies (`routers/live.py`
#: `list_trades`, Q-2270): declared as enums and refused here when unknown,
#: because the schema enum is not enforced by the adapter and an older
#: keel-api fell back to time-descending without a word.
_TRADE_SORTS: dict[str, tuple[str, ...]] = {
    "sort_by": ("trade_time", "notional", "closed_pnl"),
    "sort_dir": ("asc", "desc"),
}

# Executions-specific filters (only forwarded when view="executions").
#
# Q-0913 / audit A8 F-7: `expand_orders` has existed on
# `GET /v1/deployments/{id}/executions` since Wave A and NOTHING on this
# surface ever sent it, so an agent reading the timeline saw four order
# counts and no way to reach the orders behind them. `execution_run_id`
# narrows the same endpoint to one run, which is how the app fetches a
# single expanded row without re-pulling the whole list.
_EXECUTION_FILTERS = ("execution_run_id",)
_EXECUTION_FLAGS = ("expand_orders",)


_FRESHNESS: dict[str, dict[str, Any]] = {
    "positions": {
        "source": "hyperliquid_exchange",
        "mode": "on_demand_exchange_query",
        "realtime": False,
        "note": (
            "Fetched from Hyperliquid through keel-api at request time: a live read of "
            "the linked exchange account, so it can include holdings beyond this one "
            "running strategy. This is the freshest SDK live view, but it is a snapshot, "
            "not a stream."
        ),
    },
    "portfolio": {
        "source": "keel_snapshot_store",
        "mode": "latest_recorded_snapshot",
        "realtime": False,
        "note": (
            "Aggregated from Keel deployment records, trades, funding, and stored "
            "account snapshots. It can lag the web dashboard live-service stream."
        ),
    },
}

_RECORDED_STATE_NOTE = (
    "Read from Keel backend records. It updates when runners record evaluations, "
    "orders, trades, funding, or account snapshots; it is not a real-time tail."
)


#: A paper run's positions (Q-7603): keel-api reads them from Keel's own
#: ledger through the paper venue and makes no Hyperliquid call
#: (``services/positions_reads.py`` ``fetch_positions_snapshot``), so the
#: exchange note above would tell the agent something false about them.
_PAPER_POSITIONS_FRESHNESS: dict[str, Any] = {
    "source": "keel_paper_ledger",
    "mode": "recorded_state",
    "realtime": False,
    "note": (
        "Read from Keel's paper ledger at request time: simulated holdings, marked at "
        "live prices; no exchange account is read."
    ),
}


def _freshness_for(view: str, *, paper: bool = False) -> dict[str, Any]:
    if paper and view == "positions":
        return dict(_PAPER_POSITIONS_FRESHNESS)
    if view in _FRESHNESS:
        return dict(_FRESHNESS[view])
    return {
        "source": "keel_backend_records",
        "mode": "recorded_state",
        "realtime": False,
        "note": _RECORDED_STATE_NOTE,
    }


# Live-card curve budget (Q-1505): the same cap the backtest card uses.
_CURVE_MAX_POINTS = 240


def _compact_curve(equity: Any) -> dict[str, Any] | None:
    """Distil ``GET /v1/deployments/{id}/equity`` into the card's series.

    ``[[timestamp, equity, twr_pct], ...]`` — at most ``_CURVE_MAX_POINTS``
    points, first and last always kept, evenly strided between. Values
    are copied, never recomputed (the flow-immune ``twr_pct`` is the
    series the app's % mode renders; ``None`` stays ``None``).
    """
    if not isinstance(equity, dict):
        return None
    from keel.account_performance import is_performance

    if is_performance(equity):
        # The card consumes this typed history directly, never legacy baselines.
        return equity
    raw = equity.get("points")
    if not isinstance(raw, list):
        return None
    pts: list[list[Any]] = []
    for pt in raw:
        if not isinstance(pt, dict):
            continue
        ts = pt.get("timestamp")
        eq = pt.get("equity")
        if not isinstance(ts, str) or not isinstance(eq, (int, float)) or isinstance(eq, bool):
            continue
        twr = pt.get("twr_pct")
        pts.append(
            [
                ts,
                round(float(eq), 2),
                round(float(twr), 3) if isinstance(twr, (int, float)) else None,
            ]
        )
    if not pts:
        return None
    if len(pts) > _CURVE_MAX_POINTS:
        step = (len(pts) - 1) / (_CURVE_MAX_POINTS - 1)
        pts = [pts[round(i * step)] for i in range(_CURVE_MAX_POINTS - 1)] + [pts[-1]]
    out: dict[str, Any] = {"points": pts, "source_points": len(raw)}
    # D-09: the equity read's last point's P&L including open positions (its `pnl`), copied for the paper P&L rule
    # (`_paper_pnl.curve_measure`); a read whose points carry none adds nothing.
    last_raw = next(
        (
            pt
            for pt in reversed(raw)
            if isinstance(pt, dict) and isinstance(pt.get("timestamp"), str)
        ),
        None,
    )
    last_pnl = last_raw.get("pnl") if last_raw is not None else None
    if isinstance(last_pnl, (int, float)) and not isinstance(last_pnl, bool):
        out["pnl_including_open"] = last_pnl
    for key in ("baseline_value", "current_value"):
        val = equity.get(key)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            out[key] = val
    return out


def _bounded_equity(data: Any) -> Any:
    """``view=equity`` with its curve capped at ``_CURVE_MAX_POINTS`` (Q-2273 L7).

    The whole curve (5,000 points measured: 78 KB of text) was handed to a
    model that can read a summary of it; the overview has always shown a
    capped curve. Points are kept as keel-api sent them — first and last
    always, evenly strided between — and ``downsampled`` says so, with the
    count served, so nothing reads as the full series. The CLI keeps the
    whole curve: its reader is a terminal or a script, not a context window.
    """
    from keel.account_performance import is_performance
    from keel.surface import current_surface

    if is_performance(data):
        # Downsampling across unknown intervals would erase gaps in authority.
        return data

    if current_surface() == "cli" or not isinstance(data, dict):
        return data
    points = data.get("points")
    if not isinstance(points, list) or len(points) <= _CURVE_MAX_POINTS:
        return data
    step = (len(points) - 1) / (_CURVE_MAX_POINTS - 1)
    kept = [points[round(i * step)] for i in range(_CURVE_MAX_POINTS - 1)] + [points[-1]]
    return {
        **data,
        "points": kept,
        "downsampled": {
            "points_served": len(points),
            "points_shown": len(kept),
            "how": "evenly spaced, first and last kept; the full curve is in the Keel web app",
        },
    }


def _venue_class(row: Any) -> str | None:
    """``venue.capital_class`` of a deployment row, or ``None`` when the row
    carries no venue block (a row from before paper, which reads as ``real``).
    Never keyed on ``status`` or ``venue.code`` (null for a row with no
    account), S06 §3.5.1."""
    venue = row.get("venue") if isinstance(row, dict) else None
    capital_class = venue.get("capital_class") if isinstance(venue, dict) else None
    return capital_class if isinstance(capital_class, str) else None


def _read_run_class(client: Any, deployment_id: str) -> str | None:
    """The run's class, learned from its detail row in ONE read (QA B1).

    keel-api serves the venue block on the detail row only
    (``DeploymentResponse.venue``, ``services/keel-api/src/schemas/live.py:393``);
    no per-view payload (positions, equity, stats, pnl, weights, executions,
    orders, trades, funding) carries it. So a per-view call reads the detail
    row first, with the agent-telemetry marker (a guard read is never an owner
    visit, S06 §3.5.1, the ``_paper_guard`` pattern), before it reads the
    view: a practice id refused on listed is refused before any of its data is
    read. One read per call; the overview needs none, its own read is the
    detail row. A 404 here is the 404 the view read would have raised (both
    resolve the id through ``_get_deployment_or_404``).
    """
    return _venue_class(_read_detail_row(client, deployment_id))


def _read_detail_row(client: Any, deployment_id: str) -> Any:
    """The deployment's detail row, read as a guard (agent-telemetry marker)."""
    return client.get(f"/v1/deployments/{seg(deployment_id)}", headers=AGENT_TELEMETRY_HEADERS)


def _refuse_unlisted_paper(run_class: str | None) -> None:
    """A paper id on listed with the flag off (S06 §3.5.1, PT2-28), on EVERY
    per-deployment view: refused with no row data, before the overview's
    enrichment reads and before anything is projected. HEAD never served a
    paper id, so no HEAD call reaches this arm."""
    from ._toolsets import is_listed_profile, listed_paper_enabled

    if run_class == "practice" and is_listed_profile() and not listed_paper_enabled():
        raise KeelError(
            # The row declares this listed form; form() raises if it ever
            # stops doing so, rather than refusing with an empty line.
            MONITOR_PAPER_ID_REFUSAL.form(listed=True),
            error_code="paper_run_not_listed",
            exit_code=2,
        )


def _run_label(data: Any) -> str | None:
    """The run's label, read from ``venue.capital_class`` and from nothing else.

    paper-trading-v2 S06 §3.5.1-3.5.2: a ``practice`` row is framed "Paper run
    (simulated)"; a ``real`` row (or one with no venue block) carries no label,
    so its response stays today's plus the venue block.
    """
    return _class_label(_venue_class(data))


def _class_label(run_class: str | None) -> str | None:
    """The run label for a ``practice`` run; ``None`` for any other class."""
    return MONITOR_PAPER_LABEL.for_profile() if run_class == "practice" else None


def _graduation_blocks(data: Any, deployment_id: str, ctx: ToolContext) -> dict[str, Any]:
    """S06 §3.5.4: the graduation envelope, rendered from IC-03-5's state only.

    A practice detail row's non-null ``graduation`` is embedded verbatim under
    ``graduation``. Exactly when ``graduation.ready`` is ``true`` the response
    gains ``graduation_next`` in the handoff form: ``action_url`` is the
    signed deploy-intent link when ``mint_deploy_intent`` returns one (full
    profile and CLI) and the run's ``/paper/{id}`` page otherwise (always on
    listed, where the mint returns ``None`` by policy). Its talking points
    are the criteria met (the envelope's own values; no return figure), the
    live-is-your-call line, the keep-paper line, and on full the carry-over
    line when the strategy has moved ahead. No time-remaining or urgency line;
    the once-only nudge is S03's server-side machinery.
    """
    if not isinstance(data, dict) or _run_label(data) is None:
        return {}
    graduation = data.get("graduation")
    if not isinstance(graduation, dict):
        return {}
    out: dict[str, Any] = {"graduation": graduation}
    if graduation.get("ready") is not True:
        return out

    from ._handoff import mint_deploy_intent

    strategy_id = data.get("strategy_id")
    intent = mint_deploy_intent(ctx, strategy_id) if strategy_id else None
    action_url = (intent or {}).get("handoff_url") or app_url_for("paper", deployment_id, ctx)

    criteria = graduation.get("criteria") or {}
    age, evals = criteria.get("age") or {}, criteria.get("evals") or {}
    parity, drawdown = criteria.get("parity") or {}, criteria.get("drawdown") or {}
    talking_points = [
        (GRADUATION_CRITERIA_LINE.for_profile() or "").format(
            days=age.get("days"),
            evals=evals.get("count"),
            residual_bps=parity.get("residual_bps"),
            band_bps=parity.get("band_bps"),
            paper_max_dd_pct=drawdown.get("paper_max_dd_pct"),
            backtest_max_dd_pct=drawdown.get("backtest_max_dd_pct"),
        ),
        GRADUATION_LIVE_CALL_LINE.for_profile(),
        GRADUATION_KEEP_PAPER_LINE.for_profile(),
    ]
    # X9 (Q-9639): the size that respects the backtest's minimum, when the mint served it (absent: today's points).
    from ._paper_book import go_live_sizing_words

    sizing = go_live_sizing_words((intent or {}).get("suggested_config"))
    if sizing:
        talking_points.append(sizing)
    carry = graduation.get("carry_over") or {}
    carry_line = GRADUATION_CARRY_OVER_LINE.for_profile()  # None on listed
    if carry_line and carry.get("commit_ahead") is True:
        talking_points.append(carry_line.format(commit=carry.get("commit_seq")))
    out["graduation_next"] = {
        "action_url": action_url,
        "talking_points": [p for p in talking_points if p],
    }
    return out


#: keel-app's placeholder for a fact the row does not carry (status-badge.ts).
_HEALTH_FACT_PENDING = "\u2026"


def _health_blocks(data: Any, deployment_id: str, ctx: ToolContext) -> dict[str, Any]:
    """S06 §3.5.3: the practice row's health line, in S05's phrases (IC-05-6).

    ``health`` and ``health_detail`` stay in ``data`` exactly as the row
    carries them; this only words them, from ``HEALTH_LINE_ROWS`` (the mirror
    of keel-app's map). A null ``health`` (a ``real`` row, or not computed)
    renders no line. A null reason is the running phrase, which names the
    schedule's cadence: the SDK reads no cadence off a schedule, so, like the
    app when it cannot name one, it renders no line rather than guess. A
    reason the map lacks renders no line (never a guessed phrase). A
    ``stalled`` run is pointed at its ``/paper/{id}`` page (``health_url``).
    """
    if not isinstance(data, dict) or _run_label(data) is None:
        return {}
    health = data.get("health")
    if health is None:
        return {}
    detail = data.get("health_detail") if isinstance(data.get("health_detail"), dict) else {}
    reason = detail.get("reason")
    out: dict[str, Any] = {}
    n: int | None = None
    if reason == "consecutive_missing":
        missed = detail.get("consecutive_missing")
        n = missed if isinstance(missed, int) else 0
        row = HEALTH_LINE_ROWS["consecutive_missing:one" if n == 1 else "consecutive_missing:many"]
    elif isinstance(reason, str) and reason != "null":
        row = HEALTH_LINE_ROWS.get(reason)
    else:
        row = None
    text = row.for_profile() if row is not None else None
    if text:
        since = detail.get("since")
        out["health_line"] = text.format(
            n=n,
            since=since if isinstance(since, str) and since else _HEALTH_FACT_PENDING,
        )
    if health == "stalled":
        out["health_url"] = app_url_for("paper", deployment_id, ctx)
    return out


def _level1_rows(
    view: str, data: Any, paper_section: dict[str, Any], graduation_blocks: dict[str, Any]
) -> tuple[Any, dict[str, Any], dict[str, Any]]:
    """3C-13 and 3C-19 for a level 1 caller: every deployment row of the overview and of both portfolio sections
    without internals (``_paper_book.row_without_internals``), and the graduation block once, at the top, beside
    the sentence on what it gates. F40 (open list L1-26): a live portfolio row carries its age in words too, as a
    paper row does (3C-12), so "how long has it run" is read off the row for every book."""
    from ._paper_book import without_cron

    if view == "overview" and isinstance(data, dict):
        data = row_without_internals(data)
        if "graduation" in graduation_blocks:
            data = {k: v for k, v in data.items() if k != "graduation"}
            graduation_blocks = {
                **graduation_blocks,
                "graduation": without_cron({"graduation": graduation_blocks["graduation"]})[
                    "graduation"
                ],
                "graduation_means": GRADUATION_MEANS,
            }
        return data, paper_section, graduation_blocks

    def aged(row: Any) -> Any:
        age = row_age(row) if isinstance(row, dict) else None
        trimmed = row_without_internals(row)
        return {**trimmed, "age": age} if age and isinstance(trimmed, dict) else trimmed

    def rows_of(summary: Any) -> Any:
        if isinstance(summary, dict) and isinstance(summary.get("deployments"), list):
            return {**summary, "deployments": [aged(r) for r in summary["deployments"]]}
        return summary

    data = rows_of(data)
    if "paper" in paper_section:
        paper_section = {**paper_section, "paper": rows_of(paper_section["paper"])}
    return data, paper_section, graduation_blocks


#: F41 (open list L1-27): the per-book views whose items 3C-13's scrub had not reached.
_ROW_VIEWS = frozenset({"orders", "trades", "executions"})


def _without_cron_anywhere(value: Any) -> Any:
    """``value`` with every cron ``schedule`` string taken out, at every depth (3C-13's rule, past the row)."""
    from ._paper_book import is_cron

    if isinstance(value, dict):
        return {
            k: _without_cron_anywhere(v)
            for k, v in value.items()
            if not (k == "schedule" and is_cron(v))
        }
    if isinstance(value, list):
        return [_without_cron_anywhere(v) for v in value]
    return value


def view_without_internals(data: Any, run_class: str | None) -> Any:
    """F41 (open list L1-27): an orders, trades or executions payload as a level 1 caller reads it on every surface:
    the keys the hosted profile scrubs (``LISTED_INTERNAL_KEYS``) out at every depth, as 3C-13 does for a row, and
    every cron ``schedule``. A live book keeps its ``account_id`` and every book its ``tranching``."""
    from ._listed_projection import LISTED_INTERNAL_KEYS, scrub

    keep = {"tranching"} | ({"account_id"} if run_class != "practice" else set())
    return _without_cron_anywhere(scrub(data, frozenset(LISTED_INTERNAL_KEYS - keep)))


#: 3C-20: what each code a pending performance block carries means (``services/account_performance_projection.py``).
_PENDING_WORDS = {
    "reporting_membership_unavailable": "Keel has not yet recorded this book's account as reporting for it",
    "reporting_binding_not_satisfied": "the book's reporting record is not yet bound to a measuring basis",
    "reporting_membership_lifecycle_changed": (
        "the book's start or stop changed after its reporting record was written"
    ),
    "method_evidence_unavailable": "the evidence the return method needs is not recorded yet",
    "empty_scope": "there is nothing in this scope to measure",
    "overlapping_reporting_intervals": "two of its reporting intervals overlap",
}

#: 3C-20: the portfolio's first line when every book is a paper book.
NO_LIVE_ACCOUNT = (
    "No live account: every book here is a paper book (simulated), listed under `paper` first; the live totals "
    "below are empty."
)


def performance_pending_line(blocks: dict[str, Any]) -> str | None:
    """3C-20: ``stats`` and ``curve`` served as "unavailable" carry codes only; say what they mean."""
    codes: list[str] = []
    for key in ("stats", "curve"):
        block = blocks.get(key)
        if isinstance(block, dict) and block.get("return_quality") == "unavailable":
            codes += [
                c for c in block.get("reason_codes") or [] if isinstance(c, str) and c not in codes
            ]
    if not codes:
        return None
    words = "; ".join(
        _PENDING_WORDS.get(c, "a reason Keel has not put in words yet") for c in codes
    )
    return (
        f"`stats` and `curve` hold no return yet ({', '.join(codes)}): {words}. They are not zero; they are not "
        "measured yet."
    )


def first_measure_block(
    row: Any,
    next_run: Any,
    last_run: Any,
    comparison: Any,
    blocks: dict[str, Any],
) -> dict[str, Any] | None:
    """R10A item 4 (level 1): when a young paper book's first measure can land, from its schedule.

    A paper book is measured bar by bar against Keel's own run of its version (``comparison``), written the night
    after a bar closes (keel-api ``GET /v1/paper/{id}/comparison``). Its start run decides on the bar that closed
    before the start, so the first bar it can be measured on is the first to close after the start: the bar its next
    run evaluates (``next_run_at``, which keel-api computes from the evaluation grid), while no run since the start
    has evaluated a later bar. Served only then, with nothing measured yet (no bar compared, no return in ``stats`` or
    ``curve``); else ``None``, and the card says what it says today. A lower bound, never a promise of the hour: the
    record is written by the nightly pass after that close."""
    if not isinstance(row, dict) or not isinstance(next_run, dict):
        return None
    at = parse_instant(next_run.get("at"))
    started = parse_instant(row.get("deployed_at"))
    if at is None or started is None or at <= started:
        return None
    if isinstance(comparison, dict) and (comparison.get("points") or comparison.get("bars")):
        return None
    for key in ("stats", "curve"):
        block = blocks.get(key)
        if not isinstance(block, dict):
            continue
        typed = block.get("contract_version") == "account_performance.v1"
        if not typed or block.get("return_quality") != "unavailable":
            return None  # something is measured (or an older report this rule does not read)
    if isinstance(last_run, dict):
        decided = parse_instant(last_run.get("at"))
        if decided is None or decided > started:
            return None  # a bar after the start has been evaluated: its record waits on the nightly pass
    when = instant_words(at)
    return {
        "at": next_run.get("at"),
        "when": when,
        "text": (
            f"First record against Keel's run of this version after {when}: the first bar after the book's start "
            "closes then (its next run), and its record is written the night after. Its P&L including open positions "
            "is measured before that, from its first marked account value."
        ),
    }


def all_cash_line(data: Any) -> str | None:
    """3C-18: a weights view whose newest signal holds nothing: the target is all cash, as of its close."""
    if not isinstance(data, dict) or data.get("weights") != [] or not data.get("signal_run_id"):
        return None
    at = parse_instant(data.get("as_of_time"))
    return (
        "The target is all cash"
        + (f" as of the {instant_words(at)} close" if at else "")
        + (": the newest signal holds no position.")
    )


def _only_paper(data: Any, paper_section: dict[str, Any]) -> bool:
    """3C-20: the live summary is empty and the paper section has books."""
    from keel.account_performance import is_performance

    paper = paper_section.get("paper")
    has_paper = isinstance(paper, dict) and (
        bool(paper.get("deployments")) or is_performance(paper)
    )
    if not has_paper or not isinstance(data, dict):
        return False
    if is_performance(data):
        return "empty_scope" in (data.get("reason_codes") or [])
    return not data.get("deployments")


def _with_paper_status(row: Any) -> Any:
    """A practice row with its ``status`` in keel-app's words (Deploying /
    Paper / Paused / Stopped, ``_paper_status.paper_status_word``), never the
    raw ``LIVE`` a reader takes for real capital (QA W2, V2; S06 §3.5.2: "Live"
    never labels practice data). Only called on rows already known to be
    practice; a row with no ``status`` is relayed as sent."""
    if not isinstance(row, dict) or "status" not in row:
        return row
    from ._paper_status import paper_status_word

    word = paper_status_word(
        row.get("status"), health=row.get("health"), pause_reason=row.get("pause_reason")
    )
    return {**row, "status": word}


def _labels_shown() -> bool:
    """Run labels render on the full profile, and on listed only with the
    listed flag on (§3.4.2, R-60; the listed flag-off refusal is §3.5.1's)."""
    from ._toolsets import is_listed_profile, listed_paper_enabled

    return not is_listed_profile() or listed_paper_enabled()


def _paper_portfolio(client: Any, path: str) -> dict[str, Any]:
    """S06 §3.5.5: the ``practice`` summary as its own ``paper`` section.

    The portfolio summary sums ONE named class (S01 §3.10, R-71), so the paper
    section is a second, explicit read, ``capital_class=practice``, carried
    under ``paper`` verbatim beside its section label (``paper_label``) and never
    summed into the live totals (GOAL invariant 3). An empty practice summary
    (no paper rows) omits the section, so a real-only org's output is today's.
    A summary read is never an owner visit (IC-01-9): it carries the
    agent-telemetry marker like the live summary read.

    A failed paper read never fails the view (Q-9508): the live totals were
    read and stand, and the section keeps its label with one plain line
    (``paper_unavailable``) in place of the rows. Until 2026-12-10 the error
    propagated, so a paper read refused under the account-performance
    contract (Q-9507) hid a portfolio whose real read had succeeded.
    """
    extra_params = {"include": BOOK_RETURN} if _toolsets.level1_on(BOOKS_RETURN_CAPABILITY) else {}
    try:
        summary = client.get(
            path, headers=AGENT_TELEMETRY_HEADERS, capital_class="practice", **extra_params
        )
    except KeelError as exc:
        _LOGGER.warning(
            "portfolio paper section unavailable",
            extra={"error_code": getattr(exc, "error_code", None)},
        )
        return {
            "paper_label": PORTFOLIO_PAPER_SECTION_LABEL.for_profile(),
            "paper_unavailable": PORTFOLIO_PAPER_UNAVAILABLE_LINE.for_profile(),
        }
    from keel.account_performance import is_performance

    if is_performance(summary):
        return {"paper_label": PORTFOLIO_PAPER_SECTION_LABEL.for_profile(), "paper": summary}
    if not isinstance(summary, dict) or not summary.get("deployments"):
        return {}
    if _toolsets.level1_on(BOOKS_CAPABILITY):
        # 3C-12: each paper row carries its age in words, beside `deployed_at`; D-09: its `book_return` carries the
        # P&L rule's verdict (`measured`), so a start-only $0.00 never reads as a measure.
        summary = {
            **summary,
            "deployments": [_paper_row(r) for r in summary["deployments"]],
        }
    return {"paper_label": PORTFOLIO_PAPER_SECTION_LABEL.for_profile(), "paper": summary}


def _paper_row(row: Any) -> Any:
    """One level 1 paper row: its age in words (3C-12) and the P&L rule's verdict on its ``book_return`` (D-09)."""
    if not isinstance(row, dict):
        return row
    out = dict(row)
    age = row_age(row)
    if age:
        out["age"] = age
    measure = book_return_measure(row)
    if measure is not None:
        out["book_return"] = {**row["book_return"], "measured": measure["measured"]}
    return out


def _performance_params(run_class: str | None) -> dict[str, Any]:
    """The money class a run's own stats, curve and daily P&L reads name (Q-9167).

    A paper run reads ``capital_class=practice``: keel-api computes it from the
    run's own ledger, and the client sends it without the performance contract
    (``account_performance.practice_read``), whose view of a paper run is always
    "unavailable" (it reports real accounts only). Any other run names nothing
    and negotiates as before."""
    return {"capital_class": "practice"} if run_class == "practice" else {}


def _overview_enrichment(
    client: Any, deployment_id: str, run_class: str | None = None
) -> dict[str, Any]:
    """Best-effort ``stats`` + compact ``curve`` for the overview view.

    Both reads carry the agent-telemetry marker: they are not owner visits
    (S06 §3.5.1, R-61); only the overview's detail read is. A paper run's
    reads name its class (``_performance_params``)."""
    out: dict[str, Any] = {}
    from keel.account_performance import is_performance, selected

    class_params = _performance_params(run_class)

    def contract_selected():
        config = getattr(client, "_config", None)
        return config is not None and selected(config.api_url)

    try:
        stats = client.get(
            f"/v1/deployments/{seg(deployment_id)}/stats",
            headers=AGENT_TELEMETRY_HEADERS,
            **class_params,
        )
        if isinstance(stats, dict):
            out["stats"] = stats
    except KeelError:
        if contract_selected():
            raise
        pass
    try:
        curve = _compact_curve(
            client.get(
                f"/v1/deployments/{seg(deployment_id)}/equity",
                headers=AGENT_TELEMETRY_HEADERS,
                **class_params,
            )
        )
        if curve:
            out["curve"] = curve
            if is_performance(curve):
                # One immutable response owns summary and history; never mix revisions.
                out["stats"] = curve
    except KeelError:
        if contract_selected():
            raise
        pass
    return out


# ── Level 1 (tool spec T3, T2; lanes C2 and K) ─────────────────────────────────────────────────────────────────
#
# One paper book's overview, for a caller level 1 is on for (capability ``books_events``), also reads the book's
# facts (``GET /v1/paper/{id}/book``: its slot's line, what it rests on and its terms, the version it runs and the
# newest, when an idle pause falls, its gap to its test) and its record per bar against Keel's own run of its version
# over the same days (``GET /v1/paper/{id}/comparison``). Neither read is an owner visit. The all-books read asks
# for each row's return including open positions (``include=book_return``, capability ``books_return``). With level 1
# off every read and every answer is today's.

BOOKS_CAPABILITY = "books_events"
BOOKS_RETURN_CAPABILITY = "books_return"
BOOK_RETURN = "book_return"
_BOOK_INCLUDE = "slot,promised,version,idle_pause,gap"


#: 3D-7: what a record's ``at`` is, served beside the points.
COMPARISON_AT_MEANS = (
    "Each point's `at` is the close of the bar it compares; `start` is the book's start, at its capital. A bar that "
    "closed before the book started is the one its first run decided on, and its value is after that run's fills at "
    "the start."
)


def _split_start(
    pts: list[list[Any]], window_start: Any
) -> tuple[list[Any] | None, list[list[Any]]]:
    """3D-7: the service's record leads with the book's start at its capital (``libs/paper_parity/comparison.py``,
    ``chart_points``), stamped with the start instant, then each bar by its close. The start is told apart from the
    bars by its instant: it is not the record's first bar (``window_start``)."""
    if not pts:
        return None, pts
    first, b0 = parse_instant(pts[0][0]), parse_instant(window_start)
    if first is None or b0 is None or first == b0 or pts[0][1] != pts[0][2]:
        return None, pts
    return pts[0], pts[1:]


def _compact_comparison(chart: Any) -> dict[str, Any] | None:
    """``GET /v1/paper/{id}/comparison`` as ``[[at, paper, keel_run], ...]``, capped like the curve (first and last
    kept, evenly strided between). Values are copied, never recomputed.

    3D-7 (a level 1 block): the start is served apart (``start``, "the start (capital)") and the bars in time order
    of their close, so no point is dated before the one in front of it; ``bars`` counts them."""
    if not isinstance(chart, dict):
        return None
    raw = chart.get("points")
    if not isinstance(raw, list):
        return None
    pts = [
        [pt.get("at"), pt.get("paper"), pt.get("backtest")]
        for pt in raw
        if isinstance(pt, dict) and pt.get("at") is not None
    ]
    start, pts = _split_start(pts, chart.get("window_start"))
    if all(parse_instant(p[0]) is not None for p in pts):
        pts = sorted(pts, key=lambda p: parse_instant(p[0]))
    bars = len(pts)
    if len(pts) > _CURVE_MAX_POINTS:
        step = (len(pts) - 1) / (_CURVE_MAX_POINTS - 1)
        pts = [pts[round(i * step)] for i in range(_CURVE_MAX_POINTS - 1)] + [pts[-1]]
    out: dict[str, Any] = {
        "as_of": chart.get("as_of"),
        "window_start": chart.get("window_start"),
        "window_end": chart.get("window_end"),
        "columns": ["at", "paper", "keel_run"],
        "points": pts,
        "source_points": len(raw),
        "bars": bars,
    }
    if start is not None:
        out["start"] = {"at": start[0], "capital": start[1], "what": "the start (capital)"}
        out["at_means"] = COMPARISON_AT_MEANS
    return out


def _comparison_line(comparison: dict[str, Any] | None) -> str:
    if comparison is None:
        return "Its record per bar against Keel's run could not be read."
    points = comparison["points"]
    if not points:
        return "No per-bar record against Keel's run of its version is written yet."
    first, last = points[0], points[-1]
    n = comparison.get("bars", len(points))
    head = (
        "Record per bar against Keel's own run of its version over the same days (`comparison`): "
    )
    start = comparison.get("start")
    begun = None
    if isinstance(start, dict):
        head += f"the start (capital {start['capital']} at {start['at']}), then "
        begun = parse_instant(start.get("at"))
    closed = f"closed {first[0]}" if n == 1 else f"closed {first[0]} to {last[0]}"
    body = f"{n} {'bar' if n == 1 else 'bars'} compared, {closed}"
    decided = parse_instant(first[0])
    if begun is not None and decided is not None and decided < begun:
        which = "it" if n == 1 else "the first"
        body += (
            f"; {which} closed before the book started and is the bar its first run decided on, valued after that "
            "run's fills at the start"
        )
    return f"{head}{body}. At the last bar the run's value is {last[1]} against Keel's run's {last[2]}."


def _book_blocks(client: Any, deployment_id: str, row: Any, curve: Any) -> dict[str, Any]:
    """One paper book's level 1 reads, best-effort: a failed read says so in words and never fails the overview."""
    out: dict[str, Any] = {}
    notes: list[str] = []
    # D-09: the paper P&L rule (`_paper_pnl`): the curve's return including open positions once a mark after the
    # start exists, else "not yet measured" and when the first measure lands. The card draws from `pnl`.
    pnl = curve_measure(curve, row.get("deployed_at") if isinstance(row, dict) else None)
    if pnl is not None:
        out["pnl"] = pnl
    ret = pnl["text"] if pnl is not None and not pnl["measured"] else one_book_return_line(curve)
    if ret and evaluations_of(row) == 0 and (pnl is None or pnl["measured"]):
        # 3C-12: a return before any evaluation is no ranking
        ret = f"{TOO_YOUNG}. {ret}"
    if ret:
        notes.append(ret)
    age = age_line(row)
    if age:
        notes.append(age)
    try:
        book = client.get(
            f"/v1/paper/{seg(deployment_id)}/book",
            headers=AGENT_TELEMETRY_HEADERS,
            include=_BOOK_INCLUDE,
        )
    except KeelError:
        book = None
    try:
        chart = client.get(
            f"/v1/paper/{seg(deployment_id)}/comparison", headers=AGENT_TELEMETRY_HEADERS
        )
    except KeelError:
        chart = None
    # 3D-6: a record whose Keel run never traded measures no gap; its stored status is kept apart, not served as one.
    if isinstance(book, dict) and isinstance(book.get("gap"), dict) and reference_not_traded(chart):
        book = {**book, "gap": gap_not_traded(book["gap"])}
    idle_days = None
    if isinstance(book, dict):
        out["book"] = book
        idle = book.get("idle_pause") if isinstance(book.get("idle_pause"), dict) else {}
        idle_days = idle.get("idle_after_days")
    paused = paused_line(row, idle_days if isinstance(idle_days, int) else None)
    if paused:
        notes.append(paused)
    if isinstance(book, dict):
        notes.extend(read_notes(book))
        counts = eval_counts_line(row, book.get("gap"))
        if counts:
            notes.append(counts)
    else:
        notes.append(
            "The book's facts (its slot, what it rests on, its version, its gap to its test) could not be read."
        )
    comparison = _compact_comparison(chart)
    if comparison is not None:
        out["comparison"] = comparison
    notes.append(_comparison_line(comparison))
    out["book_notes"] = notes
    return out


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

#: keel-api's deployment status, in words for "no run is scheduled while …".
_NOT_RUNNING_WORDS = {
    "DEPLOYING": "it is still starting",
    "PAUSED": "it is paused",
    "STOPPED": "it is stopped",
}


def _utc_words(value: Any) -> str | None:
    """``2026-11-04T12:00:00Z`` → ``"4 Nov 2026 at 12:00 UTC"``; ``None`` when unreadable."""
    from datetime import datetime, timezone

    if not isinstance(value, str) or not value:
        return None
    try:
        at = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if at.tzinfo is not None:
        at = at.astimezone(timezone.utc)
    return f"{at.day} {_MONTHS[at.month - 1]} {at.year} at {at:%H:%M} UTC"


def _next_run_block(row: Any) -> dict[str, Any] | None:
    """When the deployment runs next, from keel-api's ``next_run_at`` (doc 14 §11).

    The server computes it from the evaluation grid (the bar close the next
    run evaluates), so Claude and the live page cannot disagree and nothing
    here parses a schedule. ``None`` (no block) when keel-api predates the
    field, so an older server reads as "not reported", never as "not
    scheduled".
    """
    if not isinstance(row, dict) or "next_run_at" not in row:
        return None
    at = row.get("next_run_at")
    words = _utc_words(at)
    if words is not None:
        return {"at": at, "text": f"Next run: {words}."}
    reason = _NOT_RUNNING_WORDS.get(str(row.get("status") or "").upper())
    if reason is not None:
        return {"at": None, "text": f"No run is scheduled while {reason}."}
    return {"at": None, "text": "The next run time is not available for this schedule."}


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _last_run_text(row: dict[str, Any]) -> str:
    """One plain sentence for the newest run, from its executions-view row.

    The same reading order as the live page's run row (keel-app
    ``ExecutionRow.tsx``): the signal's own state first, then the trade's.
    Error text is keel-api's recorded sentence, relayed as written.
    """
    signal = str(row.get("signal_status") or "").lower()
    status = str(row.get("execution_status") or "").lower()
    orders = row.get("order_count") or 0
    filled = row.get("filled_count") or 0
    rejected = row.get("rejected_count") or 0
    skipped = row.get("skipped_count") or 0
    error = row.get("error_summary") or row.get("signal_error_summary")
    because = f": {error}" if isinstance(error, str) and error.strip() else "."
    if signal in ("failed", "timeout"):
        return f"The last run could not work out its signal{because}"
    if signal in ("queued", "running") or status in (
        "queued",
        "running",
        "preparing",
        "handoff_pending",
        "executing",
    ):
        return "A run is in progress now."
    if status in ("failed", "not_executed"):
        return f"The last run's trades did not go through{because}"
    if status in ("completed", "skipped"):
        if orders == 0:
            return "The last run placed no orders: the positions already matched its signal."
        parts = [f"{filled} filled"]
        if rejected:
            parts.append(f"{rejected} rejected")
        if skipped:
            parts.append(f"{skipped} skipped")
        return f"The last run placed {_plural(orders, 'order')}: {', '.join(parts)}."
    return "The last run finished; its details are on the live page."


def _last_run_block(
    client: Any, deployment_id: str, started_at: Any = None
) -> dict[str, Any] | None:
    """The newest run's outcome, in words: the executions view, limit 1.

    Best-effort like the rest of the overview's enrichment: a failed read
    omits the block. A deployment with no run yet answers that plainly
    rather than leaving Claude to infer it from an absent key.

    ``started_at`` (3C-12, a paper book's start; level 1 only, else ``None`` and the block is today's): a run
    recorded before the book started is not served as the book's, and a first run that used a bar closed before
    the start says so, with when it ran (``at`` is the close the run used, never when it ran).
    """
    try:
        rows = client.get(
            f"/v1/deployments/{seg(deployment_id)}/executions",
            headers=AGENT_TELEMETRY_HEADERS,
            limit=1,
        )
    except KeelError:
        return None
    if not isinstance(rows, list):
        return None
    if not rows or not isinstance(rows[0], dict):
        return {"at": None, "outcome": None, "text": "It has not run yet."}
    row = rows[0]
    at = row.get("signal_as_of_time") or row.get("activity_at")
    words = _utc_words(at)
    text = _last_run_text(row)
    start = parse_instant(started_at)
    if start is not None:
        ran = parse_instant(row.get("activity_at"))
        if ran is not None and ran < start:
            return {
                "at": None,
                "outcome": None,
                "text": f"No run yet since this book started ({instant_words(start)}).",
            }
        bar = parse_instant(row.get("signal_as_of_time"))
        if bar is not None and bar < start:
            when = f"; it ran {instant_words(ran)}" if ran is not None else ""
            return {
                "at": at,
                "ran_at": row.get("activity_at"),
                "outcome": str(row.get("execution_status") or "").lower() or None,
                "text": (
                    f"{text} That run used the {instant_words(bar)} close, the last bar closed before the book "
                    f"started ({instant_words(start)}){when}."
                ),
            }
    return {
        "at": at,
        "outcome": str(row.get("execution_status") or "").lower() or None,
        "text": f"{text} That run used the {words} close." if words else text,
    }


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    deployment_id = (args.get("deployment_id") or "").strip()
    # Omitted `view`: `portfolio` with no deployment, `overview` with one —
    # the one rule the schema states (Q-2080; the schema declared a
    # default of `overview` while the description promised the portfolio).
    requested_view = (args.get("view") or "").strip()
    view = canonical_view(requested_view or "overview")

    if view not in _VIEWS:
        raise ValidationError(
            f"Unknown view {view!r}. Valid views: {sorted(_VIEWS)}",
            suggestion=(
                f"Pass `view` as one of: {', '.join(sorted(_VIEWS))}. Default "
                "is 'overview' (summary metrics). Use 'positions' for current "
                "exposures, 'trades' for recent fills, 'portfolio' for the "
                "cross-deployment view."
            ),
        )

    # The portfolio summary answers `view="portfolio"`, or a call that names
    # neither a deployment nor a view. An EXPLICIT per-deployment view with no
    # deployment reads the one running book when there is exactly one, and is
    # refused otherwise (Q-2270, Q-11193): it used to fall into the portfolio
    # branch and come back as `view: portfolio`, the view nobody asked for.
    inferred_note: str | None = None
    if view == "portfolio" or (deployment_id in ("", "all") and not requested_view):
        method, path = _VIEWS["portfolio"]
        effective_view = "portfolio"
        effective_id = "all"
    else:
        if deployment_id in ("", "all"):
            # Q-11193: read-only, so the one running book is the answer when there is exactly one.
            deployment_id, inferred_note = _infer_deployment(ctx, requested_view)
        method, path_template = _VIEWS[view]
        path = path_template.replace("{id}", seg(deployment_id))
        effective_view = view
        effective_id = deployment_id

    # Build query params.
    params: dict[str, Any] = {}
    if effective_view == "portfolio":
        # The summary sums ONE named class (paper-trading-v2 S01 §3.10, R-71):
        # this view is the live money, so it asks for `real` by name rather
        # than leaning on keel-api reading an absent class as `real` — every
        # client Keel ships says what it means (S06 §3.5.5, PT2-16).
        params["capital_class"] = "real"
        if _toolsets.level1_on(BOOKS_RETURN_CAPABILITY):
            # Level 1 (X15, Q-9651): each row's return including open positions, beside today's realised total.
            params["include"] = BOOK_RETURN
    limit = args.get("limit")
    limit_note: str | None = None
    if limit is not None and effective_view in _PAGINATED_VIEWS:
        cap = _PAGINATED_VIEWS[effective_view]
        if int(limit) > cap:
            limit_note = capped_limit_note(effective_view, cap, args)
        params["limit"] = min(int(limit), cap)
    if effective_view == "trades":
        for key, allowed in _TRADE_SORTS.items():
            val = args.get(key)
            if val not in (None, "") and val not in allowed:
                raise ValidationError(
                    f"Unknown `{key}` {val!r}; it is one of {', '.join(allowed)}. "
                    "Nothing was read.",
                    error_code="invalid_argument",
                    suggestion=f"Pass `{key}` as one of: {', '.join(allowed)}.",
                    input={key: val},
                )
        for key in _TRADE_FILTERS:
            val = args.get(key)
            if val is not None and val != "":
                params[key] = val
    if effective_view == "executions":
        for key in _EXECUTION_FILTERS:
            val = args.get(key)
            if val is not None and val != "":
                params[key] = val
        for key in _EXECUTION_FLAGS:
            # Only send the flag when it is asked for — the endpoint's
            # default is False and an explicit `false` would change the
            # request signature for no behavioural gain.
            if args.get(key):
                params[key] = True

    client = ctx.get_client()
    # Owner visit (S06 §3.5.1, R-61): the overview's detail read is the one
    # read that refreshes the run's last-viewed time, so it carries no header;
    # every other view's read carries the agent-telemetry marker, which keel-api
    # excludes from that refresh (summary and list reads never refresh anyway).
    # The run's class is learned once per call (QA B1): off the overview's own
    # detail row, or by one guard read of it before any other view's read.
    run_class: str | None = None
    detail_row: Any = None
    if effective_view == "overview":
        data = client.get(path, **params) if params else client.get(path)
        detail_row = data
        run_class = _venue_class(data)
        # A refused overview read has already counted as the owner's visit.
        _refuse_unlisted_paper(run_class)
    elif effective_view == "portfolio":
        data = client.get(path, headers=AGENT_TELEMETRY_HEADERS, **params)
    else:
        detail_row = _read_detail_row(client, effective_id)
        run_class = _venue_class(detail_row)
        _refuse_unlisted_paper(run_class)
        if effective_view in _CLASSED_VIEWS:
            params.update(_performance_params(run_class))
        data = client.get(path, headers=AGENT_TELEMETRY_HEADERS, **params)

    from ._toolsets import is_listed_profile, listed_paper_enabled

    listed = is_listed_profile()
    listed_paper = listed and listed_paper_enabled()

    # Overview enrichment for the live card (Q-1505, D2.2 render-only):
    # the deployment row alone carries no performance numbers, so the
    # default view also fetches the stats slice and a compact equity
    # series — both are existing `view`s of this same tool, read
    # best-effort (a KeelError on either simply omits that block; the
    # overview itself already succeeded).
    overview_extra: dict[str, Any] = {}
    if effective_view == "overview":
        overview_extra = _overview_enrichment(client, effective_id, run_class)
        # Doc 14 §5 R5: "when does it trade next?" and "what happened last
        # time?", answered in plain words beside the row. Read off the row
        # BEFORE any listed projection (which keeps an allow-list of row
        # fields); the blocks themselves carry no internal ids.
        next_run = _next_run_block(data)
        if next_run is not None:
            overview_extra["next_run"] = next_run
        # 3C-12 (level 1): a paper book's last run is read against its start.
        book_start = (
            data.get("deployed_at")
            if run_class == "practice"
            and _labels_shown()
            and isinstance(data, dict)
            and _toolsets.level1_on(BOOKS_CAPABILITY)
            else None
        )
        last_run = _last_run_block(client, effective_id, started_at=book_start)
        if last_run is not None:
            overview_extra["last_run"] = last_run
    if effective_view == "equity":
        data = _bounded_equity(data)
    # The portfolio's paper section (§3.5.5): a second read, on the full
    # profile and on listed only with the listed flag on; listed with it off
    # reads `real` only and renders exactly HEAD (R-60, §3.4.2).
    paper_section: dict[str, Any] = {}
    if effective_view == "portfolio" and _labels_shown():
        paper_section = _paper_portfolio(client, path)

    # The run's framing, on every per-deployment view (QA W5), and its
    # graduation envelope read the class as keel-api sent it
    # (venue.capital_class), before any listed projection.
    is_paper = run_class == "practice" and _labels_shown()
    label = _class_label(run_class) if is_paper else None
    graduation_blocks = (
        _graduation_blocks(data, effective_id, ctx)
        if effective_view == "overview" and _labels_shown()
        else {}
    )
    health_blocks = (
        _health_blocks(data, effective_id, ctx)
        if effective_view == "overview" and _labels_shown()
        else {}
    )

    # Level 1: one paper book's facts and record per bar, read before any listed projection.
    book_blocks: dict[str, Any] = {}
    # What leads the answer, right after `view` (the text a hosted model reads is this answer in key order).
    lead_blocks: dict[str, Any] = {}
    if effective_view == "overview" and is_paper and _toolsets.level1_on(BOOKS_CAPABILITY):
        book_blocks = _book_blocks(client, effective_id, detail_row, overview_extra.get("curve"))
        # 3C-20: a pending performance block's reason in words beside its code.
        pending = performance_pending_line(overview_extra)
        if pending:
            book_blocks["book_notes"] = [*book_blocks.get("book_notes", []), pending]
        # R10A item 4: when the first measure can land, from the book's schedule (the card draws "first measure
        # after <when>" from this block, which the model reads too).
        first = first_measure_block(
            detail_row,
            overview_extra.get("next_run"),
            overview_extra.get("last_run"),
            book_blocks.get("comparison"),
            overview_extra,
        )
        if first is not None:
            book_blocks["first_measure"] = first
            book_blocks["book_notes"] = [*book_blocks.get("book_notes", []), first["text"]]
    # 3C-18 (level 1): an empty target is all cash, said in words.
    if effective_view == "weights" and _toolsets.level1_on(BOOKS_CAPABILITY):
        cash = all_cash_line(data)
        if cash:
            book_blocks["weights_note"] = cash
    # 3C-20 (level 1): a portfolio with only paper books leads with them and says there is no live account.
    # F-C4 (level 3 walk): read before any listed projection; the link below uses it on every account.
    only_paper = effective_view == "portfolio" and _only_paper(data, paper_section)
    paper_first = only_paper and _toolsets.level1_on(BOOKS_CAPABILITY)
    if paper_first:
        book_blocks["portfolio_note"] = NO_LIVE_ACCOUNT
    # X15: the all-books row's total_pnl is realised only; say so where the return including open positions is served.
    # Listed too (lane D8's ruling): the listed row keeps `book_return` while level 1 lists `books_return`
    # (`_listed_projection.listed_deployment_fields`), and the service echoes `included` only then.
    if effective_view == "portfolio":
        served = [data, paper_section.get("paper")]
        if any(isinstance(x, dict) and BOOK_RETURN in (x.get("included") or []) for x in served):
            book_blocks["total_pnl_means"] = BOOK_RETURN_MEANS
        # Q-10634: the all-books read is how most return visits open (20 of 40 day-2 sessions in the level 4
        # baseline); it names the overview, which also carries the records kept about the books.
        from ._handoff import left_off_call

        left_off = left_off_call()
        if left_off is not None:
            # Agent-surface-quality (lane K3): said right after `view`, before the books' rows (report H §3.3: after
            # them, a summary of many books pushed it to the end of the text a model reads).
            lead_blocks["left_off"] = left_off
        # K3: an all-books read that found nothing running says so and names a first step (`_monitor_next`).
        from ._monitor_next import nothing_running_blocks

        lead_blocks.update(
            nothing_running_blocks(client, data, paper_section, paper_read=_labels_shown())
        )

    if listed:
        # The directory connector's result (Q-2268): a deployment row is the
        # allow-list `_listed_projection.LISTED_DEPLOYMENT_FIELDS` (no org,
        # exchange-account or config id, storage key or source hash), and
        # every other payload loses `LISTED_INTERNAL_KEYS` at any depth.
        # While the listed flag is off it also loses what the paper build
        # adds (`LISTED_PAPER_ADDED_KEYS`, S06 §3.5.1), so a HEAD call
        # returns HEAD's bytes. The CLI and local server keep keel-api's rows
        # whole.
        from ._listed_projection import listed_live_data, scrub, strip_paper_added

        data = listed_live_data(effective_view, data, paper=listed_paper)
        if "paper" in paper_section:
            paper_section["paper"] = listed_live_data(
                "portfolio", paper_section["paper"], paper=listed_paper
            )
        if "stats" in overview_extra:
            stats = scrub(overview_extra["stats"])
            overview_extra["stats"] = stats if listed_paper else strip_paper_added(stats)
        if "curve" in overview_extra:
            overview_extra["curve"] = scrub(overview_extra["curve"])

    # 3C-13 (level 1): a deployment row without internals on every surface: no storage key, org, content hash,
    # config id or cron string (`next_run_at` and the `next_run` block say when it runs); a live book keeps its
    # `account_id`. 3C-19: the graduation block is served once, at the top, with what it gates beside it.
    if effective_view in ("overview", "portfolio") and _toolsets.level1_on(BOOKS_CAPABILITY):
        data, paper_section, graduation_blocks = _level1_rows(
            effective_view, data, paper_section, graduation_blocks
        )
    if effective_view in _ROW_VIEWS and _toolsets.level1_on(BOOKS_CAPABILITY):
        # F41 (open list L1-27): the orders, trades and executions views lose the same internals as the rows.
        data = view_without_internals(data, run_class)

    # A practice row's status in keel-app's words (QA W2, V2): the overview's
    # row (and so the graduation render) and each row of the paper section.
    if is_paper and effective_view == "overview":
        data = _with_paper_status(data)
    paper_rows = paper_section.get("paper")
    if isinstance(paper_rows, dict) and isinstance(paper_rows.get("deployments"), list):
        paper_section["paper"] = {
            **paper_rows,
            "deployments": [_with_paper_status(r) for r in paper_rows["deployments"]],
        }

    # A paper run's link is its /paper/{id} page, never /live/ (S06 §3.2.3,
    # PT2-3; QA W5), on the same tab. The all-books link opens the page that
    # lists what the account has (F-C4, level 3 walk 2026-12-15): an account
    # with paper books only gets `/paper`, never the real-money list, which
    # reads "No live strategies" and nudges "Deploy it to trade live". Every
    # account, not behind level 1: a link to the wrong page is a defect.
    if effective_id != "all":
        hero_url = app_url_for(
            "paper" if is_paper else "live", effective_id, ctx, query={"tab": effective_view}
        )
    elif only_paper:
        hero_url = f"{ctx.app_url}/paper"
    else:
        hero_url = f"{ctx.app_url}/live?tab=portfolio"

    # Card + per-surface render hints (spec 06 R2/R3) — render-only.
    from ._render import card_render_block

    render = card_render_block(
        "live",
        fallback_url=hero_url,
        ctx=ctx,
        embed_id=effective_id if effective_id != "all" else None,
    )
    if is_paper:
        # A paper run's name, version, clock and next run for the card on
        # every view (Q-7603): a per-view payload (positions, equity …)
        # carries none of them, and the listed row carries no clock. From the
        # detail row read above, before any listed projection; card-only, so
        # under the card-meta arm the text block is unchanged.
        from ._paper_card import paper_card_block
        from ._paper_status import paper_status_word

        row = detail_row if isinstance(detail_row, dict) else {}
        state = paper_status_word(
            row.get("status"), health=row.get("health"), pause_reason=row.get("pause_reason")
        )
        render.update(paper_card_block(row, state=state if row.get("status") else None))

    return OutcomeResult(
        run_id=effective_id if effective_id != "all" else None,
        hero_url=hero_url,
        share_url=None,
        extra={
            "view": effective_view,
            **({"label": label} if label else {}),
            **lead_blocks,
            **({"portfolio_note": book_blocks.pop("portfolio_note")} if paper_first else {}),
            **(paper_section if paper_first else {}),
            "freshness": _freshness_for(effective_view, paper=is_paper),
            "data": data,
            **paper_section,
            **graduation_blocks,
            **health_blocks,
            **overview_extra,
            **book_blocks,
            **({"limit_note": limit_note} if limit_note else {}),
            **({"deployment_note": inferred_note} if inferred_note else {}),
            "render": render,
        },
    )


#: How many active books the inference reads (Q-11193): one is the answer, more are listed with a call each, and a
#: page past this many says there are more rather than listing them all.
_INFER_READ = 10


def _infer_deployment(ctx: ToolContext, requested_view: str) -> tuple[str, str]:
    """The one active book a per-deployment view names when no ``deployment_id`` was given (Q-11193).

    ONE list read of the active books (``GET /v1/deployments``: deploying, live or paused) of the classes this
    profile serves: ``all`` where paper books are shown (``_labels_shown``), else ``real`` only, so a paper book the
    listed profile does not serve is never inferred or named. Exactly one: its id and a note saying it was inferred.
    None, several, or a list that cannot be read: the ``missing_deployment_id`` refusal, naming each book with the
    one call that reads it. Only this read-only tool infers; the write tools (live control and update, paper
    control) keep refusing a missing id."""
    from ._pagination import extract_paginated

    paper = _labels_shown()
    try:
        listed = ctx.get_client().get(
            "/v1/deployments",
            headers=AGENT_TELEMETRY_HEADERS,
            capital_class="all" if paper else "real",
            limit=_INFER_READ,
        )
        # A shape that is no list is "could not tell", never "no book" (extract_paginated reads it as empty).
        rows, more = extract_paginated(listed) if isinstance(listed, (dict, list)) else (None, None)
    except KeelError:
        rows, more = None, None
    books = [
        row
        for row in rows or []
        if isinstance(row, dict)
        and isinstance(row.get("deployment_id"), str)
        and row["deployment_id"]
        and (paper or _venue_class(row) != "practice")
    ]
    if len(books) == 1 and not more:
        book = books[0]
        name = book.get("name") or book.get("strategy_name")
        named = f"{name} ({book['deployment_id']})" if name else book["deployment_id"]
        return book["deployment_id"], (
            f"No `deployment_id` was given; this is the one running book, {named}. Pass "
            "`deployment_id` to read another."
        )
    calls = [
        {
            "deployment_id": book["deployment_id"],
            "name": book.get("name") or book.get("strategy_name"),
            "next_call": {
                "tool": "keel_live_monitor",
                "args": {"deployment_id": book["deployment_id"], "view": requested_view},
            },
        }
        for book in books
    ]
    if rows is None:
        found = "and the running books could not be listed"
    elif not books:
        found = "and no book is running"
    else:
        found = f"and {_plural(len(books), 'book')}{' or more' if more else ''} running"
    err = KeelError(
        f"view={requested_view!r} reads one deployment, no `deployment_id` was given, {found}; "
        "nothing of that view was read.",
        error_code="missing_deployment_id",
        exit_code=2,
        suggestion=(
            "Pass `deployment_id` for that view (each running book below names its call), or "
            "view='portfolio' (or no arguments) for the summary across every deployment."
        ),
    )
    if calls:
        err.detail = {"code": "missing_deployment_id", "books": calls}
    raise err


def capped_limit_note(view: str, cap: int, args: dict) -> str:
    """Q-11068: what a read past a view's row cap says. The trades view's default order is newest first
    (`routers/live.py` `list_trades`: `trade_time` DESC), so its rows are the most recent; another order or view is
    said as the rows read. A paginated view (trades) names its cursor for the rest. The view is named as the caller
    spelled it (both profiles take both spellings, ``canonical_view``)."""
    shown = str(args.get("view") or view)
    newest = view == "trades" and args.get("sort_by") in (None, "", "trade_time")
    newest = newest and args.get("sort_dir") in (None, "", "desc")
    lead = f"Showing the most recent {cap}" if newest else f"Showing {cap} rows"
    note = f"{lead}; the {shown} view returns at most {cap} per call."
    if view == "trades":
        note += " The page's `pagination` cursor reads the next page."
    return note


_DESCRIPTION = (
    "Read-only observability for live deployments: overview, positions, equity, "
    "P&L, stats, weights, weights-history, executions, orders, trades, funding "
    "events, or portfolio summary — one `view` enum in place of ~13 separate live_* "
    "read endpoints. It only observes and changes no deployment; going live with a "
    "new strategy is a web-app step (`keel_live_deploy` hands off to it). With no "
    "arguments it returns the portfolio summary across all deployments; "
    "`deployment_id` narrows to one. The returned `freshness` qualifies the data: "
    "`positions` is a live read of the linked Hyperliquid account at request time "
    "(a snapshot that can include holdings beyond one deployment), while "
    "portfolio/history views are recorded backend state that can lag the web "
    "dashboard's live-service stream — not a real-time tail. Executions view: "
    "`expand_orders=true` returns "
    "the child orders behind each attempt's counts, and `execution_run_id` narrows "
    "to one bar. A row's `quality_summary` carries the `session_id` and "
    "`intent_rev` that address that episode's receipt via `keel_live_receipt`; a "
    "run with several episodes has one receipt per episode and no run-level "
    "receipt, which is what its `quality_episode_count` reports. Changing deployment "
    "state is `keel_live_control`; deploying a new strategy is `keel_live_deploy`."
)

_LISTED_DESCRIPTION = (
    "Read-only monitoring of the strategies running on the caller's account; "
    "acting on one happens in the Keel web app (`keel_app_link` returns the "
    "link). `view` picks a slice (overview, positions, equity, pnl, stats, "
    "weights, portfolio, …); with no arguments it returns the portfolio "
    "summary, and `deployment_id` narrows to one. `freshness` qualifies the data: "
    "`positions` is a live read of the caller's linked Hyperliquid account, a "
    "snapshot that can include holdings beyond one running strategy; the other "
    "views are recorded backend state."
)

#: §3.5.7's sentence: the full profile's held form.
_PAPER_SENTENCE = " Results include simulated (paper) runs, labelled by `venue`."

#: Listed, flag on for the caller's host (S10, PT2-90): paper runs are acted on
#: here with `keel_paper_control`, and `keel_paper_control` takes its run ids
#: from this tool's no-argument portfolio view, so both facts are stated.
_LISTED_PAPER_DESCRIPTION = (
    "Read-only monitoring of the strategies and simulated paper runs on the caller's "
    "account; a paper run is paused, updated or stopped with `keel_paper_control`. "
    "Acting on a real-capital strategy happens in the Keel web app (`keel_app_link` "
    "returns the link). `view` picks a slice (overview, positions, equity, pnl, stats, "
    "weights, portfolio, …); with no arguments it returns the portfolio "
    "summary, and `deployment_id` narrows to one. `freshness` qualifies the data: "
    "`positions` is a live read of the caller's linked Hyperliquid account, a "
    "snapshot that can include holdings beyond one running strategy; the other "
    "views are recorded backend state. With no arguments the portfolio summary lists "
    "paper runs, labelled by `venue`, in their own section."
)

#: The hosted new copy's two parts on a host with paper runs (agent-surface-quality, lane K3): the opening (the
#: person's question, when the tool applies, what it is not for) and the views with their freshness. The level 1
#: edits below put them in place of each host's reviewed sentences; the local text is the two with its own facts after.
_LEVEL1_OPENING_WORDS = (
    "How the account's running strategies are doing: reads the paper runs and real-money strategies "
    "running on this account, with positions, equity, P&L, stats and recent orders. Use this when the "
    "person asks how their strategies, portfolio or paper runs are doing, or what is running. Not for a "
    "backtest's result (`keel_backtest_summarize`). Read-only: a paper run is paused, updated or stopped "
    "with `keel_paper_control`, and a real-money strategy is acted on in the Keel web app "
    "(`keel_app_link` returns the link)."
)
_LEVEL1_VIEWS_WORDS = (
    "`view` picks a slice (overview, positions, equity, pnl, stats, weights, portfolio, …); with "
    "no arguments it is the portfolio summary, paper runs in their own section labelled by "
    "`venue`, and `deployment_id` narrows to one. `freshness` qualifies the data: `positions` is "
    "a live read of the caller's linked Hyperliquid account, a snapshot that can include holdings"
    " beyond one running strategy."
)

#: Level 1's description on the CLI and the local server: the hosted text (ASQ-18: one text for every consumer), then
#: what only these surfaces serve (the rows' two profit figures, a paper run's `book` and `comparison`, the
#: executions view's inputs). No tool a full-profile surface may not list (Q-9642: the default local server does not
#: list the live tools).
_LEVEL1_DESCRIPTION = (
    _LEVEL1_OPENING_WORDS
    + " "
    + _LEVEL1_VIEWS_WORDS
    + " Each summary row's `total_pnl` is realised profit on closed trades, and its `book_return` is the return "
    "including open positions on its starting capital. A paper run's overview also carries its `book`: the version "
    'it runs and the newest, what it rests on and its terms, its gap to its test ("not measured yet" until a '
    "same-period comparison exists), when an idle pause falls, why it is paused, and its slot's line in order (each "
    "version, when it ran, its return, why it changed); and `comparison`, its record per bar against Keel's own run "
    "of its version over the same days. The recorded views can lag the web dashboard. Executions view: "
    "`expand_orders=true` returns the child orders behind each attempt's counts, and `execution_run_id` narrows to "
    "one bar; a row's `quality_summary` carries the `session_id` and `intent_rev` of that episode's receipt "
    "(`keel_live_receipt`). Live deployments are started and changed in the Keel web app or by the opt-in live tools."
)

#: Level 1, the hosted connector (QD-85): this tool's reviewed listed copy differs by host, so its new copy
#: is edits to the copy each host is served (`_base.listed_level1_text`), instructions to the model taken out
#: and no fact cut; served only to a caller whose block says `hosted_definitions: "new"`.
#: Agent-surface-quality (spec 01 §3, lane K3): each host's opening now says the person's question, when the tool
#: applies and what it is not for (the last two edits: a host with paper runs, and one without). Sources: handoffs/K3.md.
_LISTED_LEVEL1_EDITS = (
    (
        (
            "`view` picks a slice (overview, positions, equity, pnl, stats, weights, portfolio, …); with "
            "no arguments it returns the portfolio summary, and `deployment_id` narrows to one. "
            "`freshness` qualifies the data: `positions` is a live read of the caller's linked "
            "Hyperliquid account, a snapshot that can include holdings beyond one running strategy; the "
            "other views are recorded backend state. With no arguments the portfolio summary lists paper "
            "runs, labelled by `venue`, in their own section."
        ),
        _LEVEL1_VIEWS_WORDS,
    ),
    (
        (
            "Read-only monitoring of the strategies and simulated paper runs on the caller's account; a paper "
            "run is paused, updated or stopped with `keel_paper_control`. Acting on a real-capital strategy "
            "happens in the Keel web app (`keel_app_link` returns the link)."
        ),
        _LEVEL1_OPENING_WORDS,
    ),
    (
        (
            "Read-only monitoring of the strategies running on the caller's account; acting on one happens in "
            "the Keel web app (`keel_app_link` returns the link)."
        ),
        (
            "How the account's running strategies are doing: reads the strategies running on this account, with "
            "positions, equity, P&L, stats and recent orders. Use this when the person asks how their strategies "
            "or portfolio are doing, or what is running. Not for a backtest's result "
            "(`keel_backtest_summarize`). Read-only: each is acted on in the Keel web app (`keel_app_link` "
            "returns the link)."
        ),
    ),
)


LIVE_MONITOR = register(
    OutcomeTool(
        name="keel_live_monitor",
        listed_level1_description=_LISTED_LEVEL1_EDITS,
        required_action="runner.read",
        cli_path=("live", "monitor"),
        toolset="live-read",
        # grounded-in: live_monitor.py module docstring (spec §4 #13 — one
        # read-only tool, `view` enum replacing ~13 live_* reads) +
        # _FRESHNESS (positions = on-demand exchange snapshot vs recorded
        # backend state) + live_control.py D7 note (going live is a web
        # handoff, this tool only observes).
        description=_DESCRIPTION,
        # §3.5.7's sentence, held with the paper SDK (§3.11 item 1).
        paper_description=_DESCRIPTION + _PAPER_SENTENCE,
        level1_description=_LEVEL1_DESCRIPTION,
        input_schema={
            "type": "object",
            "required": [],
            "properties": {
                "deployment_id": {
                    "type": "string",
                    "description": (
                        "Deployment to inspect. Optional; omitted (or 'all') with "
                        "view='portfolio' (the default in that case) fetches the portfolio "
                        "summary across every deployment."
                    ),
                    "x-cli-positional": True,
                },
                "view": {
                    "type": "string",
                    "enum": sorted(_VIEWS.keys()),
                    "description": (
                        "Which slice to fetch. Omitted: 'portfolio' with no deployment_id, "
                        "'overview' (the deployment's metadata, stats and equity curve) with "
                        "one; 'portfolio' ignores deployment_id. Every other view needs "
                        "deployment_id and is refused without one."
                    ),
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": _LIMIT_MAX,
                    "description": (
                        "Maximum rows per page for paginated views: up to 200 for orders, "
                        "trades and executions, 5000 for weights-history. Ignored for "
                        "other views."
                    ),
                },
                "symbol": {
                    "type": "string",
                    "description": "Trades view: filter to one instrument symbol.",
                },
                "side": {
                    "type": "string",
                    "description": "Trades view: filter by trade side (BUY/SELL).",
                },
                "start_time": {
                    "type": "string",
                    "description": "Trades view: ISO-8601 lower bound on trade_time.",
                },
                "sort_by": {
                    "type": "string",
                    "enum": list(_TRADE_SORTS["sort_by"]),
                    "description": "Trades view: sort column (default trade_time).",
                },
                "sort_dir": {
                    "type": "string",
                    "enum": list(_TRADE_SORTS["sort_dir"]),
                    "description": "Trades view: 'asc' or 'desc' (default desc).",
                },
                "cursor": {
                    "type": "string",
                    "description": "Trades view: pagination cursor.",
                },
                "expand_orders": {
                    "type": "boolean",
                    "default": False,
                    "description": (
                        "Executions view: also return the child orders behind each "
                        "attempt's counts (symbol, side, state, price, order_type), instead "
                        "of the counts alone."
                    ),
                },
                "execution_run_id": {
                    "type": "string",
                    "description": (
                        "Executions view: return only this execution run, still scoped to "
                        "the deployment. Paired with expand_orders it drills into one bar."
                    ),
                },
            },
        },
        annotations={
            "title": "Read Running Strategies",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            # The `positions` view is a live read of the caller's linked
            # Hyperliquid account — an exchange Keel does not control — so
            # the tool reaches an independently controlled external system
            # (OpenAI's scan, 2026-10-01, Q-2080). Read-only, and bounded
            # to the caller's own account: the hint says where it reads.
            "openWorldHint": True,
        },
        handler=_handler,
        # ── Listed-profile copy (spec 01 R3, research/08 string rules) ──
        # Same behavior, same args, same views — policy-vetted wording
        # only (no deploy/fund/trade verbs, no routing to tools absent
        # from the listed surface). Enum values are API data, not copy.
        listed_title="Read Running Strategies",
        listed_description=_LISTED_DESCRIPTION,
        # §3.5.7's sentence on listed exists only with the listed flag on,
        # through this twin (§3.4.2, R-60).
        listed_paper_description=_LISTED_PAPER_DESCRIPTION,
        listed_input_schema={
            "type": "object",
            "required": [],
            "properties": {
                "deployment_id": {
                    "type": "string",
                    "description": (
                        "Running strategy to inspect. Optional; omitted (or 'all') with "
                        "view='portfolio' (the default in that case) fetches the portfolio "
                        "summary across every running strategy."
                    ),
                    "x-cli-positional": True,
                },
                "view": {
                    "type": "string",
                    # The listed spellings (`_base.LISTED_ENUM_RENAMES`); the
                    # handler accepts both.
                    "enum": listed_enum("keel_live_monitor", "view", sorted(_VIEWS.keys())),
                    "description": (
                        "Which slice to fetch. Omitted: 'portfolio' with no deployment_id, "
                        "'overview' (one running strategy's metadata, stats and equity "
                        "curve) with one; 'portfolio' ignores deployment_id. Every other view needs "
                        "deployment_id and is refused without one."
                    ),
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": _LIMIT_MAX,
                    "description": (
                        "Maximum rows per page: up to 200 for order_history, trade_history "
                        "and executions, 5000 for weights-history. Ignored for other views."
                    ),
                },
                "symbol": {
                    "type": "string",
                    "description": "trade_history view only: filter to one instrument symbol.",
                },
                "side": {
                    "type": "string",
                    "description": "trade_history view only: filter by side.",
                },
                "start_time": {
                    "type": "string",
                    "description": "trade_history view only: ISO-8601 lower bound on its time.",
                },
                "sort_by": {
                    "type": "string",
                    "enum": list(_TRADE_SORTS["sort_by"]),
                    "description": "trade_history view only: sort column (default trade_time).",
                },
                "sort_dir": {
                    "type": "string",
                    "enum": list(_TRADE_SORTS["sort_dir"]),
                    "description": "trade_history view only: 'asc' or 'desc' (default desc).",
                },
                "cursor": {
                    "type": "string",
                    "description": "trade_history view only: pagination cursor.",
                },
                "expand_orders": {
                    "type": "boolean",
                    "default": False,
                    "description": (
                        "Executions view: also return the child records behind each "
                        "attempt's counts, instead of the counts alone."
                    ),
                },
                "execution_run_id": {
                    "type": "string",
                    "description": (
                        "Executions view: return only this execution run, still scoped to "
                        "the running strategy."
                    ),
                },
            },
        },
    )
)
