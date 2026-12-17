"""Round 3c, lane C: the backtest, study, compose and compare answers (plan ``specs/_work/03-round-3c-plan.md``).

Each arm drives the real handler over a recording client (lane D4's harness); no arm talks to a network. Off must
equal today: every level 1 arm has an off twin that asserts the new key is absent.
"""

from __future__ import annotations

import json
from typing import Any

from keel.errors import NotFoundError
from keel.tools.outcomes import _toolsets
from keel.tools.outcomes import backtest_compare as compare_tool
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._channels import partition

from tests.test_d4_backtest_level1 import (
    OFF,
    ON,
    RUN,
    TOTALS,
    Client,
    _summarize,
    _summary_client,
    _tolerant,
)


# ── 3C-25: a unit beside each return field ───────────────────────────────────────────────────────────────────


def test_3c25_a_summary_with_both_return_blocks_names_each_unit():
    client = _tolerant(_summary_client())
    env = _summarize({"series": "totals"}, client)
    units = env["units"]
    # Both spellings of one return, side by side in one answer: the stored percent and the totals' fraction.
    assert env["summary_metrics"]["total_return"] == 12.0
    assert units["summary_metrics.total_return"].startswith("percent")
    # L1-05 (Q-10362): the stored return is said once, in summary_metrics, so metrics_raw serves no copy to name
    assert "total_return" not in env["metrics_raw"] and "metrics_raw.total_return" not in units
    assert units["by_source.whole.return"].startswith("fraction")
    assert units["totals.whole.return"].startswith("fraction")
    # Only fields the answer serves are named (no slice, no period table, no daily series was asked for).
    assert not [path for path in units if path.startswith(("slice.", "periods.", "series."))]
    # No value changes; the by-source line prints the fraction as the percent a person reads.
    assert env["by_source"]["whole"] == TOTALS["whole"]
    assert "(+7.91% of the equity at the stretch's start)" in env["by_source"]["line"]


def test_3c25_a_daily_series_and_a_period_table_get_their_units():
    client = _tolerant(
        _summary_client(
            **{
                f"GET /v1/backtests/{RUN}/periods": {
                    "periods": {
                        "grain": "monthly",
                        "rows": [{"period": "2025-10", "return_pct": 1.2}],
                        "run": {"return_pct": 12.0},
                    }
                }
            }
        )
    )
    env = _summarize({"series": "daily", "periods": "monthly"}, client)
    units = env["units"]
    assert units["series.days[].return"].startswith("fraction")
    assert units["periods.rows[].return_pct"].startswith("percent")
    assert units["periods.run.return_pct"].startswith("percent")


def test_3c25_off_a_summary_carries_no_units_and_today_s_line():
    client = _tolerant(_summary_client())
    env = _summarize({}, client, OFF)
    assert "units" not in env
    assert "by_source" not in env


def test_3c25_on_states_are_both_exercised():
    # Non-vacuity: the on state the arms above use is level 1 on with the series capability listed.
    assert ON.on and "series" in ON.capabilities


# ── 3C-23: a set's answer the host does not cut ──────────────────────────────────────────────────────────────


SET_STRATEGY = "str_01eeeeeeeeeeeeeeeeeeeeeeee"
SET_IDS = [f"btr_01{str(i) * 24}" for i in range(1, 9)]

#: One run's stored metrics in the shape a staging run carried (W40-sonnet-h2 answer 38), its store block left out.
SET_METRICS = {
    "flips": 1815,
    "funding": {
        "funding_boost_pct": -2.07,
        "cumulative_funding": 145.79,
        "funding_return_pct": -1.46,
        "price_only_return_pct": 51.24,
    },
    "realism": {
        "n_orders": 9296,
        "init_cash": 10000,
        "truncated": False,
        "capital_basis": "scale_invariant_order_log",
        "avg_order_notional": 327.48,
        "n_below_live_minimum": 405,
        "live_minimum_notional": 10,
        "min_capital_for_share": {"0_pct": 3094339.15, "5_pct": 8228.45, "25_pct": 884.3},
        "share_below_live_minimum": 0.0436,
    },
    "resizes": 4998,
    "exposure": {
        "n_bars": 548,
        "bars_held": 543,
        "gross_max": 0.9967,
        "gross_mean": 0.8901,
        "bars_net_long": 328,
        "bars_net_short": 215,
        "last_position_at": "2026-12-01T00:00:00+00:00",
        "first_position_at": "2025-06-07T00:00:00+00:00",
    },
    "pnl_long": 3983.06,
    "turnover": 304.43,
    "warnings": [
        {
            "code": "BASKET_PARTIAL",
            "rerun": {"end_date": "2026-12-02", "start_date": "2026-09-01"},
            "members": 20,
            "message": "15 of 20 markets were tradable at the start; all 20 from Sep 1, 2026, the last 17% of this "
            "run. To test every market, run from Sep 1, 2026.",
            "full_from": "2026-09-01T00:00:00+00:00",
            "full_share": 0.1679,
            "max_tradable": 20,
            "tradable_at_start": 15,
        }
    ],
    "win_rate": 46.97,
    "end_value": 14917.19,
    "pnl_short": 1079.91,
    "positions": 2159,
    "expectancy": 1.04,
    "price_only": {"max_drawdown": 16.82, "sharpe_ratio": 1.18, "total_return": 51.24},
    "chart_start": "2025-06-02T00:00:00+00:00",
    "omega_ratio": 1.18,
    "open_trades": 20,
    "trade_model": "reducing_order",
    "warmup_bars": 5,
    "calmar_ratio": 1.74,
    "max_drawdown": 17.5,
    "return_basis": "initial_cash",
    "sharpe_ratio": 1.15,
    "total_orders": 9296,
    "total_return": 49.17,
    "total_trades": 4152,
    "capital_guide": {
        "basis": "backtest",
        "steps": {"closest": 0.05, "minimum": 0.2, "suggested": 0.1},
        "capped": False,
        "n_held": 20,
        "version": 1,
        "skip_curve": [
            [20, 1],
            [50, 1],
            [100, 0.87],
            [200, 0.47],
            [500, 0.12],
            [1000, 0.03],
            [5000, 0.0017],
        ],
        "closest_usd": 4000,
        "minimum_usd": 1000,
        "suggested_usd": 2000,
        "universe_size": 20,
        "typical_weight": 0.0511,
    },
    "closed_trades": 4132,
    "effective_end": "2026-12-01T00:00:00+00:00",
    "profit_factor": 1.09,
    "sortino_ratio": 1.78,
    "window_policy": "consumed_eras",
    "positions_long": 1088,
    "result_outcome": "ordinary",
    "effective_start": "2025-06-02T00:00:00+00:00",
    "positions_short": 1071,
    "total_fees_paid": 1369.92,
    "funding_included": True,
    "position_win_rate": 40.21,
    "fees_pct_of_initial": 13.7,
    "sharpe_ratio_active": 1.15,
    "avg_holding_duration": "4 days 09:17:25",
    "max_drawdown_duration": "181 days 00:00:00",
    "fees_pct_of_net_profit": 27.86,
    "fees_pct_of_gross_profit": 21.79,
}

SET_TOTALS = {
    "source": "split",
    "stretch": {"start": "2025-06-01", "end": "2026-11-30", "days": 548},
    "whole": {"pnl": 4917.19, "return": 0.4917},
    "by_source": {"price": 7802.81, "funding": 145.79, "fees": 1369.92, "slippage": 1369.92},
    "remainder": 3.4e-11,
    "remainder_is": "what price, funding, fees and slippage do not explain: float noise on an ordinary run; real "
    "on the day of a wipeout, on a venue settlement, and where funding was not split by coin",
    "not_kept": [],
}


def _set_verdict(other: str, baseline: str) -> dict:
    """A verdict in the shape the service served it (W40-sonnet-h2 answer 38), with this test's ids."""
    return {
        "version": 1,
        "baseline": baseline,
        "other": other,
        "reference": f"cmp(base={baseline},{other})",
        "row": 11,
        "verdict": "comparable",
        "answer": "Comparable after lining up on the days both traded.",
        "under_test": None,
        "grade": "same",
        "differences": [
            {
                "group": "coverage",
                "field": "traded_from",
                "baseline": "2025-06-06",
                "other": "2025-06-21",
                "blocks": False,
                "why": "lined_up",
            }
        ],
        "not_recorded": {"baseline": [], "other": []},
        "output": {"same": False, "why": "different"},
        "days": {
            "baseline": {
                "covered": 548,
                "traded": 543,
                "first": "2025-06-01",
                "last": "2026-11-30",
            },
            "other": {"covered": 548, "traded": 528, "first": "2025-06-01", "last": "2026-11-30"},
            "shared": {"covered": 548, "traded": 528, "first": "2025-06-21", "last": "2026-11-30"},
            "same": False,
        },
        "floor": {
            "days": 2,
            "source": "default",
            "measure": None,
            "measure_floor": None,
            "met": True,
        },
        "fix": {
            "kind": "none",
            "words": "No run is needed: line the two up.",
            "calls": [],
            "exists": None,
            "adds_try": None,
        },
    }


def _set_curve(params: dict) -> dict:
    """``GET /curve``: as keel-api downsamples, ``points`` buckets and ``points + 1`` samples."""
    n = int(params["points"]) + 1
    return {
        "points": [
            {
                "t": f"2025-{1 + (i * 17) // n:02d}-{1 + i % 28:02d}T00:00:00+00:00",
                "equity": round(10000 + i * 91.37, 2),
                "drawdown_pct": round(-((i * 7) % 13) * 0.37, 2),
            }
            for i in range(n)
        ],
        "start": "2025-06-02T00:00:00+00:00",
        "end": "2026-12-01T00:00:00+00:00",
        "source_points": 548,
    }


def _set_client() -> Client:
    def compare(params):
        refs, baseline = params["ref"], params["baseline"]
        return {
            "version": 1,
            "baseline": baseline,
            "reference": f"cmp(base={baseline},…)",
            "things": [
                {"ref": r, "configs": [f"{SET_STRATEGY}@{i + 1}"]} for i, r in enumerate(refs)
            ],
            "verdicts": [_set_verdict(r, baseline) for r in refs if r != baseline],
        }

    answers: dict = {
        "GET /v1/compare": compare,
        "POST /v1/find": {
            "question": "tried",
            "tried": {
                "sentence": "8 configs tried, by you or your agent. Across your account: 8 configs tried.",
                "family": {"family": "fam", "backtests": 8, "configs": 8, "by": {"person": 8}},
                "account": {"configs": 8, "backtests": 24, "by": {"person": 8}},
                "elsewhere": "unknown",
                "rule": "level1",
            },
        },
    }
    for index, run_id in enumerate(SET_IDS):
        answers[f"GET /v1/backtests/{run_id}"] = {
            "id": run_id,
            "status": "COMPLETED",
            "strategy_id": SET_STRATEGY,
            "strategy_name": "Grid: ROC momentum",
            "sequence_number": index + 1,
            "commit_id": f"cmt_{index}",
            "start_date": "2025-06-01",
            "end_date": "2026-12-01",
            "metrics": {**SET_METRICS, "sharpe_ratio": 1.15 - index * 0.07},
        }
        answers[f"GET /v1/backtests/{run_id}/curve"] = _set_curve
        answers[f"GET /v1/backtests/{run_id}/totals"] = SET_TOTALS
    client = Client(answers)
    original = client._answer

    def answer(method, path, payload):
        if f"{method} {path}" not in client.answers:
            client.calls.append((method, path, payload))
            return {}
        return original(method, path, payload)

    client._answer = answer
    return client


def _set_compare(state, ids=None) -> tuple[dict, Client]:
    client = _set_client()
    with _toolsets.level1_context(state):
        env = compare_tool.BACKTEST_COMPARE.handler(
            {"backtest_ids": list(ids or SET_IDS)}, ToolContext(api_client=client)
        ).to_envelope()
    return env, client


def _model_visible(env: dict) -> int:
    structured, _card = partition(env, "comparison", move_card=False)
    return len(json.dumps(structured, ensure_ascii=False))


def test_3c23_an_eight_run_compare_with_level1_on_is_under_the_pin():
    env, _ = _set_compare(ON)
    size = _model_visible(env)
    assert size < compare_tool.COMPACT_SET_PIN, size
    # It is still the answer: the table, each verdict, the warnings, and where the rest is.
    assert env["summary_text"] and env["view"]["markdown"]
    assert len(env["comparable"]["lines"]) == 7 and len(env["comparable"]["verdicts"]) == 7
    assert env["comparable"]["verdicts"][0]["verdict"] == "comparable"
    assert "comparability_warnings" in env
    assert "metrics_raw_by_run" not in env
    assert (
        "keel_backtest_summarize" in env["left_out"]["line"]
        or "backtest summarize" in env["left_out"]["line"]
    )
    assert set(env["left_out"]["fields"]) >= {"metrics_raw_by_run", "view.runs"}
    # The card still draws every run: its label, link, numbers by the served rows and its curve.
    rows = {r["key"] for r in env["view"]["rows"]}
    for run in env["view"]["runs"]:
        assert set(run) <= set(compare_tool.CARD_RUN_KEYS)
        assert run["curve"]["points"] and set(run["metrics"]) <= rows
    # Every run's line in words is kept.
    assert [r["backtest_id"] for r in env["by_source_by_run"]] == SET_IDS
    assert all(r["line"].startswith("Over 548 days") for r in env["by_source_by_run"])


def test_3c23_off_the_eight_run_compare_is_today_s():
    env, client = _set_compare(OFF)
    assert "left_out" not in env
    assert len(env["metrics_raw_by_run"]) == 8
    assert "realism" in env["view"]["runs"][0] and "window" in env["view"]["runs"][0]
    asked = {p["points"] for m, path, p in client.calls if path.endswith("/curve")}
    assert asked == {compare_tool.compare_curve_points(8)}
    # Non-vacuity of the pin: off, the same eight runs are far past it.
    assert _model_visible(env) > 2 * compare_tool.COMPACT_SET_PIN


def test_3c23_two_runs_with_level1_on_keep_today_s_keys():
    env, _ = _set_compare(ON, SET_IDS[:2])
    assert "left_out" not in env and "metrics_raw_a" in env
    assert "realism" in env["view"]["runs"][0]


# ── 3C-24: the measured comparison, one call away ────────────────────────────────────────────────────────────


def _me(included: list[str], more: list[dict] | None = None) -> dict:
    return {
        "plan_status": {
            "research": {"templates_included": included, "templates_more": more or []},
        },
        "research": {},
    }


def _two_versions(state, me: Any) -> dict:
    client = _set_client()
    if me is not None:
        client.answers["GET /v1/me"] = me
    with _toolsets.level1_context(state):
        return compare_tool.BACKTEST_COMPARE.handler(
            {"backtest_ids": SET_IDS[:2]}, ToolContext(api_client=client)
        ).to_envelope()


def test_3c24_two_versions_name_the_compare_study_as_the_next_call():
    env = _two_versions(ON, _me(["check", "compare"]))
    call = env["next_call"]
    assert call["tool"] == "keel_research_plan"
    assert call["args"] == {
        "template": "compare",
        "subjects": [f'Strategy("{SET_STRATEGY}@1")', f'Strategy("{SET_STRATEGY}@2")'],
    }
    assert "too small to matter" in env["study_compare"]["line"]
    assert env["study_compare"]["included"] is True


def test_3c24_on_a_plan_without_it_the_line_says_so_and_names_no_plan():
    """Q-9811 (mcp-conversion D-15, "Not on a ready answer"): a compare answer is no limit, so the line says this plan
    does not include the study and names no other plan, though ``/v1/me`` serves them."""
    more = [{"template": "compare", "higher_plans": [{"id": "quant", "name": "Quant"}]}]
    env = _two_versions(ON, _me(["check"], more))
    block = env["study_compare"]
    assert block["included"] is False and "more_plans" not in block
    assert block["line"].endswith("this plan does not include it.") and "Quant" not in block["line"]
    assert "next_call" not in env


def test_3c24_a_failed_plan_read_keeps_the_call_and_says_nothing_of_the_plan():
    env = _two_versions(ON, NotFoundError("Not Found"))
    assert env["next_call"]["tool"] == "keel_research_plan"
    assert "included" not in env["study_compare"]


def test_3c24_off_there_is_no_pointer_and_no_plan_read():
    client = _set_client()
    with _toolsets.level1_context(OFF):
        env = compare_tool.BACKTEST_COMPARE.handler(
            {"backtest_ids": SET_IDS[:2]}, ToolContext(api_client=client)
        ).to_envelope()
    assert "study_compare" not in env and "next_call" not in env
    assert "GET /v1/me" not in client.paths()


def test_3c24_runs_of_one_version_get_no_pointer():
    client = _set_client()
    for run_id in SET_IDS[:2]:
        client.answers[f"GET /v1/backtests/{run_id}"] = {
            **client.answers[f"GET /v1/backtests/{run_id}"],
            "sequence_number": 4,
        }
    with _toolsets.level1_context(ON):
        env = compare_tool.BACKTEST_COMPARE.handler(
            {"backtest_ids": SET_IDS[:2]}, ToolContext(api_client=client)
        ).to_envelope()
    assert "study_compare" not in env


# ── 3C-22: a spec diff never says "identical" for two sources that differ ──────────────────────────────────

VAR_SOURCE = """Globals(target_timeframe="4h")
Universe(mode="top_volume", top_n=15, market="perp")
Execution(rebalance="every_bar")
trend_filter = Pipeline([
    {
        "fast": [EWMA(window=50)],
        "slow": [EWMA(window=200)],
    },
    Crossover(fast_key="fast", slow_key="slow"),
])
Pipeline([
    PriceDataLoader(timeframe="15min"),
    TargetTimeframeResampler(),
    {
        "const": [ConstantForecast(value=1.0)],
        "gate": [trend_filter, AboveThresholdFilter(threshold=0.0)],
    },
    ApplyMask(score_signal="const", filter_signal="gate"),
    EqualWeightSizer(target_leverage=1.0, max_weight=0.2),
], name="s")
"""
#: The one change is a step parameter inside the variable: the step diff reads the variable by its name only.
VAR_EDITED = VAR_SOURCE.replace("EWMA(window=50)", "EWMA(window=20)")
#: A comment and a blank line: no difference.
VAR_COMMENTED = VAR_SOURCE.replace(
    "trend_filter = Pipeline([", "# the filter\n\ntrend_filter = Pipeline(["
)


def _source_compare(source_b: str, state=OFF) -> dict:
    client = _set_client()
    for index, run_id in enumerate(SET_IDS[:2]):
        client.answers[f"GET /v1/strategies/{SET_STRATEGY}/versions/cmt_{index}/source"] = {
            "source": VAR_SOURCE if index == 0 else source_b
        }
    with _toolsets.level1_context(state):
        return compare_tool.BACKTEST_COMPARE.handler(
            {"backtest_ids": SET_IDS[:2]}, ToolContext(api_client=client)
        ).to_envelope()


def test_3c22_a_change_inside_a_variable_is_not_read_as_identical():
    assert VAR_EDITED != VAR_SOURCE
    for state in (OFF, ON):
        env = _source_compare(VAR_EDITED, state)
        pipeline = env["spec_diffs"][1]["pipeline"]
        assert (
            pipeline["summary"] != "identical"
            and "outside the pipeline's own steps" in pipeline["summary"]
        )
        assert env["spec_diff"]["pipeline"]["summary"] == pipeline["summary"]
        assert env["spec_diffs"][1]["diff_call"] == {
            "tool": "keel_strategy_diff",
            "args": {"ref_a": f"{SET_STRATEGY}@1", "ref_b": f"{SET_STRATEGY}@2"},
        }
        diff = env["view"]["runs"][1]["diff"]
        assert diff != "identical" and "outside the steps" in diff


def test_3c22_a_comment_is_still_identical():
    env = _source_compare(VAR_COMMENTED)
    assert env["spec_diffs"][1]["pipeline"]["summary"] == "identical"
    assert "diff_call" not in env["spec_diffs"][1]
    assert env["view"]["runs"][1]["diff"] == "identical"


# ── 3C-28: the two readiness counts say what each counts ─────────────────────────────────────────────────────

#: A projection in the shape W16-opus answer 16 carried (three evidence blockers, five before-live items, none done).
PROJECTION = {
    "strategy_id": SET_STRATEGY,
    "overall_status": "not_started",
    "next_recommended_action": {"kind": "write_strategy_brief", "reason": "Understand the idea."},
    "missing_evidence": ["strategy_brief", "baseline_evidence", "failure_modes"],
    "live_readiness_blockers": [
        "before_live:reviewed_risk_flags",
        "before_live:survives_costs",
        "before_live:holds_across_period",
    ],
    "journey_projection": {
        "before_live": {
            "items": [
                {"key": key, "done": False}
                for key in (
                    "reviewed_risk_flags",
                    "survives_costs",
                    "holds_across_period",
                    "controls_set",
                    "account_connected",
                )
            ],
            "progress": "0 of 5",
            "gate_met": False,
        }
    },
}


def _readiness(state) -> dict:
    from keel.tools.outcomes import ownership_status

    client = _tolerant(Client({"GET /v1/strategy-work": PROJECTION}))
    with _toolsets.level1_context(state):
        return ownership_status.OWNERSHIP_STATUS.handler(
            {"strategy_id": SET_STRATEGY}, ToolContext(api_client=client)
        ).to_envelope()


def test_3c28_an_answer_with_both_counts_says_what_each_counts():
    env = _readiness(ON)
    assert len(env["live_readiness_blockers"]) == 3
    assert env["projection"]["journey_projection"]["before_live"]["progress"] == "0 of 5"
    line = env["readiness_line"]
    assert line.startswith("0 of 5 before-live items are done.")
    assert "names 3 of the 5: the evidence items not yet done" in line
    assert "the other 2 not done are controls_set, account_connected" in line


def test_3c28_off_the_answer_is_today_s():
    env = _readiness(OFF)
    assert "readiness_line" not in env
    assert len(env["live_readiness_blockers"]) == 3


# ── 3C-27: a readiness read that fails says so ────────────────────────────────────────────────────────────────


def _run_with_projection(projection_answer: Any, state=OFF) -> dict:
    from keel.tools.outcomes import backtest_run as run_tool

    client = _tolerant(
        Client(
            {
                "POST /v1/backtests": {
                    "id": RUN,
                    "status": "queued",
                    "strategy_id": SET_STRATEGY,
                    "sequence_number": 3,
                },
                "GET /v1/strategy-work": projection_answer,
            }
        )
    )
    with _toolsets.level1_context(state):
        return run_tool.BACKTEST_RUN.handler(
            {"strategy_id": SET_STRATEGY, "version": 3, "wait": False},
            ToolContext(api_client=client),
        ).to_envelope()


def test_3c27_a_failed_readiness_read_is_said_and_no_readiness_field_is_empty():
    from keel.errors import KeelError as _KeelError

    for state in (OFF, ON):
        env = _run_with_projection(_KeelError("Internal error", error_code="internal_error"), state)
        assert env["projection_available"] is False
        assert env["unavailable_code"] == "projection_read_failed"
        reason = env["unavailable_reason"]
        assert reason.startswith(
            "The readiness read failed, so next_recommended_action, missing_evidence"
        )
        # L1-30: the run here was answered queued (wait=False), so the reason never says it is complete.
        assert "The run itself is not affected." in reason and "readiness" in reason
        for key in ("next_recommended_action", "missing_evidence", "live_readiness_blockers"):
            assert key not in env


def test_3c27_a_served_projection_is_today_s_fields():
    env = _run_with_projection(PROJECTION)
    assert env["missing_evidence"] == PROJECTION["missing_evidence"]
    assert len(env["live_readiness_blockers"]) == 3
    assert "projection_available" not in env and "unavailable_reason" not in env


# ── 3C-8 (the printed line): a run that repeats a stored result says so ──────────────────────────────────────


def _repeat_run(submitted: dict, state) -> dict:
    from keel.tools.outcomes import backtest_run as run_tool

    client = _tolerant(
        Client({"POST /v1/backtests": submitted, "GET /v1/strategy-work": PROJECTION})
    )
    with _toolsets.level1_context(state):
        return run_tool.BACKTEST_RUN.handler(
            {"strategy_id": SET_STRATEGY, "version": 3, "wait": False},
            ToolContext(api_client=client),
        ).to_envelope()


REPEATED = {
    "id": RUN,
    "status": "queued",
    "strategy_id": SET_STRATEGY,
    "sequence_number": 3,
    "repeat_of": {"ref": SET_IDS[0], "at": "2026-12-14T10:00:00+00:00"},
}


def test_3c8_a_repeat_of_a_stored_result_prints_the_line():
    env = _repeat_run(REPEATED, ON)
    assert (
        env["repeat_of"]["ref"] == SET_IDS[0]
        and env["repeat_of"]["at"] == REPEATED["repeat_of"]["at"]
    )
    assert env["repeat_of"]["line"] == (
        f"This version already has a result on these conditions ({SET_IDS[0]}). This run spent one backtest "
        "and repeats it."
    )


def test_3c8_no_repeat_and_off_print_nothing():
    plain = {k: v for k, v in REPEATED.items() if k != "repeat_of"}
    assert "repeat_of" not in _repeat_run(plain, ON)
    assert "repeat_of" not in _repeat_run(REPEATED, OFF)


# ── 3C-26: the signed results link only when asked ───────────────────────────────────────────────────────────

SIGNED = {
    "presigned_url": "https://bucket.example/results.json?X-Amz-Signature=abc",
    "expires_in": 3600,
}


def _summary_with_link(args: dict, state) -> tuple[dict, Client]:
    client = _tolerant(_summary_client(**{f"GET /v1/backtests/{RUN}/results": SIGNED}))
    return _summarize(args, client, state), client


def test_3c26_a_level1_summary_has_no_link_unless_asked():
    env, client = _summary_with_link({}, ON)
    assert "results_url" not in env and "results_url_expires_in_s" not in env
    assert "results_url" in env["results_url_note"] and "valid an hour" in env["results_url_note"]
    assert not [p for p in client.paths() if p.endswith("/results")]
    env, _ = _summary_with_link({"results_url": True}, ON)
    assert env["results_url"] == SIGNED["presigned_url"] and "results_url_note" not in env


def test_3c26_off_the_link_is_today_s():
    env, _ = _summary_with_link({}, OFF)
    assert env["results_url"] == SIGNED["presigned_url"] and "results_url_note" not in env


def test_3c26_the_input_is_not_published_on_the_listed_profile():
    from keel.tools.outcomes import backtest_summarize

    assert "results_url" in backtest_summarize.INPUT_SCHEMA["properties"]
    assert "results_url" not in backtest_summarize.LISTED_INPUT_SCHEMA["properties"]


def test_3c26_a_level1_watch_of_a_finished_run_names_the_ask_instead_of_the_link():
    from keel.tools.outcomes import backtest_watch

    client = _tolerant(
        _summary_client(
            **{f"GET /v1/backtests/{RUN}/results": SIGNED, "GET /v1/strategy-work": PROJECTION}
        )
    )
    for state, has_link in ((ON, False), (OFF, True)):
        with _toolsets.level1_context(state):
            env = backtest_watch.BACKTEST_WATCH.handler(
                {"backtest_id": RUN, "timeout_s": 0}, ToolContext(api_client=client)
            ).to_envelope()
        assert ("results_url" in env) is has_link
        assert ("results_url_note" in env) is not has_link


# ── 3C-32: a view page's notes are in its text ───────────────────────────────────────────────────────────────

AGAINST_CHANCE_NOTES = [
    "Each draw scores the same signal against the returns shifted by whole days, so the spread is the skill the "
    "calendar alone would give. The real skill beat 277 of 323.",
    "Next-day return, funding included.",
]


def test_3c32_a_view_page_prints_each_served_note():
    from keel.tools.outcomes import _research_view as rv

    page = {
        "data": [{"draw": 1, "skill": 0.01}, {"draw": 2, "skill": 0.02}],
        "pagination": {"cursor": None, "has_more": False},
        "facts": {"rows_total": 2, "notes": AGAINST_CHANCE_NOTES},
    }
    text = rv.data_text(
        page, title="Against chance", version=1, call_args={"study_id": "stu_a", "view": 5}
    )
    for note in AGAINST_CHANCE_NOTES:
        assert text.count(note) == 1, text
    # Control: a page with no notes prints none of them.
    bare = rv.data_text(
        {**page, "facts": {"rows_total": 2}},
        title="Against chance",
        version=1,
        call_args={"study_id": "stu_a"},
    )
    assert "277 of 323" not in bare


# ── 3C-33: each read says the window it applied ──────────────────────────────────────────────────────────────


def test_3c33_a_windowed_positions_read_says_not_including_its_end():
    from tests.test_d4_backtest_level1 import MEASURE_DEFINITIONS, _positions, _trades

    for state in (OFF, ON):
        client = Client({f"GET /v1/backtests/{RUN}/trades": _trades, **MEASURE_DEFINITIONS})
        env = _positions({"start": "2026-01-01", "end": "2026-02-01"}, client, state)
        assert env["window_line"] == (
            "Positions entered from 2026-01-01 up to 2026-02-01, not including 2026-02-01 "
            "(the last day included is 2026-01-31)."
        )
    client = Client({f"GET /v1/backtests/{RUN}/trades": _trades})
    assert "window_line" not in _positions({}, client, OFF)


def test_3c33_a_summarize_slice_says_both_ends_are_included():
    client = _tolerant(
        _summary_client(**{f"GET /v1/backtests/{RUN}/slice": {"slice": {"return_pct": 1.0}}})
    )
    env = _summarize({"start": "2026-01-01", "end": "2026-01-31"}, client, OFF)
    assert (
        env["window_line"]
        == "The slice runs from 2026-01-01 through 2026-01-31, both days included."
    )
    assert "window_line" not in _summarize({}, _tolerant(_summary_client()), OFF)


# ── 3C-30: a dry run of a ranked universe says when its list is picked ──────────────────────────────────────


def test_3c30_a_top_volume_dry_run_says_when_the_list_is_picked_and_that_it_is_held():
    from keel.tools.outcomes.strategy_compose import _universe_block

    source = (
        'Globals(target_timeframe="1d")\nUniverse(mode="top_volume", top_n=30)\n'
        "Pipeline([PriceDataLoader(), ROC(period=8), ForecastScaler(avg_abs_target=10.0)])\n"
    )
    note = _universe_block(source, as_stored=False)["note"]
    assert note.startswith("No resolved list yet: the save resolves this universe server-side")
    assert "as of the day it saves" in note and "holds that one list for its whole window" in note
    # Control: a manual basket keeps its own note.
    manual = source.replace('mode="top_volume", top_n=30', 'mode="manual", symbols=["BTC", "ETH"]')
    assert "as of the day it saves" not in _universe_block(manual, as_stored=False)["note"]
