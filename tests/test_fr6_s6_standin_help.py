"""Fix round 6, lane S6, item 2: a help search that lands on a stand-in section previews its lead, and on the CLI
carries what the components search's ``cannot[]`` carries (QD-103: facts, never a direction).

BATCH-13: the CLI Sonnet run (``J01-cli-free-noskill-sonnet-dsla5``) stopped after one free-text ``keel help`` whose
three previews were the band section's comparison, the cannot section and the running low's code: no
``read.carries``, no dry run. Now a stand-in section's preview is its lead (what it approximates, then "A strategy
that compiles as written follows"), whichever of its passages matched; on the CLI its match also carries ``read``
(with ``carries``) and ``next``, the dry run, exactly as the CLI ``cannot[]`` entry does; an MCP match is the passage
alone, as before (control).
"""

from __future__ import annotations

import pytest
from keel.search import load_index, rank
from keel.tools.outcomes import help as help_tool

from tests.test_fr6_s6_standin_band import SONNET_HELP, VWAP, WASHOUT, _flat, _help, _search


def _lead(sid: str) -> str:
    return next(p["text"] for p in load_index().passages if p["id"] == f"{sid}~0")


def test_a_help_search_previews_a_standin_section_by_its_lead():
    lead = _lead(VWAP)
    assert _flat(lead).startswith("The nearest composable version of a value area:")
    assert "A strategy that compiles as written follows" in _flat(lead)
    # non-vacuity: for Sonnet's words the index's best passage of the band section is not its lead
    hits = rank(
        SONNET_HELP,
        index=load_index(),
        sections_only=True,
        topics=set(help_tool._bundled_index()),
    )
    band = next(h for h in hits[: help_tool.MISS_MATCHES] if h.id == VWAP)
    assert band.passage and band.passage != lead
    for cli in (False, True):
        match = next(m for m in _help(SONNET_HELP, cli=cli)["matches"] if m["address"] == VWAP)
        assert match["passage"] == help_tool._quoted(lead)
    washout = next(
        m for m in _help("liquidations cascade long")["matches"] if m["address"] == WASHOUT
    )
    assert washout["passage"] == help_tool._quoted(_lead(WASHOUT))


@pytest.mark.parametrize(
    "words, read, asked",
    [(SONNET_HELP, VWAP, "value area"), ("liquidations cascade long", WASHOUT, "liquidations")],
)
def test_a_cli_help_match_on_a_standin_section_carries_what_cannot_carries(words, read, asked):
    matches = _help(words, cli=True)["matches"]
    match = next(m for m in matches if m["address"] == read)
    gap = _search({"query": asked, "limit": 5}, cli=True)["cannot"][0]
    assert match["read"] == gap["read"] and match["next"] == gap["next"]
    assert match["read"]["carries"] == (
        "a strategy that compiles as written, for keel strategy compose --dry-run"
    )
    assert match["next"]["command"] == "keel strategy compose --dry-run"
    # a match that is not a stand-in section is a passage, as before
    others = [m for m in matches if m["address"] not in help_tool.standin_sections()]
    assert others and all(set(m) == {"address", "title", "passage"} for m in others)


def test_control_an_mcp_help_match_is_the_passage_alone():
    for m in _help(SONNET_HELP)["matches"]:
        assert set(m) == {"address", "title", "passage"}
