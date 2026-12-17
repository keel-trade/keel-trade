"""L2-37 (T37), the SDK half: the footing line names the coins with data when keel-api serves the count.

keel-api serves ``footing.coins.with_data`` at level 1 once the run set finished (``research.lifecycle
.footing_with_data``). The line then reads "20 coins named, 19 with data"; every coin with data, or no count served
(level 1 off, a running study, a signal study), reads as before.

SEED (reversed): the new branch removed -> the first arm reds.
"""

from __future__ import annotations

from keel.tools.outcomes._research_view import footing_words


def _footing(**coins) -> dict:
    return {
        "days": {"start": "2025-01-01", "end": "2026-01-01"},
        "coins": {"count": 20, "chosen": "By hand", "names_sha256": "x", **coins},
        "costs": "none",
    }


def test_some_coins_without_data_are_named():
    assert "· 20 coins named, 19 with data: by hand" in footing_words(_footing(with_data=19))


def test_all_with_data_or_none_served_reads_as_before():
    before = footing_words(_footing())
    assert "· 20 coins: by hand" in before
    assert footing_words(_footing(with_data=20)) == before
