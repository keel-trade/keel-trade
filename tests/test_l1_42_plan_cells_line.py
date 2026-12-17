"""L1-42 (W40, Q-10381): a map plan's text says the grid's size in settings, as keel-api serves it (``words.cells``),
right under its lead and before its runs, so the agent says the grid before it runs it.

SEED (reversed by reversing the edit): ``plan_text`` not reading ``words.cells`` -> the served arm red. Control: a plan
whose answer serves no cells (an older keel-api, level 1 off, a study with no map) prints today's lines exactly.
"""

from __future__ import annotations

from keel.tools.outcomes._research_view import plan_text


CELLS = "A 3 × 2 map, lookback by hold: 6 settings."


def _env(**words: str) -> dict:
    return {
        "study": {"title": "Momentum map", "kind_label": {"key": "map", "name": "Map settings"}},
        "writes": "a new study, version 1",
        "words": {"work": "2 runs, 4 reused · about 1 min", **words},
        "steps": [{"id": "map", "label": "Settings map", "to_run": 2, "runnable": True}],
        "run_allowed": True,
        "plan_id": "pln_x",
        "links": {"app": "https://app.example.test/research/new?plan=pln_x"},
    }


def test_a_map_plan_says_its_size_in_settings_before_its_runs() -> None:
    lines = plan_text(_env(cells=CELLS)).splitlines()
    assert lines[1] == CELLS
    assert lines[2] == "2 runs, 4 reused · about 1 min"  # the runs follow, unchanged


def test_control_a_plan_with_no_cells_served_prints_todays_lines() -> None:
    lines = plan_text(_env()).splitlines()
    assert CELLS not in lines
    assert lines[1] == "2 runs, 4 reused · about 1 min"
