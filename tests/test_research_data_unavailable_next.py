"""Q-8737: an agent refused for a research data outage is told one wait and what to do next.

keel-api serves 503 ``RESEARCH_DATA_UNAVAILABLE`` (the store's facts cannot be read; nothing ran, nothing was spent)
with its words and, since Q-8737, ``next`` and ``retryable`` (``research_backend.store_unavailable``, the words in
``research.words.DATA_UNAVAILABLE_NEXT``). The SDK's coded-5xx branch (``keel.errors.translate_http_error``) keeps
the words and serves ``next`` as ``what_was_expected``. Before Q-8737 the body had no ``next``, so the agent read
"…Try again in a few minutes." beside the SDK's generic "Try again in a few seconds…", and on 2026-11-23 agents
retried at once, were refused again and stopped.

Each arm drives the real server (``create_server().call_tool``: the handler, the envelope, the listed projection,
the adapter) with the client raising what the served body translates to, and reads everything the result carries.

Control: today's body without ``next`` still reads "a few seconds" (the arm that proves the assertions read the
served ``next``, not a fixed string). Non-vacuity: the served words and ``next`` reach both profiles.
"""

from __future__ import annotations

import asyncio
import copy
import json
import os
from unittest.mock import patch

import pytest


WORDS = "Research cannot read the market data right now. Try again in a few minutes."
NEXT = "Nothing ran and nothing was spent. Wait a few minutes, then make the same call again."
SERVED = {"code": "RESEARCH_DATA_UNAVAILABLE", "message": WORDS, "next": NEXT, "retryable": True}
BEFORE = {"code": "RESEARCH_DATA_UNAVAILABLE", "message": WORDS}  # the body before Q-8737


def _call(profile: str, detail: dict):
    from keel.errors import translate_http_error
    from keel.tools.outcomes._toolsets import research_served_context

    body = json.dumps({"detail": copy.deepcopy(detail)})

    def refused(self, path, *, json=None, headers=None, **params):
        raise translate_http_error(503, body)

    async def go():
        from keel.mcp.server import create_server

        return await create_server().call_tool(
            "keel_research_plan",
            {"template": "check", "subjects": ['Strategy("str_01m8aaaaaaaaaaaaaaaaaaaaaa@3")']},
        )

    saved = os.environ.get("KEEL_SERVER_PROFILE")
    os.environ["KEEL_SERVER_PROFILE"] = profile
    try:
        with (
            research_served_context(True),
            patch("keel.client.KeelClient.post", refused),
            patch("keel.client.KeelClient.get", refused),
        ):
            return asyncio.run(go())
    finally:
        if saved is None:
            os.environ.pop("KEEL_SERVER_PROFILE", None)
        else:
            os.environ["KEEL_SERVER_PROFILE"] = saved


def _text(result) -> str:
    return "\n".join(getattr(block, "text", "") or "" for block in result.content or [])


@pytest.mark.parametrize("profile", ["listed", "full"])
def test_the_data_outage_refusal_says_one_wait_and_what_to_do(profile: str) -> None:
    result = _call(profile, SERVED)
    said = result.structured_content
    assert said["code"] == "RESEARCH_DATA_UNAVAILABLE"
    assert said["message"] == WORDS
    assert said["what_was_expected"] == NEXT
    assert said["retryable"] is True
    everything = _text(result) + json.dumps(said)
    assert "few seconds" not in everything  # one wait, the served one
    assert WORDS in _text(result)


def test_the_listed_refusal_carries_no_field_the_served_body_did_not_give() -> None:
    """The listed profile's refusal is the envelope's allow-listed fields over the served body: nothing internal
    (no exception text, no ids) is added on the way to the model."""
    said = _call("listed", SERVED).structured_content
    assert set(said) <= {
        "code",
        "message",
        "what_was_expected",
        "example",
        "suggested_next_action",
        "detail",
        "retryable",
    }, sorted(said)
    # the served body's own fields and Research's app link, nothing else (as the screens' 503 serves next/retryable)
    detail = said["detail"]
    assert set(detail) <= {"code", "next", "retryable", "links"}, detail
    assert detail.get("next") in (None, NEXT) and set(detail.get("links") or {}) <= {"app"}


def test_control_without_next_the_sdk_says_a_few_seconds() -> None:
    """Control: the body keel-api served before Q-8737. The SDK falls back to its generic 5xx advice, which is
    the contradiction the served ``next`` removes; if this arm stopped reading "a few seconds" the arms above would
    no longer prove the ``next`` is what changed the advice."""
    said = _call("listed", BEFORE).structured_content
    assert said["message"] == WORDS
    assert "few seconds" in said["what_was_expected"]
