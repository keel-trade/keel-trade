"""``keel_help`` by section (L2-62; level 2 spec 02 §8.4).

Whole topics were read to find one fact: ``research steps`` at 313 KB (W09 Opus), six topics of 12 to 35 KB (J04, all
three tiers). ``keel_help(topic="research#study-types")`` now returns that section only, and a whole-topic answer lists
its sections as the strings that read them (``sections``), so the form is taught by the answer and the description
gains no characters (QD-85). Reaches every account (help is additive, plan §8).

Arms: a section read returns its heading to the next heading of the same or a higher level and nothing else; every
section every served doc lists reads back to that text (the round trip, over the whole corpus); a heading inside a
fenced block is not a section; a repeated heading gets ``-1``; an unknown section is refused naming the doc's
sections; a doc of fewer than two sections answers as before (no ``sections`` key, the control).

SEEDS (each reversed by reversing the edit):
  * ``_resolve`` without its ``#`` branch -> every section-read arm red (the topic is not found); the listing arms
    and the control stay green.
  * ``_with_sections`` returning ``extra`` unchanged -> the listing and round-trip arms red; the section reads and the
    control stay green.
  * ``doc_sections`` not skipping fenced lines -> the fenced-heading arm red.
"""

from __future__ import annotations

import pytest
from keel.errors import KeelError
from keel.tools.outcomes import ToolContext, _bootstrap
from keel.tools.outcomes import help as help_tool
from keel.tools.outcomes._toolsets import research_served_context


_bootstrap()


def _call(topic: str) -> dict:
    with research_served_context(True):
        return help_tool._handler({"topic": topic}, ToolContext()).to_envelope()


def _docs() -> list[str]:
    with research_served_context(True):
        return sorted(help_tool._list_bundled_topics())


def test_a_section_read_returns_that_section_only() -> None:
    env = _call("research#study-types")
    assert env["topic"] == "research#study-types" and env["source"] == "bundled"
    body = env["body"]
    assert body.startswith("## Study types\n")
    assert 'keel_research_plan(template="check"' in body
    whole = _call("research")["body"]
    assert body.strip() in whole and len(body) < len(whole) / 2
    for other in ("## The flow", "## Changing what a study measures", "## References"):
        assert other not in body


@pytest.mark.parametrize(
    "spelling", ["research#Study types", "research#study_types", "Research#STUDY-TYPES"]
)
def test_the_anchor_folds_like_the_topic(spelling: str) -> None:
    assert _call(spelling)["body"] == _call("research#study-types")["body"]


def test_a_section_holds_its_subsections_and_stops_at_its_level() -> None:
    """A ``##`` with ``###``s under it returns them, and stops at the next ``##``."""
    body = "# Doc\n\nIntro.\n\n## One\n\nA.\n\n### One a\n\nB.\n\n## Two\n\nC.\n\n### Two a\n\nD.\n"
    sections = {slug: text for slug, _t, text in help_tool.doc_sections(body)}
    assert list(sections) == ["one", "one-a", "two", "two-a"]
    assert sections["one"] == "## One\n\nA.\n\n### One a\n\nB.\n"
    assert sections["one-a"] == "### One a\n\nB.\n"
    assert sections["two"] == "## Two\n\nC.\n\n### Two a\n\nD.\n"


def test_a_heading_in_a_fenced_block_is_not_a_section() -> None:
    body = "## Real\n\n```python\n## not a heading\nx = 1\n```\n\n## Also real\n"
    assert [slug for slug, _t, _x in help_tool.doc_sections(body)] == ["real", "also-real"]


def test_a_repeated_heading_gets_a_number() -> None:
    body = "## Example\n\nA.\n\n## Example\n\nB.\n"
    assert [slug for slug, _t, _x in help_tool.doc_sections(body)] == ["example", "example-1"]


def test_a_whole_topic_lists_its_sections() -> None:
    env = _call("research")
    assert env["sections"][:2] == ["research#the-flow", "research#study-types"]
    assert all(s.startswith("research#") for s in env["sections"])
    assert len(env["sections"]) == len(set(env["sections"]))


def test_every_listed_section_of_every_doc_reads_back() -> None:
    """The round trip over the corpus: each string a whole topic lists reads exactly that section. Not vacuous: many
    docs list sections, and the corpus lists well over a hundred."""
    listing_docs = 0
    total = 0
    for topic in _docs():
        env = _call(topic)
        listed = env.get("sections") or []
        expected = help_tool.doc_sections(env["body"])
        if len(expected) < 2:
            assert "sections" not in env, topic
            continue
        listing_docs += 1
        assert listed == [f"{env['topic']}#{slug}" for slug, _t, _x in expected], topic
        for section, (_slug, _title, text) in zip(listed, expected, strict=True):
            got = _call(section)
            assert got["topic"] == section and got["body"] == text, section
            total += 1
    assert listing_docs >= 20 and total >= 100, (listing_docs, total)


def test_a_doc_of_one_section_answers_as_before() -> None:
    """The control: ``mistakes`` has one section, so its answer is today's three keys."""
    env = _call("mistakes")
    assert len(help_tool.doc_sections(env["body"])) < 2
    assert set(env) >= {"topic", "body", "source"} and "sections" not in env


def test_an_unknown_section_is_refused_with_the_list() -> None:
    with research_served_context(True), pytest.raises(KeelError) as raised:
        help_tool._handler({"topic": "research#no-such-section"}, ToolContext())
    err = raised.value
    assert err.error_code == "not_found"
    assert "research#study-types" in (err.suggestion or "")


@pytest.mark.parametrize("topic", ["no_such_doc#study-types", "#study-types", "skills#one"])
def test_a_section_of_what_is_not_a_doc_is_refused(topic: str) -> None:
    with research_served_context(True), pytest.raises(KeelError) as raised:
        help_tool._handler({"topic": topic}, ToolContext())
    assert raised.value.error_code == "not_found"


def test_a_section_read_records_the_section() -> None:
    """The audit row names the served section (Q-2377: the resolved name, never the typed one)."""
    from unittest.mock import patch

    with patch.object(help_tool, "record_outcome") as record, research_served_context(True):
        help_tool._handler({"topic": "Research#Study_Types"}, ToolContext())
    # agent-surface-quality M3: the document and its section apart, each Keel's own name (never the typed
    # "Research#Study_Types"). Until then the one name `research#study-types` was handed over and the outcome's
    # shape gate dropped it, so a section read recorded nothing.
    record.assert_called_once_with(doc_ref="research", doc_section="study-types")
