"""A ``keel_help`` miss names the sections that match its words (spec 08-search §5.2; R32: every account).

A miss gave spelling suggestions, the docs containing the words as one literal phrase, and every topic name:
``trade_management``, ``study`` and ``research_document`` suggested nothing useful (08-search §3.2), and the model
then read a whole topic (12 to 35 KB) for one fact. Now the miss also names the three sections the one search index
ranks first, each a ``topic#section`` this tool reads, and the call that reads one. The answer keeps its shape: still
``not_found`` (nothing is guessed, and a miss records no document), the same suggestion with the sections added.

Proof it can fail (recorded in the commit): against the file before this change the sections arms are red; the
controls (a hit served unchanged, a word nothing mentions) are green. ``test_seeded_no_matches_reds`` keeps the proof
in the suite.
"""

from __future__ import annotations

import re

import pytest
from keel.errors import KeelError
from keel.search import build, load_index
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes import help as help_tool
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes.record import RECORDS_CAPABILITY


_bootstrap()


def _call(topic: str) -> dict:
    return OUTCOMES["keel_help"].handler({"topic": topic}, ToolContext()).to_envelope()


def _miss(topic: str) -> str:
    with pytest.raises(KeelError) as info:
        _call(topic)
    assert info.value.error_code == "not_found"
    return info.value.suggestion or ""


def _named(suggestion: str) -> list[str]:
    found = re.search(r"The sections that match it: (.+?); read one with", suggestion)
    return re.findall(r"([a-z0-9_]+#[a-z0-9-]+) \(", found.group(1)) if found else []


@pytest.mark.parametrize(
    "words, first",
    [
        ("research_document", "research#changing-what-a-study-measures-start-from-keels-document"),
        ("is it real or luck", "research_recipes#is-it-real-or-luck"),
        ("buffered execution to cut turnover", "risk_management#buffered-execution-turnover"),
    ],
)
def test_a_miss_names_the_sections_that_match_first(words: str, first: str) -> None:
    suggestion = _miss(words)
    named = _named(suggestion)
    assert named and named[0] == first, suggestion[:300]
    assert len(named) == help_tool.MISS_MATCHES
    assert f'keel_help(topic="{first}")' in suggestion


def test_every_section_a_miss_names_reads_back() -> None:
    # "paper trading" left this list when agent-surface-quality Q7 gave it an answer (`_help_aliases`)
    for words in ("trade_management", "study", "Mix builder", "volatility regime filter"):
        named = _named(_miss(words))
        assert named, words
        for topic in named:
            env = _call(topic)
            assert env["topic"].replace("-", "_").split("#")[0] == topic.split("#")[0]
            assert env["body"].startswith("#")


def test_every_section_the_index_holds_reads_back_through_keel_help() -> None:
    """What any search names is a section this tool serves (non-vacuity: every indexed section of a served doc)."""
    index = load_index()
    served = set(help_tool._bundled_index())
    sections = [d["id"] for d in index.documents if d["kind"] == "section" and d["topic"] in served]
    assert len(sections) > 250
    for sid in sections:
        assert _call(sid)["body"].strip(), sid


def test_a_miss_never_names_a_doc_this_caller_is_not_served() -> None:
    """``preferences`` teaches a level 1 tool: off, the topic is withheld, and so are its sections. The control: for a
    caller it is served to, the same words name it."""
    words = "preferences costs cash period universe"
    assert "preferences" not in help_tool._bundled_index()
    off = _named(_miss(words))
    assert off and not any(t.startswith("preferences#") for t in off)
    served = _toolsets.Level1State(on=True, capabilities=frozenset({RECORDS_CAPABILITY}))
    with _toolsets.level1_context(served):
        assert "preferences" in help_tool._bundled_index()
        assert any(m["topic"].startswith("preferences#") for m in help_tool.section_matches(words))


def test_a_miss_still_records_no_document_and_keeps_every_topic() -> None:
    suggestion = _miss("trade_management")
    assert "Known topics: " in suggestion and "composition_patterns" in suggestion


def test_control_a_hit_is_served_unchanged() -> None:
    env = _call("research")
    assert env["topic"] == "research" and "sections" in env


def test_control_a_word_nothing_mentions_names_no_section() -> None:
    suggestion = _miss("zzqqxxvv")
    assert "The sections that match it" not in suggestion


def test_seeded_no_matches_reds(monkeypatch) -> None:
    monkeypatch.setattr(help_tool, "section_matches", lambda words, limit=3: [])
    assert _named(_miss("is it real or luck")) == []


def test_the_splitter_is_the_index_builders() -> None:
    assert (
        help_tool.doc_sections is build.doc_sections
        and help_tool.section_slug is build.section_slug
    )
