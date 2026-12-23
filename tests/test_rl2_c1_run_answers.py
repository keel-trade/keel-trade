"""Round L2, lane C1: the SDK's run and summarize answers (L2-21 to L2-30).

Source: ``projects/fable/quant-direction-and-plans/specs/_work/06-round-l2-plan.md`` §3.4. Each arm drives the real
handler over a recording client (no network). Every new key is level 1 only: each item has an off arm that asserts
today's answer. Each item's tests were seen red with its change reversed by edit, then green.

The channel rows for the new keys (``more``, ``funding_words``, ``activity``) are the integrator's (I-1): the partition
arms apply them here, as the plan's §5.1 asks, and ``handoffs/RL2-C1.md`` hands them on.
"""

from __future__ import annotations

import dataclasses
from typing import Any

from keel.tools.outcomes import _bootstrap, _channels, _toolsets


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES)
OFF = _toolsets.LEVEL1_OFF

#: The I-1 rows this lane hands the integrator, applied in the partition arms only.
NEW_BACKTEST_KEYS = frozenset({"more", "funding_words", "activity", "settings"})


def _with_rows(keys: frozenset[str] = NEW_BACKTEST_KEYS):
    spec = _channels.CHANNEL_MAP["backtest"]
    return dataclasses.replace(spec, level1_structured=spec.level1_structured | keys)


def _partitioned(env: dict) -> dict:
    """``env`` through the backtest kind's partition with the handed-on rows applied (the card moved off, as on
    the hosted server): what a model reads in structured content."""
    patched = _with_rows()
    saved = _channels.CHANNEL_MAP["backtest"]
    _channels.CHANNEL_MAP["backtest"] = patched
    try:
        assert not [
            p for p in _channels.unassigned_paths(env, "backtest") if p in NEW_BACKTEST_KEYS
        ]
        structured, _card = _channels.partition(env, "backtest", move_card=True)
    finally:
        _channels.CHANNEL_MAP["backtest"] = saved
    return structured


# ── L2-21 (A-9): a finished run offers its summarize in `more`, never as the next call ─────────────────────────


def test_a_finished_run_offers_its_summarize_in_more_and_names_no_next_call() -> None:
    """F-13: 3D-32 made every finished run's ``next_call`` its summarize; Opus follows a ``next_call`` (F-1), so a
    grid of 24 runs would read 24 summaries. The read stays one named call away, as an optional read."""
    from tests.test_r3b_backtest_answers import RUN, _finished_run_client, _run

    env = _run({"wait": True}, _finished_run_client(), ON)
    assert env["status"] == "completed"
    assert "next_call" not in env, env.get("next_call")
    (entry,) = [m for m in env["more"] if m["tool"] == "keel_backtest_summarize"]
    assert entry["args"] == {"backtest_id": RUN}
    # Every fact the 3D-32 reason named is still named (QD-94): what the read adds.
    for fact in ("P&L by source", "volatility", "the measure behind each number", "periods"):
        assert fact in entry["adds"], entry
    assert _partitioned(env)["more"] == env["more"]


def test_control_a_rule_that_sets_its_own_next_call_keeps_it_beside_more() -> None:
    """Other rules that set a ``next_call`` are unchanged (3D-16's pick-day call, from a variation's echo)."""
    from tests.test_r3b_backtest_answers import DETAIL, RUN, SOURCE, SUBMITTED, _run, _tolerant

    by = {"tool": "keel_backtest_run", "input": {"strategy_id": "str_x", "pick_day": "2025-04-22"}}
    applied = {
        "conditions_of": {
            "source": SOURCE,
            "groups": {
                "period": {"status": "copied"},
                "pick_day": {"status": "left_out", "by": by},
            },
        }
    }
    client = _tolerant(
        {
            "POST /v1/backtests": {**SUBMITTED, "applied": applied},
            f"GET /v1/backtests/{RUN}": {**DETAIL, "sequence_number": 3},
        }
    )
    env = _run({"wait": True, "conditions_of": SOURCE}, client, ON)
    assert env["next_call"]["tool"] == "keel_backtest_run"
    assert env["next_call"]["args"]["pick_day"] == "2025-04-22"
    assert any(m["tool"] == "keel_backtest_summarize" for m in env["more"])


def test_off_or_unfinished_a_run_carries_no_more() -> None:
    from tests.test_r3b_backtest_answers import _finished_run_client, _run

    off = _run({"wait": True}, _finished_run_client(), OFF)
    assert "more" not in off and "next_call" not in off
    unwaited = _run({"wait": False}, _finished_run_client(), ON)
    assert "more" not in unwaited and "next_call" not in unwaited


# ── L2-22 (T15, A-25): summarize names the by-coin and by-period reads, and says its trading days ─────────────


def _day(n: int) -> str:
    from datetime import date, timedelta

    return (date(2026, 11, 15) + timedelta(days=n)).isoformat()


#: W23's last month as its report read it (report-leg3.md): orders on 24 of 30 days, 78 orders. A day with no
#: order has zero turnover in the series (``utils/backtest_series.series``: traded value over cash, by day).
SERIES_30 = {
    "source": "kept",
    "first": _day(0),
    "last": _day(29),
    "count": 30,
    "next_start": None,
    "days": [{"day": _day(n), "turnover": (0.0 if n % 5 == 4 else 0.2)} for n in range(30)],
    "warmup": {"days_included": True, "traded_from": _day(0), "numbers": "counted"},
    "volatility": {"value": 0.3, "measure": "volatility.research.daily", "days": 30},
    "measures": {
        "volatility": "volatility.research.daily",
        "turnover": "turnover.engine.traded.day",
    },
}


def _summary_client(**answers: Any):
    from tests.test_r3b_backtest_answers import DETAIL, RUN, TRIED, W13_RECORD, _tolerant

    metrics = {**DETAIL["metrics"], "total_orders": 78}
    base = {
        f"GET /v1/backtests/{RUN}": {**DETAIL, "sequence_number": 3, "metrics": metrics},
        f"GET /v1/backtests/{RUN}/record": W13_RECORD,
        f"GET /v1/backtests/{RUN}/series": SERIES_30,
        "POST /v1/find": TRIED,
    }
    base.update(answers)
    return _tolerant(base)


def _summarize(args: dict, client, state=ON) -> dict:
    from keel.tools.outcomes import backtest_summarize as summarize_tool
    from keel.tools.outcomes._base import ToolContext

    from tests.test_r3b_backtest_answers import RUN

    with _toolsets.level1_context(state):
        return summarize_tool.BACKTEST_SUMMARIZE.handler(
            {"backtest_id": RUN, **args}, ToolContext(api_client=client)
        ).to_envelope()


def test_a_summary_offers_the_reads_by_coin_and_by_period() -> None:
    """W16 (all three tiers): the summary named neither the by-coin read nor the by-period one, and carried no
    ``next`` at all. Red before: no ``more``."""
    from tests.test_r3b_backtest_answers import RUN

    env = _summarize({}, _summary_client())
    more = {m["tool"] + ("/periods" if "periods" in m["args"] else ""): m for m in env["more"]}
    assert more["keel_backtest_positions"]["args"] == {"backtest_id": RUN}
    assert "by coin" in more["keel_backtest_positions"]["adds"]
    # Fix round 2 (skill test 2, W16): the totals read by coin rides the same entry as the month table.
    assert more["keel_backtest_summarize/periods"]["args"] == {
        "backtest_id": RUN,
        "series": "totals",
        "periods": "monthly",
    }
    assert "by month" in more["keel_backtest_summarize/periods"]["adds"]
    assert "P&L by coin" in more["keel_backtest_summarize/periods"]["adds"]
    assert "next_call" not in env
    assert _partitioned(env)["more"] == env["more"]


def _breakdown(env: dict) -> list[dict]:
    return [m for m in env["more"] if m["tool"] == "keel_backtest_summarize"]


def test_a_summary_that_asked_for_totals_offers_the_month_table_only() -> None:
    from tests.test_r3b_backtest_answers import RUN

    env = _summarize({"series": "totals"}, _summary_client())
    assert [m["args"] for m in _breakdown(env)] == [{"backtest_id": RUN, "periods": "monthly"}]


def test_a_summary_that_asked_for_the_month_table_offers_the_totals_only() -> None:
    from tests.test_r3b_backtest_answers import RUN

    env = _summarize({"periods": "monthly"}, _summary_client())
    [entry] = _breakdown(env)
    assert entry["args"] == {"backtest_id": RUN, "series": "totals"}
    assert "by month" not in entry["adds"]


def test_control_a_summary_that_asked_for_both_offers_no_breakdown() -> None:
    env = _summarize({"series": "totals", "periods": "monthly"}, _summary_client())
    assert not _breakdown(env)


def test_control_without_the_series_capability_the_entry_names_the_month_table_only() -> None:
    from tests.test_r3b_backtest_answers import RUN

    state = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES - {"series"})
    env = _summarize({}, _summary_client(), state)
    assert [m["args"] for m in _breakdown(env)] == [{"backtest_id": RUN, "periods": "monthly"}]


def test_a_summary_says_its_trading_days_and_orders_a_day() -> None:
    """W23 (A-25): the agent read a 113 KB whole-year series to count trading days. Red before: no
    ``activity``."""
    env = _summarize({}, _summary_client())
    activity = env["activity"]
    assert activity["line"] == "Orders on 24 of 30 days; 78 orders, 2.6 a day.", activity
    assert (activity["trading_days"], activity["days"], activity["orders"]) == (24, 30, 78)
    assert _partitioned(env)["activity"] == activity


def test_control_a_summary_whose_series_kept_no_turnover_says_orders_a_day_only() -> None:
    from tests.test_r3b_backtest_answers import RUN

    blind = {**SERIES_30, "days": [{"day": _day(n), "turnover": None} for n in range(30)]}
    env = _summarize({}, _summary_client(**{f"GET /v1/backtests/{RUN}/series": blind}))
    assert env["activity"]["line"] == "78 orders over 30 days, 2.6 a day.", env["activity"]
    assert "trading_days" not in env["activity"]


def test_control_a_summary_that_asked_for_periods_offers_no_periods_read() -> None:
    env = _summarize({"periods": "monthly"}, _summary_client())
    assert not [m for m in env["more"] if "periods" in m["args"]]


def test_off_a_summary_carries_neither_more_nor_activity() -> None:
    env = _summarize({}, _summary_client(), OFF)
    assert "more" not in env and "activity" not in env


# ── L2-23 (T16): an answer that holds a question a study answers names the study, in `more` ─────────────────────


def _research(served: bool):
    return _toolsets.research_served_context(served)


def test_a_finished_run_with_a_tried_count_offers_the_check_plan() -> None:
    """W28 Sonnet, W25 Opus, J06: the tried count and the cost block named no study, though a Check discounts the
    Sharpe for the tries and stresses the costs. Red before: no ``keel_research_plan`` entry in ``more``."""
    from tests.test_r3b_backtest_answers import STRATEGY, _finished_run_client, _run

    with _research(True):
        env = _run({"wait": True}, _finished_run_client(), ON)
    # agent-surface-quality (lane K2, spec 01 §4 K): this run is its strategy's first backtest, so the Check leads
    # the answer in `next`, in the same words, and leaves `more` (said once). A strategy run before keeps the entry
    # in `more` (tests/test_asq_k2_backtest_answers.py).
    said = env["next"]
    assert (
        f'keel_research_plan(template="check", subjects=["Strategy(\\"{STRATEGY}@3\\")"])' in said
    )
    assert "configs tried" in said and "costs" in said, said
    assert not [m for m in env["more"] if m["tool"] == "keel_research_plan"]
    assert "next_call" not in env


def test_a_summary_offers_the_check_plan_too() -> None:
    with _research(True):
        env = _summarize({}, _summary_client())
    assert [m["args"]["template"] for m in env["more"] if m["tool"] == "keel_research_plan"] == [
        "check"
    ]


def test_control_no_check_plan_where_research_is_not_served_or_for_a_variation() -> None:
    from tests.test_r3b_backtest_answers import RUN, _finished_run_client, _run

    with _research(False):
        env = _run({"wait": True}, _finished_run_client(), ON)
    assert not [m for m in env["more"] if m["tool"] == "keel_research_plan"]
    varied = _summary_client()
    detail = varied.answers[f"GET /v1/backtests/{RUN}"]
    varied.answers[f"GET /v1/backtests/{RUN}"] = {**detail, "variation": {"ref": "str_x@3{a=1}"}}
    with _research(True):
        env = _summarize({}, varied)
    assert not [m for m in env["more"] if m["tool"] == "keel_research_plan"]


def _positions_client(**extra: Any):
    from tests.test_r3b_backtest_answers import DETAIL, RUN, Client

    trades = {
        "job_id": RUN,
        "scope": None,
        "summary": {"round_trips": 12, "winners": 7, "losers": 5, "win_rate_pct": 58.3},
        "by_asset": [{"asset": "BTC", "pnl": 10.0}],
        "listed_round_trips": 12,
        "run_positions": 12,
        "funding": None,
        "funding_included": True,
    }
    answers = {
        f"GET /v1/backtests/{RUN}/trades": trades,
        f"GET /v1/backtests/{RUN}": {**DETAIL, "sequence_number": 3},
        "GET /v1/measures": {"measures": []},
    }
    answers.update(extra)
    return Client(answers)


def test_a_positions_summary_offers_the_entries_study() -> None:
    """J06 (all three): "what does price do after my entries" read the positions; the entries study answers it.
    Red before: the positions read carries no ``more``."""
    from tests.test_r3b_backtest_answers import STRATEGY, _positions

    with _research(True):
        env = _positions({}, _positions_client(), ON)
    (entries,) = env["more"]
    assert entries["tool"] == "keel_research_plan"
    assert entries["args"] == {"template": "entries", "subjects": [f'Strategy("{STRATEGY}@3")']}
    assert "entries and exits" in entries["adds"]


def test_control_a_positions_page_or_research_not_served_offers_nothing_and_reads_nothing_more() -> (
    None
):
    from tests.test_r3b_backtest_answers import RUN, _positions

    client = _positions_client()
    with _research(False):
        env = _positions({}, client, ON)
    assert "more" not in env and f"/v1/backtests/{RUN}" not in [p for _m, p, _ in client.calls]
    client = _positions_client()
    with _research(True):
        off = _positions({}, client, OFF)
    assert "more" not in off and f"/v1/backtests/{RUN}" not in [p for _m, p, _ in client.calls]


# ── L2-24 (T5): the funding figure says which way it went ──────────────────────────────────────────────────────


def _funded(cumulative: float):
    from tests.test_r3b_backtest_answers import _finished_with

    return _finished_with(
        {"sharpe_ratio": 1.1, "total_return": 12.0, "funding": {"cumulative_funding": cumulative}}
    )


def test_a_run_whose_carry_was_received_says_received_beside_the_figure() -> None:
    """J08 Haiku read ``metrics_raw.funding.cumulative_funding: -4777.88`` as a cost; the view's ``carry`` serves
    the same money with the other sign. Red before: no ``funding_words``."""
    from tests.test_r3b_backtest_answers import _run

    env = _run({"wait": True}, _funded(-4777.88), ON)
    words = env["funding_words"]
    assert words.startswith("Carry received $4,777.88:"), words
    assert "cumulative_funding is plus when carry was paid and minus when it was received" in words
    assert (
        env["metrics_raw"]["funding"]["cumulative_funding"] == -4777.88
    )  # the field stays as stored
    assert env["view"]["metrics"]["carry"] == 4777.88
    assert _partitioned(env)["funding_words"] == words


def test_a_summary_whose_carry_was_paid_says_paid() -> None:
    from tests.test_r3b_backtest_answers import RUN

    client = _summary_client()
    detail = client.answers[f"GET /v1/backtests/{RUN}"]
    metrics = {**detail["metrics"], "funding": {"cumulative_funding": 1456.52}}
    client.answers[f"GET /v1/backtests/{RUN}"] = {**detail, "metrics": metrics}
    assert _summarize({}, client)["funding_words"].startswith("Carry paid $1,456.52:")


def test_off_no_funding_words() -> None:
    from tests.test_r3b_backtest_answers import _run

    assert "funding_words" not in _run({"wait": True}, _funded(-4777.88), OFF)


# ── L2-25 (T39): saved cash reads as the saved default on the cost line ─────────────────────────────────────────


def test_a_run_on_saved_cash_does_not_say_set_for_this_run_capital() -> None:
    """The costs line said "(set for this run: capital)" where ``applied_line`` said "your saved cash, $25,000": the
    line read the saved costs and never the saved cash. Red before: "set for this run: capital"."""
    from tests.test_r3b_backtest_answers import SUBMITTED, Client, _run

    saved = {"cash": 25000.0, "words": "Default applied: your saved cash, $25,000."}
    submitted = {
        **SUBMITTED,
        "backtest_config": {"init_cash": 25000.0},
        "applied": {"defaults": saved},
    }
    line = _run({}, Client({"POST /v1/backtests": submitted}), ON)["cost_model"]["line"]
    assert "set for this run" not in line, line
    assert line.endswith("(your saved default: capital)"), line


def test_control_cash_sent_with_the_run_still_reads_set_for_this_run() -> None:
    from tests.test_r3b_backtest_answers import SUBMITTED, Client, _run

    submitted = {**SUBMITTED, "backtest_config": {"init_cash": 25000.0}}
    line = _run({"config": {"init_cash": 25000}}, Client({"POST /v1/backtests": submitted}), ON)[
        "cost_model"
    ]["line"]
    assert line.endswith("(set for this run: capital)"), line


# ── L2-26 (A-5): the run and summarize answers leave out restatements and internal hashes, keeping every fact ──


def _hash(tag: str) -> str:
    """A stand-in for one of the service's identity hashes (``r1-`` and 64 hex characters), as long as the real."""
    return "r1-" + (tag * 64)[:64]


_PARTS = ("clock", "instruments", "data", "rule", "combination", "sizing")
_W29_COINS = ["ASTER", "BTC", "ETH", "FARTCOIN", "HYPE", "PUMP", "SOL", "XPL", "XRP", "ZEC"]


def _w29_variation(strategy: str) -> dict:
    """The shape of W29 Opus's variation run (``W29-hosted-free-noskill-opus-m1/answers/05-keel_backtest_run.json``):
    three coin-rule settings, all carried, the full identity, the coins picked and resolved. Ids and hashes are
    stand-ins of the same lengths."""
    changes = [
        ("universe.mode", "Mode (the strategy's coins)", "mode", "manual", "top_volume", True),
        ("universe.top_n", "Top n (the strategy's coins)", "top_n", None, 10, False),
        ("universe.lookback", "Lookback (the strategy's coins)", "lookback", None, "30d", False),
    ]
    words = [
        f"{name}: {'not set' if old is None else old} → {new}"
        for _a, name, _p, old, new, _w in changes
    ]
    return {
        "base": {
            "ref": f"{strategy}@4",
            "strategy_id": strategy,
            "version": 4,
            "commit_id": "cmt_01base",
        },
        "ref": f'{strategy}@4{{universe.lookback="30d",universe.mode="top_volume",universe.top_n=10}}',
        "applied": {
            "universe.mode": "top_volume",
            "universe.top_n": 10,
            "universe.lookback": "30d",
        },
        "settings": [
            {"named": a, "address": a, "status": "carried", "value": new, "source": "set"}
            for a, _n, _p, _o, new, _w in changes
        ],
        "changes": [
            {
                "address": a,
                "setting": name,
                "class": "coin_rule",
                "part": "instruments",
                "component": None,
                "param": param,
                "from": old,
                "to": new,
                "written": written,
                "words": w,
            }
            for (a, name, param, old, new, written), w in zip(changes, words, strict=True)
        ],
        "description": "; ".join(words),
        "unchanged": False,
        "source_hash": "6" * 64,
        "program": "f" * 64,
        "identity": {
            "config_identity": _hash("5"),
            "computation": _hash("5"),
            "form": _hash("3"),
            "shape": _hash("2"),
            "parts": {
                p: {k: _hash(p[0]) for k in ("computation", "form", "shape")} for p in _PARTS
            },
        },
        "same_config_as_base": False,
        "blob_id": "blb_01aaaaaaaaaaaaaaaaaaaaaaaa",
        "pick_day": {
            "asked": "2025-12-01",
            "applied": "2025-12-01T00:00:00+00:00",
            "earliest": "2025-04-22",
        },
        "coins": {
            "names": list(_W29_COINS),
            "count": 10,
            "picked_at": "2025-12-01T00:00:00+00:00",
            "rule": {
                "lookback": "30d",
                "market": "perp",
                "mode": "top_volume",
                "symbols": ["BTC", "ETH", "SOL"],
            },
        },
        "universe_resolution": {
            "refreshed": True,
            "resolved_count": 10,
            "resolved": list(_W29_COINS),
            "dropped": [],
            "note": None,
        },
    }


#: W29's run record read (its ``conditions`` as served): the service's paragraph and the fields behind it.
W29_WORDS = (
    "Asked for 2025-12-01 to 2026-12-15; the engine was given 2025-12-01 to 2026-12-15 and covered 2025-12-01 to "
    "2026-12-14 (379 days with a bar) on the 1d clock. The end, 2026-12-15, is not included: the last day covered is "
    "2026-12-14. No history was read before the first day: the window (379 days) is at least the 365 days the history "
    "rule reads, so every lookback starts with no history. First position 2026-01-20. Its headline numbers have the "
    "warm-up bars counted. 10 coins in the run, picked 2025-12-01T00:00:00+00:00 (top_volume). Fees 0.00045 and "
    "slippage 0.00045 a fill, funding platform, delay no delay; cash $10,000, margin cap 20 (the ceiling allowed, not "
    "the leverage used). Leverage used: 1.05x gross on average, at most 1.29x, on the bars that held a position."
)
W29_RECORD = {
    "source": "recorded",
    "not_recorded": [],
    "words": W29_WORDS,
    "requested": {"start": "2025-12-01", "end": "2026-12-15", "start_moved": None},
    "build": {
        "source_hash": "6" * 64,
        "data_fingerprint": "d" * 64,
        "engine_identity": "sha256:" + "5" * 64,
        "image_tag": "dev-0000000",
    },
    "record": {
        "conditions": {
            "market": {"pick_day": "2025-12-01T00:00:00+00:00"},
            "frictions": {
                "fees": 0.00045,
                "funding": "platform",
                "slippage": 0.00045,
                "delay_bars": 0,
            },
            "capital": {
                "leverage": 20,
                "init_cash": 10000,
                "leverage_is": "margin ceiling allowed, not leverage used",
            },
        },
        "coverage": {
            "days": {"count": 379, "first": "2025-12-01", "last": "2026-12-14"},
            "coins": {"in_run": list(_W29_COINS)},
            "traded_from": "2025-12-02T00:00:00+00:00",
            "start_moved": [],
        },
        "output_hash": "o1:" + "f" * 64,
    },
}
W29_TRIED = {
    "question": "tried",
    "tried": {
        "sentence": (
            "5 configs tried, by you or your agent. Across your account: 5 configs tried. Tried elsewhere: unknown."
        ),
        "family": {
            "family": "fam:str_01cccccccccccccccccccccccc",
            "ledger": 0,
            "backtests": 5,
            "backtest_configs": 5,
            "uncounted_configs": 5,
            "uncounted_runs": 5,
            "configs": 5,
            "by": {"person": 5, "keel_grid": 0, "source": 0, "old_rule": 0},
        },
        "account": {
            "configs": 5,
            "backtests": 5,
            "backtest_configs": 5,
            "study_rows": 0,
            "by": {"person": 5, "keel_grid": 0, "source": 0, "old_rule": 0},
        },
        "elsewhere": "unknown",
        "rule": "level1",
    },
    "frozen": None,
}
W29_APPLIED = {
    "conditions_of": {
        "source": "btr_01bbbbbbbbbbbbbbbbbbbbbbbb",
        "groups": {
            "period": {"status": "copied", "start_date": "2025-12-01", "end_date": "2026-12-15"},
            "pick_day": {"status": "left_out", "why": "a variation's pick day is its own"},
            "frictions": {
                "status": "copied",
                "fees": 0.00045,
                "slippage": 0.00045,
                "defaulted": [],
            },
            "cash": {"status": "copied", "init_cash": 10000, "leverage": 20, "defaulted": []},
        },
    }
}


def _w29_client():
    from tests.test_r3b_backtest_answers import DETAIL, RUN, STRATEGY, SUBMITTED, _tolerant

    variation = _w29_variation(STRATEGY)
    submitted = {**SUBMITTED, "sequence_number": 4, "variation": variation, "applied": W29_APPLIED}
    return _tolerant(
        {
            "POST /v1/backtests/variations": submitted,
            f"GET /v1/backtests/{RUN}": {**DETAIL, "sequence_number": 4},
            f"GET /v1/backtests/{RUN}/record": W29_RECORD,
            "POST /v1/find": W29_TRIED,
        }
    )


def _w29_run(state=ON, *, trimmed: bool = True) -> dict:
    """W29's run re-served: the variation on another run's conditions, waited. ``trimmed=False`` serves it with
    the cut reversed (the comparison base, today's answer at level 1)."""
    from keel.tools.outcomes import _backtest_view

    from tests.test_r3b_backtest_answers import SOURCE, _run

    args = {
        "wait": True,
        "conditions_of": SOURCE,
        "set": {"universe.mode": "top_volume", "universe.top_n": 10, "universe.lookback": "30d"},
    }
    if trimmed:
        return _run(args, _w29_client(), state)
    real = _backtest_view.without_restatements
    _backtest_view.without_restatements = lambda envelope: envelope
    try:
        return _run(args, _w29_client(), state)
    finally:
        _backtest_view.without_restatements = real


def _size(env: dict) -> int:
    import json

    return len(json.dumps(env, separators=(",", ":"), ensure_ascii=False, default=str))


def test_w29s_run_answer_is_at_least_3500_characters_smaller_and_keeps_every_fact() -> None:
    """A-5 (F-11): about 4,100 characters of every level 1 run answer restated another key or was an internal
    hash. Red before: the two answers are the same size."""
    before, after = _w29_run(trimmed=False), _w29_run()
    assert _size(before) - _size(after) >= 3500, (_size(before), _size(after))

    # What left: the internals, and the copies of what another key says.
    kept, was = after["variation"], before["variation"]
    assert kept["identity"] == {"config_identity": was["identity"]["config_identity"]}
    assert "settings" not in kept  # every setting carried: each is in `applied` and `changes`
    assert [sorted(c) for c in kept["changes"]] == [["address", "from", "to", "words"]] * 3
    assert "names" not in kept["coins"] and "resolved" not in kept["universe_resolution"]
    conditions = after["conditions"]
    assert not {"line", "build", "output_hash"} & set(conditions), sorted(conditions)
    assert sorted(after["tried"]) == ["configs", "ref", "sentence"]

    # Every fact stays where the model reads it, or one named read away (QD-94).
    for old, new in zip(was["changes"], kept["changes"], strict=True):
        assert {k: old[k] for k in ("address", "from", "to", "words")} == new
    for key in (
        "ref",
        "base",
        "applied",
        "description",
        "pick_day",
    ):
        assert kept[key] == was[key], key
    # F118 (open list L1-40, Q-10235): the internal copies leave; nothing reads them.
    assert not {"source_hash", "program", "blob_id"} & set(kept), sorted(kept)
    assert {k: v for k, v in was["coins"].items() if k != "names"} == kept["coins"]
    assert was["coins"]["names"] == conditions["coins"]["names"] == _W29_COINS
    assert was["universe_resolution"]["resolved"] == conditions["coins"]["names"]
    assert conditions["words"] == W29_WORDS and conditions["first_trading_day_line"]
    assert (
        conditions["capital"]["leverage_is"] == "margin ceiling allowed, not leverage used"
    )  # 3C-1
    assert "every lookback starts with no history" in conditions["words"]  # 3C-2
    assert "the last day covered is 2026-12-14" in conditions["words"]  # 3C-5
    assert (
        after["tried"]["sentence"] == before["tried"]["sentence"] and after["tried"]["configs"] == 5
    )
    (breakdown,) = [m for m in after["more"] if m["tool"] == "keel_find"]
    assert breakdown["args"] == {"question": "tried", "ref": before["tried"]["ref"]}
    assert after["applied_line"] == before["applied_line"] and after["applied"] == before["applied"]
    # Not vacuous: today's answer carried each block cut.
    assert len(was["identity"]["parts"]) == 6 and len(was["settings"]) == 3
    assert {"line", "build", "output_hash"} <= set(before["conditions"])


def test_control_a_setting_not_carried_stays_and_coins_that_differ_stay() -> None:
    from keel.tools.outcomes._backtest_view import without_restatements

    env = _w29_run(trimmed=False)
    env["variation"]["settings"][1]["status"] = "dropped"
    env["variation"]["coins"]["names"] = _W29_COINS[:9]
    with _toolsets.level1_context(ON):
        out = without_restatements(env)
    assert [s["address"] for s in out["variation"]["settings"]] == ["universe.top_n"]
    assert out["variation"]["coins"]["names"] == _W29_COINS[:9]


def test_off_the_cut_changes_nothing() -> None:
    from keel.tools.outcomes._backtest_view import without_restatements

    env = _w29_run(trimmed=False)
    with _toolsets.level1_context(OFF):
        assert without_restatements(env) == env


# ── L2-27 (A-6): measure_lines says how each pair differs in a clause, and names the read that defines them ─────

#: The definitions ``GET /v1/measures`` serves for the ids a summarize meets (``research.measures``, as served on
#: staging; the D1 Opus summarize's ``measure_lines`` carried these four families at 2,367 characters).
SERVED_DEFINITIONS = {
    "sharpe.engine.window": (
        "a backtest's bar returns, the first measured from starting cash; every bar of the window, warm-up bars "
        "included; mean over sample standard deviation, times the root of the bars in a 365-day year."
    ),
    "sharpe.engine.active": (
        "a backtest's bar returns; the bars from the first produced weight on, so warm-up bars are left out; mean "
        "over sample standard deviation, times the root of the bars in a 365-day year."
    ),
    "turnover.engine.traded": (
        "a backtest's traded notional, every order's size times its price, over starting cash; every order of the "
        "whole window, as one total and not a figure a day; not annualised."
    ),
    "turnover.engine.traded.day": (
        "a backtest's traded notional, every order's size times its price, over starting cash; a study's map serves "
        "a whole run's figure the same way (research.steps.run:_traded_turnover); divided by the covered days of the "
        "stretch read, and over a whole run it is turnover.engine.traded a day; not annualised."
    ),
    "count.engine.trades": (
        "a backtest's trades: each order that reduces or closes a position, plus one for each position still open "
        "at the end; the whole window; not annualised."
    ),
    "count.engine.closed_trades": (
        "a backtest's closed trades: each order that reduces or closes a position; the whole window; not annualised."
    ),
    "count.engine.positions": (
        "a backtest's positions, each from flat to held and back to flat or to the other side: the closed ones plus "
        "those still open at the end; the whole window; not annualised."
    ),
    "count.engine.open_at_end": (
        "a backtest's positions still open at its last bar; each is also one open trade, so it is the part of the "
        "trades and of the positions that no win rate counts; the last bar of the window; not annualised."
    ),
    "win_rate.engine.trades": (
        "a backtest's closed TRADES, each order that reduces or closes a position: those with a profit after fees, "
        "over all of them; the whole window (a position still open at the end is not counted); not annualised."
    ),
    "win_rate.engine.positions": (
        "a backtest's closed POSITIONS, each from flat to held and back: those with a profit after fees, over all "
        "of them; the whole window (a position still open at the end is not counted); not annualised."
    ),
}
STORED_IDS = {
    "sharpe_ratio": "sharpe.engine.window",
    "sharpe_ratio_active": "sharpe.engine.active",
    "turnover": "turnover.engine.traded",
    "total_trades": "count.engine.trades",
    "closed_trades": "count.engine.closed_trades",
    "positions": "count.engine.positions",
    "open_trades": "count.engine.open_at_end",
    "win_rate": "win_rate.engine.trades",
    "position_win_rate": "win_rate.engine.positions",
}
MEASURES_READ = 'keel_find(question="measures")'


def _measured_summary(args: dict | None = None) -> dict:
    from tests.test_r3b_backtest_answers import RUN, W13_RECORD

    rows = [
        {"id": i, "family": i.split(".")[0], "definition": d} for i, d in SERVED_DEFINITIONS.items()
    ]
    client = _summary_client(
        **{
            f"GET /v1/backtests/{RUN}/record": {**W13_RECORD, "measures": STORED_IDS},
            "GET /v1/measures": {"measures": rows},
        }
    )
    return _summarize(args or {}, client)


def test_a_summary_says_how_each_pair_differs_in_under_600_characters() -> None:
    """F-12: ``measure_lines`` was 2,380 characters of definitions on every summarize (28 of 28). Red before: the
    lines are the whole definitions, over 2,000 characters."""
    lines = _measured_summary()["measure_lines"]
    said = " ".join(lines)
    assert len(said) < 600, (len(said), said)
    assert said.endswith(f"Each id is defined by {MEASURES_READ}."), said
    assert (
        "sharpe.engine.window counts every bar of the window; sharpe.engine.active counts the bars from the first "
        "produced weight on." in said
    ), said
    assert (
        "win_rate.engine.trades reads TRADES; win_rate.engine.positions reads POSITIONS" in said
    ), said
    for measure in STORED_IDS.values():
        if (
            measure != "turnover.engine.traded"
        ):  # alone in its family here: the series is not served
            assert measure in said, measure
    assert "research.steps" not in said  # the code path stays in the definition, one read away


def test_control_a_summary_that_serves_its_series_says_the_turnover_pair_too() -> None:
    said = " ".join(_measured_summary({"series": "daily"})["measure_lines"])
    assert "turnover.engine.traded counts every order of the whole window" in said, said
    assert (
        "turnover.engine.traded.day counts divided by the covered days of the stretch read" in said
    ), said


# ── L2-28 (T12, A-10): the repeat line says what matched, and "repeats" only where the days covered match ──────


def _repeat_line(repeat: dict, *, variation: bool = False) -> str:
    from keel.tools.outcomes.backtest_run import repeat_fields

    sub = {"repeat_of": repeat, **({"variation": {"ref": "str_x@2{a=1}"}} if variation else {})}
    with _toolsets.level1_context(ON):
        return repeat_fields(sub)["repeat_of"]["line"]


def test_a_repeat_on_the_window_asked_does_not_say_repeats() -> None:
    """W35 Opus: a ``continue_of`` run that added the Dec 14 bar read "This run spent one backtest and repeats it".
    keel-api grades it ``same_asked`` now (lane B1, L2-13). Red before: the line says "repeats it" whatever the
    grade."""
    line = _repeat_line(
        {"ref": "btr_first", "at": "2026-12-14T10:00:00+00:00", "grade": "same_asked"}
    )
    assert "repeats" not in line, line
    assert line == (
        "Same version, window asked and costs as btr_first (2026-12-14 10:00 UTC); this run spent one backtest."
    )
    varied = _repeat_line({"ref": "btr_first", "grade": "same_asked"}, variation=True)
    assert varied == (
        "Same variation, window asked and costs as btr_first; this run spent one backtest."
    )


def test_control_a_repeat_graded_same_or_with_no_grade_still_says_it_repeats() -> None:
    """``same`` (the days covered match too), or no ``grade`` from an older keel-api, keeps today's line (lane B1's
    rule, handoffs/RL2-B1.md §4)."""
    today = (
        "This version already has a result on these conditions (btr_first). This run spent one backtest and "
        "repeats it."
    )
    assert (
        _repeat_line({"ref": "btr_first", "at": "2026-12-14T10:00:00+00:00", "grade": "same"})
        == today
    )
    assert _repeat_line({"ref": "btr_first", "at": "2026-12-14T10:00:00+00:00"}) == today


# ── L2-29 (T9): a variation refusal's `by` becomes the next call ─────────────────────────────────────────────────


def _refused(code: str, by: dict | None) -> Exception:
    import pytest
    from keel.errors import KeelError, ValidationError

    from tests.test_r3b_backtest_answers import Client, _run

    refusal = ValidationError("Refused.")
    refusal.detail = {"code": code, **({"by": by} if by is not None else {})}
    with pytest.raises(KeelError) as raised:
        _run(
            {"set": {"step[2].period": 14}}, Client({"POST /v1/backtests/variations": refusal}), ON
        )
    return raised.value


def test_variation_refusals_with_a_by_name_it_as_the_next_call() -> None:
    """Lane B1 serves ``by`` on ``VARIATION_RUN_UNCHANGED`` (L2-12: the run of the version itself) and on
    ``VARIATION_RUN_COINS_MISSING`` (L2-14); the SDK filled a refusal's next call from ``by`` for two codes only,
    so neither reached (W18 Opus read an HTTP route instead). Red before: no recovery tool."""
    from tests.test_r3b_backtest_answers import STRATEGY

    for code in ("VARIATION_RUN_UNCHANGED", "VARIATION_RUN_COINS_MISSING"):
        by = {"tool": "keel_backtest_run", "input": {"strategy_id": STRATEGY, "commit_id": "cmt_x"}}
        refused = _refused(code, by)
        assert refused.recovery_tool == "keel_backtest_run", code
        assert refused.recovery_tool_args == by["input"], code


def test_control_a_variation_refusal_with_no_by_names_no_call() -> None:
    assert _refused("VARIATION_RUN_UNCHANGED", None).recovery_tool is None


# ── L2-30 (T19, A-7): a daily series is paged by size, so the answer stays under the host's cut ─────────────────


def _daily(n_days: int, *, start: str = "2024-12-01") -> dict:
    """A ``GET /series`` answer of ``n_days`` days, each row the shape keel-api serves (``utils/backtest_series``)."""
    from datetime import date, timedelta

    first = date.fromisoformat(start)
    rows = [
        {
            "day": (first + timedelta(days=n)).isoformat(),
            "equity": 10000.0 + n * 1.2345678,
            "return": 0.00012345678,
            "pnl": 1.2345678,
            "exposure": 0.98765432,
            "net_exposure": 0.12345678,
            "price": 1.1111111,
            "funding": -0.0123456,
            "cost": 0.0456789,
            "turnover": 0.0234567,
            "gap_days": 0,
        }
        for n in range(n_days)
    ]
    return {
        "source": "kept",
        "first": rows[0]["day"],
        "last": rows[-1]["day"],
        "count": n_days,
        "next_start": None,
        "days": rows,
        "warmup": {"days_included": True, "traded_from": rows[0]["day"], "numbers": "counted"},
        "volatility": {"value": 0.4, "measure": "volatility.research.daily", "days": n_days},
        "measures": {
            "volatility": "volatility.research.daily",
            "turnover": "turnover.engine.traded.day",
        },
        "funding_basis": "split",
        "not_kept": [],
    }


def test_a_two_year_daily_summary_is_paged_under_the_bound() -> None:
    """W17 Opus: ``summarize(series="daily")`` answered 149 KB on hosted and the host cut it whole. Red before: the
    answer is over 60,000 characters and carries no page."""
    from tests.test_r3b_backtest_answers import RUN

    served = _daily(730)
    env = _summarize(
        {"series": "daily"}, _summary_client(**{f"GET /v1/backtests/{RUN}/series": served})
    )
    assert _size(env) < 60_000, _size(env)
    series = env["series"]
    kept = series["days"]
    assert 30 < len(kept) < 730 and kept == served["days"][: len(kept)]
    nxt = served["days"][len(kept)]["day"]
    assert series["next_start"] == nxt and series["count"] == len(kept)
    assert series["page"] == (
        f"Days {kept[0]['day']} to {kept[-1]['day']} of 730; the next page starts at {nxt}: the same call with "
        f"start={nxt}."
    )


def test_control_a_90_day_daily_summary_is_todays() -> None:
    from tests.test_r3b_backtest_answers import RUN

    served = _daily(90)
    env = _summarize(
        {"series": "daily"}, _summary_client(**{f"GET /v1/backtests/{RUN}/series": served})
    )
    assert env["series"]["days"] == served["days"] and "page" not in env["series"]
    assert env["series"]["next_start"] is None


def test_off_nothing_is_paged() -> None:
    from keel.tools.outcomes import _backtest_view
    from keel.tools.outcomes._base import OutcomeResult

    result = OutcomeResult(run_id="btr_x", extra={"series": _daily(730)})
    with _toolsets.level1_context(OFF):
        _backtest_view.page_series_to_fit(result)
    assert len(result.extra["series"]["days"]) == 730


def test_the_series_input_says_it_is_paged_in_fewer_characters() -> None:
    from keel.tools.outcomes import backtest_summarize

    text = backtest_summarize.SERIES_PARAM_TEXT
    assert "4,000" not in text and "paged by days" in text
    assert len(text) < 378  # the description before L2-30 (QD-85: no characters added)


# ── L2-90 (A-19), C1's call: a finished run of a version carries that version's settings ────────────────────────

ADDRESS_PAGE = {
    "data": [
        {"address": "universe.top_n", "value": 30, "label": "Coins by volume", "settable": True},
        {"address": "pipeline.step[1].period", "value": 8, "label": "ROC period", "settable": True},
    ],
    "rows_total": 2,
}


def test_a_finished_run_of_a_version_carries_its_settings() -> None:
    """A-19: agents read the 35 to 47 KB strategy to find ``step[i].param`` before a ``set`` (W17's flip). The
    plan's L2-90 pairs C3's helper with one call here. Red before: no ``settings`` on the run."""
    from tests.test_r3b_backtest_answers import STRATEGY, _finished_run_client, _run

    client = _finished_run_client()
    client.answers["GET /v1/research/addresses"] = ADDRESS_PAGE
    with _research(True):
        env = _run({"wait": True}, client, ON)
    assert env["settings"]["lines"] == [
        "universe.top_n = 30 (Coins by volume)",
        "pipeline.step[1].period = 8 (ROC period)",
    ]
    asked = [p for _m, path, p in client.calls if path == "/v1/research/addresses"]
    assert asked == [{"subject": f'Strategy("{STRATEGY}@3")', "limit": 60}]
    assert _partitioned(env)["settings"] == env["settings"]


def test_control_no_settings_read_off_unfinished_or_where_research_is_not_served() -> None:
    from tests.test_r3b_backtest_answers import _finished_run_client, _run

    for state, served, wait in ((OFF, True, True), (ON, False, True), (ON, True, False)):
        client = _finished_run_client()
        client.answers["GET /v1/research/addresses"] = ADDRESS_PAGE
        with _research(served):
            env = _run({"wait": wait}, client, state)
        assert "settings" not in env, (state, served, wait)
        assert "/v1/research/addresses" not in [path for _m, path, _p in client.calls]
