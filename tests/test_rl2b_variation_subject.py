"""L2-9 (W40 Opus), the SDK half: a variation subject's refusal answers with the same call, corrected.

keel-api refuses ``Strategy("str_…@1{…}")`` as ``STUDY_SUBJECT_VARIATION`` and serves the ``Setting`` it is written as
(the issue's ``valid``). With level 1 on, the next call is the same plan with each variation subject replaced by its
Setting, which studies those settings with nothing saved (W40 Opus checked the saved version instead, believing the
variation needed a save). Off: no same-call fix, the rule's help as today.

SEED (reversed): ``_variation_settings`` returning None -> the first arm reds; the off arm stays green.
"""

from __future__ import annotations

import json

from keel.errors import translate_http_error
from keel.tools.outcomes import _toolsets
from keel.tools.outcomes._research_commands import apply_research_refusal, plan_not_ready


APP = "https://app.usekeel.io"
ON = _toolsets.Level1State(on=True, capabilities=frozenset())
OFF = _toolsets.LEVEL1_OFF
VARIED = 'Strategy("str_01m9wp0jbaymhv34px0p8mfp4t@1{step[1].period=30,step[6].duration=\\"1d\\"}")'
SETTING = 'Setting("str_01m9wp0jbaymhv34px0p8mfp4t@1", set={"step[1].period": 30, "step[6].duration": "1d"})'
ISSUE = {
    "code": "STUDY_SUBJECT_VARIATION",
    "path": "/subjects/s1/args/0",
    "message": "This reference has settings written on it, which makes it a variation; a study names a version.",
    "suggestion": (
        "Write it as a Setting of that version, with the settings in set={...}: it studies the variation, and "
        "nothing is saved."
    ),
    "severity": "error",
    "valid": [SETTING],
}
ARGS = {
    "template": "check",
    "subjects": [VARIED],
    "days": {"start": "2024-07-27", "end": "2026-11-30"},
}


def _envelope(state, issues: list[dict], args: dict = ARGS) -> dict:
    body = {"detail": {"code": issues[0]["code"], "issues": issues}}
    err = translate_http_error(422, json.dumps(body))
    with _toolsets.level1_context(state):
        env = apply_research_refusal(
            err, dict(args), app_url=f"{APP}/research", tool="keel_research_plan"
        ).to_envelope()
    return plan_not_ready(env, "keel_research_plan", args)


def test_on_the_next_call_is_the_same_plan_with_the_setting():
    nxt = _envelope(ON, [ISSUE])["suggested_next_action"]
    assert nxt["tool"] == "keel_research_plan"
    assert nxt["args"] == {**ARGS, "subjects": [SETTING]}


def test_off_there_is_no_same_call_fix():
    nxt = _envelope(OFF, [ISSUE])["suggested_next_action"]
    assert nxt["tool"] == "keel_help"
    assert nxt["args"] == {"topic": "rule:STUDY_SUBJECT_VARIATION"}


def test_a_served_setting_that_does_not_pair_with_a_subject_makes_no_fix():
    """The control: a Setting of another version, or one more Setting than variation subjects, is not applied."""
    other = {**ISSUE, "valid": [SETTING.replace("4t@1", "4t@2")]}
    assert _envelope(ON, [other])["suggested_next_action"]["tool"] == "keel_help"
    plain = {**ARGS, "subjects": ['Strategy("str_01m9wp0jbaymhv34px0p8mfp4t@1")']}
    assert _envelope(ON, [ISSUE], plain)["suggested_next_action"]["tool"] == "keel_help"
