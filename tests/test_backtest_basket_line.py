"""The basket line and `window.full_basket` (founder ruling 2026-12-07).

The worker's `BASKET_PARTIAL` note rides `metrics.warnings`; `attach_run_facts` lifts it to `basket` (the note
plus `line`, the one line under the headline) and puts its `rerun` on the window object as `full_basket`, so an
agent can run the window where every market trades. Nothing is re-derived.

SEEDS (each reverted by reversing the edit):
* `basket_block` reads `full_share` as a percentage already (`f"{share}%"`): the late-listing arm reds on the
  `(last 40% of the run)` clause;
* `attach_run_facts` mutates `detail["window"]` in place instead of copying: `test_the_served_window_is_not_mutated`
  reds;
* drop the `basket` row from `_OPERATIONAL_FIELDS`: `test_operational_lines.py`'s `basket` appears-arm reds.
"""

from __future__ import annotations

from keel.tools.outcomes._backtest_view import attach_run_facts, basket_block
from keel.tools.outcomes._mcp_adapter import operational_lines


LATE = {
    "code": "BASKET_PARTIAL",
    "message": (
        "30 of 33 markets were tradable at the start; all 33 from Dec 23, 2025, the last 40% of this run. "
        "To test every market, run from Dec 23, 2025."
    ),
    "members": 33,
    "tradable_at_start": 30,
    "max_tradable": 33,
    "full_from": "2025-12-23T12:00:00+00:00",
    "full_share": 0.4,
    "best_window": {
        "start_date": "2025-12-23",
        "end_date": "2026-12-07",
        "tradable": 33,
        "share": 0.4,
    },
    "rerun": {"start_date": "2025-12-23", "end_date": "2026-12-07"},
}

NEVER = {
    "code": "BASKET_PARTIAL",
    "message": (
        "At most 32 of 33 markets were tradable at once (from Mar 2, 2025 to Dec 23, 2025, 30% of this run); "
        "2 stopped trading during it. To test the most markets together, run from Mar 2, 2025 to Dec 23, 2025."
    ),
    "members": 33,
    "tradable_at_start": 31,
    "max_tradable": 32,
    "full_from": None,
    "full_share": 0.0,
    "best_window": {
        "start_date": "2025-03-02",
        "end_date": "2025-12-23",
        "tradable": 32,
        "share": 0.3,
    },
    "rerun": {"start_date": "2025-03-02", "end_date": "2025-12-23"},
}

#: The staging run btr_01m98f81yn8pcx8wkhp7rp7q9t (30 crypto + xyz:NVDA, TSLA, GOLD, 1d, 2024-07-27..2026-12-07),
#: as the worker would note it from its recorded history starts: 14 members list after the first bar, GRAM last.
STAGING = {
    "code": "BASKET_PARTIAL",
    "message": (
        "19 of 33 markets were tradable at the start; all 33 from Jul 2, 2026, the last 18% of this run. "
        "To test every market, run from Jul 2, 2026."
    ),
    "members": 33,
    "tradable_at_start": 19,
    "max_tradable": 33,
    "full_from": "2026-07-02T12:00:00+00:00",
    "full_share": 0.1831,
    "best_window": {
        "start_date": "2026-07-02",
        "end_date": "2026-12-07",
        "tradable": 33,
        "share": 0.1831,
    },
    "rerun": {"start_date": "2026-07-02", "end_date": "2026-12-07"},
}

WINDOW = {
    "requested": {"start": None, "end": "2026-12-07"},
    "ran": {
        "start": "2024-07-27",
        "end_exclusive": "2026-12-07",
        "last_bar": "2026-12-06",
        "days": 863,
    },
    "rerun": {"start_date": "2024-07-27", "end_date": "2026-12-07"},
}


def detail(note: dict | None, *, window: dict | None = WINDOW) -> dict:
    metrics = {"sharpe_ratio": 1.7, "warnings": [note] if note else []}
    if note:
        metrics["warnings"].append(
            {"code": "SYMBOL_HISTORY_STARTS", "symbol": "xyz:GOLD", "message": "xyz:GOLD: …"}
        )
    out = {"id": "btr_x", "status": "completed", "metrics": metrics}
    if window is not None:
        out["window"] = window
    return out


def test_the_late_listing_line_reads_start_to_full_and_the_rerun():
    block = basket_block(detail(LATE)["metrics"])
    assert block["line"] == (
        "Basket: 30 → 33 of 33 markets tradable · all from Dec 23, 2025 (last 40% of the run) "
        "· rerun from 2025-12-23"
    )
    # The note's own fields ride verbatim beside the line.
    assert {k: block[k] for k in LATE} == LATE


def test_the_never_all_at_once_line_reads_the_peak_and_its_span():
    block = basket_block(detail(NEVER)["metrics"])
    assert block["line"] == (
        "Basket: at most 32 of 33 markets tradable at once · Mar 2, 2025 – Dec 23, 2025 (30% of the run) "
        "· rerun 2025-03-02 to 2025-12-23"
    )


def test_the_staging_runs_line():
    block = basket_block(detail(STAGING)["metrics"])
    assert block["line"] == (
        "Basket: 19 → 33 of 33 markets tradable · all from Jul 2, 2026 (last 18% of the run) "
        "· rerun from 2026-07-02"
    )


def test_attach_run_facts_lifts_the_block_and_sets_window_full_basket():
    extra: dict = {}
    attach_run_facts(extra, detail(LATE))
    assert extra["basket"]["line"].startswith("Basket: 30 → 33 of 33 markets tradable")
    assert extra["window"]["full_basket"] == {"start_date": "2025-12-23", "end_date": "2026-12-07"}
    # The served window's own fields are kept beside it.
    assert extra["window"]["ran"] == WINDOW["ran"] and extra["window"]["rerun"] == WINDOW["rerun"]
    # The text block: the basket line sits right under the window line (the one line under the headline).
    extra["exposure"] = {"line": "Held positions on 849 of 863 bars"}
    lines = operational_lines(
        {**extra, "view": {"kind": "backtest", "status": "completed", "markdown": "x"}}
    )
    labels = [line.split(":", 1)[0] for line in lines]
    assert labels.index("window") + 1 == labels.index("basket") == labels.index("exposure") - 1
    basket_line = next(line for line in lines if line.startswith("basket: "))
    assert basket_line == "basket: " + extra["basket"]["line"]


def test_the_served_window_is_not_mutated():
    d = detail(LATE)
    before = dict(d["window"])
    extra: dict = {}
    attach_run_facts(extra, d)
    assert d["window"] == before and "full_basket" not in d["window"]
    assert extra["window"] is not d["window"]


def test_a_run_without_the_note_carries_neither():
    """CONTROL + non-vacuity: a full basket (no note) and a run with other asset notes only."""
    extra: dict = {}
    attach_run_facts(extra, detail(None))
    assert "basket" not in extra and "full_basket" not in extra["window"]
    assert extra["window"] == WINDOW
    other = detail(None)
    other["metrics"]["warnings"] = [
        {"code": "SYMBOL_DELISTED", "symbol": "FTT", "message": "FTT: …"}
    ]
    assert basket_block(other["metrics"]) is None
    assert basket_block({"warnings": "not a list"}) is None and basket_block(None) is None
    # A still-running run says nothing about its basket yet.
    running = detail(LATE)
    running["status"] = "running"
    extra = {}
    attach_run_facts(extra, running)
    assert "basket" not in extra and "full_basket" not in extra["window"]


def test_a_note_without_a_rerun_window_is_not_lifted():
    broken = {**LATE}
    del broken["rerun"]
    assert basket_block({"warnings": [broken]}) is None


def test_without_a_served_window_full_basket_still_rides():
    extra: dict = {}
    attach_run_facts(extra, detail(LATE, window=None))
    assert extra["window"] == {
        "full_basket": {"start_date": "2025-12-23", "end_date": "2026-12-07"}
    }
