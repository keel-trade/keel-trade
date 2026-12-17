"""A long ``keel_help`` topic of one section answers whole, level 1 on (Q-10941).

Level 1 answers a topic of 3,000 characters or more with its outline (08-search §9.6). ``strategy_patterns``,
``strategy_paths`` and ``universe_selection`` are long and carry one ``##`` section that is the whole body, so their
outline was an empty lead and one address, and the body took a second call (L4-C3, both models, the pattern read
twice). A topic needs two sections or more for its outline to save a read.

SEED (recorded in the commit): ``OUTLINE_MIN_SECTIONS = 1`` reds the one-section arm; the outline control
(``research``, many sections) and the short-topic control stay green.
"""

from __future__ import annotations

import pytest
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes import help as help_tool
from keel.tools.outcomes._base import ToolContext


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset())

#: The long topics of one section today (non-vacuity: the arm reads real topics, measured below).
ONE_SECTION_TOPICS = ("strategy_patterns", "strategy_paths", "universe_selection")


def _ask(topic: str) -> dict:
    with _toolsets.level1_context(ON):
        return OUTCOMES["keel_help"].handler({"topic": topic}, ToolContext()).to_envelope()


@pytest.mark.parametrize("topic", ONE_SECTION_TOPICS)
def test_a_long_topic_of_one_section_answers_whole(topic: str) -> None:
    body, _subdir, listed = help_tool._try_bundled(topic)
    assert len(body) >= help_tool.OUTLINE_MIN_CHARS
    assert len(help_tool.doc_sections(body)) == 1
    env = _ask(topic)
    assert env["topic"] == listed
    assert env.get("body") == body, "the one-section topic answered with an outline"
    assert "outline" not in env


def test_control_a_long_topic_of_many_sections_keeps_its_outline() -> None:
    env = _ask("research")
    assert "outline" in env and "body" not in env and len(env["outline"]) >= 5


def test_control_a_short_topic_is_whole() -> None:
    env = _ask("risk_management")
    assert "body" in env and "outline" not in env
