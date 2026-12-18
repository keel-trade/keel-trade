"""``recent_runs`` lists the user's own runs; the variation runs it leaves out are counted (Q-11063).

"Compare my last two backtests" took its ids from ``keel_strategy_get``'s ``recent_runs`` and drew a study's run of
nearby settings beside v1 and v2: a variation run records its base version's commit, so it read as one more "v1"
run. keel-api's listing marks it ``variation: true`` since release-v1.220 (D-03). With level 1 on, ``recent_runs``
leaves those rows out and ``recent_runs_left_out`` says how many, their ids and how one is read. A listing with no
mark, and level 1 off, give today's answer.

SEED (reversed, 2026-12-18): ``strategy_get.py`` as it was before Q-11063 -> the two filter arms red (the variation
rows are in ``recent_runs``, no ``recent_runs_left_out``); both controls and the fixture arm green.
"""

from __future__ import annotations

import pytest
from keel.tools.outcomes import _bootstrap, _toolsets

from tests.test_level1_strategy_tools import ON_FIND, Recorder, _run


_bootstrap()

SID = "str_01hzzzzzzzzzzzzzzzzzzzzzzz"
OFF = _toolsets.LEVEL1_OFF


def _row(run_id: str, minute: int, *, version: int, variation: bool = False) -> dict:
    row = {
        "id": run_id,
        "status": "completed",
        "sequence_number": version,
        "commit_message": f"v{version}",
        "start_date": "2025-01-01",
        "end_date": "2025-12-31",
        "completed_at": f"2026-12-17T21:{minute:02d}:00Z",
        "metrics": {"sharpe_ratio": 1.0},
    }
    if variation:
        row["variation"] = True
    return row


#: The prod order RC-A read (q12.sql): user runs at 21:01, 21:04 and 21:09, a variation at 21:03, the Check's
#: nearby runs at 20:49 (here 20 and 21 minutes past the hour, before every user run).
LISTING = [
    _row("btr_user_c", 9, version=2),
    _row("btr_user_b", 4, version=2),
    _row("btr_var_slow", 3, version=1, variation=True),
    _row("btr_user_a", 1, version=1),
    _row("btr_nearby_2x", 0, version=1, variation=True),
]


def _get(listing: list[dict], state) -> dict:
    client = Recorder(
        gets={
            f"/v1/strategies/{SID}": {"strategy_id": SID, "name": "x"},
            "/v1/backtests": {"data": listing, "pagination": {"next_cursor": None}},
        }
    )
    out = _run("keel_strategy_get", {"strategy_id": SID, "skip_readiness": True}, client, state)
    assert "/v1/backtests" in client.paths()  # non-vacuity: the listing was read
    return out


def test_the_listing_holds_both_kinds():
    """Non-vacuity on the fixture, which no seed moves: three own runs and two variation runs."""
    assert sum(1 for r in LISTING if r.get("variation")) == 2 and len(LISTING) == 5


def test_recent_runs_lists_the_users_own_runs():
    out = _get(LISTING, ON_FIND)
    assert [r["run_id"] for r in out["recent_runs"]] == ["btr_user_c", "btr_user_b", "btr_user_a"]


def test_the_left_out_variation_runs_are_counted_with_their_ids():
    out = _get(LISTING, ON_FIND)
    left = out["recent_runs_left_out"]
    assert left["count"] == 2 and left["run_ids"] == ["btr_var_slow", "btr_nearby_2x"]
    assert left["words"] == (
        "recent_runs lists this strategy's own runs. 2 of its last 5 runs ran varied settings (a study's nearby "
        "settings or a variation) and are left out; `keel_backtest_summarize` reads one by its run_id: "
        "btr_var_slow, btr_nearby_2x."
    )


def test_control_a_listing_with_no_variation_is_todays_answer():
    own = [r for r in LISTING if not r.get("variation")]
    on, off = _get(own, ON_FIND), _get(own, OFF)
    assert on["recent_runs"] == off["recent_runs"] and len(on["recent_runs"]) == 3
    assert "recent_runs_left_out" not in on


@pytest.mark.parametrize("state", [OFF])
def test_control_level1_off_keeps_todays_rows(state):
    out = _get(LISTING, state)
    assert [r["run_id"] for r in out["recent_runs"]] == [r["id"] for r in LISTING]
    assert "recent_runs_left_out" not in out


def test_the_text_block_says_the_left_out_runs():
    """On claude.ai the text block is all the model reads: the left-out runs ride a level 1 text line."""
    from keel.tools.outcomes import _channels

    out = _get(LISTING, ON_FIND)
    lines = _channels.level1_lines(out, "strategy")
    assert f"runs left out: {out['recent_runs_left_out']['words']}" in lines
