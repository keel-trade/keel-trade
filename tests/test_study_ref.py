"""Q-8741: a strategy read serves the study reference an agent copies into a study.

Agents hand-wrote ``subjects`` for keel_research_plan from ``strategy_id`` and ``current_sequence``, and the
refusal for a bare id told them to "copy the reference … from keel_strategy_get", which served none. Now
``keel_strategy_get`` serves ``study_ref`` (the version the card describes) and each ``keel_strategy_search`` row its
current version's, ``Strategy("str_…@N")``: the text the app composes from the same two facts (keel-app's
``strategyCall``) and the form keel-api's tests plan (``test_research_subject_refs``). A screen or a signal is studied
by one of its outputs, so it has none.

SEEDS (each reversed by reversing the edit, files sha-identical after; recorded in the commit body):
- ``study_ref`` returns ``None``: the seven serving arms red (get HEAD and a version, listed over MCP, search, the
  round trip on plan and run, the unit); the nine refusing unit cases and the screen controls stay green.
- ``strategy_get`` passes HEAD's ``current_sequence`` instead of the described version: only the version arm reds.
"""

from __future__ import annotations

import asyncio
import json
from unittest import mock

import pytest
from keel.tools.outcomes import _bootstrap, get
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes.strategy_get import study_ref

from tests.test_mcp_argument_shape import _hosted


SID = "str_momrot00000000000000000000"
GRAPH = {"blocks": [], "universe": {}, "globals": {}, "execution": {}}
SCREEN_GRAPH = {**GRAPH, "outputs": [{"name": "score"}]}


def _meta(**over) -> dict:
    return {
        "strategy_id": SID,
        "id": SID,
        "name": "Momentum rotation",
        "kind": "strategy",
        "status": "active",
        "current_sequence": 7,
        "graph": GRAPH,
        **over,
    }


def _client(meta: dict, *, versions: dict | None = None, rows: list | None = None):
    """A keel-api that answers the reads keel_strategy_get and keel_strategy_search make."""

    def answer(path: str, **params):
        if path == f"/v1/strategies/{SID}":
            return meta
        if path.startswith(f"/v1/strategies/{SID}/versions/") and path.endswith("/source"):
            version = path.split("/")[-2]
            seq = (versions or {}).get(version, meta.get("current_sequence"))
            return {"source": "Pipeline([])", "sequence_number": seq, "commit_id": f"c{seq}"}
        if path == "/v1/strategies":
            return {"data": rows or [], "next_cursor": None}
        if path == "/v1/backtests":
            return {"data": [], "next_cursor": None}
        raise AssertionError(f"unexpected read {path}")

    client = mock.MagicMock()
    client.get.side_effect = answer
    return client


def _get(meta: dict, **args) -> dict:
    _bootstrap()
    ctx = ToolContext(api_client=_client(meta, versions={"3": 3}), app_url="https://app.usekeel.io")
    return (
        get("keel_strategy_get")
        .handler({"strategy_id": SID, "skip_readiness": True, **args}, ctx)
        .extra
    )


# ── the one owner ─────────────────────────────────────────────────────────────────────────────────────────────────


def test_study_ref_is_the_pinned_strategy_call() -> None:
    assert study_ref(SID, 7) == f'Strategy("{SID}@7")'
    assert study_ref(SID, 7, "strategy") == f'Strategy("{SID}@7")'


@pytest.mark.parametrize(
    "args",
    [
        (SID, 7, "screener"),  # a screen is studied by its outputs
        (SID, 7, "signal"),
        (SID, None, None),  # no version yet
        (SID, 0, None),
        (SID, True, None),  # a bool is not a version
        (SID, "7", None),
        ("dep_abc", 7, None),  # not a strategy id
        ('str_a") , Strategy("x', 7, None),  # never text a study cannot parse
        (None, 7, None),
    ],
)
def test_no_study_ref_where_a_study_could_not_take_one(args) -> None:
    assert study_ref(*args) is None


# ── keel_strategy_get ─────────────────────────────────────────────────────────────────────────────────────────────


def test_strategy_get_serves_the_head_as_a_study_subject() -> None:
    body = _get(_meta())
    assert body["study_ref"] == f'Strategy("{SID}@7")'
    # built only from what the result already serves: the id and the version
    assert body["metadata"]["strategy_id"] == SID and body["metadata"]["current_sequence"] == 7


def test_a_version_read_serves_that_version() -> None:
    """The reference names the version the card describes, not HEAD (HEAD rides ``head_summary``)."""
    body = _get(_meta(), version="3")
    assert body["study_ref"] == f'Strategy("{SID}@3")'
    assert body["head_summary"]["version"] == 7  # non-vacuous: it really was a non-HEAD read


@pytest.mark.parametrize(
    "meta", [_meta(kind="screener", graph=SCREEN_GRAPH), _meta(current_sequence=None)]
)
def test_a_screen_or_a_strategy_with_no_version_has_none(meta) -> None:
    body = _get(meta)
    assert "study_ref" not in body
    assert "metadata" in body  # control: the read itself answered


def test_the_listed_result_carries_it_over_mcp() -> None:
    """Through the hosted listed server: the reference rides structuredContent, beside the id and version it is made
    of (both on the listed allow-list, ``LISTED_STRATEGY_METADATA_FIELDS``); nothing else is added."""
    from fastmcp import Client
    from keel.mcp.server import create_server

    meta = _meta()

    def record(self, method, path, **kwargs):
        if method.upper() != "GET":
            raise AssertionError((method, path))
        return _client(meta, versions={}).get(path, **(kwargs.get("params") or {}))

    async def run():
        async with Client(create_server()) as client:
            return await client.call_tool(
                "keel_strategy_get",
                {"strategy_id": SID, "skip_readiness": True},
                raise_on_error=False,
            )

    with _hosted("listed"), mock.patch("keel.client.KeelClient._request", record):
        result = asyncio.run(run())
    structured = result.structured_content
    if isinstance(structured, dict) and isinstance(structured.get("result"), str):
        structured = json.loads(structured["result"])
    assert structured["study_ref"] == f'Strategy("{SID}@7")', structured
    assert structured["metadata"]["strategy_id"] == SID


# ── keel_strategy_search ──────────────────────────────────────────────────────────────────────────────────────────


def test_each_strategy_row_carries_its_current_version_as_a_study_subject() -> None:
    _bootstrap()
    rows = [
        {
            "strategy_id": SID,
            "name": "Momentum rotation",
            "kind": "strategy",
            "current_sequence": 7,
        },
        {
            "strategy_id": "str_screen0000000000000000000",
            "name": "Screen",
            "kind": "screener",
            "current_sequence": 2,
        },
        {
            "strategy_id": "str_new00000000000000000000000",
            "name": "New",
            "kind": "strategy",
            "current_sequence": None,
        },
    ]
    ctx = ToolContext(api_client=_client(_meta(), rows=rows), app_url="https://app.usekeel.io")
    results = get("keel_strategy_search").handler({}, ctx).extra["results"]
    assert [r.get("study_ref") for r in results] == [f'Strategy("{SID}@7")', None, None]
    assert ["study_ref" in r for r in results] == [True, False, False]  # absent, never null


# ── the words that say where to copy it from name the search, a read that serves it (Q-8999 item 2) ─────────────


def test_the_subjects_words_name_the_search_whose_rows_serve_the_reference() -> None:
    """``subjects`` named keel_strategy_get alone while every agent in the 2026-12-03 journeys took ``study_ref``
    from a keel_strategy_search row. The sentence names the search, and any tool it names is held to the reads that
    serve the field (found by driving both), on the plan's words and the direct run's. Both names do not fit the
    320 characters a listed parameter may be on the direct run (``test_listed_screens``), which the last assert
    holds here too.

    Seed (2026-12-03, reversed by the same edit, md5 equal): the sentence put back to "Copy a strategy's
    `study_ref` from keel_strategy_get." -> this test red on the search assert, alone (1 failed, 34 passed with
    ``test_listed_screens``). Control: the unrelated sentence of the same words is untouched."""
    import re

    from keel.tools.outcomes._output_schemas import RESEARCH_INPUT_SCHEMAS

    rows = [
        {"strategy_id": SID, "name": "Momentum rotation", "kind": "strategy", "current_sequence": 7}
    ]
    ctx = ToolContext(api_client=_client(_meta(), rows=rows), app_url="https://app.usekeel.io")
    serving = set()
    if _get(_meta()).get("study_ref"):
        serving.add("keel_strategy_get")
    if get("keel_strategy_search").handler({}, ctx).extra["results"][0].get("study_ref"):
        serving.add("keel_strategy_search")
    assert serving == {"keel_strategy_get", "keel_strategy_search"}  # not vacuous: both do serve it

    for tool in ("keel_research_plan", "keel_research_run"):
        words = RESEARCH_INPUT_SCHEMAS[tool]["properties"]["subjects"]["description"]
        (sentence,) = [part for part in words.split(". ") if "`study_ref`" in part]
        named = set(re.findall(r"keel_[a-z_]+", sentence))
        assert "keel_strategy_search" in named and named <= serving, (tool, sentence)
        assert words.rstrip().endswith("One for check, map and entries; two to eight for compare.")
        assert len(words) <= 320, (tool, len(words))


# ── the round trip: what strategy_get serves is what keel_research_plan sends ─────────────────────────────────────


@pytest.mark.parametrize("tool", ["keel_research_plan", "keel_research_run"])
def test_the_served_reference_is_sent_to_the_plan_as_is(tool) -> None:
    from tests.test_mcp_argument_shape import _call

    ref = _get(_meta())["study_ref"]
    _result, sent = _call(tool, {"template": "check", "subjects": [ref]})
    (request,) = [s for s in sent if s[1] == "/v1/research/plans"]
    assert request[2]["json"]["subjects"] == [ref]
