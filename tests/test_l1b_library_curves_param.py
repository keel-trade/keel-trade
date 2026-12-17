"""Lane L1B, R12C's SDK half of L2-46 (Q-10291): a library entry read that draws no curve asks for none.

keel-api's ``GET /v1/library/{slug}`` takes ``curves`` (R12C, ``e6b265ac9f``): ``false`` serves each variant's
``equity_curve`` as null and ``curves_left_out`` as the count. ``keel_library_get`` drops the curves with level 1 on
unless ``curves`` is asked (round 3b item 33), but still received up to 18 of them (about 7.5 KB each). It now sends
``curves=false`` whenever it drops them, and its note says the service's count.

Seed: the param left off (``params = {"curves": "false"} if _curves_left_out(args) else {}`` -> ``params = {}``) reds
the request arm; the asked and level 1 off controls stay green (they send nothing new).
"""

from __future__ import annotations

import copy

from keel.tools.outcomes import _toolsets, library
from keel.tools.outcomes._base import ToolContext
from tests.test_r3b_h_next_calls import ENTRY, OFF, ON

PATH = "/v1/library/momentum-crypto"


class _Client:
    """keel-api after R12C: ``curves=false`` nulls each curve and counts them."""

    def __init__(self):
        self.calls: list[tuple[str, dict]] = []

    def get(self, path, **params):
        self.calls.append((path, params))
        entry = copy.deepcopy(ENTRY)
        if params.get("curves") == "false":
            left = sum(1 for v in entry["variants"] if v.get("equity_curve") is not None)
            for v in entry["variants"]:
                v["equity_curve"] = None
            entry["curves_left_out"] = left
        else:
            entry["curves_left_out"] = None
        return entry


def _get(args: dict, state) -> tuple[dict, _Client]:
    client = _Client()
    with _toolsets.level1_context(state):
        env = library._get_handler({"slug": "momentum-crypto", **args}, ToolContext(api_client=client)).to_envelope()
    return env, client


def test_a_read_that_drops_the_curves_asks_for_none_and_says_the_services_count():
    env, client = _get({}, ON)
    assert client.calls == [(PATH, {"curves": "false"})]
    assert all("equity_curve" not in v for v in env["variants"])
    assert env["curves"]["left_out"] == 3 and "(3 curves)" in env["curves"]["words"]


def test_control_asked_for_the_curves_the_request_is_todays():
    env, client = _get({"curves": True}, ON)
    assert client.calls == [(PATH, {})]
    assert all(v["equity_curve"] for v in env["variants"]) and "curves" not in env


def test_control_level1_off_the_request_and_answer_are_todays():
    env, client = _get({}, OFF)
    assert client.calls == [(PATH, {})]
    assert all(v["equity_curve"] for v in env["variants"]) and "curves" not in env
