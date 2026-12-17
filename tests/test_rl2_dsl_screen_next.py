"""L2-6 (T14): a saved screen or signal names the run that reads its values as ``next_call``.

W07 Opus built a signal as a strategy and a backtest: the save said in a sentence that a screen runs, while every
other save's field named ``keel_backtest_run``. With level 1 on, a saved screen carries
``next_call: keel_screener_run(strategy_id)``; off, the sentence alone, as today. A strategy save is untouched.
"""

from __future__ import annotations

from keel.tools.outcomes import _toolsets

from tests.test_strategy_view_screen import (  # noqa: F401
    SCREEN,
    SID,
    STRATEGY,
    _boot,
    _Client,
    _compose,
)


ON = _toolsets.Level1State(on=True, capabilities=frozenset())
OFF = _toolsets.LEVEL1_OFF


def _save(source: str, state) -> dict:
    with _toolsets.level1_context(state):
        return _compose({"source": source, "name": "N"}, _Client(source))


def test_a_saved_screen_names_its_run_as_the_next_call():
    env = _save(SCREEN, ON)
    assert env["next_call"]["tool"] == "keel_screener_run"
    assert env["next_call"]["args"] == {"strategy_id": SID}
    assert env["next"].startswith("This version of the screen has not run yet")


def test_off_the_screen_save_is_todays():
    env = _save(SCREEN, OFF)
    assert "next_call" not in env
    assert env["next"].startswith("This version of the screen has not run yet")


def test_a_strategy_save_names_no_screen_run():
    """The control."""
    env = _save(STRATEGY, ON)
    assert env.get("next_call", {}).get("tool") != "keel_screener_run"
