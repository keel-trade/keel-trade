"""L2-7 (T17, RW-58), the SDK half: a dry run asks for and relays the similar-strategy hint.

A save asked keel-api for lane A6's hint (``include=similar``, level 1), but a dry run never did, so an agent
learned that the account already holds the same shape only after saving a near copy. With level 1 on and the service
listing ``similar``, the dry run's compile carries ``include=similar`` and the dry-run answer relays ``similar`` as
the save does. Off, the compile request and the answer are today's.

SEED (reversed): ``dry_hint`` never sent -> the first arm reds (no params, no ``similar``); the off arm stays green.
"""

from __future__ import annotations

from typing import Any

import pytest
from keel.tools.outcomes import OUTCOMES, ToolContext, _bootstrap, _toolsets


ON = _toolsets.Level1State(on=True, capabilities=frozenset({"similar"}))
OFF = _toolsets.LEVEL1_OFF
HINT = {"strategies": [{"ref": "str_x@2", "match": "same_shape"}], "looked_at": 3, "complete": True}
SOURCE = 'Universe(mode="manual", symbols=["BTC"])\n\nPipeline([ROC(period=8)], name="s")\n'


@pytest.fixture(autouse=True)
def _outcomes():
    _bootstrap()
    from keel.tools.outcomes import strategy_compose  # noqa: F401


class _Client:
    def get(self, path: str, **params: Any) -> Any:
        return {}

    def post(self, path: str, json: dict | None = None, **params: Any) -> Any:
        return {}


@pytest.fixture
def compiles(monkeypatch):
    """Each compile's keyword arguments, recorded; the answer carries the hint when it was asked."""
    import keel.tools.outcomes.strategy_compose as mod

    calls: list[dict] = []

    def strategy_compile(**kw):
        calls.append(kw)
        asked = (kw.get("params") or {}).get("include") == "similar"
        return {"compiled": True, **({"similar": dict(HINT)} if asked else {})}

    monkeypatch.setattr(
        mod,
        "_try_local_validate",
        lambda src, **_kw: {"ok": True, "warnings": [], "errors": [], "lock": None},
    )
    monkeypatch.setattr("keel.tools.remote.strategy_compile", strategy_compile, raising=False)
    return calls


def _dry_run(state) -> dict:
    with _toolsets.level1_context(state):
        return (
            OUTCOMES["keel_strategy_compose"]
            .handler({"source": SOURCE, "dry_run": True}, ToolContext(api_client=_Client()))
            .to_envelope()
        )


def _find(env: Any, key: str) -> Any:
    if isinstance(env, dict):
        if key in env:
            return env[key]
        for value in env.values():
            found = _find(value, key)
            if found is not None:
                return found
    return None


def test_on_the_dry_run_asks_for_and_relays_the_hint(compiles):
    env = _dry_run(ON)
    assert compiles[-1]["params"] == {"include": "similar"}
    assert _find(env, "similar") == HINT


def test_off_the_dry_run_is_todays(compiles):
    env = _dry_run(OFF)
    assert "params" not in compiles[-1]
    assert _find(env, "similar") is None


def test_on_without_the_service_listing_similar_asks_nothing(compiles):
    """The control: level 1 on, but a service that does not list ``similar`` is sent today's request."""
    env = _dry_run(_toolsets.Level1State(on=True, capabilities=frozenset()))
    assert "params" not in compiles[-1]
    assert _find(env, "similar") is None
