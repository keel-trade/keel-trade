"""An empty strategy search says why and names the next call (Q-10943).

L4-C4 (both arms): a new account's first ``keel strategy search`` answered ``results: []`` and nothing else, so the
agent had no next step from it. With a ``query`` an empty page also read as "no such strategy" while the search matches
names only. Level 1 on, the first page that finds nothing says so and carries ``next_call``: without a query, the
library (``keel_library_list``); with one, the same search without it. Level 1 off: today's answer.

SEED (recorded in the commit): ``empty_search_next`` returning ``{}`` reds both empty arms; the found-rows control and
the level 1 off control stay green.
"""

from __future__ import annotations

from unittest.mock import MagicMock

from keel.tools.outcomes import _bootstrap, _toolsets, get
from keel.tools.outcomes._base import ToolContext


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset())


def _search(rows: list[dict], args: dict, state=ON) -> dict:
    client = MagicMock()

    def fake_get(path, **_kw):
        if path == "/v1/strategies":
            return {"data": rows if not _kw.get("kind") else [], "pagination": {}}
        if path == "/v1/deployments":
            return {"data": [], "pagination": {}}
        return {}

    client.get.side_effect = fake_get
    ctx = ToolContext(api_client=client, app_url="https://app.usekeel.io", is_tty=False)
    with _toolsets.level1_context(state):
        return get("keel_strategy_search").handler(args, ctx).to_envelope()


def test_an_empty_account_names_the_library() -> None:
    env = _search([], {})
    assert env["results"] == []
    assert env["next_call"]["tool"] == "keel_library_list"
    assert "no strategy yet" in env["hint"] and "keel_library_fork" in env["hint"]


def test_a_query_that_matches_nothing_says_names_only() -> None:
    env = _search([], {"query": "momentum"})
    assert env["results"] == []
    assert "'momentum'" in env["hint"] and "names only" in env["hint"]
    assert env["next_call"]["tool"] == "keel_strategy_search"
    assert env["next_call"]["args"] == {}


def test_control_a_page_with_rows_carries_no_empty_words() -> None:
    env = _search([{"strategy_id": "str_a", "name": "a", "current_sequence": 1}], {})
    assert env["results"] and "hint" not in env and "next_call" not in env


def test_control_level1_off_is_todays_answer() -> None:
    env = _search([], {}, _toolsets.LEVEL1_OFF)
    assert env["results"] == [] and "hint" not in env and "next_call" not in env
