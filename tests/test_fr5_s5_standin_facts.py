"""Fix round 5, lane S5: the stand-in facts are true as read, and the two sections a value-area rule needs say how
they compose (QD-103: facts, never a direction).

BATCH-12 (the stand-in re-runs on fix round 4): two agents told the person the band "holds about 70% of the day's
volume" (J01 DSL Sonnet and Opus, ``-dsla4``), reading round 4's nearest line, "a band k volume-weighted deviations
around it (a value area's edges hold 70% of the day's volume)", whose parenthetical sat inside the band's clause.
W38 Sonnet stopped on "the nearest version, which measures something different" (``composition_mechanics``, still
served), and W06 Sonnet asked how big a fall counts while the boundary line it read named none. Now:

* every served stand-in sentence that names the 70% is about a value area and not the band;
* the liquidations boundary line states ``oi_washout_day``'s own cut-offs, read from its block;
* the band section names the running-low section by address and the stop that joins them (the compile proof is
  ``libs/pipeline_engine/reference/composition_patterns_test.py``);
* ``composition_mechanics`` and the strategy-creation skill (level 1 on text) say what the nearest is.
"""

from __future__ import annotations

import json
import re
from importlib import resources

from keel.search import build, load_index


VWAP = "composition_patterns#the-prior-days-vwap-and-a-volume-weighted-band"
WASHOUT = "composition_patterns#an-open-interest-washout-day"
RUNNING_LOW = "composition_patterns#a-running-low-since-the-sessions-open"
MECHANICS = "composition_mechanics#composition-mechanics"
#: Round 4's words: the nearest line two agents misread, and the section sentence that put the band and the 70% in
#: one sentence.
ROUND_4_NEAREST = (
    "the prior day's VWAP and a band k volume-weighted deviations around it (a value area's edges hold 70% of the "
    "day's volume)"
)
ROUND_4_COMPARISON = (
    "How the strategy above, which compiles as written, compares with a value area: its band's edges are k "
    "volume-weighted standard deviations from the prior day's VWAP, where a value area's edges are the price range "
    "that holds a share of the day's volume (conventionally 70%)."
)
STOP_WORDS = (
    "a different measure",
    "measures something else",
    "measures something different",
    "not a value area",
)


def _sections() -> dict[str, str]:
    out = {}
    for topic, body in build.bundled_docs().items():
        for slug, _t, text in build.doc_sections(body):
            out[f"{topic}#{slug}"] = text
    return out


def _nearest(read: str) -> str:
    return next(c["nearest"] for c in load_index().cannot if c.get("read") == read)


def _band_with_70(texts: list[str]) -> list[str]:
    """Each clause (a sentence, a part of one between semicolons, or a boundary comment's field) that names the 70% and the band, or names the
    70% without a value area: the clause a reader takes the 70% to describe."""
    bad = []
    for text in texts:
        for clause in re.split(r"(?<=[.;])\s+|\s+\|\s+", " ".join(text.split())):
            if "70%" in clause and ("band" in clause or "value area" not in clause):
                bad.append(clause[:80])
    return bad


def test_the_70_percent_is_the_value_areas_in_every_served_stand_in_clause():
    sections = _sections()
    served = [_nearest(VWAP), sections[VWAP], sections[build.CANNOT_SECTION]]
    # FR6-S6 (BATCH-13): no stand-in text names the 70% at all (``test_fr6_s6_standin_band_and_help.py``); this
    # check still holds, vacuously for the served text, and its seeds below keep it able to fail
    assert all(
        "value area" in " ".join(t.split()) for t in served[1:]
    )  # non-vacuity: both sections name one
    assert _band_with_70(served) == []
    # seeds: round 4's nearest and round 4's section sentence are each caught
    assert len(_band_with_70([ROUND_4_NEAREST])) == 1
    assert len(_band_with_70([ROUND_4_COMPARISON])) == 1


def test_the_band_section_says_the_band_holds_no_set_share():
    """What the agents said (the band holds about 70%) is answered by a fact: the share of the day's volume inside the
    band changes from day to day, and the set share is the value area's (FR6-S6: with no number)."""
    text = " ".join(_sections()[VWAP].split())
    assert (
        "The share of the day's volume inside the band is not fixed; it changes from day to day."
        in text
    )
    assert "A value area is the range of prices that holds a set share of the day's volume," in text


def test_the_liquidations_boundary_line_states_the_sections_own_cut_offs():
    """W06 Sonnet (``-w2t``) read the boundary line and asked how big a fall counts; the cut-offs are the block's."""
    oi, price = _cut_offs(_sections()[WASHOUT])
    assert (oi, price) == (5, 3)  # non-vacuity: both read from the block
    assert _nearest(WASHOUT).startswith(
        f"a day with open interest down more than {oi}% and price down more than {price}%;"
    )
    # seed: a block whose cut-offs moved no longer matches the line
    moved = _sections()[WASHOUT].replace("threshold=-5.0", "threshold=-4.0")
    assert _cut_offs(moved) == (4, 3)
    assert not _nearest(WASHOUT).startswith("a day with open interest down more than 4%")


def _cut_offs(section: str) -> tuple[int, int]:
    oi = re.search(
        r"OpenInterestLoader\(\), SignalROC\(period=1\), BelowThresholdFilter\(threshold=-(\d+)\.0\)",
        section,
    )
    price = re.search(
        r"Load\(\"ohlcv\"\), ROC\(period=1\), BelowThresholdFilter\(threshold=-(\d+)\.0\)", section
    )
    return int(oi.group(1)), int(price.group(1))


def test_the_band_section_names_the_running_low_and_the_stop_that_joins_them():
    sections = _sections()
    band = " ".join(sections[VWAP].split())
    assert f"`{RUNNING_LOW}`" in band and RUNNING_LOW in sections  # the address is a served section
    stop = 'LevelStop(level="day_low")'
    assert stop in band and stop in sections[RUNNING_LOW]
    assert 'Store("day_low")' in sections[RUNNING_LOW]
    registry = json.loads(resources.files("keel.data").joinpath("registry.json").read_text())
    names = {
        c["name"] for c in (registry["components"] if isinstance(registry, dict) else registry)
    }
    assert {"LevelStop", "MaskAnd", "Lag"} <= names
    # every prose passage of the section still carries the compile sentence (FR4-S's preview rule)
    for passage in build.passages(sections[VWAP]):
        assert passage.startswith("```python") or "compiles as written" in " ".join(passage.split())
    # seed: a misspelled address is not a section
    assert RUNNING_LOW.replace("sessions", "session") not in sections


def test_composition_mechanics_and_the_skill_say_what_the_nearest_is():
    sections = _sections()
    mechanics = " ".join(sections[MECHANICS].split())
    assert "the nearest version, a whole strategy that compiles as written" in mechanics
    skill = resources.files("keel.skills").joinpath("strategy-creation/SKILL.md").read_text()
    on = skill.split("<!-- level1: on -->", 1)[1].split("<!-- /level1 -->", 1)[0]
    assert (
        "each nearest in `composition_patterns` is a whole strategy that compiles as written"
        in " ".join(on.split())
    )
    served = [mechanics, on, _nearest(VWAP), _nearest(WASHOUT)]
    assert [(w, t[:40]) for t in served for w in STOP_WORDS if w in " ".join(t.split())] == []
    # seed: round 4's mechanics sentence is caught
    old = "listed there with why and the nearest version, which measures something different."
    assert [w for w in STOP_WORDS if w in old] == ["measures something different"]
