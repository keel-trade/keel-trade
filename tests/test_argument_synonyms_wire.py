"""The argument names agents send for an input a tool publishes under another name (agent-surface-quality D1, D2).

Usage review report J §2(c): ``keel_backtest_summarize`` refused ``{run_id: ...}`` and ``periods: "month"`` as usage
errors, in 1 ms, at the schema: ``keel_backtest_run`` returns a ``run_id`` and takes ``start_date`` / ``end_date``,
while summarize and positions publish ``backtest_id`` and ``start`` / ``end``, and the period enum is ``monthly`` |
``quarterly``. ``_toolsets.ARGUMENT_SYNONYMS`` / ``VALUE_SYNONYMS`` enumerate what is read as what; the schema keeps
one name.

Every arm drives the REAL registered tool through ``fastmcp.Client`` (the synthesized signature FastMCP validates
against, then the adapter), on both servers the codebase runs, with the tool's own handler replaced by a spy that
records the arguments it receives and holds them to the declared enums and formats (``choice_violation``, the check
``register()`` wraps every handler with).

Proof it can fail (run 2026-12-21, each reverted by reversing the exact edit):

* delete the ``with_argument_synonyms`` call in ``run_with_keel_validation`` -> every synonym arm reds with
  ``usage_error`` ("unexpected" / FastMCP's unknown argument) while the published-name control arms stay green;
* delete the ``VALUE_SYNONYMS`` loop in ``with_argument_synonyms`` -> the ``month`` arms red with the enum refusal;
* drop the conflict check (``held != value``) -> the conflict arm reds (the call runs with one of the two values).

Non-vacuity: every accepting arm asserts the spy ran once with the published name; the control arm proves an
unlisted name is still refused before the handler runs.
"""

from __future__ import annotations

import asyncio
import json
import os
from contextlib import contextmanager

import pytest
from keel.tools.outcomes import OUTCOMES, _bootstrap
from keel.tools.outcomes._base import OutcomeResult
from keel.tools.outcomes._declared_choices import choice_violation
from keel.tools.outcomes._toolsets import (
    ARGUMENT_SYNONYMS,
    LEVEL1_CAPABILITIES,
    LISTED_PROFILE_TOOLS,
    VALUE_SYNONYMS,
    Level1State,
    level1_context,
)


_bootstrap()

_PROFILE_ENV = (
    "KEEL_SERVER_PROFILE",
    "KEEL_EXECUTION_MODE",
    "KEEL_TOOLSETS",
    "KEEL_LISTED_CLIENT",
    "KEEL_LISTED_SCREENS_HOSTS",
    "KEEL_API_KEY",
    "KEEL_API_URL",
)
API = "https://api.test.usekeel.io"
#: Level 1 as prod serves every org (registry defaults: rollout all, hosted definitions new), so the level 1 tools
#: (`keel_backtest_cancel`) are registered and listed.
LEVEL1_NEW = Level1State(on=True, capabilities=LEVEL1_CAPABILITIES, hosted_definitions="new")


@contextmanager
def _profile(profile: str):
    saved = {k: os.environ.get(k) for k in _PROFILE_ENV}
    for k in _PROFILE_ENV:
        os.environ.pop(k, None)
    token = None
    if profile == "hosted-listed":
        from keel.hosting import bind_request_credentials

        os.environ.update(
            KEEL_SERVER_PROFILE="listed",
            KEEL_EXECUTION_MODE="hosted",
            KEEL_LISTED_SCREENS_HOSTS="all",
        )
        token = bind_request_credentials(token="tok_test", api_url=API)
    else:
        os.environ.update(
            KEEL_TOOLSETS="read-only,backtest,share,live-read",
            KEEL_API_KEY="test-key",
            KEEL_API_URL=API,
        )
    try:
        yield
    finally:
        if token is not None:
            from keel.hosting import clear_request_credentials

            clear_request_credentials(token)
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


@contextmanager
def _spy(name: str):
    """The tool's handler replaced by one that records its arguments and refuses what the declared enums refuse."""
    tool = OUTCOMES[name]
    seen: list[dict] = []
    original = tool.handler

    def spy(args, _ctx):
        seen.append(dict(args))
        violation = choice_violation(tool, args)
        if violation is not None:
            raise violation
        return OutcomeResult(extra={"spied": True})

    object.__setattr__(tool, "handler", spy)
    try:
        yield seen
    finally:
        object.__setattr__(tool, "handler", original)


async def _call(name: str, args: dict):
    from fastmcp import Client
    from keel.mcp.server import create_server

    async with Client(create_server()) as client:
        return await client.call_tool(name, args, raise_on_error=False)


def _text(result) -> str:
    text = "\n".join(getattr(c, "text", "") for c in result.content)
    if result.structured_content is not None:
        text += "\n" + json.dumps(result.structured_content, default=str)
    return text


def _wire(profile: str, name: str, args: dict) -> tuple[list[dict], str]:
    with _profile(profile), level1_context(LEVEL1_NEW), _spy(name) as seen:
        result = asyncio.run(_call(name, args))
    return seen, _text(result)


#: tool -> the published arguments a call needs besides the one under test.
_BASE = {
    "keel_backtest_summarize": {"backtest_id": "btr_1"},
    "keel_backtest_positions": {"backtest_id": "btr_1"},
    "keel_backtest_watch": {"backtest_id": "btr_1"},
    "keel_backtest_cancel": {"backtest_id": "btr_1"},
    "keel_backtest_compare": {"backtest_ids": ["btr_1", "btr_2"]},
    "keel_backtest_run": {"strategy_id": "str_x", "wait": False},
    "keel_screener_run": {"strategy_id": "str_x"},
}

#: A value of each published input's own type, sent under the synonym.
_VALUES = {
    "backtest_id": "btr_9",
    "backtest_ids": ["btr_7", "btr_8"],
    "start": "2025-01-02",
    "end": "2025-03-04",
    "start_date": "2025-01-02",
    "end_date": "2025-03-04",
    "periods": "quarterly",
}


def _profiles(tool_name: str) -> list[str]:
    return ["local-full", *(["hosted-listed"] if tool_name in LISTED_PROFILE_TOOLS else [])]


def _synonym_arms():
    for tool_name, names in sorted(ARGUMENT_SYNONYMS.items()):
        for sent, published in sorted(names.items()):
            for profile in _profiles(tool_name):
                yield pytest.param(
                    profile, tool_name, sent, published, id=f"{profile}-{tool_name}-{sent}"
                )


@pytest.mark.parametrize("profile,tool_name,sent,published", list(_synonym_arms()))
def test_a_synonym_is_read_as_the_published_input(profile, tool_name, sent, published):
    args = {k: v for k, v in _BASE[tool_name].items() if k != published}
    args[sent] = _VALUES[published]
    seen, text = _wire(profile, tool_name, args)
    assert "usage_error" not in text, text[:600]
    assert len(seen) == 1, f"the tool never ran: {text[:400]}"  # non-vacuity
    assert seen[0].get(published) == _VALUES[published], seen
    assert sent not in seen[0], seen


@pytest.mark.parametrize("profile", ["local-full", "hosted-listed"])
@pytest.mark.parametrize("tool_name", sorted(VALUE_SYNONYMS))
@pytest.mark.parametrize("value,listed", [("month", "monthly"), ("Quarter", "quarterly")])
def test_a_period_word_is_read_as_the_listed_value(profile, tool_name, value, listed):
    args = {**_BASE[tool_name], "periods": value}
    seen, text = _wire(profile, tool_name, args)
    assert "usage_error" not in text, text[:600]
    assert len(seen) == 1 and seen[0]["periods"] == listed, seen


def test_control_the_published_names_and_values_run_unchanged():
    seen, text = _wire(
        "local-full",
        "keel_backtest_summarize",
        {"backtest_id": "btr_1", "start": "2025-01-02", "periods": "monthly"},
    )
    assert "usage_error" not in text
    assert seen == [{"backtest_id": "btr_1", "start": "2025-01-02", "periods": "monthly"}]


@pytest.mark.parametrize("profile", ["local-full", "hosted-listed"])
def test_control_an_unlisted_name_is_still_refused(profile):
    """No silent fallback: `strategy_id` on summarize, and a period word not enumerated, are refused as before."""
    seen, text = _wire(
        profile, "keel_backtest_summarize", {"backtest_id": "btr_1", "strategy_id": "str_x"}
    )
    assert "usage_error" in text and "strategy_id" in text, text[:400]
    assert seen == []
    seen, text = _wire(
        profile, "keel_backtest_summarize", {"backtest_id": "btr_1", "periods": "weekly"}
    )
    assert "usage_error" in text and "weekly" in text, text[:400]


@pytest.mark.parametrize("profile", ["local-full", "hosted-listed"])
def test_a_synonym_and_its_input_with_two_values_are_refused_naming_both(profile):
    seen, text = _wire(
        profile, "keel_backtest_summarize", {"backtest_id": "btr_1", "run_id": "btr_2"}
    )
    assert seen == [], "the call ran with one of two different values"
    assert "usage_error" in text and "`run_id`" in text and "`backtest_id`" in text, text[:600]
    # The same value twice is one value.
    seen, text = _wire(
        profile, "keel_backtest_summarize", {"backtest_id": "btr_1", "run_id": "btr_1"}
    )
    assert "usage_error" not in text and seen == [{"backtest_id": "btr_1"}]


def test_every_synonym_names_a_published_input_and_is_never_published():
    """The table names real inputs, and no synonym is itself an input (it would shadow one) or appears in any
    published schema."""
    assert len(ARGUMENT_SYNONYMS) >= 7  # non-vacuity
    for tool_name, names in ARGUMENT_SYNONYMS.items():
        props = OUTCOMES[tool_name].input_schema["properties"]
        for sent, published in names.items():
            assert published in props, (tool_name, published)
            assert sent not in props, (tool_name, sent)
    for tool_name, inputs in VALUE_SYNONYMS.items():
        for name, listed in inputs.items():
            enum = OUTCOMES[tool_name].input_schema["properties"][name]["enum"]
            assert set(listed.values()) <= set(enum) and not set(listed) & set(enum), (
                tool_name,
                name,
            )
