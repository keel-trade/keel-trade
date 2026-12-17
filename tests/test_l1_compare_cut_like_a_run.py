"""A comparison's tried and fee share blocks are cut as a run's answer cuts them (open list L1-13, F117; L2-26).

L2-26 cut a run's `tried` to its sentence, ref and configs (the breakdowns one `keel_find` tried read away, named in
`more`) and its fee share line to the gross share and what the net figure is. The compare served both blocks whole:
the breakdowns on every row and a line restating each number. `cut_like_a_run` applies the run's cut to each row.

Seed (reversed by reversing the edit): `cut_like_a_run` returning at once → both arms red; the no-block control green.
The compare-level arm is `tests/test_r3b_backtest_answers.py::test_a_compare_serves_no_store_path_and_says_each_fee_share`.
"""

from __future__ import annotations

from keel.tools.outcomes import _toolsets
from keel.tools.outcomes.backtest_compare import cut_like_a_run


ON = _toolsets.Level1State(on=True, capabilities=frozenset({"variations", "series"}))

TRIED = {
    "ref": "str_a@3",
    "sentence": "27 configs tried: 3 by you or your agent.",
    "by_source": {"you": 3, "keel": 24},
    "family": {"versions": [1, 2, 3]},
}


def test_tried_rows_keep_their_sentence_and_name_the_breakdown_read():
    extra = {"tried": [dict(TRIED)]}
    with _toolsets.level1_context(ON):
        cut_like_a_run(extra)
    (row,) = extra["tried"]
    assert row == {"ref": "str_a@3", "sentence": TRIED["sentence"]}
    (entry,) = extra["more"]
    assert entry["tool"] == "keel_find" and entry["args"] == {"question": "tried", "ref": "str_a@3"}


def test_fee_share_rows_say_the_gross_share_and_what_the_net_figure_is():
    row = {
        "backtest_id": "btr_a",
        "line": "Fees took 5.97% of the gross profit; fees_pct_of_net_profit 6.35% is fees over …",
        "fees_pct_of_gross_profit": 5.97,
        "fees_pct_of_net_profit": 6.35,
    }
    extra = {"fee_share_by_run": [row]}
    cut_like_a_run(extra)
    (out,) = extra["fee_share_by_run"]
    assert out["line"] == (
        "Fees took 5.97% of the gross profit (fees_pct_of_gross_profit); fees_pct_of_net_profit is fees over the "
        "profit left after them, not a share of it."
    )
    assert out["fees_pct_of_net_profit"] == 6.35 and out["backtest_id"] == "btr_a"


def test_CONTROL_an_answer_without_the_blocks_is_unchanged():
    extra = {"summary_text": "x"}
    cut_like_a_run(extra)
    assert extra == {"summary_text": "x"}
