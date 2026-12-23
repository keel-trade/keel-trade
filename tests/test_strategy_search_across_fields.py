"""keel_strategy_search reads keel-api's search block (agent-surface-quality Q1 to Q3).

keel-api now ranks a search by words across a strategy's fields and answers, beside the page, ``search``: the query
class, whether it widened, and when nothing matched the count of strategies, the three nearest names and the
``keel_find`` call that reads the account by the field a word names. This tool:

- an empty page with that block states the count and the nearest names and names the ``keel_find`` call (the facets
  filter keel-api chose, or the overview), with the nearest ids beside it;
- with ``keel_find`` not served, the call is the same search without ``query``;
- a widened answer with rows says how the words were read (a corrected word; some words only);
- a keel-api that sends no block matched names only, and the answer says so, as before
  (``test_strategy_search_empty_next.py``);
- ``outcome_fields`` gives lane M's audit fields from the result.

SEED (reversed by reversing the edit): ``empty_search_next`` ignoring ``searched`` -> the two block arms red (the
names-only words come back); the old-server control stays green.
"""

from __future__ import annotations

from unittest.mock import MagicMock

from keel.tools.outcomes import _bootstrap, _toolsets, get
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes.strategy_search import outcome_fields


_bootstrap()

FIND_ON = _toolsets.Level1State(on=True, capabilities=frozenset({"find", "overview"}))
FIND_OFF = _toolsets.Level1State(on=True, capabilities=frozenset())

NEAREST = [
    {"strategy_id": "str_aaaaaaaa", "name": "qdp-walk-a1-ma"},
    {"strategy_id": "str_bbbbbbbb", "name": "qdp-walk-a1-mom"},
    {"strategy_id": "str_cccccccc", "name": "qdp-walk-a1-ma-fork"},
]


def _search(rows: list[dict], args: dict, searched: dict | None, state=FIND_ON) -> dict:
    client = MagicMock()

    def fake_get(path, **kw):
        if path == "/v1/strategies":
            if kw.get("kind"):
                return {"data": [], "pagination": {}}
            body = {"data": rows, "pagination": {}}
            if searched is not None:
                body["search"] = searched
            return body
        if path == "/v1/deployments":
            return {"data": [], "pagination": {}}
        return {}

    client.get.side_effect = fake_get
    ctx = ToolContext(api_client=client, app_url="https://app.usekeel.io", is_tty=False)
    with _toolsets.level1_context(state):
        return get("keel_strategy_search").handler(args, ctx).to_envelope()


def test_empty_with_block_states_count_nearest_and_find_call() -> None:
    searched = {
        "query_class": "words",
        "widened": False,
        "matched": 0,
        "total": 9,
        "nearest": NEAREST,
        "find": {"question": "facets", "where": {"kind": "strategy", "components": "ROC"}},
    }
    env = _search([], {"query": "roc live"}, searched)
    assert env["results"] == []
    assert "holds 9 strategies" in env["hint"]
    assert "qdp-walk-a1-ma, qdp-walk-a1-mom, qdp-walk-a1-ma-fork" in env["hint"]
    assert "names only" not in env["hint"]
    assert env["next_call"]["tool"] == "keel_find"
    assert env["next_call"]["args"] == searched["find"]
    assert "ROC" in env["next_call"]["reason"]
    assert env["nearest"] == NEAREST


def test_empty_with_block_and_no_find_names_the_full_list() -> None:
    searched = {
        "query_class": "name",
        "widened": False,
        "total": 1,
        "nearest": NEAREST[:1],
        "find": {"question": "overview"},
    }
    env = _search([], {"query": "zebra"}, searched, FIND_OFF)
    assert "holds 1 strategy;" in env["hint"]
    assert env["next_call"]["tool"] == "keel_strategy_search" and env["next_call"]["args"] == {}


def test_control_old_server_without_block_says_names_only() -> None:
    env = _search([], {"query": "momentum"}, None)
    assert "names only" in env["hint"] and "nearest" not in env


def test_widened_rows_say_how_the_words_were_read() -> None:
    row = {"strategy_id": "str_a", "name": "qdp-walk-a1-r4-s0-macd-trader", "current_sequence": 1}
    env = _search(
        [row],
        {"query": "mcad"},
        {"query_class": "name", "widened": True, "corrected": {"mcad": "macd"}},
    )
    assert (
        env["note"]
        == "No strategy on this account holds 'mcad'; these match 'macd', one letter away."
    )
    env = _search([row], {"query": "macd zebra"}, {"query_class": "words", "widened": True})
    assert "matches every word of 'macd zebra'" in env["note"]
    # control: a search that matched as asked carries no note
    env = _search([row], {"query": "macd"}, {"query_class": "name", "widened": False})
    assert "note" not in env


def test_outcome_fields() -> None:
    assert outcome_fields("zebra", {"results": []}, {"query_class": "name", "widened": False}) == {
        "zero_result": True,
        "result_count": "0",
        "query_class": "name",
        "widened": False,
    }
    rows = {"results": [{}] * 7}
    assert (
        outcome_fields("a b", rows, {"query_class": "words", "widened": True})["result_count"]
        == "6-20"
    )
    assert outcome_fields(None, {"results": [{}]}, None) == {
        "zero_result": False,
        "result_count": "1",
        "query_class": "none",
        "widened": False,
    }
