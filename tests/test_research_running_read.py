"""A chart or output read while its step is running is progress, not a refusal (Q-8754 part 2; research spec 14
SC-12, §3.8, item 15).

keel-api's data route answers 409 ``RESEARCH_NOT_RUN_YET`` for an output that has no evidence yet, whether its step
is running, failed, was never run or is a Draft's. The SDK's chart read reads the study first, and that read serves
each step's ``run_state``. When the target step is ``running`` the answer is that study read with ``done: false``
and the next read; every other 409 is the refusal it was.

SEEDS (each reversed by reversing the edit, 2026-12-03):
  * ``still_running`` returning None (the tree before) -> the two running arms red (the 409 is raised); the seven
    controls stay green.
  * ``still_running`` without its ``state != "running"`` test -> the not-running controls red (a refusal becomes a
    study read); the running arms and the other-code control stay green.
"""

from __future__ import annotations

import copy
import json

import pytest
from keel.errors import KeelError, translate_http_error
from keel.tools.outcomes import OUTCOMES

from tests.test_research_tools import FakeClient, _ctx, _study


NOT_RUN = {"detail": {"code": "RESEARCH_NOT_RUN_YET", "message": "This output has not run yet."}}


def _reading(state: str, *, code_body: dict = NOT_RUN):
    """A study whose ``map`` step is in ``state`` and whose view 1 reads it; the data route answers 409."""
    study = copy.deepcopy(_study("running"))
    study["steps"] = [
        {"id": "base", "label": "The backtest", "run_state": {"state": "ran"}},
        {"id": "map", "label": "Every setting",
         "run_state": {"state": state, "done_children": 9, "total_children": 17}},
    ]  # fmt: skip
    study["views"] = [
        {"index": 0, "title": "Growth of 1", "of": "base"},
        {"index": 1, "title": "Fast × slow", "of": "map.grid"},
    ]

    def data(payload):
        raise translate_http_error(409, json.dumps(code_body))

    return FakeClient({("get", "/v1/research/studies/stu_a/versions/"): data,
                       ("get", "/v1/research/studies/stu_a"): study})  # fmt: skip


@pytest.mark.parametrize("args", [{"view": 1}, {"output": "map.grid"}])
def test_a_read_of_a_running_step_answers_the_study_with_done_false(args: dict) -> None:
    client = _reading("running")
    result = OUTCOMES["keel_research_get"].handler({"study_id": "stu_a", **args}, _ctx(client))
    assert [c[1] for c in client.calls][-1].endswith(
        "/data"
    )  # non-vacuity: the data route was asked and refused
    extra = result.extra
    assert extra["done"] is False and extra["view"]["mode"] == "study"
    assert extra["next"] == 'keel_research_get(study_id="stu_a") reads it as it fills in.'
    assert extra["study"]["study_id"] == "stu_a" and "code" not in extra


@pytest.mark.parametrize("state", ["failed_platform", "failed_content", "not_run", "locked", "ran"])
def test_control_a_step_that_is_not_running_keeps_its_refusal(state: str) -> None:
    client = _reading(state)
    with pytest.raises(KeelError) as raised:
        OUTCOMES["keel_research_get"].handler({"study_id": "stu_a", "view": 1}, _ctx(client))
    env = raised.value.to_envelope()
    assert (
        env["code"] == "RESEARCH_NOT_RUN_YET" and env["message"] == "This output has not run yet."
    )
    assert env["suggested_next_action"]["tool"] == "keel_research_get"


def test_control_a_read_of_another_step_keeps_its_refusal() -> None:
    """The view's own step decides: view 0 reads ``base``, which ran, while ``map`` is the one running."""
    client = _reading("running")
    with pytest.raises(KeelError) as raised:
        OUTCOMES["keel_research_get"].handler({"study_id": "stu_a", "view": 0}, _ctx(client))
    assert raised.value.to_envelope()["code"] == "RESEARCH_NOT_RUN_YET"


def test_control_another_409_is_what_it_was() -> None:
    other = {"detail": {"code": "RESEARCH_REVISION_CONFLICT", "message": "The study was edited."}}
    client = _reading("running", code_body=other)
    with pytest.raises(KeelError) as raised:
        OUTCOMES["keel_research_get"].handler({"study_id": "stu_a", "view": 1}, _ctx(client))
    assert raised.value.to_envelope()["code"] == "RESEARCH_REVISION_CONFLICT"
