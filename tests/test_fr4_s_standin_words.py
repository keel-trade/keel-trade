"""Fix round 4, lane S: the stand-in words state what each nearest version is and does, as facts (QD-103).

BATCH-11 (the stand-in re-runs on fix round 3): agents stopped before building a stand-in on words that read as a
choice for the person: a backtest "is one of the plan's backtests" (the dry run's note and the section's closing
sentence), "its result measures this band, not a value area", "a different measure", "measures something else"; a
help free-text preview that led with "What it is not" and was cut before the strategy; and a CLI ``cannot[]`` entry
with no sentence saying its read carries a strategy that compiles as written. Now:

* each stand-in section opens with what it approximates and "A strategy that compiles as written follows", then the
  strategy, then the detail; every prose passage a help search can quote from it carries "compiles as written";
* on the CLI, whose JSON renders no text line, the ``cannot`` entry's read carries that sentence itself
  (``read.carries``) and ``next`` is the dry run, each call as its command; an MCP answer is round 3's, its text line
  carrying the sentence;
* no served stand-in word carries the cost clause or a "different measure" caveat.
"""

from __future__ import annotations

import json
import re

import pytest
from keel.search import build, load_index
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._cli_adapter import cli_next
from keel.tools.outcomes._reading_markdown import READING_RENDERERS
from keel.tools.outcomes.help import _quoted
from keel.tools.outcomes.strategy_compose import (
    DRY_RUN_NOTE_NEW_CLI,
    DRY_RUN_NOTE_NEW_MCP,
    DRY_RUN_NOTE_NEXT_CLI,
    DRY_RUN_NOTE_NEXT_MCP,
)


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset())
VWAP = "composition_patterns#the-prior-days-vwap-and-a-volume-weighted-band"
WASHOUT = "composition_patterns#an-open-interest-washout-day"
COMPILES = "compiles as written"
#: The words BATCH-11's stops followed (sr's read of each run), none of which a stand-in answer serves now.
STOP_WORDS = (
    "one of the plan's backtests",
    "how many are left",
    "a different measure",
    "measures something else",
    "measures something different",
    "not a value area",
    "What it is not",
)


def _search(args: dict) -> dict:
    with _toolsets.level1_context(ON):
        out = OUTCOMES["keel_components_search"].handler(args, ToolContext(api_client=None))
    return out.to_envelope()


def _sections() -> dict[str, str]:
    body = build.bundled_docs()[build.COMPOSITION_TOPIC]
    return {
        f"{build.COMPOSITION_TOPIC}#{slug}": text for slug, _t, text in build.doc_sections(body)
    }


def _standin_sections() -> list[str]:
    reads = [c["read"] for c in load_index().cannot if c.get("read")]
    assert sorted(reads) == sorted(
        [VWAP, WASHOUT]
    )  # non-vacuity: both boundary lines name a section
    return reads


def _preview_failures(texts: dict[str, str]) -> list[str]:
    """Each stand-in passage a help search can quote that neither carries "compiles as written" within its quoted
    length nor is the strategy itself (a passage that opens the ```python block), and each stand-in section whose
    first paragraph does not say a strategy that compiles as written follows."""
    failures = []
    for sid, text in texts.items():
        passages = build.passages(text)
        assert len(passages) >= 3, sid  # non-vacuity: intro, code, detail
        lead = " ".join(passages[0].split("\n\n")[0].split())
        if "A strategy that compiles as written follows" not in lead:
            failures.append(f"{sid}: lead")
        for n, passage in enumerate(passages):
            if not passage.startswith("```python") and COMPILES not in " ".join(
                _quoted(passage).split()
            ):
                failures.append(f"{sid}: passage {n}")
    return failures


def test_every_standin_preview_carries_the_strategy_that_compiles():
    sections = _sections()
    texts = {sid: sections[sid] for sid in _standin_sections()}
    assert _preview_failures(texts) == []
    # the served index's passages are these (the vendored index was built from this text)
    served = {p["text"] for p in load_index().passages if p["section"] in texts}
    assert served == {p for t in texts.values() for p in build.passages(t)}


def test_seeded_round_3_words_red_the_preview_check():
    """Seed: the VWAP section with its compile lines worded as round 3's caveat fails the lead and every prose passage;
    the code passage (control) still passes."""
    seeded = re.sub(r"compiles\s+as\s+written", "is a different measure", _sections()[VWAP])
    assert _preview_failures({VWAP: seeded}) == [
        f"{VWAP}: lead",
        f"{VWAP}: passage 0",
        f"{VWAP}: passage 2",
        f"{VWAP}: passage 3",
        f"{VWAP}: passage 4",  # FR5-S5: the running-low composition passage
    ]


def test_no_standin_word_serves_a_stop_word():
    sections = _sections()
    served = [
        sections[VWAP],
        sections[WASHOUT],
        sections[build.CANNOT_SECTION],
        build.bundled_docs()[build.COMPOSITION_TOPIC].split("\n## ", 1)[0],  # the topic's lead
        *(c["nearest"] for c in load_index().cannot),
        DRY_RUN_NOTE_NEW_CLI,
        DRY_RUN_NOTE_NEW_MCP,
        DRY_RUN_NOTE_NEXT_CLI,
        DRY_RUN_NOTE_NEXT_MCP,
    ]
    found = [(w, t[:60]) for t in served for w in STOP_WORDS if w in " ".join(t.split())]
    assert found == []
    # seed: round 3's closing sentence is caught
    seeded = "a backtest of it is one of the plan's backtests, and its result measures this band, not a value area"
    assert [w for w in STOP_WORDS if w in seeded] == [
        "one of the plan's backtests",
        "not a value area",
    ]


def _cli_search(args: dict) -> dict:
    from keel import surface

    before = surface._SURFACE
    surface.set_surface("cli")
    try:
        return cli_next(_search(args))
    finally:
        surface._SURFACE = before


@pytest.mark.parametrize("asked, read", [("value area", VWAP), ("liquidations", WASHOUT)])
def test_the_cli_cannot_entry_carries_the_compile_sentence_and_its_dry_run(asked, read):
    """The CLI's JSON states what the hosted text line states, each call as its command, plus the dry run."""
    cli = _cli_search({"query": asked, "limit": 5})["cannot"][0]
    assert cli["read"] == {
        "tool": "keel_help",
        "args": {"topic": read},
        "carries": "a strategy that compiles as written, for keel strategy compose --dry-run",
        "command": f"keel help '{read}'",
    }
    assert cli["next"] == {
        "tool": "keel_strategy_compose",
        "args": {"dry_run": True},
        "fill": ["source"],
        "command": "keel strategy compose --dry-run",
    }


@pytest.mark.parametrize("asked, read", [("value area", VWAP), ("liquidations", WASHOUT)])
def test_the_mcp_cannot_entry_is_todays_and_its_text_line_carries_the_sentence(asked, read):
    """Control: an MCP answer's entry is round 3's (no ``carries``, no ``next``), and its text line states the
    sentence once, so the hosted and local servers read the same facts as the CLI."""
    env = _search({"query": asked, "limit": 5})
    gap = env["cannot"][0]
    assert gap["read"] == {"tool": "keel_help", "args": {"topic": read}} and "next" not in gap
    sentence = (
        f'keel_help(topic="{read}") carries a strategy that compiles as written, '
        "for keel_strategy_compose(dry_run=true)."
    )
    assert READING_RENDERERS["keel_components_search"](env).count(sentence) == 1


def test_seeded_the_cli_branch_off_reds_the_cli_entry(monkeypatch):
    """Seed: the CLI branch never taken (round 3's shape): the CLI's entry has no sentence and no dry run."""
    monkeypatch.setattr("keel.surface.current_surface", lambda: "local-mcp")
    cli = _cli_search({"query": "value area", "limit": 5})["cannot"][0]
    assert "carries" not in cli["read"] and "next" not in cli
    assert COMPILES not in json.dumps(cli)
