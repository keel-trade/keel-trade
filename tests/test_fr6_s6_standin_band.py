"""Fix round 6, lane S6, item 1: no stand-in text puts a 70% beside the band (QD-103: facts, never a direction). The
help search item is ``test_fr6_s6_standin_help.py``.

BATCH-13 (the stand-in re-runs on fix round 5): both Opus runs still told the person the VWAP band holds about 70% of
the day's volume ("That band is roughly the '70% of volume' zone"; "That band holds roughly the same share of volume
as a 70% value area"), after reading round 5's nearest, "...; a value area is the range holding 70% of the day's
volume", or the section's comparison, "... (conventionally 70%)": the number sat one clause from the band. Now no
stand-in surface names a 70% (nearest lines, the band and cannot sections and their passages, the search and help
answers on MCP and CLI); the band is stated as what it is, and the share of the day's volume inside it as not fixed;
the value area has its own sentence with no number.
"""

from __future__ import annotations

import json
import re

from keel.search import build, load_index
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._cli_adapter import cli_next
from keel.tools.outcomes._reading_markdown import READING_RENDERERS


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset())
VWAP = "composition_patterns#the-prior-days-vwap-and-a-volume-weighted-band"
WASHOUT = "composition_patterns#an-open-interest-washout-day"
#: J01-cli-free-noskill-sonnet-dsla5's one help search (call 4), and the components searches the J01 runs made.
SONNET_HELP = "prior day value area low high point of control reclaim"
SEARCHES = ("value area", "volume profile", "previous day high low volume profile percentile level")
#: Round 5's words, each of which two agents read before saying the band holds 70% (BATCH-13).
ROUND_5_NEAREST = (
    "the prior day's VWAP and a band k volume-weighted standard deviations around it; a value area is the range "
    "holding 70% of the day's volume"
)
ROUND_5_COMPARISON = (
    "How the strategy above, which compiles as written, compares with a value area: its band's edges are k "
    "volume-weighted standard deviations from the prior day's VWAP, and the share of the day's volume between them "
    "changes from day to day. A value area is the range of prices that holds a set share of the day's volume "
    "(conventionally 70%)."
)
_SEVENTY = re.compile(r"\b70\s*(%|percent)|\bseventy\b", re.I)
_NUMBER_SHARE = re.compile(r"\d+\s*(%|percent)", re.I)


def _flat(text: str) -> str:
    return " ".join(text.split())


def _sections() -> dict[str, str]:
    body = build.bundled_docs()[build.COMPOSITION_TOPIC]
    return {
        f"{build.COMPOSITION_TOPIC}#{slug}": text for slug, _t, text in build.doc_sections(body)
    }


def _with_surface(name: str | None, fn):
    from keel import surface

    before = surface._SURFACE
    if name:
        surface.set_surface(name)
    try:
        with _toolsets.level1_context(ON):
            return fn()
    finally:
        surface._SURFACE = before


def _search(args: dict, cli: bool = False) -> dict:
    env = _with_surface(
        "cli" if cli else None,
        lambda: (
            OUTCOMES["keel_components_search"]
            .handler(dict(args), ToolContext(api_client=None))
            .to_envelope()
        ),
    )
    return cli_next(env) if cli else env


def _help(words: str, cli: bool = False) -> dict:
    env = _with_surface(
        "cli" if cli else None,
        lambda: OUTCOMES["keel_help"].handler({"topic": words}, ToolContext()).to_envelope(),
    )
    return cli_next(env) if cli else env


def _seventies(texts: dict[str, str]) -> list[str]:
    """Each text that names a 70%, and each sentence that names a value area beside a number share."""
    bad = [name for name, text in texts.items() if _SEVENTY.search(text)]
    for name, text in texts.items():
        for sentence in re.split(r"(?<=[.;])\s+", _flat(text)):
            if "value area" in sentence and _NUMBER_SHARE.search(sentence):
                bad.append(f"{name}: {sentence[:60]}")
    return bad


def _standin_texts() -> dict[str, str]:
    sections = _sections()
    index = load_index()
    texts = {
        "nearest " + c["read"]: c["nearest"] for c in index.cannot if isinstance(c.get("read"), str)
    }
    texts.update({sid: sections[sid] for sid in (VWAP, WASHOUT, build.CANNOT_SECTION)})
    texts.update(
        {
            p["id"]: p["text"]
            for p in index.passages
            if p["section"] in (VWAP, WASHOUT, build.CANNOT_SECTION)
        }
    )
    for asked in SEARCHES:
        env = _search({"query": asked, "limit": 5})
        texts[f"mcp search {asked}"] = READING_RENDERERS["keel_components_search"](env)
        texts[f"cli search {asked}"] = json.dumps(_search({"query": asked, "limit": 5}, cli=True))
    for asked in (SONNET_HELP, "value area"):
        texts[f"mcp help {asked}"] = READING_RENDERERS["keel_help"](_help(asked))
        texts[f"cli help {asked}"] = json.dumps(_help(asked, cli=True))
    return texts


def test_no_standin_surface_names_a_70_percent():
    texts = _standin_texts()
    # non-vacuity: two nearest lines, three sections, their passages, six searches and four helps, and the value area
    # is still named where a reader meets it (the band section, the cannot section, the help answers)
    assert len(texts) >= 2 + 3 + 8 + 6 + 4
    named = {n for n, t in texts.items() if "value area" in _flat(t).lower()}
    assert {
        VWAP,
        build.CANNOT_SECTION,
        *(f"{s} help {SONNET_HELP}" for s in ("mcp", "cli")),
    } <= named
    assert _seventies(texts) == []
    # seeds: round 5's nearest and its comparison are each caught
    assert _seventies({"r5 nearest": ROUND_5_NEAREST}) == [
        "r5 nearest",
        "r5 nearest: a value area is the range holding 70% of the day's volume",
    ]
    assert "r5 comparison" in _seventies({"r5 comparison": ROUND_5_COMPARISON})


def test_the_band_is_stated_as_what_it_is_and_its_share_as_not_fixed():
    index = load_index()
    nearest = next(c["nearest"] for c in index.cannot if c.get("read") == VWAP)
    assert nearest == (
        "the prior day's VWAP and a band k volume-weighted standard deviations around it; the share of volume in the "
        "band changes from day to day"
    )
    band = _flat(_sections()[VWAP])
    assert (
        "its band is the prior day's volume-weighted average price (VWAP) and k volume-weighted standard deviations "
        "either side of it. The share of the day's volume inside the band is not fixed; it changes from day to day. "
        "A value area is the range of prices that holds a set share of the day's volume,"
    ) in band


def test_the_c137_search_stays_under_the_added_lines_limit():
    """The gate's own bound (``test_search_gate.ADDED_LIMIT``), on the query nearest it."""
    with _toolsets.level1_context(ON):
        env = (
            OUTCOMES["keel_components_search"]
            .handler({"query": SEARCHES[2], "category": "indicator"}, ToolContext(api_client=None))
            .to_envelope()
        )
    added = {k: env[k] for k in ("compose", "cannot", "read", "outside", "more") if k in env}
    assert "cannot" in added  # non-vacuity: c137 carries the nearest
    assert len(json.dumps(added, ensure_ascii=False)) < 1024
