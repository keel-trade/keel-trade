"""A long ``keel_help`` topic answers with its outline plus its lead section, level 1 on (agent-surface-quality D4).

Usage review report J §2(d): when a long topic began answering with its outline (08-search §9.6), help calls per
help-using session went from a median of 2 to 4, and 60% of the 78 section reads followed a read of the same topic.
The answer now carries the topic's lead section in full beside the outline, so the common read is one call. The lead
section is the first section, or, where that one holds every section after it (a title written as ``##`` over
``###`` sections: ``capability_boundaries``, ``trading_domain``), the first section inside it, so the lead is never
the whole topic again.

SEEDS (run 2026-12-21, each reversed by reversing the exact edit): (a) drop the ``section`` key from
``help.topic_outline`` -> the lead-section and text arms red; the short-topic control stays green. (b) make
``lead_section_index`` return 0 -> the wrapped-title arm reds (the lead is the whole topic); the plain arm stays green.
"""

from __future__ import annotations

import pytest
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes import help as help_tool
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._reading_markdown import render_help


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset())

#: Long topics whose first ``##`` section is the title over ``###`` sections (measured 2026-12-21).
WRAPPED = ("capability_boundaries", "trading_domain")


def _ask(topic: str) -> dict:
    with _toolsets.level1_context(ON):
        return OUTCOMES["keel_help"].handler({"topic": topic}, ToolContext()).to_envelope()


def test_a_long_topic_carries_its_lead_section_as_a_section_read_returns_it() -> None:
    env = _ask("research")
    assert "outline" in env and "body" not in env  # still the outline answer
    section = env["section"]
    assert section["address"] == env["outline"][0]["address"] == "research#the-flow"
    read = _ask(section["address"])
    assert section["body"] == read["body"] and section["body"].startswith("#")
    whole, _subdir, _listed = help_tool._try_bundled("research")
    assert len(section["body"]) < len(whole) / 2  # a section, not the topic


@pytest.mark.parametrize("topic", WRAPPED)
def test_a_title_over_its_sections_leads_with_the_first_section_inside_it(topic: str) -> None:
    whole, _subdir, _listed = help_tool._try_bundled(topic)
    first = help_tool.doc_sections(whole)[0]
    assert len(first[2]) >= len(whole) * 0.9, "non-vacuity: the first section is the whole topic"
    env = _ask(topic)
    section = env["section"]
    assert section["address"] != f"{env['topic']}#{first[0]}"
    assert section["address"] in [row["address"] for row in env["outline"]]
    assert 0 < len(section["body"]) < len(first[2])


def test_the_text_the_model_reads_carries_the_lead_section() -> None:
    env = _ask("entry_exit_patterns")
    text = render_help(env)
    assert f"`{env['section']['address']}`:" in text
    assert env["section"]["body"].strip().splitlines()[-1] in text
    assert (
        text.count("details: ") == 0 or '"section"' not in text
    )  # said once, not again as details


def test_control_a_short_topic_is_whole_with_no_section() -> None:
    env = _ask("risk_management")
    assert "body" in env and "section" not in env and "outline" not in env
