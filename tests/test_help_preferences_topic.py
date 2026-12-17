"""The ``preferences`` help topic is served where ``keel_record`` exists (L2-63; level 2 spec 02 T24).

J12 Opus looked for ``rule:RECORD_BAD_PREFERENCE`` and found no topic saying what a preference takes. The topic is
generated in ``libs/research/reference/preferences_topic.py`` from the preference table (its freshness and its facts
are tested there) and bundled by ``scripts/build_data.py``. It teaches a level 1 tool, so it is served only where
that tool is: level 1 on and the service listing ``records`` (``record.RECORDS_CAPABILITY``). Off, today's topics.

The served arm reads the bundled copy, which ``build_data.py`` makes (handoffs/RL2-F.md, I-5; bundled by the round L2
integrator, which removed the strict xfail this arm carried until then).

SEEDS (each reversed by reversing the edit, sha unchanged, 2026-12-15):
  * ``level1_topic_withheld`` returning False -> both withheld arms red; the served arm and the control stay green.
  * ``LEVEL1_TOPICS`` naming ``screens`` for ``preferences`` -> ``test_the_topic_follows_its_tools_capability`` and
    the no-records arm red.
"""

from __future__ import annotations

import pytest
from keel.errors import KeelError
from keel.tools.outcomes import ToolContext, _bootstrap, record
from keel.tools.outcomes import help as help_tool
from keel.tools.outcomes._toolsets import LEVEL1_CAPABILITIES, Level1State, level1_context


_bootstrap()

ON = Level1State(on=True, capabilities=frozenset(LEVEL1_CAPABILITIES))
NO_RECORDS = Level1State(on=True, capabilities=frozenset(LEVEL1_CAPABILITIES) - {"records"})
OFF = Level1State(on=False)


def test_the_topic_follows_its_tools_capability() -> None:
    # R8W item 2: the shares topic beside it, under the shares capability (test_r8w_shares_help_topic.py)
    assert help_tool.LEVEL1_TOPICS["preferences"] == record.RECORDS_CAPABILITY
    assert set(help_tool.LEVEL1_TOPICS) == {"preferences", "shares"}
    assert record.RECORDS_CAPABILITY in LEVEL1_CAPABILITIES


@pytest.mark.parametrize("state", [OFF, NO_RECORDS], ids=["off", "no-records"])
def test_the_topic_is_withheld_where_records_are_not_served(state: Level1State) -> None:
    with level1_context(state):
        assert help_tool.level1_topic_withheld("preferences")
        assert not help_tool.level1_topic_withheld("research")  # control: not a level 1 topic


def test_the_topic_is_served_where_records_are() -> None:
    with level1_context(ON):
        assert not help_tool.level1_topic_withheld("preferences")


def test_the_bundled_topic_is_served_on_and_withheld_off() -> None:
    with level1_context(ON):
        env = help_tool._handler({"topic": "preferences"}, ToolContext()).to_envelope()
        alias = help_tool._handler({"topic": "preference"}, ToolContext()).to_envelope()
    assert (
        env["topic"] == "preferences" and "## costs" in env["body"] and "## report" in env["body"]
    )
    assert alias["body"] == env["body"]
    with level1_context(OFF), pytest.raises(KeelError):
        help_tool._handler({"topic": "preferences"}, ToolContext())
