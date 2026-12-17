"""A compare of one version's variations points to the settings map, the study of one version's settings (open list
L3-20, F48; routed from R11-ENGINE).

3C-24's `study_compare` points a compare of two to eight versions to Keel's compare study. A set of one version's
runs with its settings varied (`set` runs) got nothing: the compare study needs two versions. The study that measures
one version's settings is the settings map; the answer now says so, with the plan call, or that this plan does not
include it (no other plan named, Q-9811). A fact, never a next call (QD-91).

Seed (reversed by reversing the edit): `one_version_varied` forced False → the two map arms red; the two-version
control stays green.
"""

from __future__ import annotations

from keel.tools.outcomes import _toolsets
from keel.tools.outcomes.backtest_compare import attach_study_compare


SID = "str_0000000000000000000000one0"
ON = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES)


def _comparable(varied: bool) -> dict:
    variation = {
        "other": {"ref": f"{SID}@3{{step[2].period=30}}", "description": "Lookback 14 → 30"}
    }
    return {
        "verdicts": [
            {"baseline": "btr_a", "other": "btr_b", **({"variation": variation} if varied else {})}
        ]
    }


class Client:
    def __init__(self, included):
        self.included = included

    def get(self, path, **params):
        return {
            "plan_status": {
                "research": {
                    "templates_included": self.included,
                    "templates_more": [{"template": "map", "more_plans": ["Quant", "Pro"]}],
                }
            }
        }


def _attach(details, comparable, included):
    extra = {"comparable": comparable}
    with _toolsets.level1_context(ON), _toolsets.research_served_context(True):
        attach_study_compare(extra, Client(included), details)
    return extra


ONE_VERSION = [
    {"strategy_id": SID, "sequence_number": 3},
    {"strategy_id": SID, "sequence_number": 3},
]


def test_one_versions_variations_point_to_the_map():
    extra = _attach(ONE_VERSION, _comparable(True), ["check", "map"])
    line = extra["study_compare"]["line"]
    assert line.startswith("These runs are one version with its settings varied")
    assert 'template="map"' in line and f"{SID}@3" in line
    assert "next_call" not in extra


def test_a_plan_without_the_map_says_so_and_names_no_other_plan():
    # A compare answer is no limit the person reached, so it names no other plan (Q-9811, mcp-conversion D-15): the
    # fact alone, though /v1/me lists the plans that include the map (merged at INT9, r9's rule over r10's F48 line).
    extra = _attach(ONE_VERSION, _comparable(True), ["check"])
    block = extra["study_compare"]
    assert block["included"] is False and block["line"].endswith("this plan does not include it.")
    assert "Quant" not in block["line"] and "Pro" not in block["line"] and "more_plans" not in block


def test_CONTROL_one_version_run_twice_unvaried_says_nothing_and_two_versions_name_the_compare():
    assert "study_compare" not in _attach(ONE_VERSION, _comparable(False), ["map"])
    two = [{"strategy_id": SID, "sequence_number": 2}, {"strategy_id": SID, "sequence_number": 3}]
    extra = _attach(two, _comparable(False), ["compare"])
    assert 'template="compare"' in extra["study_compare"]["line"]
