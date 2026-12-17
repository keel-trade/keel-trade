"""A markets refusal's `example` is the input that would work, never the one refused (open list L1-09, BATCH-10:12).

The level 2 re-run (BATCH-10) read keel_find's markets refusal: `example: {"lookback": "30d"}` beside "keel_find
without `lookback`": the envelope's `example` ("the request that WOULD work", `KeelError.envelope_fields`) held the
refused input, on every markets refusal. Now each carries the input its suggestion names.

SEED (reversed by reversing the edit): `_refuse` passes `input=None` → every arm red; the message control stays green.
"""

from __future__ import annotations

import pytest
from keel.errors import KeelError
from keel.tools.outcomes.markets import read_markets


def _refusal(args: dict) -> dict:
    with pytest.raises(KeelError) as info:
        read_markets(object(), args, tool="keel_find")
    return info.value.to_envelope()


def test_an_input_the_form_does_not_take_is_dropped_from_the_example():
    env = _refusal({"pick": {"mode": "top_volume", "top_n": 5}, "lookback": "30d"})
    assert "does not take `lookback`" in env["message"]
    assert env["example"] == {"pick": {"mode": "top_volume", "top_n": 5}}


@pytest.mark.parametrize(
    ("args", "example"),
    [
        ({"lookback": "365d"}, {"lookback": "7d"}),
        ({"limit": 999}, {"limit": 50}),
        ({"as_of": "yesterday"}, {"as_of": "2025-06-01"}),
        ({"pick": {"mode": "top_volume", "bogus": 1}}, {"pick": {"mode": "top_volume"}}),
        ({"pick": {"top_n": 3}}, {"pick": {"mode": "top_volume", "top_n": 20}}),
    ],
)
def test_each_refusal_carries_the_input_its_suggestion_names(args, example):
    env = _refusal(args)
    assert env["example"] != args
    assert env["example"] == example


def test_CONTROL_the_message_still_names_the_refused_value():
    assert "'365d'" in _refusal({"lookback": "365d"})["message"]
