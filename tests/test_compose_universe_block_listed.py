"""The compose ``universe`` block counts the LISTED list (hip3-markets S01 §5.9).

``strategy_compose._universe_block`` reads ``listed_universe_symbols`` since
the vendored engine carries it (S01-L2-vendored). HEAD read
``effective_universe_symbols(u)`` with no builder dexes, which is the listed
list by definition, so every block equals HEAD's: each shape below is pinned
literally and against HEAD's call. The two shapes holding a builder-dex member
discriminate: for an org with xyz active the member rule WOULD remove
``xyz:SP500`` from a list with no class, and ``BTC`` from a stocks list, so a
block that applied the rule (an org-less local tool must not, S00 §3.10) would
differ there.

SEEDED (S01-L2-vendored): ``_universe_block`` reading
``effective_universe_symbols(u, active_builder_dexes=("xyz",))`` reds the
``sp500_in_resolved_list`` and ``stocks_with_native_member`` arms (both
``as_stored`` values, 4 red); the crypto, manual and unresolved arms and the
two discrimination arms stay green (8).
"""

from __future__ import annotations

import pytest
from keel.tools.outcomes.strategy_compose import _universe_block

from pipeline_engine.dsl.parser import parse_strategy
from pipeline_engine.universe_symbols import effective_universe_symbols


_PIPELINE = 'Pipeline([PriceDataLoader(timeframe="1h"), ROC(period=8)], name="m")\n'


def _source(universe: str) -> str:
    return f'Globals(target_timeframe="1h")\n\n{universe}\n\n{_PIPELINE}'


#: id -> (Universe declaration, the block's source, the listed symbols).
SHAPES: dict[str, tuple[str, str, list[str] | None]] = {
    "crypto_top_volume_resolved": (
        'Universe(mode="top_volume", top_n=3, resolved=["BTC", "ETH", "SOL"])',
        "resolved",
        ["BTC", "ETH", "SOL"],
    ),
    "sp500_in_resolved_list": (
        'Universe(mode="top_volume", top_n=3, resolved=["BTC", "xyz:SP500", "ETH"])',
        "resolved",
        ["BTC", "xyz:SP500", "ETH"],
    ),
    "stocks_with_native_member": (
        'Universe(mode="top_volume", asset_classes=["stocks"], top_n=3, '
        'resolved=["BTC", "xyz:NVDA", "xyz:SP500"])',
        "resolved",
        ["BTC", "xyz:NVDA", "xyz:SP500"],
    ),
    "manual_basket": (
        'Universe(mode="manual", symbols=["BTC", "ETH", "DOGE"], exclusions=["DOGE"])',
        "manual_basket",
        ["BTC", "ETH"],
    ),
    "top_volume_unresolved": ('Universe(mode="top_volume", top_n=5)', "unresolved", None),
}


@pytest.mark.parametrize("shape", sorted(SHAPES))
@pytest.mark.parametrize("as_stored", [True, False])
def test_block_counts_the_listed_list_as_head_did(shape, as_stored):
    declaration, how, listed = SHAPES[shape]
    source = _source(declaration)
    block = _universe_block(source, as_stored=as_stored)
    assert block is not None
    assert block["source"] == how and block["as_stored"] is as_stored
    assert block["resolved_count"] == (len(listed) if listed is not None else None)
    assert block["resolved_preview"] == (listed or [])
    # HEAD's call, with no builder dexes: the same list.
    head = effective_universe_symbols(parse_strategy(source).universe)
    assert head == listed


@pytest.mark.parametrize("shape", ["sp500_in_resolved_list", "stocks_with_native_member"])
def test_the_builder_shapes_discriminate(shape):
    """Non-vacuity: for an org with xyz active the member rule narrows these
    shapes, so the arm above would see a block that applied it."""
    declaration, _how, listed = SHAPES[shape]
    universe = parse_strategy(_source(declaration)).universe
    members = effective_universe_symbols(universe, active_builder_dexes=("xyz",))
    assert members != listed and set(members) < set(listed)
