"""Round 3b integrator: lane R3b-B's lines for the two tools no lane owned (handoffs/R3b-B.md §2.3, §2.4).

* ``keel_backtest_summarize`` serves a finished run's metrics without the store path, says what its fee share is a
  share of (L2-26, L2-25), and gives each measure's definition where two of one family meet (L2-14).
* ``keel_strategy_get`` serves the latest run's metrics without the store path (L2-26).

Level 1 off: every answer is today's and no new read is made. Seen red before the lines landed: the three on arms
(no ``fee_share``, the store's ``root`` kept, no ``measure_lines``, the strategy row's ``root`` kept).
"""

from __future__ import annotations

import copy
from typing import Any

from keel.tools.outcomes import _toolsets
from keel.tools.outcomes import backtest_summarize as summarize_tool
from keel.tools.outcomes import strategy_get as get_tool
from keel.tools.outcomes._base import ToolContext


ON = _toolsets.Level1State(on=True, capabilities=frozenset({"series", "measures", "find"}))
OFF = _toolsets.LEVEL1_OFF
RUN = "btr_01aaaaaaaaaaaaaaaaaaaaaaaa"
STRATEGY = "str_01cccccccccccccccccccccccc"
STORE = {
    "root": "/var/lib/keel-barstore/v2-e20230512",
    "coins": 362,
    "build_id": "v9-20260927T195955Z-nogit",
    "synced_at": "2026-12-14T23:20:42.258224+00:00",
}
METRICS = {
    "sharpe_ratio": 0.9,
    "total_return": 66.9,
    "max_drawdown": -35.7,
    "fees_pct_of_gross_profit": 5.973851324900558,
    "fees_pct_of_net_profit": 6.353393613454028,
    "store": STORE,
}
RECORD = {
    "measures": {
        "win_rate": "win_rate.engine.trades",
        "win_rate_positions": "win_rate.engine.positions",
    }
}
MEASURES = {
    "measures": [
        {"id": "win_rate.engine.trades", "family": "win_rate", "definition": "closed trades"},
        {"id": "win_rate.engine.positions", "family": "win_rate", "definition": "closed positions"},
    ]
}


class Client:
    """Answers by path (any other read answers empty, as the summary's advisory reads expect); records each call."""

    def __init__(self, answers: dict[str, Any]):
        self.answers = answers
        self.calls: list[str] = []

    def _answer(self, method: str, path: str) -> Any:
        self.calls.append(f"{method} {path}")
        return copy.deepcopy(self.answers.get(f"{method} {path}", {}))

    def get(self, path, headers=None, **params):
        return self._answer("GET", path)

    def post(self, path, json=None, headers=None, **params):
        return self._answer("POST", path)


def _summarize(state) -> tuple[dict, Client]:
    client = Client(
        {
            f"GET /v1/backtests/{RUN}": {
                "id": RUN,
                "status": "COMPLETED",
                "strategy_id": STRATEGY,
                "sequence_number": 3,
                "metrics": METRICS,
            },
            f"GET /v1/backtests/{RUN}/record": RECORD,
            "GET /v1/measures": MEASURES,
        }
    )
    with _toolsets.level1_context(state):
        env = summarize_tool.BACKTEST_SUMMARIZE.handler(
            {"backtest_id": RUN}, ToolContext(api_client=client)
        ).to_envelope()
    return env, client


def test_a_summary_serves_no_store_path_and_says_the_fee_share():
    env, _client = _summarize(ON)
    store = env["metrics_raw"]["store"]
    assert "root" not in store and "build_id" not in store, store
    assert store["coins"] == 362
    assert env["fee_share"]["line"].startswith("Fees took 5.97% of the gross profit"), env[
        "fee_share"
    ]
    # L1-05 (Q-10362): said once, in summary_metrics; metrics_raw keeps only what the summary does not say
    assert env["summary_metrics"]["fees_pct_of_net_profit"] == METRICS["fees_pct_of_net_profit"]
    assert "fees_pct_of_net_profit" not in env["metrics_raw"]


def test_a_summary_gives_each_definition_where_two_win_rates_meet():
    env, client = _summarize(ON)
    (line,) = env["measure_lines"]
    assert "win_rate.engine.trades: closed trades" in line
    assert "win_rate.engine.positions: closed positions" in line
    assert client.calls.count("GET /v1/measures") == 1


def test_off_a_summary_is_todays():
    env, client = _summarize(OFF)
    assert env["metrics_raw"]["store"] == STORE
    assert "fee_share" not in env and "measure_lines" not in env
    assert "GET /v1/measures" not in client.calls


def _strategy(state) -> dict:
    client = Client(
        {
            f"GET /v1/strategies/{STRATEGY}": {
                "id": STRATEGY,
                "name": "Momentum",
                "latest_backtest_metrics": METRICS,
            }
        }
    )
    with _toolsets.level1_context(state):
        return get_tool.STRATEGY_GET.handler(
            {"strategy_id": STRATEGY, "skip_readiness": True}, ToolContext(api_client=client)
        ).to_envelope()


def test_a_strategy_read_serves_no_store_path():
    metrics = _strategy(ON)["metadata"]["latest_backtest_metrics"]
    assert "root" not in metrics["store"] and "build_id" not in metrics["store"], metrics
    assert metrics["sharpe_ratio"] == 0.9


def test_off_a_strategy_read_is_todays():
    assert _strategy(OFF)["metadata"]["latest_backtest_metrics"]["store"] == STORE


# ── Lane R3b-E §2: a save of settings relays what it was built from and the books it left ─────────────────────


def test_a_save_of_settings_relays_built_from_and_the_books_it_left():
    from keel.tools.outcomes.strategy_compose import variation_block

    left = [
        {
            "deployment_id": "dep_a",
            "kind": "paper",
            "version": f"{STRATEGY}@2",
            "next": {"tool": "x"},
        }
    ]
    block = variation_block(
        {"ref": f"{STRATEGY}@3", "built_from": [f"{STRATEGY}@1"], "books_left": left}
    )
    assert block["built_from"] == [f"{STRATEGY}@1"] and block["books_left"] == left
    assert variation_block({"ref": f"{STRATEGY}@3", "books_left": []})["books_left"] == []
    # Control: an answer that carries neither (an older keel-api) gains neither key.
    bare = variation_block({"ref": f"{STRATEGY}@3"})
    assert "built_from" not in bare and "books_left" not in bare


# ── RW-2 (lane R3b-B §2.6): the run read asks keel-api to name a variation ─────────────────────────────────────


def _asked(state) -> dict:
    asked: dict = {}

    class Recording(Client):
        def get(self, path, headers=None, **params):
            if path == f"/v1/backtests/{RUN}":
                asked.update(params)
            return super().get(path, headers=headers, **params)

    client = Recording({f"GET /v1/backtests/{RUN}": {"id": RUN, "status": "COMPLETED"}})
    with _toolsets.level1_context(state):
        summarize_tool.BACKTEST_SUMMARIZE.handler(
            {"backtest_id": RUN}, ToolContext(api_client=client)
        )
    return asked


def test_the_run_read_asks_for_its_variation_where_variations_is_listed():
    with_variations = _toolsets.Level1State(on=True, capabilities=frozenset({"variations"}))
    assert _asked(with_variations) == {"include": "variation"}
    assert _asked(ON) == {}  # `variations` not listed: an older keel-api is asked nothing new
    assert _asked(OFF) == {}
