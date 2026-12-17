"""``keel_help`` as retrieval for models, level 1 on (08-search §9.6; R37 item 2; QD-98).

One input, ``topic``; no description text added (QD-85). With level 1 on:

* no topic: every topic with its sections' addresses (the corpus outline), and the lead says words work too;
* a topic of 3,000 characters or more: its outline (its lead, then each section's address, title and first line); a
  shorter topic whole, as today;
* ``topic#section``: the section, plus ``next`` (the sections its text names, and one ``keel_components_get_many``
  for the components its code calls);
* words that name no topic: the three passages that match, each with the address that reads its section, still
  saying no topic has that name.

Off, every answer is today's (the miss of R32 aside: not_found with the three sections named).

Proof it can fail (recorded in the commit): against the file before this change every level 1 arm is red; the off
controls are green. ``test_seeded_retrieval_off_is_the_miss`` keeps the proof in the suite.
"""

from __future__ import annotations

import json
import statistics
from pathlib import Path

import pytest
from keel.errors import KeelError
from keel.hosting import close_request_outcome, current_request_outcome, open_request_outcome
from keel.search import build
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes import help as help_tool
from keel.tools.outcomes._base import ToolContext


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset())
OFF = _toolsets.LEVEL1_OFF
FIXTURES = Path(__file__).parent / "fixtures"
#: 08-search §9.5: the characters of a knowledge answer, median.
ANSWER_MEDIAN_LIMIT = 2500


def _ask(topic: str | None, state=ON) -> dict:
    with _toolsets.level1_context(state):
        args = {} if topic is None else {"topic": topic}
        return OUTCOMES["keel_help"].handler(args, ToolContext()).to_envelope()


def test_words_answer_with_the_passages_that_match() -> None:
    env = _ask("is the strategy getting weaker")
    assert env["note"].startswith("No topic is named 'is the strategy getting weaker'")
    assert env["matches"][0]["address"] == "research_recipes#is-it-getting-weaker"
    assert len(env["matches"]) == help_tool.MISS_MATCHES
    for match in env["matches"]:
        assert set(match) == {"address", "title", "passage"}
        assert 0 < len(match["passage"]) <= build.PASSAGE_MAX
        assert _ask(match["address"])["body"].startswith("#")  # each address reads its section
    assert "topic" not in env and "body" not in env


def test_a_retrieval_answer_records_no_document() -> None:
    token = open_request_outcome()
    try:
        with _toolsets.level1_context(ON):
            help_tool._handler({"topic": "is it real or luck"}, ToolContext())
        assert current_request_outcome() == {}
    finally:
        close_request_outcome(token)


def test_a_long_topic_answers_with_its_outline() -> None:
    env = _ask("research")
    assert env["topic"] == "research" and "body" not in env and env["lead"]
    rows = env["outline"]
    assert len(rows) >= 5 and all(set(r) >= {"address", "title", "first"} for r in rows)
    assert all(r["address"].startswith("research#") for r in rows)
    assert _ask(rows[0]["address"])["body"].startswith("#")
    assert len(json.dumps(env)) < len(json.dumps(_ask("research", OFF))) / 3


def test_a_short_topic_is_served_whole() -> None:
    env = _ask("risk_management")
    assert "body" in env and "outline" not in env


def test_a_pattern_topics_outline_keeps_its_contracts() -> None:
    env = _ask("composition_patterns")
    assert "outline" in env and env["components"]


def test_a_section_names_its_next_reads() -> None:
    """A section whose code is a fragment names the read of its components' contracts; one whose code is a whole
    strategy names its dry run instead (Q-9754, F2: the contracts already ride ``components``)."""
    env = _ask("risk_management#full-position-pipeline")
    calls = {r["tool"]: r for r in env["next"]}
    assert "VolTargetWeightConverter" in calls["keel_components_get_many"]["args"]["names"]
    assert "keel_strategy_compose" not in calls
    env = _ask("composition_patterns#a-running-low-since-the-sessions-open")
    calls = {r["tool"]: r for r in env["next"]}
    assert calls["keel_strategy_compose"] == {
        "tool": "keel_strategy_compose",
        "args": {"dry_run": True},
        "fill": ["source"],
    }
    assert "keel_components_get_many" not in calls
    assert any("SessionMask" in line for line in env["components"])
    assert "next" not in _ask("composition_patterns#a-running-low-since-the-sessions-open", OFF)


def test_no_topic_lists_every_topic_with_its_sections() -> None:
    env = _ask(None)
    rows = {r["topic"]: r for r in env["topic_index"]}
    assert "research#study-types" in rows["research"]["sections"]
    assert help_tool.RETRIEVAL_INFO in env["info"]
    off = _ask(None, OFF)
    assert not any("sections" in r for r in off["topic_index"])
    assert help_tool.RETRIEVAL_INFO not in off["info"]


def test_a_knowledge_answer_reads_under_its_bound() -> None:
    """Both query sets' knowledge questions (the held-out ones as rewritten): the answers' median characters under
    2,500 (non-vacuity: most are retrieval answers)."""
    queries = [
        q
        for name in ("search_gate_queries.jsonl", "search_gate_heldout.jsonl")
        for q in map(json.loads, (FIXTURES / name).read_text().splitlines())
        if q["surface"] == "knowledge"
    ]
    rewritten = json.loads((FIXTURES / "search_gate_heldout_rewritten.json").read_text())
    sizes, matched = [], 0
    for q in queries:
        try:
            env = _ask(rewritten.get(q["id"], q["query"]))
        except KeelError:
            continue
        matched += "matches" in env
        sizes.append(len(json.dumps(env, ensure_ascii=False)))
    assert matched >= 90 and len(queries) == 107
    assert statistics.median(sizes) <= ANSWER_MEDIAN_LIMIT, statistics.median(sizes)


def test_control_off_is_the_miss_with_its_sections_named() -> None:
    with pytest.raises(KeelError) as info:
        _ask("is it real or luck", OFF)
    assert info.value.error_code == "not_found"
    assert "research_recipes#is-it-real-or-luck" in (info.value.suggestion or "")
    assert "body" in _ask("research", OFF)


def test_control_words_nothing_matches_are_still_not_found() -> None:
    with pytest.raises(KeelError) as info:
        _ask("zzqqxxvv")
    assert info.value.error_code == "not_found"


def test_seeded_retrieval_off_is_the_miss(monkeypatch) -> None:
    monkeypatch.setattr(help_tool, "_retrieval_served", lambda: False)
    with pytest.raises(KeelError):
        _ask("is the strategy getting weaker")
    assert "body" in _ask("research")


def test_the_description_names_a_question_in_words_and_pays_for_it() -> None:
    """L4-27 (RL2b-search §5 item 5; QD-112): the description says a topic may be a question in words, and the clause
    is paid for inside keel_help's own text, so no hosted list grows (the fullest had 24 characters left).

    SEED (2026-12-16, reversed by reversing the edit): the opening back to "Reads one Keel help or strategy-language
    reference page by topic;" reds the first assert."""
    desc = OUTCOMES["keel_help"].description or ""
    assert "by a question in words" in desc
    assert len(desc) <= 389  # the description's length before the clause
