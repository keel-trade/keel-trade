"""At the wall of a study type the plan lacks, an agent reads what runs now and the call that plans it, on the plan
answer and on the refused run (founder, 2026-11-24).

keel-api serves the way forward in the ``other_template`` remedy (``plan_form``: a Check of the same subject, and
one sentence; ``services/keel-api/tests/test_research_other_template_remedy_postgres.py`` proves the served shape
and that the form runs on Free). Here the real MCP server (``create_server().call_tool``: handler, envelope, channel
reducer, adapter) over those served bodies, on the listed profile the Claude and ChatGPT directories use:

- the plan text leads the wall with the sentence and ``keel_research_plan(template="check", subjects=[...])``,
  and no longer prints the issue line "…: not included in this account's plan." above it;
- a refused ``keel_research_run`` carries ``suggested_next_action`` = that call, and its text says it;
- with no study for the subject (a signal) the sentence is said and no call is invented.

SEEDS (each reversed by reversing the edit): (a) ``plan_text`` without its way-on block: the two plan arms red, the
control green. (b) ``apply_research_refusal`` without its ``other_template`` block: the two run arms red.
Control: the remedy as it was served before (no ``words``) adds no line and no call.
"""

from __future__ import annotations

import copy
import json
from unittest.mock import patch

from tests.test_research_listed_strip import _call, _everything, _plan_body


SUBJECT = 'Strategy("str_momrot00000000000000000000@3")'
WALL = (
    "Entries and exits studies are included on Trader and Pro. Free runs the Check, which covers costs, delay "
    "and chance. Plans are changed in the Keel web app."
)
ISSUE = "Entries and exits: not included in this account's plan."
SAME = "A Check of the same strategy runs on your plan now."
# What keel-api serves since Q-8990 item 3: a plain statement and nothing more (it went on "A Check of any strategy
# runs on it now.", no way forward for a question about a signal).
NONE_FITS = "A Check needs exactly one strategy, so your plan has no study of this signal."
# Q-8990 item 5: with Keel's own study of the signal published, the sentence says so and the remedy serves its read.
PUBLISHED = f"{NONE_FITS} Keel's own study of this signal is published."
SHARE = "S" * 23
READ = f'keel_research_get(share_id="{SHARE}")'
LIMIT = "Plan limit; on this plan the same call is refused the same way."
CALL = 'keel_research_plan(template="check", subjects=["Strategy(\\"str_momrot00000000000000000000@3\\")"])'


def _remedy(*, form: bool = True, words: str | None = SAME, read: bool = False) -> dict:
    action = {"label": "Start a Check", "template": "check"}
    out: dict = {"kind": "other_template", "included": ["check"], "actions": [action]}
    if read:
        out["read"] = {"share_id": SHARE}
    if form:
        action["subjects"] = [SUBJECT]
        out["plan_form"] = {"template": "check", "subjects": [SUBJECT]}
    if words:
        out["words"] = words
    return out


def _walled(remedy: dict) -> dict:
    body = _plan_body()
    body["run_allowed"] = False
    body["words"] = {**body["words"], "limit": WALL}
    body["limits"] = [
        {"unit": "feature:research_template_entries", "moment": "template_gate", "steps": ["trades"],
         "code": "STUDY_PLAN_TEMPLATE_NOT_INCLUDED", "remedy": remedy}
    ]  # fmt: skip
    body["issues"] = [
        *body.get("issues", []),
        {"code": "STUDY_PLAN_TEMPLATE_NOT_INCLUDED", "path": "/steps", "severity": "warning",
         "message": ISSUE, "suggestion": "Plans are changed in the Keel web app."},
    ]  # fmt: skip
    return body


def _text(result) -> str:
    return "\n".join(getattr(block, "text", "") or "" for block in result.content or [])


def _plan(remedy: dict) -> str:
    return _text(_call("listed", "keel_research_plan", {"template": "entries"}, _walled(remedy)))


def test_the_plan_text_leads_the_wall_with_what_runs_now_and_its_call() -> None:
    # Research spec 14 §3.3 (Q-8790): the finding leads the answer: the wall, then the call that works now (Q-8761
    # put the call above the wall, both at the end of the plan's own lines)
    text = _plan(_remedy())
    lines = text.splitlines()
    assert WALL in lines
    assert f"{SAME} {CALL} plans it." in lines
    assert lines.index(f"{SAME} {CALL} plans it.") == lines.index(WALL) + 1
    assert not any(line.startswith(("Plan · ", "Steps (")) for line in lines)
    assert ISSUE not in text  # the wall says it once, with the plans and the way on


def test_with_no_study_for_the_subject_the_sentence_is_said_and_no_call_is_invented() -> None:
    text = _plan(_remedy(form=False, words=NONE_FITS))
    assert NONE_FITS in text.splitlines()
    assert "keel_research_plan(" not in text


def test_a_published_study_of_the_subject_is_the_way_and_its_read_is_the_call() -> None:
    """Q-8999 second pass (Q-8990 item 5): no study type on the plan can study this signal and Keel has published
    its own study of it. keel-api serves the read as the way's call (``remedy.read``; on a plan-fit finding,
    ``way.call`` with ``keel_research_get``). The line states it as a fact, "… reads it.", and it is the answer's
    ``next`` (spec 14 §3.6: a served way's call).

    Seed (reversed by the same edit): ``way_line``'s "reads it." entry removed -> the three arms red on the bare
    call. Control: the same sentence with no read served names no call (the test above)."""
    line = f"{PUBLISHED} {READ} reads it."
    result = _call(
        "listed",
        "keel_research_plan",
        {"template": "entries"},
        _walled(_remedy(form=False, words=PUBLISHED, read=True)),
    )
    lines = _text(result).splitlines()
    assert lines.index(line) == lines.index(WALL) + 1 and "keel_research_plan(" not in _text(result)
    assert result.structured_content["next"] == line
    # the same way served on a plan-fit finding (spec 14 §3.2)
    body = _walled(_remedy(form=False, words=None))
    body["ready"] = False
    body["plan_fit"] = {
        "fits": False,
        "findings": [
            {
                "code": "STUDY_PLAN_TEMPLATE_NOT_INCLUDED",
                "unit": "feature:research_template_entries",
                "what": WALL,
                "more_plans": ["Trader", "Pro"],
                "way": {
                    "words": PUBLISHED,
                    "call": {"tool": "keel_research_get", "args": {"share_id": SHARE}},
                },
            }
        ],
    }
    result = _call("listed", "keel_research_plan", {"template": "entries"}, body)
    assert line in _text(result).splitlines() and result.structured_content["next"] == line
    # and a refused run names the read as its next call
    refused = _refused_run(_remedy(form=False, words=PUBLISHED, read=True))
    envelope = copy.deepcopy(refused.structured_content or {})
    action = envelope.get("suggested_next_action") or (envelope.get("error") or {}).get(
        "suggested_next_action"
    )
    assert action["tool"] == "keel_research_get" and action["args"] == {"share_id": SHARE}
    assert READ in _text(refused) and "keel_research_plan(" not in _text(refused)


def test_control_a_remedy_with_no_sentence_adds_nothing() -> None:
    text = _plan(_remedy(form=False, words=None))
    assert WALL in text.splitlines()  # non-vacuity: the wall itself is printed
    assert SAME not in text and "keel_research_plan(" not in text


def _refused_run(remedy: dict):
    """A ``keel_research_run`` of a plan the planner served not runnable: keel-api's 403 as the client raises it."""
    import asyncio
    import os

    from keel.errors import translate_http_error
    from keel.tools.outcomes._toolsets import research_served_context

    body = json.dumps(
        {"detail": {"code": "plan_feature_unavailable", "message": WALL,
                    "unit": "feature:research_template_entries", "remedy": remedy}}
    )  # fmt: skip

    def post(self, path, *, json=None, headers=None, **params):
        raise translate_http_error(403, body)

    async def go():
        from keel.mcp.server import create_server

        return await create_server().call_tool("keel_research_run", {"plan_id": "pln_" + "a" * 64})

    saved = os.environ.get("KEEL_SERVER_PROFILE")
    os.environ["KEEL_SERVER_PROFILE"] = "listed"
    try:
        with research_served_context(True), patch("keel.client.KeelClient.post", post):
            return asyncio.run(go())
    finally:
        if saved is None:
            os.environ.pop("KEEL_SERVER_PROFILE", None)
        else:
            os.environ["KEEL_SERVER_PROFILE"] = saved


def test_a_refused_run_carries_the_call_that_works_now() -> None:
    result = _refused_run(_remedy())
    envelope = copy.deepcopy(result.structured_content or {})
    action = envelope.get("suggested_next_action") or (envelope.get("error") or {}).get(
        "suggested_next_action"
    )
    assert action is not None, _everything(result)[:600]
    assert action["tool"] == "keel_research_plan"
    assert action["args"] == {"template": "check", "subjects": [SUBJECT]}
    # the wall's own instruction stays, then what runs now, then the call
    assert action["reason"].startswith(LIMIT) and action["reason"].endswith(SAME)
    text = _text(result)
    assert WALL in text and f"{SAME} {CALL}" in text and LIMIT in text


def test_a_refused_run_with_no_study_for_the_subject_says_so_and_names_no_call() -> None:
    result = _refused_run(_remedy(form=False, words=NONE_FITS))
    said = _everything(result)
    assert f"{NONE_FITS}\n" in _text(result) and LIMIT in _text(result)
    assert "keel_research_plan(" not in _text(result)
    assert '"tool": "keel_research_plan"' not in said


def test_control_a_refused_run_with_the_old_remedy_names_no_call() -> None:
    result = _refused_run(_remedy(form=False, words=None))
    assert WALL in _text(result)
    assert "keel_research_plan(" not in _text(result)
