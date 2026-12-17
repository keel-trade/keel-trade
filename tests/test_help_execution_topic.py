"""``keel_help(topic="execution")`` answers Execution's settings (FR1 lane P; J08 answers 24, 25; J07 10, 12).

J08 wave 2 asked for help on Execution's buffer settings and read the ``dsl_syntax`` outline: nothing served said
what ``buffer_threshold``, ``buffer_mode``, ``rebalance_method`` or ``min_trade_size`` do (J07 missed ``execution``
and ``execution.rebalance`` the same way). The topic is rendered from ``EXECUTION_PARAM_META``, the one table the
validators read, so a setting added there is served here with no edit. Help reaches every account.

SEEDS (each reversed by reversing the edit):
  * the ``EXECUTION_TOPICS`` branch in ``_handler`` removed -> every topic arm red (outline or miss).
  * one key dropped from the rendering loop -> the table arm red naming it.
"""

from __future__ import annotations

import pytest
from keel.errors import KeelError
from keel.tools.outcomes import ToolContext, _bootstrap
from keel.tools.outcomes import help as help_tool
from pipeline_engine.dsl.spec import EXECUTION_PARAM_META

_bootstrap()


def _call(topic: str) -> dict:
    return help_tool._handler({"topic": topic}, ToolContext()).to_envelope()


@pytest.mark.parametrize(
    "topic", ["execution", "Execution", "execution.rebalance", "buffer_threshold", "min-trade-size"]
)
def test_the_execution_topics_answer_every_setting_of_the_table(topic):
    env = _call(topic)
    assert env["topic"] == "execution"
    # Non-vacuity on a quantity no seed moves: the table has its six settings.
    assert len(EXECUTION_PARAM_META) >= 6
    missing = [name for name in EXECUTION_PARAM_META if f"- `{name}`:" not in env["body"]]
    assert missing == []
    for name, meta in EXECUTION_PARAM_META.items():
        assert meta["description"].strip() in env["body"], name


def test_the_buffer_line_says_what_it_takes_and_when():
    body = _call("execution")["body"]
    line = next(x for x in body.splitlines() if x.startswith("- `buffer_threshold`"))
    assert "a number above 0" in line and "required with `buffered`" in line and "no default" in line


def test_an_unrelated_word_is_still_a_miss():
    """Control: the branch reads only its own words."""
    with pytest.raises(KeelError) as err:
        _call("execution_engine_internals")
    assert err.value.error_code == "not_found"
