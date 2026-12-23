"""Lane L1B, R12-API's SDK half of L2-16 (Q-10076): ``runs`` is a ``keel_find`` question.

keel-api's ``POST /v1/find`` answers ``question: "runs"`` (one version's own backtests, newest first, paged, never a
variation's or Keel's own). The tool refused the name before any request (``question`` is one of a fixed list). It now
asks the service, under the tool's paging, and its input descriptions say which input it takes with no net growth
(the hosted input pins).

Seed: ``"runs"`` taken off ``QUESTIONS`` -> the runs arm red (refused before the request); the tried control stays
green.
"""

from __future__ import annotations

import pytest
from keel.errors import UsageError
from keel.tools.outcomes import find


ANSWER = {
    "question": "runs",
    "cards": [
        {"ref": "btr_2", "kind": "run", "conditions_line": "Over 365 days, 30 coins, 9 bp a fill."}
    ],
    "next_cursor": None,
}


class _Client:
    def __init__(self):
        self.calls: list = []

    def post(self, path, json=None, **params):
        self.calls.append((path, json))
        return {**ANSWER, "question": json["question"]}


def _chars(value) -> int:
    if isinstance(value, dict):
        return sum(
            len(v) if k == "description" and isinstance(v, str) else _chars(v)
            for k, v in value.items()
        )
    if isinstance(value, list):
        return sum(_chars(v) for v in value)
    return 0


def test_runs_asks_the_service_with_its_ref():
    client = _Client()
    answer = find.answer_question(client, {"question": "runs", "ref": "str_a@2"})
    assert client.calls == [("/v1/find", {"question": "runs", "ref": "str_a@2"})]
    assert answer["question"] == "runs" and answer["cards"][0]["conditions_line"]


def test_the_inputs_name_runs_with_no_net_growth():
    props = find.INPUT_SCHEMA["properties"]
    assert "runs" in props["question"]["enum"]
    assert "runs (`ref`)" in props["question"]["description"]
    assert props["ref"]["description"].startswith("like, near, tried, runs:")
    # The find tool's input descriptions measured 1,557 characters before `runs`; the hosted input pins hold.
    assert _chars(find.INPUT_SCHEMA) <= 1_557, _chars(find.INPUT_SCHEMA)
    # The hosted tool description names it. Until agent-surface-quality (2026-12-21) it rode beside `tried` for six
    # characters (", runs"), the least growth the 17,000 list allowed (QD-112, INT9); with the budget raised (ASQ-10)
    # lane K1's copy says what it reads.
    assert "a version's backtests (`runs`)" in find.LISTED_DESCRIPTION
    # Was 609 (603 + ", runs"), a share of F4's 17,000; the one-description bound is lane R's figure now (ASQ-10).
    from tests.test_listed_screens import DESCRIPTION_MAX_CHARS

    assert len(find.LISTED_DESCRIPTION) <= DESCRIPTION_MAX_CHARS, len(find.LISTED_DESCRIPTION)


def test_control_tried_still_asks_the_service():
    client = _Client()
    find.answer_question(client, {"question": "tried", "ref": "str_a"})
    assert client.calls == [("/v1/find", {"question": "tried", "ref": "str_a"})]


def test_control_an_unknown_question_is_refused_before_any_request():
    client = _Client()
    with pytest.raises(UsageError):
        find.answer_question(client, {"question": "everything"})
    assert client.calls == []
