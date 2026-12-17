"""The ranked ``keyword`` (spec 08-search §5.2; R32: every account, level 1 on or off).

``keel components search rolling mean`` (the CLI's positional is ``keyword``) did not return ``RollingMean``: the
keyword was tested as one literal string inside the name (``rollingmean``) or at a word start of the description
(``RollingMean`` says "a trailing arithmetic mean"), and the five components whose descriptions say "rolling mean"
came back in catalogue order. J04 Opus told the person "Keel has no plain rolling average". Now the keyword also
matches the name with its capitals split into words, and what it keeps is ordered by the one index.

Proof it can fail (recorded in the commit): against the file before this change, the rolling mean, momentum and exact
name arms are red; the controls (a keyword nothing matches, a query) are green.
"""

from __future__ import annotations

import re

import pytest
from keel.data.registry import get_components_dump
from keel.search.score import keyword_matches
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._base import ToolContext


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset())
OFF = _toolsets.LEVEL1_OFF


def literal_matches(components: list[dict], keyword: str) -> list[dict]:
    """The keyword match before R32, kept here as the baseline: the text inside the name, or at a word start of the
    description (``keel.data.registry.keyword_matches`` as it read on 2026-12-15)."""
    kw = keyword.strip().lower()
    word_start = re.compile(r"(?<![a-z0-9])" + re.escape(kw))
    named = [c for c in components if kw in (c.get("name") or "").lower()]
    seen = {id(c) for c in named}
    return named + [
        c
        for c in components
        if id(c) not in seen and word_start.search((c.get("description") or "").lower())
    ]


def _search(args: dict, state=OFF) -> dict:
    with _toolsets.level1_context(state):
        out = OUTCOMES["keel_components_search"].handler(args, ToolContext(api_client=None))
    return out.to_envelope()


def _names(env: dict) -> list[str]:
    return [r["name"] for r in env["results"]]


def test_rolling_mean_as_a_keyword_finds_rolling_mean_first() -> None:
    names = _names(_search({"keyword": "rolling mean"}))
    assert names[0] == "RollingMean", names


def test_momentum_as_a_keyword_puts_rate_of_change_in_the_top_three() -> None:
    """Before: the momentum components in catalogue order, ``ResidualMomentum``, ``AD``, ``ADOSC``; ``ROC`` not in
    the twenty."""
    names = _names(_search({"keyword": "momentum"}))
    assert "ROC" in names[:3], names[:5]


def test_the_keyword_matches_the_split_name() -> None:
    catalogue = get_components_dump()
    kept = {c["name"] for c in keyword_matches(catalogue, "interest loader")}
    assert "OpenInterestLoader" in kept
    assert "OpenInterestLoader" not in {
        c["name"] for c in literal_matches(catalogue, "interest loader")
    }
    assert {c["name"] for c in keyword_matches(catalogue, "open-interest")} >= {
        "OpenInterestLoader"
    }


@pytest.mark.parametrize("keyword", ["momentum", "ATR", "funding", "z-score", "gate", "prior"])
def test_the_keyword_keeps_everything_it_kept_before(keyword: str) -> None:
    """It still narrows: what the literal match kept is kept (the split name only adds), and the order is the
    index's."""
    catalogue = get_components_dump()
    before = {c["name"] for c in literal_matches(catalogue, keyword)}
    after = {c["name"] for c in keyword_matches(catalogue, keyword)}
    assert before <= after


def test_the_ranked_keyword_is_the_same_for_every_account() -> None:
    """R32: reached with level 1 off; with it on the same components come back in the same order."""
    for keyword in ("rolling mean", "momentum", "ATR"):
        assert _names(_search({"keyword": keyword}, ON)) == _names(
            _search({"keyword": keyword}, OFF)
        )


def test_an_exact_name_leads() -> None:
    """Before, the literal match listed every name holding "rsi" in catalogue order, and another led."""
    assert _names(_search({"keyword": "RSI"}))[0] == "RSI"


def test_control_a_keyword_nothing_matches_is_still_empty_off() -> None:
    env = _search({"keyword": "zzqqxx"})
    assert env["results"] == [] and env["next_call"]["args"] == {"query": "zzqqxx"}


def test_control_a_query_is_ranked_as_today_off() -> None:
    """Level 1 off, a ``query`` keeps today's scorer: the same answer as the bundled helper gives."""
    from keel.data.registry import search_components

    env = _search({"query": "rate of change", "limit": 10})
    assert env["results"] == search_components(query="rate of change", top_k=10)
