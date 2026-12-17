"""K4 (L2-73): a search for a concept that is a composition leads with the parts and the pattern that joins them.

J01 Opus spent 11 and 13 searches, and W38 never reached a dry run on any tier, hunting single components for what is
a composition (a running low, a square root, a value area); every search answered with indicators. With level 1 on,
a query that names a composition's concept leads with ``compose`` (its parts and the ``composition_patterns``
section); one that names what no part builds carries ``cannot`` (why, and the nearest). Off, today's search.

Widened by spec 08-search §5.2 (RL2b): the concept lines are read by the one search index (``keel.search.build``),
the ``compose`` read names the SECTION (``composition_patterns#<section>``) rather than the whole topic, and with level
1 on the results are ranked by the index, so "on equals off apart from ``compose``" no longer holds; off is still
today's answer, pinned against the bundled helper.
"""

from __future__ import annotations

import json

from keel.data.registry import search_components
from keel.search import build
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._reading_markdown import READING_RENDERERS


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset())
OFF = _toolsets.LEVEL1_OFF
ADDED = ("compose", "cannot", "read", "outside", "more")


def _search(args: dict, state) -> dict:
    with _toolsets.level1_context(state):
        out = OUTCOMES["keel_components_search"].handler(args, ToolContext(api_client=None))
    return out.to_envelope()


def test_the_index_reads_every_section_of_the_topic():
    builds, cannot = build.concept_lines(build.bundled_docs()[build.COMPOSITION_TOPIC])
    assert len(builds) >= 10 and len(cannot) == 2  # non-vacuity
    assert all(
        b["parts"] and b["phrases"] and b["section"].startswith("composition_patterns#")
        for b in builds
    )


def test_a_value_area_search_names_the_nearest_composition_and_the_gap():
    env = _search({"query": "value area", "limit": 10}, ON)
    assert [c["builds"] for c in env["compose"]] == [
        "The prior day's VWAP and a volume-weighted band"
    ]
    assert "SignalRatio" in env["compose"][0]["parts"]
    assert env["compose"][0]["read"] == {
        "tool": "keel_help",
        "args": {"topic": "composition_patterns#the-prior-days-vwap-and-a-volume-weighted-band"},
    }
    assert env["cannot"][0]["why"] == "no part bins volume by price"
    # Q-9755: the nearest's address, in a compose entry's shape, and its rendered sentence
    assert env["cannot"][0]["read"] == {
        "tool": "keel_help",
        "args": {"topic": "composition_patterns#the-prior-days-vwap-and-a-volume-weighted-band"},
    }
    # FR4-S (BATCH-11): the nearest as what it is, the difference as information; FR6-S6 (BATCH-13): the band and its
    # own property, no 70% (two agents still gave the band the value area's 70% from round 5's own clause)
    assert env["cannot"][0]["nearest"] == (
        "the prior day's VWAP and a band k volume-weighted standard deviations around it; the share of volume in the "
        "band changes from day to day"
    )
    keys = list(env)
    # it leads, before the nearest single components
    assert keys.index("compose") < keys.index("cannot") < keys.index("results")
    text = READING_RENDERERS["keel_components_search"](env)
    assert (
        text.index("Composed from parts:") < text.index("Not buildable:") < text.index("components")
    )
    assert (
        'keel_help(topic="composition_patterns#the-prior-days-vwap-and-a-volume-weighted-band") carries a strategy '
        "that compiles as written, for keel_strategy_compose(dry_run=true)."
    ) in text


def test_a_running_low_search_names_its_parts():
    env = _search({"query": "running low since the open", "limit": 10}, ON)
    assert env["compose"][0]["builds"] == "A running low since the session's open"
    assert {"SessionMask", "CumulativeSum", "Lag"} <= set(env["compose"][0]["parts"])


def test_a_concept_that_is_a_component_names_no_composition():
    """The control: ``rate of change`` is ROC; nothing leads before the components."""
    env = _search({"query": "rate of change", "limit": 10}, ON)
    assert "compose" not in env and "cannot" not in env and "read" not in env
    assert {"ROC", "SignalROC"} <= {r["name"] for r in env["results"][:3]}
    env = _search({"keyword": "liquidation", "limit": 10}, ON)
    assert "compose" not in env and env["cannot"][0]["why"] == "no loader serves liquidations"


WASHOUT = "composition_patterns#an-open-interest-washout-day"


def test_a_liquidation_search_names_the_washout_section_that_builds_its_nearest():
    """Q-9755 (F1, F4): the liquidation boundary carries the address of a strategy that builds its nearest."""
    env = _search({"keyword": "liquidation", "limit": 10}, ON)
    gap = env["cannot"][0]
    assert gap["why"] == "no loader serves liquidations"
    assert gap["nearest"] == (
        "a day with open interest down more than 5% and price down more than 3%; the fall in open interest counts "
        "every position closed that day, forced or not"
    )
    assert gap["read"] == {"tool": "keel_help", "args": {"topic": WASHOUT}}
    text = READING_RENDERERS["keel_components_search"](env)
    assert f'keel_help(topic="{WASHOUT}") carries a strategy that compiles as written' in text


def test_a_stem_names_the_liquidation_boundary_and_liquidity_does_not():
    """Q-9756 (F3): W06 Opus searched ``keyword="liquidat"`` and was served no boundary. A stem of seven letters or
    more that begins the phrase's last word names it; ``liquidity`` and ``liquid`` (controls) do not."""
    for asked in ("liquidat", "liquidated", "forced liquidations", "liquidation cascade"):
        env = _search({"keyword": asked, "limit": 10}, ON)
        assert env.get("cannot", [{}])[0].get("why") == "no loader serves liquidations", asked
    for asked in ("liquidity", "liquid", "liquidity sweep"):
        env = _search({"keyword": asked, "limit": 10}, ON)
        assert "cannot" not in env, asked


def _read_failures(cannot: list[dict]) -> list[str]:
    """Each ``cannot`` read that names no section carrying a plain ```python strategy block that parses."""
    import re

    from keel.tools.outcomes.help import _STRATEGY_BLOCK

    from pipeline_engine.dsl.parser import parse_strategy

    sections = {
        f"{build.COMPOSITION_TOPIC}#{slug}": text
        for slug, _t, text in build.doc_sections(build.bundled_docs()[build.COMPOSITION_TOPIC])
    }
    failures = []
    for gap in cannot:
        text = sections.get(gap.get("read") or "")
        found = _STRATEGY_BLOCK.search(text or "")
        if not found:
            failures.append(f"{gap.get('read')}: no strategy block")
            continue
        body = re.match(r"(.*?)^```", text[found.end() :], re.S | re.M).group(1)
        parse_strategy(body)
    return failures


def test_every_cannot_read_carries_a_strategy_that_compiles():
    """Q-9755: the rendered line says the read "carries a strategy that compiles as written"; every ``read`` in the
    index names a section whose code is a plain ```python block (``fenced_blocks_test.py`` validates each clean) that
    parses here. Control: a read naming the prose-only boundary section is a failure."""
    from keel.search import load_index

    cannot = load_index().cannot
    assert len(cannot) == 2 and all(
        c.get("read") for c in cannot
    )  # non-vacuity: both lines name one
    assert _read_failures(cannot) == []
    seeded = [{**cannot[0], "read": build.CANNOT_SECTION}]
    assert _read_failures(seeded) == [f"{build.CANNOT_SECTION}: no strategy block"]


def test_off_is_todays_search():
    on, off = (
        _search({"query": "square root", "limit": 10}, ON),
        _search({"query": "square root", "limit": 10}, OFF),
    )
    assert not set(ADDED) & set(off)
    assert off["results"] == search_components(query="square root", top_k=10)
    assert on["compose"][0]["builds"].startswith("A square root")


def test_the_lines_added_stay_under_one_kilobyte():
    on = _search({"query": "rolling min of the lows", "limit": 10}, ON)
    added = {k: on[k] for k in ADDED if k in on}
    assert added and len(json.dumps(added)) < 1024
