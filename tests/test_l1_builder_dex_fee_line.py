"""A run that trades builder-dex markets says their fee is per market (open list L3-33's `cost_model.line`, Q-9169;
routed from R11-ENGINE).

`cost_model.line` states the base fee rate ("fees 4.50 bp … per fill"); the engine charges a builder-dex market its
own multiple of it (NVDA 0.2x, GOLD 2x measured), so an xyz run's line read 4.5 bp for every fill and the agents
quoted it. With the run's coins in hand (`conditions.coins.names`, level 1), the line now names the dexes whose
markets are charged per market, and `fees_per_market` lists them. Every number stays as served.

Seed (reversed by reversing the edit): `note_builder_dex_fees` returns at once → the xyz arm reds; the native control
stays green.
"""

from __future__ import annotations

from keel.tools.outcomes._backtest_view import note_builder_dex_fees


LINE = "$10,000 starting capital · fees 4.50 bp and slippage 4.50 bp per fill (platform defaults)"


def _extra(names: list[str]) -> dict:
    return {
        "cost_model": {"fees": 0.00045, "line": LINE},
        "conditions": {"coins": {"names": names}},
    }


def test_an_xyz_run_says_the_fee_is_per_market():
    extra = _extra(["BTC", "xyz:NVDA", "xyz:GOLD"])
    note_builder_dex_fees(extra)
    block = extra["cost_model"]
    assert block["line"].startswith(
        LINE + "; xyz markets are charged their own multiple of this fee rate"
    )
    assert block["fees_per_market"] == ["xyz"] and block["fees"] == 0.00045


def test_CONTROL_a_native_run_is_unchanged():
    extra = _extra(["BTC", "ETH"])
    note_builder_dex_fees(extra)
    assert extra["cost_model"] == {"fees": 0.00045, "line": LINE}
