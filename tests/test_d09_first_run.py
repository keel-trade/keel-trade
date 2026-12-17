"""D-09: a paper start says when its first run is, and may choose the next scheduled run (lane D09).

Founder 2026-12-16: "default to trade now and not wait for the rebalance, people want that feedback". keel-api's
paper start has always run at once (the eager eval, or the deploy request with the run-on-start switch on); it now
takes the live deploy's ``start_now`` and answers ``first_trade`` when the caller chose. ``keel_paper_deploy``
(level 1, ``books_events``):

* ``first_run`` omitted: the body is today's (keel-api's default is now); the answer says the first run is now.
* ``first_run: "now"``: ``start_now: true`` is sent.
* ``first_run: "next_scheduled_run"``: ``start_now: false`` is sent; the answer says the next scheduled run and when,
  and the receipt card's ``first_trade`` says so.
* Level 1 off: today's request and answer, and the input is refused before any request.
* ``keel_paper_control`` replace: ``first_run`` rides keel-api's ``/replace`` as ``start_now`` the same way, and the
  answer says when the new run first runs.

SEEDS (2026-12-16, each reversed by reversing the edit):
* ``body["start_now"] = first_run == FIRST_RUN_NOW`` -> ``... != ...``: the ``now`` and ``next`` arms red on the body.
* ``first_trade_block`` reading ``first_trade`` as always ``now``: the ``next`` arm reds on the words; the
  ``omitted`` arm stays green (control).
* ``body["start_now"] = first_run == "now"`` -> ``!=`` in ``paper_control``: the replace arm reds on the body; its
  omitted control stays green.
"""

from __future__ import annotations

import pytest
from keel.errors import KeelError
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._base import ToolContext


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset({"books_events", "books_return"}))
CREATED = {
    "deployment_id": "dep_new",
    "strategy_id": "str_a",
    "status": "LIVE",
    "schedule": "0 */4 * * *",
    "simulated_capital": 10000,
    "venue": {"code": "PAPER", "capital_class": "practice"},
}


class Recorder:
    """A ``KeelClient`` stand-in: records (method, path, json) and answers from a route table; an unknown route
    fails the test."""

    def __init__(self, routes: dict) -> None:
        self.routes = routes
        self.calls: list[tuple[str, str, object]] = []

    def post(self, path, json=None, *, headers=None, **params):
        self.calls.append(("POST", path, json))
        if ("POST", path) not in self.routes:
            raise AssertionError(f"unexpected POST {path}")
        return self.routes[("POST", path)]


def _run(tool: str, args: dict, client, state):
    ctx = ToolContext(api_client=client, app_url="https://app.usekeel.io")
    with _toolsets.level1_context(state):
        return OUTCOMES[tool].handler(args, ctx).to_envelope()


NEXT_AT = "2026-12-17T00:00:00Z"
NOW_WORDS = (
    "First run: now. It decides on the latest closed bar and fills, simulated at live prices, within about a minute; "
    "its P&L including open positions is measured from those fills."
)
NEXT_WORDS = (
    "First run: its next scheduled run, 17 Dec 2026 at 00:00 UTC. Nothing runs or fills before it, so its P&L is "
    "not measured until then."
)


def _start(args: dict, answer: dict, state=ON):
    client = Recorder({("POST", "/v1/paper"): {**CREATED, "next_run_at": NEXT_AT, **answer}})
    env = _run("keel_paper_deploy", {"strategy_id": "str_a", **args}, client, state)
    assert len(client.calls) == 1
    return client.calls[0][2], env


def test_omitted_the_body_is_todays_and_the_answer_says_now(paper_sdk_released):
    body, env = _start({}, {})
    assert body == {"strategy_id": "str_a", "simulated_capital": 10000}
    assert env["first_trade"] == {"when": "now", "text": NOW_WORDS}
    assert env["run_notes"].endswith("\n" + NOW_WORDS)
    assert env["render"]["paper"]["first_trade"] == "now"


def test_now_sends_start_now_true(paper_sdk_released):
    body, env = _start({"first_run": "now"}, {"first_trade": "now"})
    assert body == {"strategy_id": "str_a", "simulated_capital": 10000, "start_now": True}
    assert env["first_trade"]["when"] == "now"


def test_next_scheduled_run_sends_start_now_false_and_says_when(paper_sdk_released):
    body, env = _start({"first_run": "next_scheduled_run"}, {"first_trade": "next_scheduled_run"})
    assert body == {"strategy_id": "str_a", "simulated_capital": 10000, "start_now": False}
    assert env["first_trade"] == {"when": "next_scheduled_run", "at": NEXT_AT, "text": NEXT_WORDS}
    assert env["run_notes"].endswith("\n" + NEXT_WORDS)
    assert env["render"]["paper"]["first_trade"] == "next_scheduled_run"


def test_off_the_answer_is_todays_and_the_input_is_refused_before_any_request(paper_sdk_released):
    off = _toolsets.Level1State(on=False, capabilities=frozenset())
    body, env = _start({}, {}, state=off)
    assert body == {"strategy_id": "str_a", "simulated_capital": 10000}
    assert "first_trade" not in env and "first_trade" not in env["render"]["paper"]
    assert "First run" not in env["run_notes"]
    client = Recorder({})
    with pytest.raises(KeelError):
        _run("keel_paper_deploy", {"strategy_id": "str_a", "first_run": "now"}, client, off)
    assert client.calls == []


def _replace(args: dict, answer: dict):
    from keel.tools.outcomes import paper_control

    client = Recorder(
        {("POST", "/v1/paper/dep_p/replace"): {**CREATED, "restarted_from": "dep_p", **answer}}
    )
    ctx = ToolContext(api_client=client, app_url="https://app.usekeel.io")
    with _toolsets.level1_context(ON):
        env = paper_control._handler(
            {"deployment_id": "dep_p", "action": "replace", **args}, ctx
        ).to_envelope()
    return client.calls[0][2], env


def test_a_replace_may_wait_for_its_next_scheduled_run():
    body, env = _replace(
        {"first_run": "next_scheduled_run"},
        {"first_trade": "next_scheduled_run", "next_run_at": NEXT_AT},
    )
    assert body == {"start_now": False}
    assert env["first_trade"]["when"] == "next_scheduled_run"
    assert env["run_notes"].endswith(NEXT_WORDS)


def test_control_a_replace_that_chose_nothing_sends_todays_body_and_says_now():
    body, env = _replace(
        {"reason": "v3 cuts turnover"}, {"book": {"applied": {"reason": "v3 cuts turnover"}}}
    )
    assert body == {"reason": "v3 cuts turnover"}
    assert env["first_trade"] == {"when": "now", "text": NOW_WORDS}
