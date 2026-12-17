"""A study plan with issues is a result on the MCP wire, not a failed call (research spec 14 SC-2, SC-3; Q-8790).

Production, 2026-11-20 to 2026-12-03: 36 of 89 ``keel_research_plan`` calls from Claude were flagged errors, against 8
of 1,368 ``keel_strategy_compose`` calls, because a strategy dry run that finds issues is a result and a study plan
that finds issues was ``isError``. 07 §3.4 said "MCP sets ``isError``" for every refusal, written before Q-8210 ruled
that a plan limit is never a failed call; this is the same carve-out for a compile that finds issues.

Through the REAL handler (keel-api's 422 faked: the client raises what ``translate_http_error`` makes of the body),
the adapter's own ``refusal_envelope`` and the REAL ``result_for_mode`` of the tool's registration mode:

* the plan tool and the run tool's direct form (with and without ``max_runs``), refused with study catalog issues:
  ``is_error`` False, ``ready: false`` at the top level, the served ``scope`` and ``plan_fit`` there too, and the
  recorded outcome ``{"validation_ok": False, "issue_codes": [...], "is_error": False}``; the envelope's ``code``,
  ``retryable``, ``detail.issues`` and next step are what they were;
* CONTROLS, the same tools: a malformed request (``usage_error``), an uncoded 422 (``validation_failed``), a 404, a
  5xx, a run by ``plan_id`` and another research tool's refusal carrying the same issues stay ``is_error`` True and
  carry no ``ready``; a plan limit stays unflagged as a plan limit (Q-8210), never as this;
* the CLI: ``apply_research_refusal(...).to_envelope()`` (what the CLI prints and exits non-zero on) is byte-identical
  to the tree before this change for refused plans (the pinned sha256 of each, computed on
  ``git archive a5bd019a39``), and carries no ``ready``. One of the four moved with spec 14 §3.6, on every
  surface: an unknown step's next step (noted at its pin).

SEEDS (each reversed by reversing the edit, md5 checked, 2026-12-03):
  * ``_flag_error`` without its ``is_plan_issues_envelope`` arm -> the three ``is_error`` arms red, 15 green (in this
    file too: ``test_seeded_without_the_carve_out…`` patches the predicate).
  * ``error_outcome`` without its arm -> the three outcome arms red (``{"is_error": True}``), 15 green.
  * ``plan_not_ready`` stamping every research envelope that has a ``detail`` (no tool or issue check) -> the six
    control arms and the plan-limit arm red on ``ready``, 11 green.
"""

from __future__ import annotations

import hashlib
import json
from unittest.mock import MagicMock

import pytest
from keel.errors import KeelError, translate_http_error
from keel.tools.outcomes import _bootstrap, get
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._channels import (
    is_plan_issues_envelope,
    is_plan_limit_envelope,
    study_issue_codes,
)


_bootstrap()

APP = "https://app.usekeel.io"
REF = "str_momrot0000000000000000000@3"
SCOPE = {
    "study_types": {"included": ["check"], "not_included": ["map", "entries", "signal", "compare"]},
    "check_runs_without": ["repick", "nearby"],
    "map_max_settings": None,
    "studies": {"used": 1, "limit": 2, "resets_at": "2026-12-30"},
    "days": {"first": "2023-05-12", "last": "2026-12-02"},
}
PLAN_FIT = {
    "fits": False,
    "findings": [
        {
            "code": "STUDY_PLAN_TEMPLATE_NOT_INCLUDED",
            "unit": "feature:research_template_map",
            "what": "Settings maps",
            "more_plans": ["Trader", "Quant", "Pro"],
            "way": {
                "words": "A Check of the same strategy runs on your plan now.",
                "call": {
                    "tool": "keel_research_plan",
                    "args": {"template": "check", "subjects": [f'Strategy("{REF}")']},
                },
            },
        }
    ],
}
ISSUES = [
    {
        "code": "STUDY_PLAN_HISTORY",
        "path": "/run/days",
        "message": "The days start before Keel's data starts.",
        "severity": "error",
    },
    {
        "code": "STUDY_AXES_NOT_A_SETTING",
        "path": "/steps/map/axes/0",
        "message": "“band” is not one of the settings of Momentum rotation.",
        "severity": "error",
        "valid": ["ROC.period", "TopN.n"],
    },
    {
        "code": "STUDY_PLAN_END_MOVED",
        "path": "/run/days",
        "message": "The days end on Dec 2, 2026, the last day Keel has data for.",
        "severity": "warning",
    },
]
#: keel-api's 422 for a plan the checker did not accept, with what spec 14 §3.2 adds. ``message`` is the first
#: error's words, as every research 422 keel-api raises carries (``research_backend._plan_refusal_words``); a body
#: without it made the envelope's message "API error (fields: code, issues)", which no served body does (Q-8790).
REFUSED = {
    "detail": {
        "code": "STUDY_PLAN_HISTORY",
        "message": ISSUES[0]["message"],
        "issues": ISSUES,
        "scope": SCOPE,
        "plan_fit": PLAN_FIT,
    }
}

PLAN_ARGS = {"template": "map", "subjects": [f'Strategy("{REF}")'], "axes": ["band=1,2,3"]}
#: the three compile calls: the plan tool, and the run tool's direct form with and without max_runs
COMPILES = {
    "plan": ("keel_research_plan", PLAN_ARGS),
    "run_direct": ("keel_research_run", {**PLAN_ARGS, "max_runs": 30}),
    "run_direct_no_ceiling": ("keel_research_run", PLAN_ARGS),
}


def _call(tool: str, args: dict, status: int, body: dict, monkeypatch):
    """``(envelope, result, recorded)`` for ``tool`` meeting keel-api's ``status`` + ``body``: the handler's raised
    refusal, the envelope the adapter returns for it (``refusal_envelope``), the registration mode's result, and
    what the adapter records on the outcome slot (``error_outcome``)."""
    from keel.tools.outcomes import _mcp_adapter as adapter

    monkeypatch.setenv("KEEL_APP_URL", APP)
    exc = translate_http_error(status, json.dumps(body))
    client = MagicMock()
    for verb in ("post", "get", "patch", "put"):
        getattr(client, verb).side_effect = exc
    ctx = ToolContext(api_client=client, app_url=APP)
    with pytest.raises(KeelError) as raised:
        get(tool).handler(dict(args), ctx)
    envelope = adapter.refusal_envelope(raised.value, tool, args)
    result = adapter.result_for_mode(adapter.registration_mode(tool), json.dumps(envelope), tool)
    return envelope, result, adapter.error_outcome(envelope)


@pytest.mark.parametrize("case", sorted(COMPILES))
def test_a_plan_with_issues_is_not_is_error_and_says_ready_false(case, monkeypatch) -> None:
    tool, args = COMPILES[case]
    envelope, result, _ = _call(tool, args, 422, REFUSED, monkeypatch)
    assert is_plan_issues_envelope(envelope), envelope  # non-vacuity: this IS a plan with issues
    assert getattr(result, "is_error", False) is False, (case, envelope)
    structured = result.structured_content
    assert structured["ready"] is False
    # the served scope and plan fit ride the top level, once (they move up from detail)
    assert structured["scope"] == SCOPE and structured["plan_fit"] == PLAN_FIT
    assert "scope" not in structured["detail"] and "plan_fit" not in structured["detail"]
    # the refusal itself is what it was: its code, every issue with its data, the link, not retryable, no plan id
    assert structured["code"] == "STUDY_PLAN_HISTORY" and structured["retryable"] is False
    assert structured["detail"]["issues"] == ISSUES
    assert structured["detail"]["links"]["app"].startswith(f"{APP}/research")
    assert "plan_id" not in structured and structured["message"]
    assert "suggested_next_action" in structured and "what_was_expected" in structured


@pytest.mark.parametrize("case", sorted(COMPILES))
def test_the_recorded_outcome_is_a_failed_validation_not_an_error(case, monkeypatch) -> None:
    """What the hosted dispatcher and the audit row read (``keel.hosting.record_outcome``'s closed keys): the
    verdict and the rule codes of the error issues, as a strategy dry run records them; a note's code is not one."""
    from keel.hosting import (
        close_request_outcome,
        current_request_outcome,
        open_request_outcome,
        record_outcome,
    )

    tool, args = COMPILES[case]
    _, _, recorded = _call(tool, args, 422, REFUSED, monkeypatch)
    assert recorded == {
        "validation_ok": False,
        "issue_codes": ["STUDY_PLAN_HISTORY", "STUDY_AXES_NOT_A_SETTING"],
        "is_error": False,
    }
    token = open_request_outcome()
    try:
        record_outcome(**recorded)  # the closed signature takes every key
        assert current_request_outcome() == recorded
    finally:
        close_request_outcome(token)


CONTROLS = {
    # a malformed request: keel-api's usage_error for a form that does not fit
    "usage": (
        "keel_research_plan",
        PLAN_ARGS,
        422,
        {"detail": {"code": "usage_error", "message": "Send axes with a map.", "field": "axes"}},
    ),
    # an uncoded 422 (FastAPI refused the request's shape)
    "uncoded": (
        "keel_research_plan",
        PLAN_ARGS,
        422,
        {"detail": [{"loc": ["body", "days"], "msg": "Value error, days is two dates"}]},
    ),
    "not_found": (
        "keel_research_plan",
        PLAN_ARGS,
        404,
        {"detail": {"code": "RESEARCH_STUDY_NOT_FOUND", "message": "No such study."}},
    ),
    "outage": ("keel_research_plan", PLAN_ARGS, 503, {"detail": "Service unavailable"}),
    # a run by plan_id is not a compile: the plan was accepted when it was planned
    "plan_id": ("keel_research_run", {"plan_id": "pln_" + "a" * 64}, 422, REFUSED),
    # another research tool's refusal that carries the validator's issues is not a plan
    "other_tool": (
        "keel_research_get",
        {"subject": f'Strategy("{REF}")'},
        422,
        REFUSED,
    ),
}


@pytest.mark.parametrize("case", sorted(CONTROLS))
def test_control_every_other_refusal_stays_an_error(case, monkeypatch) -> None:
    tool, args, status, body = CONTROLS[case]
    envelope, result, recorded = _call(tool, args, status, body, monkeypatch)
    assert not is_plan_issues_envelope(envelope), (case, envelope)
    assert "ready" not in envelope, (case, envelope)
    assert result.is_error is True, (case, envelope)
    assert recorded == {"is_error": True}


def test_control_a_plan_limit_stays_a_plan_limit(monkeypatch) -> None:
    """Q-8210: a research wall is unflagged as a plan limit and records ``plan_limit``; it is not a plan with
    issues, and gains no ``ready``."""
    wall = {
        "detail": {
            "code": "quota_exhausted",
            "message": "Studies can't run yet. You have used 5 of 5 studies; they reset on Mon 7 Dec.",
            "unit": "research_studies",
        }
    }
    envelope, result, recorded = _call(
        "keel_research_run", {**PLAN_ARGS, "max_runs": 30}, 403, wall, monkeypatch
    )
    assert is_plan_limit_envelope(envelope) and not is_plan_issues_envelope(envelope)
    assert "ready" not in envelope and getattr(result, "is_error", False) is False
    assert recorded == {"plan_limit": True, "is_error": False}


def test_the_predicate_needs_the_stamp_and_a_study_error_issue() -> None:
    """Both halves: ``ready: false`` alone is not it, issues alone are not it, and a note is not an error issue."""
    base = {"code": "STUDY_X", "message": "m", "suggested_next_action": {"tool": None, "args": {}}}
    issue = {"code": "STUDY_X", "message": "m", "severity": "error"}
    assert is_plan_issues_envelope({**base, "ready": False, "detail": {"issues": [issue]}})
    assert not is_plan_issues_envelope({**base, "detail": {"issues": [issue]}})
    assert not is_plan_issues_envelope({**base, "ready": False, "detail": {}})
    assert not is_plan_issues_envelope(
        {**base, "ready": False, "detail": {"issues": [{**issue, "severity": "warning"}]}}
    )
    assert not is_plan_issues_envelope(
        {**base, "ready": False, "detail": {"issues": [{**issue, "code": "PARSE_ERROR"}]}}
    )
    # a success envelope (it carries a view) is never an error envelope, whatever it says
    assert not is_plan_issues_envelope(
        {**base, "view": {}, "ready": False, "detail": {"issues": [issue]}}
    )
    assert study_issue_codes({"issues": [issue, dict(issue), {**issue, "code": "STUDY_Y"}]}) == [
        "STUDY_X",
        "STUDY_Y",
    ]


@pytest.mark.parametrize("case", sorted(COMPILES))
def test_seeded_without_the_carve_out_a_plan_with_issues_is_is_error(case, monkeypatch) -> None:
    from keel.tools.outcomes import _mcp_adapter as adapter

    monkeypatch.setattr(adapter, "is_plan_issues_envelope", lambda envelope: False)
    tool, args = COMPILES[case]
    envelope, result, recorded = _call(tool, args, 422, REFUSED, monkeypatch)
    assert result.is_error is True and recorded == {"is_error": True}, (case, envelope)


# ── The CLI is unchanged ───────────────────────────────────────────────

#: sha256 of each case below as the CLI reads it (``{"exit_code", "json": the envelope's bytes, "cli_text"}``,
#: ``json.dumps(..., sort_keys=True)``), computed on the tree BEFORE Q-8790 (``git archive a5bd019a39``).
CLI_BEFORE_SHA256 = {
    "address": "c119f972f74c9944ba76c2a4d55ac7a134eecf90063a33f5aab0d8ee6f604a19",
    "unpinned": "bc03c1409039cf2153d354fac84b0fa636de79e9ab2f14bc9edda530f80c47f0",
    "run_direct": "79155304df2edb3ab00f294ee999be608923d6fafc9180323aeb859b08c4252d",
    # Before: 7056b7b3c85e595d36779889dffb3070d8d25e3f9c4c3c13517afe6842ea5fa9. Spec 14 §3.6 changes this one on
    # every surface, deliberately: an unknown step's next step was "… the research help topic has every form: keel
    # help research"; it is now the step catalog, "A step the catalog names; the research_steps help topic lists
    # every step: keel help research_steps". Its lead, its issue lines, its exit code and every other envelope
    # field are what they were. Q-9000 (2026-12-03) then named the topic in plain words in that one sentence, as
    # keel-api's own fix does ("the research steps help topic"; the call keeps the key): the digest before that
    # was e17213255f1ad6eddc71b68ebb125686c3fdcc42a5099d2bc1817bdac1a71b76, and the last assert pins the sentence.
    "two_issues": "1dec571b03a4b5da379a38b0ac60beb32e8d4d547c057514fd3246229c80468d",
}


def _cli_cases() -> dict:
    return {
        "address": (
            "keel_research_plan",
            {"template": "check", "subjects": [f'Setting("{REF}", set={{"ROC#1.period": 20}})']},
            {
                "code": "STUDY_ADDRESS_SYNTAX",
                "issues": [
                    {
                        "code": "STUDY_ADDRESS_SYNTAX",
                        "path": "/subjects/v3/set",
                        "message": '"ROC#1.period" is not an address.',
                        "severity": "error",
                    }
                ],
            },
        ),
        "two_issues": (
            "keel_research_plan",
            {"source": "study/1 ..."},
            {
                "code": "STUDY_STEP_UNKNOWN",
                "issues": [
                    {
                        "code": "STUDY_STEP_UNKNOWN",
                        "path": "/steps/x",
                        "message": "Step Foo is not in the catalog.",
                        "severity": "error",
                        "valid": ["Backtest", "CostStress"],
                    },
                    {
                        "code": "STUDY_PLAN_HISTORY",
                        "path": "/run/days",
                        "message": "The days start before Keel's data.",
                        "severity": "error",
                        "suggestion": "Start on 2023-05-12.",
                    },
                ],
            },
        ),
        "unpinned": (
            "keel_research_plan",
            {"template": "check", "subjects": ['Strategy("str_abc")']},
            {
                "code": "STUDY_SUBJECT_UNPINNED",
                "issues": [
                    {
                        "code": "STUDY_SUBJECT_UNPINNED",
                        "path": "/subjects/a",
                        "message": "Pin a version.",
                        "severity": "error",
                        "valid": ["str_abc@7"],
                    }
                ],
            },
        ),
        "run_direct": (
            "keel_research_run",
            {
                "template": "check",
                "subjects": ['Strategy("str_abc@7")'],
                "max_runs": 5,
                "coins": "BTC",
            },
            {
                "code": "STUDY_COINS_HOW_MISSING",
                "issues": [
                    {
                        "code": "STUDY_COINS_HOW_MISSING",
                        "path": "/run/coins",
                        "message": "Coins need a rule.",
                        "severity": "error",
                        "valid": ['Coins("BTC", chosen=ByHand())'],
                    }
                ],
            },
        ),
    }


def test_the_cli_reads_the_same_envelope_and_text_as_before() -> None:
    """The CLI never takes the MCP wire step: what it prints (``cli_refusal_text``), the ``--format json`` envelope
    and the exit code are byte-identical to the tree before this change, and the envelope carries no ``ready``."""
    from keel.tools.outcomes._research_commands import apply_research_refusal, cli_refusal_text

    out = {}
    for name, (tool, args, detail) in _cli_cases().items():
        err = translate_http_error(422, json.dumps({"detail": detail}))
        env = apply_research_refusal(err, args, app_url=f"{APP}/research", tool=tool).to_envelope()
        assert "ready" not in env and err.exit_code == 7, name
        out[name] = {
            "exit_code": err.exit_code,
            "json": json.dumps(env, sort_keys=False),
            "cli_text": cli_refusal_text(env),
        }
    assert len(out) == 4 and out["address"]["cli_text"].startswith("Plan refused: 1 issue;")
    got = {
        name: hashlib.sha256(json.dumps(case, sort_keys=True).encode()).hexdigest()
        for name, case in out.items()
    }
    assert got == CLI_BEFORE_SHA256
    assert out["two_issues"]["cli_text"].splitlines()[-2] == (
        "A step the catalog names; the research steps help topic lists every step: keel help research_steps"
    )
