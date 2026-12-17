"""A study refusal validates against the output schema a strict MCP client holds (round 3b, item 1; RW-1).

The one refusal shape (``keel.errors.refusal_shape``, level 1 on) sends ``refused`` as an object. The research view
tools declare their own ``refused`` (the add-plan's rows) as an array or null, and the level 1 variant kept that
declaration, so a strict client (``mcp.client.session.ClientSession.validate_tool_result``) raised "Invalid structured
content … {'tool': None} is not of type 'array', 'null'" instead of showing the refusal, on the local server and on
the hosted connector alike (walk r3-b2, W09: the CLI's answer of the same call is the fixture below).

- Full profile, level 1 on: the level 1 variant declares ``refused`` as array, object or null.
- Listed profile (hosted), every caller: the reviewed schema stays (``listed_surface_head.json`` does not move), and
  the refusal is served without the shape's ``refused`` (``published_refusal``); ``cause``, ``allowed`` and
  ``next_call`` stay.
- Level 1 off: no refusal carries the shape, and ``published_refusal`` hands back the same string.

Every arm builds no network request (the suite's airlock).
"""

from __future__ import annotations

import json
from copy import deepcopy

import jsonschema
import pytest
from keel.tools.outcomes import _bootstrap, _toolsets
from keel.tools.outcomes._output_schemas import (
    LEVEL1_KIND_SCHEMAS,
    RESEARCH_OUTPUT_SCHEMAS,
    STUDY_SCHEMA,
    output_schema_for,
    published_refusal,
)


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset({"find"}))
NEW = _toolsets.Level1State(on=True, capabilities=frozenset({"find"}), hosted_definitions="new")

#: The CLI's answer to the call that raised on the local server and on hosted (walk r3-b2, W09,
#: ``w09-04-plan-add-regime.err``): ``keel research plan`` adding a regime split to a study of one subject, with level 1
#: on. Copied with no id: the study's app link is left out; the rest is as served.
RECORDED_STUDY_REFUSAL: dict = {
    "code": "STUDY_STEP_ARITY",
    "message": "How alike they are compares two or more subjects, and this step has 1 subject.",
    "what_was_expected": "What this rule checks, and its fix:",
    "example": {},
    "suggested_next_action": {
        "tool": "keel_help",
        "args": {"topic": "rule:STUDY_STEP_ARITY"},
        "reason": "What this rule checks, and its fix:",
        "command": "keel help rule:STUDY_STEP_ARITY",
    },
    "detail": {
        "code": "STUDY_STEP_ARITY",
        "issues": [
            {
                "code": "STUDY_STEP_ARITY",
                "path": "/steps/alike",
                "message": "How alike they are compares two or more subjects, and this step has 1 subject.",
                "severity": "error",
                "suggestion": "Add another subject, or remove the step.",
            },
            {
                "code": "STUDY_STEP_ARITY",
                "path": "/steps/pair",
                "message": "A pair over time compares two or more subjects, and this step has 1 subject.",
                "severity": "error",
                "suggestion": "Add another subject, or remove the step.",
            },
        ],
        "notes": [],
        "scope": {
            "study_types": {
                "included": ["check", "signal", "compare", "map", "entries"],
                "not_included": [],
            },
            "check_runs_without": [],
            "map_max_settings": 200,
            "studies": {"used": 9, "limit": 100, "resets_at": "2027-01-13"},
            "days": {"first": "2023-05-12", "last": "2026-12-13"},
        },
    },
    "exit_code": 7,
    "retryable": False,
    "cause": "invalid_input",
    "refused": {"tool": None},
    "allowed": None,
    "next_call": {
        "tool": "keel_help",
        "args": {"topic": "rule:STUDY_STEP_ARITY"},
        "reason": "What this rule checks, and its fix:",
    },
}


def _errors(instance: dict, schema: dict) -> list[str]:
    return [e.message for e in jsonschema.Draft202012Validator(schema).iter_errors(instance)]


@pytest.fixture
def full(monkeypatch):
    monkeypatch.delenv(_toolsets.SERVER_PROFILE_ENV, raising=False)


@pytest.fixture
def listed(monkeypatch):
    monkeypatch.setenv(_toolsets.SERVER_PROFILE_ENV, "listed")


# ── The full profile (the CLI's and the local server's surface) ─────────────────────────────────────────────────


@pytest.mark.parametrize("tool", sorted(RESEARCH_OUTPUT_SCHEMAS))
def test_full_level1_a_recorded_study_refusal_validates(full, tool):
    """The recorded refusal against the schema the local server publishes while level 1 is on. Before the fix this
    raised exactly what the strict client raised: ``{'tool': None} is not of type 'array', 'null'``."""
    with _toolsets.level1_context(ON):
        schema = output_schema_for(tool)
    assert schema is LEVEL1_KIND_SCHEMAS["study"]
    assert _errors(RECORDED_STUDY_REFUSAL, schema) == []


def test_full_level1_a_studys_own_refused_rows_still_validate(full):
    """The add-plan's own ``refused`` (rows, or null) is unchanged by the widening. Control: a string is still
    refused, so the declaration is not dropped to "anything"."""
    with _toolsets.level1_context(ON):
        schema = output_schema_for("keel_research_plan")
    assert _errors({"added": [], "refused": [{"subject": "x", "why": "y"}]}, schema) == []
    assert _errors({"refused": None}, schema) == []
    assert _errors({"refused": "no"}, schema) != []
    assert schema["properties"]["refused"]["type"] == ["array", "object", "null"]


def test_full_a_refusal_built_by_the_one_shape_validates(full):
    """Not only the recording: a refusal the SDK builds now (``KeelError`` → ``to_envelope`` → the one shape, with
    the call's tool) validates. Non-vacuity: it carries the shape's ``refused`` object."""
    from keel.errors import KeelError, refusal_shape

    with _toolsets.level1_context(ON):
        envelope = refusal_shape(
            KeelError("Nothing was run.", error_code="usage_error", exit_code=2).to_envelope(),
            tool="keel_research_plan",
            args={},
        )
        schema = output_schema_for("keel_research_plan")
    assert isinstance(envelope["refused"], dict)
    assert _errors(envelope, schema) == []


def test_full_off_the_study_schema_is_todays_object(full):
    """Level 1 off (the suite's pinned caller): today's schema, the same object, with today's declaration."""
    assert output_schema_for("keel_research_plan") is STUDY_SCHEMA
    assert STUDY_SCHEMA["properties"]["refused"] == {"type": ["array", "null"]}


# ── The listed profile (the hosted connector) ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("state", [ON, NEW], ids=["reviewed", "new"])
def test_listed_the_reviewed_schema_does_not_move(listed, state):
    """Hosted keeps the reviewed study schema for every caller (``listed_surface_head.json`` is unchanged)."""
    today = output_schema_for("keel_research_plan")
    with _toolsets.level1_context(state):
        assert output_schema_for("keel_research_plan") == today
    assert today["properties"]["refused"] == {"type": ["array", "null"]}


@pytest.mark.parametrize("state", [ON, NEW], ids=["reviewed", "new"])
def test_listed_a_recorded_study_refusal_is_served_without_the_shapes_refused(listed, state):
    """The recorded refusal, as hosted serves it, validates against the reviewed schema: the shape's ``refused`` is
    left out, ``cause``, ``allowed`` and ``next_call`` stay, and nothing else moves. Control: the refusal as built
    fails that schema (the bug the walk met on hosted)."""
    raw = json.dumps(RECORDED_STUDY_REFUSAL, default=str)
    with _toolsets.level1_context(state):
        schema = output_schema_for("keel_research_plan")
        served = json.loads(published_refusal(raw, "keel_research_plan"))
    assert _errors(RECORDED_STUDY_REFUSAL, schema) != []
    assert _errors(served, schema) == []
    assert "refused" not in served
    assert {k: served[k] for k in ("cause", "allowed", "next_call")} == {
        k: RECORDED_STUDY_REFUSAL[k] for k in ("cause", "allowed", "next_call")
    }
    assert served == {k: v for k, v in RECORDED_STUDY_REFUSAL.items() if k != "refused"}


def test_listed_a_refusal_of_another_kind_keeps_its_refused(listed):
    """Only a key the published schema cannot hold is left out: the backtest kind's reviewed schema declares no
    ``refused``, so its refusal keeps the shape whole (the same string)."""
    envelope = {**deepcopy(RECORDED_STUDY_REFUSAL), "code": "usage_error"}
    raw = json.dumps(envelope, default=str)
    with _toolsets.level1_context(ON):
        assert published_refusal(raw, "keel_backtest_run") is raw


def test_listed_a_studys_own_refused_rows_are_kept(listed):
    """A success answer's ``refused`` rows (an add-plan) are the study's own and fit the reviewed schema: kept."""
    raw = json.dumps({"view": {"kind": "study", "markdown": "x"}, "refused": [{"subject": "x"}]})
    with _toolsets.level1_context(ON):
        assert published_refusal(raw, "keel_research_plan") is raw


def test_off_published_refusal_is_the_same_string(listed):
    """Level 1 off: a refusal carries no shape, so nothing is left out and the text is today's bytes. Also a string
    that is not an envelope, and a tool with no schema."""
    off = {
        k: v
        for k, v in RECORDED_STUDY_REFUSAL.items()
        if k not in ("cause", "refused", "allowed", "next_call")
    }
    raw = json.dumps(off)
    assert published_refusal(raw, "keel_research_plan") is raw
    assert published_refusal("not json", "keel_research_plan") == "not json"
    with_shape = json.dumps(RECORDED_STUDY_REFUSAL)
    assert published_refusal(with_shape, "keel_research_note") is with_shape


def test_listed_the_view_result_validates(listed):
    """End to end through the adapter's view mode: hosted's ``structuredContent`` for the recorded refusal validates
    against the published (reviewed) schema. Strict xfail until the integrator's line lands; then remove the mark."""
    from keel.tools.outcomes._mcp_adapter import result_for_mode

    with _toolsets.level1_context(NEW):
        schema = output_schema_for("keel_research_plan")
        result = result_for_mode(
            "view", json.dumps(RECORDED_STUDY_REFUSAL, default=str), "keel_research_plan"
        )
    assert _errors(result.structured_content, schema) == []
