"""Hosted keel_strategy_compose: `source` is required only when no save of settings is asked (round 3b item 9; RW-20).

The listed schema requires `source` (`_base.LISTED_REQUIRED_ADDITIONS`, Q-2268), while a save of settings
(`settings`, `settings_from`, `base`, `addresses_from`, `built_from`) resends no source and the handler refuses
`source` beside them, so every save by settings or from a study's cell was refused on hosted (walks a1, b1, b2, c).

- A caller served the hosted connector's NEW definitions with `variations` listed: the listed schema leaves `source`
  out of `required` (`level1_schema_view(..., tool_name=...)`), and a call is held to `source` only when it gave none
  of the stand-ins (`listed_required_now`).
- Every other caller (level 1 off, the reviewed definitions, a service without `variations`): `source` required, as
  today; `listed_surface_head.json` does not move (``tests/test_listed_outputs_head.py``).

Not yet confirmed by the founder (triage D1): `LISTED_REQUIRED_UNLESS_LEVEL1` is the one row to drop to undo it.
Every arm builds no network request (the suite's airlock).
"""

from __future__ import annotations

import json

import pytest
from keel.errors import KeelError
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._base import (
    LISTED_REQUIRED_UNLESS_LEVEL1,
    level1_schema_view,
    listed_required_now,
)


_bootstrap()

TOOL = "keel_strategy_compose"
NEW = _toolsets.Level1State(
    on=True, capabilities=frozenset({"variations"}), hosted_definitions="new"
)
REVIEWED = _toolsets.Level1State(on=True, capabilities=frozenset({"variations"}))
NEW_WITHOUT_VARIATIONS = _toolsets.Level1State(
    on=True, capabilities=frozenset({"find"}), hosted_definitions="new"
)


@pytest.fixture
def listed(monkeypatch):
    monkeypatch.setenv(_toolsets.SERVER_PROFILE_ENV, "listed")


def _listed_view(state) -> dict:
    schema = OUTCOMES[TOOL].listed_input_schema
    with _toolsets.level1_context(state):
        return level1_schema_view(schema, listed=True, tool_name=TOOL)


def test_the_stand_ins_are_the_handlers_save_of_settings():
    """The table names exactly the inputs that make a call a save of settings (`VARIATION_INPUTS`): a stand-in the
    handler would not treat as one would let a call through with neither source nor settings. Non-vacuity: one row."""
    from keel.tools.outcomes.strategy_compose import VARIATION_INPUTS

    # Round 3d item 3D-13 added compare's row (`members` for `backtest_ids`): tests/test_r3d_e_hosted_compare_members.py.
    assert set(LISTED_REQUIRED_UNLESS_LEVEL1) == {TOOL, "keel_backtest_compare"}
    assert set(LISTED_REQUIRED_UNLESS_LEVEL1[TOOL]["source"]) == set(VARIATION_INPUTS)
    listed = OUTCOMES[TOOL].listed_input_schema
    assert listed["required"] == ["source"]
    for name in VARIATION_INPUTS:
        assert listed["properties"][name]["x-level1"] == "variations", name


def test_new_definitions_do_not_require_source(listed):
    """The hosted schema a NEW caller is served: the stand-ins are published and `source` is not required (the
    walkers' every hosted save of settings was refused for it). `required` held nothing else, so it is left out."""
    served = _listed_view(NEW)
    assert {"settings", "settings_from", "base"} <= set(served["properties"])
    assert "source" in served["properties"]
    assert "required" not in served


@pytest.mark.parametrize(
    "state",
    [_toolsets.LEVEL1_OFF, REVIEWED, NEW_WITHOUT_VARIATIONS],
    ids=["off", "reviewed", "new-without-variations"],
)
def test_every_other_caller_keeps_source_required(listed, state):
    """Off, the reviewed definitions, or a service that does not list `variations` (no stand-in published):
    `source` stays required and the schema is the one served without a tool name (today's)."""
    served = _listed_view(state)
    assert served["required"] == ["source"]
    with _toolsets.level1_context(state):
        assert served == level1_schema_view(OUTCOMES[TOOL].listed_input_schema, listed=True)


def test_full_profile_unchanged(monkeypatch):
    """The CLI's and the local server's schema never required `source` (`source_file` stands in): unchanged."""
    monkeypatch.delenv(_toolsets.SERVER_PROFILE_ENV, raising=False)
    schema = OUTCOMES[TOOL].input_schema
    with _toolsets.level1_context(NEW):
        assert level1_schema_view(schema, tool_name=TOOL).get("required") == []


@pytest.mark.parametrize(
    "args, held",
    [
        ({"strategy_id": "str_1", "settings": {"step[0].window": 20}}, set()),
        ({"strategy_id": "str_1", "settings_from": ["stu_1@1/out:map/cell:{w=20}"]}, set()),
        ({"strategy_id": "str_1", "base": "v2"}, set()),
        ({"strategy_id": "str_1"}, {"source"}),
        ({"strategy_id": "str_1", "settings": None}, {"source"}),
    ],
)
def test_a_new_call_is_held_to_source_only_without_a_stand_in(listed, args, held):
    with _toolsets.level1_context(NEW):
        assert listed_required_now(TOOL, ["source"], args) == held


@pytest.mark.parametrize("state", [_toolsets.LEVEL1_OFF, REVIEWED], ids=["off", "reviewed"])
def test_any_other_call_is_held_to_source(listed, state):
    with _toolsets.level1_context(state):
        assert listed_required_now(TOOL, ["source"], {"settings": {"a": 1}}) == {"source"}
        assert listed_required_now("keel_backtest_run", ["strategy_id"], {}) == {"strategy_id"}


def test_full_profile_call_unchanged(monkeypatch):
    monkeypatch.delenv(_toolsets.SERVER_PROFILE_ENV, raising=False)
    with _toolsets.level1_context(NEW):
        assert listed_required_now(TOOL, ["source"], {"settings": {"a": 1}}) == {"source"}


def test_listed_a_call_with_neither_is_refused_by_the_handler(listed):
    """With `source` no longer required in the schema, a NEW caller's call with neither source nor settings still
    meets the handler's own refusal (today's words on this surface), before any request."""
    from keel.tools.outcomes._base import ToolContext

    with _toolsets.level1_context(NEW), pytest.raises(KeelError) as raised:
        OUTCOMES[TOOL].handler({"strategy_id": "str_1"}, ToolContext())
    assert raised.value.error_code == "missing_input"
    assert "pass `source`" in str(raised.value)


# ── Through the MCP adapter (the integrator's two lines, handoffs/R3b-A.md) ─────────────────────────────────────


def test_the_published_schema_for_new_does_not_require_source(listed):
    from keel.tools.outcomes._mcp_adapter import effective_input_schema

    with _toolsets.level1_context(NEW):
        assert "source" not in effective_input_schema(OUTCOMES[TOOL]).get("required", [])


def test_a_new_save_of_settings_reaches_the_handler(listed, monkeypatch):
    """The hosted pre-flight no longer refuses a save of settings for a missing `source`: the call reaches the
    handler's request (stubbed here, so nothing is sent)."""
    from keel.tools.outcomes import strategy_compose
    from keel.tools.outcomes._mcp_adapter import _make_handler

    def reached(*_args, **_kwargs):
        raise KeelError("reached the variation route", error_code="usage_error", exit_code=2)

    monkeypatch.setattr(strategy_compose, "_post_variation", reached)
    with _toolsets.level1_context(NEW):
        handler = _make_handler(OUTCOMES[TOOL], frozenset({"always", "write"}))
        envelope = json.loads(
            handler(strategy_id="str_1", settings={"step[0].window": 20}, dry_run=True)
        )
    assert "missing required argument(s): source" not in envelope["message"]
    assert envelope["message"] == "reached the variation route"
