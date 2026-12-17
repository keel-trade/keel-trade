"""Fix round 2, item 43 (W15 Sonnet hedged twice on "live strategies max"): with level 1 on, a live slot says what it
holds (a strategy on real capital) and, where this surface cannot start one, where one is started. Off, today's words.

Seed (2026-12-15): the ``live_strategies_max`` branch of ``errors._label_for_unit`` removed: the two level 1 arms red,
the off arm and the paper control green.
"""

from __future__ import annotations

import pytest

from keel import errors
from keel.tools.outcomes._status_view import quota_sentences
from keel.tools.outcomes._toolsets import LEVEL1_OFF, Level1State, level1_context


ON = Level1State(on=True, capabilities=frozenset({"records"}))
LIVE = {"unit": "live_strategies_max", "granted": 2, "spent": 0, "available": 2}
PAPER = {"unit": "paper_strategies_max", "granted": 3, "spent": 0, "available": 3}


@pytest.fixture(autouse=True)
def _local(monkeypatch):
    monkeypatch.setenv("KEEL_SERVER_PROFILE", "full")
    monkeypatch.delenv("KEEL_TOOLSETS", raising=False)


def test_off_reads_todays_words():
    with level1_context(LEVEL1_OFF):
        said = quota_sentences([LIVE, PAPER])
    assert "2 of 2 live strategies max and 3 of 3 paper strategies max left" in said, said
    assert "real capital" not in said


def test_on_names_real_capital_and_where_a_live_strategy_starts(monkeypatch):
    monkeypatch.setattr(errors, "tool_on_surface", lambda name: False)
    with level1_context(ON):
        said = quota_sentences([LIVE, PAPER])
    # the paper slot is the control: another cap unit keeps its words
    assert (
        "2 of 2 live strategies (real capital, started in the Keel web app) and 3 of 3 paper strategies max left"
        in said
    ), said


def test_on_where_this_surface_starts_one_names_no_other_place(monkeypatch):
    monkeypatch.setattr(errors, "tool_on_surface", lambda name: name == "keel_live_deploy")
    with level1_context(ON):
        said = quota_sentences([LIVE])
    assert "2 of 2 live strategies (real capital) left" in said, said
