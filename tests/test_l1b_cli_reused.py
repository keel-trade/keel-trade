"""Lane L1B, D-04's CLI line (Q-2439): the CLI's backtest person view says an identical re-run was answered from the
stored run, in keel-api's words.

The MCP text block says it (``test_l1_backtest_reused``); the CLI's person view prints only the keys
``_cli_human.BACKTEST_PERSON_KEYS`` names, so a person at a terminal saw the stored run's id and no sentence.

Seed: ``"reused"`` taken off the list -> the reused arm red; the new-run control stays green.
"""

from __future__ import annotations

from keel.tools.outcomes import _toolsets
from keel.tools.outcomes._cli_human import backtest_view

from tests.test_l1_backtest_reused import REUSED, WORDS, _run


def test_the_cli_person_view_says_the_run_was_reused():
    env = _run(dict(REUSED), _toolsets.LEVEL1_OFF)
    lines = backtest_view(env)
    assert lines is not None
    assert any(WORDS in line for line in lines), lines


def test_CONTROL_a_new_run_prints_no_reused_line():
    env = _run({"id": "btr_new", "status": "queued", "strategy_id": "str_r"}, _toolsets.LEVEL1_OFF)
    lines = backtest_view(env) or []
    assert not any("reused" in line for line in lines), lines
