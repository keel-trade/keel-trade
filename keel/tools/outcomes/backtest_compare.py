"""`keel_backtest_compare` — compare two backtest runs side by side.

Q-0581 / register key `no-turnover-cost-feedback`: no surface reported
the turnover/fee consequence of an edit, so a user could make a strategy
strictly worse in exactly the dimensions the tool warns about. This tool
diffs BOTH the metric set (with a dedicated cost/turnover profile) AND
the pipeline/execution spec of the two runs, so a cost regression is one
command away instead of two eyeballed summaries.

Metric values are copied verbatim from each run's stored metrics — this
tool never recomputes a measurement (one-computation-owner rule); the
spec diff reuses the structural differ and adds the declaration diff
(Execution/Globals/Universe) from `_declarations`, because the
structural differ covers pipeline steps only. That module is the ONE
owner of the declaration diff — `keel_strategy_compose`'s change view
reads the same function (Q-1707).
"""

from __future__ import annotations

import re
from typing import Any

from keel.api_path import seg
from keel.errors import KeelError, NotFoundError

from . import register
from ._backtest_view import PERIOD_GRAINS
from ._base import OutcomeResult, OutcomeTool, ToolContext
from ._declarations import DECLARATION_SECTIONS, declaration_view, diff_declarations
from ._surface_hints import tool_ref, usage_hint
from .open_in_app import app_url_for


# Ordered comparison rows. Performance first, then the cost/turnover
# profile the tool exists to make legible. Copied verbatim per run.
_PERFORMANCE_KEYS = (
    "sharpe_ratio",
    "sharpe_ratio_active",
    "sortino_ratio",
    "calmar_ratio",
    "total_return",
    "max_drawdown_pct",
    "win_rate",
    "position_win_rate",
    "profit_factor",
    "position_profit_factor",
    "expectancy",
    "end_value",
    "funding_included",
)

_COST_PROFILE_KEYS = (
    "total_trades",
    "positions",
    "resizes",
    "total_orders",
    "turnover",
    "total_fees_paid",
    "fees_pct_of_initial",
    "fees_pct_of_gross_profit",
    "fees_pct_of_net_profit",
)


def _row(key: str, ma: dict, mb: dict) -> dict[str, Any]:
    va, vb = ma.get(key), mb.get(key)
    row: dict[str, Any] = {"a": va, "b": vb}
    if (
        isinstance(va, (int, float))
        and isinstance(vb, (int, float))
        and not isinstance(va, bool)
        and not isinstance(vb, bool)
    ):
        row["delta"] = vb - va
    return row


def _compare_metrics(ma: dict, mb: dict) -> tuple[dict, dict]:
    from ._backtest_view import era_metrics, signed_drawdown

    # One drawdown sign on every model-visible block (Q-1805); the trade
    # keys read by era (trade-metrics spec 01 §4.2), so a row compares like
    # with like and a delta is taken only between two recorded values.
    ma, mb = signed_drawdown(era_metrics(ma)), signed_drawdown(era_metrics(mb))
    perf = {k: _row(k, ma, mb) for k in _PERFORMANCE_KEYS if k in ma or k in mb}
    cost = {k: _row(k, ma, mb) for k in _COST_PROFILE_KEYS if k in ma or k in mb}
    return perf, cost


def _fetch_detail(client, backtest_id: str) -> dict:
    from ._backtest_view import detail_params

    try:
        detail = client.get(f"/v1/backtests/{seg(backtest_id)}", **detail_params())
    except NotFoundError:
        raise NotFoundError(
            f"Backtest {backtest_id} not found.",
            suggestion=(
                "Verify both backtest_ids — each is the backtest_run_id returned "
                f"when the backtest was submitted ({tool_ref('keel_backtest_run')})."
            ),
        )
    if not isinstance(detail, dict) or not detail.get("metrics"):
        state = (detail.get("status") or "unknown").lower() if isinstance(detail, dict) else "?"
        raise KeelError(
            f"Backtest {backtest_id} has no metrics yet (status: {state}).",
            error_code="backtest_not_comparable",
            exit_code=3,
            suggestion=(
                f"Both runs must be complete. Watch {backtest_id} with "
                f"{tool_ref('keel_backtest_watch')} and retry once it reaches a "
                "terminal state."
            ),
        )
    return detail


#: The tool's arity. Two is an A/B; eight is the point past which a
#: comparison stops being readable on any host and starts being a sweep.
COMPARE_MIN_IDS = 2
COMPARE_MAX_IDS = 8

#: Q-2565: the period table across the set, in the listed word rules' terms.
PERIODS_PARAM_TEXT = (
    "Optional: add a period table — `monthly` or `quarterly` return and max drawdown "
    "per run, aligned by period with the whole run last, so the runs compare over time "
    "in one call. Each period is a slice of the run as it ran, so the rows compound to "
    "the run's return. Omitted, no table."
)

#: Curve resolution per run, as a BUCKET count — `GET /curve?points=N`
#: downsamples into N buckets and returns **N + 1** samples, because both
#: endpoints are inclusive. 120 buckets is 121 points on the wire, and
#: the budget arithmetic below counts the 121 (Q-1708: the contract said
#: "120 points", the wire carried 121, and nothing noticed).
COMPARE_CURVE_POINTS = 120

#: The per-ENVELOPE curve budget, across every run in the set. A compare
#: is the one tool whose size scales with its arity, and a per-run
#: constant does not bound a per-envelope cap: at eight runs, 121 points
#: × ~45 B × 8 is 44 KB of curve inside a 60 KB envelope, which is how a
#: real 8-run result reached 75 KB on staging while the guard was green
#: (Q-1708). Spent evenly, capped per run at the single-run resolution.
#:
#: 424 = 8 × 53, the resolution an 8-run compare already had (Q-2441). The
#: budget used to divide 480 by N + 1 for a BTC hold line that is only
#: present when `holds` asks; that phantom line absorbed the envelope's
#: fixed part, which grew after Q-1708. Counting the lines the envelope
#: really carries (below) at 424 keeps every default no larger than it was
#: (2-3 runs 120, 4 runs 106, 8 runs 53) and keeps 8 runs + 3 holds inside
#: the 60 KB host budget.
COMPARE_CURVE_TOTAL_POINTS = 424


#: 3C-23 (level 1, a set of three or more runs): the envelope's curve budget when the set answer is the table, the
#: verdicts and the warnings. An eight-run compare at 424 points carried about 21 KB of curve in a 104 KB answer
#: that a host cut whole; at 80 the eight curves are 10 buckets each (the downsample keeps every peak and trough).
COMPARE_SET_CURVE_TOTAL_POINTS = 80


def compare_curve_points(n_runs: int, *, total: int = COMPARE_CURVE_TOTAL_POINTS) -> int:
    """Buckets to request per run so the whole envelope stays in budget."""
    if n_runs <= 0:
        return COMPARE_CURVE_POINTS
    return min(COMPARE_CURVE_POINTS, total // n_runs)


#: Declaration keys the run LABELS may name, and the listing-safe word
#: each reads as. `None` means the value alone (`v1 · every_bar`).
#: A key absent from this map is a term that cannot be NAMED (the set
#: falls back to commit messages, then bare `v3`) rather than emitting an
#: unvetted identifier into copy the listed surface shows — `min_trade_size`
#: is the live example: its own name carries two forbidden tokens.
_DECLARATION_LABELS: dict[str, str | None] = {
    "rebalance": None,
    "buffer_threshold": "buffer",
    "buffer_mode": "buffer mode",
    "rebalance_method": "method",
    "on_change_tolerance": "tolerance",
    "min_trade_size": "min order",
    "target_timeframe": None,
    "bar_offset": "offset",
}

#: Declaration sections whose keys label through the map above. Universe
#: is handled apart (`_declaration_terms`): only `top_n` reads as a label
#: (`top 10`); any other universe difference blocks the structural label.
_LABEL_SECTIONS = ("execution", "globals")


def _grouped(labels: list[str], values: list[Any]) -> list[tuple[Any, list[str]]]:
    """Runs grouped by a value, first-seen order (the baseline's group first)."""
    groups: list[tuple[Any, list[str]]] = []
    for label, value in zip(labels, values):
        for known, names in groups:
            if known == value:
                names.append(label)
                break
        else:
            groups.append((value, [label]))
    return groups


def _carry_words(value: Any, n: int) -> str:
    if value is True:
        return "includes carry" if n == 1 else "include carry"
    if value is False:
        return "excludes carry" if n == 1 else "exclude carry"
    return "does not record carry" if n == 1 else "do not record carry"


def _prose_names(details: list[dict], labels: list[str], shared_strategy: Any) -> list[str]:
    """How a comparability sentence names each run: `v2` within one
    strategy, the run label otherwise — and the label whenever the short
    names would not tell the runs apart."""
    if shared_strategy is not None:
        stems = [
            f"v{d.get('sequence_number')}" if d.get("sequence_number") is not None else None
            for d in details
        ]
        if all(stems) and len(set(stems)) == len(stems):
            return [str(stem) for stem in stems]
    return labels


def _comparability(
    details: list[dict], labels: list[str]
) -> tuple[list[str], list[str], dict | None, dict[str, str]]:
    """`(warnings, notes, overlap, card_lines)` for the whole set (Q-1802).

    `card_lines` maps the window sentence to the line the card draws in its
    place (Q-10930): the sentence keeps the agent's approach and parameter
    names for `comparability_warnings` and the text block; the card says
    which runs cover which dates.

    Set-level, naming the runs by their labels: the pairwise A/B version
    said "A: … B: …" for two runs and repeated itself per pair for eight.
    The window sentence and its severity come from `compare_windows`, the
    one owner; engines and carry inclusion are warnings whenever they
    differ, because either changes what a number means.
    """
    from ._backtest_view import MIXED_ERA_LINE, _names, compare_windows, trade_era, window_block

    warnings: list[str] = []
    notes: list[str] = []
    windows = [window_block(d.get("start_date"), d.get("end_date")) for d in details]
    verdict = compare_windows(windows, labels)
    overlap: dict | None = None
    card_lines: dict[str, str] = {}
    if verdict is not None:
        (notes if verdict["severity"] == "note" else warnings).append(verdict["sentence"])
        if verdict["card_line"] != verdict["sentence"]:
            card_lines[verdict["sentence"]] = verdict["card_line"]
        if verdict["overlap"]:
            overlap = {**verdict["overlap"], "severity": verdict["severity"]}

    engines = _grouped(labels, [d.get("engine") for d in details])
    if len(engines) > 1:
        runs = "; ".join(
            f"{_names(names)} {'uses' if len(names) == 1 else 'use'} "
            f"{engine or 'an unrecorded engine'}"
            for engine, names in engines
        )
        warnings.append(f"Engines differ — {runs}. Cost modelling may differ between engines.")

    carry = _grouped(labels, [(d.get("metrics") or {}).get("funding_included") for d in details])
    if len(carry) > 1:
        runs = "; ".join(
            f"{_names(names)} {_carry_words(value, len(names))}" for value, names in carry
        )
        warnings.append(f"Carry inclusion differs — {runs}. PnL bases differ.")
    # Runs whose counts were recorded under different eras (trade-metrics
    # spec 01 §6.2): each row is like with like, and one line says why a
    # cell reads "—".
    if len({trade_era(d.get("metrics")) for d in details}) > 1:
        notes.append(MIXED_ERA_LINE)
    return warnings, notes, overlap, card_lines


# ── Settings that change results, in words (Q-1802) ──────────────────
#
# A claude.ai compare of a library fork against the agent's own baseline
# said only "Different strategies — structure and universe may differ."
# while the two ran different EXECUTION (buffered 0.2 to the band edge vs
# every bar to the centre): template defaults differ, and nothing named
# it. These sentences name each setting that differs, per run, in words —
# never a raw key or a raw value like `to_edge`.

#: Execution keys whose value only matters when the run rebalances in a band.
_BAND_KEYS = ("buffer_threshold", "buffer_mode", "rebalance_method")

#: Every execution key a comparison names, in the order a sentence says them.
_EXECUTION_KEYS = ("rebalance", *_BAND_KEYS, "min_trade_size", "on_change_tolerance")

_REBALANCE_WORDS = {
    "every_bar": "rebalances every bar",
    "on_change": "rebalances when its target changes",
    "buffered": "rebalances only outside a band",
}
#: What a band is a fraction OF, per `buffer_mode` (spec.py's own meaning).
_BAND_BASE = {
    "relative": "of target",
    "absolute": "of portfolio value",
    "reference": "of recent mean weight",
}
#: Where a band breach trades to, per `rebalance_method`.
_TRADES_TO = {"to_edge": "only to the band edge", "to_center": "back to target"}


def _pct_words(value: Any) -> str | None:
    """`20%` from `0.2` — a fraction said as a percentage, or None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return f"{value * 100:g}%"


def _execution_phrase(view: dict, shown: list[str]) -> str:
    """How ONE run executes, in words, saying only the `shown` keys.

    When how a run rebalances is itself what differs, a banded run is
    described whole — `rebalances only outside a 20% band of target,
    trading only to the band edge` — because its band settings are the
    difference. Band settings of a run that never rebalances in a band
    are inert and never named.
    """
    rebalance = view.get("rebalance")
    banded = rebalance == "buffered"
    width = _pct_words(view.get("buffer_threshold"))
    base = _BAND_BASE.get(view.get("buffer_mode"))
    trades_to = _TRADES_TO.get(view.get("rebalance_method"))
    bits: list[str] = []
    if "rebalance" in shown or not banded:
        if banded and width:
            text = f"rebalances only outside a {width} band" + (f" {base}" if base else "")
            bits.append(text + (f", trading {trades_to}" if trades_to else ""))
        else:
            bits.append(_REBALANCE_WORDS.get(rebalance) or "uses another rebalance rule")
    else:
        if "buffer_threshold" in shown and width:
            bits.append(f"uses a {width} band")
        if "buffer_mode" in shown and base:
            bits.append(f"measures its band {base}")
        if "rebalance_method" in shown and trades_to:
            bits.append(f"trades {trades_to}")
    minimum = _pct_words(view.get("min_trade_size"))
    if "min_trade_size" in shown and minimum is not None:
        bits.append(f"skips orders under {minimum} of the portfolio")
    tolerance = view.get("on_change_tolerance")
    if "on_change_tolerance" in shown and rebalance == "on_change" and tolerance is not None:
        bits.append(f"ignores target changes under {tolerance:g}")
    return ", ".join(bits) if bits else "executes the same way"


def _describe_groups(labels: list[str], phrases: list[str]) -> str:
    """`v1 and v2 <phrase>; v3 <phrase>` — runs grouped by what they do."""
    groups = _grouped(labels, phrases)
    from ._backtest_view import _names

    return "; ".join(f"{_names(names)} {phrase}" for phrase, names in groups)


def _execution_difference(declarations: list[dict], labels: list[str]) -> str | None:
    """`Execution differs — v1 rebalances only outside a 0.2 relative band,
    trading to its edge; v2 rebalances every bar.`"""
    views = [d.get("execution") or {} for d in declarations]
    shown = [k for k in _EXECUTION_KEYS if len({repr(v.get(k)) for v in views}) > 1]
    if not shown:
        return None
    phrases = [_execution_phrase(view, shown) for view in views]
    if len(set(phrases)) <= 1:
        return None
    return f"Execution differs — {_describe_groups(labels, phrases)}."


_OFFSET_RE = re.compile(r"^\s*(\d+)\s*(h|min|m)\s*$")


def _daily_close(tf: Any, offset: Any) -> str | None:
    """`12:00` for a `1d` clock offset `12h`; `00:00` with no offset; None
    for any other clock or an offset this cannot read (never a guess)."""
    if str(tf or "").strip() != "1d":
        return None
    if not offset:
        return "00:00"
    match = _OFFSET_RE.match(str(offset))
    if match is None:
        return None
    minutes = int(match.group(1)) * (60 if match.group(2) == "h" else 1)
    if minutes >= 24 * 60:
        return None
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _clock_difference(declarations: list[dict], labels: list[str]) -> str | None:
    views = [d.get("globals") or {} for d in declarations]
    phrases = []
    for view in views:
        tf, offset = view.get("target_timeframe"), view.get("bar_offset")
        close = _daily_close(tf, offset)
        if close is not None:
            # ChatGPT R4 #6: "offset 12h" vs nothing read as noise; the fact
            # is when the day the signal sees ends.
            phrases.append(f"closes its daily bar at {close} UTC")
            continue
        bits = [f"runs on {tf} bars" if tf else "runs on its loader's bars"]
        if offset:
            bits.append(f"offset {offset}")
        phrases.append(", ".join(bits))
    if len(set(phrases)) <= 1:
        return None
    return f"Clocks differ — {_describe_groups(labels, phrases)}."


def _universe_difference(declarations: list[dict], labels: list[str]) -> str | None:
    views = [d.get("universe") or {} for d in declarations]
    if len({repr(sorted(v.items())) for v in views}) <= 1:
        return None
    others = [{k: val for k, val in v.items() if k != "top_n"} for v in views]
    if len({repr(sorted(o.items())) for o in others}) <= 1:
        phrases = [
            f"takes the top {v.get('top_n')}" if v.get("top_n") else "takes no top-N cut"
            for v in views
        ]
        return f"Universes differ — {_describe_groups(labels, phrases)}."
    return "Universes differ — the runs declare different asset universes."


def _settings_words(detail: dict) -> dict[str, str]:
    """A run's effective capital / cost / exposure settings, in words.

    `backtest_config` on the wire is SPARSE — only what the caller set
    (`BacktestConfig.as_overrides`) — so an absent key IS the default,
    resolved by `_backtest_view.effective_backtest_config` — the one owner
    the per-run `cost_model` reads too (Q-2270).
    """
    from ._backtest_view import effective_backtest_config

    value = effective_backtest_config(detail)
    if value is None:
        raise ValueError("backtest config model unavailable")
    return {
        "init_cash": f"${value['init_cash']:,.0f} capital",
        "fees": f"{value['fees'] * 10_000:g} bps fees",
        "slippage": f"{value['slippage'] * 10_000:g} bps slippage",
        "leverage": f"a {value['leverage']:g}× margin cap",
    }


def _settings_difference(details: list[dict], labels: list[str]) -> str | None:
    """`Backtest settings differ — v1: $10,000 capital; v2: $50,000 capital.`"""
    try:
        words = [_settings_words(d) for d in details]
    except Exception:  # noqa: BLE001 — an unreadable config is not a verdict
        return None
    keys = [
        k for k in ("init_cash", "fees", "slippage", "leverage") if len({w[k] for w in words}) > 1
    ]
    if not keys:
        return None
    phrases = ["uses " + ", ".join(w[k] for k in keys) for w in words]
    return f"Backtest settings differ — {_describe_groups(labels, phrases)}. Every net figure moves with them."


def _pipeline_matches(spec_diff: Any) -> bool | None:
    """Whether a spec diff found NO pipeline change; None when it cannot say."""
    if not isinstance(spec_diff, dict):
        return None
    pipeline = spec_diff.get("pipeline")
    if not isinstance(pipeline, dict) or pipeline.get("error"):
        return None
    return not any(
        value for key, value in pipeline.items() if isinstance(value, list) and key != "path"
    )


def _cross_strategy_sentence(spec_diffs: list[Any], declarations: list[dict]) -> str:
    """What the runs of DIFFERENT strategies share, from the spec diff itself
    (ChatGPT R4 #6). "structure and universe may differ" was said even when
    Keel's own diff showed the same pipeline and universe with one clock
    difference — a hedge the tool had the facts to replace. The clock,
    execution and universe specifics ride their own sentences
    (`_declaration_differences`); this one says what is the SAME. Without a
    diff for every run, the hedge stands."""
    fallback = "Different strategies — structure and universe may differ."
    verdicts = [_pipeline_matches(d) for d in spec_diffs[1:]]
    if not verdicts or any(v is None for v in verdicts) or len(declarations) != len(spec_diffs):
        return fallback
    same_pipeline = all(verdicts)
    universes = {repr(sorted((d.get("universe") or {}).items())) for d in declarations}
    same_universe = len(universes) == 1
    if same_pipeline and same_universe:
        return "Different strategies with the same pipeline and universe."
    if same_pipeline:
        return "Different strategies with the same pipeline; their universes differ."
    if same_universe:
        return "Different strategies with the same universe; their pipelines differ."
    return "Different strategies — their pipelines and universes differ."


def _distinct_labels(labels: list[str], details: list[dict]) -> list[str]:
    """Column labels a reader can tell apart (ChatGPT R4: two columns both
    read "HYPE Long/Cash MACD Trend"). A repeated name gains its run's
    version; still repeated, its order among the same-named runs by when
    they ran — "earlier"/"later" for two, "#1".."#N" beyond."""
    from collections import Counter

    counts = Counter(labels)
    if all(n == 1 for n in counts.values()):
        return labels
    out = list(labels)
    for i, (label, detail) in enumerate(zip(labels, details)):
        seq = detail.get("sequence_number")
        if counts[label] > 1 and seq is not None:
            out[i] = f"{label} · v{seq}"
    return _order_repeats(out, details)


def _order_repeats(labels: list[str], details: list[dict]) -> list[str]:
    """Every label still repeated, told apart by when its run ran: "earlier"/"later" for two, "#1".."#N" beyond."""
    from collections import Counter

    out = list(labels)
    counts = Counter(out)
    for label in [label for label, n in counts.items() if n > 1]:
        group = [i for i, value in enumerate(out) if value == label]
        order = sorted(group, key=lambda i: str(details[i].get("queued_at") or ""))
        words = (
            ["earlier", "later"] if len(order) == 2 else [f"#{n + 1}" for n in range(len(order))]
        )
        for word, i in zip(words, order):
            out[i] = f"{label} ({word})"
    return out


#: A run's own facts a label may name, in the order a label names them (Q-10715).
_RUN_FACT_ORDER = ("start", "end", "costs", "fees", "slippage", "init_cash", "leverage")
#: At most this many facts name one run; more is a settings table, not a label.
_RUN_FACT_MAX_TERMS = 2


def _run_facts(details: list[dict]) -> list[dict[str, str]]:
    """Each run's window and settings in label words: `from Sep 30, 2024`, `to Dec 16, 2026`, `9 bps fees`, ...

    The window in the cards' date format (an end is its last covered day, `window_last_day`); the settings in
    `_settings_words`' words. `costs` is `2× costs` where a run's fees AND slippage are one multiple of the set's
    plain run (the commonest pair), the way a person says "double costs". A fact that cannot be read is absent."""
    from ._backtest_view import _day, effective_backtest_config, window_block, window_last_day

    facts: list[dict[str, str]] = []
    configs: list[dict[str, float] | None] = []
    for detail in details:
        row: dict[str, str] = {}
        window = window_block(
            detail.get("start_date"), detail.get("end_date"), detail.get("window")
        )
        if window.get("start"):
            row["start"] = f"from {_day(window['start'])}"
        last = window_last_day(window)
        if last is not None:
            row["end"] = f"to {_day(last.isoformat())}"
        config = effective_backtest_config(detail)
        if config is not None:  # an unreadable config names nothing
            row.update(_settings_words(detail))
        facts.append(row)
        configs.append(config)
    pairs = [(c["fees"], c["slippage"]) if c else None for c in configs]
    known = [p for p in pairs if p is not None]
    if known:
        plain = max(dict.fromkeys(known), key=known.count)
        for row, pair in zip(facts, pairs):
            if pair is None or pair == plain or not all(plain):
                continue
            ratio = pair[0] / plain[0]
            if abs(pair[1] / plain[1] - ratio) < 1e-9:
                row["costs"] = f"{ratio:g}× costs"
    return facts


def _tell_runs_apart(labels: list[str], details: list[dict]) -> list[str]:
    """Runs of one saved version, told apart by what each run departs in (Q-10715).

    Three runs of one version (the original, a run at double costs, a run with a later start) were all labelled
    `v1`: the version labeller reads the source, the declarations and the commit message, which such runs share.
    A label that repeats names its run's own facts (`_run_facts`) that differ across the repeated runs, only where
    the run departs from the value most of them share (the earliest-listed on a tie): `v1`, `v1 · 2× costs`,
    `v1 · from Sep 30, 2024`. Distinct labels never move. What still repeats is named by the service's variation
    (`name_variations`), then by order (`_order_repeats`), in the handler."""
    from collections import Counter

    counts = Counter(labels)
    if all(n == 1 for n in counts.values()):
        return labels
    out = list(labels)
    for label in [label for label, n in counts.items() if n > 1]:
        group = [i for i, value in enumerate(labels) if value == label]
        facts = _run_facts([details[i] for i in group])
        terms: list[list[str]] = [[] for _ in group]
        for key in _RUN_FACT_ORDER:
            values = [row.get(key) for row in facts]
            if key in ("fees", "slippage"):
                # A run whose costs moved together is named once, by `costs`.
                values = [None if "costs" in row else v for row, v in zip(facts, values)]
            present = [v for v in values if v is not None]
            if len(set(present)) <= 1 and (key != "costs" or not present):
                continue
            common = max(dict.fromkeys(present), key=present.count) if key != "costs" else None
            for j, value in enumerate(values):
                if value is not None and value != common:
                    terms[j].append(value)
        for j, i in enumerate(group):
            if terms[j]:
                out[i] = f"{label} · {', '.join(terms[j][:_RUN_FACT_MAX_TERMS])}"
    return out


def _declaration_differences(
    details: list[dict], declarations: list[dict], labels: list[str]
) -> list[str]:
    """Execution / clock / universe declarations that differ, in words."""
    if not declarations or len(declarations) != len(details):
        return []
    lines = (
        _execution_difference(declarations, labels),
        _clock_difference(declarations, labels),
        _universe_difference(declarations, labels),
    )
    return [line for line in lines if line]


# ── Spec diff (pipeline steps + declarations) ─────────────────────────


def _fetch_source(client, detail: dict) -> str | None:
    strategy_id = detail.get("strategy_id")
    commit_id = detail.get("commit_id")
    if not strategy_id or not commit_id:
        return None
    resp = client.get(f"/v1/strategies/{seg(strategy_id)}/versions/{seg(commit_id)}/source")
    if isinstance(resp, dict):
        return resp.get("source")
    return None


#: The declaration diff moved to `_declarations` at Q-1707: the compose
#: change view needs the SAME measurement, and two implementations of one
#: measurement is a defect. These names stay so this module's readers (and
#: `_spec_diff` below) are unchanged; the computation has one owner.
_declaration_view = declaration_view
_diff_declarations = diff_declarations


def _spec_diff(source_a: str, source_b: str) -> dict[str, Any]:
    """Structural pipeline diff + declaration diff. Never raises upward —
    callers wrap; a spec-diff failure degrades to a note and must not
    kill the metrics comparison."""
    from keel.tools.local import strategy_diff as local_diff
    from pipeline_engine.dsl import parse_strategy

    pipeline = local_diff(source_a=source_a, source_b=source_b)
    parsed_a = parse_strategy(source_a)
    parsed_b = parse_strategy(source_b)
    declarations = _diff_declarations(_declaration_view(parsed_a), _declaration_view(parsed_b))
    # 3C-22: the differ walks only the pipeline's own steps and reads a variable or a factory call by its name, so
    # two sources that differ only inside one (a step parameter in a shared value) read "identical". When nothing
    # it reads differs and the sources do, it says so instead.
    if (
        isinstance(pipeline, dict)
        and pipeline.get("summary") == DIFF_IDENTICAL
        and not declarations
        and _sources_differ(source_a, source_b)
    ):
        pipeline["summary"] = DIFF_OUTSIDE_STEPS_SUMMARY
        pipeline["outside_steps"] = True
    return {"pipeline": pipeline, "declarations": declarations}


#: 3C-22: a run's `Differs from baseline` cell when the sources differ where the step diff does not read.
DIFF_OUTSIDE_STEPS = "outside the steps"
DIFF_OUTSIDE_STEPS_SUMMARY = "differs outside the pipeline's own steps (a variable or a factory); this diff reads only the steps"


def _source_tokens(source: str) -> list[tuple[int, str]] | None:
    """The source's tokens without comments and line breaks, or ``None`` when it does not tokenize."""
    import io
    import tokenize

    skip = {tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT}
    try:
        return [
            (tok.type, tok.string)
            for tok in tokenize.generate_tokens(io.StringIO(source).readline)
            if tok.type not in skip
        ]
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return None


def _sources_differ(source_a: str, source_b: str) -> bool:
    """Whether two sources say different things: their tokens differ (a comment or a blank line is not a
    difference). A source that does not tokenize is compared by its text, so a difference is never read as none."""
    tokens_a, tokens_b = _source_tokens(source_a), _source_tokens(source_b)
    if tokens_a is None or tokens_b is None:
        return source_a.strip() != source_b.strip()
    return tokens_a != tokens_b


def _attach_diff_calls(spec_diffs: list[Any], details: list[dict]) -> None:
    """Each spec diff that differs outside the steps (3C-22) carries the call that reads inside them:
    ``keel_strategy_diff`` on the two versions, by reference."""

    def ref(detail: dict) -> str | None:
        sid, version = detail.get("strategy_id"), detail.get("sequence_number")
        if not sid or not isinstance(version, int) or isinstance(version, bool):
            return None
        return f"{sid}@{version}"

    base = ref(details[0]) if details else None
    for index, diff in enumerate(spec_diffs):
        if not index or not isinstance(diff, dict) or index >= len(details):
            continue
        pipeline = diff.get("pipeline")
        other = ref(details[index])
        if (
            not isinstance(pipeline, dict)
            or not pipeline.get("outside_steps")
            or not base
            or not other
        ):
            continue
        diff["diff_call"] = {"tool": "keel_strategy_diff", "args": {"ref_a": base, "ref_b": other}}
        pipeline["summary"] = (
            f"{DIFF_OUTSIDE_STEPS_SUMMARY}: {tool_ref('keel_strategy_diff')} with ref_a {base} and ref_b {other} "
            "reads inside them"
        )


def _summarize(perf: dict, cost: dict, spec_diff: dict | None) -> str:
    parts: list[str] = []
    sharpe = perf.get("sharpe_ratio", {})
    if isinstance(sharpe.get("a"), (int, float)) and isinstance(sharpe.get("b"), (int, float)):
        parts.append(f"Sharpe {sharpe['a']:.2f}→{sharpe['b']:.2f}")
    fpi = cost.get("fees_pct_of_initial", {})
    if isinstance(fpi.get("a"), (int, float)) and isinstance(fpi.get("b"), (int, float)):
        parts.append(f"fees {fpi['a']:.2f}%→{fpi['b']:.2f}% of capital")
    gross = cost.get("fees_pct_of_gross_profit", {})
    if isinstance(gross.get("a"), (int, float)) and isinstance(gross.get("b"), (int, float)):
        parts.append(f"fee drag {gross['a']:.1f}%→{gross['b']:.1f}% of gross PnL")
    turnover = cost.get("turnover", {})
    if isinstance(turnover.get("a"), (int, float)) and isinstance(turnover.get("b"), (int, float)):
        parts.append(f"turnover {turnover['a']:.1f}x→{turnover['b']:.1f}x")
    if spec_diff:
        decl = spec_diff.get("declarations") or {}
        for section, changes in decl.items():
            for key, change in changes.items():
                parts.append(f"{section}.{key} {change['a']}→{change['b']}")
        pipeline = spec_diff.get("pipeline") or {}
        added = pipeline.get("added") or []
        removed = pipeline.get("removed") or []
        if added:
            parts.append(f"+{', '.join(s.get('component', '?') for s in added[:3])}")
        if removed:
            parts.append(f"-{', '.join(s.get('component', '?') for s in removed[:3])}")
    return "; ".join(parts) if parts else "No comparable metrics found."


# ── Run labels: what each version changed (Q-1688, Q-1792) ───────────
#
# A version compare's columns used to read "v1 · v2 · v3" whenever the
# set differed anywhere but ONE Execution/Globals key — and a pipeline
# block's param (the founder's `lookback 20 → 10 → 30`) was not a key the
# labeller could see at all, so the commonest iteration labelled bare.
# The label now names the set-wide CHANGE TERMS: every declaration key
# and every block param whose value is not the same in every run. When
# one or two terms vary and each can be named, every run (the baseline
# included) carries its own values (`v2 · lookback 10`). Otherwise the
# commit message each save now writes (Q-1752) is the fallback.

#: At most this many terms name a run; three is a sweep, not a label.
_LABEL_MAX_TERMS = 2

#: A term value longer than this is not shown (a symbol list, a dict).
_LABEL_VALUE_CHARS = 14

#: The commit-message fallback is cut to this many characters.
_LABEL_MESSAGE_CHARS = 32

#: Name segments a block param may not put into a label. A param name is
#: a component author's identifier, not vetted copy; the listed surface
#: rejects these tokens (tests/test_policy_scan.py), so a param carrying
#: one is a term that cannot be NAMED — the set falls back to messages.
_UNSAFE_PARAM_SEGMENTS = frozenset(
    {
        "amount",
        "buy",
        "collateral",
        "deploy",
        "fund",
        "funding",
        "leverage",
        "margin",
        "notional",
        "qty",
        "quantity",
        "sell",
        "size",
        "trade",
        "trades",
        "trading",
        "upgrade",
        "usd",
        "wallet",
    }
)


#: How many differences one `Differs from baseline` cell names before it
#: says how many more there are. A table cell is one line wide.
MAX_DIFF_PARTS = 3

#: What that cell says when a run's spec and window match the baseline's.
#: An em dash would be indistinguishable from "the envelope carried no
#: diff", which is what the row said on every real result until Q-1714 —
#: so a reader concluded the varied parameter had no effect on the spec.
DIFF_IDENTICAL = "identical"


def _declaration_part(section: str, key: str, value: Any, *, universe_mode: Any = None) -> str:
    """`buffer 0.05` · `offset 6h` · `Top 20 by volume` — this module's own
    vocabulary (`_DECLARATION_LABELS`), the same words `_run_label`
    puts in a run's label, so the label and the diff cell agree.

    A Universe `top_n` says what the card's universe chip says (Q-1876):
    the chip's owner (`_strategy_view.top_n_label`) words it, never the raw
    DSL key."""
    if section == "universe" and key == "top_n":
        from ._strategy_view import top_n_label

        return top_n_label(value, universe_mode)
    if section == "universe" and key == "asset_classes":
        # hip3-markets S06 §5.5.2: in the caller's live claims text a class
        # change reads the chip's display names ("Crypto + Stocks").
        from ._strategy_view import _live_chip, asset_class_label

        if _live_chip():
            return asset_class_label(value)
    word = _DECLARATION_LABELS.get(key, key) if key in _DECLARATION_LABELS else key
    return f"{value}" if word is None else f"{word} {value}"


def _run_diff(spec_diff: Any, *, same_window: bool, universe_mode: Any = None) -> str:
    """`buffer 0.05 · window` — what THIS run differs from the baseline in.

    `card-compare.js` reads this off `view.runs[i].diff` and the wire
    never carried it (Q-1714): the information sat one level up in
    `spec_diffs[i]`, in a shape the card does not read, so the row whose
    whole job is to say what varied read `—` in every column on every
    real result. Projected here rather than in the card because the
    envelope is where a measurement is decided; the card renders.
    """
    parts: list[str] = []
    if isinstance(spec_diff, dict):
        declarations = spec_diff.get("declarations")
        if isinstance(declarations, dict):
            for section in DECLARATION_SECTIONS:
                keys = declarations.get(section)
                if not isinstance(keys, dict):
                    continue
                for key in sorted(keys):
                    pair = keys[key]
                    if isinstance(pair, dict):
                        parts.append(
                            _declaration_part(
                                section, key, pair.get("b"), universe_mode=universe_mode
                            )
                        )
        pipeline = spec_diff.get("pipeline")
        if isinstance(pipeline, dict):
            added = len(pipeline.get("added") or [])
            removed = len(pipeline.get("removed") or [])
            changed = len(pipeline.get("changed") or pipeline.get("modified") or [])
            for count, word in ((added, "added"), (removed, "removed"), (changed, "changed")):
                if count:
                    parts.append(f"{count} {word}")
            if pipeline.get("outside_steps"):
                parts.append(DIFF_OUTSIDE_STEPS)
    if not same_window:
        parts.append("window")
    if not parts:
        # Only sayable when the spec diff RAN: without it this run's
        # spec is unknown, not identical.
        return DIFF_IDENTICAL if isinstance(spec_diff, dict) else ""
    if len(parts) > MAX_DIFF_PARTS:
        extra = len(parts) - MAX_DIFF_PARTS
        parts = [*parts[:MAX_DIFF_PARTS], f"+{extra} more"]
    return " · ".join(parts)


def _label_value(value: Any) -> str | None:
    """A term value as a label shows it, or None when it cannot be shown."""
    if isinstance(value, bool):
        text = str(value).lower()
    elif isinstance(value, (int, float, str)):
        text = str(value)
    else:
        return None
    text = text.strip()
    if not text or "\n" in text or len(text) > _LABEL_VALUE_CHARS:
        return None
    return text


def _param_word(name: str) -> str | None:
    """A block param's name as a label word, or None when it is unsafe."""
    segments = [s for s in name.lower().split("_") if s]
    if not segments or any(s in _UNSAFE_PARAM_SEGMENTS for s in segments):
        return None
    return " ".join(segments)


def _term(word: str | None, values: list[Any], nameable: bool) -> dict[str, Any]:
    shown = [_label_value(v) for v in values]
    return {
        "word": word,
        "values": shown,
        "nameable": nameable and all(v is not None for v in shown),
    }


def _declaration_terms(declarations: list[dict]) -> list[dict]:
    """Execution/Globals keys (named through the vetted map) and Universe
    keys (only `top_n` is nameable) whose value varies across the set."""
    terms: list[dict] = []
    for section in (*_LABEL_SECTIONS, "universe"):
        keys: set[str] = set()
        for view in declarations:
            keys |= set((view.get(section) or {}).keys())
        for key in sorted(keys):
            values = [(view.get(section) or {}).get(key) for view in declarations]
            if len({repr(v) for v in values}) <= 1:
                continue
            if section == "universe":
                terms.append(_term("top", values, key == "top_n"))
            else:
                terms.append(
                    _term(_DECLARATION_LABELS.get(key), values, key in _DECLARATION_LABELS)
                )
    return terms


def _block_terms(parsed: list[Any]) -> list[dict]:
    """Pipeline block params whose value varies across the set.

    Blocks are matched by component name and occurrence, ignoring
    position — the structural differ's rule (`diff_strategies`), through
    its own flattener so the two cannot disagree about what a step is. A
    block present in some runs and not others is a term that cannot be
    named (it is a structure change, not a value).
    """
    from pipeline_engine.dsl.differ import _flatten_steps

    keyed: list[dict[tuple[str, int], dict]] = []
    for spec in parsed:
        seen: dict[str, int] = {}
        steps: dict[tuple[str, int], dict] = {}
        for step in _flatten_steps(spec.pipeline.steps, "pipeline"):
            n = seen.get(step["component"], 0)
            seen[step["component"]] = n + 1
            steps[(step["component"], n)] = step["params"]
        keyed.append(steps)
    terms: list[dict] = []
    for key in sorted(set().union(*keyed)):
        if not all(key in steps for steps in keyed):
            terms.append(_term(None, [None] * len(keyed), False))
            continue
        params = [steps[key] for steps in keyed]
        for name in sorted(set().union(*params)):
            values = [p.get(name) for p in params]
            if len({repr(v) for v in values}) <= 1:
                continue
            present = all(name in p for p in params)
            word = _param_word(name)
            terms.append(_term(word, values, present and word is not None))
    return terms


def _change_labels(declarations: list[dict], parsed: list[Any]) -> list[str] | None:
    """Each run's change part (`lookback 10`), or None when the set's
    difference cannot be named in at most two terms."""
    terms = _declaration_terms(declarations) + _block_terms(parsed)
    if not 1 <= len(terms) <= _LABEL_MAX_TERMS:
        return None
    if not all(t["nameable"] for t in terms):
        return None
    words = [t["word"] for t in terms if t["word"]]
    if len(words) != len(set(words)):
        return None  # two terms under one word would read as one change
    labels: list[str] = []
    for index in range(len(parsed)):
        bits = [
            t["values"][index] if t["word"] is None else f"{t['word']} {t['values'][index]}"
            for t in terms
        ]
        labels.append(", ".join(bits))
    return labels


def _message_label(message: Any) -> str | None:
    """A commit message cut to a label: first line, whole words."""
    if not isinstance(message, str) or not message.strip():
        return None
    text = " ".join(message.strip().splitlines()[0].split())
    if len(text) > _LABEL_MESSAGE_CHARS and " · " in text:
        # Q-1752's derived messages read `<Block> · <param> <old> → <new>`;
        # when the whole will not fit, the change is the part to keep.
        text = text.rsplit(" · ", 1)[1]
    if len(text) > _LABEL_MESSAGE_CHARS:
        cut = text[: _LABEL_MESSAGE_CHARS - 1].rsplit(" ", 1)[0].rstrip(" ,·:;-→")
        text = (cut or text[: _LABEL_MESSAGE_CHARS - 1]) + "…"
    return text


def _fetch_message(client, detail: dict) -> str | None:
    """The version's commit message (Q-1752), best-effort."""
    strategy_id = detail.get("strategy_id")
    commit_id = detail.get("commit_id")
    if not strategy_id or not commit_id:
        return None
    try:
        resp = client.get(f"/v1/strategies/{seg(strategy_id)}/versions/{seg(commit_id)}")
    except KeelError:
        return None
    return resp.get("message") if isinstance(resp, dict) else None


#: What the version that CREATED a strategy is labelled, instead of its
#: `Create <name>` message (Q-1752's create default): the name is already
#: the card's header, so "v1 · Create HYPE Long/Cash MACD Trend" beside
#: "v2 · MACD 12/26/9 → 8/21/5" said nothing about v1 (ChatGPT, 2026-09-23).
ORIGINAL_LABEL = "original"


def _version_message(client, detail: dict) -> str | None:
    """The version's message as a label source — its create default read
    as `original`, never as the strategy's name again."""
    message = _fetch_message(client, detail)
    if not isinstance(message, str) or not message.startswith("Create "):
        return message
    name = detail.get("strategy_name")
    if message.strip() == f"Create {name}" or detail.get("sequence_number") == 1:
        return ORIGINAL_LABEL
    return message


def _version_labels(
    client, details: list[dict], declarations: list[dict], parsed: list[Any]
) -> list[str]:
    """`v2 · lookback 10` per run of ONE strategy.

    Structural first — the declaration + block-param terms that vary
    across the whole set, so the baseline is labelled with its own value
    (a pairwise rule has nothing to label it by). The commit message is
    the fallback, used only when it tells the runs apart; otherwise the
    bare `v{n}` stands.
    """
    stems = [
        f"v{d.get('sequence_number')}" if d.get("sequence_number") is not None else f"run {i + 1}"
        for i, d in enumerate(details)
    ]
    changes = _change_labels(declarations, parsed) if parsed else None
    if changes is None:
        from ._backtest_view import parallel_map

        messages = [
            _message_label(m) for m in parallel_map(lambda d: _version_message(client, d), details)
        ]
        if len({m for m in messages if m}) > 1:
            changes = [m or "" for m in messages]
    if changes is None:
        return stems
    return [f"{stem} · {change}" if change else stem for stem, change in zip(stems, changes)]


def _run_curve(client, backtest_id: str, points: int) -> dict | None:
    """One run's compact curve at the comparison budget, or None."""
    return _run_curve_and_reference(client, backtest_id, points)[0]


def _run_curve_and_reference(
    client,
    backtest_id: str,
    points: int,
    reference_span: tuple[str, str] | None = None,
    holds: tuple[str, ...] = (),
) -> tuple[Any, list[dict]]:
    """One run's compact curve and, when `holds` asks, its hold lines — one
    `/curve` read."""
    from ._backtest_view import fetch_curve_and_holds

    return fetch_curve_and_holds(
        client, backtest_id, points=points, holds=holds, reference_span=reference_span
    )


def _hold_span_fallback(references: list[dict], common: Any) -> str | None:
    """Mark hold lines that do NOT cover the common span, and say why.

    `holds` promises each line "over the span every run covers"; when the
    runs share no span (`common_reference_span` → None) or keel-api did not
    echo the span asked for, the line covers run 1's own span instead. That
    used to be silent in the structured result (`common_span` absent rather
    than false — Q-2270); each such line now carries `common_span: false`
    and `span_note`, and the comparison notes carry the sentence once.
    """
    if not references:
        return None
    reason = (
        "the runs share no common span (or a run lacks its chart dates)"
        if common is None
        else "keel-api did not confirm the common span"
    )
    note = f"Hold lines cover run 1's span: {reason}."
    marked = False
    for reference in references:
        if not reference.get("common_span"):
            reference["common_span"] = False
            reference["span_note"] = note
            marked = True
    return note if marked else None


def _holds_arg(value: Any) -> tuple[str, ...]:
    """`holds` as the ordered, de-duplicated symbols asked for, or a refusal."""
    from ._backtest_view import HOLD_SYMBOLS

    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise KeelError(
            "`holds` is a list of symbols.",
            error_code="bad_compare_args",
            exit_code=2,
            suggestion=f"1–3 of {', '.join(HOLD_SYMBOLS)}.",
        )
    symbols = tuple(dict.fromkeys(v.strip().upper() for v in value))
    unknown = [s for s in symbols if s not in HOLD_SYMBOLS]
    if unknown or len(symbols) > len(HOLD_SYMBOLS):
        raise KeelError(
            f"`holds` takes 1–3 of {', '.join(HOLD_SYMBOLS)} (got {', '.join(value)}).",
            error_code="bad_compare_args",
            exit_code=2,
            suggestion=f"1–3 of {', '.join(HOLD_SYMBOLS)}.",
        )
    return symbols


def _head_drift_next(client, strategy_id: Any, details: list[dict]) -> str | None:
    """Review 06 §4 — after a set of variants, HEAD sits on whichever
    version was saved LAST, which need not be the one the user picks. The
    one `next` states that fact and the call that moves HEAD (R-23).

    Neutral by construction (Q-1875): it names HEAD and the versions the
    set ran, never a winner. It used to name the highest-Sharpe version as
    the one to restore — a ranking the user never chose, which pointed the
    R4 agent at the worst option for the user's own criterion.

    Silent unless every run is one strategy's, the set spans ≥ 2 versions
    and HEAD is known. Advisory: one read of the strategy row; a failure
    costs the line.
    """
    if not strategy_id:
        return None
    from ._backtest_view import is_success

    versions = sorted(
        {
            detail["sequence_number"]
            for detail in details
            if is_success(detail)
            and isinstance(detail.get("sequence_number"), int)
            and not isinstance(detail.get("sequence_number"), bool)
        }
    )
    if len(versions) < 2:
        return None
    try:
        meta = client.get(f"/v1/strategies/{seg(strategy_id)}")
    except Exception:  # noqa: BLE001 — a hint never fails the compare
        return None
    head = meta.get("current_sequence") if isinstance(meta, dict) else None
    if not isinstance(head, int) or isinstance(head, bool):
        return None
    ran = ", ".join(f"v{v}" for v in versions)
    return (
        f"HEAD is v{head}; this set ran {ran}: "
        f'keel_strategy_restore(strategy_id="{strategy_id}", ref="<version>") makes any '
        "of them the next version."
    )


def _curve_inputs(
    details: list[dict], ids: list[str], holds: tuple[str, ...]
) -> tuple[bool, int, list[str], Any]:
    """``(compact, curve_points, run_ids, common)`` of a comparison's curve reads, from the runs' rows alone."""
    from ._backtest_view import common_reference_span

    compact = _compact_set(len(details))
    curve_points = compare_curve_points(
        len(details) + len(holds) + (1 if holds else 0),
        **({"total": COMPARE_SET_CURVE_TOTAL_POINTS} if compact else {}),
    )
    run_ids = [str(detail.get("id") or ids[index]) for index, detail in enumerate(details)]
    # Hold lines only when `holds` asks (Q-1886: no price read by default),
    # each over the span every run's chart covers — asked of run 1's read.
    common = common_reference_span(details) if holds else None
    return compact, curve_points, run_ids, common


def _prefetch_sources(reads: Any, client: Any, details: list[dict]) -> Any:
    """The prefetching client of a comparison (S2), each run's version source started on it."""
    from ._backtest_view import PrefetchClient

    memo = PrefetchClient(client, reads)
    for detail in details:
        strategy_id, commit_id = detail.get("strategy_id"), detail.get("commit_id")
        if strategy_id and commit_id:
            memo.prefetch_get(f"/v1/strategies/{seg(strategy_id)}/versions/{seg(commit_id)}/source")
    return memo


def _prefetch_compare(memo: Any, ids: list[str], details: list[dict], args: dict) -> Any:
    """S2 (report M: 11 requests for two runs, in five rounds one after another): once the runs' rows are read,
    start the reads the comparison makes later that need nothing else (each run's version source is started first,
    `_prefetch_sources`): the comparable verdict, each run's totals and what was tried. The comparison then makes them through the returned client, which
    answers exactly those requests from what was started and sends any other as before."""
    from ._backtest_view import (
        COMPARABLE_CAPABILITY,
        FIND_CAPABILITY,
        SERIES_CAPABILITY,
        level1_on_for,
    )

    run_ids = [str(detail.get("id") or ids[index]) for index, detail in enumerate(details)]
    if level1_on_for(COMPARABLE_CAPABILITY):
        asked = {
            k: args[k] for k in ("under_test", "measure", "floor_days") if args.get(k) is not None
        }
        memo.prefetch_get("/v1/compare", ref=list(run_ids), baseline=run_ids[0], **asked)
    if level1_on_for(SERIES_CAPABILITY):
        for run_id in run_ids:
            memo.prefetch_get(f"/v1/backtests/{seg(run_id)}/totals")
    if level1_on_for(FIND_CAPABILITY):
        for strategy_id in dict.fromkeys(
            str(d.get("strategy_id")) for d in details if d.get("strategy_id")
        ):
            memo.prefetch_post("/v1/find", {"question": "tried", "ref": strategy_id})
    from ._toolsets import level1_on, research_served

    # 3C-24's plan read, when two or more versions are compared (one version varied is known only later: read then).
    if level1_on() and research_served() and len(_study_subjects(details)) >= 2:
        memo.prefetch_get("/v1/me")
    return memo


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    from ._backtest_view import ReadPool

    with ReadPool() as reads:
        return _compare(args, ctx, reads)


def _compare(args: dict, ctx: ToolContext, reads: Any) -> OutcomeResult:
    from ._backtest_view import (
        COST_MODEL_KEYS,
        build_comparison_view,
        cost_model_block,
        fee_share_block,
        normalized_status,
        parallel_map,
        realism_from_metrics,
        view_metrics,
        window_block,
        without_store_path,
    )

    if args.get("members") is not None or args.get("weights") is not None:
        # Level 1 (tool spec T3, QD-74): books and results read together. Lane D1's guard has refused both inputs
        # where the service does not list `comparable`, so off this branch is never reached.
        return _together(args, ctx)

    ids = [str(i) for i in (args.get("backtest_ids") or [])]
    if not COMPARE_MIN_IDS <= len(ids) <= COMPARE_MAX_IDS:
        raise KeelError(
            f"Between {COMPARE_MIN_IDS} and {COMPARE_MAX_IDS} backtest_ids are "
            f"required (got {len(ids)}).",
            error_code="bad_compare_args",
            exit_code=2,
            suggestion=usage_hint(
                "Usage: `keel backtest compare <backtest_id> <backtest_id> "
                "[... up to 8]`, the baseline first.",
                "Pass 2 to 8 backtest ids in `backtest_ids`, the baseline first.",
            ),
        )

    repeated = sorted({i for i in ids if ids.count(i) > 1})
    if repeated:
        # A run compared with itself is one column twice (Q-2273): refused,
        # so the agent asks for the comparison it meant.
        raise KeelError(
            f"Each backtest may appear once in `backtest_ids` (repeated: {', '.join(repeated)}).",
            error_code="bad_compare_args",
            exit_code=2,
            suggestion="Pass 2 to 8 different backtest ids, the baseline first.",
        )

    ids = _baseline_first(ids, args.get("baseline"))
    holds = _holds_arg(args.get("holds"))
    grain = args.get("periods") or None
    client = ctx.get_client()
    details = parallel_map(lambda run_id: _fetch_detail(client, run_id), ids)
    # S2: the runs' sources start now (the spec diff takes them first), then every run's `/curve` read, then the
    # reads the comparison makes later; each is taken where it was always made.
    memo = _prefetch_sources(reads, client, details)
    compact, curve_points, run_ids, common = _curve_inputs(details, ids, holds)
    curve_reads = [
        reads.start(
            _run_curve_and_reference,
            client,
            run_ids[index],
            curve_points,
            common if index == 0 else None,
            holds if index == 0 else (),
        )
        for index in range(len(run_ids))
    ]
    client = _prefetch_compare(memo, ids, details, args)
    metrics_raw = [d.get("metrics") or {} for d in details]
    baseline = details[0]

    strategy_ids = {d.get("strategy_id") for d in details if d.get("strategy_id")}
    shared_strategy = strategy_ids.pop() if len(strategy_ids) == 1 else None

    # Sources + spec diffs, best-effort: N completed runs must compare
    # even when a source is unfetchable (pruned commit, old fork) or the
    # local pipeline_engine bundle cannot parse an older dialect.
    sources: list[str | None] = []
    spec_diff_error: str | None = None
    try:
        sources = parallel_map(lambda detail: _fetch_source(client, detail), details)
    except Exception as e:  # noqa: BLE001 — degrade, never kill the compare
        sources = [None] * len(details)
        spec_diff_error = f"Spec diff unavailable: {e}"

    spec_diffs: list[Any] = [None]
    declarations: list[dict] = []
    parsed: list[Any] = []
    if spec_diff_error is None and all(sources):
        try:
            from pipeline_engine.dsl import parse_strategy

            parsed = [parse_strategy(src) for src in sources]
            declarations = [_declaration_view(spec) for spec in parsed]
            spec_diffs += [_spec_diff(sources[0], src) for src in sources[1:]]
            _attach_diff_calls(spec_diffs, details)
        except Exception as e:  # noqa: BLE001 — degrade, never kill the compare
            declarations = []
            parsed = []
            spec_diffs = [None] * len(details)
            spec_diff_error = f"Spec diff unavailable: {e}"
    else:
        spec_diffs = [None] * len(details)
        if spec_diff_error is None:
            spec_diff_error = "Source unavailable for one or more runs."

    labels = (
        _distinct_labels(
            [str(d.get("strategy_name") or f"run {i + 1}") for i, d in enumerate(details)],
            details,
        )
        if shared_strategy is None
        else _version_labels(client, details, declarations, parsed)
    )
    # Q-10715 (level 1, as the variation names below): runs of one saved version that share every label word are
    # named by their own window and settings. Off, the answer is today's.
    from ._backtest_view import COMPARABLE_CAPABILITY, level1_on_for

    told_apart = shared_strategy is not None and level1_on_for(COMPARABLE_CAPABILITY)
    if told_apart:
        labels = _tell_runs_apart(labels, details)

    # Comparability over the whole set (Q-1802), naming each run the way
    # the reader tells them apart: `v2` within one strategy (the label's
    # own stem — its change part is what the sentence is about to say),
    # the strategy name across strategies.
    names = _prose_names(details, labels, shared_strategy)
    warnings, notes, overlap, card_lines = _comparability(details, names)
    if shared_strategy is None:
        warnings.append(_cross_strategy_sentence(spec_diffs, declarations))
    # The settings that differ, named (Q-1802). Run settings (capital,
    # costs, exposure cap) are a warning always: they are never the
    # strategy edit under test, and they move every net figure. The
    # DECLARATIONS are a warning across strategies — nobody chose them as
    # the thing under test (a library fork's template defaults are not
    # the agent's) — and within one strategy they ARE the edit being
    # compared: a note, and not even that when the run labels already
    # name every change.
    settings = _settings_difference(details, names)
    if settings:
        warnings.append(settings)
    declared = _declaration_differences(details, declarations, names)
    if shared_strategy is None:
        warnings.extend(declared)
    elif _change_labels(declarations, parsed) is None:
        notes.extend(declared)

    runs: list[dict[str, Any]] = []
    # Every line the envelope carries shares the budget (spec 03 §2.2 point
    # 5, Q-2441): N run curves, one series per asked hold (keel-api
    # downsamples each to run 1's bucket count), and `reference.series`, the
    # legacy one-line duplicate of the first hold. No holds, no hold lines.
    # (`compact`, `curve_points`, `run_ids` and `common` are `_curve_inputs`', above.)
    references: list[dict] = []
    # Every run's `/curve` read at once — each is independent, and in
    # sequence they were most of a compare's wall clock (Q-1886); started with the runs' rows (S2).
    curves = [reads.take(read) for read in curve_reads]
    for index, detail in enumerate(details):
        run_id = run_ids[index]
        run: dict[str, Any] = {
            "label": labels[index],
            "version": detail.get("sequence_number"),
            "status": normalized_status(detail),
            "metrics": view_metrics(detail.get("metrics")),
            # The window THIS run's numbers cover (Q-1802): metrics are
            # copied per run, never recomputed on a common window.
            "window": window_block(
                detail.get("start_date"), detail.get("end_date"), detail.get("window")
            ),
            "url": app_url_for("backtest", str(run_id), ctx),
        }
        # The run's recorded order realism (Q-1876), copied as the
        # single-run tools copy it — the small-order share is often the
        # deciding difference between variants on a small account.
        realism = realism_from_metrics(detail.get("metrics"))
        if realism is not None:
            run["realism"] = realism
        if index:
            # The baseline differs from nothing; every other run says
            # what it differs from it IN (Q-1714).
            diff = _run_diff(
                spec_diffs[index] if index < len(spec_diffs) else None,
                same_window=(detail.get("start_date"), detail.get("end_date"))
                == (baseline.get("start_date"), baseline.get("end_date")),
                universe_mode=(
                    (declarations[index].get("universe") or {}).get("mode")
                    if index < len(declarations)
                    else None
                ),
            )
            if diff:
                run["diff"] = diff
        curve, run_references = curves[index]
        if curve:
            run["curve"] = curve
        cost_model = cost_model_block(detail)
        if cost_model is not None:
            run["cost_model"] = cost_model
        if index == 0:
            # The span every run covers when the server served it, else run
            # 1's — named either way, never "the same span" (R-28, Q-1886).
            references = run_references
            fallback = _hold_span_fallback(references, common)
            if fallback is not None:
                notes.append(fallback)
        runs.append(run)

    window = window_block(
        baseline.get("start_date"), baseline.get("end_date"), baseline.get("window")
    )
    name = (
        baseline.get("strategy_name")
        if shared_strategy is not None
        else f"{len(details)} strategies"
    )
    # V-6: ONE destination, and a specific one. Every run shares a
    # strategy ⇒ its editor, where the next iteration happens. Runs that
    # span strategies have no single target, so the envelope says so
    # rather than inventing one (Q-1686's rule).
    hero_url = app_url_for("strategy", shared_strategy, ctx) if shared_strategy else None

    extra: dict[str, Any] = {}
    if len(details) == 2:
        # The two-id key set stays byte-identical (§2.2): every existing
        # caller, fixture and golden reads these exact keys.
        perf, cost = _compare_metrics(metrics_raw[0], metrics_raw[1])
        extra.update(
            {
                "run_a": _run_block(details[0]),
                "run_b": _run_block(details[1]),
                "performance": perf,
                "cost_profile": cost,
                "comparability_warnings": warnings,
                "metrics_raw_a": without_store_path(metrics_raw[0]),
                "metrics_raw_b": without_store_path(metrics_raw[1]),
                "summary_text": _summarize(perf, cost, spec_diffs[1]),
            }
        )
        if spec_diffs[1] is not None:
            extra["spec_diff"] = spec_diffs[1]
        if spec_diff_error is not None:
            extra["spec_diff_error"] = spec_diff_error
    else:
        # Beyond two ids the pair keys are omitted rather than
        # reinterpreted: one key never carries two shapes.
        perf_by_run, cost_by_run = _metrics_by_run(metrics_raw)
        extra.update(
            {
                "runs": [_run_block(d) for d in details],
                "performance_by_run": perf_by_run,
                "cost_profile_by_run": cost_by_run,
                "comparability_warnings": warnings,
                "metrics_raw_by_run": [without_store_path(m) for m in metrics_raw],
                "summary_text": _summarize_set(runs),
            }
        )
        if spec_diff_error is not None:
            extra["spec_diff_error"] = spec_diff_error
    # `spec_diffs` is the N-shape, baseline-vs-each by index — present on
    # both arms so a two-id caller can move to it without a shape test.
    extra["spec_diffs"] = spec_diffs
    # Level 1 (tool spec T8 T6 T7): the service's verdict of "comparable" for each run against the named baseline,
    # with the call that would fix it; a pair the verdict says to line up, lined up; carry apart from price for each
    # run; what was tried. Off, none of these reads is made.
    attach_level1_compare(extra, client, run_ids, args, details)
    # 3D-29 (b1 34-01): with the period under test on purpose (level 1's verdict), the windows warning that says
    # these runs are not comparable on it, and how to line them up, is the verdict's to answer, not a second word.
    supersede_window_warning(extra, warnings, notes, details, names)
    # Round 3b item 3 (RW-2): a run of a variation carries its base version's commit, so every label above reads
    # the base. With the service's word on which run is a variation (level 1 only), each label says so.
    labels = name_variations(extra, run_ids, labels, runs, spec_diffs)
    if told_apart:
        # Q-10715: equal in every fact and no variation named: the order rule every repeated label already had.
        ordered = _order_repeats(labels, details)
        if ordered != labels:
            for run, label in zip(runs, ordered, strict=True):
                run["label"] = label
            labels = ordered
            if len(runs) > 2 and isinstance(extra.get("summary_text"), str):
                extra["summary_text"] = _summarize_set(runs)
    # Level 3 (spec 03 §7.8 item 5, F-C1): the coins the runs trade, from their own Universe declarations, so the
    # card can show them and the model reads the same words (level 1 only; off, the answer is today's). F182: each
    # run's coin count, from the verdict read above (`GET /v1/compare`'s things), no read per run.
    coins = coins_block(declarations, labels, compare_coin_counts(extra, run_ids))
    if coins is not None:
        extra["coins"] = coins
    # Round 3b item 34 (L2-25): what each run's fee share is a share of (level 1 only).
    fee_rows = [
        {"backtest_id": run_id, **block}
        for run_id, block in zip(run_ids, map(fee_share_block, metrics_raw), strict=True)
        if block is not None
    ]
    if fee_rows:
        extra["fee_share_by_run"] = fee_rows
    if shared_strategy:
        # The audit row's join key (D.1's third ratio has none without
        # it): `outcome_ref_from_result` reads `extra.strategy_id`.
        extra["strategy_id"] = shared_strategy
        drift = _head_drift_next(client, shared_strategy, details)
        if drift:
            extra["next"] = drift
    # 3C-24 (level 1): the measured comparison of these versions, Keel's compare study, and whether this plan has it.
    attach_study_compare(extra, client, details)
    # Q-9758 (level 1): where a decision about the strategy these runs share is kept in Keel.
    attach_decision_home(extra, shared_strategy, run_ids)
    # L2-57 (level 1): runs of two or more strategies are a set; the read of them together is one call away.
    attach_set_read(extra, details, run_ids)
    # One cost model for the set when every run shares it (Q-2270); when they
    # differ, each run's rides `view.runs[i].cost_model` and the settings
    # warning names the difference.
    models = [run.get("cost_model") for run in runs]
    if models and all(models) and len({tuple(m[k] for k in COST_MODEL_KEYS) for m in models}) == 1:
        extra["cost_model"] = models[0]
    if grain:
        # The period table across the set (Q-2565): one `/periods` read per
        # run — keel-api's slice owner once per calendar period — aligned by
        # period label in the runs' order, so "how did v1 vs v2 do each
        # month" is ONE call and no backtest unit, not one summarize per
        # (run, month). Asked for explicitly: a refusal is the result.
        from ._backtest_view import align_periods, fetch_periods

        blocks = parallel_map(lambda run_id: fetch_periods(client, run_id, grain), run_ids)
        aligned = align_periods(blocks, labels)
        if aligned is not None:
            extra["periods"] = aligned
    if references:
        # Spec 03 §2.2 / R-28: the numbers ride `structuredContent`, the
        # series `_meta` (where the host takes it). `reference` keeps its
        # one-line shape (the first asked); `references` carries every one.
        # A COPY, not the same dict: the channel partition pops
        # `reference.series` and `references[].series` in place, and an
        # aliased first entry handed its series to `reference` alone (Q-2223).
        extra["reference"] = dict(references[0])
        extra["references"] = references

    view = build_comparison_view(
        runs=runs,
        name=name,
        window=window,
        warnings=warnings,
        notes=notes,
        overlap=overlap,
        url=hero_url,
        object_id=f"compare:{shared_strategy}" if shared_strategy else None,
        card_lines=card_lines,
    )
    if view is not None:
        extra["view"] = view
    # F117 (open list L1-13): the tried and fee share blocks cut as a run's answer cuts them (L2-26), on every
    # comparison that serves them (level 1 only: neither is served off).
    cut_like_a_run(extra)
    if compact:
        compact_set_answer(extra, run_ids)

    from ._render import card_render_block

    extra["render"] = card_render_block("backtest", fallback_url=hero_url, ctx=ctx)

    # agent-surface-quality (lane K2): level 1 on, `next` and the decision line lead the answer's own keys.
    from . import _backtest_steps

    return OutcomeResult(
        run_id=None,
        hero_url=hero_url,
        share_url=None,
        summary_metrics=None,
        resource_uri=None,
        extra=_backtest_steps.answered(extra),
    )


# ── Level 1 (tool spec T8, lanes B-6, B-5, C3) ──────────────────────────────────────────────────────────────────


def _baseline_first(ids: list[str], baseline: Any) -> list[str]:
    """``ids`` with the named baseline first. No name: the first id, as today (an older service, or none given).
    Lane D1's guard has refused ``baseline`` where the service does not list ``comparable``."""
    if not baseline:
        return ids
    if baseline not in ids:
        raise KeelError(
            f"`baseline` names {baseline}, which is not one of `backtest_ids`.",
            error_code="bad_compare_args",
            exit_code=2,
            suggestion="Name one of the compared ids as the baseline.",
        )
    return [baseline, *[i for i in ids if i != baseline]]


def _verdict_line(verdict: dict) -> str:
    row = verdict.get("row")
    said = str(verdict.get("verdict") or "").replace("_", " ")
    line = f"{verdict.get('other')} against {verdict.get('baseline')}: {said}"
    # Q-10440: a pair Together declines carries no row of the table, only its words
    if row is not None:
        line += f" (row {row})"
    if verdict.get("answer"):
        line += f": {verdict['answer']}"
    fix = verdict.get("fix") if isinstance(verdict.get("fix"), dict) else {}
    if fix.get("kind") not in (None, "none") and fix.get("words"):
        line += f" Fix: {fix['words']}"
    return line


def _lined_up(client: Any, verdicts: list[dict]) -> list[dict]:
    """Each pair the verdict says is comparable after lining up (row 11): both runs' totals over the days both
    traded (``GET /totals`` on that stretch, the service's numbers), with carry apart from price."""
    from ._backtest_view import by_source_block, parallel_map, run_read

    pairs = []
    for verdict in verdicts:
        days = verdict.get("days") if isinstance(verdict.get("days"), dict) else {}
        shared = days.get("shared") if isinstance(days.get("shared"), dict) else {}
        if verdict.get("verdict") != "comparable" or verdict.get("row") != 11:
            continue
        if not shared.get("first") or not shared.get("last"):
            continue
        pairs.append(
            (verdict, str(shared["first"])[:10], str(shared["last"])[:10], shared.get("traded"))
        )
    reads = [
        (ref, first, last)
        for verdict, first, last, _ in pairs
        for ref in (verdict["baseline"], verdict["other"])
    ]
    totals = parallel_map(lambda r: run_read(client, r[0], "totals", start=r[1], end=r[2]), reads)
    out = []
    for index, (verdict, first, last, count) in enumerate(pairs):
        base, other = totals[2 * index], totals[2 * index + 1]
        out.append(
            {
                "baseline": verdict["baseline"],
                "other": verdict["other"],
                "days": {"first": first, "last": last, "count": count},
                "baseline_totals": by_source_block(base),
                "other_totals": by_source_block(other),
            }
        )
    return out


# ── Level 1: several books or results together (tool spec T3, QD-74; lane C6b) ─────────────────────────────────

#: The sets a member may name instead of a reference: all of the account's running books of that kind.
TOGETHER_SETS = ("live", "paper")
#: The most members one read takes (keel-api ``schemas.together.MAX_MEMBERS``).
TOGETHER_MAX_MEMBERS = 12
#: Inputs of the side-by-side comparison that a read together does not take.
_NOT_TOGETHER = ("baseline", "under_test", "measure", "holds", "periods")


def _bad_together(words: str, suggestion: str) -> KeelError:
    return KeelError(words, error_code="bad_compare_args", exit_code=2, suggestion=suggestion)


def _together_body(args: dict) -> tuple[dict[str, Any], list[str], str | None]:
    """The body of ``POST /v1/together``, the references sent and the set named. Refuses before any call."""
    members = [str(m) for m in (args.get("members") or [])]
    if not members:
        raise _bad_together(
            "`weights` is read only with `members`.",
            "Name the members (`members`) and give a weight for each, summing to 1.",
        )
    asked = [name for name in _NOT_TOGETHER if args.get(name)]
    if asked:
        said = ", ".join(f"`{n}`" for n in asked)
        raise _bad_together(
            f"{said} {'is' if len(asked) == 1 else 'are'} not read with `members`; nothing was sent.",
            f"Re-call without {said}, or compare the backtests side by side without `members`.",
        )
    sets = list(dict.fromkeys(m for m in members if m in TOGETHER_SETS))
    if len(sets) > 1:
        raise _bad_together(
            "Name one set: `live` or `paper`.", "Read each set apart, or list its members."
        )
    named = [m for m in members if m not in TOGETHER_SETS]
    refs = list(dict.fromkeys([*(str(i) for i in args.get("backtest_ids") or []), *named]))
    if len(refs) > TOGETHER_MAX_MEMBERS:
        raise _bad_together(
            f"Read 2 to {TOGETHER_MAX_MEMBERS} members together (got {len(refs)}).",
            f"Name at most {TOGETHER_MAX_MEMBERS} books and backtests.",
        )
    body: dict[str, Any] = {}
    if refs:
        body["members"] = refs
    if sets:
        body["set"] = sets[0]
    if args.get("weights") is not None:
        body["weights"] = {str(k): float(v) for k, v in dict(args["weights"]).items()}
    if args.get("floor_days") is not None:
        body["min_shared_days"] = int(args["floor_days"])
    return body, refs, sets[0] if sets else None


def _together_echo(
    answer: Any, body: dict[str, Any], refs: list[str], named_set: str | None
) -> dict:
    """The tool's level 1 inputs the service says it applied, by the tool's own names (for ``require_applied``)."""
    applied = answer.get("applied") if isinstance(answer, dict) else None
    applied = applied if isinstance(applied, dict) else {}
    echo: dict[str, Any] = {}
    served = applied.get("members")
    if (
        isinstance(served, list)
        and all(ref in served for ref in refs)
        and (named_set is None or applied.get("set") == named_set)
    ):
        echo["members"] = served
    if "weights" in body and isinstance(applied.get("weights"), dict):
        echo["weights"] = applied["weights"]
    if "min_shared_days" in body and applied.get("min_shared_days") == body["min_shared_days"]:
        echo["floor_days"] = applied["min_shared_days"]
    return echo


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _pct(value: Any, *, signed: bool = True) -> str:
    v = _num(value)
    if v is None:
        return "not computed"
    return f"{v * 100:+.2f}%" if signed else f"{v * 100:.2f}%"


def together_lines(answer: dict) -> list[str]:
    """The read together in sentences, from the service's tables as served (nothing recomputed)."""
    tables = answer.get("tables") if isinstance(answer.get("tables"), dict) else {}
    the_set = answer.get("set") if isinstance(answer.get("set"), dict) else {}
    lines: list[str] = []
    declined = answer.get("declined") if isinstance(answer.get("declined"), dict) else None
    if declined:
        # Q-10440: the members' days close at different times, so the set is not read; the service's words lead.
        lines.append(
            f"{declined.get('message')} The set's figures are not read; each pair on one close is."
        )
    else:
        head = (
            "What-if at the given weights"
            if answer.get("kind") == "what_if"
            else "Together as held"
        )
        if the_set.get("rebalance") == "daily":
            head += ", back on the weights every day"
        sharpe = _num(the_set.get("sharpe"))
        lines.append(
            f"{head}, over the {the_set.get('days')} days every member has "
            f"({the_set.get('first_day')} to {the_set.get('last_day')}): return {_pct(the_set.get('total_return'))}, "
            f"volatility {_pct(the_set.get('vol'), signed=False)}, "
            f"Sharpe {'not computed' if sharpe is None else f'{sharpe:.2f}'}, "
            f"max drawdown {_pct(the_set.get('max_drawdown'))}."
        )
    for member in (
        answer.get("members") or []
    ):  # Q-10911: a book read at a result's daily close, not the UTC day
        if not isinstance(member, dict) or member.get("kind") != "book":
            continue
        at = member.get("read_at_closes") or (
            [member["daily_close"]] if not declined and member.get("daily_close") else []
        )
        if at:
            lines.append(
                f"{member.get('ref')} is read at its equity at {' and '.join(at)} UTC each day, "
                "the daily close of the results beside it."
            )
    for row in tables.get("shares") or []:
        risk = _num(row.get("risk_share_fraction"))
        lines.append(
            f"{row.get('member')}: return {_pct(row.get('total_return'))}; "
            f"{_pct(row.get('return_share'))} of the set's return; "
            f"{'not computed' if risk is None else f'{risk * 100:.0f}%'} of its risk."
        )
    for row in tables.get("pairs") or []:
        if row.get("declined"):  # Q-10440: a pair the service declines, in its words
            lines.append(f"{row.get('member')} and {row.get('member_b')}: {row.get('message')}")
            continue
        corr = _num(row.get("return_correlation"))
        said = (
            f"{row.get('member')} and {row.get('member_b')}: return correlation "
            f"{'not computed' if corr is None else f'{corr:.2f}'} over {row.get('days')} days"
        )
        overlap = _num(row.get("holdings_overlap"))
        if row.get("holdings") == "available" and overlap is not None:
            opposed = _num(row.get("holdings_opposed")) or 0.0
            said += f"; holdings in common {overlap * 100:.0f}%, held on opposite sides {opposed * 100:.0f}%"
        else:
            said += "; holdings in common not available (one of them keeps no daily holdings)"
        lines.append(said + ".")
    for row in tables.get("lineup") or []:
        if row.get("left_out"):
            lines.append(
                f"{row.get('member')}: {row.get('left_out')} of its {row.get('days')} days are not shared "
                "by every member and are left out of the set's figures."
            )
    lines.extend(_verdict_line(v) for v in answer.get("verdicts") or [] if isinstance(v, dict))
    lines.append(
        "Nothing is combined into one account; a what-if is numbers only and makes nothing that runs."
    )
    return lines


def _together(args: dict, ctx: ToolContext) -> OutcomeResult:
    """``POST /v1/together`` (capability ``comparable``): the members' figures together, each pair's, and Keel's
    verdict for each pair, in the answer the model reads. A refusal (too few shared days, with the count; a member
    not found) is the result."""
    from ._base import require_applied

    body, refs, named_set = _together_body(args)
    client = ctx.get_client()
    try:
        answer = client.post("/v1/together", json=body)
    except NotFoundError as e:
        detail = e.detail if isinstance(getattr(e, "detail", None), dict) else {}
        if detail.get("code"):
            raise
        # An uncoded 404 is a service without the route (an older keel-api during a roll).
        raise KeelError(
            "This Keel service cannot read books and results together yet; nothing was read.",
            error_code="usage_error",
            exit_code=2,
            suggestion="Re-call keel_backtest_compare without `members` and `weights`.",
        ) from e
    sent = {
        name: args[name]
        for name in ("members", "weights", "floor_days")
        if args.get(name) is not None
    }
    require_applied("keel_backtest_compare", sent, _together_echo(answer, body, refs, named_set))
    lines = together_lines(answer)
    extra = {
        "mode": "together",
        "together": answer,
        "summary_text": " ".join(lines),
        "lines": lines,
    }
    fit_together(extra)
    return OutcomeResult(
        run_id=None,
        hero_url=None,
        share_url=None,
        summary_metrics=None,
        resource_uri=None,
        extra=extra,
    )


#: Q-10683: what one pair's row keeps at the last step of :func:`fit_together` (its words are its line in ``lines``).
_TOGETHER_PAIR_CORE = (
    "member",
    "member_b",
    "declined",
    "return_correlation",
    "days",
    "holdings_overlap",
    "holdings_opposed",
)
#: What one service verdict keeps once :func:`fit_together` cuts it (its words are its line in ``lines``).
_TOGETHER_VERDICT_KEYS = ("baseline", "other", "verdict", "row", "code", "grade", "variation")


def _pair_key(a: Any, b: Any) -> frozenset:
    return frozenset((str(a), str(b)))


def fit_together(extra: dict[str, Any]) -> None:
    """Q-10683 (level 4 final build): a read of 10 or 11 books together was 104,887 and 128,528 characters, cut whole
    by the host and never read (``L4-11p-sonnet-j1`` and ``L4-11q-opus-j1`` ``06-``). Every pair's words sat four
    times (each verdict's ``answer``, each declined pair's ``message``, ``lines`` and ``summary_text``). Past
    :data:`~._backtest_view.ANSWER_BOUND_CHARS`, steps run in order until the answer fits, the way a study read's fit
    order does (Q-10581): each verdict and declined pair keeps its fields and leaves its words to its line; a verdict
    line that repeats its pair's declined line goes; ``summary_text`` keeps the set's line and points at ``lines``;
    pair rows drop their empty values, then keep the figures their line says. Each step taken is named in
    ``left_out`` with where its part is read. Kept whole: the set's figures, every member and every pair's line. A
    read under the bound is today's."""
    from ._backtest_view import ANSWER_BOUND_CHARS, _chars

    answer = extra.get("together")
    lines = extra.get("lines")
    if not isinstance(answer, dict) or not isinstance(lines, list):
        return
    if _chars(extra) <= ANSWER_BOUND_CHARS:
        return
    tables = answer.get("tables") if isinstance(answer.get("tables"), dict) else {}
    pairs = tables.get("pairs") if isinstance(tables.get("pairs"), list) else []
    pair_alone = (
        "keel_backtest_compare with members set to those two (one pair's whole verdict and figures)"
    )
    left: dict[str, str] = {}

    def verdicts() -> None:
        found = answer.get("verdicts")
        if isinstance(found, list):
            answer["verdicts"] = [
                {k: v[k] for k in _TOGETHER_VERDICT_KEYS if k in v} if isinstance(v, dict) else v
                for v in found
            ]
            left["together.verdicts"] = f"each verdict's words: its line in `lines`; {pair_alone}"

    def declined_pairs() -> None:
        tables["pairs"] = [
            {k: v for k, v in row.items() if k not in ("message", "closes")}
            if isinstance(row, dict) and row.get("declined")
            else row
            for row in tables.get("pairs") or []
        ]
        left["together.tables.pairs"] = (
            f"a declined pair's words: its line in `lines`; {pair_alone}"
        )

    def repeated_lines() -> None:
        said = {
            _pair_key(row.get("member"), row.get("member_b")): row.get("message")
            for row in pairs
            if isinstance(row, dict) and row.get("declined") and row.get("message")
        }
        repeats = {
            _verdict_line(v)
            for v in _original_verdicts
            if isinstance(v, dict)
            and v.get("answer")
            and said.get(_pair_key(v.get("baseline"), v.get("other"))) == v.get("answer")
        }
        extra["lines"] = [line for line in extra["lines"] if line not in repeats]
        left["lines"] = "a declined pair's verdict line: the pair's own line says the same words"

    def summary() -> None:
        extra["summary_text"] = f"{extra['lines'][0]} Every member and pair is a line of `lines`."
        left["summary_text"] = "the rest of the sentences: `lines`, in order"

    def empty_values() -> None:
        tables["pairs"] = [
            {k: v for k, v in row.items() if v not in (None, [], {})}
            if isinstance(row, dict)
            else row
            for row in tables.get("pairs") or []
        ]

    def core_values() -> None:
        tables["pairs"] = [
            {k: row[k] for k in _TOGETHER_PAIR_CORE if k in row} if isinstance(row, dict) else row
            for row in tables.get("pairs") or []
        ]
        left["together.tables.pairs"] = (
            "each pair's span, holdings days, shared coins, weight and forecast figures: "
            + pair_alone
        )

    _original_verdicts = [
        dict(v) if isinstance(v, dict) else v for v in answer.get("verdicts") or []
    ]
    for step in (verdicts, declined_pairs, repeated_lines, summary, empty_values, core_values):
        step()
        if _chars({**extra, "left_out": left}) <= ANSWER_BOUND_CHARS:
            break
    extra["left_out"] = left


def compare_coin_counts(extra: dict[str, Any], run_ids: list[str]) -> list[int] | None:
    """Each run's coin count, in ``run_ids``' order, as ``GET /v1/compare`` served it on its things (``coins``, the
    count of the run's record's ``coverage.coins.in_run``; F182); ``None`` unless every run has one (an older
    keel-api serves none, an older run's rebuilt record lists no coins)."""
    comparable = extra.get("comparable")
    things = comparable.get("things") if isinstance(comparable, dict) else None
    if not isinstance(things, list):
        return None
    served = {t.get("ref"): t.get("coins") for t in things if isinstance(t, dict)}
    counts = [served.get(run_id) for run_id in run_ids]
    if not counts or not all(isinstance(n, int) and not isinstance(n, bool) for n in counts):
        return None
    return counts


def coins_block(
    declarations: list[dict], labels: list[str], counts: list[int] | None = None
) -> dict[str, Any] | None:
    """The coins a comparison's runs trade, as ``{"line"}`` in the universe's own label ("Top 100 by volume ·
    Crypto"), or, when the runs differ, ``{"line", "by_run"}`` with each run's label before its universe (level 3
    item 5, F-C1: the compare card shows the coins, and every word it draws is in the text the model reads). Level 1
    only; ``None`` when it is off, a declaration was not read (the spec diff failed) or a universe has no label.

    F182: with ``counts`` (each run's coin count, :func:`compare_coin_counts`) the line names each run's count, after
    the universe the runs share: ``Top 100 by volume · Crypto; 98 in each run``, ``Top 100 by volume · Crypto; v1:
    98; v2: 95``, or, when the universes differ, ``v1: 98 (Top 100 by volume · Crypto); v2: 2 (Manual basket · 2
    assets)``; ``counts`` rides beside it. A count is said even when no universe label was read."""
    from ._strategy_view import universe_block
    from ._toolsets import level1_on

    if not level1_on():
        return None
    shown: list[str] | None = None
    if declarations and len(declarations) == len(labels):
        shown = [
            (universe_block(d.get("universe") or None) or {}).get("label") for d in declarations
        ]
        if not all(isinstance(s, str) and s for s in shown):
            shown = None
    if counts is not None and len(counts) == len(labels):
        differ = shown is not None and len(set(shown)) > 1
        if differ:
            # Each run's universe beside its count: one sentence a run.
            said = "; ".join(
                f"{label}: {n:,} ({universe})"
                for label, n, universe in zip(labels, counts, shown, strict=True)
            )
        else:
            said = (
                f"{counts[0]:,} in each run"
                if len(set(counts)) == 1
                else "; ".join(f"{label}: {n:,}" for label, n in zip(labels, counts, strict=True))
            )
            if shown is not None:
                said = f"{shown[0]}; {said}"
        block: dict[str, Any] = {"line": said, "counts": list(counts)}
        if differ:
            block["by_run"] = shown
        return block
    if shown is None:
        return None
    if len(set(shown)) == 1:
        return {"line": shown[0]}
    by_run = [f"{label}: {universe}" for label, universe in zip(labels, shown, strict=True)]
    return {"line": "; ".join(by_run), "by_run": shown}


def attach_level1_compare(
    extra: dict[str, Any], client: Any, run_ids: list[str], args: dict, details: list[dict]
) -> None:
    """The level 1 additions to a comparison, each in the answer the model reads.

    ``GET /v1/compare`` (capability ``comparable``) gives one verdict for each run against the baseline (the first
    id, or the one ``baseline`` names), relayed as given: its row, answer, differences, days and the fixing call.
    ``under_test``, ``measure`` and ``floor_days`` are inputs, so their refusal is the result; the verdict asked with
    none of them is an addition, and a failed read is named in ``level1_not_read``."""
    from keel.errors import KeelError as _KeelError

    from ._backtest_view import (
        COMPARABLE_CAPABILITY,
        SERIES_CAPABILITY,
        by_source_block,
        level1_on_for,
        parallel_map,
        run_read,
        tried_block,
    )

    missing: list[str] = []
    if level1_on_for(COMPARABLE_CAPABILITY):
        asked = {
            k: args[k] for k in ("under_test", "measure", "floor_days") if args.get(k) is not None
        }
        try:
            answer = client.get("/v1/compare", ref=list(run_ids), baseline=run_ids[0], **asked)
        except _KeelError:
            if asked:
                raise
            answer = None
        verdicts = answer.get("verdicts") if isinstance(answer, dict) else None
        if isinstance(verdicts, list):
            extra["comparable"] = {
                "reference": answer.get("reference"),
                "baseline": answer.get("baseline"),
                "under_test": answer.get("under_test"),
                "measure": answer.get("measure"),
                "things": answer.get("things"),
                "verdicts": verdicts,
                "lines": [_verdict_line(v) for v in verdicts if isinstance(v, dict)],
            }
            if level1_on_for(SERIES_CAPABILITY):
                lined = _lined_up(client, [v for v in verdicts if isinstance(v, dict)])
                if lined:
                    extra["lined_up"] = lined
        else:
            missing.append("comparable")
    if level1_on_for(SERIES_CAPABILITY):
        totals = parallel_map(lambda run_id: run_read(client, run_id, "totals"), run_ids)
        rows = []
        for run_id, answer in zip(run_ids, totals, strict=True):
            block = by_source_block(answer)
            rows.append(
                {"backtest_id": run_id, **block}
                if block
                else {"backtest_id": run_id, "line": "not read"}
            )
        extra["by_source_by_run"] = rows
    strategies = list(
        dict.fromkeys(str(d.get("strategy_id")) for d in details if d.get("strategy_id"))
    )
    tried = [
        t for t in parallel_map(lambda ref: tried_block(client, ref), strategies) if t is not None
    ]
    if tried:
        extra["tried"] = tried
    if missing:
        extra["level1_not_read"] = missing


# ── 3C-24: the measured comparison, one call away ──────────────────────────────────────────────────────────────

#: The compare study's subjects are two to eight pinned versions (``_output_schemas._PLAN_WORDS["subjects"]``).
_STUDY_SUBJECTS_MAX = 8


def _study_subjects(details: list[dict]) -> list[str]:
    """``Strategy("str_…@v")`` for each distinct version among the compared runs, the baseline's first."""
    refs: list[str] = []
    for detail in details:
        strategy_id, version = detail.get("strategy_id"), detail.get("sequence_number")
        if not strategy_id or not isinstance(version, int) or isinstance(version, bool):
            continue
        ref = f'Strategy("{strategy_id}@{version}")'
        if ref not in refs:
            refs.append(ref)
    return refs[:_STUDY_SUBJECTS_MAX]


def attach_decision_home(
    extra: dict[str, Any], strategy_id: str | None, run_ids: list[str] | None = None
) -> None:
    """Q-9758, level 1 on only: ``decision_home``, where a compare's conclusion is kept in Keel, with the call that
    keeps it (``_backtest_steps.record_line``; the opening Q-9758 proved is kept word for word).

    agent-surface-quality (lane K2, spec 01 §4 K; report I §2.3): the line was said only for runs of ONE strategy and
    named no call, in 20 of 47 compares, as the answer's last line; no record exists in prod. Runs of one strategy
    get the decision about it; runs of several get a finding about the baseline run; both rest on the compared runs.
    Said only where this surface lists ``keel_record`` for the caller, as a fact about where a conclusion is kept,
    never a request to write one. Nothing is read."""
    from ._backtest_steps import record_line
    from ._toolsets import level1_on

    if not level1_on():
        return
    line = record_line(strategy_id, run_ids)
    if line:
        extra["decision_home"] = line


def attach_study_compare(extra: dict[str, Any], client: Any, details: list[dict]) -> None:
    """3C-24: a compare of runs of two or more versions points to the measured comparison, Keel's ``compare`` study
    (whether the difference is too small to matter, how alike the versions' returns are), with the call that plans
    it, or, when this plan does not include it, that fact alone (no other plan named: Q-9811).

    Level 1 on and Research served only; otherwise nothing is added and ``/v1/me`` is not read. The plan read is one
    ``GET /v1/me``, advisory: a failed read leaves the plan unsaid and keeps the call. ``study_compare`` holds the
    line; ``next_call`` is set only when no other next call holds the place and the plan is not known to lack it."""
    from ._toolsets import level1_on, research_served

    if not level1_on() or not research_served():
        return
    subjects = _study_subjects(details)
    one_version_varied = len(subjects) == 1 and bool(_variations_by_run(extra.get("comparable")))
    if len(subjects) < 2 and not one_version_varied:
        return
    from .plan_status import _research_block

    try:
        me = client.get("/v1/me")
    except KeelError:
        me = None
    research = _research_block(me) if isinstance(me, dict) else None
    included = (research or {}).get("templates_included")
    plan = tool_ref("keel_research_plan")
    block: dict[str, Any] = {}
    if one_version_varied:
        # F48 (open list L3-20): runs of ONE version with its settings varied are not a compare study's (it takes two
        # to eight versions); Keel's study of one version's settings is the settings map. Said as a fact, the call
        # with this version, never a next call (an optional read, QD-91); when this plan does not include it, that fact
        # alone: a compare answer is no limit the person reached, so it names no other plan (Q-9811, below).
        if isinstance(included, list) and "map" not in included:
            block["included"] = False
            block["line"] = (
                "These runs are one version with its settings varied; Keel's settings map measures such variations "
                "as one study, and this plan does not include it."
            )
        else:
            if isinstance(included, list):
                block["included"] = True
            from ._research_view import next_call

            made = next_call("keel_research_plan", {"template": "map", "subjects": [subjects[0]]})
            block["line"] = (
                "These runs are one version with its settings varied; Keel's settings map measures such variations "
                f"as one study: {made}."
            )
        extra["study_compare"] = block
        return
    # L2-58 (A-5): one sentence each, every fact kept (what the study measures, the call, or that this plan does not
    # include it). A compare answer is no limit the person reached, so it names no other plan (mcp-conversion D-15,
    # "Not on a ready answer"; Q-9811): the plans that include the study are named at its wall, when one is planned.
    if isinstance(included, list) and "compare" not in included:
        block["included"] = False
        block["line"] = (
            "Keel's compare study measures whether the gap is too small to matter and how alike the versions' "
            "returns are; this plan does not include it."
        )
        extra["study_compare"] = block
        return
    if isinstance(included, list):
        block["included"] = True
    block["line"] = (
        f"Whether the gap is too small to matter, and how alike the versions' returns are: {plan} with "
        f'template="compare" and these {len(subjects)} versions.'
    )
    extra["study_compare"] = block
    if "next_call" not in extra:
        extra["next_call"] = {
            "tool": "keel_research_plan",
            "args": {"template": "compare", "subjects": subjects},
            "reason": "the measured comparison of these versions",
        }


# ── L2-57: runs of several strategies, read together one call away ─────────────────────────────────────────────

#: The fewest days every member must share by default (keel-api ``schemas.together.DEFAULT_MIN_SHARED_DAYS``; the
#: ``floor_days`` input says the same). Runs whose windows share fewer would be refused, so the read is not offered.
SET_READ_MIN_SHARED_DAYS = 30

#: What the read together adds to a side-by-side compare (``_together``, ``together_lines``).
SET_READ_ADDS = (
    "these runs as one set: its return, volatility, Sharpe and drawdown on the days every run has, each pair's "
    "return correlation and holdings in common with Keel's verdict, each run's share of the set's return and risk, "
    "and the set without each run; with `weights`, a what-if at those weights (numbers only, nothing is combined "
    "into one account)"
)


def _shared_window_days(details: list[dict]) -> int | None:
    """Days every run's window covers, or ``None`` when a window cannot be read."""
    from ._backtest_view import _parse_date

    spans = [(_parse_date(d.get("start_date")), _parse_date(d.get("end_date"))) for d in details]
    if not spans or any(start is None or end is None for start, end in spans):
        return None
    return max(0, (min(end for _, end in spans) - max(start for start, _ in spans)).days)


def attach_set_read(extra: dict[str, Any], details: list[dict], run_ids: list[str]) -> None:
    """L2-57 (T27): a compare whose runs belong to two or more strategies offers, in ``more``, the read of them
    together (``members``): W41 Sonnet compared five books' runs side by side and summed their P&L by hand.

    An optional read, never ``next_call`` (Opus follows a next call). Level 1 on and ``comparable`` listed (the
    service that serves ``members``) only; and not when the windows share fewer days than the read's default floor,
    which it would refuse. Otherwise nothing is added."""
    from ._backtest_view import COMPARABLE_CAPABILITY, level1_on_for

    if not level1_on_for(COMPARABLE_CAPABILITY):
        return
    strategies = {str(d.get("strategy_id")) for d in details if d.get("strategy_id")}
    if len(strategies) < 2:
        return
    shared = _shared_window_days(details)
    if shared is not None and shared < SET_READ_MIN_SHARED_DAYS:
        return
    extra.setdefault("more", []).append(
        {"tool": "keel_backtest_compare", "args": {"members": list(run_ids)}, "adds": SET_READ_ADDS}
    )


# ── 3C-23: a set's answer the host does not cut ────────────────────────────────────────────────────────────────

#: What the card draws of each run (``card-compare.js``: ``label``, ``url``, ``metrics`` by the served rows,
#: ``diff``, ``curve``). The rest of a run (its version, status, window, order realism and cost model) is said by the
#: table, the warnings and ``keel_backtest_summarize``.
CARD_RUN_KEYS = ("label", "url", "metrics", "diff", "curve")

#: The fields of one service verdict a compact set keeps: who against whom, the verdict and its row, the fix's call.
#: The verdict's answer and fix are in ``comparable.lines`` in words.
_COMPACT_VERDICT_KEYS = ("baseline", "other", "row", "verdict", "grade", "variation")

#: A pin: an eight-run compare with level 1 on stays under this many characters of model-visible answer.
COMPACT_SET_PIN = 25_000


def cut_like_a_run(extra: dict[str, Any]) -> None:
    """F117 (open list L1-13): ``tried`` rows keep their sentence, ``ref`` and ``configs`` (the breakdowns are the
    ``keel_find`` tried read, named once in ``more``), and each ``fee_share_by_run`` row's line says the gross share
    and what the net figure is, as a run's answer says them (``_backtest_view.without_restatements``)."""
    from ._backtest_view import fee_share_cut, tried_cut

    if isinstance(extra.get("tried"), list):
        rows, entries = [], []
        for row in extra["tried"]:
            if isinstance(row, dict) and isinstance(row.get("sentence"), str):
                row, entry = tried_cut(row)
                if entry is not None and entry not in entries:
                    entries.append(entry)
            rows.append(row)
        extra["tried"] = rows
        if entries:
            extra["more"] = [*(extra.get("more") or []), *entries]
    if isinstance(extra.get("fee_share_by_run"), list):
        extra["fee_share_by_run"] = [
            fee_share_cut(row) if isinstance(row, dict) else row
            for row in extra["fee_share_by_run"]
        ]


def _compact_set(n_runs: int) -> bool:
    """A set of three or more runs, with level 1 on: its answer is the table, the verdicts and the warnings."""
    from ._toolsets import level1_on

    return n_runs > 2 and level1_on()


def compact_set_answer(extra: dict[str, Any], run_ids: list[str]) -> None:
    """3C-23: a compare of three to eight runs, level 1 on, cut to the table, the verdicts and the warnings.

    A four-run answer was 65,752 characters and an eight-run one 103,906; the host cut each whole, verdict included,
    while the table that answers was 1,858. Kept whole: ``summary_text``, ``view.markdown`` (the table), the
    warnings and notes, each verdict in words (``comparable.lines``) and each run's by-source line. Cut, and named
    in ``left_out`` with the read that serves each in full: each run's stored metrics (``metrics_raw_by_run``, the
    same runs as the table a second time), the parts of ``view.runs`` no card draws, each verdict's differences and
    day counts, the numbers behind each by-source and lined-up line, and the steps of each spec diff. Off, or two
    runs, the answer is today's."""
    summarize = tool_ref("keel_backtest_summarize")
    left: dict[str, str] = {}
    if "metrics_raw_by_run" in extra:
        extra.pop("metrics_raw_by_run")
        left["metrics_raw_by_run"] = (
            f"each run's stored metrics: {summarize} with that run's backtest_id"
        )
    view = extra.get("view")
    if isinstance(view, dict) and isinstance(view.get("runs"), list):
        rows = {r.get("key") for r in view.get("rows") or [] if isinstance(r, dict)}
        view["runs"] = [_card_run(run, rows) for run in view["runs"]]
        if isinstance(view.get("deltas"), list) and rows:
            # Each delta is a subtraction this tool made (never a stored value): kept to four decimals.
            view["deltas"] = [
                {k: _rounded(v) for k, v in delta.items() if k in rows}
                if isinstance(delta, dict)
                else delta
                for delta in view["deltas"]
            ]
        left["view.runs"] = (
            f"each run's version, status, window, order realism and cost model: {summarize} with its backtest_id"
        )
    comparable = extra.get("comparable")
    if isinstance(comparable, dict) and isinstance(comparable.get("verdicts"), list):
        comparable["verdicts"] = [_compact_verdict(v) for v in comparable["verdicts"]]
        comparable.pop("things", None)
        left["comparable.verdicts"] = (
            "each verdict's differences and day counts: a compare of that pair alone"
        )
    if isinstance(extra.get("by_source_by_run"), list):
        extra["by_source_by_run"] = [
            _keep(row, ("backtest_id", "line")) for row in extra["by_source_by_run"]
        ]
        left["by_source_by_run"] = f"the numbers behind each line: {summarize} with series=totals"
    if isinstance(extra.get("lined_up"), list):
        extra["lined_up"] = [
            _keep(pair, ("baseline", "other", "days")) for pair in extra["lined_up"]
        ]
        left["lined_up"] = (
            f"each lined-up pair's P&L by source over its days: {summarize} with series=totals, start and end those "
            "days"
        )
    if isinstance(extra.get("fee_share_by_run"), list):
        # The sentence on what the net share is a share of is said once, on the first row.
        extra["fee_share_by_run"] = [
            row
            if index == 0
            else _keep(row, ("backtest_id", "fees_pct_of_gross_profit", "fees_pct_of_net_profit"))
            for index, row in enumerate(extra["fee_share_by_run"])
        ]
    if isinstance(extra.get("tried"), list):
        extra["tried"] = [_keep(t, ("ref", "sentence")) for t in extra["tried"]]
    if isinstance(extra.get("spec_diffs"), list) and any(
        isinstance(d, dict) and isinstance(d.get("pipeline"), dict) for d in extra["spec_diffs"]
    ):
        extra["spec_diffs"] = [_compact_spec_diff(d) for d in extra["spec_diffs"]]
        left["spec_diffs"] = (
            f"each step added, removed or changed: {tool_ref('keel_strategy_diff')}"
        )
    if left:
        extra["left_out"] = {
            "line": (
                f"A compare of {len(run_ids)} runs serves the table, the verdicts and the warnings; the rest is one "
                f"read away. One run in full: {summarize}."
            ),
            "fields": left,
        }


def _rounded(value: Any) -> Any:
    return round(value, 4) if isinstance(value, float) else value


def _keep(row: Any, keys: tuple[str, ...]) -> Any:
    return {k: row[k] for k in keys if k in row} if isinstance(row, dict) else row


def _card_run(run: Any, rows: set) -> Any:
    if not isinstance(run, dict):
        return run
    kept = {k: run[k] for k in CARD_RUN_KEYS if k in run}
    if isinstance(kept.get("metrics"), dict) and rows:
        kept["metrics"] = {k: v for k, v in kept["metrics"].items() if k in rows}
    return kept


def _compact_verdict(verdict: Any) -> Any:
    if not isinstance(verdict, dict):
        return verdict
    kept = {k: verdict[k] for k in _COMPACT_VERDICT_KEYS if verdict.get(k) is not None}
    if _fix_calls(verdict):
        kept["fix_calls"] = verdict["fix"]["calls"]
    return kept


def _compact_spec_diff(diff: Any) -> Any:
    """A spec diff as its summary and how many steps each kind of change touched; the declarations whole."""
    if not isinstance(diff, dict) or not isinstance(diff.get("pipeline"), dict):
        return diff
    pipeline = diff["pipeline"]
    counts = {
        k: len(pipeline[k])
        for k in ("added", "removed", "changed")
        if isinstance(pipeline.get(k), list)
    }
    out = {**diff, "pipeline": {"summary": pipeline.get("summary"), "steps": counts}}
    return out


def _fix_calls(verdict: dict) -> bool:
    fix = verdict.get("fix")
    return isinstance(fix, dict) and bool(fix.get("calls"))


def _variations_by_run(comparable: Any) -> dict[str, dict]:
    """``{run id: {"ref", "description"}}`` for each compared run the service names as a run of a variation.

    From lane R3b-C's comparable answer (each verdict's ``variation.baseline`` / ``variation.other``, keyed by the
    verdict's ``baseline`` / ``other``), else a thing whose one config is a variation's reference
    (``str_…@1{…}``). Nothing when the read was not made (level 1 off) or names none."""
    from ._backtest_view import variation_shown

    found: dict[str, dict] = {}
    if not isinstance(comparable, dict):
        return found
    for verdict in comparable.get("verdicts") or []:
        if not isinstance(verdict, dict) or not isinstance(verdict.get("variation"), dict):
            continue
        for side in ("baseline", "other"):
            shown = variation_shown(verdict["variation"].get(side))
            if shown is not None and verdict.get(side):
                found.setdefault(str(verdict[side]), shown)
    for thing in comparable.get("things") or []:
        if not isinstance(thing, dict) or not thing.get("ref"):
            continue
        configs = thing.get("configs")
        if isinstance(configs, list) and len(configs) == 1 and "{" in str(configs[0]):
            found.setdefault(str(thing["ref"]), {"ref": str(configs[0]), "description": None})
    return found


def name_variations(
    extra: dict[str, Any],
    run_ids: list[str],
    labels: list[str],
    runs: list[dict[str, Any]],
    spec_diffs: list[Any],
) -> list[str]:
    """Each run of a variation named as that variation: its column head, its diff cell, and the spec diff, which
    reads two runs of one saved version as "identical". Returns the labels; ``runs`` and ``spec_diffs`` are
    changed in place. With no variation named, everything is as it was."""
    from ._backtest_view import variation_label

    varied = _variations_by_run(extra.get("comparable"))
    if not varied:
        return labels
    out = list(labels)
    for index, run_id in enumerate(run_ids):
        shown = varied.get(run_id)
        if shown is None:
            continue
        said = variation_label(shown)
        out[index] = f"{labels[index]} {said}"
        runs[index]["label"] = out[index]
        runs[index]["variation"] = shown["ref"]
        if index and runs[index].get("diff") in (DIFF_IDENTICAL, "", None):
            runs[index]["diff"] = said
    base = varied.get(run_ids[0])
    for index in range(1, len(run_ids)):
        diff = spec_diffs[index] if index < len(spec_diffs) else None
        other = varied.get(run_ids[index])
        if not isinstance(diff, dict) or (base is None and other is None):
            continue
        diff["variation"] = {
            "baseline": base["ref"] if base else None,
            "other": other["ref"] if other else None,
        }
        pipeline = diff.get("pipeline")
        if isinstance(pipeline, dict) and pipeline.get("summary") == DIFF_IDENTICAL:
            sides = [s for s in (base, other) if s is not None]
            pipeline["summary"] = "the same saved source; " + "; ".join(
                f"{s['ref']} varies it: {s.get('description') or 'its settings'}" for s in sides
            )
    if len(run_ids) == 2 and isinstance(extra.get("summary_text"), str):
        said = [variation_label(varied[r]) for r in run_ids if r in varied]
        extra["summary_text"] += "; " + "; ".join(s for s in said if s)
    elif len(run_ids) > 2 and isinstance(extra.get("summary_text"), str):
        # 3D-29 (b1 28-04): the set's summary was written before the labels above, so a version and two of its
        # variations read "v2 …; v2 …; v2 …". Written again from each run's column label.
        extra["summary_text"] = _summarize_set(runs)
    return out


def _period_on_purpose(comparable: Any) -> bool:
    """True when the service's comparable answer has ``period`` under test (the echoed ``under_test``) and a
    verdict sets the runs side by side because the period differs on purpose. Level 1 only (no read, no answer)."""
    if not isinstance(comparable, dict):
        return False
    asked = comparable.get("under_test")
    if isinstance(asked, dict):
        asked = asked.get("name")
    if asked != "period":
        return False
    for verdict in comparable.get("verdicts") or []:
        if not isinstance(verdict, dict):
            continue
        tested = verdict.get("under_test")
        if (
            verdict.get("verdict") == "side_by_side"
            and isinstance(tested, dict)
            and tested.get("name") == "period"
            and tested.get("differs")
        ):
            return True
    return False


def supersede_window_warning(
    extra: dict[str, Any],
    warnings: list[str],
    notes: list[str],
    details: list[dict],
    names: list[str],
) -> None:
    """3D-29: with ``period`` under test on purpose, the windows sentence (``compare_windows``, which ends "… so
    these runs are not comparable on it. … pass its start_date/end_date to the others") is taken out of
    ``warnings`` and ``notes`` (so out of ``comparability_warnings`` and the text, in place) and named in
    ``comparability_superseded`` with ``superseded_by: "comparable"``. ``comparability_warnings`` stays a list of
    strings (its readers' shape). A window that could not be read keeps its warning. Nothing else moves."""
    if not _period_on_purpose(extra.get("comparable")):
        return
    from ._backtest_view import compare_windows, window_block

    windows = [window_block(d.get("start_date"), d.get("end_date")) for d in details]
    verdict = compare_windows(windows, names)
    if verdict is None or verdict.get("overlap_pct") is None:
        return
    sentence = verdict["sentence"]
    moved = False
    for bucket in (warnings, notes):
        while sentence in bucket:
            bucket.remove(sentence)
            moved = True
    if moved:
        extra["comparability_superseded"] = [
            {
                "warning": sentence,
                "superseded_by": "comparable",
                "why": (
                    "period is under test, so the windows differ on purpose; the verdict in comparable.lines says "
                    "what that means for these runs"
                ),
            }
        ]


def _run_block(detail: dict) -> dict:
    return {
        "backtest_id": detail.get("id"),
        "strategy_id": detail.get("strategy_id"),
        "strategy_name": detail.get("strategy_name"),
        "commit_id": detail.get("commit_id"),
        "engine": detail.get("engine"),
        "period": {
            "start_date": detail.get("start_date"),
            "end_date": detail.get("end_date"),
        },
    }


def _metrics_by_run(metrics_raw: list[dict]) -> tuple[dict, dict]:
    """`{key: [v0, v1, ...]}` aligned with `runs[]` — the N-shape of the
    two-id `performance` / `cost_profile` blocks. Values verbatim, except
    the drawdown, stated once as `max_drawdown_pct` ≤ 0 (Q-1805)."""
    from ._backtest_view import era_metrics, signed_drawdown

    metrics_raw = [signed_drawdown(era_metrics(m)) for m in metrics_raw]

    def columns(keys):
        out: dict[str, list[Any]] = {}
        for key in keys:
            if any(key in m for m in metrics_raw):
                out[key] = [m.get(key) for m in metrics_raw]
        return out

    return columns(_PERFORMANCE_KEYS), columns(_COST_PROFILE_KEYS)


def _summarize_set(runs: list[dict]) -> str:
    """One line naming each run's headline — the >2 twin of `_summarize`."""
    parts = []
    for run in runs:
        metrics = run.get("metrics") or {}
        sharpe = metrics.get("sharpe")
        if isinstance(sharpe, (int, float)) and not isinstance(sharpe, bool):
            parts.append(f"{run['label']} Sharpe {sharpe:.2f}")
        else:
            parts.append(str(run["label"]))
    return "; ".join(parts) if parts else "No comparable metrics found."


#: `backtest_ids`' line while `members` is served (round 3b item 11, RW-28): the parameter's own line, never the
#: hosted description (QD-85).
LEVEL1_BACKTEST_IDS_TEXT = (
    "Two to eight run ids (`btr_...`, the `run_id` that `keel_backtest_run` returns), the baseline first. Deltas are "
    "each run minus the first. With `members`, any of them join the set, and none are needed."
)


def level1_compare_schema(schema: dict) -> dict:
    """``schema`` (as this caller is served it, level 1 inputs already kept or dropped) with `backtest_ids` not
    required while `members` is in it: "my paper books together" is `members` alone (RW-28). The handler already
    reads `members` first and refuses fewer than two ids without it, so nothing is accepted that it did not take.

    A schema without `members` (level 1 off, `comparable` not listed, the hosted connector's reviewed schema) is
    returned as the same object, so no published schema moves for a caller who is off. Applied by the adapters
    through ``_level1_enums.level1_enum_view`` (the integrator's line, handoffs/R3b-B.md)."""
    props = schema.get("properties") if isinstance(schema, dict) else None
    if not isinstance(props, dict) or "members" not in props or "backtest_ids" not in props:
        return schema
    ids = {**props["backtest_ids"], "minItems": 1, "description": LEVEL1_BACKTEST_IDS_TEXT}
    required = [name for name in schema.get("required") or [] if name != "backtest_ids"]
    out = {**schema, "properties": {**props, "backtest_ids": ids}}
    if required:
        out["required"] = required
    else:
        out.pop("required", None)
    return out


#: Level 1, every host (agent-surface-quality spec 01 §3, lane K2; ASQ-7, ASQ-10, ASQ-18): what the tool does, in
#: the person's words, with the tools it is not for in the first line (Q-1798: a host shows one line a tool), then
#: when to use it, then the facts earlier rounds proved, every name the reviewed copy named kept. One text for the
#: hosted connector's new definitions and for the CLI and local server with level 1 on.
#: Sources: report P's opening for this tool, the strategy-fork-and-iterate skill ("versions are read side by side
#: with one `keel_backtest_compare`"), the backtest-and-analyze skill ("results over different windows do not
#: compare") and report I §2.3 (runs of separate strategies were never pointed at a compare).
_LISTED_LEVEL1_BACKTEST_COMPARE = (
    "Sets two to eight finished backtests side by side, which did better and why; not for one run alone "
    "(`keel_backtest_summarize`). Use this when the person asks which version, setting or strategy is better, "
    "after a change was tested against its base, or when several strategies were backtested over one window. "
    "One table with deltas against the baseline (the first id, or `baseline`), each run's cost profile "
    "(resizes, turnover, fees), overlaid equity curves and, when the sources resolve, a declaration and step "
    "diff. Takes every id in one call, across versions of one strategy or across strategies; each run gets "
    "Keel's verdict against the baseline, and notes say when windows, engines, carry or strategies differ. "
    "`keel_strategy_restore` makes a chosen version the latest. `members` reads books and backtests together "
    "as one set instead."
)

BACKTEST_COMPARE = register(
    OutcomeTool(
        name="keel_backtest_compare",
        listed_level1_description=_LISTED_LEVEL1_BACKTEST_COMPARE,
        required_action="backtest.read",
        cli_path=("backtest", "compare"),
        toolset="backtest",
        # grounded-in: system/backtest_costs.md:9-18 ("Backtest cost
        # defaults" — fees/slippage are modelled, so cost deltas between
        # runs are real signal); system/trading_domain.md:25 (too many
        # trades / high turnover is a named failure mode — costs dominate
        # short timeframes); system/chat/collaboration.md:52-69 (§4 iterate
        # one change at a time and confirm what actually changed between
        # two versions).
        description=(
            "Compare 2–8 completed backtests side by side in one table; one run alone is "
            "`keel_backtest_summarize`. Deltas against the first id and "
            "each run's cost profile (resizes, turnover, fees), overlaid equity curves, "
            "notes when windows, engines, carry or strategies differ, and — when the "
            "sources resolve — a declaration and step diff. It "
            "takes every id in one call; saved versions of one strategy compare the same "
            "way, and `keel_strategy_restore` makes a chosen version the latest."
        ),
        level1_description=_LISTED_LEVEL1_BACKTEST_COMPARE,
        input_schema={
            "type": "object",
            "required": ["backtest_ids"],
            "properties": {
                "backtest_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": COMPARE_MIN_IDS,
                    "maxItems": COMPARE_MAX_IDS,
                    "description": (
                        "Two to eight backtest_ids, the baseline first. "
                        "Deltas are each run minus the first."
                    ),
                    "x-cli-positional": True,
                },
                "holds": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["BTC", "ETH", "SOL"]},
                    "minItems": 1,
                    "maxItems": 3,
                    "uniqueItems": True,
                    "description": (
                        "Optional price-only hold lines for comparison with holding "
                        "the asset itself: 1–3 of BTC, ETH, SOL, each over the span "
                        "every run covers; when the runs share none, over run 1's span, "
                        "marked `common_span: false`. Omitted, no price data is read."
                    ),
                },
                "periods": {
                    "type": "string",
                    "enum": list(PERIOD_GRAINS),
                    "description": PERIODS_PARAM_TEXT,
                },
                # Level 1 (tool spec T8, handoffs/B-6.md): published and sent only while the service lists
                # `comparable`. Without `baseline` the first id is the baseline, as today.
                "baseline": {
                    "type": "string",
                    "description": (
                        "The baseline, by id: one of `backtest_ids`. Deltas and each verdict are against it."
                    ),
                    "x-level1": "comparable",
                },
                "under_test": {
                    "type": "string",
                    "description": (
                        "The one thing under test: a condition (`period`, `pick_day`, `cost`, `fees`, `slippage`, "
                        "`delay`), `universe`, or a setting's address (`step[2].period`). A named condition that "
                        "differs is set side by side on purpose."
                    ),
                    "x-level1": "comparable",
                },
                "measure": {
                    "type": "string",
                    "description": "A measure id (e.g. `sharpe.research.daily`): its floor of shared days applies.",
                    "x-level1": "comparable",
                },
                "floor_days": {
                    "type": "integer",
                    "minimum": 1,
                    "description": (
                        "The fewest shared days the pair is held to; wins over the measure's floor. With "
                        "`members`, the fewest days every member must share (default 30, at least 2)."
                    ),
                    "x-level1": "comparable",
                },
                # Level 1 (tool spec T3, QD-74; lane C6b): the read together, on `POST /v1/together`.
                "members": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": TOGETHER_MAX_MEMBERS,
                    "description": (
                        "Read books and backtests together instead of side by side: references (`dep_…` a "
                        "book, `btr_…` a backtest), or `live` or `paper` for every running book of that kind. "
                        "`backtest_ids` join them. 2 to 12 members; each is read on its own account, and "
                        "nothing is combined into one."
                    ),
                    "x-level1": "comparable",
                },
                "weights": {
                    "type": "object",
                    "additionalProperties": {"type": "number", "minimum": 0},
                    "description": (
                        "With `members`: a what-if, the set's capital split at these weights, one for every "
                        "member by its reference, summing to 1. Numbers only; nothing is made or run."
                    ),
                    "x-level1": "comparable",
                },
            },
        },
        annotations={
            "title": "Compare Backtests",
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
