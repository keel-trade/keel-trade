"""K1 (L2-8), the SDK half: a refused hand-written study names where a working document comes from.

W09 Opus planned 7 studies from a template's source and none was refused; every hand-written study in level 2 was
refused one to three times, and W06 Sonnet wrote four versions of a signal study its plan did not run. With level 1
on, the refusal of a document names the template call with ``show_source`` over the document's own subjects, the
study types the plan runs and the ones it lacks. No ``next_call``: each issue line names its own fix (Opus follows
a ``next_call``). Off, today's words.
"""

from __future__ import annotations

import json

from keel.errors import translate_http_error
from keel.tools.outcomes import _toolsets
from keel.tools.outcomes._research_commands import (
    _document_subjects,
    apply_research_refusal,
    plan_not_ready,
    refusal_text,
)


APP = "https://app.usekeel.io"
ON = _toolsets.Level1State(on=True, capabilities=frozenset())
OFF = _toolsets.LEVEL1_OFF
DOC = (
    'Study(title="Price after high funding")\n'
    'Subjects(s1=Output("str_x@1", output="high_funding", role="event"))\n'
    'Run(days=Days("2025-12-14", "2026-10-30"), coins=Coins(chosen=SubjectUniverse("s1")), costs="none")\n'
    "Steps(after=EventReturns(before=5, after=10, counts=true))\n"
)
ISSUES = [
    {
        "code": "STUDY_SYNTAX",
        "path": "/steps/after/counts",
        "message": "true is written True in a study",
        "suggestion": "Write counts=True.",
        "severity": "error",
    },
    {
        "code": "STUDY_SYNTAX",
        "path": "/run/costs",
        "message": 'costs is Costs(fee=..., slippage=...) or NoCosts(), not "none"',
        "suggestion": "Write costs=NoCosts().",
        "severity": "error",
    },
]
SCOPE = {
    "study_types": {"included": ["check", "map", "entries"], "not_included": ["signal", "compare"]}
}


def _envelope(state, args: dict, **detail) -> dict:
    body = {"detail": {"code": ISSUES[0]["code"], "issues": ISSUES, **detail}}
    err = translate_http_error(422, json.dumps(body))
    with _toolsets.level1_context(state):
        env = apply_research_refusal(
            err, args, app_url=f"{APP}/research", tool="keel_research_plan"
        ).to_envelope()
    return plan_not_ready(env, "keel_research_plan", args)


def test_a_refused_document_names_the_template_start_and_what_the_plan_runs():
    env = _envelope(ON, {"source": DOC}, scope=SCOPE)
    said = env["what_was_expected"]
    assert (
        'keel_research_plan(template="check", subjects=["Output(\\"str_x@1\\", output=\\"high_funding\\",'
        ' role=\\"event\\")"], show_source=true)'
    ) in said
    assert "template is one of check, map, entries." in said
    assert "This plan does not run signal, compare studies." in said
    # no next call: each line names its own fix
    assert env["suggested_next_action"] == {"tool": None, "args": {}}
    assert "Write counts=True." in refusal_text(env)


def test_off_is_todays_words():
    on, off = (
        _envelope(ON, {"source": DOC}, scope=SCOPE),
        _envelope(OFF, {"source": DOC}, scope=SCOPE),
    )
    assert off["what_was_expected"] == (
        'Each line names its fix; keel_help(topic="rule:STUDY_SYNTAX") explains the first.'
    )
    assert on["what_was_expected"].startswith(off["what_was_expected"] + " ")
    for key in ("code", "message", "suggested_next_action", "detail"):
        assert on[key] == off[key]


def test_no_study_types_served_says_nothing_new():
    """The control: a refusal with no ``scope`` (one raised before the caller is read) keeps today's words."""
    env = _envelope(ON, {"source": DOC})
    assert env["what_was_expected"] == (
        'Each line names its fix; keel_help(topic="rule:STUDY_SYNTAX") explains the first.'
    )


def test_a_template_call_is_not_a_document_and_is_not_changed():
    env = _envelope(ON, {"template": "check", "subjects": ['Strategy("str_x@1")']}, scope=SCOPE)
    assert "show_source" not in json.dumps(env)


def test_the_subjects_are_read_from_the_document():
    assert _document_subjects(DOC) == ['Output("str_x@1", output="high_funding", role="event")']
    assert _document_subjects('Study(title="T")\nSubjects()\n') == []
    assert _document_subjects("Subjects(a=Strategy(") == []
