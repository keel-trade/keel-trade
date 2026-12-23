"""The next steps a backtest answer carries (agent-surface-quality spec 01 §4 K, lane K2): each line of
``keel.tools.outcomes._backtest_steps`` appears when its condition holds and is absent when it does not.

The lines are pure functions of fields an answer already carries, so every arm here builds its inputs by hand and
talks to no network. The wiring into the tools' answers, and where the lines sit in what the model reads, is
``test_asq_k2_backtest_answers.py``.

SEEDS (2026-12-21, each reversed by reversing the edit):

* ``recent_runs``: drop ``if mine and run_id != this_id: alone = False`` ⇒
  ``test_a_strategy_with_an_earlier_run_is_not_its_first_backtest`` reds (the first-backtest line appears on a second
  run); the control ``test_the_first_backtest_names_the_check_the_later_half_and_paper`` stays green.
* ``fees_at_least_the_result``: return ``net < 0`` alone ⇒ ``test_a_loss_the_price_made_carries_no_cost_line`` reds;
  the cost-killed arm stays green.
* ``compare_line``: return None unless ``len(recent.same) >= 2`` ⇒
  ``test_runs_of_several_strategies_get_the_compare_call`` reds; the one-strategy arm stays green.
* ``costs_exceed_price``: compare against ``price`` not ``abs(price)`` ⇒
  ``test_a_summary_whose_price_move_is_the_larger_loss_carries_no_cost_line`` reds.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from keel.tools.outcomes import _backtest_steps as steps
from keel.tools.outcomes import _bootstrap, _toolsets


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES)
NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
A, B, C = (f"str_01{letter * 24}" for letter in "abc")
WINDOW = {
    "ran": {
        "start": "2026-06-01",
        "end_exclusive": "2026-12-10",
        "last_bar": "2026-12-09",
        "days": 192,
    }
}
SHORT_WINDOW = {
    "ran": {
        "start": "2026-11-01",
        "end_exclusive": "2026-12-10",
        "last_bar": "2026-12-09",
        "days": 39,
    }
}
GAINED = {"total_return": 12.0, "fees_pct_of_initial": 1.0}
#: The id of the version the run under test measured (the run detail's ``commit_id``). Review C M4: a paper start
#: names it, so every arm passes it and the arms that expect no paper start keep their meaning.
COMMIT = "cmt_01" + "d" * 24
PAPER = f'keel_paper_deploy(strategy_id="{A}", commit_id="{COMMIT}")'
CHECK = f'keel_research_plan(template="check", subjects=["Strategy(\\"{A}@1\\")"])'


@pytest.fixture(autouse=True)
def _level1_and_research():
    with _toolsets.level1_context(ON), _toolsets.research_served_context(True):
        yield


def _row(
    n: int,
    strategy: str,
    minutes_ago: int,
    *,
    start="2026-06-01",
    end="2026-12-10",
    status="COMPLETED",
):
    return {
        "id": f"btr_{n}",
        "strategy_id": strategy,
        "status": status,
        "completed_at": f"2026-12-21T{11 - minutes_ago // 60:02d}:{59 - minutes_ago % 60:02d}:00+00:00",
        "start_date": start,
        "end_date": end,
    }


def _recent(rows, *, run="btr_1", strategy=A, limit=steps.RECENT_RUNS_LIMIT):
    return steps.recent_runs(
        rows,
        backtest_id=run,
        strategy_id=strategy,
        start_date="2026-06-01",
        end_date="2026-12-10",
        limit=limit,
        now=NOW,
    )


def _next(recent, *, metrics=GAINED, tried=None, window=WINDOW, strategy=A, run="btr_1", **more):
    return steps.run_next(
        recent=recent,
        metrics=metrics,
        tried=tried,
        window=window,
        backtest_id=run,
        strategy_id=strategy,
        sequence=1,
        **{"commit_id": COMMIT, **more},
    )


# ── R1: a strategy's first backtest ──────────────────────────────────────────────────────────────────────────────


def test_the_first_backtest_names_the_check_the_later_half_and_paper():
    line = _next(_recent([_row(1, A, 1)]))
    assert line.startswith("First backtest of this strategy. ")
    # The Check in the words its `more` entry has had since round L2 (what it adds, and what planning spends).
    assert (
        f"{CHECK} adds the Sharpe discounted for the configs tried, and the result under higher costs and delay, "
        "with where costs break it even (planning spends nothing; only a run of the plan counts toward the studies "
        "allowance)" in line
    )
    # The later half of the run's own window (192 days: Jun 1 to Dec 10, split at Sep 4), on the same version.
    assert (
        f'keel_backtest_run(strategy_id="{A}", version=1, start_date="2026-09-04", end_date="2026-12-10") runs the '
        "later half of this window alone" in line
    )
    # The paper start of the version this run measured, named by its id (review C M4: the call without it starts
    # the strategy's newest version, which need not be this one).
    assert f"{PAPER} starts a paper run of that version at live prices" in line
    assert "keel_paper_deploy" not in _next(
        _recent([_row(1, A, 1)]), commit_id=None
    )  # no id, no offer
    # Three ready calls, in the journey's order.
    assert (
        line.index("keel_research_plan(")
        < line.index("keel_backtest_run(")
        < line.index("keel_paper_deploy(")
    )


def test_a_strategy_with_an_earlier_run_is_not_its_first_backtest():
    """An earlier run of the same strategy, a day old and over another window, is still an earlier run."""
    earlier = {
        **_row(2, A, 5, start="2025-01-01", end="2025-06-01"),
        "completed_at": "2026-12-20T09:00:00+00:00",
    }
    recent = _recent([_row(1, A, 1), earlier])
    assert recent.alone is False
    assert _next(recent) is None
    assert (
        _next(_recent([_row(1, A, 1)])) is not None
    )  # control: the same run alone is a first backtest


def test_a_full_listing_proves_a_first_backtest_only_by_the_tried_count():
    """With as many rows as were asked for, older runs may exist: the line needs keel-api's count of one version
    tried, and words the fact it has."""
    rows = [_row(1, A, 1)] + [_row(n, B, 70 + n) for n in range(2, 21)]
    recent = _recent(rows)
    assert recent.complete is False and recent.alone is True
    assert _next(recent, tried=None) is None
    assert _next(recent, tried={"configs": 3}) is None
    assert _next(recent, tried={"configs": 1}).startswith(
        "One version of this strategy tried so far. "
    )


def test_each_first_backtest_part_is_said_only_where_it_applies():
    recent = _recent([_row(1, A, 1)])
    # A run under 60 days has no halves: no second-window call.
    assert "keel_backtest_run(" not in _next(recent, window=SHORT_WINDOW)
    # A losing run, and a clock the account's plan does not run on paper, name no paper start.
    assert "keel_paper_deploy" not in _next(
        recent, metrics={"total_return": -4.0, "fees_pct_of_initial": 0.5}
    )
    assert "keel_paper_deploy" not in _next(
        recent, floor="Paper on Free runs daily; this backtest is 15min."
    )
    # Research not served: no Check; the other calls stay.
    with _toolsets.research_served_context(False):
        line = _next(recent)
    assert "keel_research_plan" not in line and "keel_backtest_run(" in line
    # A variation is not a saved version: no first-backtest line at all.
    assert _next(recent, varied={"set": {"step[2].period": 14}}) is None


# ── R2: the compare call, for one strategy and for several ───────────────────────────────────────────────────────


def test_runs_of_one_strategy_keep_the_line_they_always_had():
    recent = _recent([_row(3, A, 1), _row(2, A, 9), _row(1, A, 20)], run="btr_3")
    assert _next(recent, run="btr_3") == (
        '3 completed runs on this strategy in the last hour: keel_backtest_compare(backtest_ids=["btr_1", "btr_2", '
        '"btr_3"]) sets them side by side'
    )


def test_runs_of_several_strategies_get_the_compare_call():
    recent = _recent([_row(2, B, 1), _row(1, A, 9)], run="btr_2", strategy=B)
    assert _next(recent, run="btr_2", strategy=B) == (
        "2 completed runs of 2 strategies over this window in the last hour: keel_backtest_compare(backtest_ids="
        '["btr_1", "btr_2"]) sets them side by side'
    )


def test_a_run_over_another_window_or_an_hour_old_joins_no_set():
    other_window = _row(1, A, 9, start="2025-01-01", end="2025-06-01")
    old = {**_row(1, A, 9), "completed_at": "2026-12-21T10:30:00+00:00"}
    unfinished = _row(1, A, 9, status="RUNNING")
    for row in (other_window, old, unfinished):
        recent = _recent([_row(2, B, 1), row], run="btr_2", strategy=B)
        assert steps.compare_line(recent) is None, row


def test_a_set_names_its_latest_four_runs_and_says_so():
    # Five runs of two other strategies, then this strategy's one run: six runs of three strategies.
    rows = [_row(n, (B, C)[n % 2], 30 - n) for n in range(1, 6)] + [_row(6, A, 1)]
    line = steps.compare_line(_recent(rows, run="btr_6", strategy=A))
    assert line.startswith(
        "6 completed runs of 3 strategies over this window in the last hour; the latest 4: "
    )
    assert '["btr_3", "btr_4", "btr_5", "btr_6"]' in line


def test_two_runs_of_this_strategy_keep_their_own_line_beside_other_strategies_runs():
    """The proven line wins: a version of this strategy tested against its base is that comparison first."""
    rows = [_row(3, A, 1), _row(2, B, 5), _row(1, A, 9)]
    line = steps.compare_line(_recent(rows, run="btr_3", strategy=A))
    assert line.startswith("2 completed runs on this strategy in the last hour: ")
    assert '["btr_1", "btr_3"]' in line


# ── R3: several one-off strategies in a row ──────────────────────────────────────────────────────────────────────

SETTINGS = {
    "lines": [
        "universe.top_n = 20 — not settable: bound to the plan",
        "pipeline.step[2].period = 20 (ROC period)",
    ]
}


def _three_strategies():
    return _recent([_row(3, C, 1), _row(2, B, 5), _row(1, A, 9)], run="btr_3", strategy=C)


def test_three_strategies_in_the_hour_name_set_and_that_maps_are_not_on_this_plan():
    line = _next(
        _three_strategies(),
        run="btr_3",
        strategy=C,
        settings=SETTINGS,
        templates_included=["check"],
    )
    compare, said = line.split(" sets them side by side. ")
    assert compare.startswith("3 completed runs of 3 strategies")
    # The first address a run can set, from the run's own settings; the unsettable row is passed over.
    assert said.startswith(
        "One run takes a changed setting, with no new strategy or version: "
        f'keel_backtest_run(strategy_id="{C}", set={{"pipeline.step[2].period": <value>}}); '
        "this version's addresses are in `settings`"
    )
    assert said.endswith(
        "a settings map runs a range of values as one study and is not part of this account's plan."
    )
    # ASQ-14 on a ready answer: the fact, no plan named, nothing sold.
    for word in ("Trader", "Quant", "Pro", "upgrade", "Upgrade"):
        assert word not in said


def test_a_plan_with_maps_gets_the_map_plan_call():
    line = _next(
        _three_strategies(),
        run="btr_3",
        strategy=C,
        settings=SETTINGS,
        templates_included=["check", "map"],
    )
    assert (
        f'a settings map runs a range of values as one study: keel_research_plan(template="map", subjects='
        f'["Strategy(\\"{C}@1\\")"]) (planning spends nothing).' in line
    )
    assert "not part of this account's plan" not in line


def test_two_strategies_a_variation_or_no_set_carry_no_set_sentence():
    two = _recent([_row(2, B, 1), _row(1, A, 9)], run="btr_2", strategy=B)
    assert "set=" not in _next(
        two, run="btr_2", strategy=B, settings=SETTINGS, templates_included=["check"]
    )
    varied = _next(
        _three_strategies(), run="btr_3", strategy=C, settings=SETTINGS, varied={"set": {"x": 1}}
    )
    assert "set=" not in varied and varied.startswith("3 completed runs")
    # A service that does not serve `set` (no `variations` capability) is not told a run takes it.
    without = _toolsets.Level1State(
        on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES - {"variations"}
    )
    with _toolsets.level1_context(without):
        assert "set=" not in _next(_three_strategies(), run="btr_3", strategy=C, settings=SETTINGS)
    # The plan's templates unknown (the settings read served no scope): `set` is said, the map is not.
    unknown = _next(_three_strategies(), run="btr_3", strategy=C, settings=SETTINGS)
    assert "set=" in unknown and "settings map" not in unknown


# ── R4: fees at least the result, on the run ─────────────────────────────────────────────────────────────────────

#: Report I §2.4's run: a 15-minute rule, return −97.9%, fees $4,927 on $10,000.
COST_KILLED = {
    "total_return": -97.88,
    "fees_pct_of_initial": 49.27,
    "total_fees_paid": 4927.23,
    "turnover": 1094.9,
    "avg_holding_duration": "0 days 01:00:00",
}


def test_a_run_fees_destroyed_says_so_in_dollars_with_the_read_that_splits_them():
    line = _next(_recent([_row(1, A, 1)]), metrics=COST_KILLED)
    assert line == (
        "Fees paid $4,927.23, 49.27% of starting capital, are at least as large as the result before them: the "
        "return after fees, slippage and carry is −97.88%. Turnover 1,094.9× capital, average holding time 1.0 "
        "hours. The dollar split by price, carry, fees and slippage: "
        'keel_backtest_summarize(backtest_id="btr_1").'
    )
    # A cost-killed first backtest is offered no paper start and no Check: the dollar line is its next step.
    assert "keel_paper_deploy" not in line and "keel_research_plan" not in line


def test_a_loss_the_price_made_carries_no_cost_line():
    """−20% with fees of 1% of capital: the fees are a small part of the loss, and the line would be noise."""
    priced = {"total_return": -20.0, "fees_pct_of_initial": 1.0, "total_fees_paid": 100.0}
    assert steps.run_cost_line(priced, "btr_1") is None
    assert steps.run_cost_line(GAINED, "btr_1") is None
    assert (
        steps.run_cost_line({"total_return": -5.0}, "btr_1") is None
    )  # no fee figure stored: nothing is said
    assert steps.run_cost_line(COST_KILLED, "btr_1") is not None  # control


def test_a_cost_killed_run_in_a_set_keeps_its_compare_call():
    recent = _recent([_row(2, A, 1), _row(1, A, 9)], run="btr_2")
    line = _next(recent, run="btr_2", metrics=COST_KILLED)
    assert line.startswith("Fees paid $4,927.23")
    assert line.endswith(
        'keel_backtest_compare(backtest_ids=["btr_1", "btr_2"]) sets them side by side.'
    )


# ── R5: costs larger than the price move, on the summary ─────────────────────────────────────────────────────────


def _summary(**parts):
    return {
        "strategy_id": A,
        "sequence_number": 1,
        "summary_metrics": COST_KILLED,
        "activity": {"orders_a_day": 380.2},
        "by_source": {
            "stretch": {"days": 90},
            "by_source": {
                "price": 68.68,
                "funding": 2.02,
                "fees": 4927.23,
                "slippage": 4927.23,
                **parts,
            },
        },
    }


def test_a_summary_whose_costs_exceed_the_price_move_carries_the_dollar_line_and_the_check():
    assert steps.summary_next(_summary()) == (
        "Costs are larger than the price move: price +$68.68 against fees $4,927.23 and slippage $4,927.23 over 90 "
        "days. Turnover 1,094.9× capital, average holding time 1.0 hours, 380.2 orders a day; each fill pays fees "
        f"and slippage, on entry and on exit. {CHECK} plans the Check, which runs it at 0 to 6 times these costs "
        "and names the multiple at which the return is gone (planning spends nothing)."
    )


def test_a_summary_whose_price_move_is_the_larger_loss_carries_no_cost_line():
    assert (
        steps.summary_next(_summary(price=-20000.0)) is None
    )  # the price lost more than the costs took
    assert (
        steps.summary_next(_summary(price=20000.0)) is None
    )  # the price made more than the costs took
    assert (
        steps.summary_next(_summary(price=None)) is None
    )  # a split that kept no price says nothing
    assert steps.summary_next(_summary(slippage=None)) is None
    assert steps.summary_next(_summary(price=-68.68)).startswith(
        "Costs are larger than the price move: price −$68.68 against"
    )


# ── R6: a result that meets the bar ──────────────────────────────────────────────────────────────────────────────

GOOD = {"sharpe": 1.81, "range_days": 192, "max_drawdown": 16.1, "total_return": 47.8}


def test_a_run_that_meets_the_bar_names_the_paper_start_when_it_is_not_a_first_backtest():
    earlier = {**_row(2, A, 5), "completed_at": "2026-12-20T09:00:00+00:00"}
    recent = _recent([_row(1, A, 1), earlier])
    line = _next(recent, good_result=GOOD)
    assert line == (
        f"This run meets the thresholds in `good_result`. {PAPER} starts a paper run of that version at live "
        f"prices, with simulated fills. {steps.PRICE_FIRST_WORDS}"
    )
    assert (
        _next(recent, good_result=GOOD, commit_id=None) is None
    )  # a version that cannot be named: no offer
    assert _next(recent, good_result=None) is None  # no marker, no line
    assert (
        _next(recent, good_result=GOOD, floor="Paper on Free runs daily; this backtest is 15min.")
        is None
    )
    assert _next(recent, good_result=GOOD, varied={"set": {"x": 1}}) is None


def test_a_summary_names_the_paper_start_only_on_the_clock_every_plan_runs():
    def summary(clock):
        return {
            "strategy_id": A,
            "sequence_number": 1,
            "commit_id": COMMIT,
            "good_result": GOOD,
            "view": {"config": {"clock": clock}},
        }

    assert steps.summary_next(summary("1d")).startswith(
        f"This run meets the thresholds in `good_result`. {PAPER} starts"
    )
    assert steps.summary_next(summary("15min")) is None
    assert steps.summary_next({**summary("1d"), "good_result": None}) is None


# ── Said once, and first ─────────────────────────────────────────────────────────────────────────────────────────


def test_a_step_next_says_leaves_more_and_the_rest_stay():
    more = [
        {"tool": "keel_backtest_positions", "args": {"backtest_id": "btr_1"}, "adds": "by coin"},
        {
            "tool": "keel_research_plan",
            "args": {"template": "check", "subjects": [f'Strategy("{A}@1")']},
            "adds": "the Sharpe discounted",
        },
    ]
    said = steps.summary_next(_summary())
    assert [m["tool"] for m in steps.without_said(more, said)] == ["keel_backtest_positions"]
    assert steps.without_said(more, None) == more
    assert (
        steps.without_said(more, "3 completed runs on this strategy") == more
    )  # control: nothing said, nothing cut


def test_lead_with_moves_keys_to_the_front_and_changes_nothing_else():
    extra = {"status": "completed", "tried": {"configs": 1}, "next": "x", "more": [1]}
    led = steps.lead_with(extra, "next", "decision_home")
    assert list(led) == ["next", "status", "tried", "more"] and led == extra
    assert steps.lead_with({"status": "completed"}, "next") == {"status": "completed"}
