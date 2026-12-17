"""``replace`` made callable: a level 1 enum value (lane D6 §1; round 3, lane R3-E).

``keel_paper_control``'s ``action`` takes ``replace`` exactly while the caller's service lists ``books_events``,
and the three places an enum is served or enforced agree (``_level1_enums``): the declared-choices check, the
CLI's ``--action`` choices and the served schema view. Off, an account whose service does not list the capability,
and the hosted or listed surface: today's enum, the same object, and ``replace`` refused before the handler.

Seeded red (2026-12-14): make ``served_level1_values`` return ``[]`` always; the two "on" arms here and
``test_d6_book_tools_level1.py::test_replace_reaches_the_handler_through_the_registry`` fail, while every off and
listed arm (the controls) keeps passing.
"""

from __future__ import annotations

import pytest
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._declared_choices import choice_violation
from keel.tools.outcomes._level1_enums import level1_enum_view, served_level1_values


_bootstrap()

TOOL = "keel_paper_control"
ON = _toolsets.Level1State(on=True, capabilities=frozenset({"books_events"}))
ON_ELSEWHERE = _toolsets.Level1State(on=True, capabilities=frozenset({"overview"}))
OFF = _toolsets.LEVEL1_OFF
CALL = {"deployment_id": "dep_p", "action": "replace"}


@pytest.fixture
def full(monkeypatch):
    for key in ("KEEL_SERVER_PROFILE", "KEEL_EXECUTION_MODE"):
        monkeypatch.delenv(key, raising=False)


@pytest.fixture
def listed(monkeypatch):
    monkeypatch.delenv("KEEL_EXECUTION_MODE", raising=False)
    monkeypatch.setenv("KEEL_SERVER_PROFILE", "listed")


def _tool():
    return OUTCOMES[TOOL]


def test_on_the_value_is_served_accepted_and_described(full, paper_sdk_released):
    from keel.tools.outcomes.paper_control import PAPER_CONTROL_LEVEL1_ACTION_DESCRIPTION

    schema = _tool().input_schema
    with _toolsets.level1_context(ON):
        assert served_level1_values(TOOL, "action")[0] == ["replace"]
        view = level1_enum_view(TOOL, schema)
        assert choice_violation(_tool(), CALL) is None
    action = view["properties"]["action"]
    assert action["enum"] == [*schema["properties"]["action"]["enum"], "replace"]
    assert action["description"] == PAPER_CONTROL_LEVEL1_ACTION_DESCRIPTION
    # every other property is today's
    assert {k: v for k, v in view["properties"].items() if k != "action"} == {
        k: v for k, v in schema["properties"].items() if k != "action"
    }


@pytest.mark.parametrize("state", [OFF, ON_ELSEWHERE], ids=["off", "on-without-books_events"])
def test_off_the_enum_is_todays_and_replace_is_refused(full, paper_sdk_released, state):
    schema = _tool().input_schema
    with _toolsets.level1_context(state):
        assert served_level1_values(TOOL, "action") == ([], None)
        assert level1_enum_view(TOOL, schema) is schema
        refusal = choice_violation(_tool(), CALL)
    assert refusal is not None and "replace" in str(refusal)
    assert "`replace`" not in str(refusal), "the published list does not offer it"


def test_the_listed_surface_keeps_the_reviewed_enum(listed, paper_sdk_released):
    schema = _tool().input_schema
    new = _toolsets.Level1State(
        on=True, capabilities=frozenset({"books_events"}), hosted_definitions="new"
    )
    with _toolsets.level1_context(new):
        assert served_level1_values(TOOL, "action") == ([], None)
        assert level1_enum_view(TOOL, schema) is schema
        assert choice_violation(_tool(), CALL) is not None


def test_another_tool_and_another_parameter_are_never_touched(full):
    schema = OUTCOMES["keel_live_monitor"].input_schema
    with _toolsets.level1_context(ON):
        assert level1_enum_view("keel_live_monitor", schema) is schema
        assert served_level1_values(TOOL, "deployment_id") == ([], None)


def test_the_cli_offers_replace_as_a_choice_only_while_served(full, paper_sdk_released):
    import click
    from keel.tools.outcomes._cli_adapter import _build_click_command, _cli_input_schema

    def choices(state):
        with _toolsets.level1_context(state):
            assert "action" in _cli_input_schema(_tool())["properties"]
            command = _build_click_command(_tool())
        for param in command.params:
            if param.name == "action":
                assert isinstance(param.type, click.Choice)
                return list(param.type.choices)
        raise AssertionError("no --action option")

    off, on = choices(OFF), choices(ON)
    assert "replace" not in off and off
    assert on == [*off, "replace"]


def test_the_local_server_publishes_replace_only_while_served(full, paper_sdk_released):
    """The local MCP server's published ``inputSchema`` (``effective_input_schema``) lists ``replace`` exactly while
    the caller is served it (handoffs/R3-E.md §3, the integrator's line). Off: the schema the server publishes today."""
    from keel.tools.outcomes._mcp_adapter import effective_input_schema

    with _toolsets.level1_context(ON):
        on = effective_input_schema(_tool())["properties"]["action"]["enum"]
    with _toolsets.level1_context(OFF):
        off = effective_input_schema(_tool())["properties"]["action"]["enum"]
    assert on[-1] == "replace"
    assert "replace" not in off and off
    assert on == [*off, "replace"]
