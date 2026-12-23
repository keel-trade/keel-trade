"""Agent-surface-quality M3, wired by lane K1: the closed-set facts four tools record on their audit row.

Lane M built the channel (``keel.hosting.record_outcome``: ``result_count`` stored as a band, ``zero_result``,
``query_class``, ``widened``, ``doc_section``) and could not edit the tools (``handoffs/M.md``, "Wiring owed"). Arguments
are hashed on the audit row, so before this the find question's shape, a search's outcome and the help section served
were invisible (usage review reports D, F, J §3 #5). Each tool now records what it knows, as enumerated values only:
never the query, the topic or any other text the caller sent. Outside a hosted request the call is a no-op, and no
answer is read or changed by it.

* ``keel_strategy_search``: the rows answered, how keel-api read the query (its ``filter`` is the fact's ``state``),
  and whether it widened.
* ``keel_components_search``: the components answered, ``words`` / ``name`` / ``facet`` / ``none``, and widened when a
  word was corrected at one edit or a keyword was widened.
* ``keel_find``: the things a listing answer holds, ``words`` (free text rerouted) / ``id`` / ``facet`` / ``none``,
  and widened when free text was rerouted.
* ``keel_help``: ``zero_result`` on a miss (no name), and ``doc_section`` (the document's own heading slug) when a
  section is served in full.

SEEDS (run 2026-12-21, each reversed by reversing the exact edit): the tool's one recording call removed
(``record_search_outcome(...)`` in ``strategy_search._handler`` and in ``components_search._handler``,
``record_find_outcome(...)`` in ``find._free_text_entry``, and in ``help._handler`` the ``zero_result`` call and the
``doc_section`` argument) reds that tool's arms here and leaves the other tools' arms green (strategy search 2,
component search 5, find 2, the help miss 1, the help section 2; unseeded 12 pass).
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest
from keel.errors import KeelError
from keel.hosting import (
    OUTCOME_QUERY_CLASSES,
    close_request_outcome,
    current_request_outcome,
    open_request_outcome,
)
from keel.tools.outcomes import OUTCOMES, ToolContext, _bootstrap, _toolsets
from keel.tools.outcomes import help as help_tool


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES)
#: The facts this file is about; an id or a ``doc_ref`` a tool also records is not its subject.
FACTS = ("result_count", "zero_result", "query_class", "widened", "doc_section")


@pytest.fixture
def slot():
    """A hosted request's outcome slot, as mcp-server opens one around a tool call."""
    token = open_request_outcome()
    try:
        yield current_request_outcome()
    finally:
        close_request_outcome(token)


def facts(slot: dict) -> dict:
    return {k: slot[k] for k in FACTS if k in slot}


def _ctx(get=None, post=None) -> ToolContext:
    client = MagicMock()
    client.get.side_effect = get or (lambda path, **params: {})
    client.post.side_effect = post or (lambda path, **kwargs: {})
    return ToolContext(api_client=client, app_url="https://app.usekeel.io", is_tty=False)


# ── keel_strategy_search ───────────────────────────────────────────────────────────────────────────────────────


def _strategies(rows: int, search: dict | None):
    data = [{"strategy_id": f"str_{i}", "name": f"Strategy {i}"} for i in range(rows)]

    def get(path, **params):
        if path != "/v1/strategies" or params.get("kind"):
            return {}
        return {"data": data, "pagination": {}, **({"search": search} if search else {})}

    return get


def test_a_strategy_search_records_its_count_its_class_and_whether_it_widened(slot):
    get = _strategies(3, {"query_class": "filter", "widened": True, "total": 9})
    out = OUTCOMES["keel_strategy_search"].handler(
        {"query": "running macd", "limit": 20}, _ctx(get=get)
    )
    assert len(out.extra["results"]) == 3  # not vacuous: the answer the facts describe
    assert facts(slot) == {
        "result_count": "2-5",
        "zero_result": False,
        "query_class": "state",  # keel-api's `filter`, in the fact's vocabulary
        "widened": True,
    }
    assert "macd" not in json.dumps(slot)  # never the query's text


def test_a_plain_list_and_an_empty_search_record_theirs(slot):
    OUTCOMES["keel_strategy_search"].handler({"limit": 20}, _ctx(get=_strategies(1, None)))
    assert facts(slot) == {
        "result_count": "1",
        "zero_result": False,
        "query_class": "none",
        "widened": False,
    }
    slot.clear()
    get = _strategies(0, {"query_class": "words", "widened": False, "total": 4, "nearest": []})
    OUTCOMES["keel_strategy_search"].handler({"query": "zzz", "limit": 20}, _ctx(get=get))
    assert facts(slot) == {
        "result_count": "0",
        "zero_result": True,
        "query_class": "words",
        "widened": False,
    }


# ── keel_components_search ─────────────────────────────────────────────────────────────────────────────────────


def _components(args: dict):
    return OUTCOMES["keel_components_search"].handler(args, _ctx())


@pytest.mark.parametrize(
    "args, query_class",
    [
        ({"query": "momentum over a lookback"}, "words"),
        ({"keyword": "momentum"}, "name"),
        ({"category": "indicator"}, "facet"),
        ({}, "none"),
    ],
)
def test_a_component_search_records_how_it_was_read(slot, monkeypatch, args, query_class):
    from keel.tools.outcomes import components_search

    monkeypatch.setattr(components_search, "_search_via_api", lambda ctx, a: None)
    out = _components(args)
    assert out.extra["results"], args  # not vacuous: components were answered
    got = facts(slot)
    assert got["query_class"] == query_class and query_class in OUTCOME_QUERY_CLASSES
    assert got["zero_result"] is False and got["widened"] is False
    assert got["result_count"] in ("1", "2-5", "6-20", "21+")
    assert "momentum" not in json.dumps(slot)


def test_a_corrected_component_search_records_widened(slot, monkeypatch):
    from keel.tools.outcomes import components_search

    monkeypatch.setattr(components_search, "_search_via_api", lambda ctx, a: None)
    out = _components({"query": "rsii"})
    assert out.extra.get("corrected"), out.extra.get("note")  # lane Q's one-edit fallback answered
    assert facts(slot)["widened"] is True and facts(slot)["query_class"] == "words"


# ── keel_find ──────────────────────────────────────────────────────────────────────────────────────────────────


def _find(args: dict, cards: int = 2):
    def post(path, **kwargs):
        body = kwargs.get("json") or {}
        return {
            "question": body.get("question"),
            "cards": [{"ref": f"btr_{i}"} for i in range(cards)],
        }

    with _toolsets.level1_context(ON):
        return OUTCOMES["keel_find"].handler(args, _ctx(post=post))


def test_a_find_by_reference_records_its_count_and_class(slot):
    out = _find({"question": "runs", "ref": "str_a@2"})
    assert len(out.extra["cards"]) == 2
    assert facts(slot) == {
        "result_count": "2-5",
        "zero_result": False,
        "query_class": "id",
        "widened": False,
    }
    assert "str_a" not in json.dumps(slot)


def test_a_find_by_filter_and_a_rerouted_free_text_record_theirs(slot):
    _find({"question": "facets", "where": {"stage": "tested"}}, cards=0)
    assert facts(slot) == {
        "result_count": "0",
        "zero_result": True,
        "query_class": "facet",
        "widened": False,
    }
    slot.clear()
    out = _find(
        {"question": "list strategies"}, cards=7
    )  # free text, read as the strategies list (lane Q5)
    assert out.extra["question"] == "strategies" and out.extra["asked"] == "list strategies"
    assert facts(slot) == {
        "result_count": "6-20",
        "zero_result": False,
        "query_class": "words",
        "widened": True,
    }
    assert "list strategies" not in json.dumps(slot)


# ── keel_help ──────────────────────────────────────────────────────────────────────────────────────────────────


def test_a_help_miss_records_zero_result_and_no_name(slot):
    assert "capability_boundariez" not in help_tool._list_bundled_topics()
    with pytest.raises(KeelError) as raised:
        help_tool._handler({"topic": "capability_boundariez"}, ToolContext())
    assert raised.value.error_code == "not_found"
    assert slot == {"zero_result": True}


def test_a_section_read_records_the_documents_own_slug(slot):
    sections = help_tool.doc_sections(
        help_tool._resolve({"topic": "capability_boundaries"}, whole=True).extra["body"]
    )
    slug, title, _text = sections[-1]
    result = help_tool._handler({"topic": f"Capability-Boundaries#{title}"}, ToolContext())
    assert result.extra["topic"] == f"capability_boundaries#{slug}"
    assert slot == {"doc_ref": "capability_boundaries", "doc_section": slug}
    assert title not in json.dumps(slot)  # the document's own slug, never the heading as typed


def test_a_long_topics_lead_section_is_recorded_and_a_whole_topic_records_none(slot):
    with _toolsets.level1_context(ON):
        result = help_tool._handler({"topic": "capability_boundaries"}, ToolContext())
    lead = result.extra["section"][
        "address"
    ]  # lane D item 4: the outline's lead section, served in full
    assert lead.startswith("capability_boundaries#")
    assert facts(slot) == {"doc_section": lead.split("#", 1)[1]}
    # Control: level 1 off, the same topic is served whole, so no single section is recorded.
    slot.clear()
    whole = help_tool._handler({"topic": "capability_boundaries"}, ToolContext())
    assert "section" not in whole.extra and facts(slot) == {}
    assert slot == {"doc_ref": "capability_boundaries"}
