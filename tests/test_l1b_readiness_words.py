"""Lane L1B, L1-54's SDK half (F46; Q-10233): ``readiness_line`` names each before-live item in keel-api's words.

``readiness_line`` (3C-28) named the items not done by their keys (``controls_set, account_connected``) because only
keel-api holds what each counts. L2-05 (``7bc9e32785``) serves ``evidence.before_live``: each item's state, name and
what ticks it. With it the line names each item and says each one not done in the service's words; without it (an
older answer, the evidence capability off) the keys as before.

Seed: the readiness tool passing no ``before_live`` (``before_live=(evidence.get("evidence") or {}).get(
"before_live")`` -> ``before_live=None``) reds the worded arm; the unworded control stays green.
"""

from __future__ import annotations

import copy

from keel.tools.outcomes import _toolsets, ownership_status
from keel.tools.outcomes._base import ToolContext
from tests.test_r3c_c_answers import PROJECTION, SET_STRATEGY, Client, _tolerant

ON = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES)

WORDS = {
    "reviewed_risk_flags": ("Risk flags reviewed", "redo"),
    "survives_costs": ("Survives costs", "not_done"),
    "holds_across_period": ("Holds across periods", "not_done"),
    "controls_set": ("Controls set", "not_done"),
    "account_connected": ("Account connected", "done"),
}


def _words(key: str) -> dict:
    name, state = WORDS[key]
    line = {
        "done": f"{name}: done.",
        "redo": f"{name}: done on an earlier version, not on this one.",
    }.get(state, f"{name}: not done.")
    return {"key": key, "state": state, "name": name, "words": f"{line} Ticked when the {key} item is."}


def _projection(with_evidence: bool) -> dict:
    projection = copy.deepcopy(PROJECTION)
    items = projection["journey_projection"]["before_live"]["items"]
    for item in items:
        item["done"] = WORDS[item["key"]][1] == "done"
    projection["journey_projection"]["before_live"]["progress"] = "1 of 5"
    if with_evidence:
        projection["included"] = ["evidence"]
        projection["evidence"] = {
            "books": [],
            "before_live": {
                "progress": "1 of 5",
                "items": [_words(i["key"]) for i in items],
                "reads": "The before-live items read the strategy's experiments and review records.",
            },
        }
    return projection


def _readiness(projection: dict) -> dict:
    client = _tolerant(Client({"GET /v1/strategy-work": projection}))
    with _toolsets.level1_context(ON):
        return ownership_status.OWNERSHIP_STATUS.handler(
            {"strategy_id": SET_STRATEGY}, ToolContext(api_client=client)
        ).to_envelope()


def test_the_line_names_each_item_and_says_each_one_not_done_in_keel_apis_words():
    line = _readiness(_projection(True))["readiness_line"]
    assert line.startswith("1 of 5 before-live items are done."), line
    assert "the other 1 not done are Controls set." in line, line
    assert "controls_set," not in line and "account_connected" not in line.split("Ticked")[0], line
    assert "Risk flags reviewed: done on an earlier version, not on this one." in line, line
    assert "Survives costs: not done. Ticked when" in line, line
    assert "Account connected: done." not in line, line


def test_control_without_the_words_the_keys_as_before():
    env = _readiness(_projection(False))
    assert "the other 1 not done are controls_set." in env["readiness_line"], env["readiness_line"]
