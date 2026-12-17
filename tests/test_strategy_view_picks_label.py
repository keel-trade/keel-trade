"""The card's universe chip for a universe that uses the picks model (design §3.3).

In the live chip the server's `label` wins when the universe dict carries one;
without it the chip renders the picks model's words itself ("All stocks", "Top
half of commodities", "Top 20 by volume · Stocks · 6+ months listed", "Top 50
crypto + Top 10 stocks", "· no leveraged ETFs"), leaving out counts it does not
have. Unbound (crypto_only) the chip is HEAD's byte for byte, whatever the dict
carries (control).

Seed (in process): `_picks_label` returning None sends a picks universe to the
S06 §5.5.2 chip ("Top N by volume · Stocks"), which the picks arm must not
read; the control holds.

These arms pin ``KEEL_UNIVERSE_PICKS`` on (the autouse fixture below), as every
other picks test does. With the switch off, the prod state, the live chip is
main's ``_live_universe_label`` byte for byte: ``test_off_the_live_chip_is_mains``
pins main's words, read from the merge base's own module (8f5a844f3e) on the
same inputs.
"""

from __future__ import annotations

import pytest
from keel.tools.outcomes import _strategy_view as view
from keel.tools.outcomes._toolsets import xyz_active_context
from pipeline_engine import universe_picks_switch as _sw


@pytest.fixture(autouse=True)
def _universe_picks_on(request, monkeypatch):
    """KEEL_UNIVERSE_PICKS on for every arm but the ``test_off_`` ones, which
    run with the switch unset as prod does."""
    if request.node.name.startswith("test_off_"):
        monkeypatch.delenv(_sw.ENV_VAR, raising=False)
    else:
        monkeypatch.setenv(_sw.ENV_VAR, "on")
    _sw.reset_universe_picks_switch()
    yield
    _sw.reset_universe_picks_switch()


def _live(universe: dict) -> dict:
    with xyz_active_context(True):
        return view.universe_block(universe)


@pytest.mark.parametrize(
    "universe, label",
    [
        ({"mode": "top_volume", "market": "perp", "asset_classes": ["stocks"], "all": True}, "All stocks"),
        (
            {"mode": "top_volume", "market": "perp", "asset_classes": ["commodities"], "top_fraction": 0.5},
            "Top half of commodities",
        ),
        (
            {"mode": "top_volume", "market": "perp", "asset_classes": ["stocks"], "top_fraction": 0.4},
            "Top 40% of stocks",
        ),
        (
            {"mode": "top_volume", "market": "perp", "asset_classes": ["stocks"], "top_n": 20, "min_history": "180d"},
            "Top 20 by volume · Stocks · 6+ months listed",
        ),
        (
            {
                "mode": "top_volume",
                "market": "perp",
                "picks": [{"classes": ["crypto"], "top_n": 50}, {"classes": ["stocks"], "top_n": 10}],
            },
            "Top 50 crypto + Top 10 stocks",
        ),
        (
            {
                "mode": "top_volume",
                "market": "perp",
                "picks": [
                    {"classes": ["crypto"], "top_n": 50},
                    {"classes": ["indices", "commodities"], "all": True},
                ],
                "exclude_tags": ["leveraged_etf"],
            },
            "Top 50 crypto + All indices and commodities · no leveraged ETFs",
        ),
        (
            {"mode": "top_volume", "market": "perp", "asset_classes": ["stocks"], "top_n": 20, "min_history": "365d"},
            "Top 20 by volume · Stocks · 1+ year listed",
        ),
    ],
    ids=["all", "half", "40pct", "floor", "two-picks", "two-picks-tag", "year"],
)
def test_the_live_chip_renders_the_picks_words(universe, label):
    assert _live(universe)["label"] == label


def test_the_servers_label_wins_in_the_live_chip():
    universe = {
        "mode": "top_volume",
        "market": "perp",
        "asset_classes": ["stocks"],
        "all": True,
        "label": "All stocks (107)",
        "resolved_total": 107,
    }
    block = _live(universe)
    assert block == {"label": "All stocks (107)", "total": 107, "symbols": []}


def test_a_universe_without_the_model_keeps_the_s06_chip():
    assert _live({"mode": "top_volume", "market": "perp", "top_n": 30})["label"] == "Top 30 by volume · Crypto"
    assert (
        _live({"mode": "top_volume", "market": "perp", "top_n": 10, "asset_classes": ["stocks"]})["label"]
        == "Top 10 by volume · Stocks"
    )


def test_unbound_the_chip_is_heads_whatever_the_dict_carries():
    """Control (S00 §3.1): crypto_only callers read HEAD's chip."""
    universe = {"mode": "top_volume", "market": "perp", "asset_classes": ["stocks"], "all": True, "label": "All stocks"}
    assert view.universe_block(universe) == {"label": "Top N by volume · HL perps", "total": 0, "symbols": []}


def test_the_chip_is_the_one_renderer(monkeypatch):
    """The live chip's words come from `pipeline_engine.universe_label` and nowhere else."""
    import pipeline_engine.universe_label as renderer

    universe = {"mode": "top_volume", "market": "perp", "asset_classes": ["stocks"], "all": True}
    seen: list[dict] = []

    def fake(declaration, *, resolved_count=None, pick_counts=None, class_counts=None):
        seen.append({"pick_counts": pick_counts, "class_counts": class_counts})
        return "RENDERED"

    monkeypatch.setattr(renderer, "universe_label", fake)
    assert _live({**universe, "pick_counts": [{"taken": 107}], "class_counts": {"stocks": 107}})["label"] == "RENDERED"
    assert seen == [{"pick_counts": [{"taken": 107}], "class_counts": {"stocks": 107}}]


def test_seed_a_renderer_that_cannot_read_falls_to_the_s06_chip(monkeypatch):
    """SEED: a renderer that raises leaves the S06 chip, never a dead card; the control holds."""
    import pipeline_engine.universe_label as renderer

    universe = {"mode": "top_volume", "market": "perp", "asset_classes": ["stocks"], "all": True}

    def broken(declaration, **_kw):
        raise ValueError("cannot read")

    monkeypatch.setattr(renderer, "universe_label", broken)
    assert _live(universe)["label"] == "Top N by volume · Stocks"  # red arm: the picks words are gone
    monkeypatch.undo()
    assert _live(universe)["label"] == "All stocks"  # control


# Main's live chip on the same inputs, read from the merge base's own
# ``_strategy_view.universe_block`` (8f5a844f3e, under ``xyz_active_context(True)``).
_MAINS_CHIP = [
    ({"mode": "top_volume", "market": "perp", "asset_classes": ["stocks"], "all": True}, "Top N by volume · Stocks"),
    (
        {
            "mode": "top_volume",
            "market": "perp",
            "picks": [{"classes": ["crypto"], "top_n": 50}, {"classes": ["stocks"], "top_n": 10}],
        },
        "Top N by volume · Crypto",
    ),
    (
        {"mode": "top_volume", "market": "perp", "asset_classes": ["stocks"], "top_n": 20, "min_history": "180d"},
        "Top 20 by volume · Stocks",
    ),
    ({"mode": "top_volume", "market": "perp", "top_n": 30}, "Top 30 by volume · Crypto"),
    ({"mode": "static", "market": "perp", "top_n": 30}, "static · Crypto"),
    ({"mode": "top_volume", "market": "perp", "asset_classes": ["stock"], "top_n": 30}, "Top 30 by volume · Invalid classes"),
    ({"mode": "manual", "market": "perp", "top_n": 30}, "Manual basket"),
    (
        {"mode": "top_volume", "market": "perp", "asset_classes": ["stocks"], "all": True, "label": "All stocks (107)"},
        "Top N by volume · Stocks",
    ),
]


@pytest.mark.parametrize("universe, label", _MAINS_CHIP, ids=[str(i) for i in range(len(_MAINS_CHIP))])
def test_off_the_live_chip_is_mains(universe, label):
    """Switch off (prod): the live chip is main's words for every input,
    including a picks universe, a server ``label`` main never read, the real
    mode ``static`` and invalid classes (review N2)."""
    assert not _sw.universe_picks_enabled()
    assert _live(universe)["label"] == label
