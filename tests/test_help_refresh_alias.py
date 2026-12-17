"""``keel_help(topic="refresh")`` reads the screen topic's refresh section (L2-87; audit A-25).

J06 and W05 spent three calls on screen refresh: no help topic was named "refresh", and the screen topic said only
that auto-refresh is an owner action. ``refresh`` (and ``auto-refresh``) is now an alias of one section of the screen
topic (``help.SECTION_ALIASES``), read through L2-62's section read, so the answer is that section only. The section
itself, with how often a saved screen refreshes and what a refresh spends, is lines handed to the integrator for
``libs/pipeline_engine/reference/screener.md`` (a chat bundle member; handoffs/RL2-F.md); the round L2 integrator
wrote the section and bundled it, and removed the strict xfail its arm carried until then.

Help reaches every account (plan section 8).

SEEDS (each reversed by reversing the edit):
  * the alias branch in ``_resolve`` removed -> every arm that reads an alias red (the topic is not found).
  * ``_alias_result`` re-raising the inner error unchanged -> the miss arm red (it names ``screener``, not what was
    asked).
"""

from __future__ import annotations

import pytest
from keel.errors import KeelError
from keel.tools.outcomes import ToolContext, _bootstrap
from keel.tools.outcomes import help as help_tool


_bootstrap()


def _call(topic: str) -> dict:
    return help_tool._handler({"topic": topic}, ToolContext()).to_envelope()


def test_the_aliases_shadow_no_doc_and_name_the_screen_topic() -> None:
    docs = {help_tool._normalize_topic(t) for t in help_tool._list_bundled_topics()}
    assert set(help_tool.SECTION_ALIASES) == {"refresh", "auto_refresh"}
    for alias, target in help_tool.SECTION_ALIASES.items():
        assert alias not in docs
        base, _mark, _anchor = target.partition("#")
        assert _call(base)["topic"] == "screener"


@pytest.mark.parametrize("asked", ["refresh", "Refresh", "auto-refresh"])
def test_an_alias_reads_its_section(monkeypatch: pytest.MonkeyPatch, asked: str) -> None:
    """The mechanism, on a section the screen topic holds today."""
    monkeypatch.setitem(
        help_tool.SECTION_ALIASES,
        help_tool._normalize_topic(asked),
        "screener#plan-limits-on-screens",
    )
    env = _call(asked)
    assert env["topic"] == "screener#plan-limits-on-screens"
    assert env["body"] == _call("screener#plan-limits-on-screens")["body"]
    assert env["body"].startswith("## Plan limits on screens\n")


def test_an_alias_whose_section_is_missing_names_what_was_asked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(help_tool.SECTION_ALIASES, "refresh", "screener#no-such-section")
    with pytest.raises(KeelError) as raised:
        _call("refresh")
    err = raised.value
    assert err.error_code == "not_found" and "'refresh'" in str(err)
    assert "screener#plan-limits-on-screens" in (err.suggestion or "")


def test_refresh_returns_the_refresh_section_with_its_cadence_and_cost() -> None:
    env = _call("refresh")
    assert env["topic"] == "screener#refreshing-a-screen"
    body = env["body"]
    assert body.startswith("## Refreshing a screen\n")
    assert "closed bar" in body and "backtests" in body and "keel_plan_usage" in body
    assert "## Plan limits on screens" not in body
