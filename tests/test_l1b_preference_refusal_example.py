"""Lane L1B, L1-44's tool part (W01, J12; Q-10238): a refused preference value's example is the refusal's ``example``.

keel-api refuses a preference value its check does not take and serves one whole ``prefers`` the write takes
(``example``, L2-19; ``{"name": "costs", "value": {"fees": 0.00045, "slippage": 0.00045}}``). The SDK's refusal kept
it inside ``detail`` beside an empty top-level ``example``, the field an agent reads for the call that works; Sonnet
then kept an "always" rule for "this session only". The example is now the refusal's own, in ``keel_record``'s input
form.

Seed: ``_with_served_example`` returning the error at once -> the preference arm red; the other-refusal control stays
green.
"""

from __future__ import annotations

import json

import pytest

from keel.errors import KeelError, translate_http_error
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._base import ToolContext

_bootstrap()
ON = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES)

EXAMPLE = {"name": "costs", "value": {"fees": 0.00045, "slippage": 0.00045}}


class _Client:
    def __init__(self, body: dict):
        self.body = body

    def post(self, path, json=None, headers=None, **params):
        raise translate_http_error(422, self.body)


def _refused(args: dict, served: dict) -> KeelError:
    client = _Client(json.dumps(served))
    with _toolsets.level1_context(ON), pytest.raises(KeelError) as caught:
        OUTCOMES["keel_record"].handler(args, ToolContext(api_client=client))
    return caught.value


def test_a_refused_preference_carries_the_served_example_as_its_own():
    served = {
        "detail": "costs takes fees and slippage, each a fraction.",
        "code": "RECORD_PREFERENCE_VALUE",
        "allowed": {"fees": "a fraction", "slippage": "a fraction"},
        "example": EXAMPLE,
    }
    err = _refused({"kind": "preference", "prefers": {"name": "costs", "value": 9}}, served)
    envelope = err.envelope_fields()
    assert envelope["example"] == {"kind": "preference", "prefers": EXAMPLE}, envelope


def test_control_another_refusal_keeps_its_own_example():
    served = {"detail": "That record cannot be read.", "code": "RECORD_NOT_FOUND"}
    err = _refused({"kind": "finding", "about": "btr_x", "fact": "Sharpe 1.2"}, served)
    assert err.envelope_fields()["example"] == {}
