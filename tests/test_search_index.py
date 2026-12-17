"""The search index and its scorer (spec 08-search §5.1, QD-96, QD-97): one index over components and knowledge
sections, built once from the bundle, read by one plain-Python scorer on every surface.

Proof it can fail: ``test_without_the_capital_split_the_rolling_mean_miss_returns`` builds the index with names
left whole and sees the ``rolling mean`` miss return; the same seed on disk (``CAMEL`` matching whole words) reds
``test_names_split_on_their_capitals`` and ``test_a_query_naming_a_component_leads_with_it`` while the controls (a
section found by its own words, the filters) stay green.
"""

from __future__ import annotations

import json
import re
from importlib import resources

import pytest
from keel.search import build, score
from keel.search.score import Index, rank, split_name, words


@pytest.fixture(scope="module")
def data() -> dict:
    return build.build_bundled_index()


@pytest.fixture(scope="module")
def index(data) -> Index:
    return Index(data)


def test_the_index_holds_every_component_and_every_served_section(data) -> None:
    """Non-vacuity: the corpus is the bundle, components and sections both, with the concept layer read."""
    comps = [d for d in data["documents"] if d["kind"] == "component"]
    sections = [d for d in data["documents"] if d["kind"] == "section"]
    registry = build.bundled_components()
    assert len(comps) == len(registry) > 250
    assert len(sections) > 250
    topics = {d["topic"] for d in sections}
    assert topics == set(build.bundled_docs()) - build.UNINDEXED_TOPICS
    assert len(data["concepts"]) >= 10 and len(data["cannot"]) == 2
    assert all(
        c["section"] in {d["id"] for d in sections} for c in data["concepts"] + data["cannot"]
    )


def test_names_split_on_their_capitals() -> None:
    assert words("RollingMean") == ["roll", "mean"]
    assert words("VWAPBand OpenInterestLoader") == ["vwap", "band", "open", "interest", "loader"]
    assert split_name("RollingMean") == "rolling mean" and split_name("ATR") == "atr"


def test_a_query_naming_a_component_leads_with_it(index) -> None:
    """Every word of the name in the query pins it (``why == "name"``); a name the query only partly says leads on its
    split words' score (``OpenInterestLoader`` for "open interest")."""
    for text, name, why in (
        ("rolling mean", "RollingMean", "name"),
        ("stop loss", "StopLoss", "name"),
        ("open interest", "OpenInterestLoader", None),
    ):
        hits = rank(text, index=index)
        assert (hits[0].id, hits[0].why) == (name, why), (text, [h.id for h in hits[:3]])


def test_without_the_capital_split_the_rolling_mean_miss_returns(monkeypatch) -> None:
    """The seeded arm: names left whole (``RollingMean`` one word, as the literal ``keyword`` read them) and "rolling
    mean" no longer finds ``RollingMean`` first, which is how J04 Opus came to say Keel has no rolling average."""
    whole = re.compile(r"[A-Za-z0-9]+")
    monkeypatch.setattr(score, "CAMEL", whole)
    monkeypatch.setattr(build, "CAMEL", whole)
    seeded = Index(build.build_bundled_index())
    assert rank("rolling mean", index=seeded)[0].id != "RollingMean"


def test_a_section_is_found_by_its_own_words(index) -> None:
    """Control: a knowledge search, no pin involved."""
    hits = rank("buffered execution to cut turnover", index=index, sections_only=True)
    assert hits[0].id == "risk_management#buffered-execution-turnover"
    assert all(h.kind == "section" for h in hits)


def test_a_concept_phrase_leads_with_its_composition(index) -> None:
    hits = rank("running low since the open", index=index)
    assert hits[0].id == "composition_patterns#a-running-low-since-the-sessions-open"
    assert hits[0].why == "concept"


def test_the_filters_narrow_and_the_index_orders(index) -> None:
    only = rank("rolling mean", index=index, components={"RollingMean", "RollingZScoreTransform"})
    assert {h.id for h in only if h.kind == "component"} <= {
        "RollingMean",
        "RollingZScoreTransform",
    }
    no_patterns = rank("running low since the open", index=index, topics={"risk_management"})
    assert not any(h.id.startswith("composition_patterns#") for h in no_patterns)
    assert rank("zzzz qqqq", index=index) == []


def test_the_build_is_deterministic(data) -> None:
    assert build.dumps(build.build_bundled_index()) == build.dumps(data)


def test_a_vendored_index_is_the_build_of_its_bundle(data) -> None:
    """Freshness: the shipped ``search_index.json`` is exactly what the builder makes of the bundle beside it."""
    ref = resources.files("keel.data").joinpath(build.INDEX_FILE)
    if not ref.is_file():
        pytest.skip(
            "search_index.json is not vendored yet (handoff RL2b-search, build_data.py line)"
        )
    assert json.loads(ref.read_text(encoding="utf-8")) == json.loads(build.dumps(data))


def test_an_index_of_another_format_is_refused() -> None:
    with pytest.raises(ValueError, match="regenerate"):
        Index({"format": build.INDEX_FORMAT + 1, "documents": []})


def test_the_one_index_is_loaded_once() -> None:
    score.load_index.cache_clear()
    assert score.load_index() is score.load_index()


# ── Passages (08-search §9.3, R37 item 1) ───────────────────────────────────────────────────────────────────────


def test_every_section_has_passages_with_their_header(data) -> None:
    sections = {d["id"]: d for d in data["documents"] if d["kind"] == "section"}
    chunks = data["passages"]
    assert len(chunks) >= len(sections) > 250  # non-vacuity: at least one passage a section
    assert {c["section"] for c in chunks} == set(sections)
    first = next(c for c in chunks if c["section"] == "risk_management#buffered-execution-turnover")
    header = " ".join(first["f"]["name"])
    assert (
        "risk" in header and "buffer" in header
    )  # the topic's title and the heading path ride in the name field
    # paragraphs merge up to the bound (their joins aside), and a paragraph is never split: a passage over it is one
    # paragraph (a long table or list). Splitting those on their lines was measured and not taken (knowledge top 1,
    # 60 to 58).
    assert all(
        len(c["text"]) - 2 * c["text"].count("\n\n") <= build.PASSAGE_CHARS
        or "\n\n" not in c["text"]
        or "```" in c["text"]
        for c in chunks
    )


def test_a_passage_never_splits_a_code_block() -> None:
    text = "## T\n\nIntro.\n\n```python\nA = 1\n\nB = 2\n```\n\n### Sub\nNot this section's text.\n"
    chunks = build.passages(text)
    assert any("A = 1\n\nB = 2" in c for c in chunks)
    assert not any("Not this section" in c for c in chunks)


def test_a_knowledge_search_carries_each_sections_best_passage(index) -> None:
    hits = rank("buffered execution to cut turnover", index=index, sections_only=True)
    assert hits[0].id == "risk_management#buffered-execution-turnover"
    assert hits[0].passage and "buffer" in hits[0].passage.lower()


def test_the_passages_lift_the_knowledge_search(data) -> None:
    """The control for the fusion: without passages the same index answers by sections alone."""
    plain = Index({**data, "passages": []})
    hits = rank("buffered execution to cut turnover", index=plain, sections_only=True)
    assert hits[0].passage is None and hits[0].id == "risk_management#buffered-execution-turnover"
