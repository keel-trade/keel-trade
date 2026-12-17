"""Lane L1B, L1-34 (F36, 3C-7; Q-10230): the positions read's ``measures`` ask says a figure the run did not record.

keel-api's ``measures`` block leaves a figure the run did not record ABSENT (``read_trade_measures``), and serves
``run_not_recorded`` (``{field: words}``, by the run's era) beside it; the SDK dropped the words, so a run of the
trades-only era answered with no position count and no word of why. The words now ride in ``measures.not_recorded``
and the counts line says them.

Seed: the relay of ``run_not_recorded`` dropped (``if isinstance(not_recorded, dict) and not_recorded:`` ->
``if False:``) and ``_not_recorded_clause`` returning None -> both arms red; the all-recorded control stays green.
"""

from __future__ import annotations

import copy

from tests.test_d4_backtest_level1 import (
    MEASURE_DEFINITIONS,
    MEASURES,
    RUN,
    RUN_ROW,
    TRADES,
    Client,
    _positions,
)

LEGACY_WORDS = "not recorded for this run: runs of its era recorded trades only, not positions"


def _legacy(params: dict) -> dict:
    """A run of the trades-only era: its measures name no position figure; keel-api says why."""
    block = copy.deepcopy(TRADES)
    block["run_positions"] = None
    block["run_not_recorded"] = {"positions": LEGACY_WORDS, "position_win_rate": LEGACY_WORDS}
    if params.get("measures") == "true":
        measures = copy.deepcopy(MEASURES)
        for key in ("positions", "position_win_rate", "open_at_end"):
            measures["run"].pop(key)
        block["measures"] = measures
    return block


def _current(params: dict) -> dict:
    block = copy.deepcopy(TRADES)
    block["run_not_recorded"] = {}
    if params.get("measures") == "true":
        block["measures"] = copy.deepcopy(MEASURES)
    return block


def test_the_measures_ask_carries_why_a_figure_is_absent() -> None:
    client = Client({f"GET /v1/backtests/{RUN}/trades": _legacy, **MEASURE_DEFINITIONS, **RUN_ROW})
    env = _positions({}, client)
    assert env["measures"]["not_recorded"] == {
        "positions": LEGACY_WORDS,
        "position_win_rate": LEGACY_WORDS,
    }, env["measures"]
    assert "positions" not in env["measures"]["run"]


def test_the_counts_line_says_the_unrecorded_figures_in_keel_apis_words() -> None:
    client = Client({f"GET /v1/backtests/{RUN}/trades": _legacy, **MEASURE_DEFINITIONS, **RUN_ROW})
    line = _positions({}, client)["counts_line"]
    assert f"the run's positions and position win rate are {LEGACY_WORDS}" in line, line
    assert "the run's 340 trades (count.engine.trades)" in line, line


def test_control_a_run_that_recorded_every_figure_reads_as_before() -> None:
    client = Client({f"GET /v1/backtests/{RUN}/trades": _current, **MEASURE_DEFINITIONS, **RUN_ROW})
    env = _positions({}, client)
    assert "not_recorded" not in env["measures"]
    assert "not recorded" not in env["counts_line"], env["counts_line"]
    assert "the run's 121 positions (count.engine.positions)" in env["counts_line"]
