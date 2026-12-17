"""``keel_backtest_compare``'s together mode at level 1 (tool spec T3, QD-74; lane C6b).

With ``members`` (and optionally ``weights``), the compare tool reads books and backtests together through keel-api's
``POST /v1/together`` (capability ``comparable``) and answers in the model-read answer: the service's tables as
served, under ``together``, and the same in sentences (``summary_text``, ``lines``). Off, the two inputs do not exist
and a call that carries them is refused before anything is sent, so the tool is today's.

Every arm drives the real handler (``OutcomeTool.handler``, lane D1's guard included) over a recording client; no arm
talks to a network.

Seeded (2026-12-14, each reversed by reversing the edit):

* the handler's branch to the together mode removed reds the eight arms that reach the service; the off arms and
  the refusals before any call stay green;
* ``_together_echo`` confirming ``weights`` whatever the service said reds the unconfirmed-weights arm only;
* the set name sent as a member reference reds the set arm only.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from keel.errors import KeelError, NotFoundError
from keel.tools.outcomes import _toolsets
from keel.tools.outcomes import backtest_compare as compare_tool
from keel.tools.outcomes._base import ToolContext, level1_schema_view


ON = _toolsets.Level1State(on=True, capabilities=frozenset({"comparable", "series", "find"}))
ON_ELSEWHERE = _toolsets.Level1State(on=True, capabilities=frozenset({"overview"}))
OFF = _toolsets.LEVEL1_OFF

BOOK_A = "dep_01aaaaaaaaaaaaaaaaaaaaaaaa"
BOOK_B = "dep_01bbbbbbbbbbbbbbbbbbbbbbbb"
RUN = "btr_01cccccccccccccccccccccccc"
RUN_2 = "btr_01dddddddddddddddddddddddd"


def _answer(members: list[str], *, set_=None, weights=None, need=30, kind="as_held") -> dict:
    """``POST /v1/together``'s answer in the service's shape (``services/together.py``)."""
    return {
        "version": 1,
        "kind": kind,
        "members": [
            {"ref": m, "kind": "book" if m.startswith("dep_") else "result"} for m in members
        ],
        "applied": {
            "members": members,
            "set": set_,
            "weights": weights,
            "rebalance": "none" if weights else None,
            "min_shared_days": need,
        },
        "set": {
            "kind": kind,
            "rebalance": "none" if weights else None,
            "members": len(members),
            "total_return": 0.00596,
            "vol": 0.05,
            "sharpe": 1.23,
            "max_drawdown": -0.004,
            "days": 40,
            "first_day": "2025-01-02",
            "last_day": "2025-02-10",
        },
        "tables": {
            "shares": [
                {
                    "member": m,
                    "total_return": 0.01,
                    "return_share": 0.003,
                    "risk_share_fraction": 0.5,
                }
                for m in members
            ],
            "pairs": [
                {
                    "member": members[0],
                    "member_b": members[1],
                    "return_correlation": -0.5,
                    "days": 40,
                    "holdings": "not available",
                    "holdings_overlap": None,
                }
            ],
            "lineup": [{"member": members[0], "days": 45, "left_out": 5}],
        },
        "not_served": {"exposure.daily": "…"},
        "verdicts": [
            {
                "baseline": members[0],
                "other": members[1],
                "row": 4,
                "verdict": "comparable",
                "answer": "Both are as filled.",
                "fix": {"kind": "none", "words": "None needed.", "calls": []},
            }
        ],
    }


class Client:
    """Answers ``POST /v1/together`` from a function of the body; records every call."""

    def __init__(self, answer: Any):
        self.answer = answer
        self.calls: list[tuple[str, str, dict]] = []

    def post(self, path, json=None, headers=None, **params):
        self.calls.append(("POST", path, json or {}))
        if path != "/v1/together":
            raise AssertionError(f"unexpected call POST {path}")
        if isinstance(self.answer, Exception):
            raise self.answer
        return copy.deepcopy(self.answer(json) if callable(self.answer) else self.answer)

    def get(self, path, headers=None, **params):
        self.calls.append(("GET", path, params))
        raise AssertionError(f"unexpected call GET {path}")


def _call(args: dict, client: Client, state=ON) -> dict:
    with _toolsets.level1_context(state):
        return compare_tool.BACKTEST_COMPARE.handler(
            args, ToolContext(api_client=client)
        ).to_envelope()


def _echoing(**over: Any):
    def answer(body):
        members = list(body.get("members") or [])
        if body.get("set"):
            members += [BOOK_B] if BOOK_B not in members else []
        return _answer(
            members,
            set_=body.get("set"),
            weights=body.get("weights"),
            need=body.get("min_shared_days", 30),
            **over,
        )

    return answer


# ── off equals today ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("state", [OFF, ON_ELSEWHERE])
def test_off_the_inputs_do_not_exist_and_a_call_carrying_them_sends_nothing(state):
    schema = compare_tool.BACKTEST_COMPARE.input_schema
    with _toolsets.level1_context(state):
        served = level1_schema_view(schema)
    assert "members" not in served["properties"] and "weights" not in served["properties"]
    today = {"backtest_ids", "holds", "periods"}
    assert set(served["properties"]) == today
    assert served["required"] == ["backtest_ids"]
    for args in ({"members": [BOOK_A, BOOK_B]}, {"weights": {BOOK_A: 1.0}}):
        client = Client(_echoing())
        with pytest.raises(KeelError) as raised:
            _call(args, client, state)
        assert raised.value.detail["reason"] == "level1_input_unsupported"
        assert client.calls == []


def test_on_the_inputs_are_published_marked_never_required():
    with _toolsets.level1_context(ON):
        served = level1_schema_view(compare_tool.BACKTEST_COMPARE.input_schema)
    assert {"members", "weights"} <= set(served["properties"])
    assert "x-level1" not in served["properties"]["members"]
    assert served["required"] == ["backtest_ids"]


# ── the read together ─────────────────────────────────────────────────────────


def test_two_books_are_read_together_and_answered_in_the_model_read_answer():
    client = Client(_echoing())
    env = _call({"members": [BOOK_A, BOOK_B]}, client)

    assert client.calls == [("POST", "/v1/together", {"members": [BOOK_A, BOOK_B]})]
    assert env["mode"] == "together"
    assert env["together"]["set"]["total_return"] == 0.00596
    assert env["together"]["verdicts"][0]["verdict"] == "comparable"
    text = env["summary_text"]
    assert "Together as held, over the 40 days every member has (2025-01-02 to 2025-02-10)" in text
    assert "return +0.60%" in text and "Sharpe 1.23" in text
    assert f"{BOOK_A} and {BOOK_B}: return correlation -0.50 over 40 days" in text
    assert "holdings in common not available" in text
    assert f"{BOOK_A}: 5 of its 45 days are not shared" in text
    assert f"{BOOK_B} against {BOOK_A}: comparable (row 4)" in text
    assert "Nothing is combined into one account" in text
    assert len(env["lines"]) > 3


def test_a_set_and_backtests_join_and_the_set_is_sent_by_name():
    client = Client(_echoing())
    env = _call({"members": [BOOK_A, "paper", RUN_2], "backtest_ids": [RUN, RUN_2]}, client)
    assert client.calls == [
        ("POST", "/v1/together", {"members": [RUN, RUN_2, BOOK_A], "set": "paper"})
    ]
    assert env["together"]["applied"]["set"] == "paper"


def test_books_alone_need_no_backtest_ids():
    # The published schema still lists `backtest_ids` as required (handoffs/C6b.md, for lane D1): the handler
    # and its guards take a call without them.
    client = Client(_echoing())
    _call({"members": [BOOK_A, BOOK_B]}, client)
    assert [path for _, path, _ in client.calls] == ["/v1/together"]


def test_weights_and_the_floor_are_sent_and_their_echo_checked():
    client = Client(_echoing(kind="what_if"))
    weights = {BOOK_A: 0.25, BOOK_B: 0.75}
    env = _call({"members": [BOOK_A, BOOK_B], "weights": weights, "floor_days": 60}, client)
    ((_, _, body),) = client.calls
    assert body == {"members": [BOOK_A, BOOK_B], "weights": weights, "min_shared_days": 60}
    assert env["summary_text"].startswith("What-if at the given weights")


def test_weights_the_service_did_not_confirm_are_not_read_as_applied():
    def answer(body):
        out = _echoing()(body)
        out["applied"]["weights"] = None  # an answer that never applied them
        return out

    with pytest.raises(KeelError) as raised:
        _call({"members": [BOOK_A, BOOK_B], "weights": {BOOK_A: 0.5, BOOK_B: 0.5}}, Client(answer))
    assert raised.value.error_code == "unexpected_response"


def test_a_floor_the_service_did_not_apply_is_not_read_as_applied():
    def answer(body):
        out = _echoing()(body)
        out["applied"]["min_shared_days"] = 30
        return out

    with pytest.raises(KeelError) as raised:
        _call({"members": [BOOK_A, BOOK_B], "floor_days": 60}, Client(answer))
    assert raised.value.error_code == "unexpected_response"


def test_the_services_refusal_with_the_count_is_the_result():
    refused = KeelError(
        "The members share 12 days; at least 30 are needed.", error_code="validation_error"
    )
    refused.detail = {"code": "TOGETHER_TOO_FEW_DAYS", "have": 12, "need": 30}
    with pytest.raises(KeelError) as raised:
        _call({"members": [BOOK_A, BOOK_B]}, Client(refused))
    assert raised.value.detail["have"] == 12 and raised.value.detail["need"] == 30


def test_a_member_not_found_is_relayed_and_a_service_without_the_route_says_so():
    missing = NotFoundError("There is no book that you can read.")
    missing.detail = {"code": "TOGETHER_NOT_FOUND", "member": BOOK_B}
    with pytest.raises(NotFoundError) as raised:
        _call({"members": [BOOK_A, BOOK_B]}, Client(missing))
    assert raised.value.detail["member"] == BOOK_B

    with pytest.raises(KeelError) as raised:
        _call({"members": [BOOK_A, BOOK_B]}, Client(NotFoundError("Not Found")))
    assert raised.value.error_code == "usage_error"
    assert "cannot read books and results together yet" in str(raised.value)


@pytest.mark.parametrize(
    "args",
    [
        {"weights": {BOOK_A: 1.0}},  # weights without members
        {"members": [BOOK_A, BOOK_B], "baseline": BOOK_A},
        {"members": [BOOK_A, BOOK_B], "periods": "monthly"},
        {"members": ["live", "paper"]},
    ],
)
def test_a_together_call_that_cannot_be_read_is_refused_before_anything_is_sent(args):
    client = Client(_echoing())
    with pytest.raises(KeelError) as raised:
        _call(args, client)
    assert raised.value.error_code == "bad_compare_args"
    assert client.calls == []
