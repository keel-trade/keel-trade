"""The all-books monitor says when nothing is running and names a first step; ``left_off`` sits before the rows.

``keel_live_monitor`` with no arguments answered ``deployments: []`` and nothing else on an account with no book (97 of
the 134 orgs that called only this and the status read had none, report J §3 #1), and its ``left_off`` pointer came
after every book's rows (report H §3.3). Agent-surface-quality spec 01 §4 K (lane K3). One or two lines on the answer: a fact about this result with a ready
call, near the top of what the model reads, only when its condition holds, offered and never required (spec §3,
ASQ-15). Level 1 on (every account); off, the answer is today's. Each arm has a condition arm (the line appears), a
control arm (the condition does not hold: no line) and a position assertion.

SEEDS (each run on 2026-12-21 and reversed by reversing the edit):

* ``_monitor_next.nothing_running_blocks`` returning ``{}`` -> the three nothing-running arms red, the six others
  stay green.
* ``nothing_running_words`` answering ``NOTHING_RUNNING`` for a failed paper read -> only
  ``test_control_a_paper_read_that_failed_is_not_nothing_running`` reds.
* ``**lead_blocks`` put back after ``"data"`` in ``live_monitor._handler`` -> the two position arms red
  (``left_off`` before the rows, ``nothing_running`` before the rows).
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest
from keel.tools.outcomes import _bootstrap, _toolsets, get
from keel.tools.outcomes._base import ToolContext


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset(_toolsets.LEVEL1_CAPABILITIES))
#: The hosted connector's caller (every account in production): level 1 on with the new hosted definitions, which is
#: where the hosted list carries ``keel_find`` and ``keel_record``.
HOSTED = _toolsets.Level1State(
    on=True, capabilities=frozenset(_toolsets.LEVEL1_CAPABILITIES), hosted_definitions="new"
)
OFF = _toolsets.LEVEL1_OFF


def _ctx(client) -> ToolContext:
    return ToolContext(api_client=client, app_url="https://app.usekeel.io", is_tty=False)


def _keys_before(env: dict, key: str, later: str) -> bool:
    """``key`` comes before ``later`` in the answer: the text a hosted model reads is the answer in key order."""
    keys = list(env)
    return key in keys and later in keys and keys.index(key) < keys.index(later)


# ── The all-books monitor: nothing running, and where things stood ─────────────────────────────────────────────────

_NO_BOOKS = {
    "real": {"capital_class": "real", "deployments": []},
    "practice": {"capital_class": "practice", "deployments": []},
}
_ONE_PAPER = {
    "real": {"capital_class": "real", "deployments": []},
    "practice": {
        "capital_class": "practice",
        "deployments": [{"deployment_id": "dep_p", "name": "Paper one", "status": "LIVE"}],
    },
}
_ONE_REAL = {
    "real": {"capital_class": "real", "deployments": [{"deployment_id": "dep_r", "name": "Real"}]},
    "practice": {"capital_class": "practice", "deployments": []},
}


def _monitor(state, summaries: dict, *, strategies=None, paper_fails: bool = False):
    """The no-argument monitor over a faked keel-api. ``strategies``: the list route's answer, or an exception to
    raise. Returns the answer and the paths read."""
    from keel.errors import KeelError

    read: list[str] = []

    def fake_get(path, *, headers=None, **params):
        read.append(path)
        if path == "/v1/deployments/portfolio/summary":
            cls = params.get("capital_class", "real")
            if cls == "practice" and paper_fails:
                raise KeelError("paper unavailable", error_code="server_error")
            return summaries[cls]
        if path == "/v1/strategies":
            if isinstance(strategies, Exception):
                raise strategies
            return {"data": list(strategies or []), "pagination": {}}
        return {}

    client = MagicMock()
    client.get.side_effect = fake_get
    with _toolsets.level1_context(state):
        env = get("keel_live_monitor").handler({}, _ctx(client)).to_envelope()
    return env, read


def test_a_monitor_with_nothing_running_names_the_newest_strategy(paper_sdk_released):
    env, read = _monitor(
        ON, _NO_BOOKS, strategies=[{"strategy_id": "str_new", "name": "HYPE trend"}]
    )
    assert env["nothing_running"] == (
        "Nothing is running on this account: no paper run and no real-money strategy."
    )
    call = env["next_call"]
    assert call["tool"] == "keel_strategy_get" and call["args"] == {"strategy_id": "str_new"}
    assert "HYPE trend" in call["reason"] and "keel_paper_deploy" in call["reason"]
    assert read.count("/v1/strategies") == 1  # one read, on the empty path only
    # Near the top: before the (empty) rows.
    assert _keys_before(env, "nothing_running", "data") and _keys_before(env, "next_call", "data")


def test_a_monitor_on_an_account_with_no_strategy_names_the_library(paper_sdk_released):
    env, _read = _monitor(ON, _NO_BOOKS, strategies=[])
    assert env["nothing_running"].startswith("Nothing is running on this account")
    assert env["next_call"]["tool"] == "keel_library_list" and env["next_call"]["args"] == {}
    assert "no strategy yet" in env["next_call"]["reason"]


def test_a_strategies_read_that_fails_guesses_no_step(paper_sdk_released):
    from keel.errors import KeelError

    env, _read = _monitor(ON, _NO_BOOKS, strategies=KeelError("down", error_code="server_error"))
    assert env["nothing_running"].startswith("Nothing is running on this account")
    assert "next_call" not in env


@pytest.mark.parametrize("summaries", [_ONE_PAPER, _ONE_REAL], ids=["a paper run", "a real book"])
def test_control_a_monitor_with_a_book_says_nothing_about_a_first_step(
    paper_sdk_released, summaries
):
    env, read = _monitor(ON, summaries, strategies=[{"strategy_id": "str_new", "name": "X"}])
    assert "nothing_running" not in env and "next_call" not in env
    assert "/v1/strategies" not in read  # the list is read only when nothing runs


def test_control_a_paper_read_that_failed_is_not_nothing_running(paper_sdk_released):
    """Could not tell is its own state: the paper read failed, so the account is not said to run nothing."""
    env, read = _monitor(ON, _NO_BOOKS, strategies=[], paper_fails=True)
    assert "paper_unavailable" in env  # not vacuous: the read did fail
    assert "nothing_running" not in env and "next_call" not in env
    assert "/v1/strategies" not in read


def test_control_the_monitor_with_level_1_off_is_todays_answer(paper_sdk_released):
    env, read = _monitor(OFF, _NO_BOOKS, strategies=[{"strategy_id": "str_new", "name": "X"}])
    assert not {"nothing_running", "next_call", "left_off"} & set(env)
    assert "/v1/strategies" not in read
    assert env["data"] == _NO_BOOKS["real"]  # not vacuous: the summary answered


def test_the_monitors_left_off_sits_before_the_rows(paper_sdk_released, monkeypatch):
    """A returning account: where things stood is named before the books' rows, not after them (report H §3.3)."""
    from keel.tools.outcomes._handoff import LEFT_OFF_REASON
    from keel.tools.outcomes._mcp_adapter import live_result

    monkeypatch.setenv("KEEL_SERVER_PROFILE", "listed")
    monkeypatch.setenv("KEEL_LISTED_PAPER_HOSTS", "all")
    env, _read = _monitor(HOSTED, _ONE_PAPER)
    assert env["left_off"]["reason"] == LEFT_OFF_REASON
    assert _keys_before(env, "left_off", "data")
    assert "paper" in env and _keys_before(env, "left_off", "paper")
    text = live_result(json.dumps(env, default=str), "keel_live_monitor").content[0].text
    assert 0 < text.index('"left_off"') < text.index('"data"')


def test_a_surface_that_reads_no_paper_speaks_for_real_money_only():
    """A hosted list without paper reads the real summary alone, so only that class is spoken for; and a summary in
    a shape that is not known to be empty says nothing."""
    from keel.tools.outcomes._monitor_next import (
        NOTHING_RUNNING,
        NOTHING_RUNNING_REAL,
        nothing_running_words,
    )

    empty = {"capital_class": "real", "deployments": []}
    assert nothing_running_words(empty, {}, paper_read=False) == NOTHING_RUNNING_REAL
    assert nothing_running_words(empty, {}, paper_read=True) == NOTHING_RUNNING
    assert nothing_running_words({"capital_class": "real"}, {}, paper_read=True) is None
    assert nothing_running_words(None, {}, paper_read=True) is None
