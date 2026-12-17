"""L1-05 (Q-10362): with level 1 on, a run's ``metrics_raw`` leaves out the members ``summary_metrics`` already says.

A hosted run answer carried every canonical metric twice: once in ``summary_metrics`` (the model's block) and again
in ``metrics_raw`` (the worker's stored block, verbatim). ``_backtest_view.unrepeated_metrics`` drops a stored member
only when the summary carries the same fact under a name it is served by (its own, its era's, the signed drawdown);
everything else stays verbatim, so the two blocks together are still every stored metric. Off, today's bytes.

Seeded red: ``unrepeated_metrics`` returning ``metrics`` unchanged reds the run and summarize arms; matching by value
alone (any summary member) reds the different-fact arm; the era rename unread reds the Era B arm.
"""

from __future__ import annotations

from keel.tools.outcomes import _toolsets
from keel.tools.outcomes._backtest_view import unrepeated_metrics
from keel.tools.outcomes.backtest_run import _extract_summary_metrics


ON = _toolsets.Level1State(on=True, capabilities=frozenset())

STORED = {
    "sharpe_ratio": 1.234,
    "total_return": 31.79,
    "max_drawdown": 12.5,  # the worker's unsigned magnitude; the summary says -12.5 under max_drawdown_pct
    "win_rate": 0.55,
    "num_trades": 40,
    "fees_paid": 812.4,
    "fees_pct_of_net_profit": 73.0,
    "fees_pct_of_gross_profit": 12.5,  # the drawdown's magnitude, a different fact the summary never says: kept
    "warnings": ["thin data"],
    "store": {"generation": 7},
}


def _cut(stored):
    with _toolsets.level1_context(ON):
        return unrepeated_metrics(stored, _extract_summary_metrics(stored))


def test_a_stored_metric_the_summary_says_is_sent_once():
    summary = _extract_summary_metrics(STORED)
    kept = _cut(STORED)
    for key in ("sharpe_ratio", "total_return", "max_drawdown", "win_rate", "num_trades"):
        assert key not in kept, key
    assert summary["max_drawdown_pct"] == -12.5  # where the drawdown is said
    # every member the summary does not say stays, verbatim
    assert kept == {
        "fees_paid": 812.4,
        "fees_pct_of_net_profit": 73.0,
        "fees_pct_of_gross_profit": 12.5,
        "warnings": ["thin data"],
        "store": {"generation": 7},
    }
    # the two blocks together still hold every stored fact
    assert set(STORED) <= set(kept) | set(summary) | {"max_drawdown"}


def test_a_different_fact_of_the_same_value_stays():
    """A member whose value matches only ANOTHER summary member stays (no value-only match)."""
    stored = {"sharpe_ratio": 1.0, "fees_paid": 1.0}
    kept = _cut(stored)
    assert kept == {"fees_paid": 1.0}


def test_era_b_reads_the_renamed_key():
    """Era B stores its position win rate as `win_rate`; the summary says it as `position_win_rate`."""
    stored = {"trade_model": "position_round_trip", "win_rate": 0.6, "total_trades": 9}
    summary = _extract_summary_metrics(stored)
    assert summary["position_win_rate"] == 0.6 and "win_rate" not in summary
    kept = _cut(stored)
    assert "win_rate" not in kept
    assert kept == {
        "trade_model": "position_round_trip",
        "total_trades": 9,
    }  # positions: not in the summary


def test_off_is_todays_block():
    with _toolsets.level1_context(_toolsets.LEVEL1_OFF):
        assert unrepeated_metrics(STORED, _extract_summary_metrics(STORED)) is STORED
