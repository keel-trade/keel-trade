"""Q-8383: the study card's Numbers view splits a probability said as a sentence at its number, comparison included.

``research.words._probability`` writes a probability that is not certain as "> 0.99" or "< 0.01" (RI-434), so its
served sentence is "> 0.99 chance the edge is real with one version known". ``card-study.js`` draws a number said
as a sentence as its number, big, and its words on their own line (D-380); it read the number as one word holding a
digit, ">" holds none, and the whole sentence drew in the one-line number style ("> 0.99 chance the ed…"). The same
reading in keel-api's card face was a 500 on the study's read (``research.words.tile_value``).

A source test, as ``test_card_series_colour.py`` is for the stylesheet: the pattern is read out of the script and
run on the served forms. SEED (reverse the edit): drop ``(?:[<>] )?`` from the pattern -> the two comparison arms
red; the plain-number arms hold.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest


JS = (
    Path(__file__).resolve().parents[1] / "keel" / "widgets" / "assets" / "card-study.js"
).read_text()
WORDS = "chance the edge is real with one version known"


def _split() -> re.Pattern[str]:
    found = re.findall(r"var split = /(.+?)/\.exec\(said\);", JS)
    assert len(found) == 1, found  # not vacuous: the one split the Numbers view makes
    return re.compile(found[0])


@pytest.mark.parametrize("number", ["> 0.99", "< 0.01", "0.45", "1.00", "\u22120.65"])
def test_a_number_said_as_a_sentence_splits_at_its_number(number: str) -> None:
    got = _split().match(f"{number} {WORDS}")
    assert got is not None, number
    assert (got.group(1), got.group(2)) == (number, WORDS)


@pytest.mark.parametrize("plain", ["1.17", "+4.0%", "> 0.99", "\u2014"])
def test_control_a_plain_value_is_drawn_whole(plain: str) -> None:
    assert _split().match(plain) is None
