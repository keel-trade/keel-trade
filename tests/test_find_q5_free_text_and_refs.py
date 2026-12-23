"""keel_find answers more of what agents send (agent-surface-quality Q5; report J §2(c), §2(g); report N §2.1).

- **Free text answers the overview.** ``question: "my momentum strategy"`` was refused with the eleven names (2 of 24
  orgs errored on first use). Now it reads the overview, says the text is not a question, names the questions and
  the strategy search that takes words. A question name in another case is that question.
- **"list" and "strategies" are the flat strategies list**, a new ``strategies`` question: the service's ``facets``
  with ``kind: strategy``, 25 a page with its ``next`` call.
- **``runs`` and ``tried`` pass ``refs``** to the service (one call for several references).
- **The refusal's example is a valid call.** ``question="get"`` with ``ref`` showed ``{"ref": …}`` back; the example is
  now ``{"question": "get", "refs": [...]}``.

SEED run 2026-12-21 (reversed by reversing the edit): ``routed_question`` returning ``(args, None)`` -> the free-text,
list and case arms red (refused by the declared enum; folding the case is the router's); the refs, refusal-example
and free-text-with-inputs arms stay green.
"""

from __future__ import annotations

from typing import Any

import pytest
from keel.errors import UsageError
from keel.tools.outcomes import _bootstrap, _toolsets, find, get
from keel.tools.outcomes._base import ToolContext


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset({"find", "overview"}))
OVERVIEW = {"schema": None, "running": [], "words": "Nothing runs."}


class _Client:
    has_credentials = True

    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []

    def get(self, path, **params):
        self.calls.append((path, params))
        if path == "/v1/overview":
            from keel.tools.outcomes.overview import SCHEMA

            return {**OVERVIEW, "schema": SCHEMA}
        return {}

    def post(self, path, json=None, **_params):
        self.calls.append((path, json))
        return {
            "question": json["question"],
            "cards": [{"ref": "str_a"}],
            "total": 30,
            "next_cursor": "c2",
        }


def _call(args: dict) -> tuple[dict, _Client]:
    client = _Client()
    ctx = ToolContext(api_client=client, app_url="https://app.usekeel.io", is_tty=False)
    with _toolsets.level1_context(ON):
        return get("keel_find").handler(args, ctx).to_envelope(), client


def test_free_text_answers_the_overview_and_names_the_questions() -> None:
    env, client = _call({"question": "my momentum strategy"})
    assert client.calls[0][0] == "/v1/overview"
    assert env["question"] == "overview" and env["asked"] == "my momentum strategy"
    assert env["words"].startswith("'my momentum strategy' is not one of keel_find's questions")
    assert "keel_strategy_search(query='my momentum strategy')" in env["words"]
    assert env["words"].endswith("Nothing runs.")  # the overview's own words are kept


@pytest.mark.parametrize("word", ["list", "strategies", "Strategies", "my strategies"])
def test_list_words_are_the_flat_strategies_list(word) -> None:
    env, client = _call({"question": word})
    assert client.calls == [("/v1/find", {"question": "facets", "where": {"kind": "strategy"}})]
    assert env["question"] == "strategies" and env["cards"] == [{"ref": "str_a"}]
    assert env["next"] == {"tool": "keel_find", "args": {"question": "strategies", "cursor": "c2"}}


def test_strategies_keeps_a_where_and_forces_kind() -> None:
    env, client = _call({"question": "strategies", "where": {"stage": "tested", "kind": "book"}})
    assert client.calls == [
        ("/v1/find", {"question": "facets", "where": {"stage": "tested", "kind": "strategy"}})
    ]


def test_control_a_known_question_in_any_case_is_itself() -> None:
    env, client = _call({"question": "Overview"})
    assert env["question"] == "overview" and "asked" not in env
    assert not env["words"].startswith("'")


def test_control_free_text_with_other_inputs_is_still_refused() -> None:
    with pytest.raises(UsageError):
        _call({"question": "my momentum strategy", "ref": "str_a"})


def test_runs_and_tried_pass_refs_to_the_service() -> None:
    for question in ("runs", "tried"):
        _env, client = _call({"question": question, "refs": ["str_a", "str_b"]})
        assert client.calls == [("/v1/find", {"question": question, "refs": ["str_a", "str_b"]})]


@pytest.mark.parametrize(
    ("args", "example"),
    [
        ({"question": "get", "ref": "str_a"}, {"question": "get", "refs": ["str_a"]}),
        (
            {"question": "overview", "ref": "str_a", "since": "2026-12-01T00:00:00Z"},
            {"question": "overview", "since": "2026-12-01T00:00:00Z"},
        ),
    ],
)
def test_a_refusals_example_is_a_valid_call(args, example) -> None:
    with pytest.raises(UsageError) as refused:
        find.answer_question(_Client(), args)
    assert refused.value.envelope_fields()["example"] == example
