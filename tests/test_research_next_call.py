"""The next call of a study plan that is not ready follows research spec 14 §3.6 (SC-10; Q-8790).

Until Q-8790 a refused plan's next step was "the research help topic has every form: keel_help(topic=research)"
unless one of two codes had a served fix (staging, 2026-12-03). That page's only complete examples are whole
documents, the form refused twice as often (production: 7 of 14 document plans refused, 21 of 92 study-type plans).
The order now: the same call corrected when EVERY error has a served fix in the call's own fields; the read that
lists the valid values (a subject's addresses, Keel's library); the call that runs on the account's plan when a
finding serves one; for a whole document no call, each line carrying its fix and the first issue's rule topic named
once; anything else the rule's own help, ``keel_help(topic="rule:<CODE>")``.

SEEDS (each reversed by reversing the edit, md5 checked, 2026-12-03):
  * ``_study_issue_row``'s topic back to ``{"topic": "research"}`` -> the catalog sweep red on all four arms, the
    document, anything-else and one-of-two arms red (7 red); the same-call, one-kind, address and finding arms stay
    green (4).
  * ``served_fix`` fixing the first code only (the tree before) -> the one-of-two arm red (the call comes back
    "corrected" with its second error still in it) and the both-fixed arm red (one field fixed); 9 green.
"""

from __future__ import annotations

import json

import pytest
from keel.errors import translate_http_error
from keel.tools.outcomes._research_commands import (
    RULE_HELP_REASON,
    SAME_CALL_CORRECTED,
    apply_research_refusal,
    plan_not_ready,
    refusal_text,
)
from keel.tools.outcomes._research_view import next_call

from . import _plan_catalog


APP = "https://app.usekeel.io"
REF = "str_momrot0000000000000000000@3"
UNPINNED = {
    "code": "STUDY_SUBJECT_UNPINNED",
    "path": "/subjects/a",
    "message": "This reference names no version; every reference in a study is pinned.",
    "severity": "error",
    "valid": ["str_abc@7"],
}
COINS = {
    "code": "STUDY_COINS_HOW_MISSING",
    "path": "/run/coins",
    "message": "These coins name no rule for how they were chosen.",
    "severity": "error",
    "valid": ['Coins("BTC", "ETH", chosen=ByHand())'],
}
HISTORY = {
    "code": "STUDY_PLAN_HISTORY",
    "path": "/run/days",
    "message": "Keel's 1h data starts on 2023-05-12; the days start on 2021-01-01.",
    "severity": "error",
    "suggestion": "Start the days on 2023-05-12 or later.",
}
AXIS = {
    "code": "STUDY_ADDRESS_NOT_FOUND",
    "path": "/steps/map/axes/0",
    "message": "No address band.",
    "severity": "error",
}
WAY = {
    "words": "A Check of the same strategy runs on your plan now.",
    "call": {
        "tool": "keel_research_plan",
        "args": {"template": "check", "subjects": [f'Strategy("{REF}")']},
    },
}
PLAN_FIT = {
    "fits": False,
    "findings": [
        {
            "code": "STUDY_PLAN_TEMPLATE_NOT_INCLUDED",
            "unit": "feature:research_template_map",
            "what": "Settings maps are included on Trader, Quant and Pro. Plans are changed in the Keel web app.",
            "more_plans": ["Trader", "Quant", "Pro"],
            "way": WAY,
        }
    ],
}


def _envelope(issues: list[dict], args: dict, tool: str = "keel_research_plan", **detail) -> dict:
    """The envelope the MCP wire carries for a plan refused with ``issues`` (keel-api's 422 through the SDK's real
    path: ``translate_http_error`` -> ``apply_research_refusal`` -> ``plan_not_ready``)."""
    body = {"detail": {"code": issues[0]["code"], "issues": issues, **detail}}
    err = translate_http_error(422, json.dumps(body))
    env = apply_research_refusal(err, args, app_url=f"{APP}/research", tool=tool).to_envelope()
    return plan_not_ready(env, tool, args)


def _calls(env: dict) -> list[str]:
    return [line for line in refusal_text(env).splitlines() if "keel_" in line]


def test_every_error_fixed_is_the_same_call_corrected() -> None:
    args = {"template": "check", "subjects": ['Strategy("str_abc")'], "coins": "BTC, ETH"}
    env = _envelope([UNPINNED, COINS], args)
    assert env["suggested_next_action"] == {
        "tool": "keel_research_plan",
        "args": {
            "template": "check",
            "subjects": ['Strategy("str_abc@7")'],
            "coins": 'Coins("BTC", "ETH", chosen=ByHand())',
        },
        "reason": SAME_CALL_CORRECTED,
    }
    # said once, after the issue lines, as the renderer writes a call for this caller's surface
    assert _calls(env) == [
        f"{SAME_CALL_CORRECTED} {next_call('keel_research_plan', env['suggested_next_action']['args'])}"
    ]
    assert _calls(env)[0].startswith(
        'The same call, corrected: keel_research_plan(template="check", subjects=['
    )


def test_one_kind_of_fix_keeps_its_own_reason() -> None:
    """Control: a call with one kind of fix names what was fixed, as before (Q-8741)."""
    env = _envelope([UNPINNED], {"template": "check", "subjects": ['Strategy("str_abc")']})
    assert env["suggested_next_action"]["reason"] == (
        "The same call, each strategy pinned to its current version:"
    )
    assert env["suggested_next_action"]["args"]["subjects"] == ['Strategy("str_abc@7")']


def test_a_fix_for_one_error_of_two_is_not_the_next_call() -> None:
    """The first error has a served fix and the second does not: sending the "corrected" call would be refused
    again, so it is not the next call. The second error's rule is not lost: each line carries its fix."""
    args = {"template": "check", "subjects": ['Strategy("str_abc")'], "days": "2021-01-01.."}
    env = _envelope([UNPINNED, HISTORY], args)
    action = env["suggested_next_action"]
    assert action["tool"] == "keel_help" and action["args"] == {
        "topic": "rule:STUDY_SUBJECT_UNPINNED"
    }
    assert "Start the days on 2023-05-12 or later." in refusal_text(env)


def test_an_address_issue_reads_the_subjects_addresses_wherever_it_sits() -> None:
    args = {"template": "map", "subjects": [f'Strategy("{REF}")'], "axes": ["band=1,2"]}
    env = _envelope([HISTORY, AXIS], args)  # the address issue is not the first
    assert env["suggested_next_action"] == {
        "tool": "keel_research_get",
        "args": {"subject": f'Strategy("{REF}")'},
        "reason": "An address the subject has; this lists them:",
    }
    assert len(_calls(env)) == 1  # the read is named once (the words' own line)


def test_a_finding_with_a_way_names_the_call_that_runs_on_the_plan() -> None:
    args = {"template": "map", "subjects": [f'Strategy("{REF}")'], "days": "2021-01-01.."}
    env = _envelope([HISTORY], args, plan_fit=PLAN_FIT)
    assert env["suggested_next_action"] == {
        "tool": "keel_research_plan",
        "args": WAY["call"]["args"],
        "reason": WAY["words"],
    }
    assert env["plan_fit"] == PLAN_FIT  # the wire carries the finding at its top level
    assert _calls(env) == [f"{WAY['words']} {next_call('keel_research_plan', WAY['call']['args'])}"]
    assert 'keel_research_plan(template="check", subjects=[' in _calls(env)[0]


def test_a_document_names_no_call_and_the_rule_topic_once() -> None:
    env = _envelope(
        [HISTORY, {**HISTORY, "code": "STUDY_BAR_AT_INVALID", "path": "/bars/0"}],
        {"source": "study/1"},
    )
    assert env["suggested_next_action"] == {"tool": None, "args": {}}
    text = refusal_text(env)
    assert text.count("keel_help(") == 1
    assert (
        'Each line names its fix; keel_help(topic="rule:STUDY_PLAN_HISTORY") explains the first.'
        in text
    )
    assert text.splitlines()[-1] == f"View in Keel: {APP}/research"


@pytest.mark.parametrize(
    "args", [{"source": "study/1"}, {"study_id": "stu_a", "source": "study/1"}]
)
def test_an_unknown_step_reads_the_step_catalog(args: dict) -> None:
    """The read that lists the valid values (Q-8796: the issue's own fix names the ``research_steps`` topic, and it
    carries the nearest step names in ``valid``), in a document too: it comes before the document rule."""
    step = {
        "code": "STUDY_STEP_UNKNOWN",
        "path": "/steps/x",
        "message": "Step Foo is not in the catalog.",
        "severity": "error",
        "suggestion": "Pick a step from the step catalog; the research steps help topic lists every step.",
        "valid": ["Backtest", "CostStress"],
    }
    env = _envelope([HISTORY, step], args)  # wherever it sits in the list
    assert env["suggested_next_action"] == {
        "tool": "keel_help",
        "args": {"topic": "research_steps"},
        "reason": "A step the catalog names; the research steps help topic lists every step:",
    }
    text = refusal_text(env)
    assert "valid (2): Backtest, CostStress" in text and text.count("keel_help(") == 1


def test_anything_else_is_the_rules_own_help() -> None:
    args = {"template": "check", "subjects": [f'Strategy("{REF}")'], "days": "2021-01-01.."}
    env = _envelope([HISTORY], args)
    assert env["suggested_next_action"] == {
        "tool": "keel_help",
        "args": {"topic": "rule:STUDY_PLAN_HISTORY"},
        "reason": RULE_HELP_REASON,
    }
    assert _calls(env) == [f'{RULE_HELP_REASON} keel_help(topic="rule:STUDY_PLAN_HISTORY")']


def _study_codes() -> list[str]:
    path = _plan_catalog.REPO_ROOT / "libs" / "research" / "fixtures" / "study_rule_catalog.json"
    return sorted(k for k in json.loads(path.read_text()) if k.startswith("STUDY_"))


@pytest.mark.parametrize("form", ["study_type", "document"])
@pytest.mark.parametrize("tool", ["keel_research_plan", "keel_research_run"])
def test_no_study_refusal_names_the_general_help_topic(tool: str, form: str) -> None:
    """Spec 14 item 11's proof, over every code of the study catalog and both plan forms: the next step and the text
    never name ``keel_help(topic="research")``."""
    codes = _study_codes()
    assert len(codes) >= 91 and all(
        c.startswith("STUDY_") for c in codes
    )  # non-vacuity: the whole catalog
    args = (
        {"source": "study/1"}
        if form == "document"
        else {"template": "check", "subjects": [f'Strategy("{REF}")']}
    )
    named = 0
    for code in codes:
        issue = {"code": code, "path": "/x", "message": "m.", "severity": "error"}
        env = _envelope([issue], dict(args), tool=tool)
        action = env["suggested_next_action"]
        assert action.get("args") != {"topic": "research"}, code
        if code == "STUDY_STEP_UNKNOWN":
            assert action["args"] == {"topic": "research_steps"}
        text = refusal_text(env)
        assert 'topic="research"' not in text and "research help topic" not in text, (code, text)
        named += "keel_" in text
    assert named == len(codes)  # every refusal names a call or a rule topic
