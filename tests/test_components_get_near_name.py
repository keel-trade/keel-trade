"""``keel_components_get`` at one edit (agent-surface-quality fix lane F2, item 3; review of lane Q's Q4).

Q4 served the one registered name one edit from an unknown name of four letters or more, with the note "There is no
component 'VWMA'; this is EWMA, the name to write." ``VWMA`` (volume-weighted) is not ``EWMA``; ``ATRP`` is not
``ATR``; ``ROCP`` and ``ROCR`` are not ``ROC``. An agent building a VWMA rule would write EWMA believing they are one.

Now a one-edit read needs a name of at least ``ONE_EDIT_MIN`` (6) letters and carries its own note: there is no
component by that name, the nearest is one letter away, it may be a different indicator, and the search finds
components by what they do. The case-fold and curated-alias reads (``rsi``, ``ema`` -> ``EWMA``) keep "the name to
write".

SEEDS run 2026-12-21, each reversed by reversing the exact edit: ``ONE_EDIT_MIN = 6`` set to 4 -> the four
short-name arms red (VWMA served EWMA, ATRP served ATR, ROCP and ROCR served ROC); the one-edit note swapped back to
``SERVED_NOTE`` -> ``test_a_long_typo_is_served_with_the_near_note`` red; the alias and case arms stay green through
both (the control: their note never changed).
"""

from __future__ import annotations

import pytest
from keel.data.registry import get_components_dump
from keel.errors import NotFoundError
from keel.search.score import one_edit
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes.components_help import confident_name, served_name


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset())
NAMES = [c["name"] for c in get_components_dump()]


def _get(name: str) -> dict:
    with _toolsets.level1_context(ON):
        return (
            OUTCOMES["keel_components_get"]
            .handler({"name": name}, ToolContext(api_client=None))
            .to_envelope()
        )


@pytest.mark.parametrize(
    ("asked", "neighbour"), [("VWMA", "EWMA"), ("ATRP", "ATR"), ("ROCP", "ROC"), ("ROCR", "ROC")]
)
def test_a_short_name_one_letter_from_another_indicator_is_not_served(asked, neighbour):
    # non-vacuity: each is one edit from a registered name, so only the length rule refuses it
    assert neighbour in NAMES and asked not in NAMES
    assert one_edit(asked.lower(), neighbour.lower())
    assert confident_name(asked) is None
    with pytest.raises(NotFoundError):
        _get(asked)


def test_a_long_typo_is_served_with_the_near_note():
    assert served_name("SuperTrnd") == ("SuperTrend", "one_edit")
    env = _get("SuperTrnd")
    assert (
        env["name"] == "SuperTrend"
        and env["asked"] == "SuperTrnd"
        and env["served"] == "SuperTrend"
    )
    note = env["note"]
    assert note == (
        "There is no component 'SuperTrnd'. The nearest name is SuperTrend, one letter away; it may be a "
        "different indicator. `keel_components_search` finds components by what they do."
    )
    # never asserts identity, never an order
    assert "this is" not in note and "the name to write" not in note
    assert not any(w in note.lower() for w in ("you ", "use ", "always", "must"))


@pytest.mark.parametrize(
    ("asked", "served", "how"),
    [("ema", "EWMA", "alias"), ("RateOfChange", "ROC", "alias"), ("rsi", "RSI", "case")],
)
def test_case_and_alias_reads_keep_the_name_to_write(asked, served, how):
    assert served_name(asked) == (served, how)
    env = _get(asked)
    assert env["name"] == served
    assert env["note"] == f"There is no component {asked!r}; this is {served}, the name to write."
