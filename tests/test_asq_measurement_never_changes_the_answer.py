"""Agent-surface-quality review F6: measurement never changes the answer.

Lane K1 wired the outcome-fact recorders of ``keel_strategy_search``, ``keel_components_search``, ``keel_find`` and
``keel_help`` inside the tool handlers. ``record_outcome`` drops a value it does not recognise, but each tool's own
recorder reads the answer first, and an exception there (keel-api sending ``query_class`` as a list is enough:
``strategy_search.QUERY_CLASS_FACTS.get`` raises ``TypeError: unhashable type``) turned a served answer into an
error. Every recorder now runs through ``keel.hosting.record_measured``, which logs and swallows.

SEED (run 2026-12-21, reversed by reversing the exact edit): ``record_measured``'s body reduced to
``recorder(*args, **kwargs)`` (no ``try``) reds all six guard arms here (the helper's own, the unhashable class, the
three raising recorders, the help miss whose recorder raises) while the three controls (a succeeding recorder records;
a well-formed class is still recorded; a help miss still raises ``not_found``) stay green. The file's digest was
checked equal before and after.
"""

from __future__ import annotations

import logging
from unittest.mock import MagicMock

import pytest
from keel.errors import KeelError
from keel.hosting import (
    close_request_outcome,
    current_request_outcome,
    open_request_outcome,
    record_measured,
)
from keel.tools.outcomes import (
    OUTCOMES,
    ToolContext,
    _bootstrap,
    _toolsets,
    components_search,
    find,
)
from keel.tools.outcomes import help as help_tool


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES)


@pytest.fixture
def slot():
    """A hosted request's outcome slot, as mcp-server opens one around a tool call."""
    token = open_request_outcome()
    try:
        yield current_request_outcome()
    finally:
        close_request_outcome(token)


def _ctx(get=None, post=None) -> ToolContext:
    client = MagicMock()
    client.get.side_effect = get or (lambda path, **params: {})
    client.post.side_effect = post or (lambda path, **kwargs: {})
    return ToolContext(api_client=client, app_url="https://app.usekeel.io", is_tty=False)


def _strategies(search: dict):
    data = [{"strategy_id": f"str_{i}", "name": f"Strategy {i}"} for i in range(3)]

    def get(path, **params):
        if path != "/v1/strategies" or params.get("kind"):
            return {}
        return {"data": data, "pagination": {}, "search": search}

    return get


def _boom(*args, **kwargs):
    raise RuntimeError("seeded recorder failure")


# ── the helper ─────────────────────────────────────────────────────────────────────────────────────────────────


def test_a_raising_recorder_is_logged_and_swallowed(caplog):
    calls = []

    def recorder(*args, **kwargs):
        calls.append((args, kwargs))
        raise ValueError("bad fact")

    with caplog.at_level(logging.WARNING, logger="keel.hosting"):
        assert record_measured(recorder, 1, b=2) is None
    assert calls == [((1,), {"b": 2})]  # not vacuous: the recorder ran, with its arguments
    (record,) = [r for r in caplog.records if "outcome recorder" in r.getMessage()]
    assert record.exc_info and record.exc_info[0] is ValueError


def test_a_recorder_that_succeeds_records(slot):
    from keel.hosting import record_outcome

    record_measured(record_outcome, zero_result=True)
    assert slot == {"zero_result": True}


# ── keel_strategy_search: the defect as found ──────────────────────────────────────────────────────────────────


def test_an_unhashable_query_class_still_answers_the_search(slot):
    get = _strategies({"query_class": ["filter"], "widened": False, "total": 3})
    out = OUTCOMES["keel_strategy_search"].handler({"query": "macd", "limit": 20}, _ctx(get=get))
    assert len(out.extra["results"]) == 3
    assert "query_class" not in slot


def test_control_a_well_formed_query_class_is_still_recorded(slot):
    get = _strategies({"query_class": "filter", "widened": False, "total": 3})
    out = OUTCOMES["keel_strategy_search"].handler({"query": "macd", "limit": 20}, _ctx(get=get))
    assert len(out.extra["results"]) == 3
    assert slot["query_class"] == "state"


# ── the other three tools, with their recorder made to raise ───────────────────────────────────────────────────


def test_a_raising_component_recorder_still_answers(slot, monkeypatch):
    monkeypatch.setattr(components_search, "_search_via_api", lambda ctx, a: None)
    monkeypatch.setattr(components_search, "record_search_outcome", _boom)
    out = OUTCOMES["keel_components_search"].handler({"keyword": "momentum"}, _ctx())
    assert out.extra["results"]


def test_a_raising_find_recorder_still_answers(slot, monkeypatch):
    monkeypatch.setattr(find, "record_find_outcome", _boom)

    def post(path, **kwargs):
        return {"question": "runs", "cards": [{"ref": "btr_1"}]}

    with _toolsets.level1_context(ON):
        out = OUTCOMES["keel_find"].handler({"question": "runs", "ref": "str_a@2"}, _ctx(post=post))
    assert out.extra["cards"] == [{"ref": "btr_1"}]


def test_a_raising_help_recorder_still_answers(slot, monkeypatch):
    monkeypatch.setattr(help_tool, "record_served", _boom)
    result = help_tool._handler({"topic": "capability_boundaries"}, ToolContext())
    assert result.extra["topic"] == "capability_boundaries"


def test_a_help_miss_raises_its_own_error_when_the_recorder_raises(slot, monkeypatch):
    monkeypatch.setattr(help_tool, "record_outcome", _boom)
    with pytest.raises(KeelError) as raised:
        help_tool._handler({"topic": "capability_boundariez"}, ToolContext())
    assert raised.value.error_code == "not_found"


def test_control_a_help_miss_is_still_not_found(slot):
    with pytest.raises(KeelError) as raised:
        help_tool._handler({"topic": "capability_boundariez"}, ToolContext())
    assert raised.value.error_code == "not_found"
    assert slot == {"zero_result": True}
