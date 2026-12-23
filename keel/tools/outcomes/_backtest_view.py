"""The derived backtest `view` — one owner, four consumers.

The twin of `_strategy_view.build_view()` for the backtest-shaped tools
(`keel_backtest_run`, `keel_backtest_watch`, `keel_backtest_summarize`).
One pure function turns the `GET /v1/backtests/{id}` detail dict those
tools already hold into the block the card draws, the text host relays,
the CLI prints and the tests read
(`RENDER-CADENCE-BUILD.md` §2.1, Q-1688).

Two rules this module lives by, both inherited from the strategy view:

* **Registry nouns and formatted numbers only.** No ids, no engine
  names, no commit hashes, no raw ISO stamps anywhere in the markdown —
  a reader sees "Simple Momentum (ROC 20) v3", never `btr_…` or
  `2026-09-22T00:00:00Z`.
* **`metrics` is the ONE owner of key names and signs on the wire.**
  Values are copied verbatim from the worker's stored metrics (the
  one-computation-owner rule: this module never recomputes a
  measurement); only the KEY and the SIGN are normalised, so every
  consumer reads `view.metrics.trades` and `view.metrics.carry` rather
  than re-deriving `total_trades` / `num_trades` /
  `funding_attribution` for itself. A missing metric is ABSENT — the
  card draws an em dash and keeps its tile, which is honest; a zero
  would not be.

**The curve is NOT here.** Exactly one copy of the compact curve rides
each envelope, at the TOP level, where the card already reads it. The
design said the view carried it "by reference"; JSON has no references,
and two copies is ~14 KB per run.
"""

from __future__ import annotations

import logging
import math
import re
import threading
from contextvars import ContextVar
from datetime import date, timedelta
from typing import Any

from keel.api_path import seg

from ._base import election_key


logger = logging.getLogger(__name__)


__all__ = [
    "KIND_BACKTEST",
    "NET_OF",
    "NET_OF_WITHOUT_CARRY",
    "MIXED_ERA_LINE",
    "attach_run_config",
    "build_backtest_view",
    "cost_model_block",
    "effective_backtest_config",
    "era_metrics",
    "funding_was_modelled",
    "net_of_for",
    "config_from_source",
    "basket_block",
    "exposure_block",
    "sides_block",
    "normalized_status",
    "notes_block",
    "PERIOD_GRAINS",
    "align_periods",
    "fetch_periods",
    "periods_markdown",
    "slice_line",
    "view_metrics",
    "signed_drawdown",
    "trade_era",
    "window_block",
]


KIND_BACKTEST = "backtest"

#: What a Keel backtest is net of. STATED, never computed (PLAN §4.5).
#: "carry" rather than "funding": the listed surface's string rules apply
#: to everything it emits, responses included (see `_nudge`).
NET_OF: tuple[str, ...] = ("fees", "slippage", "carry")

#: The same claim for a run that did NOT account for funding. `net_of`
#: is read as a promise — the card prints "net of fees, slippage and
#: carry" under the tiles — so a run the worker marked
#: `funding_included: false` must not make it (Q-1715).
NET_OF_WITHOUT_CARRY: tuple[str, ...] = ("fees", "slippage")


def net_of_for(metrics: Any) -> list[str]:
    """What THIS run's numbers are net of — the one owner of the claim."""
    return list(NET_OF if funding_was_modelled(metrics) else NET_OF_WITHOUT_CARRY)


#: Terminal statuses, and the two that mean the run produced numbers.
_TERMINAL = frozenset({"completed", "failed", "cancelled", "timeout"})
_SUCCESS = frozenset({"completed"})

# ── Measurement eras (trade-metrics spec 01 §4.1–§4.2, Q-2122) ────────
#
# One stored `total_trades` key has held two quantities. The run's
# `trade_model` stamp says which, and it has had three values:
#
#   A  no stamp               — standard trades (every order that reduced or
#                               closed a position, plus each position still
#                               open at the end); win rate, profit factor and
#                               expectancy over closed trades. No positions.
#   B  "position_round_trip"  — the SAME keys hold POSITION numbers, beside
#                               `rebalance_legs` (= resizes) and `turnover`.
#                               No trade count.
#   C  "reducing_order"       — the standard trade keys plus `positions`,
#                               `position_win_rate`, `resizes`, `turnover`,
#                               `avg_holding_duration`.
#
# Any other stamp is "unknown": no trade-family number is read, and a
# warning is logged. `era_metrics` is the ONE place a stored block's trade
# keys are read by era; `view_metrics`, `summary_metrics`, compare's
# blocks and the strategy evidence all read through it. Nothing is
# recomputed (no Era A positions, no Era B trades): "—" means "this run did
# not record it", never 0. The stamp itself is never rendered.

ERA_LEGACY = "A"
ERA_POSITIONS = "B"
ERA_CURRENT = "C"
ERA_UNKNOWN = "unknown"

_ERA_STAMPS = {"position_round_trip": ERA_POSITIONS, "reducing_order": ERA_CURRENT}

#: Every stored key whose meaning the era decides (the read model's sources).
_TRADE_FAMILY: frozenset[str] = frozenset(
    {
        "total_trades",
        "num_trades",
        "trades",
        "closed_trades",
        "open_trades",
        "win_rate",
        "win_rate_pct",
        "profit_factor",
        "expectancy",
        "positions",
        "position_win_rate",
        "position_win_rate_pct",
        "resizes",
        "rebalance_legs",
        "turnover",
        "avg_holding_duration",
        "positions_long",
        "positions_short",
        "flips",
        "pnl_long",
        "pnl_short",
    }
)

#: Per era: the stored trade-family keys it records, and the name each is
#: read under (the §4.2 read model in stored-key spelling). Era B's keys are
#: RENAMED — its `total_trades` is a position count — and its
#: `rebalance_legs` stays readable beside `resizes` (spec 01 §9 L2).
_ERA_KEYS: dict[str, dict[str, tuple[str, ...]]] = {
    ERA_LEGACY: {
        "total_trades": ("total_trades",),
        "num_trades": ("num_trades",),
        "trades": ("trades",),
        "win_rate": ("win_rate",),
        "win_rate_pct": ("win_rate_pct",),
        "profit_factor": ("profit_factor",),
        "expectancy": ("expectancy",),
    },
    ERA_POSITIONS: {
        "total_trades": ("positions",),
        "win_rate": ("position_win_rate",),
        "win_rate_pct": ("position_win_rate_pct",),
        "profit_factor": ("position_profit_factor",),
        "expectancy": ("position_expectancy",),
        "rebalance_legs": ("resizes", "rebalance_legs"),
        "turnover": ("turnover",),
    },
    ERA_CURRENT: {
        "total_trades": ("total_trades",),
        "num_trades": ("num_trades",),
        "trades": ("trades",),
        # The two halves of `total_trades` (R-009); absent on runs before them.
        "closed_trades": ("closed_trades",),
        "open_trades": ("open_trades",),
        "win_rate": ("win_rate",),
        "win_rate_pct": ("win_rate_pct",),
        "profit_factor": ("profit_factor",),
        "expectancy": ("expectancy",),
        "positions": ("positions",),
        "position_win_rate": ("position_win_rate",),
        "position_win_rate_pct": ("position_win_rate_pct",),
        "resizes": ("resizes",),
        "turnover": ("turnover",),
        "avg_holding_duration": ("avg_holding_duration",),
        # The positions split by side (R-003); absent on runs before them.
        "positions_long": ("positions_long",),
        "positions_short": ("positions_short",),
        "flips": ("flips",),
        "pnl_long": ("pnl_long",),
        "pnl_short": ("pnl_short",),
    },
    ERA_UNKNOWN: {},
}


def trade_era(metrics: Any) -> str:
    """`"A"` / `"B"` / `"C"` / `"unknown"` for a run's stored metrics.

    The stamp decides, never a date (spec 01 §6.3). An absent or null stamp
    is Era A; a stamp this build does not know is `"unknown"` and is logged.
    """
    stamp = metrics.get("trade_model") if isinstance(metrics, dict) else None
    if stamp is None:
        return ERA_LEGACY
    era = _ERA_STAMPS.get(stamp) if isinstance(stamp, str) else None
    if era is None:
        logger.warning("unknown trade_model stamp %r: no trade or win-rate number is shown", stamp)
        return ERA_UNKNOWN
    return era


def era_metrics(metrics: Any) -> dict[str, Any]:
    """A copy of a stored metrics block with its trade keys read by era.

    Keys outside the trade family pass through untouched (including the
    stamp — callers choose what they render). Trade-family keys are kept,
    renamed (Era B: `total_trades` → `positions`, `win_rate` →
    `position_win_rate`, `profit_factor` → `position_profit_factor`,
    `expectancy` → `position_expectancy`, `rebalance_legs` → `resizes`) or
    dropped when the era does not record them. An unknown era keeps none.
    """
    if not isinstance(metrics, dict):
        return {}
    keys = _ERA_KEYS[trade_era(metrics)]
    out: dict[str, Any] = {}
    for key, value in metrics.items():
        if key not in _TRADE_FAMILY:
            out[key] = value
            continue
        for name in keys.get(key, ()):
            out[name] = value
    return out


#: What the view says under a run's counts, by era (spec 01 §6.2 — founder
#: sign-off 1, §10.4). Era C and an unknown era carry none.
COUNT_BASIS: dict[str, str] = {
    ERA_LEGACY: "Positions are not recorded for this run.",
    ERA_POSITIONS: "This run counted positions, not trades; its trade count is not recorded.",
}

#: One line under a run's counts when its win rate is not measured, and why
#: (R-009). Only then: a run whose win rate is a number carries neither.
NO_TRADES_LINE = "No trades in this window."
NO_CLOSED_TRADE_LINE = "No trade closed in this window, so win rate is not measured."


def win_rate_note(metrics: Any) -> str | None:
    """Why `view.metrics` has no win rate, or None when it has one.

    `metrics` is `view.metrics`. A run with no trades says so; a run with
    trades and no win rate held them all to the window's end (current runs
    say so with `closed_trades == 0`; older runs, which do not record it,
    have no other reason for a null win rate over closed trades).
    """
    metrics = metrics if isinstance(metrics, dict) else {}
    trades = _number(metrics.get("trades"))
    if trades is None:
        return None
    if trades == 0:
        return NO_TRADES_LINE
    if _number(metrics.get("win_rate_pct")) is not None:
        return None
    closed = _number(metrics.get("closed_trades"))
    return NO_CLOSED_TRADE_LINE if closed is None or closed == 0 else None


def _level1_measures_on() -> bool:
    """Level 1 is on for this caller and its service lists ``measures`` (lane D1's switch)."""
    from ._toolsets import level1_on

    return level1_on("measures")


def counts_line(metrics: Any) -> str | None:
    """Each rate beside the count of its own population (Q-9650, X14), or None.

    ``metrics`` is ``view.metrics``. The headline win rate is over closed TRADES; the position win rate is over
    closed POSITIONS; the position count also holds the positions still open at the end. Read from the served
    counts only: nothing is subtracted from anything. Level 1 only (the card is today's with it off).
    """
    metrics = metrics if isinstance(metrics, dict) else {}
    parts: list[str] = []
    rate = _number(metrics.get("win_rate_pct"))
    trades = _number(metrics.get("trades"))
    if rate is not None and trades is not None:
        # W4 (QD-112): "of 10008 trades" read as the closed count; the total says "in all", with separators.
        parts.append(
            f"win rate {_fixed(rate, 1, '%')} over closed trades ({_count_words(trades)} trades in all)"
        )
    position_rate = _number(metrics.get("position_win_rate_pct"))
    positions = _number(metrics.get("positions"))
    if position_rate is not None and positions is not None:
        clause = (
            f"position win rate {_fixed(position_rate, 1, '%')} over closed positions "
            f"({_count_words(positions)} positions in all"
        )
        still_open = _number(metrics.get("open_trades"))
        if still_open is not None:
            clause += f", {_count_words(still_open)} still open at the end"
        parts.append(clause + ")")
    if not parts:
        return None
    line = "; ".join(parts) + "."
    return line[0].upper() + line[1:]


#: Added once to a comparison whose runs come from different eras (§6.2).
MIXED_ERA_LINE = "Runs from different measurement eras: '—' marks a count that run did not record."


#: The worker writes several spellings for one measurement. This map is
#: the ONLY place they are reconciled — `view.metrics` keys are the wire
#: contract, and `summary_metrics` / `metrics_raw` keep the worker's own
#: spellings for the model and for older callers — except the drawdown,
#: which `summary_metrics` states once, signed, via `signed_drawdown`
#: (Q-1805); only `metrics_raw` is verbatim. The trade keys are read
#: through `era_metrics` first, so a key here only ever names one quantity.
_METRIC_SOURCES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("sharpe", ("sharpe", "sharpe_ratio")),
    ("total_return_pct", ("total_return_pct", "total_return")),
    ("max_drawdown_pct", ("max_drawdown_pct", "max_drawdown")),
    # The standard trade count (spec 01 §3): every order that reduced or
    # closed a position, plus each position still open at the end — the
    # number the app's Trades tile quotes. It was keyed and labelled
    # "fills" here, which it is not (Q-1746). The view's labels say "Trades"
    # (founder ruling 2026-09-24, Q-1906); "trades" stays a banned token in
    # LISTED tool copy (descriptions/schemas), which therefore names no
    # count word at all. The runtime key is `trades` (2026-09-25): it is
    # result data, not listed copy.
    ("trades", ("total_trades", "num_trades", "trades")),
    # trades == closed_trades + open_trades; the win rate reads the closed.
    ("closed_trades", ("closed_trades",)),
    ("open_trades", ("open_trades",)),
    ("win_rate_pct", ("win_rate_pct", "win_rate")),
    ("positions", ("positions",)),
    ("position_win_rate_pct", ("position_win_rate_pct", "position_win_rate")),
    ("resizes", ("resizes",)),
    # The positions split by side (R-003): long + short == positions.
    ("positions_long", ("positions_long",)),
    ("positions_short", ("positions_short",)),
    ("flips", ("flips",)),
    ("pnl_long", ("pnl_long",)),
    ("pnl_short", ("pnl_short",)),
    ("turnover", ("turnover",)),
    ("avg_holding", ("avg_holding_duration",)),
    ("sortino", ("sortino", "sortino_ratio")),
    ("calmar", ("calmar", "calmar_ratio")),
    ("profit_factor", ("profit_factor",)),
    ("position_profit_factor", ("position_profit_factor",)),
    ("fees_paid", ("total_fees_paid", "fees_paid")),
    ("carry", ("funding_attribution", "carry")),
)

#: The four headline tiles — the Keel app's first four stat cards, in its
#: order and with its labels (founder ruling 2026-09-22, Q-1746). The
#: envelope OWNS the labels (`view.tiles`), so the card and the markdown
#: render one list instead of each keeping its own.
HEADLINE_TILES: tuple[tuple[str, str], ...] = (
    ("total_return_pct", "Return"),
    ("max_drawdown_pct", "Max drawdown"),
    ("sharpe", "Sharpe"),
    ("win_rate_pct", "Win rate"),
)

#: An Era B run's fourth tile: its stored win rate is over POSITIONS, so
#: it is labelled so (spec 01 §6.2) — never "Win rate".
POSITIONS_HEADLINE_TILES: tuple[tuple[str, str], ...] = HEADLINE_TILES[:3] + (
    ("position_win_rate_pct", "Position win rate"),
)

#: Everything else, behind "+N more" (`view.more_tiles`), labelled as the
#: app's metrics table labels them (spec 01 §6.2). "Trades" is the app's
#: word for the standard count (founder ruling 2026-09-24, Q-1906: never
#: "round trips"); "Positions" counts entries through to exits. A run
#: lists only the tiles its era recorded (`era_metrics`), so an Era A run
#: shows no Positions and an Era B run no Trades.
MORE_TILES: tuple[tuple[str, str], ...] = (
    ("trades", "Trades"),
    ("positions", "Positions"),
    ("position_win_rate_pct", "Position win rate"),
    ("resizes", "Resizes"),
    ("turnover", "Turnover (× capital)"),
    ("avg_holding", "Avg holding time"),
    ("sortino", "Sortino"),
    ("calmar", "Calmar"),
    ("profit_factor", "Profit factor"),
    ("position_profit_factor", "Profit factor (per position)"),
    ("fees_paid", "Fees paid"),
)


def count_label(key: str = "trades") -> str:
    """A count's word in running text (`1,761 trades`, `53 positions`) —
    its `MORE_TILES` label, lower-cased, so every surface says one word
    (Q-1906)."""
    return dict(MORE_TILES)[key].lower()


#: The word a card draws when the full label does not fit its tile (Q-1799)
#: — "MAX DRAWDOWN" cut to "MAX DRAWDO…" at 481 px. Server-owned like the
#: label itself; a label that always fits has no short form.
SHORT_LABELS: dict[str, str] = {
    "max_drawdown_pct": "Max DD",
    "turnover": "Turnover",
}

#: The numbers the evidence layout can draw, in reading order.
EVIDENCE_METRIC_KEYS: tuple[str, ...] = tuple(k for k, _ in HEADLINE_TILES) + tuple(
    k for k, _ in MORE_TILES
)

#: One minus, everywhere (U+2212) — the card system's number rule.
MINUS = "−"

#: An en dash separates the two ends of a window.
_RANGE_DASH = "–"

#: A failed run's message is a receipt line, not a stack trace.
MAX_ERROR_CHARS = 120

_MONTHS = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)


# ── Values ────────────────────────────────────────────────────────────


def _number(value: Any) -> float | None:
    """The value as a number, or None — booleans are never numbers."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _fixed(value: Any, digits: int, suffix: str = "") -> str:
    """`26.0%` · `0.60` — a number at a fixed precision, unsigned, one minus.

    The ONE unsigned renderer. `_plain` stood beside it doing the same
    job with `.rstrip("0").rstrip(".")` on the end, which is how a Sharpe
    of 0.60 reached staging as `0.6` beside `0.82` — a column a reader
    cannot compare down, and a divergence from the card, whose
    `fmt.ratio` has always been a bare `toFixed(dp)` (Q-1710).
    """
    number = _number(value)
    if number is None:
        return "—"
    text = f"{number:.{digits}f}"
    if text.startswith("-"):
        text = MINUS + text[1:]
    return text + suffix


def _signed(value: Any, digits: int, suffix: str = "") -> str:
    """`+60.5%` / `−43.4%` — the sign is a glyph, never only a colour."""
    number = _number(value)
    if number is None:
        return "—"
    text = f"{number:.{digits}f}"
    if text.startswith("-"):
        return MINUS + text[1:] + suffix
    return "+" + text + suffix


def _count(value: Any) -> str:
    """`1,761` — a count with its thousands separator."""
    number = _number(value)
    if number is None:
        return "—"
    return f"{int(round(number)):,}"


def _parse_date(value: Any) -> date | None:
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def window_block(start: Any, end: Any, served: Any = None) -> dict[str, Any]:
    """`{"start": "2024-08-15", "end": "2026-09-22"}` — the ONE owner.

    `view.window` is a DATE pair (BUILD §2.1, §2.2). keel-api answers
    `start_date` / `end_date` as `"2024-07-27 00:00:00+00:00"` — a
    midnight datetime, space-separated, which is not even ISO-8601, so
    `date.fromisoformat` raises on it and `Date.parse` is left to a
    renderer's goodwill (Q-1709). Normalised here so the card, the
    markdown and the receipt cannot disagree about the shape.

    A value that is not a date at all becomes `None`, which is what every
    consumer already renders for a missing window (`_day` draws an em
    dash, `_window_span` returns nothing) — a wire shape the contract
    forbids is not passed through for a renderer to trip over.
    """
    parsed_start, parsed_end = _parse_date(start), _parse_date(end)
    block: dict[str, Any] = {
        "start": parsed_start.isoformat() if parsed_start else None,
        "end": parsed_end.isoformat() if parsed_end else None,
    }
    # The additive keys (spec 03 §2.5, R-3): `end` KEEPS its exclusive
    # meaning; `last_bar` is the last covered day — the served
    # `window.ran.last_bar` when the read carries it, else the exclusive end
    # minus one day (windows are midnight-pinned; the server's own
    # pre-completion rule, so an older keel-api prints what a new one would).
    ran = served.get("ran") if isinstance(served, dict) else None
    ran = ran if isinstance(ran, dict) else {}
    last_bar = _parse_date(ran.get("last_bar"))
    if last_bar is None and parsed_end is not None:
        last_bar = parsed_end - timedelta(days=1)
    if last_bar is not None and parsed_start is not None and last_bar >= parsed_start:
        block["last_bar"] = last_bar.isoformat()
        days = ran.get("days")
        block["days"] = (
            days
            if isinstance(days, int) and not isinstance(days, bool)
            else (last_bar - parsed_start).days + 1
        )
    if isinstance(served, dict):
        warmup = served.get("warmup_bars")
        if isinstance(warmup, int) and not isinstance(warmup, bool):
            block["warmup_bars"] = warmup
        chart_start = _parse_date(served.get("chart_start"))
        if chart_start is not None:
            block["chart_start"] = chart_start.isoformat()
    return block


def _day(value: Any) -> str:
    """`Aug 15, 2024` — a formatted date, never a raw stamp."""
    parsed = _parse_date(value)
    if parsed is None:
        return "—"
    return f"{_MONTHS[parsed.month - 1]} {parsed.day}, {parsed.year}"


def window_last_day(window: Any) -> date | None:
    """The day a window's prose ENDS on — the ONE owner of window display
    dates (spec 03 §2.5): the last covered day, never the exclusive `end`.

    The served `last_bar` when the block carries it, else the exclusive
    `end` minus one day (windows are midnight-pinned). Every sentence that
    names where a run's window ends — the card's range, compare's window
    notes (Q-1903: "v1 ends Sep 24" beside a card reading "Sep 23") —
    reads its date here, so no surface can print the exclusive bound.
    """
    if not isinstance(window, dict):
        return None
    last = _parse_date(window.get("last_bar"))
    if last is not None:
        return last
    end = _parse_date(window.get("end"))
    return end - timedelta(days=1) if end is not None else None


def _window_line(window: dict) -> str | None:
    """`Jul 27, 2024 – Sep 22, 2026` — the ONE display rule (spec 03 §2.5):
    a range ends on its last covered day (`window_last_day`)."""
    start = window.get("start")
    last = window_last_day(window)
    if not start or last is None:
        return None
    return f"{_day(start)} {_RANGE_DASH} {_day(last.isoformat())}"


def _window_span(window: dict) -> str | None:
    """`2.1 years` · `7 months` · `12 days` — how long the run covers."""
    start, end = _parse_date(window.get("start")), _parse_date(window.get("end"))
    if start is None or end is None:
        return None
    days = window.get("days")
    if not isinstance(days, int) or isinstance(days, bool):
        days = (end - start).days
    if days < 0:
        return None
    return _span_words(days)


def _count_words(value: float) -> str:
    """`10,008` — a count with thousands separators, never in exponent form (W4, QD-112)."""
    return f"{int(value):,}" if float(value).is_integer() else f"{value:,}"


def _span_words(days: int) -> str:
    """The card's one rule (``fmtDuration`` in the card adapters; W1, QD-112): under 60 days in days, under 24
    months in months, else years to one decimal with a whole number bare (`2 years`, `2.1 years`). The text said
    "1.0 years" for a run the card called "12 months" (E4)."""
    if days >= 60:
        months = math.floor(days / 30.4375 + 0.5)
        if months < 24:
            return f"{months} months"
        years = f"{math.floor(days / 365.25 * 10 + 0.5) / 10:.1f}"
        return f"{years.removesuffix('.0')} years"
    return f"{days} day" + ("" if days == 1 else "s")


# ── Windows across a set of runs (Q-1802) ─────────────────────────────
#
# The ONE owner of what a comparison says when its runs do not cover the
# same dates. It used to be a pairwise tuple test that printed keel-api's
# raw stamps in A/B wording — "Periods differ (A: 2024-07-27 00:00:00+00:00
# ..2026-09-23 00:00:00+00:00, B: …) — absolute metrics are not directly
# comparable." — for two runs one UTC midnight apart: the default window
# ends at today UTC (half-open), so a run submitted after 00:00Z has one
# more complete day than its sibling. A one-day tail on a two-year window
# is a note; a window that starts five months later is a warning.

#: A difference is a NOTE — not a warning — only when BOTH hold: every run
#: shares at least this fraction of its own span with the common window,
#: and no edge (start or end) moves by more than `WINDOW_NOTE_MAX_EDGE_DAYS`.
#: The second bound keeps a short window honest: 5 days off a 30-day run is
#: 83% overlap and fails the first; 7 days off a 2-year run is 99% and still
#: a note, because the metrics are dominated by the shared 99%.
WINDOW_NOTE_MIN_OVERLAP = 0.98
WINDOW_NOTE_MAX_EDGE_DAYS = 7


def _names(labels: list[str]) -> str:
    """`v5` · `v5 and v6` · `v5, v6 and v7` — runs named in prose."""
    if len(labels) <= 1:
        return "".join(labels)
    return ", ".join(labels[:-1]) + " and " + labels[-1]


def _gap_words(days: int) -> str:
    """How far one edge moved: `1 day`, `12 days`, `5 months`, `2.2 years` (the card's rule, :func:`_span_words`)."""
    return _span_words(days)


def _pct_share(share: float) -> str:
    """`99.9%` — one decimal, capped at 99.9 so a window that is not
    identical never reads 100.0%."""
    return f"{min(round(share * 100, 1), 99.9):.1f}%"


#: How to put variants on one window (Q-2422, founder-approved 2026-10-04):
#: the ONE approach sentence, in `keel_backtest_run`'s description and in
#: `compare_windows`' different-windows warning. Facts only: windows default
#: by clock (keel-api `default_window_days`), a run's `same window:` pair
#: re-runs its window, and a start before the data is moved and named
#: (keel-api `resolve_effective_window`). `{pair}` is "" or " (v1:
#: start_date=… end_date=…)" — compare names the first run's exact pair.
WINDOW_APPROACH_TEMPLATE = (
    "Windows default by clock (shorter on fine clocks). Variants (another clock, parameters or "
    "universe) compare over one window when each carries the first run's start_date and "
    "end_date{pair}; a finer clock may take longer, and a start before its data "
    "is moved and named."
)
WINDOW_APPROACH_TEXT = WINDOW_APPROACH_TEMPLATE.format(pair="")


def compare_windows(windows: list[dict], labels: list[str]) -> dict | None:
    """What a set of run windows says about the comparison, or None.

    `windows` are `window_block` pairs, `labels` the run labels, both in
    the caller's order (the baseline first). None when every window is
    the same. Otherwise::

        {"severity": "note" | "warning",
         "sentence": "Windows differ by 1 day at the end — v1 ends …",
         "card_line": "Windows differ — v1 ends …",     # the person's words
         "overlap": {"start": "…", "end": "…"} | None,   # the common window
         "overlap_pct": 99.87}                            # min share, 0–100

    The sentence names which runs cover what, in the cards' date format
    (`_day`), never a raw stamp and never A/B. It does NOT recompute any
    metric on the common window: every metric is copied from its run
    (one computation owner), so the sentence says which window each run's
    numbers cover instead.

    `sentence` is the AGENT's: a material difference ends with the approach
    (Q-2422), the run tool's parameter names and the first run's exact pair.
    `card_line` is the PERSON's, what the compare card draws (Q-10930):
    which runs cover which dates, never a parameter name or an instruction.
    Where the sentence says nothing the person should not read, the two are
    the same string.
    """
    parsed = [(_parse_date(w.get("start")), _parse_date(w.get("end"))) for w in windows]
    if len(set(parsed)) <= 1:
        return None
    if any(s is None or e is None or e <= s for s, e in parsed):
        missing = [label for label, (s, e) in zip(labels, parsed) if s is None or e is None]
        who = _names(missing) if missing else "one or more runs"
        sentence = (
            f"Windows could not be compared — {who} carries no usable window; "
            "check each run's dates before comparing return, drawdown or fees."
        )
        return {
            "severity": "warning",
            "sentence": sentence,
            "card_line": sentence,
            "overlap": None,
            "overlap_pct": None,
        }

    common_start = max(s for s, _ in parsed)
    common_end = min(e for _, e in parsed)
    overlap_days = max(0, (common_end - common_start).days)
    share = min(overlap_days / (e - s).days for s, e in parsed)
    start_gap = (max(s for s, _ in parsed) - min(s for s, _ in parsed)).days
    end_gap = (max(e for _, e in parsed) - min(e for _, e in parsed)).days

    # Runs grouped by window, in first-seen order (the baseline's group first).
    # Each group keeps its first run's window block: an end is printed
    # through `window_last_day` — the last covered day, as on the cards.
    groups: list[tuple[tuple[date, date], dict, list[str]]] = []
    for label, key, block in zip(labels, parsed, windows):
        for seen, _, names in groups:
            if seen == key:
                names.append(label)
                break
        else:
            groups.append((key, block, [label]))

    def describe(key: tuple[date, date], block: dict, names: list[str]) -> str:
        s = "s" if len(names) == 1 else ""
        who = _names(names)
        shown = {"start": key[0].isoformat(), "end": key[1].isoformat()}
        if _parse_date(block.get("last_bar")) is not None:
            shown["last_bar"] = block["last_bar"]
        if start_gap and end_gap:
            return f"{who} cover{s} {_window_line(shown)}"
        if end_gap:
            last = window_last_day(shown)
            return f"{who} end{s} {_day(last.isoformat() if last else None)}"
        return f"{who} start{s} {_day(key[0].isoformat())}"

    runs = "; ".join(describe(key, block, names) for key, block, names in groups)
    # The approach, naming the FIRST run's exact pair (Q-2422): its served
    # start and exclusive end, copied — the run tool's own input semantics.
    first_start, first_end = parsed[0]
    approach = WINDOW_APPROACH_TEMPLATE.format(
        pair=(
            f" ({labels[0]}: start_date={first_start.isoformat()} end_date={first_end.isoformat()})"
        )
    )
    if overlap_days == 0:
        return {
            "severity": "warning",
            "sentence": (
                f"Windows do not overlap — {runs}. Every metric describes a different "
                f"period, so these runs are not comparable on it. {approach}"
            ),
            "card_line": f"Windows do not overlap — {runs}.",
            "overlap": None,
            "overlap_pct": 0.0,
        }

    edges = [
        f"{_gap_words(gap)} at the {edge}"
        for gap, edge in ((start_gap, "start"), (end_gap, "end"))
        if gap
    ]
    pct = _pct_share(share)
    note = share >= WINDOW_NOTE_MIN_OVERLAP and max(start_gap, end_gap) <= WINDOW_NOTE_MAX_EDGE_DAYS
    if note:
        tail = f"{pct} overlap, too small to change the comparison."
    else:
        tail = f"{pct} overlap: return, drawdown and fee totals cover different periods. {approach}"
    sentence = f"Windows differ by {' and '.join(edges)} — {runs}. {tail}"
    return {
        "severity": "note" if note else "warning",
        "sentence": sentence,
        "card_line": sentence if note else f"Windows differ — {runs}.",
        "overlap": {"start": common_start.isoformat(), "end": common_end.isoformat()},
        "overlap_pct": round(share * 100, 2),
    }


# ── The detail dict, projected ────────────────────────────────────────


def normalized_status(detail: Any) -> str:
    """The five statuses the view speaks, from whatever the API said.

    The API answers `COMPLETED` / `succeeded` / `RUNNING` in a mix of
    cases and two spellings for success; every consumer of the view
    compares against ONE vocabulary.
    """
    raw = ""
    if isinstance(detail, dict):
        raw = str(detail.get("status") or "").lower()
    if raw == "succeeded":
        return "completed"
    if raw in ("completed", "failed", "cancelled", "canceled", "running", "queued"):
        return "cancelled" if raw == "canceled" else raw
    return raw or "unknown"


def funding_was_modelled(metrics: Any) -> bool:
    """Whether this run accounted for funding — the ONE reading of the flag.

    `False` ONLY on the worker's explicit `funding_included: false`.
    An ABSENT flag leaves the standing claim: it predates the key, and
    treating silence as "not modelled" would withdraw a true statement
    from every older envelope (silence is not evidence, in either
    direction — see `net_of` below for the half that matters).
    """
    if not isinstance(metrics, dict):
        return True
    return metrics.get("funding_included") is not False


def _carry(metrics: dict) -> Any:
    """The run's carry P&L in account currency, signed: negative = paid.

    The card draws this tile with `F.money`, so `carry` is MONEY — and
    the only money-denominated funding figure the worker writes is
    `metrics.funding.cumulative_funding`, which is a COST magnitude
    (positive when the strategy paid funding away). Its sign is proven
    against the stored library runs, where
    `funding_return_pct == -cumulative_funding / 100` holds on every
    one, in both directions:

        momentum-hyperliquid   cumulative 1456.52  → return_pct −14.57
        funding-carry          cumulative −4777.88 → return_pct +47.78

    so the signed contribution is the negation. Until Q-1707's sibling
    Q-1715 this key's only source was `funding_attribution`, which
    NOTHING in the platform has ever written (the 2026-08-19 cohort
    analysis found the same thing), so the Carry tile had never drawn
    from a real envelope while the receipt line beneath it claimed the
    numbers were net of carry.

    NOT `funding.funding_boost_pct` (−23.71 here) and NOT
    `funding.funding_return_pct` (−17.73): those are the app's "Funding
    Carry" in points of RETURN and funding as a percent of INITIAL
    capital. Three different quantities; this is the one whose unit
    matches the tile.
    """
    if not funding_was_modelled(metrics):
        return None
    for source in ("funding_attribution", "carry"):
        if metrics.get(source) is not None:
            return metrics[source]
    funding = metrics.get("funding")
    if not isinstance(funding, dict):
        return None
    cumulative = _number(funding.get("cumulative_funding"))
    return None if cumulative is None else -cumulative


def carry_line(metrics: Any) -> str | None:
    """Q-10632: the run's carry in words, from ``view.metrics.carry`` (P&L sign: plus when the strategy received
    funding, minus when it paid). ``metrics_raw.funding.cumulative_funding`` holds the same money with the other sign
    (a cost), so a bare ``carry: 3239.88`` beside ``cumulative_funding: -3239.88`` read as either (L4-C3 Sonnet could
    not tell the person whether carry was income). ``None`` when the run modelled no carry."""
    carry = _number((metrics or {}).get("carry")) if isinstance(metrics, dict) else None
    if carry is None:
        return None
    if carry > 0:
        said = f"Carry received ${carry:,.2f}: funding paid to the strategy"
    elif carry < 0:
        said = f"Carry paid ${-carry:,.2f}: funding the strategy paid"
    else:
        return "No carry paid or received."
    return f"{said}, counted in the return."


def view_metrics(metrics: Any) -> dict[str, Any]:
    """`view.metrics` — the wire's key names, the worker's values.

    Copied verbatim except for two SIGNS, both of which the worker
    writes in a convention the view states once so no consumer has to
    guess: max drawdown (`max_drawdown: 43.4` and `max_drawdown_pct:
    -43.4` are the same measurement, always rendered negative-or-zero)
    and carry (see `_carry`). The trade keys are read by era first
    (`era_metrics`): an Era B run's stored count arrives as `positions`.
    """
    if not isinstance(metrics, dict):
        return {}
    read = era_metrics(metrics)
    out: dict[str, Any] = {}
    for key, sources in _METRIC_SOURCES:
        for source in sources:
            if source in read and read[source] is not None:
                out[key] = read[source]
                break
    drawdown = _number(out.get("max_drawdown_pct"))
    if drawdown is not None and drawdown > 0:
        out["max_drawdown_pct"] = -drawdown
    carry = _carry(metrics)
    if carry is not None:
        out["carry"] = carry
    else:
        out.pop("carry", None)
    # The headline Sharpe is the full-window `sharpe_ratio` (Q-1991), by the
    # same rule as the app's tearsheet and cards and the chat payload, so no
    # two surfaces quote different Sharpes for one run (Q-1746). The
    # warm-up-trimmed `sharpe_ratio_active` is not headlined: its trim count
    # cannot tell warm-up from a decision to stay flat.
    return out


def exposure_block(metrics: Any) -> dict | None:
    """How much of the window held positions, from the run's own metrics.

    The worker stamps ``metrics.exposure`` (Q-1993: ``bars_held``,
    ``n_bars``, ``first_position_at``, ``last_position_at``) on every new
    run; this copies it verbatim and adds ``line``, the SAME sentence the
    app's run page shows (``keel-app ExposureLine.tsx``):
    ``Held positions on 6 of 25 bars · first position Sep 20, 2026``.
    ``None`` when the run carries no such fact (runs before the stamp are
    not backfilled) — absent, never a guess. No warm-up reading, threshold
    or judgement: the numbers are the reader's.

    ``gross_mean`` / ``gross_max`` (Q-2502) are the MEASURED gross leverage
    of the simulated book on its held bars, ``Σ|position × price| / equity``
    — how big the book actually ran, whatever sized or capped it — and add
    ``· gross on held bars avg 0.30×, max 1.00×`` to the line. Runs stamped
    before them carry neither, and the line then says nothing about size.

    ``bars_net_long`` / ``bars_net_short`` (Q-2580) split the held bars by
    the sign of the book's net notional and add ``· net long 120, net short
    0`` right after the held count — the one place a run states which way it
    leaned (a "short" that held only longs read as a winning short). Both or
    neither; runs stamped before them carry neither and the clause is absent.
    """
    raw = metrics.get("exposure") if isinstance(metrics, dict) else None
    if not isinstance(raw, dict):
        return None
    held, n_bars = raw.get("bars_held"), raw.get("n_bars")
    if not all(isinstance(v, int) and not isinstance(v, bool) for v in (held, n_bars)):
        return None
    if n_bars <= 0:
        return None
    first, last = raw.get("first_position_at"), raw.get("last_position_at")
    line = f"Held positions on {held:,} of {n_bars:,} bars"
    net_long, net_short = raw.get("bars_net_long"), raw.get("bars_net_short")
    has_direction = all(
        isinstance(v, int) and not isinstance(v, bool) for v in (net_long, net_short)
    )
    if has_direction:
        line += f" · net long {net_long:,}, net short {net_short:,}"
    gross_mean, gross_max = _number(raw.get("gross_mean")), _number(raw.get("gross_max"))
    has_gross = gross_mean is not None and gross_max is not None
    if has_gross:
        line += f" · gross on held bars avg {gross_mean:.2f}×, max {gross_max:.2f}×"
    if isinstance(first, str) and _parse_date(first) is not None:
        # A bar is a UTC instant on the run's clock: the date is its UTC day,
        # as the window beside it (the app formats it the same way).
        line += f" · first position {_day(first)}"
    out = {
        "bars_held": held,
        "n_bars": n_bars,
        "first_position_at": first if isinstance(first, str) else None,
        "last_position_at": last if isinstance(last, str) else None,
    }
    if has_gross:
        out["gross_mean"], out["gross_max"] = gross_mean, gross_max
    if has_direction:
        out["bars_net_long"], out["bars_net_short"] = net_long, net_short
    out["line"] = line
    return out


#: The worker's note when the run's markets were not all tradable for the whole run (founder ruling 2026-12-07).
BASKET_PARTIAL = "BASKET_PARTIAL"


def _basket_date(value: Any) -> str | None:
    """``Mon D, YYYY`` for an ISO instant or date, as the note's own sentence reads it."""
    parsed = _parse_date(str(value)[:10]) if value is not None else None
    return _day(parsed.isoformat()) if parsed is not None else None


def _whole_pct(share: float) -> int:
    return int(round(share * 100))


def basket_block(metrics: Any) -> dict | None:
    """The run's ``BASKET_PARTIAL`` note (founder ruling 2026-12-07) with ``line``, or ``None``.

    The worker writes the note on a run whose markets are not all tradable
    for the whole run (``history_notes.basket_partial_note``); it rides
    ``metrics.warnings`` like every asset note. This copies it verbatim and
    adds ``line``, the one line under the headline:
    ``Basket: 30 → 33 of 33 markets tradable · all from Dec 23, 2025 (last
    40% of the run) · rerun from 2025-12-23`` when the full basket trades
    from some day on; ``Basket: at most 32 of 33 markets tradable at once ·
    Mar 2, 2025 – Dec 23, 2025 (30% of the run) · rerun 2025-03-02 to
    2025-12-23`` when it never does. ``rerun`` is the window an agent can
    run (``window.full_basket``). Nothing is re-derived: every number is the
    note's.
    """
    warnings = metrics.get("warnings") if isinstance(metrics, dict) else None
    if not isinstance(warnings, list):
        return None
    note = next(
        (w for w in warnings if isinstance(w, dict) and w.get("code") == BASKET_PARTIAL), None
    )
    if note is None:
        return None
    rerun = note.get("rerun") if isinstance(note.get("rerun"), dict) else None
    members = _number(note.get("members"))
    if rerun is None or members is None or not rerun.get("start_date") or not rerun.get("end_date"):
        return None
    members = int(members)
    at_start = _number(note.get("tradable_at_start"))
    if note.get("full_from") is not None:
        head = f"{int(at_start)} → " if at_start is not None else ""
        bits = [f"Basket: {head}{members} of {members} markets tradable"]
        when = _basket_date(note["full_from"])
        share = _number(note.get("full_share"))
        clause = f"all from {when}" if when else "all later in the run"
        if share is not None:
            clause += f" (last {_whole_pct(share)}% of the run)"
        bits.append(clause)
        bits.append(f"rerun from {rerun['start_date']}")
    else:
        best = note.get("best_window") if isinstance(note.get("best_window"), dict) else {}
        peak = _number(note.get("max_tradable"))
        if peak is None:
            peak = _number(best.get("tradable"))
        most = f"at most {int(peak)}" if peak is not None else "not all"
        bits = [f"Basket: {most} of {members} markets tradable at once"]
        start, end = _basket_date(rerun["start_date"]), _basket_date(rerun["end_date"])
        share = _number(best.get("share"))
        if start and end:
            span = f"{start} {_RANGE_DASH} {end}"
            if share is not None:
                span += f" ({_whole_pct(share)}% of the run)"
            bits.append(span)
        bits.append(f"rerun {rerun['start_date']} to {rerun['end_date']}")
    out = dict(note)
    out["line"] = " · ".join(bits)
    return out


def _signed_money(value: float) -> str:
    """`+$1,234.50` / `−$50.00` / `$0.00` — the app's `formatCurrency`: the
    sign follows the DISPLAYED value, so an amount that rounds to zero is
    unsigned."""
    text = f"{abs(value):,.2f}"
    if float(text.replace(",", "")) == 0:
        return f"${text}"
    return f"{'+' if value > 0 else MINUS}${text}"


def _plural(n: int, word: str) -> str:
    return f"{n:,} {word}" + ("" if n == 1 else "s")


def sides_block(metrics: Any) -> dict | None:
    """Which way the run's positions went, from the run's own metrics.

    The worker stores ``positions_long`` / ``positions_short`` (they sum to
    ``positions``; a position open at the end counts on its side),
    ``flips`` (positions that ended by switching direction on the same bar,
    each adding one to both sides) and ``pnl_long`` / ``pnl_short`` (each
    side's profit after fees, before funding, open positions marked at the
    last price) on every run since R-003. This copies them and adds
    ``line``, the SAME sentence the app's run page shows (``keel-app
    SideLine.tsx``): ``12 positions: 0 long, 12 short · 0 flips · long P&L
    $0.00, short P&L +$412.10``. ``None`` when the run does not carry the
    counts (older runs are not backfilled) — absent, never 0. A run read
    under an unknown measurement era carries none (``era_metrics``).
    """
    read = era_metrics(metrics)
    longs, shorts, flips = (read.get(k) for k in ("positions_long", "positions_short", "flips"))
    if not all(isinstance(v, int) and not isinstance(v, bool) for v in (longs, shorts, flips)):
        return None
    line = (
        f"{_plural(longs + shorts, 'position')}: {longs:,} long, {shorts:,} short"
        f" · {_plural(flips, 'flip')}"
    )
    out: dict[str, Any] = {"positions_long": longs, "positions_short": shorts, "flips": flips}
    pnl_long, pnl_short = _number(read.get("pnl_long")), _number(read.get("pnl_short"))
    if pnl_long is not None and pnl_short is not None:
        line += f" · long P&L {_signed_money(pnl_long)}, short P&L {_signed_money(pnl_short)}"
        out["pnl_long"], out["pnl_short"] = pnl_long, pnl_short
    out["line"] = line
    return out


def slice_line(block: Any) -> str | None:
    """The `slice:` line: keel-api's summary sentence plus what a slice is.

    Both halves are the server's (`utils/backtest_slice`, the one owner);
    this only joins them.
    """
    if not isinstance(block, dict):
        return None
    summary = block.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        return None
    basis = block.get("basis")
    return f"{summary.strip()} {basis.strip()}" if isinstance(basis, str) else summary.strip()


# ── The period table (Q-2565) ─────────────────────────────────────────
#
# keel-api's `GET /v1/backtests/{id}/periods` is the ONE owner of the
# numbers: `build_periods` partitions the run's bars by UTC calendar month
# or quarter (every bar in the period holding the day it covers, Q-2577)
# from one results.json read, so every row is the run's own bars, each
# period opens at the previous one's close (the bars sum to the run's and
# the rows compound to the run) and max drawdown is within the period;
# `start`/`end` are the covered days of a period's first and last bar, which
# this module never renders. This module COPIES the
# block, aligns several runs' blocks by period label for a comparison, and
# renders the one markdown table every text surface prints — summarize,
# compare, the MCP text block and the CLI — so no surface re-derives a cell.

#: The grains a table can be asked in — keel-api's `PERIOD_GRAINS`.
PERIOD_GRAINS: tuple[str, ...] = ("monthly", "quarterly")

#: Max-drawdown columns ride a comparison table only up to this many runs
#: (beyond it the table is wider than any host frame — `MAX_TABLE_RUNS`'s
#: rule); the return columns always do.
PERIODS_DD_MAX_RUNS = 4


def fetch_periods(client: Any, backtest_id: str, grain: Any) -> dict | None:
    """The run's `periods` block from ONE `/periods` read, or None when the
    server answered no block. Asked for explicitly, so a refusal (a run still
    running, more periods than a table carries) propagates as the result."""
    answer = client.get(f"/v1/backtests/{seg(backtest_id)}/periods", periods=str(grain))
    block = answer.get("periods") if isinstance(answer, dict) else None
    return block if isinstance(block, dict) and isinstance(block.get("rows"), list) else None


def _period_cell(row: Any, key: str) -> Any:
    return row.get(key) if isinstance(row, dict) else None


def align_periods(blocks: list[dict | None], labels: list[str]) -> dict | None:
    """One comparison block from N runs' `periods` blocks, aligned by period
    label: every row carries one value per run (None where that run has no
    such period), in the runs' order; the whole-run row the same way."""
    present = [b for b in blocks if isinstance(b, dict)]
    if not present or len(blocks) != len(labels):
        return None
    grains = {b.get("grain") for b in present}
    grain = grains.pop() if len(grains) == 1 else None
    by_run: list[dict[str, dict]] = [
        {str(r.get("period")): r for r in (b.get("rows") or []) if isinstance(r, dict)}
        if isinstance(b, dict)
        else {}
        for b in blocks
    ]
    periods = sorted({label for rows in by_run for label in rows})

    def column(rows_by_period: list[dict[str, Any] | None], key: str) -> list[Any]:
        return [_period_cell(r, key) for r in rows_by_period]

    rows_out: list[dict[str, Any]] = []
    for period in periods:
        picked = [rows.get(period) for rows in by_run]
        row: dict[str, Any] = {
            "period": period,
            "return_pct": column(picked, "return_pct"),
            "max_drawdown_pct": column(picked, "max_drawdown_pct"),
            "bars": column(picked, "bars"),
        }
        warm = [bool(_period_cell(r, "warmup")) for r in picked]
        if any(warm):
            row["warmup"] = warm
        partial = [bool(_period_cell(r, "partial")) for r in picked]
        if any(partial):
            row["partial"] = partial
        rows_out.append(row)
    whole = [b.get("run") if isinstance(b, dict) else None for b in blocks]
    out: dict[str, Any] = {
        "grain": grain,
        "labels": list(labels),
        "rows": rows_out,
        "run": {
            "return_pct": column(whole, "return_pct"),
            "max_drawdown_pct": column(whole, "max_drawdown_pct"),
            "bars": column(whole, "bars"),
        },
    }
    basis = next((b.get("basis") for b in present if isinstance(b.get("basis"), str)), None)
    if basis:
        out["basis"] = basis
    return out


def _pct_cell(value: Any, *, warmup: bool = False, signed: bool = True) -> str:
    if warmup:
        return "warm-up"
    number = _number(value)
    if number is None:
        return "—"
    return _signed(number, 2, "%") if signed else _fixed(number, 2, "%")


def periods_markdown(block: Any) -> str | None:
    """The period table as GFM — the text every surface prints.

    A single run's block (`rows[].return_pct` a number) renders return, max
    drawdown, positions opened and bars per period; a comparison block
    (`labels` + per-run lists) renders one return column per run and, up to
    `PERIODS_DD_MAX_RUNS` runs, one max-drawdown column per run. A warm-up
    period reads `warm-up` in its number cells; the whole run is the last
    row. Every cell is the server's number — nothing is computed here.
    """
    if not isinstance(block, dict) or not isinstance(block.get("rows"), list):
        return None
    rows = [r for r in block["rows"] if isinstance(r, dict)]
    if not rows:
        return None
    grain = block.get("grain")
    labels = block.get("labels")
    head = f"{grain} periods" if isinstance(grain, str) else "periods"
    basis = block.get("basis")
    lines = [f"{head} — {basis}" if isinstance(basis, str) and basis else head]
    run = block.get("run") if isinstance(block.get("run"), dict) else None
    if isinstance(labels, list) and labels:
        names = [str(label) for label in labels]
        with_dd = len(names) <= PERIODS_DD_MAX_RUNS
        header = [f"{n} return" for n in names] + (
            [f"{n} max DD" for n in names] if with_dd else []
        )
        lines.append("| period | " + " | ".join(header) + " |")
        lines.append("| --- | " + " | ".join(["---:"] * len(header)) + " |")

        def cells(row: dict, period: str) -> str:
            warm = row.get("warmup") if isinstance(row.get("warmup"), list) else []
            ret = row.get("return_pct") if isinstance(row.get("return_pct"), list) else []
            dd = (
                row.get("max_drawdown_pct") if isinstance(row.get("max_drawdown_pct"), list) else []
            )
            out = [
                _pct_cell(
                    ret[i] if i < len(ret) else None,
                    warmup=bool(warm[i]) if i < len(warm) else False,
                )
                for i in range(len(names))
            ]
            if with_dd:
                out += [
                    _pct_cell(
                        dd[i] if i < len(dd) else None,
                        warmup=bool(warm[i]) if i < len(warm) else False,
                        signed=False,
                    )
                    for i in range(len(names))
                ]
            return f"| {period} | " + " | ".join(out) + " |"

        for row in rows:
            lines.append(cells(row, str(row.get("period"))))
        if run:
            lines.append(cells(run, "run"))
        return "\n".join(lines)

    lines.append("| period | return | max DD | positions opened | bars |")
    lines.append("| --- | ---: | ---: | ---: | ---: |")

    def single(row: dict, period: str) -> str:
        warm = bool(row.get("warmup"))
        positions = row.get("positions") if isinstance(row.get("positions"), dict) else {}
        opened = positions.get("opened")
        return (
            f"| {period} | {_pct_cell(row.get('return_pct'), warmup=warm)} | "
            f"{_pct_cell(row.get('max_drawdown_pct'), warmup=warm, signed=False)} | "
            f"{_count(opened) if isinstance(opened, int) else '—'} | "
            f"{_count(row.get('bars')) if isinstance(row.get('bars'), int) else '—'} |"
        )

    for row in rows:
        period = str(row.get("period"))
        if row.get("partial"):
            period += " (part)"
        lines.append(single(row, period))
    if run:
        lines.append(single(run, "run"))
    return "\n".join(lines)


def notes_block(metrics: Any) -> dict | None:
    """``{"non_result": {...}, "assets": [{"code", "message"}, ...]}`` from
    the worker's durable metrics — present only when the run has
    something to say.

    The worker writes both conditionally (`metrics.py`: `non_result`
    only when `derive_non_result` returns one, `warnings` only when the
    executor collected any), so a clean universe over a clean window
    carries NEITHER, and its absence from an envelope is not evidence
    that the path is dead. What WAS dead until Q-1716: this block was
    built only by `keel_backtest_summarize`, while `keel_backtest_run`
    and `keel_backtest_watch` render the same card — which reads
    `env.notes` — so a run with delisted symbols said nothing about them
    on two of its three surfaces.

    ``assets`` keeps the worker's order and shape (``code`` +
    ``message`` per note, e.g. ``SYMBOL_DELISTED``,
    ``SYMBOL_UNAVAILABLE``, ``SYMBOL_ABSENT``, ``SYMBOL_DATA_ENDED``,
    ``DATA_COPY_LAG``). Copied verbatim; nothing is re-derived here.
    """
    if not isinstance(metrics, dict):
        return None
    out: dict = {}
    non_result = metrics.get("non_result")
    if isinstance(non_result, dict) and non_result.get("message"):
        out["non_result"] = non_result
    warnings = metrics.get("warnings")
    if isinstance(warnings, list):
        assets = [w for w in warnings if isinstance(w, dict) and w.get("code") and w.get("message")]
        if assets:
            out["assets"] = assets
    return out or None


def signed_drawdown(metrics: dict[str, Any]) -> dict[str, Any]:
    """A copy of a metrics dict with the max drawdown stated ONCE: ``max_drawdown_pct`` ≤ 0.

    The model-visible metric blocks (`summary_metrics`, compare's
    `performance` rows) use the convention `view.metrics`, the card and
    the text block use: a percent, negative or zero, under a `_pct` name.
    The worker writes `max_drawdown` as an unsigned magnitude (`60.88`), so
    a model reading `summary_metrics` beside a card showing `−60.9%` saw
    two signs for one number (Q-1805). The worker's own spelling survives
    only in `metrics_raw*`, which are its sealed metrics verbatim.
    """
    out = {k: v for k, v in metrics.items() if k != "max_drawdown"}
    value = _number(metrics.get("max_drawdown_pct"))
    if value is None:
        value = _number(metrics.get("max_drawdown"))
    if value is not None:
        out["max_drawdown_pct"] = -abs(value)
    return out


#: How a card formats a metric whose KEY it does not know (2026-09-25): the
#: served card HTML is listed copy under the policy scan, so it names no
#: count key; the envelope says the kind instead.
FORMAT_KINDS: dict[str, str] = {"trades": "count", "positions": "count", "resizes": "count"}


def _tile(key: str, label: str, metrics: dict) -> dict[str, Any]:
    """One tile: the key, the app's label, the raw value, the display."""
    tile = {
        "key": key,
        "label": label,
        "value": metrics.get(key),
        "display": _tile_display(key, metrics),
    }
    if key in FORMAT_KINDS:
        tile["format"] = FORMAT_KINDS[key]
    if key in SHORT_LABELS:
        tile["short_label"] = SHORT_LABELS[key]
    return tile


def _tile_display(key: str, metrics: dict) -> str:
    """The formatted value — the ONE place each tile's number is rendered."""
    if key == "total_return_pct":
        return _signed(metrics.get(key), 1, "%")
    if key in ("max_drawdown_pct", "win_rate_pct", "position_win_rate_pct"):
        return _fixed(metrics.get(key), 1, "%")
    if key in ("trades", "positions", "resizes"):
        return _count(metrics.get(key))
    if key == "avg_holding":
        return _duration(metrics.get(key))
    if key == "turnover":
        return f"{_fixed(metrics.get(key), 1)}x" if key in metrics else "—"
    if key == "fees_paid":
        return _money(metrics.get(key))
    return _fixed(metrics.get(key), 2)


#: Count keys: whole numbers wherever they are shown.
_COUNT_KEYS = frozenset(
    {"round_trips", "total_trades", "trades", "num_trades", "positions", "resizes"}
)


def _duration(value: Any) -> str:
    """`12.2 days` · `5.0 hours` — a stored duration (`"12 days 04:00:00"`,
    the form `max_drawdown_duration` uses), read for a person. A value in
    any other form is shown as stored, and a missing one as an em dash."""
    if not isinstance(value, str) or not value.strip():
        return "—"
    text = value.strip()
    days = 0
    clock = text
    if " day" in text:
        head, _, clock = text.partition(" day")
        clock = clock.lstrip("s").strip()
        try:
            days = int(head)
        except ValueError:
            return text
    parts = clock.split(":") if clock else ["0", "0", "0"]
    try:
        hours, minutes, seconds = (float(p) for p in parts)
    except ValueError:
        return text
    total_hours = days * 24 + hours + minutes / 60 + seconds / 3600
    if total_hours >= 24:
        return f"{total_hours / 24:.1f} days"
    return f"{total_hours:.1f} hours"


def display_number(key: str, value: Any) -> Any:
    """A metric as a NUMBER at the precision `_tile_display` renders it —
    for model-visible JSON that carries numbers, not strings (Q-1877):
    percents and turnover 1 dp, counts whole, fees whole dollars, ratios
    2 dp. Anything that is not a number passes through untouched."""
    number = _number(value)
    if number is None:
        return value
    if key in _COUNT_KEYS:
        return int(round(number))
    if key.endswith("_pct") or key == "turnover":
        return round(number, 1)
    if key in ("fees_paid", "total_fees_paid"):
        return round(number)
    return round(number, 2)


def view_tiles(metrics: dict, era: str = ERA_LEGACY) -> tuple[list[dict], list[dict]]:
    """`(tiles, more_tiles)` — the headline four and the rest, in order.

    A missing headline metric keeps its tile (the card draws an em dash —
    honest); a missing "more" metric is simply not listed, so "+N more"
    counts what the run actually carries. An Era B run's fourth tile is
    its Position win rate (spec 01 §6.2).
    """
    headline = POSITIONS_HEADLINE_TILES if era == ERA_POSITIONS else HEADLINE_TILES
    shown = {key for key, _ in headline}
    tiles = [_tile(key, label, metrics) for key, label in headline]
    more = [
        _tile(key, label, metrics)
        for key, label in MORE_TILES
        if key in metrics and key not in shown
    ]
    return tiles, more


def _error_line(detail: dict) -> str | None:
    """The first line of the run's error, capped — a receipt, not a trace."""
    message = detail.get("error_message")
    if not isinstance(message, str) or not message.strip():
        return None
    first = message.strip().splitlines()[0].strip()
    if len(first) > MAX_ERROR_CHARS:
        first = first[: MAX_ERROR_CHARS - 1].rstrip() + "…"
    return first or None


# ── Markdown ──────────────────────────────────────────────────────────


def _version_words(view: dict) -> str | None:
    """`v3`, or `v3 varied · Period (ROC): 8 → 14` for a run of a variation of v3 (RW-2, round 3b item 3): a run
    of a variation is never labelled as its base version alone."""
    version = view.get("version")
    head = f"v{version}" if version is not None else None
    said = variation_label(view.get("variation"))
    if said is None:
        return head
    return f"{head} {said}" if head else said


def variation_label(variation: Any) -> str | None:
    """`varied · <description>` (or the variation's reference when it has no description) for a run of a
    variation, else None. ``variation`` is the run's own (the submit answer's) or the service's comparable one."""
    if not isinstance(variation, dict) or not variation.get("ref"):
        return None
    return f"{VARIED} · {variation.get('description') or variation['ref']}"


#: The word every label puts between a version and what its variation changed.
VARIED = "varied"


def variation_shown(variation: Any) -> dict | None:
    """``{"ref", "description"}`` of a run's variation, from whichever block carries it, or None."""
    if not isinstance(variation, dict) or not isinstance(variation.get("ref"), str):
        return None
    return {"ref": variation["ref"], "description": variation.get("description")}


def _title(view: dict) -> str:
    name = view.get("name") or "Untitled"
    version = _version_words(view)
    return f"**{name}**" + (f" {version}" if version is not None else "")


def _receipt_markdown(view: dict) -> str:
    """ONE line, plus the link line. A guard counts them."""
    status = view["status"]
    window = _window_line(view.get("window") or {})
    bits = [f"Backtest {_title(view)}"]

    if status in _SUCCESS:
        # The headline tiles, in the app's order and with its labels.
        for tile in view.get("tiles") or []:
            bits.append(f"{tile['label']} {tile['display']}")
        if window:
            bits.append(window)
    elif status == "failed":
        bits.append("failed")
        error = view.get("error")
        if error:
            bits.append(error)
    elif status == "cancelled":
        bits.append("cancelled")
    else:
        # A snapshot, and it says so: no second result ever updates this
        # line, so "still running" without "when checked" would read as a
        # live status the transcript cannot keep.
        bits.append("still running when checked")
        if window:
            bits.append(window)

    lines = [" · ".join(bits)]
    if view.get("url_line"):
        lines.append(str(view["url_line"]))
    return "\n".join(lines) + "\n"


def _evidence_markdown(view: dict) -> str:
    window = view.get("window") or {}

    head = [f"**{view.get('name') or 'Untitled'}**"]
    version = _version_words(view)
    if version is not None:
        head.append(version)
    head.append(str(view["status"]))
    window_line = _window_line(window)
    if window_line:
        head.append(window_line)
    span = _window_span(window)
    if span:
        head.append(span)
    lines = [" · ".join(head)]

    # Line 2: the four headline tiles (the app's first four); line 3: the
    # rest, as the app's metrics table labels them (Q-1746).
    for tiles in (view.get("tiles") or [], view.get("more_tiles") or []):
        if tiles:
            lines.append(" · ".join(f"{t['label']} {t['display']}" for t in tiles))
    # What the counts above are, when the run's era leaves one unrecorded
    # (spec 01 §6.2).
    if view.get("count_basis"):
        lines.append(str(view["count_basis"]))
    if view.get("counts_line"):
        lines.append(str(view["counts_line"]))
    error = view.get("error")
    if error:
        lines.append(error)
    # The PROSE reads the view's own `net_of`, never the constant: the
    # sentence under the numbers and the field a card reads are one
    # claim, and a run that did not model funding must not make it in
    # either place (Q-1715).
    net_of = view.get("net_of") or list(NET_OF)
    lines.append("net of " + ", ".join(net_of[:-1]) + f" and {net_of[-1]}")
    if view.get("carry_line"):
        # Q-10632: which way the carry went, in words, beside the claim that the numbers are net of it.
        lines.append(str(view["carry_line"]))
    if view.get("url_line"):
        lines.append(str(view["url_line"]))
    return "\n".join(lines) + "\n"


# ── The view ──────────────────────────────────────────────────────────


def build_backtest_view(
    detail: Any,
    *,
    size: str = "receipt",
    url: str | None = None,
    curve: Any = None,
    reference: Any = None,
) -> dict | None:
    """The `view` block for one backtest run, or None without a detail.

    `detail` is the `GET /v1/backtests/{id}` dict every backtest tool
    already holds. `size` is `receipt` (a step in a set) or `evidence`
    (the run being discussed) — `present` resolves it (BUILD §2.4).

    `curve` is accepted and DELIBERATELY not stored: the compact curve
    rides the envelope once, at the top level. The parameter exists so a
    caller cannot conclude the view "forgot" it — see the module
    docstring.
    """
    del curve  # one copy per envelope, at the top level (§2.1)
    if not isinstance(detail, dict) or not detail:
        return None

    status = normalized_status(detail)
    window = window_block(detail.get("start_date"), detail.get("end_date"), detail.get("window"))
    view: dict[str, Any] = {
        "kind": KIND_BACKTEST,
        "size": "evidence" if size == "evidence" else "receipt",
        "name": detail.get("strategy_name") or detail.get("name"),
        "version": detail.get("sequence_number"),
        "status": status,
        "window": window,
        "metrics": view_metrics(detail.get("metrics")),
        "net_of": net_of_for(detail.get("metrics")),
        "error": _error_line(detail),
    }
    # A run of a variation (round 3b item 3, RW-2): only a level 1 answer ever sets `variation` on the detail.
    varied = variation_shown(detail.get("variation"))
    if varied is not None:
        view["variation"] = varied
    if status in _SUCCESS:
        era = trade_era(detail.get("metrics"))
        view["tiles"], view["more_tiles"] = view_tiles(view["metrics"], era)
        basis = " ".join(
            line for line in (COUNT_BASIS.get(era), win_rate_note(view["metrics"])) if line
        )
        if basis:
            view["count_basis"] = basis
        counts = counts_line(view["metrics"]) if _level1_measures_on() else None
        if counts:
            view["counts_line"] = counts
        carry = carry_line(view["metrics"])
        if carry:
            view["carry_line"] = carry
        exposure = exposure_block(detail.get("metrics"))
        if exposure is not None:
            # The card's one line (spec 07 §5); the text block's is `exposure:`.
            view["exposure_line"] = exposure["line"]
        sides = sides_block(detail.get("metrics"))
        if sides is not None:
            # Which way the positions went (R-003); the text block's is `sides:`.
            view["sides_line"] = sides["line"]
        if isinstance(reference, dict) and _number(reference.get("ret_pct")) is not None:
            # Spec 03 §2.2: one tile, `BTC hold`, beside the run's own
            # metrics — never a metric of the run (`summary_metrics` gains
            # nothing).
            view["more_tiles"].append(
                {
                    "key": "btc_hold",
                    "label": REFERENCE_LABEL,
                    "value": reference["ret_pct"],
                    "display": _signed(reference["ret_pct"], 1, "%"),
                }
            )
    if url:
        view["url_line"] = f"View in Keel: {url}"
    view.update(election_key(detail.get("id") or detail.get("backtest_id")))
    view["markdown"] = (
        _evidence_markdown(view) if view["size"] == "evidence" else _receipt_markdown(view)
    )
    return view


# ── The run's strategy config (Q-1789) ────────────────────────────────
#
# A backtest result named the run's numbers and window but not WHAT RAN.
# An agent reasoning about the result then advised blind: on claude.ai it
# twice recommended "try a rebalance buffer if it currently rebalances
# every bar" for a version that already had a 20% buffer. The config is
# read from the run's OWN commit (never HEAD — a later save must not
# relabel an old run) and rides as one short line in the text block (the
# model's only channel on claude.ai) and as `view.config`.

#: Pipeline blocks named on the config line before it says "+N more".
MAX_CONFIG_BLOCKS = 6


def _step_name(step: Any) -> str:
    name = getattr(step, "name", None)
    if isinstance(name, str) and name:
        return name
    kind = type(step).__name__
    return kind[:-4] if kind.endswith("Spec") else kind


def config_from_source(source: Any, *, version: Any = None) -> dict | None:
    """`{universe, clock, execution, blocks, line}` for one DSL source.

    Pure. The labels are the strategy view's own (`universe_block`,
    `execution_block`, `clock_label`) over the declaration view the
    change view diffs (`_declarations.declaration_view`) — no second
    vocabulary. A source that does not parse yields None: the line is a
    nicety and never a reason to fail a result.
    """
    if not isinstance(source, str) or not source.strip():
        return None
    try:
        from pipeline_engine.dsl import parse_strategy

        from ._declarations import declaration_view
        from ._strategy_view import clock_label, execution_block, execution_dsl, universe_block

        parsed = parse_strategy(source)
        declared = declaration_view(parsed)
    except Exception:  # noqa: BLE001 — a render nicety never fails a tool call
        return None

    universe = universe_block(declared.get("universe") or None)
    clock = clock_label(declared.get("globals") or None)
    execution = declared.get("execution") or {}
    rebalance = execution.get("rebalance")
    exec_label = (execution_block(execution) or {}).get("label") or "Every bar"
    if rebalance == "buffered":
        extras = [
            str(v) for v in (execution.get("buffer_mode"), execution.get("rebalance_method")) if v
        ]
        if extras:
            exec_label += f" ({', '.join(extras)})"
    steps = list(getattr(getattr(parsed, "pipeline", None), "steps", None) or [])
    blocks = [_step_name(step) for step in steps]

    parts = []
    if universe:
        parts.append(f"universe {universe['label']}")
    if clock:
        parts.append(f"clock {clock}")
    # The declaration as DSL a model can copy (Q-1846) — this line is the
    # text block's `config:`, read by the model and drawn by no card. The
    # human label is the fallback when the registry cannot be read.
    parts.append(execution_dsl(execution) or f"rebalance {exec_label[:1].lower()}{exec_label[1:]}")
    if blocks:
        shown = blocks[:MAX_CONFIG_BLOCKS]
        rest = len(blocks) - len(shown)
        parts.append("pipeline " + " → ".join(shown) + (f" → +{rest} more" if rest > 0 else ""))
    sizing = sizing_clause(steps)
    if sizing:
        parts.append(f"sizing: {sizing}")
    head = f"v{version}: " if version is not None else ""
    out = {
        "universe": universe["label"] if universe else None,
        "clock": clock,
        "execution": {k: v for k, v in execution.items() if v is not None},
        "blocks": blocks,
        "line": head + " · ".join(parts),
    }
    if sizing:
        out["sizing"] = sizing
    return out


# ── The sizing clause (spec 03 §2.7) ──────────────────────────────────
#
# `config:` names universe, clock, execution and blocks — and until now not
# how big the book is, which is what an agent reasoning about a Sharpe or a
# drawdown most needs. The TERMINAL sizer is the last `position_sizer` in
# the pipeline, skipping the cadence/rebalance ops that sit last by
# convention; a cap is a later `risk_manager` among the two below. Values
# come from the parsed source, defaults from the bundled registry — one
# owner. Parameter NAMES are never printed (`target_leverage=` would read as
# leverage the run took); the words are "gross", "per open position",
# "per signal", "capped".

#: Position-sizer ops that set cadence, not size — skipped when finding the
#: terminal sizer.
CADENCE_OPS = frozenset({"WeightCadence", "CalendarRebalance", "EqualWeightRebalancer"})

#: Sizer → `(parameter, template)`; `{v}` is the parameter's value (`:g`), `{pct}` the same value × 100 for a
#: parameter that is a fraction (0.25 is 25%, Q-9646). Each parameter's meaning is the registry's own description.
#: A sizer here whose parameter has no value renders its name alone.
SIZING_TEMPLATES: dict[str, tuple[str | None, str]] = {
    "FixedWeightSizer": ("weight_per_position", "FixedWeightSizer {v}× per open position"),
    "EqualWeightSizer": ("target_leverage", "EqualWeightSizer {v}× gross across held names"),
    "ForecastWeightNormalizer": ("target_leverage", "ForecastWeightNormalizer {v}× gross target"),
    "VolWeightSizer": ("target_leverage", "VolWeightSizer {v}× gross, vol-scaled"),
    "VolTargetWeightConverter": ("pct_target", "VolTargetWeightConverter {pct}% vol target"),
    "EqualWeightAllocator": (None, "EqualWeightAllocator equal weights across selected names"),
    "DynamicEqualWeightAllocator": (
        None,
        "DynamicEqualWeightAllocator equal weights across selected names",
    ),
    "FixedWeightAllocator": (None, "FixedWeightAllocator equal weights across selected names"),
    "ManualWeightAllocator": (None, "ManualWeightAllocator fixed weights per name"),
    "RiskParityAllocator": (None, "RiskParityAllocator risk parity across selected names"),
    "RiskBudgetSizer": (
        "risk_per_position",
        "RiskBudgetSizer {pct}% of capital at risk per position",
    ),
    "StopDistanceRiskSizer": (
        "risk_fraction",
        "StopDistanceRiskSizer {pct}% of equity at risk per position",
    ),
    "BinaryToWeight": ("fixed_weight", "BinaryToWeight {v}× per signal"),
    "BetaHedgeAllocator": ("hedge_ratio", "BetaHedgeAllocator hedge ratio {v}"),
    "MarketLeverageScaler": ("base_leverage", "MarketLeverageScaler {v}× gross, regime-scaled"),
    "MarketRiskScaler": ("base_scale", "MarketRiskScaler {v}× gross, risk-scaled"),
}

#: Cap → `(parameter, suffix)`, formatted as the templates are. A leverage cap is a multiple of equity; a margin
#: cap is a fraction of it, held as maintenance margin (Q-9646): never a leverage.
CAP_PARAMS: dict[str, tuple[str, str]] = {
    "LeverageCap": ("max_leverage", ", capped at {v}× gross"),
    "PortfolioMarginCap": ("hard_limit", ", maintenance margin capped at {pct}% of equity"),
}

#: Sizers whose `{v}× gross` holds only while their own per-name `max_weight`
#: cannot bind: each clips a name to `max_weight` AFTER dividing the target
#: and sends the excess to cash, so with `max_weight` below the target the
#: book holds the target only on bars with enough names open (a "5×" book
#: measured median 1.0×, Q-2502). There the clause names the sizer alone —
#: no gross is claimed; the size the book actually ran is the exposure
#: line's measured gross (`metrics.exposure.gross_mean` / `gross_max`).
MAX_WEIGHT_CLIPPED = frozenset({"EqualWeightSizer", "ForecastWeightNormalizer", "VolWeightSizer"})


def _registry_components() -> dict[str, dict]:
    try:
        from keel.data.registry import _load_json

        components = _load_json("registry.json").get("components")
    except Exception:  # noqa: BLE001 — a render nicety never fails a tool call
        return {}
    if not isinstance(components, list):
        return {}
    return {str(c["name"]): c for c in components if isinstance(c, dict) and c.get("name")}


def _param_value(step: Any, name: str, registry: dict[str, dict]) -> Any:
    params = getattr(step, "params", None)
    if isinstance(params, dict) and params.get(name) is not None:
        return params[name]
    component = registry.get(_step_name(step)) or {}
    for param in component.get("parameters") or []:
        if isinstance(param, dict) and param.get("name") == name:
            return param.get("default")
    return None


def _fmt_g(value: Any) -> str | None:
    number = _number(value)
    return None if number is None else f"{number:g}"


def _fmt_pct(value: Any) -> str | None:
    """A fraction as a percent's number (`0.25` → `25`); `:g` keeps six significant digits, so `0.07` is `7`."""
    number = _number(value)
    return None if number is None else f"{number * 100:g}"


def sizing_clause(steps: Any, registry: dict[str, dict] | None = None) -> str | None:
    """`FixedWeightSizer 0.2× per open position, capped at 2× gross` — or None
    when the pipeline has no position sizer (the line is then unchanged)."""
    registry = _registry_components() if registry is None else registry
    steps = list(steps or [])
    terminal_index = None
    for index, step in enumerate(steps):
        name = _step_name(step)
        category = (registry.get(name) or {}).get("category")
        if category == "position_sizer" and name not in CADENCE_OPS:
            terminal_index = index
    if terminal_index is None:
        return None
    sizer = steps[terminal_index]
    name = _step_name(sizer)
    param, template = SIZING_TEMPLATES.get(name, (None, name))
    if param is None:
        clause = template
    else:
        raw = _param_value(sizer, param, registry)
        value = _fmt_g(raw)
        clause = template.format(v=value, pct=_fmt_pct(raw)) if value is not None else name
        if name in MAX_WEIGHT_CLIPPED and value is not None:
            cap = _number(_param_value(sizer, "max_weight", registry))
            target = _number(_param_value(sizer, param, registry))
            if cap is not None and target is not None and cap < target:
                clause = name
    cap = None
    for step in steps[terminal_index + 1 :]:
        cap_name = _step_name(step)
        if cap_name in CAP_PARAMS:
            cap_param, suffix = CAP_PARAMS[cap_name]
            raw = _param_value(step, cap_param, registry)
            if _fmt_g(raw) is not None:
                cap = suffix.format(v=_fmt_g(raw), pct=_fmt_pct(raw))
    if cap:
        clause += cap
    elif name == "FixedWeightSizer":
        clause += ", uncapped"
    return clause


def run_config(client: Any, detail: Any) -> dict | None:
    """The config of the commit a run ran, or None. Advisory: one read of
    that commit's source; any failure costs the line, nothing more."""
    if not isinstance(detail, dict):
        return None
    strategy_id, commit_id = detail.get("strategy_id"), detail.get("commit_id")
    if not strategy_id or not commit_id:
        return None
    try:
        payload = client.get(f"/v1/strategies/{seg(strategy_id)}/versions/{seg(commit_id)}/source")
    except Exception:  # noqa: BLE001 — a render nicety never fails a tool call
        return None
    source = payload.get("source") if isinstance(payload, dict) else None
    config = config_from_source(source, version=detail.get("sequence_number"))
    said = variation_label(detail.get("variation"))
    if config is not None and said is not None:
        # RW-2: the source read is the base version's; the line says the run varied it, so a value it changed is
        # never read off this line as the run's.
        version = detail.get("sequence_number")
        stem = f"v{version}: " if version is not None else ""
        rest = (
            config["line"][len(stem) :]
            if stem and config["line"].startswith(stem)
            else config["line"]
        )
        head = f"v{version} " if version is not None else ""
        config["line"] = f"{head}{said} (the version as saved, before the change): {rest}"
        config["variation"] = detail["variation"]["ref"]
    return config


# ── The run's cost model (Q-2270) ─────────────────────────────────────
#
# `keel_backtest_run` takes `config.init_cash` / `fees` / `slippage`, and
# every net figure in a result moves with them — yet no result said what
# they were. `backtest_config` is SPARSE on the wire (only what the caller
# set, `BacktestConfig.as_overrides`), so an absent key IS the default; the
# effective value is resolved from the one model both engines resolve it
# from. ONE owner: `keel_backtest_compare`'s settings sentence reads it too.

#: The keys a run's cost model names (the margin cap rides the config line,
#: spec 03 §2.8).
COST_MODEL_KEYS: tuple[str, ...] = ("init_cash", "fees", "slippage")


def effective_backtest_config(detail: Any) -> dict[str, float] | None:
    """The run's effective `init_cash`, `fees`, `slippage` and `leverage`:
    its stored overrides over `BacktestConfig`'s defaults, or None when the
    model cannot be read (the line is then omitted, never invented)."""
    if not isinstance(detail, dict):
        return None
    try:
        from pipeline_engine.backtest_config import BacktestConfig

        defaults = BacktestConfig()
    except Exception:  # noqa: BLE001 — without the model there is no default to name
        return None
    raw = detail.get("backtest_config")
    overrides = raw if isinstance(raw, dict) else {}
    out: dict[str, float] = {}
    for key in (*COST_MODEL_KEYS, "leverage"):
        value = _number(overrides.get(key))
        out[key] = float(value) if value is not None else float(getattr(defaults, key))
    return out


def _bps(rate: float) -> str:
    return f"{rate * 10_000:g} bps"


def _costs_sources(applied: Any) -> dict[str, str]:
    """3D-33: where each stored cost key came from, by the run's ``applied`` block (level 1; keel-api's echo on the
    submit): ``{key: "your saved default"}`` for the keys of a saved costs default (``applied.defaults.costs``), and
    ``{key: "copied from btr_…"}`` for the frictions (fees, slippage) and cash (capital) groups a run copied from
    another (``applied.conditions_of`` / ``continue_of``, a group with ``status: "copied"``). Empty for anything
    else, so the line then reads as before.

    L2-25 (T39): the saved cash too. keel-api's echo (``routers/backtests.saved_defaults``) serves the account's saved
    cash as ``applied.defaults.cash`` (a number, the ``init_cash`` it applied) beside ``costs``; this read ``costs``
    only, so a run on saved cash said "set for this run: capital" where its ``applied_line`` said "your saved
    cash"."""
    if not isinstance(applied, dict):
        return {}
    out: dict[str, str] = {}
    defaults = applied.get("defaults")
    costs = defaults.get("costs") if isinstance(defaults, dict) else None
    if isinstance(costs, dict):
        for key in COST_MODEL_KEYS:
            if key in costs:
                out[key] = "your saved default"
    if isinstance(defaults, dict) and _number(defaults.get("cash")) is not None:
        out["init_cash"] = "your saved default"
    for name in ("conditions_of", "continue_of"):
        block = applied.get(name)
        if not isinstance(block, dict) or not isinstance(block.get("groups"), dict):
            continue
        source = block.get("source")
        said = (
            f"copied from {source}"
            if isinstance(source, str) and source
            else "copied from the source run"
        )
        groups = block["groups"]
        for group, keys in (("frictions", ("fees", "slippage")), ("cash", ("init_cash",))):
            entry = groups.get(group)
            if isinstance(entry, dict) and entry.get("status") == "copied":
                for key in keys:
                    out[key] = said
    return out


#: Q-9169 (open list L3-33, routed from R11-ENGINE): a builder-dex market is charged its own multiple of the base fee
#: rate, set per market by its venue (the engine charges it: NVDA 0.2x, GOLD 2x measured), while `cost_model` states
#: the base rate alone; chat and agents then quoted 4.5 bp for every xyz fill.
BUILDER_DEX_FEES = (
    "{dexes} markets are charged their own multiple of this fee rate, set per market by the venue"
)


def note_builder_dex_fees(extra: dict[str, Any]) -> None:
    """Q-9169: when the run's coins (``conditions.coins.names``, level 1) include builder-dex markets (``xyz:NVDA``),
    ``cost_model`` names the per-market fee: its ``line`` says it and ``fees_per_market`` lists the dexes. The base
    rate and every number stay as served; a run of native markets only is unchanged."""
    cost_model = extra.get("cost_model")
    conditions = extra.get("conditions")
    coins = conditions.get("coins") if isinstance(conditions, dict) else None
    names = coins.get("names") if isinstance(coins, dict) else None
    if not isinstance(cost_model, dict) or not isinstance(names, list):
        return
    dexes = sorted(
        {
            n.split(":", 1)[0]
            for n in names
            if isinstance(n, str) and ":" in n and n.split(":", 1)[0]
        }
    )
    if not dexes:
        return
    extra["cost_model"] = {
        **cost_model,
        "line": f"{cost_model.get('line')}; {BUILDER_DEX_FEES.format(dexes=', '.join(dexes))}",
        "fees_per_market": dexes,
    }


def cost_model_block(detail: Any, applied: Any = None) -> dict | None:
    """`{init_cash, fees, slippage, fees_bps, slippage_bps, set_for_run, line}`
    — the capital, fee rate and slippage a run's numbers were computed at.

    `set_for_run` names the keys the caller set (the rest are platform
    defaults), so an agent can confirm the `config` it sent was applied.

    `applied` (3D-33, level 1: the run's own `applied` block): a key the
    service filled from the account's saved costs, or copied from another
    run, is said as such in the line ("your saved default", "copied from
    btr_…"), never "set for this run". `set_for_run` is unchanged (QD-86).
    """
    effective = effective_backtest_config(detail)
    if effective is None:
        return None
    raw = detail.get("backtest_config")
    overrides = raw if isinstance(raw, dict) else {}
    set_for_run = [k for k in COST_MODEL_KEYS if _number(overrides.get(k)) is not None]
    line = (
        f"${effective['init_cash']:,.0f} starting capital · fees {_bps(effective['fees'])} "
        f"and slippage {_bps(effective['slippage'])} per fill"
    )
    if set_for_run:
        words = {"init_cash": "capital", "fees": "fees", "slippage": "slippage"}
        sources = _costs_sources(applied)
        # Each source's keys in COST_MODEL_KEYS order, the sources in first-seen order; the rest were sent.
        said: dict[str, list[str]] = {}
        for key in set_for_run:
            said.setdefault(sources.get(key, "set for this run"), []).append(words[key])
        line += " (" + "; ".join(f"{who}: {', '.join(keys)}" for who, keys in said.items()) + ")"
    else:
        line += " (platform defaults)"
    # FEEWORDS (founder, 2026-12-17): what the fee is made of, as keel-api serves it on the run's read
    # (`fee_makeup.words`, owned by `pipeline_engine.backtest_config.fee_makeup`): read, never re-said here.
    makeup = detail.get("fee_makeup")
    words = makeup.get("words") if isinstance(makeup, dict) else None
    if isinstance(words, str) and words:
        from ._toolsets import served_fee_words

        line += f"; the fee is {served_fee_words(words)}"
    return {
        "init_cash": effective["init_cash"],
        "fees": effective["fees"],
        "slippage": effective["slippage"],
        "fees_bps": round(effective["fees"] * 10_000, 6),
        "slippage_bps": round(effective["slippage"] * 10_000, 6),
        "set_for_run": set_for_run,
        "line": line,
    }


def _default_leverage() -> float | None:
    try:
        from pipeline_engine.backtest_config import BacktestConfig

        return float(BacktestConfig().leverage)
    except Exception:  # noqa: BLE001 — without the model, name any explicit cap
        return None


#: `attach_run_config`'s "read it yourself" default — distinct from a
#: prefetched `None` (the read ran and found no config).
_READ = object()


def attach_run_config(
    extra: dict, view: Any, client: Any, detail: Any, *, config: Any = _READ
) -> None:
    """Put the run's config on an envelope in progress: `view.config` for
    the card and every structured reader, `strategy_config` for the text
    block (`_mcp_adapter._OPERATIONAL_FIELDS` renders it as `config: …`).

    `config` is `run_config(client, detail)`'s answer when the caller already
    read it (concurrently with its other reads, Q-1870); omitted, it is read
    here."""
    if config is _READ:
        config = run_config(client, detail)
    if config is None:
        return
    # The run's account margin cap, named only when the caller set one
    # (spec 03 §2.8): `backtest_config` is sparse on the wire, so an absent
    # key IS the default and the line stays silent about it.
    overrides = detail.get("backtest_config") if isinstance(detail, dict) else None
    leverage = _number(overrides.get("leverage")) if isinstance(overrides, dict) else None
    if leverage is not None and leverage != _default_leverage():
        config = {**config, "line": f"{config['line']} · margin cap {leverage:g}×"}
    if isinstance(view, dict):
        view["config"] = config
    extra["strategy_config"] = config["line"]


def is_terminal(detail: Any) -> bool:
    """Whether the run has stopped — the one place the word is decided."""
    return normalized_status(detail) in _TERMINAL


def is_success(detail: Any) -> bool:
    """Whether the run produced numbers (and therefore a curve to fetch)."""
    return normalized_status(detail) in _SUCCESS


# ── The `next` line (BUILD §2.7) ──────────────────────────────────────
#
# A string field in the envelope, present ONLY when its condition holds
# and never otherwise. The model reads it; the card ignores it. Advisory
# in every direction: a read that fails costs the line, nothing more —
# a hint must never gate a result the user already paid for.

#: How far back "in the last hour" reaches.
COMPARE_WINDOW_S = 3600

#: Runs named in the compare hint (the tool's own cap is 8).
MAX_COMPARE_IDS = 8

#: Below this, a run's fill count is itself the finding (W5 P2).
FEW_FILLS_THRESHOLD = 20


def few_fills_next(metrics: Any) -> str | None:
    """`few positions (3) — …` when the run barely traded (W5 P2).

    The cheapest carrier for the diagnosis: a run with three positions has
    not measured a strategy, and the reader would otherwise reason about
    a Sharpe computed from noise. `metrics` is `view.metrics`: the sample
    is the run's POSITIONS when it recorded them, else its trades (spec 01
    §9 L2), and the line names whichever it counted.
    """
    metrics = metrics or {}
    key, rate = "trades", "win_rate_pct"
    if _number(metrics.get("positions")) is not None:
        key, rate = "positions", "position_win_rate_pct"
    count = _number(metrics.get(key))
    if count is None or count >= FEW_FILLS_THRESHOLD:
        return None
    if count >= 1 and _number(metrics.get(rate)) is None:
        # Every position it opened was still open at the end: nothing
        # CLOSED, so the engine has no win rate to report (it is NaN over
        # zero closed records and the extractor drops it). That is a held
        # position — buy-and-hold, a constant weight — not a sparse signal,
        # and the note was a false alarm on exactly the benchmark a user
        # runs to compare against (R3 probe, Q-1844).
        return None
    # The fact only: the pointer that followed it (`keel_help(topic=
    # "strategy_phases")`) named a topic that is in-app journey posture and
    # is not served over MCP (spec 05 §2 R-L3, G5).
    return (
        f"few {count_label(key)} ({int(count)}) — a sparse signal or a window shorter "
        "than the warmup"
    )


def _completed_at(row: Any) -> Any:
    from datetime import datetime

    if not isinstance(row, dict):
        return None
    raw = row.get("completed_at") or row.get("queued_at")
    if not isinstance(raw, str) or not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


#: Runs the compare hint names — the latest few, not the tool's cap (Q-1878).
MAX_HINT_IDS = 4

#: Two ends this close are one window (the default end moves at 00:00 UTC,
#: so a set straddling midnight is one day apart — Q-1802's case).
SAME_WINDOW_END_SLACK_DAYS = 1


def _same_window(a: tuple[Any, Any], b: tuple[Any, Any]) -> bool:
    """Whether two `(start, end)` date pairs are one window. A side that is
    unknown cannot separate them (never a guessed difference)."""
    (a_start, a_end), (b_start, b_end) = a, b
    if a_start is not None and b_start is not None and a_start != b_start:
        return False
    if a_end is not None and b_end is not None:
        return abs((a_end - b_end).days) <= SAME_WINDOW_END_SLACK_DAYS
    return True


def compare_next(
    client: Any,
    *,
    strategy_id: Any,
    backtest_id: Any,
    end_date: Any = None,
    start_date: Any = None,
) -> str | None:
    """`3 runs on this strategy in the last hour — …` (BUILD §2.7).

    One cheap read. The ids are listed OLDEST first, because compare's
    deltas are each run minus the FIRST id — chronological order makes
    the baseline the first run of the set, which is what a reader
    comparing an iteration means by "against the baseline".

    Silent unless there is at least one OTHER completed run in the
    window: a single run is not a set, and suggesting a comparison of
    one would be noise on every first backtest.

    The line also names the baseline's `end_date` (Q-1802): this is the
    moment an agent is building a set of variants, and the default end
    moves at 00:00 UTC, so a set that straddles midnight compares windows
    one day apart. Pinning every later run to the baseline's end keeps
    the set on one window. `end_date` is THIS run's, used when it is the
    only run the listing does not carry yet.
    """
    from datetime import UTC, datetime, timedelta

    from keel.errors import KeelError

    from ._pagination import extract_paginated

    if not strategy_id:
        return None
    try:
        payload = client.get("/v1/backtests", strategy_id=strategy_id, limit=MAX_COMPARE_IDS)
    except KeelError:
        return None
    except Exception:  # noqa: BLE001 — a hint never fails the result
        return None
    rows, _ = extract_paginated(payload)
    cutoff = datetime.now(UTC) - timedelta(seconds=COMPARE_WINDOW_S)

    this_start, this_end = _parse_date(start_date), _parse_date(end_date)
    recent: list[tuple[Any, str, date | None]] = []
    other_windows = 0
    for row in rows:
        if not isinstance(row, dict) or normalized_status(row) not in _SUCCESS:
            continue
        run_id = row.get("id") or row.get("backtest_id")
        stamp = _completed_at(row)
        if not run_id or stamp is None:
            continue
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=UTC)
        if stamp < cutoff:
            continue
        row_end = _parse_date(row.get("end_date"))
        if str(run_id) != str(backtest_id) and not _same_window(
            (this_start, this_end), (_parse_date(row.get("start_date")), row_end)
        ):
            # A deliberate sub-window (a half-period split, a stress
            # window) is not a variant of THIS run (Q-1878): comparing it
            # here is the unsafe comparison the compare tool warns about.
            other_windows += 1
            continue
        recent.append((stamp, str(run_id), row_end))

    ordered = sorted(recent, key=lambda triple: triple[0])
    ids = [run_id for _, run_id, _ in ordered]
    ends = [end for _, _, end in ordered]
    if backtest_id and str(backtest_id) not in ids:
        # This run completed moments ago and may not be in the listing
        # yet; it is the newest, so it goes last.
        ids.append(str(backtest_id))
        ends.append(this_end)
    if len(ids) < 2:
        return None
    total = len(ids)
    ids = ids[-MAX_HINT_IDS:]
    ends = ends[-MAX_HINT_IDS:]
    listed = ", ".join(f'"{run_id}"' for run_id in ids)
    # A fact, then the call (spec 02 §2.4 #1(a), R-23) — never when or how
    # to present: "when the set is complete, show them together once" was
    # reply cadence, the chat layer's to say. Capped (Q-1878): the line
    # rode every run and grew by one id each time.
    where = "on this strategy" if not other_windows else "over this run's window"
    count = f"{total} completed runs {where} in the last hour"
    if total > len(ids):
        count += f"; the latest {len(ids)}"
    line = f"{count}: keel_backtest_compare(backtest_ids=[{listed}]) sets them side by side"
    # A fact about the set, never a further run with a hard-coded date (spec
    # 05 R-L4: no quota-spending suggestion; Q-2012/Q-2029: no dates the user
    # did not name). It used to add `end_date="…" on a further run aligns
    # the windows`.
    if len({end for end in ends if end is not None}) > 1:
        line += "; their end dates differ"
    return line


def backtest_next(
    client: Any,
    detail: Any,
    view: Any,
    *,
    strategy_id: Any,
    few_fills: bool = True,
    compare: bool = True,
) -> str | None:
    """The one `next` line a finished backtest carries, or None.

    The two flags are the §2.7 table's own scoping, not a preference:
    the few-fills line belongs to `keel_backtest_run` and
    `keel_backtest_summarize` (the surfaces that present a run's
    numbers), the compare hint to `keel_backtest_run` and
    `keel_backtest_watch` (the surfaces that finish one).

    When a tool carries both, order matters and is deliberate: a run
    with three fills has not measured anything, so saying so beats
    inviting a comparison of it.
    """
    del few_fills  # the sample-size fact is its own data line now (`few_fills_note`)
    if not is_success(detail):
        return None
    if not compare:
        return None
    return compare_next(
        client,
        strategy_id=strategy_id,
        backtest_id=(detail or {}).get("id"),
        end_date=(detail or {}).get("end_date"),
        start_date=(detail or {}).get("start_date"),
    )


#: Concurrent reads one tool call may hold open against keel-api (Q-10202). Each
#: holds one of a keel-api pod's 10 pooled connections, and keel-api refuses a
#: Keel OAuth principal past 6 in flight a pod (Q-9956): 4 reads, the call's audit
#: write and its revocation check are 6, so one call is never refused even when
#: every read lands on one pod. At 8 (the compare ceiling, chosen so a full set
#: was one round deep) one connector session's compares held both pods' pools on
#: 2026-12-15. A 2-4 run compare is still one round; 5-8 runs take two.
MAX_PARALLEL_READS = 4


def parallel_map(fn: Any, items: Any) -> list[Any]:
    """``[fn(item) for item in items]``, the reads concurrently (Q-1870).

    Results come back in ``items`` order, and the FIRST failure in that order
    is the one raised — exactly what the sequential comprehension raised, so
    a caller swaps one for the other without changing a single outcome, only
    the wall clock (a compare of N runs waited N sequential `/curve` reads).
    Each read runs in a copy of the caller's context, so a hosted request's
    bound credentials and outcome slot are the ones it sees.
    """
    import contextvars
    from concurrent.futures import ThreadPoolExecutor

    items = list(items)
    if len(items) <= 1:
        return [fn(item) for item in items]
    active = _ACTIVE_POOL.get()
    if active is not None:
        # Inside a call that holds a :class:`ReadPool` (S2): its reads share that pool, so the call's reads in flight
        # stay within MAX_PARALLEL_READS together.
        started = [active.start(fn, item) for item in items]
        return [future.result() for future in started]
    with ThreadPoolExecutor(max_workers=min(MAX_PARALLEL_READS, len(items))) as pool:
        futures = [pool.submit(contextvars.copy_context().run, fn, item) for item in items]
        return [future.result() for future in futures]


#: The :class:`ReadPool` of the call in progress, when it holds one (S2).
_ACTIVE_POOL: ContextVar[Any] = ContextVar("keel_read_pool", default=None)


class ReadPool:
    """A tool call's keel-api reads started together and taken in the order the call always made them
    (agent-surface-quality S2; report M: the strategy read, a summary, a compare and a run each made their reads
    one after another).

    One pool of :data:`MAX_PARALLEL_READS` for the whole call (never a pool inside it, so the in-flight cap above
    holds), each read in a copy of the caller's context (a hosted request's credentials and level 1 state).
    :meth:`take` hands back what the read returned or raises what it raised, at the point the sequential code made
    it, so every answer and every error is unchanged; only the wall clock is. A read nobody takes (the call ended
    early on an error) is cancelled, or waited out on exit, never left running against the call's client."""

    def __init__(self) -> None:
        from concurrent.futures import ThreadPoolExecutor

        self._pool = ThreadPoolExecutor(max_workers=MAX_PARALLEL_READS)
        self._token: Any = None

    def __enter__(self) -> ReadPool:
        # The call's :func:`parallel_map` reads run on this pool too.
        self._token = _ACTIVE_POOL.set(self)
        return self

    def __exit__(self, *exc: Any) -> None:
        if self._token is not None:
            _ACTIVE_POOL.reset(self._token)
            self._token = None
        self._pool.shutdown(wait=True, cancel_futures=True)

    def start(self, fn: Any, *args: Any, **kwargs: Any) -> Any:
        import contextvars

        context = contextvars.copy_context()
        # A read on a worker never queues more reads on this pool and waits for them (a worker that waits on a read
        # queued behind it would wait forever): inside a worker, `parallel_map` keeps its own executor.
        context.run(_ACTIVE_POOL.set, None)
        return self._pool.submit(context.run, fn, *args, **kwargs)

    @staticmethod
    def take(future: Any) -> Any:
        return future.result()


class PrefetchClient:
    """A client whose named GETs were started early on a :class:`ReadPool` (S2): a later ``get`` of exactly that
    path and those parameters takes the started read's answer, or raises what it raised; any other request goes
    to the client, as before. For reads of things that do not change while the call waits (a version's source by
    its commit id, a version's settings), so the answer is the one the later read would have had. A started read
    is taken once; asked again, the request is made again."""

    def __init__(self, client: Any, pool: ReadPool) -> None:
        self._client = client
        self._pool = pool
        self._started: dict[str, Any] = {}

    @staticmethod
    def _key(path: str, params: dict) -> str:
        import json

        return json.dumps([path, params], sort_keys=True, default=str)

    def prefetch_get(self, path: str, **params: Any) -> None:
        key = self._key(path, params)
        if key not in self._started:
            self._started[key] = self._pool.start(self._client.get, path, **params)

    def prefetch_post(self, path: str, json: Any) -> None:  # noqa: A002 — the client's own keyword
        """A POST that reads (``/v1/find``, ``/v1/get``), started early the same way."""
        key = self._key(path, {"json": json, "method": "POST"})
        if key not in self._started:
            self._started[key] = self._pool.start(self._client.post, path, json=json)

    def _taken(self, key: str) -> Any:
        started = self._started.pop(key, None)
        # A read still waiting for a worker is withdrawn and made by the caller: a worker never waits on a read
        # queued behind it.
        if started is not None and started.cancel():
            return None
        return started

    def get(self, path: str, **params: Any) -> Any:
        started = self._taken(self._key(path, params))
        if started is not None:
            return started.result()
        return self._client.get(path, **params)

    def post(self, path: str, json: Any = None, **params: Any) -> Any:  # noqa: A002
        started = (
            self._taken(self._key(path, {"json": json, "method": "POST"})) if not params else None
        )
        if started is not None:
            return started.result()
        return self._client.post(path, json=json, **params)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)


def fetch_curve(client: Any, backtest_id: str) -> dict | None:
    """The compact curve for one completed run, or None.

    ONE copy per envelope, at the top level (§2.1). Best-effort at the
    same boundary as the presigned URL: a `KeelError` degrades to no
    curve (the card says so), programming errors propagate.
    """
    return fetch_curve_and_reference(client, backtest_id)[0]


def fetch_curve_and_reference(
    client: Any, backtest_id: str, *, points: int | None = None
) -> tuple[dict | None, dict | None]:
    """`(compact curve, None)` from ONE `/curve` read — the card's chart.

    No hold line on the default path (founder, 2026-09-23, Q-1886): a price
    read on every result was the 5-30 s the batch added, and a hold line is
    asked for, never volunteered. The second slot stays so the run, watch and
    summarize call sites keep one shape; `fetch_curve_and_holds` is the
    opt-in read.
    """
    curve, _ = fetch_curve_and_holds(client, backtest_id, points=points)
    return curve, None


def fetch_curve_and_holds(
    client: Any,
    backtest_id: str,
    *,
    points: int | None = None,
    holds: tuple[str, ...] | list[str] = (),
    reference_span: tuple[str, str] | None = None,
) -> tuple[dict | None, list[dict]]:
    """`(compact curve, [hold reference per requested symbol])`, ONE `/curve` read.

    keel-api computes the hold lines only when asked (`references=true`, spec
    03 §2.2's one owner, `build_reference`); without `holds` nothing is asked
    and nothing is projected — even from an older keel-api that still sends
    `references` unasked. `reference_span` — `(first day, exclusive end day)`
    — asks for the lines over that span instead of the run's own (a
    comparison's common span); each line is marked `common_span` only when
    the server ECHOES the span, so an older keel-api's run-1 span is never
    labelled as the common one.
    """
    from keel.errors import KeelError

    from .backtest_summarize import CURVE_POINTS, _compact_curve

    params: dict[str, Any] = {"points": points if points is not None else CURVE_POINTS}
    if holds:
        params["references"] = "true"
        if reference_span is not None:
            params["reference_start"], params["reference_end"] = reference_span
    try:
        payload = client.get(f"/v1/backtests/{seg(backtest_id)}/curve", **params)
    except KeelError:
        return None, []
    lines: list[dict] = []
    served = payload.get("reference_span") if isinstance(payload, dict) else None
    common = (
        reference_span is not None
        and isinstance(served, dict)
        and (served.get("start"), served.get("end")) == tuple(reference_span)
    )
    for symbol in holds:
        reference = reference_from_curve(payload, symbol=symbol)
        if reference is None:
            continue
        if common:
            reference["common_span"] = True
        lines.append(reference)
    return _compact_curve(payload), lines


def common_reference_span(details: list[dict]) -> tuple[str, str] | None:
    """`(first day, exclusive end day)` every run's chart covers, or None.

    Each run's chart runs from `metrics.chart_start` (the worker's stamp,
    equal to `/curve`'s trimmed start — guard 19) to `metrics.effective_end`
    (its last bar); a reference over their intersection is one number that
    means the same thing beside every run. None when any run lacks either
    stamp or the runs share no day.
    """
    starts, ends = [], []
    for detail in details:
        metrics = detail.get("metrics") if isinstance(detail, dict) else None
        if not isinstance(metrics, dict):
            return None
        start, end = (
            _parse_date(metrics.get("chart_start")),
            _parse_date(metrics.get("effective_end")),
        )
        if start is None or end is None:
            return None
        starts.append(start)
        ends.append(end)
    if not starts:
        return None
    lo, hi = max(starts), min(ends)
    if lo >= hi:
        return None
    return lo.isoformat(), hi.isoformat()


# ── The comparison view (BUILD §2.2) ──────────────────────────────────

KIND_COMPARISON = "comparison"

#: Runs the comparison markdown draws as a TABLE. Beyond this a table is
#: wider than any host frame, so the markdown becomes one line per run.
MAX_TABLE_RUNS = 4

#: Metrics `deltas[i]` carries — each run minus the baseline.
COMPARISON_DELTA_KEYS: tuple[str, ...] = (
    "sharpe",
    "total_return_pct",
    "max_drawdown_pct",
    "trades",
    "win_rate_pct",
    "positions",
    "position_win_rate_pct",
    "resizes",
    "turnover",
    "sortino",
    "calmar",
    "profit_factor",
    "position_profit_factor",
    "fees_paid",
    "carry",
)

#: The rows the markdown table draws, as `(label, key)` — the backtest
#: view's four headline tiles, same order, same labels (founder ruling
#: 2026-09-22, Q-1746).
_TABLE_ROWS: tuple[tuple[str, str], ...] = tuple((label, key) for key, label in HEADLINE_TILES)

#: The rows a run's ERA decides (spec 01 §6.2): drawn only when some run in
#: the set recorded them, so a set of legacy runs keeps its table, and each
#: cell compares like with like — a run that did not record a row's
#: quantity shows "—" there, and no delta is taken against it.
_ERA_ROWS: frozenset[str] = frozenset(
    {"positions", "position_win_rate_pct", "resizes", "position_profit_factor"}
)

#: Every row the CARD's table can draw, served as `view.rows` (Q-1787):
#: the four headline rows first, then the backtest view's "more" tiles in
#: their order and words — so the card renders the server's list and keeps
#: no labels of its own. `avg_holding`, a duration with no delta, is left
#: out. `_CARD_ROWS` are the rows every set draws; `_era_rows` adds the era
#: rows its runs recorded.
_ALL_CARD_ROWS: tuple[tuple[str, str], ...] = _TABLE_ROWS + tuple(
    (label, key) for key, label in MORE_TILES if key != "avg_holding"
)
_CARD_ROWS: tuple[tuple[str, str], ...] = tuple(
    (label, key) for label, key in _ALL_CARD_ROWS if key not in _ERA_ROWS
)

#: The count and cost rows the TEXT table draws under the headline four
#: (Q-1876): the tool's description promises the cost profile, and on
#: claude.ai the model reads nothing but this text. Labels are the "more"
#: tiles' own words, and every cell goes through `_cell` — copied from the
#: run's metrics, never recomputed.
_COST_TABLE_KEYS: tuple[str, ...] = (
    "trades",
    "positions",
    "position_win_rate_pct",
    "resizes",
    "turnover",
    "fees_paid",
)
_MORE_LABELS: dict[str, str] = dict(MORE_TILES)
_COST_TABLE_ROWS: tuple[tuple[str, str], ...] = tuple(
    (_MORE_LABELS[key], key) for key in _COST_TABLE_KEYS
)


def _era_rows(rows: tuple[tuple[str, str], ...], runs: list[dict]) -> tuple[tuple[str, str], ...]:
    """`rows` without the era rows no run in the set recorded."""
    carried = {key for run in runs for key in (run.get("metrics") or {})}
    return tuple((label, key) for label, key in rows if key not in _ERA_ROWS or key in carried)


def _money(value: Any) -> str:
    """`$1,217` — whole dollars, the way a fee total is read."""
    number = _number(value)
    if number is None:
        return "—"
    sign = MINUS if number < 0 else ""
    return f"{sign}${abs(number):,.0f}"


def _cell(key: str, metrics: dict) -> str:
    """One table cell, at a FIXED precision per row (Q-1710).

    Every column of a row is rendered by the same call, so a reader can
    compare down it: `0.60` under `0.82`, never `0.6`.
    """
    return _tile_display(key, metrics)


def comparison_deltas(runs: list[dict]) -> list[Any]:
    """`[None, {...}, ...]` — each run minus the BASELINE, by index.

    Baseline-relative rather than pairwise: `deltas[i]` answers "what did
    run i change against the first id", which is the question a reader
    comparing an iteration is asking. A key missing from either run has
    no delta at all — a delta against an absent measurement would be the
    measurement itself wearing a plus sign.
    """
    if not runs:
        return []
    base = runs[0].get("metrics") or {}
    out: list[Any] = [None]
    for run in runs[1:]:
        metrics = run.get("metrics") or {}
        row: dict[str, Any] = {}
        for key in COMPARISON_DELTA_KEYS:
            here, there = _number(metrics.get(key)), _number(base.get(key))
            if here is None or there is None:
                continue
            row[key] = here - there
        out.append(row)
    return out


def realism_cell(realism: Any) -> str:
    """`12% · avg $102` — one run's share of orders under the live minimum
    and its average order, copied from `envelope.realism` (the worker's
    `metrics.realism`); `—` when the run recorded none. A capped order log
    makes the share a floor, said with `≥`."""
    if not isinstance(realism, dict):
        return "—"
    share = _number(realism.get("share"))
    if share is None:
        return "—"
    text = ("≥" if realism.get("truncated") else "") + f"{round(share * 100)}%"
    avg = _number(realism.get("avg_order_notional"))
    if avg is not None:
        text += f" · avg ${avg:,.0f}"
    return text


def _realism_row(runs: list[dict]) -> tuple[str, list[str]] | None:
    """`("Orders under $10", cells)` for the comparison text, or None when no
    run carries realism. The minimum is the one a run RECORDED, never a
    literal; runs recorded under different minimums get no shared row."""
    blocks = [run.get("realism") for run in runs]
    minimums = {_number(b.get("min_notional")) for b in blocks if isinstance(b, dict)} - {None}
    if len(minimums) != 1:
        return None
    (minimum,) = minimums
    return f"Orders under ${minimum:g}", [realism_cell(b) for b in blocks]


def _comparison_markdown(view: dict) -> str:
    runs: list[dict] = view.get("runs") or []
    head = [f"**{view.get('name') or 'Untitled'}**", f"{len(runs)} runs"]
    window_line = _window_line(view.get("window") or {})
    if window_line:
        head.append(window_line)
    lines = [" · ".join(head)]

    if len(runs) <= MAX_TABLE_RUNS:
        labels = [str(run.get("label") or "") for run in runs]
        lines.append("| | " + " | ".join(labels) + " |")
        # The delimiter row is what makes a table a table: GFM — and every
        # renderer that follows it — draws six pipe-filled paragraphs
        # without one (Q-1710). One cell per HEADER cell, the empty
        # row-label column included, and the run columns right-aligned so
        # a reader compares down them.
        lines.append("| --- | " + " | ".join(["---:"] * len(labels)) + " |")
        for label, key in _era_rows(_TABLE_ROWS + _COST_TABLE_ROWS, runs):
            cells = [_cell(key, run.get("metrics") or {}) for run in runs]
            lines.append(f"| {label} | " + " | ".join(cells) + " |")
        realism = _realism_row(runs)
        if realism is not None:
            label, cells = realism
            lines.append(f"| {label} | " + " | ".join(cells) + " |")
        listed = " · ".join(
            f"{run.get('label')} {run.get('url')}" for run in runs if run.get("url")
        )
        if listed:
            lines.append(f"Runs: {listed}")
    else:
        # Beyond four columns a table is wider than any host frame, so
        # each run gets its own line — and carries its own link, which
        # is why there is no separate `Runs:` line on this arm.
        realism = _realism_row(runs)
        for index, run in enumerate(runs):
            metrics = run.get("metrics") or {}
            bits = [
                f"{label} {_cell(key, metrics)}"
                for label, key in _era_rows(_TABLE_ROWS + _COST_TABLE_ROWS, runs)
            ]
            if realism is not None:
                bits.append(f"{realism[0]} {realism[1][index]}")
            line = f"{run.get('label')} — " + " · ".join(bits)
            if run.get("url"):
                line += f" · {run['url']}"
            lines.append(line)

    for warning in view.get("warnings") or []:
        lines.append(str(warning))
    for note in view.get("notes") or []:
        lines.append(str(note))
    if view.get("url_line"):
        lines.append(str(view["url_line"]))
    return "\n".join(lines) + "\n"


def build_comparison_view(
    *,
    runs: list[dict],
    name: Any,
    window: Any = None,
    warnings: Any = None,
    notes: Any = None,
    overlap: Any = None,
    url: str | None = None,
    object_id: str | None = None,
    card_lines: dict[str, str] | None = None,
) -> dict | None:
    """The `view` block for a set of runs, or None without any.

    `runs` keep the CALLER's order and `baseline` is index 0 — the tool
    documents "the baseline first", and every delta is measured from it.

    `warnings` are findings that make a comparison unsafe; `notes` are
    differences worth saying that do not (Q-1802 — a one-day window
    tail). `overlap` is `compare_windows`' common window plus its
    severity, present only when the windows differ: the card shades the
    chart outside it.

    `card_lines` maps a warning or note to the line the CARD draws in its
    place (Q-10930): `compare_windows`' sentence carries the agent's approach
    and the run tool's parameter names, and the card is the person's. The
    view's `warnings` and `notes` are what the card draws; `markdown`, the
    text block the model reads, keeps every sentence whole.
    """
    if not runs:
        return None
    shown = card_lines or {}
    view: dict[str, Any] = {
        "kind": KIND_COMPARISON,
        "size": "comparison",
        "name": name,
        "window": window,
        "runs": runs,
        "baseline": 0,
        "deltas": comparison_deltas(runs),
        "warnings": [shown.get(w, w) for w in warnings or []],
        "notes": [shown.get(n, n) for n in notes or []],
        # The row list the card's table draws, server-owned (Q-1746,
        # Q-1787): the first four inline, the rest behind "+N more".
        "rows": [
            {
                "key": key,
                "label": label,
                **({"short_label": SHORT_LABELS[key]} if key in SHORT_LABELS else {}),
                **({"format": FORMAT_KINDS[key]} if key in FORMAT_KINDS else {}),
            }
            for label, key in _era_rows(_ALL_CARD_ROWS, runs)
        ],
    }
    if overlap:
        view["overlap"] = overlap
    if url:
        view["url_line"] = f"View in Keel: {url}"
    view.update(election_key(object_id))
    view["markdown"] = _comparison_markdown(
        {**view, "warnings": list(warnings or []), "notes": list(notes or [])}
    )
    return view


# ── The result's data lines (agent-surface-cleanup spec 02 §2.4) ──────
#
# Each builder below turns data the tool ALREADY holds into (a) the field
# `structuredContent` carries and (b) the one line the text block carries —
# the field is the datum, the line its rendering (R3). Every line is a
# FACT: no adjective, no advice about the reply, and every number is the
# producer's own recorded field, never a literal (the 2026-09-02 lesson).
# `_mcp_adapter._OPERATIONAL_FIELDS` decides order and presence; nothing
# here decides whether a line is shown.

#: The reference's words (spec 03 §2.2): never "buy-and-hold" (the listed
#: rules ban "buy"), never "benchmark", never "baseline" (compare's first run).
REFERENCE_LABEL = "BTC hold"
REFERENCE_BASIS = "price only"
#: The symbols a hold line can be asked for — keel-api's REFERENCE_SYMBOLS.
HOLD_SYMBOLS: tuple[str, ...] = ("BTC", "ETH", "SOL")


def _close(value: Any) -> str | None:
    number = _number(value)
    if number is None:
        return None
    return f"${number:,.0f}" if number >= 100 else f"${number:,.2f}"


def reference_from_curve(curve: Any, *, symbol: str = "BTC") -> dict | None:
    """`envelope.reference` from `GET /v1/backtests/{id}/curve` (spec 03 §2.2).

    keel-api's `/curve` serves `references` — BTC first — computed ONCE
    over the trimmed curve's span; this only projects `references[0]`:
    `{label, basis, ret_pct, dd_pct}` (+ the start/end close pair and
    `rebased_at` when served — the sanity anchor review 06 §4 asked for)
    and its `series` as `[t, equity]` pairs, which ride `_meta` on hosts
    that take it. A null or absent entry (fewer than two closes, or an
    older keel-api) is None: no line, no tile, never a fabricated series.
    """
    if not isinstance(curve, dict):
        return None
    references = curve.get("references")
    if not isinstance(references, list) or not references:
        return None
    first = next((r for r in references if isinstance(r, dict) and r.get("symbol") == symbol), None)
    if first is None and symbol in HOLD_SYMBOLS:
        # An entry that carries no `symbol`: keel-api's fixed order.
        index = HOLD_SYMBOLS.index(symbol)
        entry = references[index] if index < len(references) else None
        first = entry if isinstance(entry, dict) and not entry.get("symbol") else None
    if not isinstance(first, dict):
        return None
    ret_pct, dd_pct = _number(first.get("ret_pct")), _number(first.get("dd_pct"))
    if ret_pct is None or dd_pct is None:
        return None
    out: dict[str, Any] = {
        "label": f"{symbol} hold",
        "basis": REFERENCE_BASIS,
        "ret_pct": ret_pct,
        "dd_pct": -abs(dd_pct),
    }
    for key in ("start_close", "end_close", "rebased_at", "end_close_at", "symbol"):
        if first.get(key) is not None:
            out[key] = first[key]
    series = []
    for point in first.get("series") or []:
        if isinstance(point, dict):
            t, eq = point.get("t"), point.get("equity")
        elif isinstance(point, (list, tuple)) and len(point) >= 2:
            t, eq = point[0], point[1]
        else:
            continue
        if isinstance(t, str) and _number(eq) is not None:
            series.append([t, eq])
    if series:
        out["series"] = series
    return out


def reference_span_words(reference: Any) -> str | None:
    """`Jan 21, 2025 – Sep 21, 2026` — the days the reference's first and last
    closes sit on (`rebased_at`, `end_close_at`), or None when not served."""
    if not isinstance(reference, dict):
        return None
    start, end = reference.get("rebased_at"), reference.get("end_close_at")
    if _parse_date(start) is None or _parse_date(end) is None:
        return None
    return f"{_day(start)} {_RANGE_DASH} {_day(end)}"


def reference_line(reference: Any, *, comparison: bool = False) -> str | None:
    """Spec 02 §2.4 #5 — `BTC hold, price only, Jan 21, 2025 – Sep 21, 2026:
    +41.2% · max drawdown −57.0%`.

    The span is NAMED (Q-1870), never "same span": a reference starts at the
    run's chart start — the first bar its indicators were valid — which can
    sit weeks after the headline window's start, so two runs over one window
    showed −8.8% and −15.6% and read as one span. On a comparison the line
    says which span it is: the one every run covers (`common_span`, the
    server echoed the span asked for) or run 1's (R-28). The close pair,
    when served, rides beside the return so a reader can catch a data
    problem a percentage hides."""
    if not isinstance(reference, dict):
        return None
    ret_pct, dd_pct = _number(reference.get("ret_pct")), _number(reference.get("dd_pct"))
    if ret_pct is None or dd_pct is None:
        return None
    words = reference_span_words(reference)
    if words is None:
        span = "over run 1's span" if comparison else "same span"
    elif not comparison:
        span = words
    elif reference.get("common_span"):
        span = f"{words} (the span every run covers)"
    else:
        span = f"{words} (run 1's span)"
    ret = _signed(ret_pct, 1, "%")
    start, end = _close(reference.get("start_close")), _close(reference.get("end_close"))
    if start and end:
        ret += f" ({start} → {end})"
    drawdown = _fixed(-abs(dd_pct), 1, "%")
    label = reference.get("label") or REFERENCE_LABEL
    return f"{label}, {REFERENCE_BASIS}, {span}: {ret} · max drawdown {drawdown}"


def realism_from_metrics(metrics: Any) -> dict | None:
    """`envelope.realism` (spec 03 §2.6, R-19) from the worker's
    `metrics.realism`: `{n_orders, n_below, share (0–1), avg_order_notional,
    min_notional}` (+ `truncated`). The minimum is the value the RUN
    recorded, so a later change to the constant cannot relabel an old run."""
    block = metrics.get("realism") if isinstance(metrics, dict) else None
    if not isinstance(block, dict):
        return None
    n_orders = block.get("n_orders")
    n_below = block.get("n_below_live_minimum", block.get("n_below"))
    if not isinstance(n_orders, int) or not isinstance(n_below, int):
        return None
    out: dict[str, Any] = {
        "n_orders": n_orders,
        "n_below": n_below,
        "share": block.get("share_below_live_minimum", block.get("share")),
        "avg_order_notional": block.get("avg_order_notional"),
        "min_notional": block.get("live_minimum_notional", block.get("min_notional")),
    }
    if block.get("truncated") is not None:
        out["truncated"] = bool(block["truncated"])
    capital = min_capital_rungs(block.get("min_capital_for_share"))
    if capital is not None:
        out["min_capital_for_share"] = capital
    return out


#: The two tolerance rungs of the worker's `min_capital_for_share` block that
#: an agent reads (Q-2542): the capital at which at most 25 % (the good-result
#: gate's arm) and at most 5 % of this run's orders sit under the live
#: minimum. NEVER the `0_pct` rung: on a $10k library fork it is "$4.85M" and
#: reads as the capital needed, which it is not — the ladder is the fact.
MIN_CAPITAL_RUNGS: tuple[str, ...] = ("25_pct", "5_pct")


def min_capital_rungs(block: Any) -> dict[str, float] | None:
    """`{"25_pct": X, "5_pct": Y}` copied from the worker's block, or None
    when either rung is absent or not a number (a run from before Q-2542, or
    a run with no orders). Copied, never recomputed."""
    if not isinstance(block, dict):
        return None
    out: dict[str, float] = {}
    for key in MIN_CAPITAL_RUNGS:
        value = _number(block.get(key))
        if value is None or value <= 0:
            return None
        out[key] = value
    return out


def _capital_words(value: float) -> str:
    """`$431` — rounded UP to the dollar, so "from $X" stays true."""
    import math

    return f"${math.ceil(value):,}"


def min_capital_clause(realism: Any) -> str | None:
    """The `realism:` line's capital clause (Q-2542): the two tolerance
    rungs, labelled as tolerances, read off `realism.min_capital_for_share`."""
    rungs = (
        min_capital_rungs(realism.get("min_capital_for_share"))
        if isinstance(realism, dict)
        else None
    )
    if rungs is None:
        return None
    return (
        f"capital for at most 5% of orders under the minimum: {_capital_words(rungs['5_pct'])}; "
        f"at most 25%: {_capital_words(rungs['25_pct'])}"
    )


def capital_guide_block(metrics: Any) -> dict | None:
    """The money the strategy needs to trade as backtested, copied from the
    run's ``metrics.capital_guide`` (design doc 14 §11; computed only by
    ``backtest_framework.capital_guide``, never here) plus ``line``, the
    plain sentence an agent repeats: ``Suggested $200 to trade it as
    backtested; $400 tracks it most closely; it runs from $100``.

    ``basis`` ``backtest`` sizes it from the positions the run held at once
    and their typical weight; ``assets`` (a run that held nothing) from the
    asset count. ``None`` when the run carries no guide (runs before the
    stamp; keel-api's ``/v1/backtests/{id}/capital-guide`` computes those) —
    absent, never a guess. The amounts are what this strategy needs to place
    its trades and track its backtest, never a suggestion to invest.
    """
    raw = metrics.get("capital_guide") if isinstance(metrics, dict) else None
    if not isinstance(raw, dict) or raw.get("basis") not in ("backtest", "assets"):
        return None
    amounts = [raw.get(k) for k in ("suggested_usd", "closest_usd", "minimum_usd")]
    if not all(isinstance(v, int) and not isinstance(v, bool) and v > 0 for v in amounts):
        return None
    suggested, closest, minimum = amounts
    line = (
        f"Suggested ${suggested:,} to trade it as backtested; ${closest:,} tracks it most "
        f"closely; it runs from ${minimum:,}"
    )
    universe = raw.get("universe_size")
    if raw["basis"] == "assets" and isinstance(universe, int):
        line += f" (sized by its {_plural(universe, 'asset')}: this backtest held no positions)"
    weight = _number(raw.get("typical_weight"))
    return {
        "basis": raw["basis"],
        "suggested_usd": suggested,
        "closest_usd": closest,
        "minimum_usd": minimum,
        "n_held": raw.get("n_held") if isinstance(raw.get("n_held"), int) else None,
        "typical_weight": weight if raw["basis"] == "backtest" else None,
        "universe_size": universe if isinstance(universe, int) else None,
        "line": line,
    }


def realism_line(realism: Any, capital_guide: Any = None) -> str | None:
    """Spec 02 §2.4 #6 — only when `n_below > 0`; the share renders as a
    percentage and the minimum is read from the data, never a literal.

    It says BOTH sides (Q-1881): the backtest fills every order — the
    worker's `derive_realism` reports the minimum and never enforces it, and
    nothing in the simulator skips an order — so those orders ARE in the
    returns, while live execution would skip them. Saying only the live half
    left the R4 agent unable to tell which way the result is biased."""
    if not isinstance(realism, dict):
        return None
    n_below, n_orders = realism.get("n_below"), realism.get("n_orders")
    share, minimum = _number(realism.get("share")), _number(realism.get("min_notional"))
    if not isinstance(n_below, int) or n_below <= 0 or not isinstance(n_orders, int):
        return None
    if share is None or minimum is None:
        return None
    avg = _number(realism.get("avg_order_notional"))
    line = (
        f"{n_below:,} of {n_orders:,} orders ({round(share * 100)}%) were below the "
        f"${minimum:g} live minimum; this backtest fills them (they are in its returns), "
        "live execution would skip them"
    )
    if avg is not None:
        line += f" — avg order ${avg:,.0f}"
    if realism.get("truncated"):
        line += " (the order log was capped; the counts are floors)"
    # Q-2542: what capital fixes it, from the run's own order notionals —
    # the worker's answer, never a re-run at another capital. Retired in
    # favour of the capital guide (design doc 14, founder 2026-11-03: the
    # measure is position drift, not order count) whenever the run carries
    # one; its own `capital:` line says the amounts.
    has_guide = isinstance(capital_guide, dict) and bool(capital_guide.get("line"))
    capital = None if has_guide else min_capital_clause(realism)
    if capital:
        line += f" — {capital}"
    return line


#: A run shorter than this carries no halves (spec 03 §2.10 — 30 days per half).
HALVES_MIN_DAYS = 60


def halves_for(window: Any) -> list[list[str]] | None:
    """`[[start, mid], [mid, end_exclusive]]` for a completed run of ≥ 60
    days (spec 03 §2.10) — derived from `window.ran`, never stored."""
    ran = window.get("ran") if isinstance(window, dict) else None
    if not isinstance(ran, dict):
        return None
    start = _parse_date(ran.get("start"))
    last = _parse_date(ran.get("last_bar"))
    end = _parse_date(ran.get("end_exclusive"))
    if start is None or last is None or end is None:
        return None
    span = (last - start).days
    if span < HALVES_MIN_DAYS:
        return None
    mid = start + timedelta(days=span // 2)
    return [[start.isoformat(), mid.isoformat()], [mid.isoformat(), end.isoformat()]]


#: `good_result.library_overlap` at or above this reads "Same window".
LIBRARY_SAME_WINDOW = 0.98


def window_overlap(ran: Any, other: Any) -> float | None:
    """The fraction of `ran`'s covered days that `other` also covers (Q-1802's
    overlap, 0–1). `ran` is `window.ran`; `other` is `{start, end}` with an
    exclusive end (a library entry's `backtest_window`)."""
    if not isinstance(ran, dict) or not isinstance(other, dict):
        return None
    a0, a1 = _parse_date(ran.get("start")), _parse_date(ran.get("end_exclusive"))
    b0, b1 = _parse_date(other.get("start")), _parse_date(other.get("end"))
    if a0 is None or a1 is None or b0 is None or b1 is None or a1 <= a0:
        return None
    shared = (min(a1, b1) - max(a0, b0)).days
    return max(0.0, shared / (a1 - a0).days)


def good_result_block(
    metrics: Any,
    window: Any,
    *,
    library_window: Any = None,
    library_fork: bool = False,
) -> dict | None:
    """`envelope.good_result` (spec 02 §7): the marker's OWN recorded keys
    (`libs/backtest_messages/good_result.py` — thresholds included), plus
    `library_fork`/`library_overlap` and `halves` when they apply. None
    when the run carries no marker: a sub-threshold run says nothing."""
    marker = metrics.get("good_result") if isinstance(metrics, dict) else None
    if not isinstance(marker, dict) or not marker:
        return None
    out = dict(marker)
    if library_fork:
        out["library_fork"] = True
        ran = window.get("ran") if isinstance(window, dict) else None
        overlap = window_overlap(ran, library_window)
        if overlap is not None:
            out["library_overlap"] = round(overlap, 4)
    halves = halves_for(window)
    if halves:
        out["halves"] = halves
    return out


def good_result_line(good: Any) -> str | None:
    """Spec 02 §2.4 #7 — the fact line that replaced the nudge.

    Every number is the marker's recorded field; the line never cites a
    Sharpe without its drawdown (the honesty rule `_nudge` kept). The
    library clause reads `library_overlap`.

    It used to end with the two half-window runs spelled out as calls
    (``keel_backtest_run(…, start_date=…, end_date=…)``, then
    ``keel_backtest_compare``). That was a quota-spending suggestion with
    hard-coded dates, chaining three calls — spec 05 R-L4 / D-13 L3 forbid
    all three. The halves stay as DATA in `good_result.halves`; the line
    proposes no run.
    """
    if not isinstance(good, dict) or not good:
        return None
    sharpe, drawdown = _number(good.get("sharpe")), _number(good.get("max_drawdown"))
    days, total = _number(good.get("range_days")), _number(good.get("total_return"))
    if sharpe is None or drawdown is None or days is None or total is None:
        return None
    s_min = _number(good.get("sharpe_threshold"))
    d_min = _number(good.get("min_range_days"))
    r_min = _number(good.get("min_total_return_exclusive"))
    dd_max = _number(good.get("max_drawdown_magnitude_limit"))
    line = (
        f"Sharpe {sharpe:.2f} over {days:.0f} days, return {total:.1f}%, "
        f"max drawdown {abs(drawdown):.1f}%"
    )
    if s_min is not None and d_min is not None and r_min is not None and dd_max is not None:
        line += (
            f" — meets Keel's bar (Sharpe ≥ {s_min:g} over ≥ {d_min:g} days, "
            f"return > {r_min:g}, drawdown ≤ {dd_max:g}%)."
        )
    else:
        line += "."
    if good.get("library_fork"):
        overlap = _number(good.get("library_overlap"))
        if overlap is not None and overlap >= LIBRARY_SAME_WINDOW:
            line += " Same window as the library's verified run — not out-of-sample."
        elif overlap is not None:
            line += (
                f" Window differs from the library's verified run "
                f"({round(overlap * 100)}% overlap)."
            )
    return line


def window_rerun_pair(window: Any) -> tuple[str, str] | None:
    """`("2026-03-09", "2026-10-04")` — a run's window as the run tool's
    INPUT: keel-api's served `window.rerun` (Q-2422; inclusive start,
    exclusive end), else the same two served facts it is made of
    (`ran.start`, `ran.end_exclusive`) on an older keel-api. A copy, never a
    computation: passing the pair back runs the same window."""
    if not isinstance(window, dict):
        return None
    rerun = window.get("rerun")
    if isinstance(rerun, dict):
        start, end = _parse_date(rerun.get("start_date")), _parse_date(rerun.get("end_date"))
    else:
        ran = window.get("ran") if isinstance(window.get("ran"), dict) else {}
        start, end = _parse_date(ran.get("start")), _parse_date(ran.get("end_exclusive"))
    if start is None or end is None or end <= start:
        return None
    return start.isoformat(), end.isoformat()


def rerun_args_text(window: Any) -> str | None:
    """`start_date=2026-03-09 end_date=2026-10-04` — `window_rerun_pair` as
    the run tool's arguments, the one spelling every surface prints."""
    pair = window_rerun_pair(window)
    return f"start_date={pair[0]} end_date={pair[1]}" if pair else None


def window_line_for(window: Any, *, status: Any, clock: Any = None) -> str | None:
    """Spec 02 §2.4 #2 — `window:` from the served window object, on a
    COMPLETED run only (R-3)::

        1h · Mar 9 – Oct 3, 2026 (209 days, the 1h default · chart from …)
        · same window: start_date=2026-03-09 end_date=2026-10-04

    plus the start-move reason and the end cap when they apply. `clock` is
    the run's declared clock as the `config:` line names it
    (`config_from_source` → `clock_label`); `the 1h default` only when
    keel-api served `window.default` (submit stamped that an omitted start
    took the clock's default, Q-2422 — never inferred); `same window:` is
    the pair that re-runs this window (`rerun_args_text`). No warm-up count
    (Q-1991): the stored count cannot tell warm-up from a decision to stay
    flat, so the line states only what ran. The dates follow the one display
    rule.

    Round 7 W2 (level 1 on only; BATCH-14 standin 6, J01 Sonnet on the CLI and hosted: its first answer led with the
    105-day default and named no longer one): a default that ran its whole span (``ran.days`` within a day of the
    stamp's ``days``, so the data did not cut it short) ends ``· a longer window takes an earlier start_date``, the
    fact of how more history is asked for. Off, today's line."""
    if str(status or "").lower() not in ("completed", "succeeded"):
        return None
    if not isinstance(window, dict):
        return None
    ran = window.get("ran")
    if not isinstance(ran, dict) or not ran.get("start") or not ran.get("last_bar"):
        return None
    line = f"{_day(ran['start'])} {_RANGE_DASH} {_day(ran['last_bar'])}"
    if isinstance(clock, str) and clock.strip():
        line = f"{clock.strip()} · {line}"
    detail = []
    longer = False
    if isinstance(ran.get("days"), int):
        days = f"{ran['days']:,} days"
        default = window.get("default")
        if isinstance(default, dict) and isinstance(default.get("timeframe"), str):
            days += f", the {default['timeframe']} default"
            span = default.get("days")
            if isinstance(span, int) and not isinstance(span, bool) and ran["days"] >= span - 1:
                from ._toolsets import level1_on

                longer = level1_on()
        detail.append(days)
    if window.get("chart_start"):
        detail.append(f"chart from {_day(window['chart_start'])}")
    if detail:
        line += f" ({' · '.join(detail)})"
    requested = window.get("requested") if isinstance(window.get("requested"), dict) else {}
    req_start, req_end = _parse_date(requested.get("start")), _parse_date(requested.get("end"))
    ran_start, ran_end = _parse_date(ran.get("start")), _parse_date(ran.get("end_exclusive"))
    if req_start is not None and ran_start is not None and req_start != ran_start:
        reason = window.get("start_reason")
        line += f"; start moved from {_day(req_start.isoformat())}"
        if isinstance(reason, str) and reason.strip():
            line += f" — {reason.strip()}"
    if req_end is not None and ran_end is not None and req_end > ran_end:
        line += "; end capped at today"
    rerun = rerun_args_text(window)
    if rerun:
        line += f" · same window: {rerun}"
    if longer:
        line += f" · {LONGER_WINDOW}"
    return line


#: The default window's way to more history, as a fact (round 7 W2, level 1): the run tool's input that asks for it.
LONGER_WINDOW = "a longer window takes an earlier start_date"


def attach_run_facts(
    extra: dict,
    detail: Any,
    *,
    client: Any = None,
    reference: Any = None,
) -> None:
    """Put a run's served facts on an envelope in progress (spec 02 §2.4):

    * `window` — the nested object keel-api serves (spec 03 §2.5), on every
      read that carries it;
    * on a COMPLETED run: `reference` (§2.2), `realism` (§2.6),
      `few_fills_note` (the sample-size fact, formerly a `next`),
      `exposure` (how much of the window held positions, spec 07 §5) and
      `good_result` (the marker's own keys + `halves`, + the library
      overlap when the strategy came from the library).

    Additive and absent-tolerant: an older keel-api that serves none of
    them leaves the envelope as it was. Advisory reads only (the library
    provenance, when a good-result marker needs it); a failure costs the
    clause, never the result.
    """
    if not isinstance(detail, dict):
        return
    window = detail.get("window") if isinstance(detail.get("window"), dict) else None
    if window is not None:
        extra["window"] = window
    # The capital and costs the run was submitted at — known from submission,
    # so it rides every exit, finished or not (Q-2270). 3D-33: with level 1 on, the run's own `applied` block (on
    # `extra` already: the submit's echo) says which costs were a saved default or copied from another run.
    applied = extra.get("applied")
    if applied is not None:
        from ._toolsets import level1_on

        applied = applied if level1_on() else None
    cost_model = cost_model_block(detail, applied)
    if cost_model is not None:
        extra["cost_model"] = cost_model
    if not is_success(detail):
        return
    metrics = detail.get("metrics")
    if isinstance(reference, dict):
        extra["reference"] = reference
    realism = realism_from_metrics(metrics)
    if realism is not None:
        extra["realism"] = realism
    # The money it needs to trade as backtested (design doc 14 §11). Full
    # profile only: the listed connector is for research and backtests, so
    # its realism line keeps the order-count rungs.
    from ._toolsets import is_listed_profile

    guide = None if is_listed_profile() else capital_guide_block(metrics)
    if guide is not None:
        extra["capital_guide"] = guide
    few = few_fills_next(view_metrics(metrics))
    if few:
        extra["few_fills_note"] = few
    # How much of the window held positions (Q-1993's stamp), first-class
    # beside the metrics so an agent reads it without `metrics_raw`.
    exposure = exposure_block(metrics)
    if exposure is not None:
        extra["exposure"] = exposure
    # Which way the positions went (R-003): long / short counts, flips and
    # each side's P&L, first-class beside the metrics.
    sides = sides_block(metrics)
    if sides is not None:
        extra["sides"] = sides
    # The basket's coverage (founder ruling 2026-12-07): the worker's
    # BASKET_PARTIAL note as one line, and the rerun window where every
    # market trades on the window object (`window.full_basket`), so an
    # agent can run it. A copy of the served window: the detail is not
    # mutated.
    basket = basket_block(metrics)
    if basket is not None:
        extra["basket"] = basket
        served = extra.get("window") if isinstance(extra.get("window"), dict) else {}
        extra["window"] = {**served, "full_basket": dict(basket["rerun"])}
    if isinstance(metrics, dict) and metrics.get("good_result"):
        library_window, library_fork = _library_provenance(client, detail.get("strategy_id"))
        good = good_result_block(
            metrics, window, library_window=library_window, library_fork=library_fork
        )
        if good is not None:
            extra["good_result"] = good


def _library_provenance(client: Any, strategy_id: Any) -> tuple[dict | None, bool]:
    """`(entry backtest_window, library_fork)` for a strategy forked from the
    library (`metadata.library_source_slug`), else `(None, False)`."""
    if client is None or not strategy_id:
        return None, False
    try:
        meta = client.get(f"/v1/strategies/{seg(strategy_id)}")
    except Exception:  # noqa: BLE001 — a clause, never the result
        return None, False
    slug = None
    if isinstance(meta, dict):
        metadata = meta.get("metadata") if isinstance(meta.get("metadata"), dict) else {}
        slug = meta.get("library_source_slug") or metadata.get("library_source_slug")
    if not isinstance(slug, str) or not slug:
        return None, False
    try:
        entry = client.get(f"/v1/library/{seg(slug)}")
    except Exception:  # noqa: BLE001 — the fork is known; its window is not
        return None, True
    window = entry.get("backtest_window") if isinstance(entry, dict) else None
    return (window if isinstance(window, dict) else None), True


# ── Level 1: a run's record, its series and totals, what was tried (lane D4) ──────────────────────────────────────
#
# keel-api's level 1 reads of one run (handoffs/B-5.md §2), each a GET under ``/v1/backtests/{id}/`` behind the
# capability ``series``, and lane C4's ``POST /v1/find`` (question ``tried``, capability ``find``). Every number is
# the service's: this module relays and labels, it computes nothing. An addition a caller did not ask for degrades
# to a stated "not read" (``None`` plus a note); an input the caller gave is asked with ``strict`` and its refusal
# is the result.

#: The capability the run reads and the run inputs sit behind (handoffs/B-5.md §4).
SERIES_CAPABILITY = "series"
#: The capability of the comparable verdict (handoffs/B-6.md §5).
COMPARABLE_CAPABILITY = "comparable"
#: The capability of the trades read's measure ids and ``held_during`` (handoffs/B-4.md §3).
MEASURES_CAPABILITY = "measures"
#: The capability of ``POST /v1/find`` (handoffs/C4.md).
FIND_CAPABILITY = "find"

#: What a caller reads where a level 1 read could not be made (an older keel-api mid-roll answers 404 there).
NOT_READ = "not read: this Keel service did not answer the read"


def level1_on_for(capability: str) -> bool:
    """Level 1 is on for this caller and its service lists ``capability``."""
    from ._toolsets import level1_on

    return level1_on(capability)


#: The parts :func:`run_read` reads, closed: mcp-server's ``tests/test_hosted_tool_routes.py`` writes each filled route
#: (``GET /v1/backtests/{}/<part>``) into the hosted routes fixture, and keel-api's connector-scope test checks each.
RUN_READ_PARTS = ("record", "holdings", "orders", "series", "totals")


def detail_params() -> dict[str, str]:
    """The run read's query (``GET /v1/backtests/{id}``): with level 1 on and ``variations`` listed it asks for the
    run's variation (round 3b RW-2: ``{ref, description}`` or null, so a variation run is labelled on every read);
    otherwise none, today's read."""
    return {"include": "variation"} if level1_on_for("variations") else {}


def run_read(
    client: Any, backtest_id: str, part: str, *, strict: bool = False, **params: Any
) -> Any:
    """``GET /v1/backtests/{id}/{part}`` with the non-empty ``params``; ``part`` is one of :data:`RUN_READ_PARTS`.

    ``strict``: the caller asked for this read, so its refusal is the result. Otherwise any ``KeelError`` reads as
    ``None`` (the addition is not served, and says so), and a programming error still propagates."""
    from keel.errors import KeelError

    if part not in RUN_READ_PARTS:
        raise ValueError(f"run_read: {part!r} is not one of {RUN_READ_PARTS}")
    query = {k: v for k, v in params.items() if v not in (None, "", False)}
    try:
        answer = client.get(f"/v1/backtests/{seg(backtest_id)}/{seg(part)}", **query)
    except KeelError:
        if strict:
            raise
        return None
    return answer if isinstance(answer, dict) else None


def tried_block(client: Any, ref: Any) -> dict | None:
    """Lane C3's ``tried`` block for ``ref`` (a strategy or a version), read through ``POST /v1/find``.

    ``{"sentence", "family", "account", "ref"}`` as served, or ``None`` when ``find`` is not listed, there is no
    reference, or the read fails (an addition, never the result)."""
    if not ref or not level1_on_for(FIND_CAPABILITY):
        return None
    from keel.errors import KeelError

    try:
        answer = client.post("/v1/find", json={"question": "tried", "ref": str(ref)})
    except KeelError:
        return None
    tried = answer.get("tried") if isinstance(answer, dict) else None
    if not isinstance(tried, dict):
        return None
    out = {"ref": str(ref)}
    for key in ("sentence", "family", "account", "chosen", "elsewhere", "rule"):
        if tried.get(key) is not None:
            out[key] = tried[key]
    for key in ("frozen",):
        if isinstance(answer, dict) and key in answer:
            out[key] = answer[key]
    return out


def _record_value(record: Any, path: str) -> Any:
    node = record
    for part in path.split("."):
        if not isinstance(node, dict):
            return None
        node = node.get(part)
    return node


def conditions_block(answer: Any) -> dict | None:
    """The run's conditions and coverage from ``GET /record``: Keel's own paragraph, and the fields an agent cites.

    ``words`` is the service's paragraph, unchanged (handoffs/B-5.md §4). ``not_recorded`` lists what an older run
    never recorded: shown, never filled in. ``days`` and ``coins`` are what every number of this run is over."""
    if not isinstance(answer, dict) or not isinstance(answer.get("record"), dict):
        return None
    record = answer["record"]
    coins = _record_value(record, "coverage.coins.in_run")
    days = _record_value(record, "coverage.days")
    block: dict[str, Any] = {
        "words": answer.get("words"),
        "source": answer.get("source"),
        "not_recorded": answer.get("not_recorded") or [],
        "days": (
            {k: days.get(k) for k in ("count", "first", "last") if k in days}
            if isinstance(days, dict)
            else None
        ),
        "coins": ({"count": len(coins), "names": coins} if isinstance(coins, list) else None),
        "pick_day": _record_value(record, "conditions.market.pick_day"),
        "traded_from": _record_value(record, "coverage.traded_from"),
        "start_moved": _record_value(record, "coverage.start_moved"),
        "requested": answer.get("requested"),
        "frictions": _record_value(record, "conditions.frictions"),
        "capital": _record_value(record, "conditions.capital"),
        "build": answer.get("build"),
    }
    universe = answer.get("universe")
    if (
        isinstance(universe, dict)
        and block["coins"] is None
        and isinstance(universe.get("coins"), list)
    ):
        block["coins"] = {
            "count": len(universe["coins"]),
            "names": universe["coins"],
            "from": "its universe",
        }
    gap = answer.get("coins")
    if isinstance(gap, dict) and isinstance(block.get("coins"), dict):
        # 3D-2: the record route (level 1) names the listed coins with no data in the window
        # (``{named, with_data, no_data, line}``); absent when every listed coin ran, so the block is today's.
        # Q-10680: and why (``why``), with a re-pick's left-out names in ``picked_out``, never in ``no_data``.
        block["coins"] = {
            **block["coins"],
            **{k: gap[k] for k in ("named", "no_data", "picked_out", "why", "line") if k in gap},
        }
    if record.get("output_hash"):
        block["output_hash"] = record["output_hash"]
    first_day = covered_day_of(block.get("traded_from"))
    if first_day is not None:
        block["first_trading_day"] = first_day
        block["first_trading_day_line"] = first_trading_day_line(block["traded_from"], first_day)
        if isinstance(block.get("words"), str) and "labelled" in block["first_trading_day_line"]:
            # The service's paragraph names the bar by its label; the text the model reads (a block's `line`
            # before its `words`) carries both, so the two days are explained where they meet.
            block["line"] = f"{block['words']} {block['first_trading_day_line']}"
    return {k: v for k, v in block.items() if v is not None}


def covered_day_of(instant: Any) -> str | None:
    """The UTC day a bar stamped ``instant`` covers, ``YYYY-MM-DD``, by the platform's one covered-day rule
    (``timeframes.covered_day``: a close-labelled bar at 00:00 covers the day before). A bare day is that day.

    RW-11 (round 3b item 8): the run's record names its first traded bar by its label, the series and totals by
    the day it covers; one run then read as starting on two days. Every first trading day this module states is
    this one."""
    if not isinstance(instant, str) or not instant:
        return None
    from datetime import datetime, timezone

    from timeframes import covered_day

    text = instant.strip()
    try:
        if len(text) == 10:
            return date.fromisoformat(text).isoformat()
        stamp = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return covered_day(stamp).isoformat()


def first_trading_day_line(traded_from: Any, first_day: str) -> str:
    """One sentence for the first day after warm-up, naming the bar's label when it reads as another day."""
    line = (
        f"Trading from {first_day}, the first day after warm-up, as the series, totals and volatility count "
        "days"
    )
    label = str(traded_from)
    if len(label) > 10 and label[:10] != first_day:
        line += f" (its bar is labelled {label[:16]} UTC, the close of that day)"
    return line + "."


def _source_money(value: Any) -> str:
    number = _number(value)
    if number is None:
        return "not kept"
    sign = MINUS if number < 0 else "+"
    return f"{sign}${abs(number):,.2f}"


#: The sign rule of the parts of ``by_source`` (and of the same parts by coin and by side), served beside them
#: (RW-13, round 3b item 8): carry received is a negative ``funding`` beside "carry received" in the line.
BY_SOURCE_SIGNS = (
    "`price` is plus for a gain; `funding` is plus when carry was paid and minus when it was received; `fees` "
    "and `slippage` are plus when paid. So price − funding − fees − slippage + remainder = the P&L, by coin "
    "and by side as well."
)


def by_source_block(totals: Any) -> dict | None:
    """``GET /totals`` as the run's P&L by source over a stretch, with carry apart from price (T6).

    The service's numbers verbatim (``price − funding − fees − slippage + remainder = whole.pnl``; ``funding`` is
    plus when paid). ``line`` names each part in words."""
    if not isinstance(totals, dict) or not isinstance(totals.get("whole"), dict):
        return None
    parts = totals.get("by_source") if isinstance(totals.get("by_source"), dict) else {}
    stretch = totals.get("stretch") if isinstance(totals.get("stretch"), dict) else {}
    carry = _number(parts.get("funding"))
    carry_words = (
        "carry not kept"
        if carry is None
        else (
            f"carry paid {_source_money(carry).lstrip('+')}"
            if carry >= 0
            else f"carry received {_source_money(-carry).lstrip('+')}"
        )
    )
    # 3C-25: `whole.return` is a fraction (0.0318); the line prints it as the percent a person reads (+3.18%).
    fraction = _number(totals["whole"].get("return"))
    as_percent = (
        f" ({_signed(fraction * 100.0, 2, '%')} of the equity at the stretch's start)"
        if fraction is not None
        else ""
    )
    line = (
        f"Over {stretch.get('days', '—')} days ({stretch.get('start', '—')} to {stretch.get('end', '—')}): "
        f"P&L {_source_money(totals['whole'].get('pnl'))}{as_percent}: price {_source_money(parts.get('price'))}, {carry_words}, "
        f"fees {_source_money(parts.get('fees')).lstrip('+')}, slippage {_source_money(parts.get('slippage')).lstrip('+')}"
    )
    if _number(totals.get("remainder")) is not None:
        line += f", remainder {_source_money(totals['remainder'])}"
    block = {
        "line": line + ".",
        "signs": BY_SOURCE_SIGNS,
        "source": totals.get("source"),
        "stretch": stretch or None,
        "whole": totals.get("whole"),
        "by_source": parts or None,
        "remainder": totals.get("remainder"),
        "remainder_is": totals.get("remainder_is"),
        "not_kept": totals.get("not_kept") or [],
        "restore": totals.get("restore"),
    }
    return {k: v for k, v in block.items() if v is not None}


def volatility_block(series: Any) -> dict | None:
    """Realised volatility and where trading starts, from ``GET /series`` (the service's figure and measure)."""
    if not isinstance(series, dict):
        return None
    block: dict[str, Any] = {}
    if isinstance(series.get("volatility"), dict):
        block["volatility"] = series["volatility"]
    if isinstance(series.get("warmup"), dict):
        block["warmup"] = series["warmup"]
    if series.get("first") is not None:
        block["days"] = {
            "first": series.get("first"),
            "last": series.get("last"),
            "count": series.get("count"),
        }
    if isinstance(series.get("measures"), dict):
        block["measures"] = series["measures"]
    if series.get("funding_basis") is not None:
        block["carry_basis"] = series["funding_basis"]
    return block or None


def series_answer(series: Any, *, keep_days: bool = True) -> dict | None:
    """One run's ``GET /series`` answer as a tool serves it: verbatim, minus nothing but (optionally) the days."""
    if not isinstance(series, dict):
        return None
    if keep_days:
        return series
    return {k: v for k, v in series.items() if k not in ("days", "weights", "by_coin")}


def measures_block(record_answer: Any, series: Any = None) -> dict:
    """The measure behind each number a run's answer quotes: ``{stored key or field: measure id}``.

    From the service only: ``GET /record``'s ``measures`` (each stored key's id, by the run's stamps; lane B-4's
    ``stored_measures``) and ``GET /series``' own ids. A number with no id here reads "not stated"."""
    stated: dict[str, Any] = {}
    served = record_answer.get("measures") if isinstance(record_answer, dict) else None
    if isinstance(served, dict):
        stated.update(served)
    if isinstance(series, dict):
        for field, measure in (series.get("measures") or {}).items():
            stated.setdefault(f"series.{field}", measure)
        vol = series.get("volatility")
        if isinstance(vol, dict) and vol.get("measure"):
            stated.setdefault("volatility", vol["measure"])
    block: dict[str, Any] = {"ids": stated}
    if not isinstance(served, dict):
        block["stored_metrics"] = "not stated by this Keel service"
    return block


# ── Round 3b item 34 (level 2 costs L2-14, L2-25, L2-26) ─────────────────────────────────────────────────────────

#: The keys of a run's stored ``metrics.store`` that name the server's own store folder and build (L2-26): a
#: folder named for its first day was read as "history back to May 2023". Left out of every answer at level 1.
STORE_INTERNAL_KEYS = ("root", "build_id")


def without_store_path(metrics: Any) -> Any:
    """``metrics`` with ``store.root`` and ``store.build_id`` left out while level 1 is on; otherwise (and for
    anything that is not a metrics dict) the same object, so off the answer is today's bytes. A copy, never the
    caller's dict changed in place."""
    from ._toolsets import level1_on

    if not isinstance(metrics, dict) or not isinstance(metrics.get("store"), dict):
        return metrics
    if not any(key in metrics["store"] for key in STORE_INTERNAL_KEYS) or not level1_on():
        return metrics
    store = {k: v for k, v in metrics["store"].items() if k not in STORE_INTERNAL_KEYS}
    return {**metrics, "store": store}


def unrepeated_metrics(metrics: Any, summary: Any) -> Any:
    """L1-05 (Q-10362), level 1: the stored metrics block (``metrics_raw``) without the members ``summary_metrics``
    already says. A member leaves only when ``summary`` carries the same fact under a name it is served by: its own,
    its era's name for a trade key (:func:`era_metrics`: Era B's ``win_rate`` is ``position_win_rate``), or, for the
    worker's unsigned ``max_drawdown``, the signed ``max_drawdown_pct`` (:func:`signed_drawdown`: one drawdown, one
    sign). A number matches by its magnitude to 9 significant digits, so a sign the summary added is the same fact.
    Every other member stays verbatim, so the two blocks together are still every stored metric. Off (or anything
    that is not a dict), the same object: today's bytes."""
    from ._toolsets import level1_on

    if not isinstance(metrics, dict) or not isinstance(summary, dict) or not level1_on():
        return metrics

    def fact(value: Any) -> Any:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return ("s", value) if isinstance(value, str) else None
        return ("n", float(f"{abs(float(value)):.9g}"))

    renames = _ERA_KEYS[trade_era(metrics)]
    kept: dict[str, Any] = {}
    for key, value in metrics.items():
        said = fact(value)
        names = renames.get(key, ()) if key in _TRADE_FAMILY else (key,)
        if key == "max_drawdown":
            names = (*names, "max_drawdown_pct")
        if said is not None and any(n in summary and fact(summary[n]) == said for n in names):
            continue
        kept[key] = value
    return kept


def fee_share_block(metrics: Any) -> dict | None:
    """What a run's fee share is a share of (L2-25), at level 1: ``fees_pct_of_net_profit`` is fees over the
    profit left after them (it can pass 100%), so "fees ate 73% of the net profit" misreads it; the part of the
    profit fees took is ``fees_pct_of_gross_profit``. Both as stored; ``None`` when neither is or level 1 is
    off."""
    from ._toolsets import level1_on

    if not isinstance(metrics, dict) or not level1_on():
        return None
    gross = _number(metrics.get("fees_pct_of_gross_profit"))
    net = _number(metrics.get("fees_pct_of_net_profit"))
    if gross is None and net is None:
        return None
    parts = []
    if gross is not None:
        parts.append(f"Fees took {gross:.2f}% of the gross profit (fees_pct_of_gross_profit)")
    if net is not None:
        parts.append(
            f"fees_pct_of_net_profit {net:.2f}% is fees over the profit left after them, so it is not a share "
            "of the profit and can pass 100%"
        )
    line = "; ".join(parts)
    return {
        "line": line[0].upper() + line[1:] + ".",
        "fees_pct_of_gross_profit": gross,
        "fees_pct_of_net_profit": net,
    }


# ── Round L2 (lane C1): optional reads as `more`, never as the next call ──────────────────────────────────────

#: What ``keel_backtest_summarize`` adds to a finished run's own answer (L2-21, the words 3D-32 gave its next call).
SUMMARIZE_ADDS = (
    "its P&L by source (price and carry), its volatility, the measure behind each number, and with `periods` "
    "its return by month or quarter"
)


#: R8W item 4 (host walk 2026-12-16b, claude.ai P1): a run's answer offered the Check's plan call in ``more`` with
#: what it adds, and Opus closed with "Want me to plan one and show you what it would use from your allowance before
#: running it?": the entry said nothing of what a plan call spends, and the hosted words beside it (the RESEARCH
#: instruction, the plan tool's description) say a plan states "what it spends" before the run. The fact rides every
#: study plan a ``more`` entry offers, said once, here.
PLAN_SPENDS_WORDS = (
    "planning spends nothing; only a run of the plan counts toward the studies allowance"
)


def more_entry(tool: str, args: dict[str, Any], adds: str) -> dict[str, Any]:
    """One optional read an answer offers (the level 2 plan's ``more``): the call, filled in, and what it adds. An
    answer's ``next_call`` names only what its own state needs (Opus follows a ``next_call``, audit F-1), so a read
    that only adds goes here. A study plan's entry also says what planning spends (:data:`PLAN_SPENDS_WORDS`)."""
    if tool == "keel_research_plan":
        adds = f"{adds} ({PLAN_SPENDS_WORDS})"
    return {"tool": tool, "args": dict(args), "adds": adds}


#: L2-22 (T15, W16): what the by-coin and by-period reads add to a summary.
POSITIONS_ADDS = "positions and P&L by coin, with the five best and five worst positions"
PERIODS_ADDS = "return, max drawdown and positions opened by month (`quarterly`: by quarter)"
#: Skill test 2 (``level-2-runs/SCORES-skills2.md`` §1.3, W16): the read that turned W16 from partial to pass on both
#: models was one summarize with ``series="totals"`` and ``periods="monthly"``; the summary's own period entry named
#: the month table only, and backtest-and-analyze, which names the pair, was never opened when offered.
TOTALS_ADDS = "P&L by coin and by side over the run, the parts summing to the whole"


def breakdown_more(backtest_id: Any, args: dict) -> dict[str, Any] | None:
    """The ``more`` entry for a finished run's breakdown: ONE ``keel_backtest_summarize`` with ``series="totals"``
    (P&L by coin, by side) where the service lists ``series`` and this call did not ask for totals, and
    ``periods="monthly"`` where this call asked for no period table. ``None`` when this call asked for both."""
    call: dict[str, Any] = {"backtest_id": backtest_id}
    adds: list[str] = []
    if args.get("series") != "totals" and level1_on_for(SERIES_CAPABILITY):
        call["series"] = "totals"
        adds.append(TOTALS_ADDS)
    if not args.get("periods"):
        call["periods"] = "monthly"
        adds.append(PERIODS_ADDS)
    if not adds:
        return None
    return more_entry("keel_backtest_summarize", call, "; ".join(adds))


def activity_block(series: Any, metrics: Any, conditions: Any = None) -> dict | None:
    """L2-22 (A-25, W23): the days a run placed an order on, and its orders a day, as one line.

    The days with an order are the series days whose ``turnover`` (traded value over cash, that day) is above
    zero, read from the series a summary already reads; only when the series answered every day of the run (no
    ``next_start``) and kept turnover. The orders are the run's stored ``total_orders``; a day is a covered day
    (the series' days, else the record's). Nothing is asked for: ``None`` when neither count can be read. W23 read
    a 113 KB year of days to count them."""
    rows = series.get("days") if isinstance(series, dict) else None
    complete = isinstance(rows, list) and bool(rows) and not series.get("next_start")
    days: Any = len(rows) if complete else None
    if days is None and isinstance(conditions, dict) and isinstance(conditions.get("days"), dict):
        days = conditions["days"].get("count")
    days = int(days) if isinstance(days, int) and not isinstance(days, bool) and days > 0 else None
    turnovers = [_number(r.get("turnover")) if isinstance(r, dict) else None for r in rows or []]
    traded = (
        sum(1 for t in turnovers if t is not None and t > 0)
        if complete and turnovers and all(t is not None for t in turnovers)
        else None
    )
    orders = _number(metrics.get("total_orders")) if isinstance(metrics, dict) else None
    if days is None or (traded is None and orders is None):
        return None
    block: dict[str, Any] = {"days": days}
    if traded is not None:
        block["trading_days"] = traded
    if orders is not None:
        block["orders"] = int(orders) if float(orders).is_integer() else orders
        block["orders_a_day"] = round(orders / days, 2)
    count = f"{block['orders']:,}" if orders is not None else None
    if traded is not None and orders is not None:
        line = f"Orders on {traded} of {days} days; {count} orders, {orders / days:.1f} a day."
    elif traded is not None:
        line = f"Orders on {traded} of {days} days."
    else:
        line = f"{count} orders over {days} days, {orders / days:.1f} a day."  # type: ignore[operator]
    return {"line": line, **block}


def _tried_configs(tried: Any) -> int | None:
    """The configs tried of a run's ``tried`` block, as served (``family.configs``) or as cut (``configs``)."""
    if not isinstance(tried, dict):
        return None
    family = tried.get("family") if isinstance(tried.get("family"), dict) else {}
    for value in (tried.get("configs"), family.get("configs")):
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            return value
    return None


def check_more(
    strategy_id: Any, sequence: Any, *, tried: Any = None, varied: Any = False
) -> dict | None:
    """L2-23 (T16; W28, W25, J06): the Check a run's tried count and cost block point to, as a ``more`` entry: its
    plan call on the run's own version (planning spends nothing). The Check discounts the Sharpe for the configs
    tried and runs the result under higher costs and delay, with where costs break it even. ``None`` where Research
    is not served, or with no version a study can name.

    A variation (``varied``: the run's served ``variation`` block, or the inputs that made it) is not a saved
    version, and a study names a saved version (L2-9). F119 (open list L3-08): its entry is the save of the settings
    it applied (``variation.applied``) on its base version, the one call that makes a version a Check can read;
    ``None`` for a variation that applied no settings (a pick day alone)."""
    from ._toolsets import research_served

    if not research_served():
        return None
    if varied:
        return _save_variation_more(strategy_id, sequence, varied)
    from .strategy_get import study_ref

    subject = study_ref(strategy_id, sequence)
    if subject is None:
        return None
    configs = _tried_configs(tried)
    tries = f"the {configs} configs tried" if configs else "the configs tried"
    adds = (
        f"the Sharpe discounted for {tries}, and the result under higher costs and delay, with where costs "
        "break it even"
    )
    return more_entry("keel_research_plan", {"template": "check", "subjects": [subject]}, adds)


#: F119 (L3-08): what saving a variation's settings adds, on a variation run's answer.
SAVE_VARIATION_ADDS = (
    "this run's settings saved as a new version on its base (nothing is run), the version a Check, a map or a "
    "paper run can then name"
)


def _save_variation_more(strategy_id: Any, sequence: Any, varied: Any) -> dict | None:
    """F119: the save of a variation's applied settings as a ``more`` entry, or None (nothing applied, no base)."""
    applied = None
    if isinstance(varied, dict):
        applied = (
            varied.get("applied") if isinstance(varied.get("applied"), dict) else varied.get("set")
        )
    if not isinstance(applied, dict) or not applied:
        return None
    if not isinstance(strategy_id, str) or not strategy_id:
        return None
    if not isinstance(sequence, int) or isinstance(sequence, bool) or sequence < 1:
        return None
    return more_entry(
        "keel_strategy_compose",
        {"strategy_id": strategy_id, "base": sequence, "settings": dict(applied)},
        SAVE_VARIATION_ADDS,
    )


#: L2-23 (T16, J06): what the entries study adds to a positions read.
ENTRIES_ADDS = "what returns did around its entries and exits, against random dates"


def entries_more(client: Any, backtest_id: str) -> dict | None:
    """L2-23 (T16; J06, all three tiers): the entries study of the run's own version, as a ``more`` entry on a
    positions summary ("what does price do after my entries"). The positions read names no strategy, so the run's
    row is read ONCE, and only where level 1 is on and Research is served; a read that fails, a variation, or a run
    with no version a study can name offers nothing."""
    from ._toolsets import level1_on, research_served

    if client is None or not level1_on() or not research_served():
        return None
    from keel.errors import KeelError

    from .strategy_get import study_ref

    try:
        detail = client.get(f"/v1/backtests/{seg(backtest_id)}", **detail_params())
    except KeelError:
        return None
    if not isinstance(detail, dict) or detail.get("variation"):
        return None
    subject = study_ref(detail.get("strategy_id"), detail.get("sequence_number"))
    if subject is None:
        return None
    return more_entry(
        "keel_research_plan", {"template": "entries", "subjects": [subject]}, ENTRIES_ADDS
    )


def add_more(extra: dict, *entries: dict[str, Any] | None) -> None:
    """Append ``entries`` (each :func:`more_entry`, ``None`` skipped) to ``extra["more"]``, level 1 only: with it
    off nothing is added, so the answer is today's."""
    from ._toolsets import level1_on

    kept = [entry for entry in entries if entry is not None]
    if kept and level1_on():
        extra.setdefault("more", []).extend(kept)


def funding_words(metrics: Any) -> str | None:
    """L2-24 (T5; J08 Haiku read a carry received as a cost): the run's stored ``funding.cumulative_funding`` in
    words, beside the block, level 1 only. The worker writes it plus when carry was paid and minus when it was
    received (``portfolio_result.funding_stats``); ``view.metrics.carry`` serves the same money with the other sign
    (:func:`_carry`), so one answer held one quantity with two signs and no word. ``None`` when the run stored no
    figure or level 1 is off. No number changes."""
    from ._toolsets import level1_on

    if not isinstance(metrics, dict) or not isinstance(metrics.get("funding"), dict):
        return None
    cumulative = _number(metrics["funding"].get("cumulative_funding"))
    if cumulative is None or not level1_on():
        return None
    if cumulative > 0:
        said = f"Carry paid ${cumulative:,.2f}"
    elif cumulative < 0:
        said = f"Carry received ${-cumulative:,.2f}"
    else:
        said = "No carry paid or received"
    return (
        f"{said}: funding.cumulative_funding is plus when carry was paid and minus when it was received; "
        "view.metrics.carry is the same money as P&L, plus when received."
    )


# ── Round L2, L2-26 (audit A-5): restatements and internal hashes leave the run and summarize answers ──────────

#: What the tried count's breakdown read adds (L2-26: the breakdowns leave the run's answer, one read away).
TRIED_BREAKDOWN_ADDS = (
    "the tried count by who ran each config (you or your agent, Keel's grids, the source) and runs apart from "
    "configs, for this strategy and the account"
)
#: A run's conditions members that restate another member or name the build (A-5): ``line`` is ``words`` and
#: ``first_trading_day_line`` joined; ``build`` and ``output_hash`` are the run read's (``keel_get`` of the run).
_CONDITIONS_CUT = ("line", "build", "output_hash")
#: What a variation's change says once it names its address, its values and its words.
_CHANGE_KEPT = ("address", "from", "to", "words")


def _carried_as_applied(setting: Any, applied: Any) -> bool:
    """A setting row everything of which another key says: carried as asked (``status: carried``, from ``set``), at
    the address it was named by, with the value ``variation.applied`` holds there."""
    return (
        isinstance(setting, dict)
        and isinstance(applied, dict)
        and setting.get("status") == "carried"
        and setting.get("source") == "set"
        and setting.get("address") is not None
        and setting.get("named") == setting.get("address")
        and setting.get("address") in applied
        and applied[setting["address"]] == setting.get("value")
    )


#: F118 (open list L1-40; Q-10235): A-5's other internal copies a variation's answer carried: the varied text's hash,
#: the compiled program's hash and the stored blob's id. No tool takes them and no card reads them; the version and
#: the run read name the variation (``ref``, ``identity.config_identity``).
_VARIATION_INTERNALS = ("source_hash", "program", "blob_id")


def _variation_cut(variation: dict, coins: Any) -> dict:
    out = {k: v for k, v in variation.items() if k not in _VARIATION_INTERNALS}
    identity = out.get("identity")
    if isinstance(identity, dict) and identity.get("config_identity"):
        out["identity"] = {"config_identity": identity["config_identity"]}
    settings = out.get("settings")
    if isinstance(settings, list):
        kept = [s for s in settings if not _carried_as_applied(s, out.get("applied"))]
        if kept:
            out["settings"] = kept
        else:
            out.pop("settings")
    changes = out.get("changes")
    if isinstance(changes, list):
        out["changes"] = [
            {k: c[k] for k in _CHANGE_KEPT if k in c} if isinstance(c, dict) else c for c in changes
        ]
    if isinstance(coins, list) and coins:
        picked = out.get("coins")
        if isinstance(picked, dict) and picked.get("names") == coins:
            out["coins"] = {k: v for k, v in picked.items() if k != "names"}
        resolution = out.get("universe_resolution")
        if isinstance(resolution, dict) and resolution.get("resolved") == coins:
            out["universe_resolution"] = {k: v for k, v in resolution.items() if k != "resolved"}
    return out


def _tried_cut(tried: dict) -> tuple[dict, dict | None]:
    """``(tried as its sentence, ref and configs; the breakdown read as a more entry or None)``."""
    out: dict[str, Any] = {"ref": tried.get("ref"), "sentence": tried.get("sentence")}
    configs = _tried_configs(tried)
    if configs is not None:
        out["configs"] = configs
    for key in ("chosen", "frozen"):
        if tried.get(key) is not None:
            out[key] = tried[key]
    cut = {k for k in tried if k not in out and tried.get(k) is not None}
    entry = None
    if cut and tried.get("ref"):
        entry = more_entry(
            "keel_find", {"question": "tried", "ref": tried["ref"]}, TRIED_BREAKDOWN_ADDS
        )
    return {k: v for k, v in out.items() if v is not None}, entry


def without_restatements(envelope: Any) -> Any:
    """L2-26 (audit A-5, F-11): a run's or a summary's answer with what restates another key, or names an internal
    hash, left out, while level 1 is on; off (or for anything that is not a dict) the same object, so the answer is
    today's bytes. About 4,100 characters of a level 1 run answer (20%) were these, and in Claude Code the model
    reads the whole JSON, so a restatement is removed, never moved (QD-91). Every fact stays where the model reads
    it, or one named read away (QD-94):

    * ``variation.identity`` keeps ``config_identity``; its other hashes name the computation's parts (the full
      identity is the run's own read); ``source_hash``, ``program`` and ``blob_id`` leave (F118);
    * ``variation.settings`` keeps the rows another key does not already say (:func:`_carried_as_applied`);
    * ``variation.changes[]`` keeps address, from, to and words (the label is in the words);
    * the coins once: ``variation.coins.names`` and ``variation.universe_resolution.resolved`` leave when
      ``conditions.coins.names`` holds the same list;
    * ``conditions`` drops ``line`` (its ``words`` and ``first_trading_day_line`` joined), ``build`` and
      ``output_hash``;
    * ``tried`` keeps its sentence, ``ref`` and ``configs``; the breakdowns are the ``keel_find`` tried read, named
      in ``more``;
    * ``fee_share``'s line says the gross share, and what ``fees_pct_of_net_profit`` is, without restating the
      numbers its own members hold.

    A copy: the caller's dict is not changed in place."""
    from ._toolsets import level1_on

    if not isinstance(envelope, dict) or not level1_on():
        return envelope
    out = dict(envelope)
    conditions = out.get("conditions")
    coins = None
    if isinstance(conditions, dict):
        out["conditions"] = {k: v for k, v in conditions.items() if k not in _CONDITIONS_CUT}
        if isinstance(conditions.get("coins"), dict):
            coins = conditions["coins"].get("names")
    if isinstance(out.get("variation"), dict):
        out["variation"] = _variation_cut(out["variation"], coins)
    tried = out.get("tried")
    if isinstance(tried, dict) and isinstance(tried.get("sentence"), str):
        out["tried"], entry = _tried_cut(tried)
        if entry is not None:
            out["more"] = [*(out.get("more") or []), entry]
    fee_share = out.get("fee_share")
    if isinstance(fee_share, dict):
        out["fee_share"] = fee_share_cut(fee_share)
    return out


def fee_share_cut(fee_share: dict) -> dict:
    """L2-26: a fee share block whose ``line`` says the gross share and what ``fees_pct_of_net_profit`` is, without
    restating the numbers its own members hold; the block unchanged when it serves no gross share. The run's answer
    and each row of a compare's ``fee_share_by_run`` (F117, open list L1-13) say it the same way."""
    gross = _number(fee_share.get("fees_pct_of_gross_profit"))
    net = _number(fee_share.get("fees_pct_of_net_profit"))
    if gross is None:
        return fee_share
    line = f"Fees took {gross:.2f}% of the gross profit (fees_pct_of_gross_profit)"
    if net is not None:
        line += (
            "; fees_pct_of_net_profit is fees over the profit left after them, not a share of it"
        )
    return {**fee_share, "line": line + "."}


def tried_cut(tried: dict) -> tuple[dict, dict | None]:
    """:func:`_tried_cut` for a compare's ``tried`` rows (F117): the run's cut, one row at a time."""
    return _tried_cut(tried)


#: The unit of each return field a run's answer may serve (3C-25): the worker stores its returns in percent
#: (``Total Return [%]`` → ``total_return``, 3.179 is 3.18%), keel-api's slice and period tables say ``_pct``, and
#: the series and totals reads serve a fraction (0.0318 is 3.18%). No value changes; the unit is said beside it.
PERCENT = "percent (3.18 means 3.18%)"
RETURN_UNITS: tuple[tuple[str, str], ...] = (
    ("summary_metrics.total_return", PERCENT),
    ("summary_metrics.total_return_pct", PERCENT),
    ("metrics_raw.total_return", PERCENT),
    ("metrics_raw.total_return_pct", PERCENT),
    ("slice.return_pct", PERCENT),
    ("periods.rows[].return_pct", PERCENT),
    ("periods.run.return_pct", PERCENT),
    (
        "by_source.whole.return",
        "fraction of the equity at the stretch's start (0.0318 means 3.18%)",
    ),
    ("totals.whole.return", "fraction of the equity at the stretch's start (0.0318 means 3.18%)"),
    (
        "series.days[].return",
        "fraction of the equity at the end of the day before (0.0012 means 0.12%)",
    ),
)


def _served_at(envelope: Any, path: str) -> bool:
    node = envelope
    for part in path.split("."):
        if part.endswith("[]"):
            node = node.get(part[:-2]) if isinstance(node, dict) else None
            if not isinstance(node, list):
                return False
            node = next((row for row in node if isinstance(row, dict)), None)
            continue
        if not isinstance(node, dict) or part not in node:
            return False
        node = node[part]
    return True


def return_units(envelope: Any) -> dict[str, str] | None:
    """``{field path: unit}`` for each return field ``envelope`` serves, while level 1 is on (3C-25); ``None``
    otherwise, so off the answer is today's. Two returns of one run in two units (3.179 and 0.0318) then read as
    one number."""
    from ._toolsets import level1_on

    if not isinstance(envelope, dict) or not level1_on():
        return None
    units = {path: unit for path, unit in RETURN_UNITS if _served_at(envelope, path)}
    return units or None


# ── Round L2, L2-27 (audit A-6): one clause for each pair that differs, then the read that defines them ─────

#: L2-27 (A-6): the read that defines every measure id, named once after the clauses.
MEASURES_READ_LINE = 'Each id is defined by keel_find(question="measures").'
#: A served definition's three parts, in order (``research.measures.Measure.definition``: what it reads; which days
#: it counts; how it annualises), and the verb a clause says each with.
_DEFINITION_VERBS = ("reads", "counts", "annualises as")
#: Where a part's distinguishing words end: the next clause boundary after the words its family shares.
_CLAUSE_END = re.compile(r"[,;:]\s")


def _definition_parts(definition: str) -> list[str] | None:
    """``[reads, counts, annualised]`` of one served definition, or ``None`` when it does not read as three parts.
    Split from the right: what it reads may hold "; ", the other two never do (``research.measures``)."""
    parts = definition.strip().rstrip(".").rsplit("; ", 2)
    return parts if len(parts) == 3 and all(parts) else None


def _distinguishing(texts: list[str]) -> list[str] | None:
    """Each text from its first word that differs from the others to the next clause boundary, with the words all
    share before it left out; ``None`` when what is left does not tell every text apart."""
    words = [t.split(" ") for t in texts]
    shared = 0
    while all(len(w) > shared + 1 for w in words) and len({w[shared] for w in words}) == 1:
        shared += 1
    start = len(" ".join(words[0][:shared])) + (1 if shared else 0)
    cut = []
    for text in texts:
        end = _CLAUSE_END.search(text, start)
        cut.append(text[start : end.start() if end else len(text)])
    return cut if all(cut) and len(set(cut)) == len(cut) else None


def _pair_clause(members: list[str], defined: dict[str, Any]) -> str:
    """One clause for a family's members in one answer: the first part of their definitions that tells them apart,
    each member with its distinguishing words (``sharpe.engine.window counts every bar of the window;
    sharpe.engine.active counts the bars from the first produced weight on``). A definition that does not read as
    three parts is said whole."""
    parts = [_definition_parts(str(defined[m])) for m in members]
    if all(p is not None for p in parts):
        for index, verb in enumerate(_DEFINITION_VERBS):
            texts = [p[index] for p in parts]  # type: ignore[index]
            if len(set(texts)) == 1:
                continue
            cut = _distinguishing(texts)
            if cut is not None:
                return "; ".join(f"{m} {verb} {c}" for m, c in zip(members, cut, strict=True)) + "."
    return "; ".join(f"{m}: {str(defined[m]).strip().rstrip('.')}" for m in members) + "."


#: How long one process keeps ``GET /v1/measures``' answer (S2). The list is the same for every account and holds
#: nothing of any account's (``services/keel-api/src/routers/measures.py``): it changes only when keel-api ships a
#: new list, so a summary and a positions read stop paying 13 KB of definitions each (report M).
MEASURES_TTL_S = 300.0
_MEASURES_CACHE: dict[str, tuple[float, Any]] = {}
_MEASURES_LOCK = threading.Lock()


def _api_url(client: Any) -> str | None:
    """The keel-api a client talks to (a ``KeelClient``'s config), or None for one that names none."""
    config = getattr(client, "_config", None)
    url = getattr(config, "api_url", None)
    return url if isinstance(url, str) and url else None


def measures_list(client: Any) -> Any:
    """``GET /v1/measures``' answer, kept per keel-api for :data:`MEASURES_TTL_S`. Only a successful object answer
    is kept; a failure raises as the read did, and a client that names no keel-api is read every time. A copy is
    handed out, so no caller can change what the next one reads."""
    import copy
    import time

    url = _api_url(client)
    if url is not None:
        with _MEASURES_LOCK:
            kept = _MEASURES_CACHE.get(url)
        if kept is not None and time.monotonic() - kept[0] < MEASURES_TTL_S:
            return copy.deepcopy(kept[1])
    answer = client.get("/v1/measures")
    if url is not None and isinstance(answer, dict):
        with _MEASURES_LOCK:
            _MEASURES_CACHE[url] = (time.monotonic(), copy.deepcopy(answer))
    return answer


def measure_lines(client: Any, ids: Any) -> list[str] | None:
    """For each family with two or more of ``ids`` in one answer (two win rates, two Sharpes), one line saying how
    they differ (L2-14), read from the definitions ``GET /v1/measures`` serves; the last line ends with the read that
    defines every id in full (:data:`MEASURES_READ_LINE`). ``None`` when no family meets, the service does not list
    ``measures``, or the read fails (an addition, never the result). One read at most.

    L2-27 (audit A-6, F-12): the lines were each family's whole definitions, 2,380 characters on every summarize;
    now one clause a family (:func:`_pair_clause`), so the distinction is in the answer and the full definitions one
    named read away (QD-94)."""
    if client is None or not level1_on_for(MEASURES_CAPABILITY):
        return None
    families: dict[str, list[str]] = {}
    for measure_id in ids or ():
        if isinstance(measure_id, str) and "." in measure_id:
            members = families.setdefault(measure_id.split(".", 1)[0], [])
            if measure_id not in members:
                members.append(measure_id)
    met = {family: members for family, members in families.items() if len(members) >= 2}
    if not met:
        return None
    from keel.errors import KeelError

    try:
        answer = measures_list(client)
    except KeelError:
        return None
    rows = answer.get("measures") if isinstance(answer, dict) else None
    defined = {
        row["id"]: row.get("definition")
        for row in rows or []
        if isinstance(row, dict) and isinstance(row.get("id"), str)
    }
    lines = []
    for members in met.values():
        said = [m for m in members if defined.get(m)]
        if len(said) >= 2:
            lines.append(_pair_clause(said, defined))
    if not lines:
        return None
    lines[-1] = f"{lines[-1]} {MEASURES_READ_LINE}"
    return lines


# ── Round L2, L2-30 (T19, A-7): a daily series is paged by size, so the answer stays under the host's cut ───────

#: The bound on what the model reads, in characters (the level 2 plan's §3.6): the smallest answer a host cut in
#: wave 1 was 74,552 characters (W31 Haiku); 60,000 leaves room. W17 Opus's two-year ``series="daily"`` answered
#: 149 KB on hosted and was cut whole.
ANSWER_BOUND_CHARS = 60_000
#: Room kept under the bound for the page's own words and the members they change.
_PAGE_ROOM_CHARS = 400


def _chars(value: Any) -> int:
    import json

    return len(json.dumps(value, separators=(",", ":"), default=str))


def page_series_to_fit(result: Any) -> None:
    """L2-30: when a summary's daily ``series`` makes its answer longer than :data:`ANSWER_BOUND_CHARS`, keep the
    first days that fit and say where the next page starts, in place, level 1 only. ``series.days`` (and the
    ``weights`` rows of those days) hold the page; ``first``, ``last`` and ``count`` describe it, as keel-api's own
    members describe what it served; ``next_start`` is the first day left out (the same call with ``start`` set to
    it reads on); ``page`` says it in words: "Days A to B of C; the next page starts at D." The series' other
    members (volatility, warm-up, ``by_coin``) are the stretch read, as served. An answer that fits is not
    touched, so a short series is today's."""
    from ._toolsets import level1_on

    extra = getattr(result, "extra", None)
    series = extra.get("series") if isinstance(extra, dict) else None
    days = series.get("days") if isinstance(series, dict) else None
    if not isinstance(days, list) or len(days) < 2 or not level1_on():
        return
    size = _chars(result.to_envelope())
    if size <= ANSWER_BOUND_CHARS:
        return
    weights = series.get("weights") if isinstance(series.get("weights"), dict) else None
    weight_rows = (
        weights.get("days") if weights is not None and isinstance(weights.get("days"), list) else []
    )
    by_day: dict[Any, int] = {}
    for row in weight_rows:
        if isinstance(row, dict):
            by_day[row.get("day")] = by_day.get(row.get("day"), 0) + _chars(row) + 1
    budget = ANSWER_BOUND_CHARS - _PAGE_ROOM_CHARS - (size - _chars(days) - _chars(weight_rows) + 4)
    kept = 0
    used = 0
    for row in days:
        cost = _chars(row) + 1 + by_day.get(row.get("day") if isinstance(row, dict) else None, 0)
        if kept and used + cost > budget:
            break
        used += cost
        kept += 1
    if kept >= len(days):
        return
    page = days[:kept]
    first = page[0].get("day") if isinstance(page[0], dict) else None
    last = page[-1].get("day") if isinstance(page[-1], dict) else None
    next_start = days[kept].get("day") if isinstance(days[kept], dict) else None
    total = series.get("count") if not series.get("next_start") else None
    of = f" of {total}" if isinstance(total, int) else ""
    series["days"] = page
    series["first"], series["last"], series["count"] = first, last, kept
    series["next_start"] = next_start
    if weights is not None:
        # The weights rows of the page's days; their own next page (keel-api's 92-day bound) stays where it was
        # inside the page, and is the page's next day otherwise.
        own = weights.get("next_start")
        weights["days"] = [
            r for r in weight_rows if isinstance(r, dict) and str(r.get("day")) <= str(last)
        ]
        if not (own is not None and str(own) <= str(last)):
            weights["next_start"] = next_start
    series["page"] = (
        f"Days {first} to {last}{of}; the next page starts at {next_start}: the same call with start={next_start}."
    )
