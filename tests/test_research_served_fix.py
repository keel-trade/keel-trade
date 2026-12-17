"""Q-8741: a refused plan whose fix keel-api served as data is answered with the same call, fixed.

keel-api now serves the fix of two refusals as data on the issue (``valid``): an unpinned strategy's pin
(STUDY_SUBJECT_UNPINNED, "Pin it: version 7.", ``valid: ["str_…@7"]``) and coins named with no rule as the whole call
(STUDY_COINS_HOW_MISSING, ``valid: ['Coins(["BTC", "ETH"], chosen=ByHand())']``). The next call an agent is given is
that same plan with the fix applied, not ``keel_help(topic="research")``. With no served fix (an older keel-api, a
strategy the caller cannot read, coins written inside a whole document) the refusal keeps its next step.

SEEDS (each reversed by reversing the edit, files sha-identical after; recorded in the commit body):
- ``served_fix`` always ``None``: the five fixed-call arms red; the three keep-its-next-step controls stay green.
- the pin replaces the bare id unquoted (``base`` for ``'"' + base + '"'``): only the compare arm reds (its pinned
  ``Strategy("str_…@2")`` became ``…@4@2``).
"""

from __future__ import annotations

import json

import pytest
from keel.errors import KeelError
from keel.tools.outcomes._research_commands import SERVED_FIX_REASONS, apply_research_refusal


SID = "str_momrot00000000000000000000"
OTHER = "str_" + "b" * 26


def _refused(*issues: dict) -> KeelError:
    err = KeelError("Plan refused", error_code="STUDY_X")
    err.detail = {"code": issues[0]["code"], "message": "refused", "issues": list(issues)}
    return err


def _unpinned(path: str, pin: str | None) -> dict:
    issue = {
        "code": "STUDY_SUBJECT_UNPINNED",
        "path": path,
        "message": "This reference names no version; every reference in a study is pinned.",
        "severity": "error",
        "suggestion": "Pin it: version 7." if pin else "Pin it: the version you mean.",
    }
    if pin:
        issue["valid"] = [pin]
    return issue


@pytest.mark.parametrize("tool", ["keel_research_plan", "keel_research_run"])
def test_an_unpinned_strategy_is_answered_with_the_same_call_pinned(tool) -> None:
    args = {"template": "check", "subjects": [f'Strategy("{SID}")'], "days": None, "max_runs": None}
    err = apply_research_refusal(
        _refused(_unpinned("/subjects/s1/args/0", f"{SID}@7")), args, tool=tool
    )
    assert err.recovery_tool == tool
    assert err.recovery_tool_args == {"template": "check", "subjects": [f'Strategy("{SID}@7")']}
    assert err.suggestion == SERVED_FIX_REASONS["STUDY_SUBJECT_UNPINNED"]


def test_a_compare_pins_each_strategy_and_leaves_a_pinned_one_alone() -> None:
    args = {
        "template": "compare",
        "subjects": [
            f'Strategy("{SID}")',
            f'Strategy("{OTHER}@2")',
            f'Output("{OTHER}", output="x")',
        ],
    }
    err = apply_research_refusal(
        _refused(
            _unpinned("/subjects/s1/args/0", f"{SID}@7"),
            _unpinned("/subjects/s3/args/0", f"{OTHER}@4"),
        ),
        args,
        tool="keel_research_plan",
    )
    assert err.recovery_tool_args["subjects"] == [
        f'Strategy("{SID}@7")',
        f'Strategy("{OTHER}@2")',  # already pinned: untouched
        f'Output("{OTHER}@4", output="x")',
    ]


def test_coins_named_with_no_rule_are_answered_with_the_whole_call() -> None:
    whole = 'Coins(["BTC", "ETH"], chosen=ByHand())'
    issue = {
        "code": "STUDY_COINS_HOW_MISSING",
        "path": "/run/coins",
        "message": "The coins do not say how they were chosen.",
        "severity": "error",
        "suggestion": f"To name them by hand, write {whole}; or add the rule that picked them.",
        "valid": [whole],
    }
    args = {
        "template": "check",
        "subjects": [f'Strategy("{SID}@3")'],
        "coins": 'Coins(["BTC", "ETH"])',
    }
    err = apply_research_refusal(_refused(issue), args, tool="keel_research_plan")
    assert (err.recovery_tool, err.recovery_tool_args) == (
        "keel_research_plan",
        {**args, "coins": whole},
    )
    assert err.suggestion == SERVED_FIX_REASONS["STUDY_COINS_HOW_MISSING"]


@pytest.mark.parametrize(
    "issue,args",
    [
        # no pin served (a strategy the caller cannot read, or an older keel-api)
        (
            _unpinned("/subjects/s1/args/0", None),
            {"template": "check", "subjects": [f'Strategy("{SID}")']},
        ),
        # a whole document: the subject is in `source`, so there is no `subjects` to fix
        (
            _unpinned("/subjects/v3/args/0", f"{SID}@7"),
            {"source": f'Subjects(v3=Strategy("{SID}"))'},
        ),
    ],
)
def test_without_a_served_fix_the_refusal_keeps_its_next_step(issue, args) -> None:
    """Research spec 14 §3.6 (Q-8790): the next step is never the general research help topic (it was
    ``keel_help(topic="research")`` for both arms). A study-type call names the rule's own help; a whole document
    names no call, and the rule topic once in its words."""
    err = apply_research_refusal(_refused(issue), args, tool="keel_research_plan")
    if "source" in args:
        assert err.recovery_tool is None and not err.recovery_tool_args
        assert err.suggestion == (
            'Each line names its fix; keel_help(topic="rule:STUDY_SUBJECT_UNPINNED") explains the first.'
        )
    else:
        assert err.recovery_tool == "keel_help"
        assert err.recovery_tool_args == {"topic": "rule:STUDY_SUBJECT_UNPINNED"}


def test_another_tool_is_not_given_a_plan_call() -> None:
    """Control: the fix is for the two plan forms only (keel_research_get reads a subject; nothing to re-send)."""
    err = apply_research_refusal(
        _refused(_unpinned("/subject", f"{SID}@7")),
        {"subject": f'Strategy("{SID}")'},
        tool="keel_research_get",
    )
    assert err.recovery_tool != "keel_research_get" or err.recovery_tool_args != {
        "subject": f'Strategy("{SID}@7")'
    }


def test_the_mcp_text_names_the_fixed_call() -> None:
    """Over the hosted listed server: the refusal's text ends with the fixed call before the app link."""
    from unittest import mock

    from keel.errors import ValidationError

    from tests.test_mcp_argument_shape import _call, _text

    detail = {
        "code": "STUDY_SUBJECT_UNPINNED",
        "message": "Plan refused",
        "issues": [_unpinned("/subjects/s1/args/0", f"{SID}@7")],
    }

    def refuse(*_a, **_k):
        err = ValidationError("Plan refused")
        err.detail = detail
        raise err

    with mock.patch("keel.tools.outcomes.research_plan.call", refuse):
        result, _sent = _call(
            "keel_research_plan", {"template": "check", "subjects": [f'Strategy("{SID}")']}
        )
    text = _text(result)
    assert "Pin it: version 7." in text
    assert (
        SERVED_FIX_REASONS["STUDY_SUBJECT_UNPINNED"]
        + " "
        + 'keel_research_plan(template="check", subjects=['
        in text
    ), text
    assert f"{SID}@7" in text.split(SERVED_FIX_REASONS["STUDY_SUBJECT_UNPINNED"], 1)[1]
    json.dumps(result.structured_content)  # serialisable
