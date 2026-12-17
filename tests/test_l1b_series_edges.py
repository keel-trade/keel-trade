"""Lane L1B, L1-33 (F133, R3b-int:206; Q-10236): ``keel_series``'s edges.

* A weights block's own bound (92 days a read) names its next day in ``next``, not only the days' bound.
* ``next`` keeps the asked ``include``, as the pager's reads do.
* A read whose ``start`` is on or before the first day after warm-up says its first day held (only a read with no
  start did).
* Totals over runs of different days say so, each with its stretch.

Seeds (each applied by an exact edit, reversed): the weights' next day not read (``if isinstance(weights, dict) and
weights.get("next_start"):`` -> ``if False:``) reds the weights arm; ``_next_call`` in its old form (no include) reds
the include arm; the start rule back to ``if start:`` reds the held arm; ``_stretches_differ`` returning None reds the
totals arm. The controls (a start after the first day; totals over one stretch) stay green.
"""

from __future__ import annotations

from keel.tools.outcomes import series as series_tool
from tests.test_rl2_c5_series_compare import RUNS, Client, _client, _rows, _series


def _answer(next_start=None, weights_next=None) -> dict:
    out: dict = {"days": [], "next_start": next_start}
    if weights_next is not None:
        out["weights"] = {"days": [], "next_start": weights_next}
    return out


def test_the_weights_bound_names_its_next_day():
    call = series_tool._next_call([RUNS[0]], {"include": ["weights"]}, [_answer(None, "2025-04-03")])
    assert call == f"keel_series ids=['{RUNS[0]}'] read=daily start=2025-04-03 include=['weights']", call


def test_next_keeps_the_asked_include_and_the_earliest_day():
    call = series_tool._next_call(
        RUNS[:2], {"include": ["by_coin"], "end": "2026-01-01"}, [_answer("2025-09-01"), _answer("2025-07-01")]
    )
    assert call == (
        f"keel_series ids={RUNS[:2]} read=daily start=2025-07-01 end=2026-01-01 include=['by_coin']"
    ), call


def test_a_read_from_the_first_day_says_its_first_day_held():
    rows = _rows("2025-01-01", 40, 0)
    client = _client({RUNS[0]: rows})
    env = _series({"ids": [RUNS[0]], "start": "2025-01-01", "end": "2025-02-09"}, client)
    assert "first day held 2025-01-01" in env["summary"], env["summary"]


def test_control_a_read_from_a_later_day_does_not_say_it():
    rows = _rows("2025-01-01", 40, 0)
    client = _client({RUNS[0]: rows})
    env = _series({"ids": [RUNS[0]], "start": "2025-01-10", "end": "2025-02-09"}, client)
    assert "first day held" not in env["summary"], env["summary"]


def _totals(start: str, end: str, days: int) -> dict:
    return {
        "stretch": {"start": start, "end": end, "days": days},
        "whole": {"pnl": 10.0, "return": 0.01},
        "by_source": {"price": 12.0, "funding": 1.0, "fees": 0.5, "slippage": 0.5},
    }


def test_totals_over_different_days_say_so():
    client = Client(
        {
            f"GET /v1/backtests/{RUNS[0]}/totals": _totals("2025-01-01", "2025-12-31", 365),
            f"GET /v1/backtests/{RUNS[1]}/totals": _totals("2025-06-01", "2025-12-31", 214),
        }
    )
    env = _series({"ids": RUNS[:2], "read": "totals"}, client)
    assert "These totals cover different days" in env["summary"], env["summary"]
    assert f"{RUNS[1]} 2025-06-01 to 2025-12-31" in env["summary"]


def test_control_totals_over_one_stretch_say_nothing_more():
    client = Client({f"GET /v1/backtests/{r}/totals": _totals("2025-01-01", "2025-12-31", 365) for r in RUNS[:2]})
    env = _series({"ids": RUNS[:2], "read": "totals"}, client)
    assert "different days" not in env["summary"]
