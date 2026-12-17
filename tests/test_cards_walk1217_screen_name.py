"""Q-10710 (host walk 2026-12-17, D4): a one-off screen's card and answer read "Untitled screen".

A run of unsaved source has no name anywhere (keel-api's submit takes none), so ``build_result`` filled "Untitled
screen". At level 1 ``keel_screener_run`` takes ``name`` for an unsaved source: the card's title and the answer's, not
saved, and carried into the save's ``next_call``. With none, an unsaved run reads "Unsaved screen"; a saved screen with
no name keeps "Untitled screen" (control). Level 1 off: the input is not published and a call carrying it is refused
(the reviewed hosted definitions do not move).

Seeds (2026-12-17, each reversed by reversing the edit): the envelope rename in ``screener_run._handler`` removed ->
``test_a_named_one_off_run_is_titled_by_its_name`` red (``Unsaved screen``); the fallback put back to ``"Untitled
screen"`` for every run -> ``test_an_unnamed_one_off_run_reads_unsaved`` red; the saved-screen control green under both.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from keel.errors import KeelError
from keel.tools.outcomes import OUTCOMES, ToolContext, _bootstrap
from keel.tools.outcomes import _toolsets
from keel.tools.outcomes._base import level1_inputs
from keel.tools.outcomes._toolsets import LEVEL1_CAPABILITIES, Level1State


_bootstrap()
RID = "res_" + "c" * 26
SID = "str_" + "c" * 26
FIXTURE = Path(__file__).parent / "fixtures/cards/screener_fallback.json"


class _Done:
    def __init__(self, saved: bool):
        self.saved = saved
        self.bodies: list[dict] = []

    def post(self, path, json=None, **_):
        self.bodies.append(dict(json or {}))
        return {"run_id": RID, "status": "COMPLETED"}

    def get(self, path, **_):
        if path == "/v1/screener-meter":
            return {"meter": None}
        if path.endswith("/rows"):
            return None
        env = json.loads(FIXTURE.read_text())
        env["screener"] = (
            {"strategy_id": SID, "name": None, "version": 1}
            if self.saved
            else {"strategy_id": None, "name": None, "version": None}
        )
        return env


@pytest.fixture(autouse=True)
def _local(monkeypatch):
    monkeypatch.delenv("KEEL_SERVER_PROFILE", raising=False)
    monkeypatch.delenv("KEEL_EXECUTION_MODE", raising=False)


def _run(args, *, on=True, saved=False):
    client = _Done(saved)
    state = Level1State(on=True, capabilities=LEVEL1_CAPABILITIES) if on else Level1State(on=False)
    with _toolsets.level1_context(state):
        out = OUTCOMES["keel_screener_run"].handler(args, ToolContext(api_client=client))
    return out.to_envelope(), client


SOURCE = 'Globals(target_timeframe="1d")\nUniverse(...)\n'


def test_a_named_one_off_run_is_titled_by_its_name():
    env, client = _run({"source": SOURCE, "name": "Weekly movers", "present": "view"})
    assert env["view"]["name"] == "Weekly movers", env["view"]["name"]
    assert env["view"]["markdown"].startswith("**Weekly movers** · screen"), env["view"]["markdown"][:80]
    assert env["screener"]["name"] == "Weekly movers"
    # nothing saves it: keel-api's submit body carries no name
    assert client.bodies and all("name" not in body for body in client.bodies), client.bodies
    # the save the answer names keeps the title
    assert env["next_call"]["tool"] == "keel_strategy_compose", env.get("next_call")
    assert env["next_call"]["args"]["name"] == "Weekly movers"


def test_an_unnamed_one_off_run_reads_unsaved():
    env, _ = _run({"source": SOURCE, "present": "view"})
    assert env["view"]["name"] == "Unsaved screen", env["view"]["name"]
    assert "Untitled" not in env["view"]["markdown"]
    assert "name" in env["next_call"].get("fill", []), env["next_call"]


def test_control_a_saved_screen_with_no_name_keeps_untitled():
    env, _ = _run({"strategy_id": SID, "present": "view"}, saved=True)
    assert env["view"]["name"] == "Untitled screen"


def test_a_name_with_a_saved_screen_is_refused():
    with pytest.raises(KeelError) as err:
        _run({"strategy_id": SID, "name": "Other"}, saved=True)
    assert "unsaved source" in str(err.value)


def test_the_input_is_level1_screens_only_and_refused_while_off():
    assert level1_inputs(OUTCOMES["keel_screener_run"].input_schema).get("name") == "screens"
    with pytest.raises(KeelError):
        _run({"source": SOURCE, "name": "Weekly movers"}, on=False)
    # control: the same call without the input runs with level 1 off
    env, _ = _run({"source": SOURCE}, on=False)
    assert env["view"]["name"] == "Unsaved screen"
