"""Q-9731 (W09-w2 `16`): with level 1 on, the market-state library line says how a signal study takes a state.

The line says "A signal study takes none" (an add makes a Compare of signals, Q-9643), which is true of an add. W09
had planned ``RankIC(regime=...)`` in a signal study (spec 01 T12, level 1), read that line, and concluded the split
was never computed. The line now also says RankIC's ``regime=`` splits a signal's ranking skill and the part it is
read as.

SEED (reversed by reversing the edit): ``_state_split_line`` returning "" -> the level 1 arm red. Controls: level 1
off reads today's line (``test_r3e_research_lines`` pins it word for word); the benchmark line never carries it.
"""

from __future__ import annotations

from keel.tools.outcomes import _toolsets
from tests.test_r3e_research_lines import STATE, _library


ON = _toolsets.Level1State(on=True, capabilities=frozenset(_toolsets.LEVEL1_CAPABILITIES))


def _add_line(kind: str) -> str:
    text = _library(kind)
    return next(ln for ln in text.splitlines() if ln.startswith("Add one to a study"))


def test_level1_the_market_state_line_says_rank_ic_regime() -> None:
    with _toolsets.level1_context(ON):
        line = _add_line("market_states")
    assert line.endswith(
        f" A signal study's RankIC(regime={STATE['writes']}) splits its ranking skill by the state; that split is"
        " read as <step id>.states."
    )
    assert "A signal study takes none" in line  # the add's fact stays


def test_control_level1_off_reads_as_before() -> None:
    assert _add_line("market_states").endswith("which reads scores only.")


def test_control_the_benchmark_line_never_carries_it() -> None:
    with _toolsets.level1_context(ON):
        assert "RankIC" not in _add_line("benchmarks")
