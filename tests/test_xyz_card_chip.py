"""S06-AC8: the card chip's class words follow the caller's claims text (hip3-markets S06 §5.5.2; ER-9, S00 §3.8).

The orchestrator's ruling (ER-9): the chip changes like the market noun, on the org's phase. A caller in the
``live`` text (xyz active for its org, bound per request; the bundled document naming a dex) reads "Top 30 by volume ·
Crypto", "Top 10 by volume · Stocks", "Top 30 by volume · Crypto + Stocks", "Manual basket · 5 markets" and compare's
diff cell in the display names; every other caller, and every unbound surface, reads HEAD's chip ("· HL perps",
"Manual basket · 5 assets"), so the eleven card fixtures and their tests are unchanged. ``card-strategy.js`` keeps
its fallback, so the card resources' sha256 in the listed fixture are unchanged (``test_listed_outputs_head``).

SEEDS (each reverted by reversing the edit, 2026-11-26): ``_live_chip`` answering ``True`` reds 12 arms (the nine
off chips, the no-dex document arm, the compare cell, the strategy_get envelope; 19 green); dropping the classes
from the live ``top_volume`` branch (``asset_class_label(universe.get("asset_classes"))`` →
``asset_class_label(None)``) reds the three class arms only (stocks, mixed, invalid; 28 green).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from keel.data import claims as sdk_claims
from keel.tools.outcomes._strategy_view import asset_class_label, universe_block
from keel.tools.outcomes._toolsets import xyz_active_context
from keel.tools.outcomes.backtest_compare import _declaration_part, _run_diff


SDK_ROOT = Path(__file__).resolve().parents[1]
VECTORS = SDK_ROOT.parents[2] / "libs" / "db" / "market_claims_vectors.json"

pytestmark = pytest.mark.skipif(
    not VECTORS.is_file(), reason="monorepo lane: the claims vectors live in libs/db"
)

UNIVERSES = {
    "top30": {"mode": "top_volume", "top_n": 30, "market": "perp"},
    "top10_stocks": {"mode": "top_volume", "top_n": 10, "market": "perp", "asset_classes": ["stocks"]},
    "top30_mixed": {
        "mode": "top_volume",
        "top_n": 30,
        "market": "perp",
        "asset_classes": ["stocks", "crypto"],
    },
    "top30_crypto": {"mode": "top_volume", "top_n": 30, "market": "perp", "asset_classes": ["crypto"]},
    "manual5": {"mode": "manual", "market": "perp", "symbols": ["BTC", "ETH", "SOL", "xyz:NVDA", "HYPE"]},
    "manual1": {"mode": "manual", "market": "perp", "symbols": ["HYPE"]},
    "manual0": {"mode": "manual", "market": "perp", "symbols": []},
    "category": {"mode": "category", "market": "perp", "categories": ["defi"]},
    "spot": {"mode": "top_volume", "top_n": 5, "market": "spot"},
    "invalid": {"mode": "top_volume", "top_n": 5, "market": "perp", "asset_classes": ["bonds"]},
}

HEAD_LABELS = {
    "top30": "Top 30 by volume · HL perps",
    "top10_stocks": "Top 10 by volume · HL perps",
    "top30_mixed": "Top 30 by volume · HL perps",
    "top30_crypto": "Top 30 by volume · HL perps",
    "manual5": "Manual basket · 5 assets · HL perps",
    "manual1": "Manual basket · 1 asset · HL perps",
    "manual0": "Manual basket · HL perps",
    "category": "Categories: defi · HL perps",
    "spot": "Top 5 by volume · spot",
    "invalid": "Top 5 by volume · HL perps",
}

LIVE_LABELS = {
    "top30": "Top 30 by volume · Crypto",
    "top10_stocks": "Top 10 by volume · Stocks",
    "top30_mixed": "Top 30 by volume · Crypto + Stocks",
    "top30_crypto": "Top 30 by volume · Crypto",
    "manual5": "Manual basket · 5 markets",
    "manual1": "Manual basket · 1 market",
    "manual0": "Manual basket",
    "category": "Categories: defi · Crypto",
    "spot": "Top 5 by volume · spot",
    "invalid": "Top 5 by volume · Invalid classes",
}


@pytest.fixture
def live_doc(monkeypatch):
    doc = json.loads(VECTORS.read_text(encoding="utf-8"))["sets"][0]["doc"]
    assert doc["supported_builder_dexes"]
    monkeypatch.setattr(sdk_claims, "load_doc", lambda: doc)
    return doc


@pytest.mark.parametrize("name", sorted(UNIVERSES))
def test_off_the_chip_is_heads(live_doc, name) -> None:
    assert universe_block(UNIVERSES[name])["label"] == HEAD_LABELS[name]
    with xyz_active_context(False):
        assert universe_block(UNIVERSES[name])["label"] == HEAD_LABELS[name]


@pytest.mark.parametrize("name", sorted(UNIVERSES))
def test_live_the_chip_says_the_classes(live_doc, name) -> None:
    head = universe_block(UNIVERSES[name])
    with xyz_active_context(True):
        live = universe_block(UNIVERSES[name])
    assert live["label"] == LIVE_LABELS[name]
    # Only the words move: the count and the list are HEAD's.
    assert {k: v for k, v in live.items() if k != "label"} == {
        k: v for k, v in head.items() if k != "label"
    }


def test_an_active_org_reads_heads_chip_from_a_document_naming_no_dex(monkeypatch) -> None:
    """The bundled document of this tree names no dex: phase_for reads crypto_only from it (the chat's read)."""
    bundled = json.loads((SDK_ROOT / "keel" / "data" / "market_claims.json").read_text())
    monkeypatch.setattr(sdk_claims, "load_doc", lambda: bundled)
    with xyz_active_context(True):
        label = universe_block(UNIVERSES["top30"])["label"]
    expected = LIVE_LABELS if bundled["supported_builder_dexes"] else HEAD_LABELS
    assert label == expected["top30"]


@pytest.mark.parametrize(
    ("value", "words"),
    [
        (None, "Crypto"),
        (["crypto"], "Crypto"),
        (["stocks"], "Stocks"),
        (["stocks", "crypto"], "Crypto + Stocks"),
        (["fx", "preipo", "indices", "commodities"], "Indices + Commodities + FX + Pre-IPO"),
        ([], "Invalid classes"),
        (["bonds"], "Invalid classes"),
        ("stocks", "Invalid classes"),
    ],
)
def test_asset_class_label(value, words) -> None:
    assert asset_class_label(value) == words


def test_compare_words_a_class_change_in_display_names_only_live(live_doc) -> None:
    spec_diff = {"declarations": {"universe": {"asset_classes": {"a": None, "b": ["stocks", "crypto"]}}}}
    removed = {"declarations": {"universe": {"asset_classes": {"a": ["stocks"], "b": None}}}}
    off = _declaration_part("universe", "asset_classes", ["stocks"])
    assert off == "asset_classes ['stocks']"  # HEAD's cell: the key and the raw value
    assert _run_diff(spec_diff, same_window=True) == "asset_classes ['stocks', 'crypto']"
    with xyz_active_context(True):
        assert _declaration_part("universe", "asset_classes", ["stocks"]) == "Stocks"
        assert _run_diff(spec_diff, same_window=True) == "Crypto + Stocks"
        assert _run_diff(removed, same_window=True) == "Crypto"
        # Every other key keeps its words.
        assert _declaration_part("universe", "top_n", 10, universe_mode="top_volume") == (
            "Top 10 by volume"
        )


def test_the_strategy_envelope_carries_the_callers_chip(live_doc) -> None:
    """Through keel_strategy_get, the card and its markdown twin: HEAD's chip off, the class words live."""
    from keel.tools.outcomes import OUTCOMES, _bootstrap
    from keel.tools.outcomes._base import ToolContext

    from tests.test_outcomes_strategy import _ADX_GRAPH, _FakeClient

    _bootstrap()

    def _view() -> dict:
        fake = _FakeClient(
            get_payloads={
                "/v1/strategies/str_abc": {
                    "strategy_id": "str_abc",
                    "name": "adx_trend_crypto",
                    "status": "DRAFT",
                    "current_sequence": 1,
                    "graph": _ADX_GRAPH,
                }
            }
        )
        ctx = ToolContext(api_client=fake, is_tty=False)
        return OUTCOMES["keel_strategy_get"].handler({"strategy_id": "str_abc"}, ctx).to_envelope()["view"]

    off = _view()
    with xyz_active_context(True):
        live = _view()
    assert off["header"]["universe"]["label"] == "Top 15 by volume · HL perps"
    assert live["header"]["universe"]["label"] == "Top 15 by volume · Crypto"
    assert "Top 15 by volume · HL perps" in off["markdown"]
    assert "Top 15 by volume · Crypto" in live["markdown"]
    assert "HL perps" not in live["markdown"]
