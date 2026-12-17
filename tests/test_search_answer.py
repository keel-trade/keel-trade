"""What a component search answers with level 1 on (spec 08-search §5.2): ranked by the one index, it leads with the
section that answers, names the component a keyword or filter hid, and widens a keyword that matched nothing.

The searches are the runs' own: "buffer" found ``LevelStop`` where it needed the buffered execution section; "stop
loss" sent with ``category=risk_manager`` found nothing (``StopLoss`` is a position manager); "value area" as a
keyword found nothing at all. Off, every answer is today's (the keyword's ranking excepted, R32: tests in
``test_search_keyword.py``).

Proof it can fail (recorded in the commit): against the file before this change every level 1 arm is red; the off
controls are green.
"""

from __future__ import annotations

from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes import components_search as CS
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._reading_markdown import READING_RENDERERS


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset())
OFF = _toolsets.LEVEL1_OFF


def _search(args: dict, state=ON) -> dict:
    with _toolsets.level1_context(state):
        out = OUTCOMES["keel_components_search"].handler(args, ToolContext(api_client=None))
    return out.to_envelope()


def test_buffer_leads_with_the_section_that_answers_it():
    env = _search({"keyword": "buffer"})
    assert env["read"] == {"tool": "keel_help", "topics": env["read"]["topics"]}
    assert env["read"]["topics"][0] == "risk_management#buffered-execution-turnover"
    keys = list(env)
    assert keys.index("read") < keys.index("results")
    assert "read" not in _search({"keyword": "buffer"}, OFF)


def test_a_filter_that_hid_the_best_component_says_so():
    env = _search({"query": "stop loss", "category": "risk_manager"})
    assert env["outside"].startswith("StopLoss (position_manager: ")
    assert "category='risk_manager' left it out" in env["outside"]
    assert "outside" not in _search({"query": "stop loss", "category": "risk_manager"}, OFF)


def test_a_keyword_that_hid_what_its_words_name_says_so():
    """08-search §3.2: "long short" as a keyword shut out what its words name."""
    env = _search({"keyword": "long short"})
    assert env["outside"].startswith("IsShort (position_manager: ")
    assert "keyword='long short' left it out" in env["outside"]


def test_control_no_outside_when_the_best_component_is_served():
    assert "outside" not in _search({"query": "stop loss", "category": "position_manager"})
    assert "outside" not in _search({"keyword": "ATR"})


def test_a_keyword_nothing_contains_answers_with_its_words_ranking():
    words = "moving average rolling mean"
    env = _search({"keyword": words})
    assert env["note"] == CS.KEYWORD_WIDENED.format(keyword=words)
    assert env["results"][0]["name"] == "RollingMean"
    assert "next_call" not in env and "hint" not in env
    off = _search({"keyword": words}, OFF)
    assert off["results"] == [] and off["next_call"]["args"] == {"query": words}


def test_a_ranked_query_serves_what_it_ranks_and_drops_the_loose_tail():
    env = _search({"query": "stop loss", "limit": 20})
    assert env["results"][0]["name"] == "StopLoss"
    assert (
        0 < env["total"] < len(_search({"query": "stop loss", "limit": 20}, OFF)["results"]) == 20
    )


def test_sections_ranked_below_the_best_component_come_after_it():
    env = _search({"query": "rate of change"})
    assert "read" not in env and "compose" not in env
    if "more" in env:
        keys = list(env)
        assert keys.index("results") < keys.index("more")
        assert env["more"]["tool"] == "keel_help" and env["more"]["topics"]


def test_every_pointer_reaches_the_text_a_host_shows():
    env = _search({"keyword": "buffer"})
    text = READING_RENDERERS["keel_components_search"](env)
    assert "risk_management#buffered-execution-turnover" in text


def test_off_is_todays_answer_for_a_query():
    from keel.data.registry import search_components

    env = _search({"query": "buffered execution", "limit": 10}, OFF)
    assert env["results"] == search_components(query="buffered execution", top_k=10)
    assert not {"compose", "cannot", "read", "outside", "more"} & set(env)
