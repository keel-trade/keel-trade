"""Q-8430: the next research step rides ``structuredContent``, the channel ChatGPT keeps when a card renders.

Prod, 2026-11-23..26: ChatGPT agents made 25 research calls and none to ``keel_research_plan``; every session opened
with ``keel_research_get`` (an empty list) and then sent the whole study to ``keel_research_run`` without
``max_runs``, which was refused. The way to start ("Start one: … keel_research_plan(…)") and a plan's run call
("keel_research_run(plan_id=…) runs this plan.") were written only in the text block, and ChatGPT drops the text
whenever a card renders (agent-surface-cleanup 05 §1). claude.ai reads only the text.

These arms go through the real server (``create_server().call_tool``: the handler, the envelope, the channel
reducer, the adapter) on both profiles and read what each host's model reads: ``structuredContent`` carries
``next``, and the text says the same call exactly once (the adapter leaves out a ``next`` line the markdown already
carries).

SEEDS (each reversed by reversing the edit):
- drop ``env["next"] = start`` in ``research_get._list`` -> the list arm's structured assert reds; its text arm stays
  green (the text never moved).
- drop the ``nxt in markdown`` filter in ``_mcp_adapter.view_tool_result`` -> both text-once asserts red (the call
  is said twice); the structured asserts stay green.
Control: a list with studies carries no ``next`` (nothing to start).
"""

from __future__ import annotations

import asyncio
import os
from unittest.mock import patch

import pytest

from tests.test_research_structured_output import _list_body


START = 'keel_research_plan(template="check", subjects=["Strategy(\\"str_…@3\\")"])'
RUN = 'keel_research_run(plan_id="pln_a") runs this plan.'
PLAN = {
    "plan_id": "pln_a",
    "words": {"work": "3 runs · under a minute"},
    "run_allowed": True,
    "study": {"title": "t", "kind_label": {"name": "Check a strategy"}},
    "writes": "a new study",
    "links": {"app": "https://app.usekeel.io/research/new"},
}
EMPTY = {"data": [], "pagination": {"has_more": False}, "studies_total": 0, "by_state": {}}


def _call(profile: str, tool: str, args: dict, *, get_body: dict | None = None):
    from keel.tools.outcomes._toolsets import research_served_context

    def get(self, path, *, headers=None, **params):
        assert path == "/v1/research/studies", path
        return get_body

    def post(self, path, json=None, *, headers=None, **params):
        assert path == "/v1/research/plans", path  # a plan; never a run
        return dict(PLAN)

    async def go():
        from keel.mcp.server import create_server

        return await create_server().call_tool(tool, args)

    saved = os.environ.get("KEEL_SERVER_PROFILE")
    os.environ["KEEL_SERVER_PROFILE"] = profile
    try:
        with (
            research_served_context(True),
            patch("keel.client.KeelClient.get", get),
            patch("keel.client.KeelClient.post", post),
        ):
            return asyncio.run(go())
    finally:
        if saved is None:
            os.environ.pop("KEEL_SERVER_PROFILE", None)
        else:
            os.environ["KEEL_SERVER_PROFILE"] = saved


def _text(result) -> str:
    return "\n".join(getattr(block, "text", "") or "" for block in result.content or [])


@pytest.mark.parametrize("profile", ("full", "listed"))
def test_an_empty_study_list_carries_the_way_to_start_in_structured_content(profile: str) -> None:
    result = _call(profile, "keel_research_get", {}, get_body=EMPTY)
    structured = result.structured_content or {}
    assert START in str(structured.get("next") or ""), structured
    assert _text(result).count(START) == 1, _text(result)
    # control: a list with studies has nothing to start
    full = _call(profile, "keel_research_get", {}, get_body=_list_body())
    assert "next" not in (full.structured_content or {})
    assert (full.structured_content or {}).get("studies")  # not vacuous: the rows reached the model


@pytest.mark.parametrize("profile", ("full", "listed"))
def test_a_run_without_max_runs_answers_with_the_plan_and_its_run_call(profile: str) -> None:
    result = _call(
        profile, "keel_research_run", {"template": "check", "subjects": ['Strategy("str_a@3")']}
    )
    structured = result.structured_content or {}
    assert structured.get("next") == RUN, structured
    assert structured.get("plan_id") == "pln_a"
    text = _text(result)
    assert text.count("keel_research_run(plan_id=") == 1, text
    assert "Nothing ran yet: this is the study's plan" in text, text
