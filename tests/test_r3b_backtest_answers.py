"""Round 3b lane B, backtest answers (projects/fable/quant-direction-and-plans/specs/_work/02-rewalk-triage.md §C).

Each arm drives the real handler (``OutcomeTool.handler``, lane D1's guard included) over a recording client; no
arm talks to a network. Level 1 off must equal today: every off arm asserts today's call or answer.

* Item 20 (RW-23, SDK half): a variation (``set`` / ``pick_day``) runs on another result's conditions
  (``conditions_of``) or continues it (``continue_of``) on lane A5's route, which lane R3b-E taught to take them
  (commit d6d06c25f0). The echo is checked as for every run input.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from keel.errors import KeelError
from keel.tools.outcomes import _toolsets
from keel.tools.outcomes import backtest_run as run_tool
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


def _ctx(client: Client) -> ToolContext:
    return ToolContext(api_client=client)


# ── Item 20: a variation on another result's conditions ─────────────────────────────────────────────────────

SUBMITTED = {"id": RUN, "status": "queued", "strategy_id": STRATEGY, "sequence_number": 3}
VARIATION = {
    "base": {"ref": f"{STRATEGY}@3"},
    "applied": {"step[2].period": 14},
    "settings": [{"named": "step[2].period", "address": "step[2].period", "status": "carried"}],
    "description": "Period (ROC): 8 → 14",
    "pick_day": None,
}
COPIED = {
    "conditions_of": {
        "source": SOURCE,
        "groups": {
            "period": {"status": "copied", "start_date": "2025-01-01", "end_date": "2026-01-01"},
            "pick_day": {"status": "left_out"},
            "frictions": {"status": "copied", "defaulted": []},
            "cash": {"status": "same"},
        },
    },
    "groups": ["period", "frictions", "cash"],
}


def _run(args: dict, client: Client, state=ON, *, version: Any = 3) -> dict:
    pinned = {"version": version} if version is not None else {}
    with _toolsets.level1_context(state):
        return run_tool.BACKTEST_RUN.handler(
            {"strategy_id": STRATEGY, **pinned, "wait": False, "skip_readiness": True, **args},
            _ctx(client),
        ).to_envelope()


def test_a_variation_runs_on_another_results_conditions_on_its_own_route():
    """RW-23: ``set`` with ``conditions_of`` was refused before anything was sent ("two calls"). Red before
    item 20: the refusal is raised and nothing reaches the variation route."""
    client = Client(
        {"POST /v1/backtests/variations": {**SUBMITTED, "variation": VARIATION, "applied": COPIED}}
    )
    env = _run({"set": {"step[2].period": 14}, "conditions_of": SOURCE}, client)
    method, path, body = client.calls[0]
    assert path == "/v1/backtests/variations"
    assert body["conditions_of"] == SOURCE and body["set"] == {"step[2].period": 14}
    assert body["base"] == "3"
    # The period is the source's: no default end goes beside it.
    assert "end_date" not in body and "start_date" not in body
    assert env["applied"] == COPIED and env["variation"]["description"] == "Period (ROC): 8 → 14"
    line = env["applied_line"]
    assert line.startswith(f"A variation of {STRATEGY}@3: Period (ROC): 8 → 14."), line
    assert (
        f"On the conditions of {SOURCE}:" in line
        and "period copied (2025-01-01 to 2026-01-01)" in line
    )


def test_a_continued_variation_with_no_version_sends_no_base():
    """``continue_of`` promises that run's own version unless ``version`` names another: the route reads an
    absent ``base`` as the source's version, so "HEAD" is never sent for it."""
    applied = {"continue_of": {"source": SOURCE, "end_date": "2026-12-14", "groups": {}}}
    client = Client(
        {"POST /v1/backtests/variations": {**SUBMITTED, "variation": VARIATION, "applied": applied}}
    )
    _run({"set": {"step[2].period": 14}, "continue_of": SOURCE}, client, version=None)
    body = client.calls[0][2]
    assert "base" not in body and body["continue_of"] == SOURCE and "end_date" not in body


def test_a_variation_on_conditions_the_service_did_not_echo_is_not_read_as_applied():
    client = Client({"POST /v1/backtests/variations": {**SUBMITTED, "variation": VARIATION}})
    with pytest.raises(KeelError) as raised:
        _run({"set": {"step[2].period": 14}, "conditions_of": SOURCE}, client)
    assert raised.value.error_code == "unexpected_response"
    assert raised.value.detail["inputs"] == ["conditions_of"]


def test_with_coins_beside_a_variation_is_still_two_calls():
    client = Client({})
    with pytest.raises(KeelError) as raised:
        _run({"set": {"a": 1}, "conditions_of": SOURCE, "with_coins": True}, client)
    assert "two calls" in str(raised.value) and client.calls == []


def test_the_call_a_waiting_input_names_now_goes_through():
    """keel-api's RUN_INPUT_USE_VARIATIONS names ``by.input`` with ``conditions_of`` beside ``pick_day``
    (d6d06c25f0). That call, made as named, reaches the variation route instead of being refused."""
    by_input = {"strategy_id": STRATEGY, "commit_id": "cmt_x", "pick_day": "2026-11-30", "set": {}}
    by_input["conditions_of"] = SOURCE
    variation = {
        **VARIATION,
        "pick_day": {"asked": "2026-11-30", "applied": "2026-11-30T00:00:00+00:00"},
    }
    client = Client(
        {"POST /v1/backtests/variations": {**SUBMITTED, "variation": variation, "applied": COPIED}}
    )
    with _toolsets.level1_context(ON):
        run_tool.BACKTEST_RUN.handler(
            {**by_input, "wait": False, "skip_readiness": True}, _ctx(client)
        ).to_envelope()
    body = client.calls[0][2]
    assert client.calls[0][1] == "/v1/backtests/variations"
    assert (
        body["base"] == "cmt_x"
        and body["conditions_of"] == SOURCE
        and body["pick_day"] == "2026-11-30"
    )


def test_off_conditions_beside_a_variation_are_refused_before_anything_is_sent():
    client = Client({})
    with pytest.raises(KeelError) as raised:
        _run({"set": {"a": 1}, "conditions_of": SOURCE}, client, OFF)
    assert raised.value.detail["reason"] == "level1_input_unsupported" and client.calls == []


# ── Item 8: the positions count line from the window (RW-12) ────────────────────────────────────────────────

POSITIONS_MEASURES = {
    "listed_round_trips": "count.read.positions",
    "summary": {"round_trips": "count.read.positions", "win_rate_pct": "win_rate.read.positions"},
    "run": {
        "positions": {"value": 80, "measure": "count.engine.positions"},
        "position_win_rate": {"value": 26.25, "measure": "win_rate.engine.positions"},
        "open_at_end": {"value": 0, "measure": "count.engine.open_at_end"},
    },
}


def _held_trades(params: dict) -> dict:
    """The shape of a saved held-during read (r3-c 09-w38-pos-held): 8 rows in the window, the window's own
    summary, and ``listed_round_trips`` the run's 80."""
    return {
        "job_id": RUN,
        "scope": {"start": params.get("start"), "end": params.get("end"), "window_on": "held"},
        "summary": {"round_trips": 8, "winners": 4, "losers": 4, "win_rate_pct": 50.0},
        "trips": [{"asset": "ETH", "pnl": 1.0}] * 8,
        "listed_round_trips": 80,
        "run_positions": 80,
        "funding": None,
        "funding_included": True,
        "measures": POSITIONS_MEASURES,
    }


def _positions(args: dict, client: Client, state=ON) -> dict:
    from keel.tools.outcomes import backtest_positions as positions_tool

    with _toolsets.level1_context(state):
        return positions_tool.BACKTEST_POSITIONS.handler(
            {"backtest_id": RUN, **args}, _ctx(client)
        ).to_envelope()


def test_a_windowed_read_counts_the_window_it_lists():
    """RW-12: the line said "80 listed … 50.0% of them with a profit" above 8 rows; the 50% is of the 8. Red
    before: the line opens "80 listed"."""
    client = Client(
        {f"GET /v1/backtests/{RUN}/trades": _held_trades, "GET /v1/measures": {"measures": []}}
    )
    env = _positions({"held_during": True, "start": "2026-08-01", "end": "2026-09-01"}, client)
    line = env["counts_line"]
    assert len(env["positions"]) == 8
    assert line.startswith(
        "8 listed in this scope, each with a closing row (count.read.positions)"
    ), line
    assert "50.0% of them with a profit after fees (win_rate.read.positions)" in line, line
    assert "80 listed" not in line and "`listed_positions` 80 counts the whole run" in line, line
    # The run's own population keeps its own rate.
    assert "the run's 80 positions (count.engine.positions)" in line, line
    # The field is the service's and stays as served (QD-86).
    assert env["listed_positions"] == 80


# ── Item 8: the funding sign where fees and funding sit side by side (RW-13) ─────────────────────────────────

#: The shape of a saved totals read (r3-b2 w13-06): carry received, so `funding` is negative.
W13_TOTALS = {
    "job_id": RUN,
    "source": "split",
    "stretch": {"start": "2025-12-13", "end": "2026-12-12", "days": 365},
    "whole": {"pnl": 1653.729903517249, "return": 0.16537299035172492},
    "by_source": {
        "price": 2074.5230124794275,
        "funding": -108.8507967751375,
        "fees": 264.82172848398216,
        "slippage": 264.822177253257,
    },
    "remainder": -7.639755494892597e-11,
    "not_kept": [],
}


def test_the_parts_carry_their_sign_rule():
    """RW-13: ``funding: -108.85`` sat beside "carry received $108.85" and no field said why. Red before: the
    block has no ``signs``."""
    from keel.tools.outcomes._backtest_view import by_source_block

    block = by_source_block(W13_TOTALS)
    assert "carry received $108.85" in block["line"]
    signs = block["signs"]
    assert "`funding` is plus when carry was paid and minus when it was received" in signs, signs
    assert "price − funding − fees − slippage + remainder = the P&L" in signs, signs
    # The rule stated is the rule the numbers keep (not vacuous: four non-zero parts).
    parts = block["by_source"]
    assert all(parts[k] for k in ("price", "funding", "fees", "slippage"))
    total = (
        parts["price"] - parts["funding"] - parts["fees"] - parts["slippage"] + block["remainder"]
    )
    assert abs(total - block["whole"]["pnl"]) < 1e-6


# ── Item 8: one first trading day per run (RW-11) ────────────────────────────────────────────────────────────

#: The shape of the saved summarize (r3-b2 w13-06): a 1d run whose first traded bar is labelled
#: 2026-01-11T00:00 (it closes then and covers 2026-01-10), and the series' day for it.
W13_RECORD = {
    "job_id": RUN,
    "source": "recorded",
    "record": {
        "conditions": {"market": {"pick_day": "2026-12-14T23:28:00+00:00"}},
        "coverage": {
            "days": {"count": 365, "first": "2025-12-13", "last": "2026-12-12"},
            "coins": {"in_run": ["BTC", "ETH"]},
            "traded_from": "2026-01-11T00:00:00+00:00",
            "start_moved": [{"bars": 28, "reason": "warm_up", "history": "window"}],
        },
    },
    "not_recorded": [],
    "requested": {"start": "2025-12-13", "end": "2026-12-13", "start_moved": None},
    "words": "Asked for 2025-12-13 to 2026-12-13 … Trading starts 2026-01-11: the first 28 bars are warm-up.",
}
W13_SERIES = {
    "job_id": RUN,
    "source": "kept",
    "first": "2025-12-13",
    "last": "2026-12-12",
    "count": 365,
    "days": [],
    "warmup": {"days_included": True, "traded_from": "2026-01-10", "numbers": "counted"},
    "volatility": {"value": 0.25, "measure": "volatility.research.daily", "days": 337},
    "measures": {"volatility": "volatility.research.daily"},
}
DETAIL = {
    "id": RUN,
    "status": "COMPLETED",
    "strategy_id": STRATEGY,
    "strategy_name": "Momentum",
    "sequence_number": 1,
    "start_date": "2025-12-13",
    "end_date": "2026-12-13",
    "metrics": {"sharpe_ratio": 0.76, "total_return": 16.5, "max_drawdown": 9.0},
}


def _tolerant(answers: dict[str, Any]) -> Client:
    """Any read not named answers empty (the summary's advisory clauses)."""
    client = Client(answers)
    original = client._answer

    def answer(method, path, payload):
        if f"{method} {path}" not in client.answers:
            client.calls.append((method, path, payload))
            return {}
        return original(method, path, payload)

    client._answer = answer
    return client


def _summarize(client: Client, state=ON) -> dict:
    from keel.tools.outcomes import backtest_summarize as summarize_tool

    with _toolsets.level1_context(state):
        return summarize_tool.BACKTEST_SUMMARIZE.handler(
            {"backtest_id": RUN}, _ctx(client)
        ).to_envelope()


def test_summarize_names_one_first_trading_day():
    """RW-11: one summarize said "Trading starts 2026-01-11" (the bar's label) and ``warmup.traded_from``
    2026-01-10 (the day the bar covers, the platform's covered-day rule). Red before: the conditions carry no
    ``first_trading_day``."""
    client = _tolerant(
        {
            f"GET /v1/backtests/{RUN}": DETAIL,
            f"GET /v1/backtests/{RUN}/record": W13_RECORD,
            f"GET /v1/backtests/{RUN}/series": W13_SERIES,
        }
    )
    env = _summarize(client)
    conditions = env["conditions"]
    assert (
        conditions["first_trading_day"]
        == env["volatility"]["warmup"]["traded_from"]
        == "2026-01-10"
    )
    line = conditions["first_trading_day_line"]
    assert line.startswith("Trading from 2026-01-10, the first day after warm-up"), line
    assert "labelled 2026-01-11T00:00 UTC" in line, line
    # Both days are where the model reads them: the service's paragraph and the first trading day line. Round L2
    # (L2-26, audit A-5) left out `line`, which was the two joined; the integrator's text line joins them (I-1).
    assert conditions["words"] == W13_RECORD["words"] and "line" not in conditions
    from keel.tools.outcomes._backtest_view import conditions_block

    assert conditions_block(W13_RECORD)["line"] == f"{W13_RECORD['words']} {line}"  # off, as before


def test_the_series_line_names_trading_from_and_the_first_day_held():
    """RW-11 (W16r-2): the series said "first position bar 2025-01-01" where the run's first position was
    2025-04-24; that day is the first day after warm-up. Red before: the line says "first position bar"."""
    from keel.tools.outcomes import series as series_tool

    days = [
        {"day": "2025-01-01", "exposure": 0.0},
        {"day": "2025-01-02", "exposure": 0.0},
        {"day": "2025-04-24", "exposure": 0.63},
    ]
    answer = {
        "job_id": RUN,
        "source": "kept",
        "first": "2025-01-01",
        "last": "2026-11-30",
        "count": 699,
        "days": days,
        "warmup": {"days_included": True, "traded_from": "2025-01-01", "numbers": "counted"},
        "volatility": {"value": 0.36, "measure": "volatility.research.daily", "days": 699},
    }
    client = Client({f"GET /v1/backtests/{RUN}/series": answer})
    with _toolsets.level1_context(ON):
        env = series_tool.TOOL.handler({"ids": [RUN]}, _ctx(client)).to_envelope()
    summary = env["summary"]
    assert "first position bar" not in summary, summary
    assert "trading from 2025-01-01 (the first day after warm-up)" in summary, summary
    assert "first day held 2025-04-24" in summary, summary


# ── Item 3: a variation is named as a variation in every label (RW-2) ────────────────────────────────────────

OTHER = "btr_01dddddddddddddddddddddddd"
SRC = """\
Globals(target_timeframe="1d")
Universe(mode="manual", symbols=["BTC", "ETH"])
Execution(rebalance="every_bar")
Pipeline([
    PriceDataLoader(timeframe="1d"),
    ROC(period=8),
])
"""
#: What lane R3b-C's comparable answer carries for a run of a variation (b5612949cc: ``variation.other``).
SHOWN = {
    "ref": f"{STRATEGY}@1{{step[1].period=14}}",
    "of": f"{STRATEGY}@1",
    "description": "Period (ROC): 8 → 14",
    "set": {"step[1].period": 14},
    "changes": [
        {"address": "step[1].period", "from": 8, "to": 14, "words": "Period (ROC): 8 → 14"}
    ],
    "pick_day": None,
}


def _base_detail(run_id: str) -> dict:
    # A run of a variation carries its base version's commit and sequence (RW-2): both read "v1".
    return {
        **DETAIL,
        "id": run_id,
        "commit_id": "cmt_01base",
        "sequence_number": 1,
        "start_date": "2025-01-01",
        "end_date": "2026-01-01",
    }


def _variation_compare(params: dict) -> dict:
    baseline = params["baseline"]
    other = OTHER if baseline == RUN else RUN
    return {
        "version": 1,
        "baseline": baseline,
        "reference": f"cmp(base={baseline},{other})",
        "things": [
            {"ref": RUN, "kind": "result", "configs": ["cmt_01base"]},
            {"ref": OTHER, "kind": "result", "configs": [SHOWN["ref"]]},
        ],
        "verdicts": [
            {
                "baseline": baseline,
                "other": other,
                "row": 10,
                "verdict": "comparable",
                "answer": "One setting differs.",
                "differences": [
                    {"group": "config", "field": "step[1].period", "baseline": 8, "other": 14}
                ],
                "variation": {
                    "baseline": SHOWN if baseline == OTHER else None,
                    "other": SHOWN if other == OTHER else None,
                },
                "fix": {"kind": "none", "words": "No run is needed.", "calls": []},
            }
        ],
    }


def _variation_compare_client() -> Client:
    return _tolerant(
        {
            f"GET /v1/backtests/{RUN}": _base_detail(RUN),
            f"GET /v1/backtests/{OTHER}": _base_detail(OTHER),
            f"GET /v1/strategies/{STRATEGY}/versions/cmt_01base/source": {"source": SRC},
            "GET /v1/compare": _variation_compare,
        }
    )


def _compare(args: dict, client: Client, state=ON) -> dict:
    from keel.tools.outcomes import backtest_compare as compare_tool

    with _toolsets.level1_context(state):
        return compare_tool.BACKTEST_COMPARE.handler(
            {"backtest_ids": [RUN, OTHER], **args}, _ctx(client)
        ).to_envelope()


def test_a_compare_of_a_version_and_its_variation_names_the_variation():
    """RW-2: the columns read "v1 | v1", the run's diff and the spec diff "identical". Red before: both column
    heads are "v1" and the variation's diff cell reads "identical"."""
    env = _compare({}, _variation_compare_client())
    runs = env["view"]["runs"]
    heads = [run["label"] for run in runs]
    assert heads[0] == "v1" and heads[1] != heads[0], heads
    assert heads[1] == "v1 varied · Period (ROC): 8 → 14", heads
    assert runs[1]["variation"] == SHOWN["ref"]
    assert "identical" not in str(runs[1].get("diff")), runs[1]
    assert env["spec_diff"]["pipeline"]["summary"] != "identical"
    assert env["spec_diff"]["variation"] == {"baseline": None, "other": SHOWN["ref"]}
    assert "identical" not in env["view"]["markdown"]
    assert "| v1 | v1 varied · Period (ROC): 8 → 14 |" in env["view"]["markdown"]
    assert env["summary_text"].endswith("; varied · Period (ROC): 8 → 14"), env["summary_text"]
    # The service's differences are relayed as served (lane R3b-C fills them).
    assert env["comparable"]["verdicts"][0]["differences"][0]["field"] == "step[1].period"


def test_off_a_compare_of_two_runs_of_one_version_is_todays():
    """Off, no comparable read is made and nothing is relabelled: the two heads stay "v1"."""
    env = _compare({}, _variation_compare_client(), OFF)
    assert [run["label"] for run in env["view"]["runs"]] == ["v1", "v1"]
    assert "variation" not in env["spec_diff"]


def test_a_variation_runs_own_answer_names_it_in_the_headline_and_config_line():
    """RW-2 on the run's own answer (the fallback: the submit answer's ``variation``). Red before: the headline
    reads "**Momentum** v3" and nothing says the run varied it."""
    variation = {
        "base": {"ref": f"{STRATEGY}@3"},
        "ref": f"{STRATEGY}@3{{step[1].period=14}}",
        "applied": {"step[1].period": 14},
        "settings": [{"named": "step[1].period", "address": "step[1].period"}],
        "description": "Period (ROC): 8 → 14",
        "pick_day": None,
    }
    submitted = {**SUBMITTED, "strategy_name": "Momentum", "commit_id": "cmt_01base"}
    client = _tolerant(
        {
            "POST /v1/backtests/variations": {**submitted, "variation": variation},
            f"GET /v1/strategies/{STRATEGY}/versions/cmt_01base/source": {"source": SRC},
        }
    )
    env = _run({"set": {"step[1].period": 14}}, client)
    view = env["view"]
    assert view["variation"] == {"ref": variation["ref"], "description": "Period (ROC): 8 → 14"}
    assert "**Momentum** v3 varied · Period (ROC): 8 → 14" in view["markdown"], view["markdown"]
    # The config line reads the base commit's source (a finished run's detail names it): it says so.
    from keel.tools.outcomes._backtest_view import run_config

    detail = {"strategy_id": STRATEGY, "commit_id": "cmt_01base", "sequence_number": 3}
    config = run_config(client, {**detail, "variation": view["variation"]})
    line = config["line"]
    assert line.startswith(
        "v3 varied · Period (ROC): 8 → 14 (the version as saved, before the change): "
    ), line
    assert run_config(client, detail)["line"].startswith("v3: universe")


# ── Item 25: the run's own answer carries tried, the pick day and the conditions in words (RW-45) ────────────

TRIED = {
    "question": "tried",
    "tried": {
        "sentence": "1 config tried, by you or your agent. Across your account: 18 configs tried."
    },
}


def _finished_run_client() -> Client:
    return _tolerant(
        {
            "POST /v1/backtests": {**SUBMITTED, "status": "queued"},
            f"GET /v1/backtests/{RUN}": {**DETAIL, "sequence_number": 3},
            f"GET /v1/backtests/{RUN}/record": W13_RECORD,
            "POST /v1/find": TRIED,
        }
    )


def test_a_finished_run_carries_its_conditions_and_what_was_tried():
    """RW-45 (W16r-1): the run's answer carried none of the facts summarize serves, so every run cost a second
    call. Red before: no ``conditions`` and no ``tried`` on the run's answer."""
    client = _finished_run_client()
    env = _run({"wait": True}, client)
    assert env["status"] == "completed"
    conditions = env["conditions"]
    assert conditions["words"] == W13_RECORD["words"]
    assert conditions["pick_day"] == "2026-12-14T23:28:00+00:00"
    assert conditions["first_trading_day"] == "2026-01-10"
    assert env["tried"]["sentence"] == TRIED["tried"]["sentence"]
    asked = [p for m, path, p in client.calls if path == "/v1/find"]
    assert asked == [{"question": "tried", "ref": f"{STRATEGY}@3"}]


def test_off_a_finished_run_reads_nothing_new():
    client = _finished_run_client()
    env = _run({"wait": True}, client, OFF)
    assert "conditions" not in env and "tried" not in env
    assert not [p for m, p, _ in client.calls if p.endswith("/record") or p == "/v1/find"]


# ── Item 34: L2-14 the measure's line where two of a family meet; L2-25 the fee share; L2-26 no store path ──────

MEASURE_ROWS = {
    "measures": [
        {
            "id": "win_rate.read.positions",
            "family": "win_rate",
            "definition": "the listed positions; …",
        },
        {
            "id": "win_rate.engine.positions",
            "family": "win_rate",
            "definition": "closed positions; …",
        },
        {"id": "win_rate.engine.trades", "family": "win_rate", "definition": "closed trades; …"},
        {"id": "sharpe.engine.window", "family": "sharpe", "definition": "every bar; …"},
    ]
}


def test_two_win_rates_of_one_answer_each_carry_their_definition():
    """L2-14: two Sharpes and two win rates with nothing to say which to quote. Red before: no
    ``measure_lines``."""
    trades = _held_trades({"start": "2026-08-01", "end": "2026-09-01"})
    trades["measures"]["run"]["win_rate"] = {"value": 26.25, "measure": "win_rate.engine.trades"}
    trades["measures"]["run"]["trades"] = {"value": 80, "measure": "count.engine.trades"}
    client = Client({f"GET /v1/backtests/{RUN}/trades": trades, "GET /v1/measures": MEASURE_ROWS})
    env = _positions({"start": "2026-08-01", "end": "2026-09-01"}, client)
    lines = env["measure_lines"]
    assert len(lines) == 1, lines
    # Round L2 (L2-27, audit A-6): one clause for the family, then the read that defines each id. These stand-in
    # definitions are not the served three parts, so each is said whole.
    assert lines[0].endswith('Each id is defined by keel_find(question="measures").'), lines
    for row in MEASURE_ROWS["measures"][:3]:
        assert f"{row['id']}: {row['definition']}" in lines[0]
    assert [p for m, p, _ in client.calls].count("/v1/measures") == 1


def test_off_no_measure_lines_are_read():
    client = Client({f"GET /v1/backtests/{RUN}/trades": _held_trades({})})
    env = _positions({}, client, OFF)
    assert "measure_lines" not in env
    assert "/v1/measures" not in [p for m, p, _ in client.calls]


#: The shape of the saved compare's metrics (r3-c 40-w27): a store path and a build id, and both fee shares.
STORE = {
    "root": "/var/lib/keel-barstore/v2-e20230512",
    "coins": 362,
    "profile": "serving",
    "build_id": "v9-20260927T195955Z-nogit",
    "synced_at": "2026-12-14T23:20:42.258224+00:00",
}
FEE_METRICS = {
    "sharpe_ratio": 0.9,
    "total_return": 66.9,
    "max_drawdown": -35.7,
    "total_fees_paid": 425.17,
    "fees_pct_of_gross_profit": 5.973851324900558,
    "fees_pct_of_net_profit": 6.353393613454028,
    "store": STORE,
}


def _finished_with(metrics: dict) -> Client:
    return _tolerant(
        {
            "POST /v1/backtests": SUBMITTED,
            f"GET /v1/backtests/{RUN}": {**DETAIL, "sequence_number": 3, "metrics": metrics},
            f"GET /v1/backtests/{RUN}/record": W13_RECORD,
            "POST /v1/find": TRIED,
        }
    )


def test_a_finished_run_says_what_the_fee_share_is_a_share_of():
    """L2-25: "fees ate 73% of the net profit" read off ``fees_pct_of_net_profit``, fees over the profit left
    after them. Red before: no ``fee_share``."""
    env = _run({"wait": True}, _finished_with(FEE_METRICS))
    line = env["fee_share"]["line"]
    assert line.startswith("Fees took 5.97% of the gross profit (fees_pct_of_gross_profit)"), line
    # Round L2 (L2-26, audit A-5): the line no longer restates the net figure its own member holds; it still says
    # what that figure is.
    assert "fees_pct_of_net_profit is fees over the profit left after them" in line, line
    assert env["fee_share"]["fees_pct_of_net_profit"] == FEE_METRICS["fees_pct_of_net_profit"]
    # The fields stay as stored (QD-86).
    assert env["metrics_raw"]["fees_pct_of_net_profit"] == FEE_METRICS["fees_pct_of_net_profit"]


def test_a_finished_run_serves_no_store_path_or_build_id():
    """L2-26: "history back to May 2023" read off a store folder's name. Red before: ``metrics_raw.store`` keeps
    ``root`` and ``build_id``."""
    env = _run({"wait": True}, _finished_with(FEE_METRICS))
    store = env["metrics_raw"]["store"]
    assert "root" not in store and "build_id" not in store, store
    assert store["coins"] == 362 and store["synced_at"] == STORE["synced_at"]
    assert "/var/lib" not in str(env) and "nogit" not in str(env)


def test_off_a_finished_run_is_todays():
    env = _run({"wait": True}, _finished_with(FEE_METRICS), OFF)
    assert env["metrics_raw"]["store"] == STORE and "fee_share" not in env


def test_a_compare_serves_no_store_path_and_says_each_fee_share():
    client = _variation_compare_client()
    for run_id in (RUN, OTHER):
        client.answers[f"GET /v1/backtests/{run_id}"] = {
            **_base_detail(run_id),
            "metrics": dict(FEE_METRICS),
        }
    env = _compare({}, client)
    assert "/var/lib" not in str(env) and "nogit" not in str(env)
    lines = [row["line"] for row in env["fee_share_by_run"]]
    # F117 (open list L1-13): each row's line is cut as a run's (L2-26): the gross share and what the net figure is;
    # the net number stays in its own member.
    assert len(lines) == 2 and all(
        "fees_pct_of_net_profit is fees over the profit left after them" in line for line in lines
    ), lines
    assert all(round(row["fees_pct_of_net_profit"], 2) == 6.35 for row in env["fee_share_by_run"])
    off = _variation_compare_client()
    for run_id in (RUN, OTHER):
        off.answers[f"GET /v1/backtests/{run_id}"] = {
            **_base_detail(run_id),
            "metrics": dict(FEE_METRICS),
        }
    env = _compare({}, off, OFF)
    assert env["metrics_raw_a"]["store"] == STORE and "fee_share_by_run" not in env


# ── Item 11: `members` alone (RW-28) ──────────────────────────────────────────────────────────────────────────


def _compare_tool():
    from keel.tools.outcomes import backtest_compare as compare_tool

    return compare_tool


def test_with_members_served_backtest_ids_is_not_required():
    """RW-28: "my paper books together" needed two backtest ids, the schema requiring them. Red before: no
    ``level1_compare_schema``; the served schema keeps ``backtest_ids`` required with two at least."""
    from keel.tools.outcomes._base import level1_schema_view

    compare_tool = _compare_tool()
    schema = compare_tool.BACKTEST_COMPARE.input_schema
    with _toolsets.level1_context(ON):
        served = compare_tool.level1_compare_schema(level1_schema_view(schema))
    assert "members" in served["properties"]
    assert "backtest_ids" not in served.get("required", [])
    assert served["properties"]["backtest_ids"]["minItems"] == 1
    # Off (and the hosted reviewed schema, which serves no `members`): the same object, today's bytes.
    with _toolsets.level1_context(OFF):
        today = level1_schema_view(schema)
    assert compare_tool.level1_compare_schema(today) is today
    assert (
        today["required"] == ["backtest_ids"]
        and today["properties"]["backtest_ids"]["minItems"] == 2
    )


def test_members_alone_reaches_the_read_together():
    """The handler already reads `members` first: `members: ["paper"]` alone is one POST /v1/together."""
    applied = {"members": [], "set": "paper"}
    client = Client(
        {"POST /v1/together": {"kind": "together", "applied": applied, "tables": {}, "set": {}}}
    )
    with _toolsets.level1_context(ON):
        _compare_tool().BACKTEST_COMPARE.handler({"members": ["paper"]}, _ctx(client)).to_envelope()
    assert [(m, p) for m, p, _ in client.calls] == [("POST", "/v1/together")]
    assert client.calls[0][2] == {"set": "paper"}


def test_the_local_server_and_the_cli_publish_backtest_ids_as_optional_with_members():
    from keel.tools.outcomes._cli_adapter import _cli_input_schema
    from keel.tools.outcomes._mcp_adapter import effective_input_schema

    tool = _compare_tool().BACKTEST_COMPARE
    with _toolsets.level1_context(ON):
        local, cli = effective_input_schema(tool), _cli_input_schema(tool)
    assert "backtest_ids" not in local.get("required", [])
    assert "backtest_ids" not in cli.get("required", [])


# ── Item 20 (R3b-E's lines for the run tool): the earliest pick day as the next call; saved defaults said ────


def test_a_pick_day_too_early_names_the_earliest_day_as_the_next_call():
    """R3b-E (e5ec24c325): PICK_DAY_TOO_EARLY carries ``by``, the same call at the earliest day. Red before:
    the refusal names no call."""
    from keel.errors import ValidationError

    by = {
        "tool": "keel_backtest_run",
        "input": {"strategy_id": STRATEGY, "commit_id": "cmt_x", "pick_day": "2025-04-21"},
        "method": "POST",
        "path": "/v1/backtests/variations",
        "body": {"strategy_id": STRATEGY, "pick_day": "2025-04-21"},
    }
    early = ValidationError("This coin rule can be picked as of 2025-04-21 at the earliest.")
    early.detail = {"code": "PICK_DAY_TOO_EARLY", "earliest": "2025-04-21", "by": by}
    client = Client({"POST /v1/backtests/variations": early})
    with pytest.raises(KeelError) as raised:
        _run({"pick_day": "2024-01-01"}, client)
    assert raised.value.recovery_tool == "keel_backtest_run"
    assert raised.value.recovery_tool_args == by["input"]


DEFAULTS = {
    "costs": {"fees": 0.0006, "slippage": 0.0006},
    "words": "Default applied: your saved costs, 12 bp a fill (fee 6 bp, slippage 6 bp).",
}


def test_saved_defaults_the_service_applied_are_said():
    """R3b-E (8ee0b145de, item 17 run half): a run that gave no costs runs at the saved ones and the 201 says so in
    ``applied.defaults``. Red before: nothing in the answer says it (``applied`` was read only for run inputs)."""
    client = Client({"POST /v1/backtests": {**SUBMITTED, "applied": {"defaults": DEFAULTS}}})
    env = _run({}, client)
    assert env["applied"] == {"defaults": DEFAULTS}
    assert env["applied_line"] == DEFAULTS["words"]
    # Beside a copied run, both are said.
    client = Client(
        {
            "POST /v1/backtests/variations": {
                **SUBMITTED,
                "variation": VARIATION,
                "applied": {**COPIED, "defaults": DEFAULTS},
            }
        }
    )
    env = _run({"set": {"step[2].period": 14}, "conditions_of": SOURCE}, client)
    line = env["applied_line"]
    assert line.startswith("A variation of") and f"On the conditions of {SOURCE}" in line, line
    assert line.endswith(DEFAULTS["words"]), line


def test_off_no_applied_block_is_served_and_none_is_said():
    client = Client({"POST /v1/backtests": SUBMITTED})
    env = _run({}, client, OFF)
    assert "applied" not in env and "applied_line" not in env
