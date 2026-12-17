"""Lane L1B, L1-22 (Q-3646): a screen's receipt line shows the RANKED output's values, the one it names.

A view whose Table shows ``funding_7d`` while the run is ranked by ``funding_now`` (keel-api's default: the first
Lines view's plot) said "ranked by Funding now · AA +50.0%, …": the coins in funding-now order wearing their 7-day
values. The receipt now reads the ranked column; when the ranked output is not among the row's carried columns it
names the coins in rank order alone.

Seed: ``first = carried([ranked]) if ranked else value_index[:1]`` back to ``first = value_index[:1]`` -> the two
ranked arms red; the control (a Table showing the ranked output) stays green.
"""

from __future__ import annotations

import re

from tests.test_screen_text import screen, text


def _receipt(env) -> str:
    return text(env, size="receipt")


def _top(markdown: str) -> str:
    """The receipt's coin list: the part after the summary."""
    parts = markdown.splitlines()[0].split(" · ")
    return next(p for p in parts if re.match(r"^[A-Z]{2}\b", p))


def test_a_table_of_another_output_lists_the_ranked_values() -> None:
    markdown = _receipt(screen(passing=None, columns=("funding_7d",)))
    assert "ranked by Funding now, a year" in markdown, markdown
    top = _top(markdown)
    assert top.startswith("AA +100.0%, AB +99.0%"), top
    assert "+50.0%" not in top, top


def test_a_ranking_the_rows_do_not_carry_names_the_coins_alone() -> None:
    env = screen(passing=None, columns=("funding_7d",))
    c = env["completed"]
    c["manifest"]["outputs"].append({"name": "funding_30d"})
    c["labels"].append({"label": "Funding, 30-day mean", "unit": "rate_per_year"})
    c["ranked_by"] = "funding_30d"
    top = _top(_receipt(env))
    assert top.startswith("AA, AB, AC"), top
    assert "%" not in top, top


def test_control_a_table_of_the_ranked_output_reads_as_before() -> None:
    top = _top(_receipt(screen(passing=None, columns=("funding_now",))))
    assert top.startswith("AA +100.0%, AB +99.0%"), top
