"""Q-9733 (item 22): J08 Sonnet's eight-name ``keel_components_get_many`` served 51,133 characters, under the old
60,000 budget and past the host's cut (Claude Code moved it out of view at 49.9 KB); the agent then guessed
``RollingMean``'s parameter twice. The batch's whole served answer now stays well under that cut; what does not fit
is named (``left_out`` / ``next_call`` with level 1 on), never cut."""

from __future__ import annotations

import json

from keel.tools.outcomes import OUTCOMES, ToolContext, _bootstrap, _toolsets


_bootstrap()
J08 = [
    "FundingDataLoader",
    "TopNAssetSelector",
    "EqualWeightSizer",
    "ForecastCombiner",
    "WeightCadence",
    "ROC",
    "RollingZScoreTransform",
    "PriceDataLoader",
]
#: The served size the host cut at (J08 Sonnet's answer was moved out of view at 49.9 KB).
HOST_CUT = 49_900


def _served(state) -> tuple[int, dict]:
    with _toolsets.level1_context(state):
        env = OUTCOMES["keel_components_get_many"].handler({"names": J08}, ToolContext()).to_envelope()
    # As the local server serves it: the envelope as JSON text, carried as a JSON string (escaped once more).
    return len(json.dumps({"result": json.dumps(env, default=str)})), env


def test_the_j08_batch_is_served_under_the_host_cut():
    """SEED (reversed by reversing the edit): ``TEXT_BUDGET`` back to 60_000 -> red (nothing left out, over the cut)."""
    size, env = _served(_toolsets.Level1State(on=True, capabilities=frozenset()))
    assert env["found"] >= 1 and env["missing"] == 0  # the names are real (not vacuous)
    assert size < HOST_CUT * 0.8, size
    assert env["found"] + env["omitted"] == len(J08)
    if env["omitted"]:
        assert env["next_call"]["args"] == {"names": env["left_out"]}


def test_control_three_small_contracts_are_whole():
    with _toolsets.level1_context(_toolsets.LEVEL1_OFF):
        env = OUTCOMES["keel_components_get_many"].handler(
            {"names": ["ROC", "PriceDataLoader", "WeightCadence"]}, ToolContext()
        ).to_envelope()
    assert env["found"] == 3 and env["omitted"] == 0
