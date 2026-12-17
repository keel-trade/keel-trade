"""Q-8764: a plan whose form does not fit its template, and any uncoded 422 a research tool gets, are answered in
research's words with a next call where one is obvious, never the strategy gate's "Re-validate locally via
keel_strategy_compose dry_run=True".

keel-api serves a plan-form refusal as ``422 {"detail": {"code": "usage_error", "message", "field"}}``
(``services/keel-api/src/schemas/research.py`` ``plan_form_refusal``, 07 §4.1). The bodies below are keel-api's, read
by ``translate_http_error`` exactly as ``KeelClient`` reads them, then by ``apply_research_refusal`` as every research
handler's guard applies it.

SEED (reversed): in ``apply_research_refusal``, ``row = _plan_form_row(code, detail, args, caller) or …`` ->
``row = REFUSALS.get(code) or …``. The four plan-form arms lose their next call; the controls stay green.
"""

from __future__ import annotations

import json

import pytest
from keel.errors import translate_http_error
from keel.tools.outcomes._research_commands import START_ONE, apply_research_refusal


SUBJ = ['Strategy("str_momrot00000000000000000000@3")']
AXES = ['SettingAxis("step[2].period", [10, 20], name="lb")']
COMPOSE = "keel_strategy_compose dry_run"


def _form(field: str | None, message: str = "words") -> str:
    return json.dumps({"detail": {"code": "usage_error", "message": message, "field": field}})


#: FastAPI's uncoded list, as keel-api served a plan-form refusal before Q-8764 (and still serves any other shape).
UNCODED = json.dumps(
    {
        "detail": [
            {
                "type": "value_error",
                "loc": ["body"],
                "msg": "Value error, a direct run states max_runs",
                "input": {},
                "ctx": {"error": {}},
            }
        ]
    }
)


def _refused(body: str, args: dict, tool: str = "keel_research_plan"):
    return apply_research_refusal(
        translate_http_error(422, body),
        args,
        app_url="https://app.example.test/research",
        tool=tool,
    )


@pytest.fixture(autouse=True)
def _full(monkeypatch):
    monkeypatch.setenv("KEEL_SERVER_PROFILE", "full")


@pytest.mark.parametrize("tool", ["keel_research_plan", "keel_research_run"])
def test_no_subjects_names_the_worked_check_call(tool) -> None:
    err = _refused(_form("subjects"), {"template": "map"}, tool)
    assert err.error_code == "usage_error"
    assert err.recovery_tool == tool and err.recovery_tool_args == START_ONE
    assert COMPOSE not in str(err.suggestion)


@pytest.mark.parametrize("tool", ["keel_research_plan", "keel_research_run"])
def test_a_map_with_no_axes_reads_the_strategys_settings(tool) -> None:
    err = _refused(_form("axes"), {"template": "map", "subjects": SUBJ, "max_runs": 5}, tool)
    assert err.recovery_tool == "keel_research_get"
    assert err.recovery_tool_args == {"subject": 'Strategy("str_momrot00000000000000000000@3")'}


def test_axes_on_a_check_plan_the_same_call_as_a_map() -> None:
    """A plan spends nothing, so the next call is the plan (never the run, which would spend), with only the
    template changed."""
    args = {"template": "check", "subjects": SUBJ, "axes": AXES, "max_runs": 5}
    err = _refused(_form("axes"), args, "keel_research_run")
    assert err.recovery_tool == "keel_research_plan"
    assert err.recovery_tool_args == {"template": "map", "subjects": SUBJ, "axes": AXES}


def test_any_other_form_field_reads_the_research_help_topic() -> None:
    err = _refused(_form("study_id"), {"template": "check", "subjects": SUBJ, "study_id": "stu_a"})
    assert err.recovery_tool == "keel_help" and err.recovery_tool_args == {"topic": "research"}


def test_an_uncoded_422_on_a_research_tool_never_names_a_strategy_tool() -> None:
    err = _refused(UNCODED, {"template": "check", "subjects": SUBJ}, "keel_research_run")
    assert COMPOSE not in str(err.suggestion)
    assert str(err) == "A direct run states max_runs."  # pydantic's prefix is gone, the words kept
    assert err.recovery_tool is None


def test_control_the_strategy_tools_keep_the_fallback() -> None:
    """Control: errors.py's fallback is unchanged; only a research tool's guard rewrites it."""
    err = translate_http_error(422, UNCODED)
    assert COMPOSE in str(err.suggestion)
    assert str(err).startswith("Value error, ")


def test_control_a_usage_error_with_no_field_is_not_a_plan_form() -> None:
    """Control: the addresses read's own usage_error names no field; it keeps its generic answer, and a field-bearing
    usage_error on a tool that sends no plan form is not read as one either."""
    plain = json.dumps({"detail": {"code": "usage_error", "message": "Send one subject."}})
    err = _refused(plain, {"subject": "x"}, "keel_research_get")
    assert err.recovery_tool is None
    err = _refused(_form("axes"), {}, "keel_research_get")
    assert err.recovery_tool is None
