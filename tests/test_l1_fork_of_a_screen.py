"""A screen forked by its strategy id is offered its run, never the paper start (open list L1-47, R3b-int:266).

A copy of a shared screen (its share id) already answered with the screen's own next step (`screen_copy_next`). A
screen forked by its strategy id goes through `POST /v1/strategies/{id}/fork`, whose answer carries no kind, so the
fork answered with RW-52's paper start of the copy and the paper slots: a screen cannot be started on paper. The
fork reads the copy back for its view, whose structure says it is a screen; the next step now follows that.

Seed (reversed by reversing the edit): the screen check written `if False and …` → the screen arm reds (it carries
the paper start); the strategy control stays green.
"""

from __future__ import annotations

import copy
import json
import pathlib

import pytest
from keel.tools.outcomes import _bootstrap, _toolsets
from keel.tools.outcomes._base import ToolContext


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES)
NEW = "str_0000000000000000000000new0"


@pytest.fixture(autouse=True)
def local(monkeypatch, paper_sdk_released):
    import keel.surface as surface

    monkeypatch.setattr(surface, "_SURFACE", "local-mcp")
    monkeypatch.delenv("KEEL_TOOLSETS", raising=False)
    monkeypatch.delenv("KEEL_SERVER_PROFILE", raising=False)


class Client:
    def __init__(self, graph: dict):
        self.graph = graph
        self.calls: list[tuple[str, str]] = []

    def post(self, path, json=None, **params):
        self.calls.append(("POST", path))
        return {"strategy_id": NEW, "name": "Copy", "source_org_id": "org_a", "org_id": "org_a"}

    def patch(self, path, json=None, **params):
        return {}

    def get(self, path, **params):
        self.calls.append(("GET", path))
        if path == f"/v1/strategies/{NEW}":
            return {
                "id": NEW,
                "strategy_id": NEW,
                "name": "Copy",
                "current_sequence": 1,
                "graph": copy.deepcopy(self.graph),
            }
        if path == "/v1/me":
            return {
                "entitlements": [
                    {"key": "paper_strategies_max", "limit": 2, "used": 0, "remaining": 2}
                ],
                "level1": {"enabled": True},
            }
        return {}


#: A recorded strategy's graph (the shape keel-api serves under `include=graph`); a screen's declares `outputs`.
_RECORDED = json.loads(
    (
        pathlib.Path(__file__).resolve().parent
        / "fixtures"
        / "channels"
        / "strategy_get.envelope.json"
    ).read_text()
)
STRATEGY_GRAPH = _RECORDED["metadata"]["graph"]
SCREEN_GRAPH = {**STRATEGY_GRAPH, "outputs": ["funding_now"]}


def _fork(graph: dict) -> dict:
    from keel.tools.outcomes import get

    with _toolsets.level1_context(ON):
        return (
            get("keel_strategy_fork")
            .handler(
                {"source": "str_0000000000000000000000src0"},
                ToolContext(api_client=Client(graph), app_url="https://app.usekeel.io"),
            )
            .to_envelope()
        )


def test_a_forked_screen_is_offered_its_run():
    env = _fork(SCREEN_GRAPH)
    assert "next_call" not in env and "paper_slots" not in env
    assert env["next"].startswith("This copy is your own screen.")


def test_CONTROL_a_forked_strategy_keeps_the_paper_start():
    env = _fork(STRATEGY_GRAPH)
    assert env.get("next_call", {}).get("tool") in ("keel_paper_deploy", "keel_backtest_run")
    assert "This copy is your own screen" not in str(env.get("next"))
