"""Q-9642's remainder (lane D6 §5; round 3, lane R3-E): on the default local server with level 1 on, a tool's
description names only tools that server lists.

``keel_accounts_list`` named ``keel_live_deploy``, ``keel_deployments_list`` and ``keel_strategy_delete`` named
``keel_live_control``, and ``keel_strategy_notes_add``'s level 1 copy named ``keel_find`` (a level 1 tool its caller
may not have). Each now has level 1 copy (CLI and local server only) that says where live deployments are started
and changed instead. Off, each publishes today's text.

Non-vacuity: the walk over every default-loaded tool reads many tool names, and the live tools are not loaded.

Seeded red (2026-12-14): drop ``level1_description=`` from ``keel_deployments_list``; the three-tools arm and the
whole-set arm fail, the off arm (the control) passes.
"""

from __future__ import annotations

import re

import pytest
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._mcp_adapter import effective_description, loaded_tool_names


_bootstrap()

_TOOL_NAME = re.compile(r"\bkeel_[a-z_]+\b")
THREE = ("keel_accounts_list", "keel_deployments_list", "keel_strategy_delete")
FOUR = (*THREE, "keel_strategy_notes_add")
BOOKS = _toolsets.Level1State(on=True, capabilities=frozenset({"books_events"}))
EVERYTHING = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES)


@pytest.fixture
def local_server(monkeypatch):
    """The default local server: ``keel mcp serve``'s surface, no ``KEEL_TOOLSETS``, the full profile."""
    import keel.surface as surface

    monkeypatch.setattr(surface, "_SURFACE", "local-mcp")
    monkeypatch.delenv("KEEL_TOOLSETS", raising=False)
    monkeypatch.delenv("KEEL_SERVER_PROFILE", raising=False)
    monkeypatch.delenv("KEEL_EXECUTION_MODE", raising=False)


def _unlisted(names, state) -> dict[str, list[str]]:
    with _toolsets.level1_context(state):
        loaded = set(loaded_tool_names(dict(OUTCOMES)))
        assert not {"keel_live_deploy", "keel_live_control"} & loaded
        out = {}
        for name in names:
            named = set(_TOOL_NAME.findall(effective_description(OUTCOMES[name])))
            if named - loaded:
                out[name] = sorted(named - loaded)
    return out


@pytest.mark.parametrize("state", [BOOKS, EVERYTHING], ids=["books_events", "every-capability"])
def test_the_four_name_only_listed_tools(local_server, paper_sdk_released, state):
    assert _unlisted(FOUR, state) == {}
    with _toolsets.level1_context(state):
        for name in THREE:
            assert "opt-in live tools" in effective_description(OUTCOMES[name])


def test_every_default_tool_names_only_listed_tools_with_every_capability(
    local_server, paper_sdk_released
):
    with _toolsets.level1_context(EVERYTHING):
        loaded = sorted(loaded_tool_names(dict(OUTCOMES)))
        named = sum(len(_TOOL_NAME.findall(effective_description(OUTCOMES[n]))) for n in loaded)
    assert len(loaded) > 50 and named > 50
    assert _unlisted(loaded, EVERYTHING) == {}


def test_off_each_publishes_todays_text(local_server, paper_sdk_released):
    with _toolsets.level1_context(_toolsets.LEVEL1_OFF):
        for name in THREE:
            tool = OUTCOMES[name]
            today = tool.paper_description or tool.description
            assert effective_description(tool) == today
            assert "opt-in live tools" not in today


def test_every_default_tool_names_only_listed_tools_without_find(local_server, paper_sdk_released):
    """A caller whose service lists ``books_events`` but not ``find`` has ``keel_markets`` (it needs no capability)
    and no ``keel_find``: no description may name it (handoffs/R3-E.md §5, ``keel_markets``). Seeded red: put "The
    same read is ``keel_find`` ..." back in ``markets.DESCRIPTION``."""
    with _toolsets.level1_context(BOOKS):
        loaded = sorted(loaded_tool_names(dict(OUTCOMES)))
    assert "keel_markets" in loaded and "keel_find" not in loaded
    assert _unlisted(loaded, BOOKS) == {}
