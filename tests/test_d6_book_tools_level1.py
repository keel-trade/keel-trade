"""The book tools at level 1 (quant-direction-and-plans lane D6; tool spec §3.1 T2, T3; X9, X10, X11, X15).

What the lane added to the outcome files it owns, each held dark by lane D1's switch (capability ``books_events``,
``books_return``):

* ``keel_paper_deploy``: the version, what the book rests on, its terms, the book it follows, a repeat-safe key
  (``Idempotency-Key``); the answer's ``book`` block, checked against the service's echo, and its words.
* ``keel_paper_control``: ``replace`` (``POST /v1/paper/{id}/replace``, a stop and a start that do both or neither)
  taking every optional input of the start; a reason on a stop, an update and a replace; a stop that answers with
  the book's final state (``POST …/stop?include=final_state``).
* ``keel_live_monitor``: one paper book's facts (``GET /v1/paper/{id}/book``) and its record per bar against Keel's
  run (``GET /v1/paper/{id}/comparison``); the all-books rows' return including open positions
  (``include=book_return``) and what ``total_pnl`` means.
* X11 (Q-9642): with level 1 on, the three tools' descriptions name only tools the default local server lists, and
  the guard's suggestion names the live tool only where it is listed.
* X9 (Q-9639): the go-live size that respects the backtest's minimum, in words, when the service serves it.

Off must equal today: with level 1 off every request, answer, description and refusal is today's, and a level 1
input is refused before any request.

Every arm drives the real handler over a recording client; no arm talks to a network (the suite's airlock).
"""

from __future__ import annotations

import re

import pytest
from keel.errors import KeelError, translate_http_error
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._base import ToolContext


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset({"books_events", "books_return"}))
ON_ELSEWHERE = _toolsets.Level1State(on=True, capabilities=frozenset({"overview"}))
TELEMETRY = {"X-Keel-Agent-Telemetry": "1"}
NOT_FOUND_BODY = (
    '{"type": "about:blank", "title": "Not Found", "status": 404, "detail": "Not found"}'
)


class Recorder:
    """A ``KeelClient`` stand-in: records (method, path, json, headers, params) and answers from a route table.
    An unknown route fails the test, so an extra request cannot pass unseen."""

    def __init__(self, routes: dict[tuple[str, str], object]) -> None:
        self.routes = routes
        self.calls: list[tuple[str, str, object, dict | None, dict]] = []

    def _answer(self, method, path, json, headers, params):
        self.calls.append((method, path, json, headers, dict(params)))
        if (method, path) not in self.routes:
            raise AssertionError(f"unexpected {method} {path}")
        answer = self.routes[(method, path)]
        if isinstance(answer, BaseException):
            raise answer
        return answer() if callable(answer) else answer

    def get(self, path, *, headers=None, **params):
        return self._answer("GET", path, None, headers, params)

    def post(self, path, json=None, *, headers=None, **params):
        return self._answer("POST", path, json, headers, params)

    def delete(self, path, **params):
        return self._answer("DELETE", path, None, None, params)


def _ctx(client) -> ToolContext:
    return ToolContext(api_client=client, app_url="https://app.usekeel.io")


def _raw_replace(args: dict, client):
    """``keel_paper_control``'s own handler, under level 1 on, past the declared-choices wrapper: the registered
    tool's ``action`` enum does not carry ``replace`` until the adapters learn a level 1 enum value (handed to lane
    D1 and the coordinator in ``handoffs/D6.md``; see ``test_replace_reaches_the_handler_through_the_registry``)."""
    from keel.tools.outcomes import paper_control

    with _toolsets.level1_context(ON):
        return paper_control._handler(args, _ctx(client)).to_envelope()


def _run(tool: str, args: dict, client, state=None):
    if state is None:
        return OUTCOMES[tool].handler(args, _ctx(client)).to_envelope()
    with _toolsets.level1_context(state):
        return OUTCOMES[tool].handler(args, _ctx(client)).to_envelope()


CREATED = {
    "deployment_id": "dep_new",
    "strategy_id": "str_a",
    "status": "LIVE",
    "schedule": "0 */4 * * *",
    "simulated_capital": 10000,
    "venue": {"code": "PAPER", "capital_class": "practice"},
}

BOOK_ON_START = {
    "applied": {
        "commit_id": "cmt_v2",
        "rests_on": ["btr_one"],
        "terms": ["rec_t1"],
        "follows_book": "dep_old",
    },
    "promised": {
        "rests_on": {"basis": "named", "refs": ["btr_one"], "detail": None, "stored": True},
        "terms": ["rec_t1"],
        "run_that_would_give_one": None,
    },
    "follows": "dep_old",
}

START_ARGS = {
    "strategy_id": "str_a",
    "commit_id": "cmt_v2",
    "rests_on": ["btr_one"],
    "terms": ["rec_t1"],
    "follows_book": "dep_old",
    "repeat_key": "agent-try-1",
}


# ── Off equals today ────────────────────────────────────────────────────────────────────────────────────────────


def test_off_the_book_tools_send_todays_requests_and_publish_todays_copy(paper_sdk_released):
    """Level 1 off (the suite's pinned caller): today's request for a start, a stop, an update and an overview, no
    level 1 input in any published schema, today's descriptions.

    SEED (2026-12-14, reversed by edit): ``final_state = action == "stop"`` (dropping the switch) reds this arm
    (the stop posts to ``/stop`` instead of today's ``DELETE``)."""
    from keel.tools.outcomes._base import level1_schema_view
    from keel.tools.outcomes._mcp_adapter import effective_description
    from keel.tools.outcomes.live_monitor import _DESCRIPTION, _PAPER_SENTENCE
    from keel.tools.outcomes.paper_control import PAPER_CONTROL_DESCRIPTION
    from keel.tools.outcomes.paper_deploy import PAPER_DEPLOY_DESCRIPTION

    client = Recorder(
        {
            ("POST", "/v1/paper"): dict(CREATED),
            ("DELETE", "/v1/paper/dep_p"): None,
            ("POST", "/v1/paper/dep_p/update"): {"deployment_id": "dep_p", "status": "LIVE"},
        }
    )
    env = _run("keel_paper_deploy", {"strategy_id": "str_a"}, client)
    _run("keel_paper_control", {"deployment_id": "dep_p", "action": "stop"}, client)
    _run("keel_paper_control", {"deployment_id": "dep_p", "action": "update"}, client)
    assert client.calls == [
        ("POST", "/v1/paper", {"strategy_id": "str_a", "simulated_capital": 10000}, None, {}),
        ("DELETE", "/v1/paper/dep_p", None, None, {}),
        ("POST", "/v1/paper/dep_p/update", None, None, {}),
    ]
    assert "book" not in env and "book_notes" not in env
    for name, today in (
        ("keel_paper_deploy", PAPER_DEPLOY_DESCRIPTION),
        ("keel_paper_control", PAPER_CONTROL_DESCRIPTION),
        ("keel_live_monitor", _DESCRIPTION + _PAPER_SENTENCE),
    ):
        tool = OUTCOMES[name]
        assert effective_description(tool) == today
        published = level1_schema_view(tool.input_schema)
        assert not any("x-level1" in spec for spec in published["properties"].values())
    assert set(level1_schema_view(OUTCOMES["keel_paper_control"].input_schema)["properties"]) == {
        "deployment_id",
        "action",
    }


@pytest.mark.parametrize("state", [None, ON_ELSEWHERE], ids=["off", "on-without-books_events"])
def test_off_replace_and_a_reason_are_refused_before_any_request(paper_sdk_released, state):
    """``replace`` is refused exactly as an unknown action is today; a ``reason`` is refused by the level 1 guard.
    Nothing is sent. The same for a caller whose service does not list ``books_events``."""
    client = Recorder({})
    with pytest.raises(KeelError) as unknown:
        _run("keel_paper_control", {"deployment_id": "dep_p", "action": "replace"}, client, state)
    with pytest.raises(KeelError) as bogus:
        _run("keel_paper_control", {"deployment_id": "dep_p", "action": "bogus"}, client, state)
    # exactly as an unknown action is refused today: the same code and the same words
    assert unknown.value.error_code == bogus.value.error_code
    assert str(unknown.value) == str(bogus.value).replace("bogus", "replace")
    assert "replace" in str(unknown.value)
    with pytest.raises(KeelError) as reason:
        _run(
            "keel_paper_control",
            {"deployment_id": "dep_p", "action": "stop", "reason": "why"},
            client,
            state,
        )
    assert reason.value.detail["reason"] == "level1_input_unsupported"
    with pytest.raises(KeelError) as start:
        _run("keel_paper_deploy", START_ARGS, client, state)
    assert start.value.detail["reason"] == "level1_input_unsupported"
    assert client.calls == []


# ── keel_paper_deploy ───────────────────────────────────────────────────────────────────────────────────────────


def test_on_a_start_sends_the_inputs_the_key_and_asks_for_the_book(paper_sdk_released):
    """The version, what it rests on, its terms and the book it follows go in the body; the repeat key in the
    Idempotency-Key header; ``include=book`` is asked; the block rides the answer with its words.

    SEED (reversed by edit): sending ``repeat_key`` in the body reds the body and header assertions."""
    client = Recorder({("POST", "/v1/paper"): {**CREATED, "book": BOOK_ON_START}})
    env = _run("keel_paper_deploy", START_ARGS, client, ON)
    method, path, body, headers, params = client.calls[0]
    assert len(client.calls) == 1 and (method, path) == ("POST", "/v1/paper")
    assert body == {
        "strategy_id": "str_a",
        "simulated_capital": 10000,
        "commit_id": "cmt_v2",
        "rests_on": ["btr_one"],
        "terms": ["rec_t1"],
        "follows_book": "dep_old",
    }
    assert headers == {"Idempotency-Key": "agent-try-1"}
    assert params == {"include": "book"}
    assert env["book"] == BOOK_ON_START
    assert env["book_notes"] == [
        "Rests on btr_one (as named at its start). Terms: rec_t1 (Keel serves no verdict on a book's terms yet).",
        "Follows dep_old in its slot (a reference: nothing was stopped).",
    ]


def test_on_a_plain_start_asks_for_the_book_and_reads_the_fallback(paper_sdk_released):
    """With no level 1 input the body is today's, the block is asked for, and "nothing promised" is said with the
    run that would give one."""
    book = {
        "promised": {
            "rests_on": {"basis": "nothing_promised", "refs": [], "detail": None, "stored": True},
            "terms": [],
            "run_that_would_give_one": {"strategy_id": "str_a", "commit_id": "cmt_v2"},
        },
        "follows": None,
    }
    client = Recorder({("POST", "/v1/paper"): {**CREATED, "book": book}})
    env = _run("keel_paper_deploy", {"strategy_id": "str_a"}, client, ON)
    assert client.calls == [
        (
            "POST",
            "/v1/paper",
            {"strategy_id": "str_a", "simulated_capital": 10000},
            None,
            {"include": "book"},
        )
    ]
    assert env["book_notes"] == [
        "Rests on nothing: no result was named or found for its version; a backtest of cmt_v2 would give one."
    ]


def test_on_a_start_the_service_did_not_confirm_is_not_read_as_applied(paper_sdk_released):
    """An older service that ignored ``rests_on`` (no echo of it) answers ``unexpected_response``. Control: the
    same answer with the echo passes (the arm above)."""
    book = {**BOOK_ON_START, "applied": {"commit_id": "cmt_v2"}}
    client = Recorder({("POST", "/v1/paper"): {**CREATED, "book": book}})
    with pytest.raises(KeelError) as exc:
        _run("keel_paper_deploy", START_ARGS, client, ON)
    assert exc.value.error_code == "unexpected_response"
    assert exc.value.detail == {
        "reason": "level1_not_applied",
        "inputs": ["follows_book", "rests_on", "terms"],
    }


# ── keel_paper_control ──────────────────────────────────────────────────────────────────────────────────────────

REPLACED = {
    "deployment_id": "dep_new",
    "strategy_id": "str_a",
    "status": "LIVE",
    "restarted_from": "dep_p",
    "venue": {"code": "PAPER", "capital_class": "practice"},
    "book": {
        "applied": {"commit_id": "cmt_v3", "reason": "v3 cuts turnover", "simulated_capital": 1000},
        "promised": {
            "rests_on": {
                "basis": "latest_result",
                "refs": ["btr_v3"],
                "detail": None,
                "stored": True,
            },
            "terms": [],
            "run_that_would_give_one": None,
        },
        "follows": "dep_p",
        "replaced": "dep_p",
    },
}


def test_on_replace_stops_and_starts_in_one_call_and_says_so(paper_sdk_released):
    """``replace`` posts only the inputs given to the replace route and answers with the new run, the old one it
    replaced, and the book block in words.

    SEED (reversed by edit): posting the replace to ``/restart`` reds the call assertion."""
    client = Recorder({("POST", "/v1/paper/dep_p/replace"): REPLACED})
    env = _raw_replace(
        {
            "deployment_id": "dep_p",
            "action": "replace",
            "commit_id": "cmt_v3",
            "simulated_capital": 1000,
            "reason": "v3 cuts turnover",
        },
        client,
    )
    assert client.calls == [
        (
            "POST",
            "/v1/paper/dep_p/replace",
            {"commit_id": "cmt_v3", "simulated_capital": 1000, "reason": "v3 cuts turnover"},
            None,
            {},
        )
    ]
    assert env["deployment_id"] == "dep_new" and env["replaced"] == "dep_p"
    assert env["restarted_from"] == "dep_p"
    assert env["url"] == "https://app.usekeel.io/paper/dep_new"
    assert "book" not in env["result"]
    assert env["book_notes"] == [
        "Stopped dep_p and started dep_new, which follows it in its slot.",
        "Rests on btr_v3 (the account's latest result of this version as of its start).",
        "Reason recorded: v3 cuts turnover",
    ]


def test_on_a_replace_of_a_replaced_book_relays_the_services_refusal(paper_sdk_released):
    """409 ``BOOK_ALREADY_REPLACED`` is a coded conflict: it speaks for itself, naming the book that replaced it."""
    refusal = translate_http_error(
        409,
        '{"detail": "dep_p was already replaced by dep_new. Read that book.", "code": "BOOK_ALREADY_REPLACED"}',
    )
    client = Recorder({("POST", "/v1/paper/dep_p/replace"): refusal})
    with pytest.raises(KeelError) as exc:
        _raw_replace({"deployment_id": "dep_p", "action": "replace"}, client)
    assert "dep_new" in str(exc.value)
    assert client.calls == [("POST", "/v1/paper/dep_p/replace", {}, None, {})]


def test_replace_reaches_the_handler_through_the_registry(paper_sdk_released):
    """The registered tool (declared-choices wrapper included) takes ``replace`` while the service lists
    ``books_events`` (``_level1_enums``, round 3 lane R3-E); it was a strict xfail until then."""
    client = Recorder({("POST", "/v1/paper/dep_p/replace"): REPLACED})
    env = _run("keel_paper_control", {"deployment_id": "dep_p", "action": "replace"}, client, ON)
    assert env["deployment_id"] == "dep_new"


@pytest.mark.parametrize(
    ("gap", "words"),
    [
        (
            {
                "residual_bps": 0.0,
                "as_of": "2026-12-14T00:00:00+00:00",
                "measured": False,
                "status": "tracking",
            },
            "Last gap to its test: not measured yet (no same-period comparison exists).",
        ),
        (
            {"residual_bps": 12.5, "as_of": "2026-12-14T00:00:00+00:00", "measured": True},
            "Last gap to its test: +12.5 bps, as of 2026-12-14T00:00:00+00:00.",
        ),
        (None, "Last gap to its test: not measured yet (no comparison has been written)."),
    ],
    ids=["day0-not-measured", "measured", "no-comparison"],
)
def test_on_a_stop_answers_with_the_final_state(paper_sdk_released, gap, words):
    """X10's words: a gap that is not measured is never worded as agreement.

    SEED (reversed by edit): ``gap_line`` ignoring ``measured`` reds the day-0 arm (it reads "+0.0 bps
    (tracking)"); the measured arm stays green."""
    answer = {
        "deployment_id": "dep_p",
        "status": "STOPPED",
        "stopped_at": "2026-12-14T10:00:00+00:00",
        "book": {
            "applied": {"reason": "Sharpe fell under the bar"},
            "final_state": {"days_run": 41.2, "return_pct": 3.41, "last_gap": gap},
        },
    }
    client = Recorder({("POST", "/v1/paper/dep_p/stop"): answer})
    env = _run(
        "keel_paper_control",
        {"deployment_id": "dep_p", "action": "stop", "reason": "Sharpe fell under the bar"},
        client,
        ON,
    )
    assert client.calls == [
        (
            "POST",
            "/v1/paper/dep_p/stop",
            {"reason": "Sharpe fell under the bar"},
            None,
            {"include": "final_state"},
        )
    ]
    assert env["new_state"] == "Stopped"
    assert env["book_notes"] == [
        "Final state: ran 41.2 days; return +3.41% (its own equity curve).",
        words,
        "Reason recorded: Sharpe fell under the bar",
    ]


def test_on_a_stop_that_answers_204_never_reads_a_reason_as_recorded(paper_sdk_released):
    """An older service answers the stop alias 204: a sent reason is ``unexpected_response`` (it was not recorded);
    with no reason the stop stands and says the final state was not returned."""
    client = Recorder({("POST", "/v1/paper/dep_p/stop"): None})
    with pytest.raises(KeelError) as exc:
        _run(
            "keel_paper_control",
            {"deployment_id": "dep_p", "action": "stop", "reason": "done"},
            client,
            ON,
        )
    assert exc.value.detail == {"reason": "level1_not_applied", "inputs": ["reason"]}
    env = _run("keel_paper_control", {"deployment_id": "dep_p", "action": "stop"}, client, ON)
    assert client.calls[-1] == (
        "POST",
        "/v1/paper/dep_p/stop",
        None,
        None,
        {"include": "final_state"},
    )
    assert env["book_notes"] == ["The service did not return the run's final state."]


def test_on_an_update_sends_its_reason_and_checks_the_echo(paper_sdk_released):
    """An update with a reason posts it and reads ``book.applied.reason``; without one the update is today's call."""
    answer = {
        "deployment_id": "dep_p",
        "status": "LIVE",
        "deployed_version_string": "v4",
        "book": {"applied": {"reason": "newer signal"}},
    }
    client = Recorder({("POST", "/v1/paper/dep_p/update"): answer})
    env = _run(
        "keel_paper_control",
        {"deployment_id": "dep_p", "action": "update", "reason": "newer signal"},
        client,
        ON,
    )
    _run("keel_paper_control", {"deployment_id": "dep_p", "action": "update"}, client, ON)
    assert client.calls == [
        ("POST", "/v1/paper/dep_p/update", {"reason": "newer signal"}, None, {}),
        ("POST", "/v1/paper/dep_p/update", None, None, {}),
    ]
    # Q-9737 (J07): an update says first what it kept, the version named. SEED (reversed by reversing the edit):
    # the note off -> red.
    from keel.tools.outcomes.paper_control import UPDATE_NOTE

    assert env["version"] == "v4" and env["book_notes"] == [
        UPDATE_NOTE.format(version="v4"),
        "Reason recorded: newer signal",
    ]
    assert "resets nothing toward the go-live check" in env["book_notes"][0]
    assert "book" not in env["result"]


@pytest.mark.parametrize(
    ("action", "extra", "names"),
    [
        ("pause", {"reason": "x"}, "`reason` goes with action 'replace' or 'stop' or 'update'"),
        ("stop", {"commit_id": "cmt_v3"}, "`commit_id` goes with action 'replace'"),
        ("update", {"rests_on": ["btr_one"]}, "`rests_on` goes with action 'replace'"),
    ],
)
def test_on_an_input_its_action_does_not_take_is_refused_before_any_request(
    paper_sdk_released, action, extra, names
):
    client = Recorder({})
    with pytest.raises(KeelError) as exc:
        _run(
            "keel_paper_control", {"deployment_id": "dep_p", "action": action, **extra}, client, ON
        )
    assert exc.value.error_code == "usage_error"
    assert str(exc.value).startswith(names)
    assert client.calls == []


# ── keel_live_monitor ──────────────────────────────────────────────────────────────────────────────────────────

PAPER_ROW = {
    "deployment_id": "dep_p",
    "strategy_id": "str_a",
    "status": "PAUSED",
    "pause_reason": "idle",
    "venue": {"code": "PAPER", "capital_class": "practice"},
}

BOOK_READ = {
    "deployment_id": "dep_p",
    "status": "PAUSED",
    "slot": {
        "slot": "slot:dep_a",
        "books": ["dep_a", "dep_p"],
        "stretches": [
            {
                "deployment_id": "dep_a",
                "commit_id": "cmt_2",
                "version": "v2",
                "started_at": "2026-11-01",
                "ended_at": "2026-11-13",
                "days": 12.5,
                "return_pct": 1.8,
                "changed": {"how": "replaced", "reason": "v4 cuts turnover", "by": "dep_p"},
            },
            {
                "deployment_id": "dep_p",
                "commit_id": "cmt_4",
                "version": "v4",
                "started_at": "2026-11-13",
                "ended_at": None,
                "days": 31.0,
                "return_pct": None,
                "changed": {"how": None},
            },
        ],
        "truncated": False,
    },
    "promised": {
        "rests_on": {"basis": "latest_result", "refs": ["btr_v4"], "detail": None, "stored": False},
        "terms": ["rec_t1"],
        "run_that_would_give_one": None,
    },
    "version": {
        "running": {"commit_id": "cmt_4", "version": "v4"},
        "newest": {"commit_id": "cmt_6", "version": "v6"},
        "behind": 2,
        "on_newest": False,
    },
    "idle_pause": {"applies": False, "why": "not_running"},
    "gap": {
        "status": "tracking",
        "residual_bps": 0.0,
        "eval_count": 0,
        "is_day0": True,
        "measured": False,
    },
}

COMPARISON = {
    "as_of": "2026-12-14T00:00:00+00:00",
    "window_start": "2026-11-13T00:00:00+00:00",
    "window_end": "2026-12-14T00:00:00+00:00",
    "points": [
        {
            "at": f"2026-11-{13 + i:02d}T00:00:00+00:00",
            "paper": 1000.0 + i,
            "backtest": 1000.0 + 2 * i,
        }
        for i in range(3)
    ],
}

EQUITY = {
    "baseline_value": 1000.0,
    "current_value": 964.0,
    "points": [
        {"timestamp": "2026-11-13T00:00:00+00:00", "equity": 1000.0, "twr_pct": 0.0},
        {"timestamp": "2026-12-14T00:00:00+00:00", "equity": 964.0, "twr_pct": -3.6},
    ],
}


def _monitor_routes(extra: dict | None = None) -> dict:
    routes = {
        ("GET", "/v1/deployments/dep_p"): dict(PAPER_ROW),
        ("GET", "/v1/deployments/dep_p/stats"): {},
        ("GET", "/v1/deployments/dep_p/equity"): EQUITY,
        ("GET", "/v1/deployments/dep_p/executions"): [],
    }
    routes.update(extra or {})
    return routes


def test_on_a_paper_books_overview_reads_its_facts_and_its_record_per_bar(paper_sdk_released):
    """With level 1 on the overview also reads ``/book`` (every block) and ``/comparison``, neither as a visit, and
    says: its return and capital, why it is paused, the version it runs and the newest, what it rests on, its gap
    (not measured yet), and its slot's line in order.

    SEED (reversed by edit): dropping the telemetry header on the ``/book`` read reds the header assertion."""
    client = Recorder(
        _monitor_routes(
            {
                ("GET", "/v1/paper/dep_p/book"): BOOK_READ,
                ("GET", "/v1/paper/dep_p/comparison"): COMPARISON,
            }
        )
    )
    env = _run("keel_live_monitor", {"deployment_id": "dep_p"}, client, ON)
    reads = {(m, p): (h, q) for m, p, _j, h, q in client.calls}
    assert reads[("GET", "/v1/paper/dep_p/book")] == (
        TELEMETRY,
        {"include": "slot,promised,version,idle_pause,gap"},
    )
    assert reads[("GET", "/v1/paper/dep_p/comparison")] == (TELEMETRY, {})
    assert env["book"] == BOOK_READ
    assert env["comparison"]["points"][-1] == ["2026-11-15T00:00:00+00:00", 1002.0, 1004.0]
    assert env["comparison"]["source_points"] == 3
    notes = env["book_notes"]
    assert (
        notes[0]
        == "Return including open positions: -3.60%, capital $1,000.00 at its start, $964.00 now."
    )
    assert (
        notes[1]
        == "Paused because it had no owner visit for the idle period; resuming it is one call."
    )
    assert "Runs v4; the newest is v6 (2 behind)." in notes
    assert "Gap to its test: not measured yet (no same-period comparison exists)." in notes
    assert any(n.startswith("Rests on btr_v4 (the account's latest result") for n in notes)
    assert "No idle pause applies: it is not running." in notes
    slot = notes[notes.index("Its slot, oldest first:") + 1 :][:2]
    assert slot == [
        "- dep_a: v2, 2026-11-01 to 2026-11-13; 12.5 days; return +1.80%; replaced by dep_p: v4 cuts turnover",
        "- dep_p: v4, 2026-11-13 to now; 31 days; return not computable; running",
    ]
    assert notes[-1].startswith(
        "Record per bar against Keel's own run of its version over the same days"
    )


def test_on_a_failed_book_read_never_fails_the_overview(paper_sdk_released):
    client = Recorder(
        _monitor_routes(
            {
                ("GET", "/v1/paper/dep_p/book"): translate_http_error(404, NOT_FOUND_BODY),
                ("GET", "/v1/paper/dep_p/comparison"): translate_http_error(404, NOT_FOUND_BODY),
            }
        )
    )
    env = _run("keel_live_monitor", {"deployment_id": "dep_p"}, client, ON)
    assert env["data"]["deployment_id"] == "dep_p" and "book" not in env
    assert (
        "could not be read" in env["book_notes"][-2]
        and "could not be read" in env["book_notes"][-1]
    )


def test_off_a_paper_books_overview_reads_nothing_new(paper_sdk_released):
    """Control: level 1 off, the same overview makes no ``/book`` or ``/comparison`` read and serves no block."""
    client = Recorder(_monitor_routes())
    env = _run("keel_live_monitor", {"deployment_id": "dep_p"}, client)
    assert not [c for c in client.calls if c[1].startswith("/v1/paper/")]
    assert "book" not in env and "book_notes" not in env and "comparison" not in env


def test_on_the_all_books_read_asks_for_the_return_and_says_what_total_pnl_is(paper_sdk_released):
    """X15: both summaries ask ``include=book_return``; with the echo ``included`` the answer says ``total_pnl`` is
    realised only. Control: an older service (no ``included``) gets no such sentence."""
    row = {
        "deployment_id": "dep_p",
        "total_pnl": 0.0,
        "venue": {"code": "PAPER", "capital_class": "practice"},
        "book_return": {"return_pct_including_open": -3.6, "realized_pnl": 0.0},
    }
    summary = {"capital_class": "practice", "included": ["book_return"], "deployments": [row]}
    real = {"capital_class": "real", "included": ["book_return"], "deployments": []}
    client = Recorder({("GET", "/v1/deployments/portfolio/summary"): lambda: None})
    answers = iter([real, summary])
    client.routes[("GET", "/v1/deployments/portfolio/summary")] = lambda: next(answers)
    env = _run("keel_live_monitor", {}, client, ON)
    params = [q for _m, _p, _j, _h, q in client.calls]
    assert params == [
        {"capital_class": "real", "include": "book_return"},
        {"capital_class": "practice", "include": "book_return"},
    ]
    assert env["total_pnl_means"].startswith(
        "`total_pnl` on each row is realised profit on closed trades only."
    )
    older = iter([{"capital_class": "real", "deployments": []}, {**summary, "included": None}])
    client.routes[("GET", "/v1/deployments/portfolio/summary")] = lambda: next(older)
    assert "total_pnl_means" not in _run("keel_live_monitor", {}, client, ON)


# ── X11 (Q-9642): a next call is only ever a tool the surface lists ────────────────────────────────────────────

_TOOL_NAME = re.compile(r"\bkeel_[a-z_]+\b")


@pytest.fixture
def local_server(monkeypatch):
    """The default local server: ``keel mcp serve``'s surface, no ``KEEL_TOOLSETS``, the full profile."""
    import keel.surface as surface

    monkeypatch.setattr(surface, "_SURFACE", "local-mcp")
    monkeypatch.delenv("KEEL_TOOLSETS", raising=False)
    monkeypatch.delenv("KEEL_SERVER_PROFILE", raising=False)


def test_on_the_default_local_server_the_book_tools_name_only_listed_tools(
    paper_sdk_released, local_server
):
    """Every tool name in the three tools' level 1 descriptions and input descriptions, in every paper string's full
    form, and in the lane's own words, is a tool the default local server lists. Non-vacuity: the walk reads more
    than ten tool names and the live tools are not listed.

    SEED (reversed by edit): naming `keel_live_control` in ``PAPER_CONTROL_LEVEL1_DESCRIPTION`` reds this arm."""
    from keel.tools.outcomes import _paper_book, _paper_next
    from keel.tools.outcomes._mcp_adapter import effective_description, loaded_tool_names
    from keel.tools.outcomes._paper_strings import ALL_PAPER_STRINGS

    with _toolsets.level1_context(ON):
        loaded = set(loaded_tool_names(dict(OUTCOMES)))
        texts = []
        for name in ("keel_paper_deploy", "keel_paper_control", "keel_live_monitor"):
            tool = OUTCOMES[name]
            texts.append(effective_description(tool))
            texts.extend(
                str(spec.get("description", ""))
                for spec in tool.input_schema["properties"].values()
            )
        texts.extend(row.full for row in ALL_PAPER_STRINGS if isinstance(row.full, str))
        texts.extend(
            [
                _paper_next.live_tools_line(),
                _paper_next.control_tool_words("keel_live_control"),
                _paper_book.TOTAL_PNL_MEANS,
            ]
        )
    named = [n for text in texts for n in _TOOL_NAME.findall(text)]
    assert not {"keel_live_deploy", "keel_live_control"} & loaded
    assert len(named) > 10
    assert sorted(set(named) - loaded) == []


def test_the_guard_names_the_live_tool_only_where_it_is_listed(
    paper_sdk_released, local_server, monkeypatch
):
    """A live id sent to ``keel_paper_control``: the default local server is told where live deployments are acted
    on; a server that loads ``live-write`` is told ``use keel_live_control`` as today."""
    from keel.tools.outcomes._toolsets import live_write_opt_in

    routes = {
        ("POST", "/v1/paper/dep_live/pause"): translate_http_error(404, NOT_FOUND_BODY),
        ("GET", "/v1/deployments/dep_live"): {
            "deployment_id": "dep_live",
            "venue": {"code": "HYPERLIQUID", "capital_class": "real"},
        },
    }
    with pytest.raises(KeelError) as default:
        _run(
            "keel_paper_control",
            {"deployment_id": "dep_live", "action": "pause"},
            Recorder(dict(routes)),
        )
    assert default.value.error_code == "invalid_target"
    assert "keel_live_control" not in default.value.suggestion
    assert live_write_opt_in() in default.value.suggestion
    monkeypatch.setenv("KEEL_TOOLSETS", live_write_opt_in().split("=", 1)[1])
    with pytest.raises(KeelError) as loaded:
        _run(
            "keel_paper_control",
            {"deployment_id": "dep_live", "action": "pause"},
            Recorder(dict(routes)),
        )
    assert loaded.value.suggestion == "use keel_live_control"


# ── X9 (Q-9639) and D-03 (Q-10060): the go-live size is the app's, from the version going live ──────────────────


def test_the_go_live_size_says_the_apps_figure_or_why_there_is_none():
    """D-03 words: the app's suggested minimum, its run and version, the guide's other two amounts and the worst case
    at that size; a version with no backtest gets no size and the newest run is named as another version's. Controls:
    no backtest at all; no block (today's answer, nothing worded)."""
    from keel.tools.outcomes._paper_book import go_live_sizing_words

    block = {
        "sizing_usd": 750,
        "rule": "capital_guide_suggested_v1",
        "evidence": "matched",
        "version": 2,
        "commit_id": "cmt_v2",
        "backtest_run_id": "btr_v2",
        "capital_guide_minimum_usd": 500,
        "capital_guide_closest_usd": 1500,
        "max_drawdown_pct": 21.2,
        "worst_case_loss_usd": 159,
        "good_result": False,
        "newest_backtest_run_id": None,
        "newest_backtest_version": None,
    }
    assert go_live_sizing_words({"sizing_usd": 750, "sizing_with_minimum": block}) == (
        "Suggested minimum $750, the figure the app shows when you go live: the least v2, the version going live, "
        "needs to trade like its backtest btr_v2. It runs from $500; $1,500 tracks the backtest more closely. At "
        "$750 its worst tested drawdown costs about $159. This is what the strategy needs to place its trades, not "
        "how much to invest."
    )
    stale = {**block, "sizing_usd": None, "evidence": "stale", "version": 3, "backtest_run_id": None}
    stale.update(newest_backtest_run_id="btr_v2", newest_backtest_version=2)
    assert go_live_sizing_words({"sizing_usd": None, "sizing_with_minimum": stale}) == (
        "No suggested size: v3, the version going live, has no completed backtest. The newest backtest, btr_v2, is "
        "of v2, another version, so it does not size this one. Backtest v3 for its size."
    )
    none = {**stale, "evidence": "none", "newest_backtest_run_id": None, "newest_backtest_version": None}
    assert go_live_sizing_words({"sizing_with_minimum": none}) == (
        "No suggested size: v3, the version going live, has no completed backtest. Backtest it for its size."
    )
    assert go_live_sizing_words({"sizing_usd": 250.0, "sizing_basis": {}}) is None
    assert go_live_sizing_words(None) is None
