"""Fix round 2 (items 7 and 21): a screen run's answer names its next call with level 1 on.

Q-9726 (item 7): a run still queued or running when the call's wait ends carries ``next_call`` = the view read of
that run, with ``after_s`` (J06, W07 Sonnet: a queued run read too early, waits guessed). Level 1 off: no key."""

from __future__ import annotations

import pytest

from keel.tools.outcomes import OUTCOMES, ToolContext, _bootstrap
from keel.tools.outcomes import _toolsets
from keel.tools.outcomes._toolsets import LEVEL1_CAPABILITIES, Level1State


_bootstrap()
RID = "res_" + "b" * 26
SID = "str_" + "b" * 26


class _Queued:
    def __init__(self):
        self.calls: list[tuple[str, str]] = []

    def post(self, path, json=None, **_):
        self.calls.append(("post", path))
        return {"run_id": RID, "status": "QUEUED"}

    def get(self, path, **_):
        self.calls.append(("get", path))
        if path == "/v1/screener-meter":
            return {"meter": None}
        return {"run_id": RID, "status": "QUEUED"}


@pytest.fixture(autouse=True)
def _local(monkeypatch):
    monkeypatch.delenv("KEEL_SERVER_PROFILE", raising=False)
    monkeypatch.delenv("KEEL_EXECUTION_MODE", raising=False)


def _run(args, on=True):
    client = _Queued()
    state = Level1State(on=True, capabilities=LEVEL1_CAPABILITIES) if on else Level1State(on=False)
    with _toolsets.level1_context(state):
        result = OUTCOMES["keel_screener_run"].handler(args, ToolContext(api_client=client))
    assert ("post", f"/v1/screeners/{SID}/runs") in client.calls or ("post", "/v1/result-runs") in client.calls
    return result


def test_a_queued_run_names_when_and_what_to_read():
    """SEED (reversed by reversing the edit): the in-flight branch removed -> no next_call, red."""
    out = _run({"strategy_id": SID, "wait": False}).extra
    assert out["run"]["status"] == "QUEUED"  # the subject: a run in flight (not vacuous)
    call = out["next_call"]
    assert call["tool"] == "keel_screener_view" and call["args"] == {"run_id": RID}
    assert call["after_s"] == 30
    assert "queued" in call["reason"]


def test_control_level1_off_carries_no_next_call():
    assert "next_call" not in _run({"strategy_id": SID, "wait": False}, on=False).extra


# ── Q-9727 (item 21): a finished run of unsaved source names the save ──


class _Done(_Queued):
    def post(self, path, json=None, **_):
        self.calls.append(("post", path))
        return {"run_id": RID, "status": "COMPLETED"}

    def get(self, path, **_):
        self.calls.append(("get", path))
        if path == "/v1/screener-meter":
            return {"meter": None}
        if path.endswith("/rows"):
            return None
        import json
        from pathlib import Path

        return json.loads((Path(__file__).parent / "fixtures/cards/screener_fallback.json").read_text())


def _done(args, on=True):
    client = _Done()
    state = Level1State(on=True, capabilities=LEVEL1_CAPABILITIES) if on else Level1State(on=False)
    with _toolsets.level1_context(state):
        return OUTCOMES["keel_screener_run"].handler(args, ToolContext(api_client=client)).extra


def test_a_finished_run_of_source_names_the_save():
    """SEED (reversed by reversing the edit): the source branch removed -> no next_call, red."""
    out = _done({"source": 'Outputs(x="x")', "wait": False})
    call = out["next_call"]
    assert call["tool"] == "keel_strategy_compose"
    assert call["fill"] == ["name", "source"] and call["args"] == {}
    assert "saved view" in call["reason"] and "version" in call["reason"]


def test_a_finished_run_of_a_file_names_the_file():
    call = _done({"source_file": __file__, "wait": False})["next_call"]
    assert call["args"] == {"source_file": __file__} and call["fill"] == ["name"]


def test_control_a_saved_screens_run_and_level1_off_name_no_save():
    assert "next_call" not in _done({"strategy_id": SID, "wait": False})
    assert "next_call" not in _done({"source": 'Outputs(x="x")', "wait": False}, on=False)
