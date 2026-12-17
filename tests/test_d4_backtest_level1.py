"""The backtest tools at level 1 (tool spec §3.1, T5 T6 T7 T8 T10; lane D4).

What the lane added to the outcome files it owns, each held dark by lane D1's switch:

* ``keel_backtest_run``: "on the conditions of" by group, "with its coins", "the same, to today" (lane B-5's run
  inputs on ``POST /v1/backtests``, capability ``conditions_of``), and a run of a variation (``set``, ``pick_day``,
  lane A5's ``POST /v1/backtests/variations``, capability ``variations``); each echo checked.
* ``keel_backtest_summarize``: the conditions and coverage in Keel's words, realised volatility, carry apart from
  price, the measure behind each number, what was tried, and the series riding as ``series`` (capability
  ``series``).
* ``keel_backtest_positions``: holdings as of a day, orders by coin at a capital, ``held_during``, and each count
  beside the rate of its own population (Q-9650, X14).
* ``keel_backtest_compare``: lane B-6's verdict for each run against a baseline named or first (capability
  ``comparable``), the pair lined up where the verdict says so, carry apart from price for each run, what was tried.

Off must equal today: with level 1 off every call, body and answer is today's. Every arm drives the real handler
(``OutcomeTool.handler``, lane D1's guard included) over a recording client; no arm talks to a network.

Seeded (2026-12-14, in process or by an edit reversed by reversing it):

* ``backtest_run._copies_period`` answering ``False`` reds the "on the conditions of" arm (today's default end is
  sent beside a copied period); the arm without the period and the off arm stay green.
* ``_backtest_view.level1_on_for`` answering ``True`` for every caller reds the off arms of summarize and positions
  (a new read is made, a new key served); the on arms stay green.
* ``_counts_line`` pairing the run's positions with the trades' rate reds the X14 arm; the off arm stays green.
* ``backtest_compare._baseline_first`` ignoring ``baseline`` reds the named-baseline arm only; lining up every pair
  whatever its verdict reds the not-comparable arm only; the switch read as on for every caller reds the
  comparison's off arm only.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from keel.errors import KeelError, NotFoundError, ValidationError
from keel.tools.outcomes import _toolsets
from keel.tools.outcomes import backtest_positions as positions_tool
from keel.tools.outcomes import backtest_run as run_tool
from keel.tools.outcomes import backtest_summarize as summarize_tool
from keel.tools.outcomes._base import ToolContext


ALL = frozenset(
    {
        "series",
        "measures",
        "comparable",
        "find",
        "conditions_of",
        "variations",
        "records",
        "overview",
    }
)
ON = _toolsets.Level1State(on=True, capabilities=ALL)
ON_ELSEWHERE = _toolsets.Level1State(on=True, capabilities=frozenset({"overview"}))
OFF = _toolsets.LEVEL1_OFF

RUN = "btr_01aaaaaaaaaaaaaaaaaaaaaaaa"
SOURCE = "btr_01bbbbbbbbbbbbbbbbbbbbbbbb"
STRATEGY = "str_01cccccccccccccccccccccccc"


class Client:
    """Answers by path; records every call. A path with no answer is an error the test sees."""

    def __init__(self, answers: dict[str, Any]):
        self.answers = answers
        self.calls: list[tuple[str, str, dict]] = []

    def _answer(self, method: str, path: str, payload: dict) -> Any:
        self.calls.append((method, path, payload))
        key = f"{method} {path}"
        if key not in self.answers:
            raise AssertionError(f"unexpected call {key} {payload}")
        answer = self.answers[key]
        if isinstance(answer, Exception):
            raise answer
        return copy.deepcopy(answer(payload) if callable(answer) else answer)

    def get(self, path, headers=None, **params):
        return self._answer("GET", path, params)

    def post(self, path, json=None, headers=None, **params):
        return self._answer("POST", path, json or {})

    def paths(self) -> list[str]:
        return [f"{m} {p}" for m, p, _ in self.calls]


def _ctx(client: Client) -> ToolContext:
    return ToolContext(api_client=client)


# ── keel_backtest_run ────────────────────────────────────────────────────────────────────────────────────────


SUBMITTED = {"id": RUN, "status": "queued", "strategy_id": STRATEGY, "sequence_number": 3}


def _run(args: dict, client: Client, state=ON) -> dict:
    with _toolsets.level1_context(state):
        return run_tool.BACKTEST_RUN.handler(
            {"strategy_id": STRATEGY, "version": 3, "wait": False, "skip_readiness": True, **args},
            _ctx(client),
        ).to_envelope()


def test_off_a_run_is_todays():
    client = Client({"POST /v1/backtests": SUBMITTED})
    env = _run({}, client, OFF)
    method, path, body = client.calls[0]
    assert path == "/v1/backtests"
    assert set(body) == {"strategy_id", "end_date", "version"}
    assert "applied" not in env and "applied_line" not in env and "variation" not in env


@pytest.mark.parametrize(
    "given", [{"conditions_of": SOURCE}, {"continue_of": SOURCE}, {"set": {"a": 1}}]
)
def test_off_a_run_input_is_refused_before_anything_is_sent(given):
    for state in (OFF, ON_ELSEWHERE):
        client = Client({})
        with pytest.raises(KeelError) as raised:
            _run(given, client, state)
        assert raised.value.detail["reason"] == "level1_input_unsupported"
        assert client.calls == []


def test_on_the_conditions_of_sends_the_inputs_no_default_end_and_checks_the_echo():
    applied = {
        "conditions_of": {
            "source": SOURCE,
            "groups": {
                "period": {
                    "status": "copied",
                    "start_date": "2025-01-01",
                    "end_date": "2026-01-01",
                },
                "pick_day": {"status": "same"},
                "frictions": {"status": "copied", "defaulted": []},
                "cash": {"status": "defaulted", "defaulted": ["init_cash"]},
            },
        },
        "groups": ["period", "pick_day", "frictions", "cash"],
    }
    client = Client({"POST /v1/backtests": {**SUBMITTED, "applied": applied}})
    env = _run(
        {"conditions_of": SOURCE, "groups": ["period", "pick_day", "frictions", "cash"]}, client
    )
    body = client.calls[0][2]
    assert body["conditions_of"] == SOURCE and body["groups"] == [
        "period",
        "pick_day",
        "frictions",
        "cash",
    ]
    # The period is copied, so today's default end is not sent beside it.
    assert "end_date" not in body and "start_date" not in body
    assert env["applied"] == applied
    line = env["applied_line"]
    assert line.startswith(f"On the conditions of {SOURCE}:"), line
    assert (
        "period copied (2025-01-01 to 2026-01-01)" in line
        and "cash defaulted, defaulted: init_cash" in line
    )


def test_without_the_period_today_s_default_end_is_sent():
    applied = {"conditions_of": {"source": SOURCE, "groups": {}}, "groups": ["frictions"]}
    client = Client({"POST /v1/backtests": {**SUBMITTED, "applied": applied}})
    _run({"conditions_of": SOURCE, "groups": ["frictions"]}, client)
    assert "end_date" in client.calls[0][2]


def test_an_input_the_service_did_not_echo_is_not_read_as_applied():
    client = Client({"POST /v1/backtests": SUBMITTED})  # an older keel-api: no `applied`
    with pytest.raises(KeelError) as raised:
        _run({"conditions_of": SOURCE}, client)
    assert raised.value.error_code == "unexpected_response"
    assert raised.value.detail == {"reason": "level1_not_applied", "inputs": ["conditions_of"]}


def test_the_same_to_today_never_auto_pushes_and_sends_no_end():
    applied = {
        "continue_of": {
            "source": SOURCE,
            "end_date": "2026-12-14",
            "span": {"carried": True},
            "groups": {},
        }
    }
    client = Client({"POST /v1/backtests": {**SUBMITTED, "applied": applied}})
    with _toolsets.level1_context(ON):
        env = run_tool.BACKTEST_RUN.handler(
            {"strategy_id": STRATEGY, "continue_of": SOURCE, "wait": False, "skip_readiness": True},
            _ctx(client),
        ).to_envelope()
    body = client.calls[0][2]
    assert body == {"strategy_id": STRATEGY, "continue_of": SOURCE}
    assert env["applied_line"].startswith(f"Continued {SOURCE} to 2026-12-14")


def test_a_waiting_input_names_the_groups_that_work_as_the_next_call():
    """keel-api answers a run that is a variation (a differing pick day, with its coins) 422
    ``RUN_INPUT_USE_VARIATIONS`` with ``by``, the variation call filled in (handoffs/R3-A.md §1): the refusal's
    next call is exactly ``by.input``."""
    by = {
        "tool": "keel_backtest_run",
        "input": {
            "strategy_id": "str_x",
            "commit_id": "cmt_x",
            "pick_day": "2026-11-30T00:00:00+00:00",
            "set": {},
        },
        "method": "POST",
        "path": "/v1/backtests/variations",
        "body": {"strategy_id": "str_x", "base": "cmt_x", "set": {}},
    }
    waiting = ValidationError(
        "The source's coins were picked on … Nothing was run.",
        error_code="RUN_INPUT_USE_VARIATIONS",
    )
    waiting.detail = {
        "code": "RUN_INPUT_USE_VARIATIONS",
        "variation": "pick_day",
        "groups_that_work": ["period", "frictions", "cash"],
        "by": by,
    }
    client = Client({"POST /v1/backtests": waiting})
    with pytest.raises(KeelError) as raised:
        _run({"conditions_of": SOURCE}, client)
    assert raised.value.recovery_tool == "keel_backtest_run"
    assert raised.value.recovery_tool_args == by["input"]


def test_a_variation_runs_on_its_own_route_and_its_echo_is_checked():
    variation = {
        "base": {"ref": f"{STRATEGY}@3"},
        "applied": {"step[2].period": 14},
        "settings": [{"named": "step[2].period", "address": "step[2].period", "status": "carried"}],
        "description": "Period (ROC): 8 → 14",
        "pick_day": {"asked": "2025-09-01", "applied": "2025-09-01T00:00:00+00:00"},
    }
    client = Client({"POST /v1/backtests/variations": {**SUBMITTED, "variation": variation}})
    env = _run({"set": {"step[2].period": 14}, "pick_day": "2025-09-01"}, client)
    method, path, body = client.calls[0]
    assert path == "/v1/backtests/variations"
    assert (
        body["base"] == "3"
        and body["set"] == {"step[2].period": 14}
        and body["pick_day"] == "2025-09-01"
    )
    assert "version" not in body and "end_date" in body
    assert env["variation"]["description"] == "Period (ROC): 8 → 14"
    assert env["applied_line"] == f"A variation of {STRATEGY}@3: Period (ROC): 8 → 14."


def test_a_variation_that_did_not_echo_its_pick_day_is_refused():
    variation = {"base": {"ref": "x"}, "applied": {}, "settings": [], "pick_day": None}
    client = Client({"POST /v1/backtests/variations": {**SUBMITTED, "variation": variation}})
    with pytest.raises(KeelError) as raised:
        _run({"pick_day": "2025-09-01"}, client)
    assert raised.value.detail["inputs"] == ["pick_day"]


def test_a_service_without_the_variation_route_says_so():
    client = Client({"POST /v1/backtests/variations": NotFoundError("Not Found")})
    with pytest.raises(KeelError) as raised:
        _run({"set": {"a": 1}}, client)
    assert "cannot run a variation yet" in str(raised.value)


def test_a_variation_and_with_coins_are_two_calls():
    """Round 3b item 20 (RW-23): ``set`` beside ``conditions_of`` now runs on the variation route
    (test_r3b_backtest_answers.py); ``with_coins``, itself a variation, beside ``set`` is still two calls."""
    client = Client({})
    with pytest.raises(KeelError) as raised:
        _run({"set": {"a": 1}, "conditions_of": SOURCE, "with_coins": True}, client)
    assert "two calls" in str(raised.value) and client.calls == []


# ── keel_backtest_summarize ──────────────────────────────────────────────────────────────────────────────────


DETAIL = {
    "id": RUN,
    "status": "COMPLETED",
    "strategy_id": STRATEGY,
    "strategy_name": "Momentum",
    "sequence_number": 3,
    "start_date": "2025-10-01",
    "end_date": "2026-12-02",
    "metrics": {"sharpe_ratio": 1.1, "total_return": 12.0, "max_drawdown": 9.0},
}
RECORD = {
    "job_id": RUN,
    "source": "recorded",
    "record": {
        "conditions": {
            "market": {"pick_day": "2025-09-30T00:00:00+00:00"},
            "frictions": {"fees": 0.00045, "slippage": 0.00045, "funding": "platform"},
            "capital": {"init_cash": 10000.0, "leverage": 20.0},
        },
        "coverage": {
            "days": {"count": 427, "first": "2025-10-01", "last": "2026-12-01"},
            "coins": {"in_run": ["BTC", "ETH"]},
            "traded_from": "2025-10-09T00:00:00+00:00",
            "start_moved": [{"reason": "warm_up", "bars": 8, "history": "window"}],
        },
    },
    "not_recorded": [],
    "requested": {"start": "2025-10-01", "end": None, "start_moved": None},
    "build": {"engine_identity": "e1"},
    "measures": {"sharpe_ratio": "sharpe.engine.window", "total_return": "return.engine.window"},
    "words": "Asked 2025-10-01 to 2026-12-02; traded from 2025-10-09 after 8 bars of warm-up.",
}
SERIES = {
    "job_id": RUN,
    "source": "kept",
    "first": "2025-10-01",
    "last": "2026-12-01",
    "count": 427,
    "days": [{"day": "2025-10-01", "equity": 10012.3, "return": 0.00123}],
    "warmup": {
        "days_included": True,
        "traded_from": "2025-10-09T00:00:00+00:00",
        "numbers": "counted",
    },
    "volatility": {"value": 0.41, "measure": "volatility.research.daily", "days": 427},
    "measures": {"return": "return.engine.window", "turnover": "turnover.engine.traded.day"},
    "funding_basis": "split",
}
TOTALS = {
    "job_id": RUN,
    "source": "split",
    "stretch": {"start": "2025-10-01", "end": "2026-12-01", "days": 427},
    "whole": {"pnl": 812.4, "return": 0.0791},
    "by_source": {"price": 1010.2, "funding": 61.0, "fees": 88.3, "slippage": 48.5},
    "remainder": 0.0,
    "not_kept": [],
    "restore": None,
}
TRIED = {
    "question": "tried",
    "tried": {"sentence": "27 configs tried: 3 by you or your agent.", "family": {}},
}


def _summary_client(**over: Any) -> Client:
    answers = {
        f"GET /v1/backtests/{RUN}": DETAIL,
        f"GET /v1/backtests/{RUN}/results": {},
        f"GET /v1/backtests/{RUN}/curve": {},
        f"GET /v1/backtests/{RUN}/record": RECORD,
        f"GET /v1/backtests/{RUN}/series": SERIES,
        f"GET /v1/backtests/{RUN}/totals": TOTALS,
        "POST /v1/find": TRIED,
        f"GET /v1/strategies/{STRATEGY}": {},
        f"GET /v1/strategies/{STRATEGY}/versions": {"versions": []},
    }
    answers.update(over)
    return Client(answers)


def _summarize(args: dict, client: Client, state=ON) -> dict:
    with _toolsets.level1_context(state):
        return summarize_tool.BACKTEST_SUMMARIZE.handler(
            {"backtest_id": RUN, **args}, _ctx(client)
        ).to_envelope()


_LEVEL1_KEYS = {
    "conditions",
    "volatility",
    "by_source",
    "measures",
    "tried",
    "series",
    "totals",
    "level1_not_read",
}


def _tolerant(client: Client) -> Client:
    """Any read the summary's existing advisory clauses make answers empty."""
    original = client._answer

    def answer(method, path, payload):
        if f"{method} {path}" not in client.answers:
            client.calls.append((method, path, payload))
            return {}
        return original(method, path, payload)

    client._answer = answer
    return client


def test_off_a_summary_is_todays_and_reads_nothing_new():
    client = _tolerant(_summary_client())
    env = _summarize({}, client, OFF)
    assert not (_LEVEL1_KEYS & set(env)), sorted(_LEVEL1_KEYS & set(env))
    new_reads = [
        p
        for p in client.paths()
        if p.endswith(("/record", "/series", "/totals")) or "/v1/find" in p
    ]
    assert new_reads == []


def test_on_a_summary_carries_conditions_volatility_carry_measures_and_what_was_tried():
    client = _tolerant(_summary_client())
    env = _summarize({}, client)
    conditions = env["conditions"]
    assert conditions["words"] == RECORD["words"]
    assert conditions["days"] == {"count": 427, "first": "2025-10-01", "last": "2026-12-01"}
    assert conditions["coins"] == {"count": 2, "names": ["BTC", "ETH"]}
    assert conditions["traded_from"] == "2025-10-09T00:00:00+00:00"
    assert env["volatility"]["volatility"] == SERIES["volatility"]
    assert env["volatility"]["warmup"]["traded_from"] == "2025-10-09T00:00:00+00:00"
    line = env["by_source"]["line"]
    assert "price +$1,010.20" in line and "carry paid $61.00" in line and "fees $88.30" in line, (
        line
    )
    assert env["measures"]["ids"]["sharpe_ratio"] == "sharpe.engine.window"
    assert env["measures"]["ids"]["volatility"] == "volatility.research.daily"
    assert env["tried"]["sentence"] == TRIED["tried"]["sentence"]
    find = [payload for method, path, payload in client.calls if path == "/v1/find"]
    assert find == [{"question": "tried", "ref": f"{STRATEGY}@3"}]
    assert "series" not in env and "totals" not in env and "level1_not_read" not in env


def test_a_service_without_the_measure_ids_says_they_are_not_stated():
    record = {k: v for k, v in RECORD.items() if k != "measures"}
    client = _tolerant(_summary_client(**{f"GET /v1/backtests/{RUN}/record": record}))
    env = _summarize({}, client)
    assert env["measures"]["stored_metrics"] == "not stated by this Keel service"


def test_an_addition_that_cannot_be_read_is_named_not_guessed():
    gone = NotFoundError("Not Found")
    client = _tolerant(
        _summary_client(
            **{f"GET /v1/backtests/{RUN}/record": gone, f"GET /v1/backtests/{RUN}/totals": gone}
        )
    )
    env = _summarize({}, client)
    assert env["level1_not_read"] == ["conditions", "by_source"]
    assert "conditions" not in env and "by_source" not in env


def test_the_series_rides_on_summarize_daily_and_totals():
    client = _tolerant(_summary_client())
    env = _summarize({"series": "daily", "start": "2025-10-01", "end": "2025-12-31"}, client)
    assert env["series"]["days"] == SERIES["days"]
    asked = [p for m, path, p in client.calls if path.endswith("/series")]
    assert asked == [{"start": "2025-10-01", "end": "2025-12-31"}]
    client = _tolerant(_summary_client())
    env = _summarize({"series": "totals", "start": "2025-10-01"}, client)
    assert env["totals"]["whole"] == TOTALS["whole"] and "line" in env["totals"]
    assert {"start": "2025-10-01"} in [p for m, path, p in client.calls if path.endswith("/totals")]


def test_an_asked_series_refusal_is_the_result():
    refused = ValidationError("A day outside the run.", error_code="validation_failed")
    client = _tolerant(_summary_client(**{f"GET /v1/backtests/{RUN}/series": refused}))
    with pytest.raises(ValidationError):
        _summarize({"series": "daily", "start": "2020-01-01"}, client)


def test_off_the_series_input_is_refused():
    client = _tolerant(_summary_client())
    with pytest.raises(KeelError) as raised:
        _summarize({"series": "daily"}, client, OFF)
    assert raised.value.detail["reason"] == "level1_input_unsupported"


# ── keel_backtest_positions ──────────────────────────────────────────────────────────────────────────────────


TRADES = {
    "job_id": RUN,
    "scope": None,
    "summary": {"round_trips": 118, "win_rate_pct": 20.3},
    "by_asset": [{"asset": "BTC", "round_trips": 40}],
    "listed_round_trips": 118,
    "run_positions": 121,
    "funding": None,
    "funding_included": True,
}
MEASURES = {
    "listed_round_trips": "count.read.positions",
    "summary": {"round_trips": "count.read.positions", "win_rate_pct": "win_rate.read.positions"},
    "run": {
        "trades": {"value": 340, "measure": "count.engine.trades"},
        "win_rate": {"value": 11.8, "measure": "win_rate.engine.trades"},
        "positions": {"value": 121, "measure": "count.engine.positions"},
        "position_win_rate": {"value": 20.3, "measure": "win_rate.engine.positions"},
        "open_at_end": {"value": 3, "measure": "count.engine.open_at_end"},
    },
}


#: ``GET /v1/measures``: where two win rates meet the answer reads each definition (round 3b item 34, L2-14).
MEASURE_DEFINITIONS = {"GET /v1/measures": {"measures": []}}
#: Round L2 (L2-23): a positions summary read with level 1 on and Research served reads the run's row once, for the
#: entries study's subject (``_backtest_view.entries_more``).
RUN_ROW = {f"GET /v1/backtests/{RUN}": {"id": RUN, "strategy_id": STRATEGY, "sequence_number": 2}}


def _positions(args: dict, client: Client, state=ON) -> dict:
    with _toolsets.level1_context(state):
        return positions_tool.BACKTEST_POSITIONS.handler(
            {"backtest_id": RUN, **args}, _ctx(client)
        ).to_envelope()


def _trades(params: dict) -> dict:
    block = copy.deepcopy(TRADES)
    if params.get("measures") == "true":
        block["measures"] = MEASURES
    if params.get("held_during") == "true":
        block["scope"] = {
            "start": params.get("start"),
            "end": params.get("end"),
            "window_on": "held",
        }
    return block


def test_off_positions_are_todays():
    client = Client({f"GET /v1/backtests/{RUN}/trades": _trades})
    env = _positions({}, client, OFF)
    assert client.calls[0][2] == {"limit": 25, "sort": "pnl"}
    assert not ({"measures", "counts_line", "holdings", "orders", "held_during"} & set(env))


def test_on_each_count_sits_beside_the_rate_of_its_own_population():
    """Q-9650 (X14): 121 positions and 118 listed are two populations; each is named with its rate and measure.

    SEED (2026-12-14): ``_counts_line`` pairing the run's positions with ``win_rate`` (the trades' rate) reds the
    ``20.3% of the closed ones`` assertion; the off arm stays green."""
    client = Client({f"GET /v1/backtests/{RUN}/trades": _trades, **MEASURE_DEFINITIONS, **RUN_ROW})
    env = _positions({}, client)
    assert client.calls[0][2]["measures"] == "true"
    line = env["counts_line"]
    assert "118 listed, each with a closing row (count.read.positions)" in line, line
    assert "the run's 121 positions (count.engine.positions), 3 still open at the end" in line, line
    assert "20.3% of the closed ones with a profit (win_rate.engine.positions)" in line, line
    assert "the run's 340 trades (count.engine.trades), 11.8% of the closed ones" in line, line
    assert env["measures"]["listed_positions"] == "count.read.positions"


def test_a_service_that_served_no_measures_gets_no_counts_line():
    client = Client({f"GET /v1/backtests/{RUN}/trades": TRADES, **RUN_ROW})
    env = _positions({}, client)
    assert "measures" not in env and "counts_line" not in env


def test_held_during_is_sent_with_a_window_and_its_echo_is_checked():
    client = Client({f"GET /v1/backtests/{RUN}/trades": _trades, **MEASURE_DEFINITIONS})
    env = _positions({"held_during": True, "start": "2026-01-01", "end": "2026-02-01"}, client)
    assert client.calls[0][2]["held_during"] == "true" and "held_during" in env
    client = Client({f"GET /v1/backtests/{RUN}/trades": TRADES})  # applied nothing
    with pytest.raises(KeelError) as raised:
        _positions({"held_during": True, "start": "2026-01-01"}, client)
    assert raised.value.detail["reason"] == "level1_not_applied"
    with pytest.raises(ValidationError):
        _positions({"held_during": True}, Client({}))


def test_holdings_as_of_a_day_and_orders_at_a_capital():
    holdings = {
        "as_of": "2026-06-01",
        "capital": 2000.0,
        "holdings": [{"coin": "BTC", "weight": 0.645}],
    }
    orders = {"capital": 2000.0, "orders": 412, "under_minimum": 96, "by_coin": []}
    client = Client(
        {
            f"GET /v1/backtests/{RUN}/trades": _trades,
            f"GET /v1/backtests/{RUN}/holdings": holdings,
            f"GET /v1/backtests/{RUN}/orders": orders,
            **MEASURE_DEFINITIONS,
        }
    )
    env = _positions(
        {
            "as_of": "2026-06-01",
            "orders": True,
            "capital": 2000,
            "start": "2026-01-01",
            "end": "2026-02-01",
        },
        client,
    )
    assert env["holdings"] == holdings and env["orders"] == orders
    sent = {path: p for m, path, p in client.calls}
    assert sent[f"/v1/backtests/{RUN}/holdings"] == {"as_of": "2026-06-01", "capital": 2000}
    # This tool's `end` is exclusive; the orders read's is inclusive.
    assert sent[f"/v1/backtests/{RUN}/orders"] == {
        "capital": 2000,
        "start": "2026-01-01",
        "end": "2026-01-31",
    }


def test_capital_alone_is_refused_and_off_the_inputs_are_refused():
    with pytest.raises(ValidationError):
        _positions({"capital": 2000}, Client({}))
    for given in (
        {"as_of": "2026-06-01"},
        {"orders": True},
        {"held_during": True, "start": "2026-01-01"},
    ):
        with pytest.raises(KeelError) as raised:
            _positions(given, Client({}), OFF)
        assert raised.value.detail["reason"] == "level1_input_unsupported"


# ── the card's counts (Q-9650, X14) ───────────────────────────────────────────────────────────────────────────


def test_the_card_pairs_each_rate_with_its_population_at_level_1_only():
    from keel.tools.outcomes._backtest_view import build_backtest_view

    detail = {
        **DETAIL,
        "metrics": {
            "sharpe_ratio": 1.1,
            "total_return": 12.0,
            "max_drawdown": 9.0,
            "trade_model": "reducing_order",
            "total_trades": 340,
            "closed_trades": 337,
            "open_trades": 3,
            "win_rate": 11.8,
            "positions": 121,
            "position_win_rate": 20.3,
        },
    }
    with _toolsets.level1_context(OFF):
        today = build_backtest_view(detail, size="evidence")
    assert "counts_line" not in today
    with _toolsets.level1_context(ON):
        view = build_backtest_view(detail, size="evidence")
    line = view["counts_line"]
    assert line == (
        "Win rate 11.8% over closed trades (340 trades in all); position win rate 20.3% over closed positions "
        "(121 positions in all, 3 still open at the end)."
    ), line
    assert line in view["markdown"]


# ── keel_backtest_compare ────────────────────────────────────────────────────────────────────────────────────


OTHER = "btr_01dddddddddddddddddddddddd"


def _detail(run_id: str) -> dict:
    return {**DETAIL, "id": run_id, "commit_id": f"cmt_{run_id[-4:]}"}


def _verdict(other: str, baseline: str, *, row: int, verdict: str) -> dict:
    return {
        "version": 1,
        "baseline": baseline,
        "other": other,
        "row": row,
        "verdict": verdict,
        "answer": "They cover different days; lined up over the days both held positions.",
        "differences": [{"group": "period", "field": "end", "why": "lined_up", "blocks": False}],
        "days": {
            "shared": {"covered": 200, "traded": 190, "first": "2026-01-05", "last": "2026-07-23"}
        },
        "fix": {"kind": "none", "words": "None needed: line them up.", "calls": []},
    }


def _compare_client(verdicts: Any = None, **over: Any) -> Client:
    def compare(params):
        refs, baseline = params["ref"], params["baseline"]
        return {
            "version": 1,
            "baseline": baseline,
            "reference": f"cmp(base={baseline},…)",
            "verdicts": verdicts
            if verdicts is not None
            else [
                _verdict(r, baseline, row=11, verdict="comparable") for r in refs if r != baseline
            ],
        }

    answers = {
        f"GET /v1/backtests/{RUN}": _detail(RUN),
        f"GET /v1/backtests/{OTHER}": _detail(OTHER),
        "GET /v1/compare": compare,
        f"GET /v1/backtests/{RUN}/totals": TOTALS,
        f"GET /v1/backtests/{OTHER}/totals": TOTALS,
        "POST /v1/find": TRIED,
    }
    answers.update(over)
    return _tolerant(Client(answers))


def _compare(args: dict, client: Client, state=ON) -> dict:
    from keel.tools.outcomes import backtest_compare as compare_tool

    with _toolsets.level1_context(state):
        return compare_tool.BACKTEST_COMPARE.handler(
            {"backtest_ids": [RUN, OTHER], **args}, _ctx(client)
        ).to_envelope()


_COMPARE_KEYS = {"comparable", "lined_up", "by_source_by_run", "tried", "level1_not_read"}


def test_off_a_comparison_is_todays_and_reads_nothing_new():
    client = _compare_client()
    env = _compare({}, client, OFF)
    assert not (_COMPARE_KEYS & set(env))
    new = [
        p for p in client.paths() if "/v1/compare" in p or p.endswith("/totals") or "/v1/find" in p
    ]
    assert new == []
    with pytest.raises(KeelError) as raised:
        _compare({"baseline": OTHER}, _compare_client(), OFF)
    assert raised.value.detail["reason"] == "level1_input_unsupported"


def test_on_each_run_gets_the_verdict_against_the_baseline_and_a_lined_up_pair():
    client = _compare_client()
    env = _compare({}, client)
    asked = [p for m, path, p in client.calls if path == "/v1/compare"]
    assert asked == [{"ref": [RUN, OTHER], "baseline": RUN}]
    comparable = env["comparable"]
    assert (
        comparable["verdicts"][0]["row"] == 11
        and comparable["verdicts"][0]["verdict"] == "comparable"
    )
    assert comparable["lines"][0].startswith(
        f"{OTHER} against {RUN}: comparable (row 11): They cover"
    )
    lined = env["lined_up"]
    assert len(lined) == 1 and lined[0]["days"] == {
        "first": "2026-01-05",
        "last": "2026-07-23",
        "count": 190,
    }
    stretches = [p for m, path, p in client.calls if path.endswith("/totals") and p]
    assert stretches == [{"start": "2026-01-05", "end": "2026-07-23"}] * 2
    assert "carry paid $61.00" in lined[0]["baseline_totals"]["line"]
    assert [row["backtest_id"] for row in env["by_source_by_run"]] == [RUN, OTHER]
    assert env["tried"][0]["sentence"] == TRIED["tried"]["sentence"]


def test_a_comparison_names_each_runs_coin_count_from_the_verdict_read_alone():
    """F182 (lane R10B): the count rides on ``GET /v1/compare``'s things, a read the comparison already makes, so the
    coins line names each run's count with no read per run (no ``/record``); a service that serves no count leaves
    the line to the universe label, as before (control)."""

    def counted(params):
        refs, baseline = params["ref"], params["baseline"]
        return {
            "version": 1,
            "baseline": baseline,
            "reference": f"cmp(base={baseline},…)",
            "things": [{"ref": r, "kind": "result", "record": "recorded", "coins": n} for r, n in zip(refs, (98, 95))],
            "verdicts": [_verdict(r, baseline, row=11, verdict="comparable") for r in refs if r != baseline],
        }

    client = _compare_client(**{"GET /v1/compare": counted})
    env = _compare({}, client)
    assert env["coins"]["counts"] == [98, 95], env.get("coins")
    assert ": 98" in env["coins"]["line"] and ": 95" in env["coins"]["line"], env["coins"]
    assert not [p for p in client.paths() if p.endswith("/record")]
    assert [p for p in client.paths() if p == "GET /v1/compare"] == ["GET /v1/compare"]

    plain = _compare({}, _compare_client())
    assert "counts" not in (plain.get("coins") or {})


def test_a_named_baseline_is_the_baseline_everywhere():
    client = _compare_client()
    env = _compare({"baseline": OTHER}, client)
    asked = [p for m, path, p in client.calls if path == "/v1/compare"]
    assert asked == [{"ref": [OTHER, RUN], "baseline": OTHER}]
    assert env["run_a"]["backtest_id"] == OTHER
    with pytest.raises(KeelError) as raised:
        _compare({"baseline": "btr_01zzzzzzzzzzzzzzzzzzzzzzzz"}, _compare_client())
    assert raised.value.error_code == "bad_compare_args"


def test_a_pair_that_is_not_comparable_is_not_lined_up():
    verdicts = [_verdict(OTHER, RUN, row=9, verdict="not_comparable")]
    verdicts[0]["fix"] = {
        "kind": "run",
        "words": "Run the other on the baseline's conditions.",
        "calls": [{}],
    }
    client = _compare_client(verdicts)
    env = _compare({}, client)
    assert "lined_up" not in env
    assert env["comparable"]["lines"][0].endswith(
        "Fix: Run the other on the baseline's conditions."
    )


def test_an_asked_input_s_refusal_is_the_result_and_an_unread_verdict_is_named():
    refused = ValidationError(
        "under_test is not one of the forms.", error_code="COMPARE_INPUT_INVALID"
    )
    with pytest.raises(ValidationError):
        _compare({"under_test": "colour"}, _compare_client(**{"GET /v1/compare": refused}))
    env = _compare({}, _compare_client(**{"GET /v1/compare": NotFoundError("Not Found")}))
    assert env["level1_not_read"] == ["comparable"] and "comparable" not in env
