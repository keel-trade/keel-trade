"""``KEEL_UNIVERSE_PICKS`` off: the compose description's live sentence and the card's total are main's.

The OFF arms of the SDK surfaces (the lib-side arms are ``libs/pipeline_engine/universe_picks_switch_off_test.py``).
Seeded (reverted by reversing the edit): making ``live_description`` ignore the switch reds
``test_off_the_live_sentence_is_mains``; the ON arm (the control) stays green.

Main's sentence is the committed snapshot ``libs/pipeline_engine/universe_picks_main_text.json``, taken once from a
FIXED commit (8f5a844f3e), never a live ``origin/main``: once the batch lands, main holds the batch's own text (review
B3), and the SDK lane checks out one commit deep.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from keel.tools.outcomes import strategy_compose as sc
from pipeline_engine import universe_picks_switch as sw


ROOT = Path(__file__).resolve().parents[4]
LIVE = {"what_works": "W.", "what_works_listed": "WL.", "history": "H.", "exposure_cap": "E."}


@pytest.fixture(autouse=True)
def _reset():
    sw.reset_universe_picks_switch()
    yield
    sw.reset_universe_picks_switch()


def _main_constant(path: str, name: str) -> str:
    """Main's text for ``name`` in ``path``, from the fixed-commit snapshot."""
    doc = json.loads((ROOT / "libs/pipeline_engine/universe_picks_main_text.json").read_text())
    assert doc["commit"].startswith("8f5a844f3e")
    value = doc["constants"][path][name]
    assert isinstance(value, str) and len(value) > 40  # non-vacuity: a real sentence
    return value


def test_off_the_live_sentence_is_mains(monkeypatch):
    monkeypatch.delenv(sw.ENV_VAR, raising=False)
    sw.reset_universe_picks_switch()
    text = "Head. " + sc._HEAD_LAST_SENTENCE
    assert sc.live_description(text, LIVE) == "Head. " + sc._LIVE_LAST_SENTENCE_HEAD
    assert sc._LIVE_LAST_SENTENCE_HEAD == _main_constant(
        "packages/keel-trade/keel-sdk/keel/tools/outcomes/strategy_compose.py", "_LIVE_LAST_SENTENCE"
    )
    assert "picks" not in sc._LIVE_LAST_SENTENCE_HEAD


def test_on_the_live_sentence_teaches_picks(monkeypatch):
    monkeypatch.setenv(sw.ENV_VAR, "on")
    sw.reset_universe_picks_switch()
    text = "Head. " + sc._HEAD_LAST_SENTENCE
    assert sc.live_description(text, LIVE) == "Head. " + sc._LIVE_LAST_SENTENCE
    assert "`picks`" in sc._LIVE_LAST_SENTENCE


def test_the_switch_module_is_vendored_byte_for_byte():
    vendored = ROOT / "packages/keel-trade/keel-sdk/pipeline_engine/universe_picks_switch.py"
    source = ROOT / "libs/pipeline_engine/universe_picks_switch.py"
    assert vendored.read_bytes() == source.read_bytes()


# ── Q-9335: the dry run's did-you-mean and its picks refusal, off ────────────


def _dry_run_universe(source: str, client) -> dict:
    from keel.tools.outcomes import OUTCOMES, ToolContext, _bootstrap

    _bootstrap()
    return OUTCOMES["keel_strategy_compose"].handler(
        {"source": source, "dry_run": True}, ToolContext(api_client=client)
    ).to_envelope()


class _Client:
    def __init__(self, answers):
        self.answers = answers
        self.calls = []

    def get(self, path, **params):
        self.calls.append(("GET", path))
        return self.answers.get(path, {})

    def post(self, path, json=None, **params):
        self.calls.append(("POST", path))
        answer = self.answers.get(path, {})
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def _stub_validation(monkeypatch):
    monkeypatch.setattr(
        sc, "_try_local_validate", lambda src, **_kw: {"ok": True, "warnings": [], "errors": [], "lock": None}
    )
    monkeypatch.setattr("keel.tools.remote.strategy_compile", lambda **kw: {"compiled": True}, raising=False)


_BASKET = 'Universe(mode="manual", symbols=["BTC", "NVDA"], market="perp")\n\nPipeline([ROC(period=8)], name="s")\n'
_NOTE = "Resolved 1 of 2 symbols: BTC. Dropped NVDA — not a Hyperliquid perp symbol Keel recognizes."


@pytest.mark.parametrize("value", [None, "on"], ids=["off", "on"])
def test_off_a_bare_name_gets_no_did_you_mean_read(monkeypatch, _stub_validation, value):
    """Off (prod) the dry run is main's: no instruments read, the server's note as written. On is the control."""
    if value is None:
        monkeypatch.delenv(sw.ENV_VAR, raising=False)
    else:
        monkeypatch.setenv(sw.ENV_VAR, value)
    sw.reset_universe_picks_switch()
    client = _Client(
        {
            "/v1/universe/resolve": {
                "resolved": ["BTC"],
                "resolved_at": "2026-12-07T00:00:00+00:00",
                "resolution_note": _NOTE,
                "dropped": ["NVDA"],
            },
            "/v1/universe/instruments": [
                {"symbol": "xyz:NVDA", "status": "active", "asset_class": "stocks", "display_name": "NVDA"}
            ],
        }
    )
    u = _dry_run_universe(_BASKET, client)["universe"]
    reads = [c for c in client.calls if c == ("GET", "/v1/universe/instruments")]
    if value is None:
        assert reads == [] and "did_you_mean" not in u and u["note"] == _NOTE
    else:
        assert len(reads) == 1 and u["did_you_mean"] == {"NVDA": "xyz:NVDA"}


def test_off_a_picks_dry_run_says_the_saves_one_sentence(monkeypatch, _stub_validation):
    """Review N4: the server's off refusal reaches the agent as the refusal, never a clean unresolved preview."""
    from keel.errors import ValidationError

    monkeypatch.delenv(sw.ENV_VAR, raising=False)
    sw.reset_universe_picks_switch()
    refusal = ValidationError("Per-class picks aren't available yet.", error_code="UNIVERSE_PICKS_NOT_AVAILABLE")
    client = _Client({"/v1/universe/resolve": refusal})
    source = 'Universe(mode="top_volume", asset_classes=["stocks"], all=True)\n\nPipeline([ROC(period=8)], name="s")\n'
    with pytest.raises(ValidationError) as raised:  # the tool's error, as the save's refusal is
        _dry_run_universe(source, client)
    assert str(raised.value) == "Per-class picks aren't available yet."
    assert raised.value.error_code == "UNIVERSE_PICKS_NOT_AVAILABLE"
    assert ("POST", "/v1/universe/resolve") in client.calls  # non-vacuity: the refusal came from the server
