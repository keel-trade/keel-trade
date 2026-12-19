"""Generator for the strategy card's four SHAPE fixtures (synthetic, stock components).

The card's budget rules are measured against four extremes: a pipeline of 189 leaf blocks, an 8-branch parallel, a
169-asset universe, and a small 3-branch parallel that reaches the 3-column packer. These fixtures carry those
quantities and nothing else. Every graph below is written here, from stock registry components with generic branch
names; none is anyone's strategy. Examples that look like a strategy come from the public Library; these are shapes.

    strategy_xl_blocks.envelope.json     189 leaf blocks (30 crossover buckets between a loader and a sizer tail)
    strategy_xl_branches.envelope.json   one parallel of 8 branches, 19 blocks
    strategy_xl_universe.envelope.json   a top-170 universe resolved to 169 assets
    strategy_cols3.envelope.json         one parallel of 3 branches, 8 blocks in all (fits the inline budget)

The output is checked in; this script exists so a regeneration is mechanical. Run it from keel-sdk with the SDK's
own environment, then format:

    python tests/fixtures/cards/make_shape_fixtures.py [--out <dir>]
    scripts/ci/prettier-pinned.sh --write <the four written .json>   # from the repo root
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from keel.tools.outcomes._strategy_view import build_view, count_blocks  # noqa: E402

#: 169 Hyperliquid perp tickers: the exchange's own coin names, sorted, for the wide-universe shape.
WIDE_UNIVERSE = [
    "0G", "2Z", "AAVE", "ACE", "ADA", "AERO", "AIXBT", "ALGO", "ALT", "ANIME", "APE", "APEX", "APT", "AR", "ARB",
    "ASTER", "ATOM", "AVAX", "AVNT", "AXS", "AZTEC", "BABY", "BANANA", "BCH", "BERA", "BIGTIME", "BIO", "BLUR", "BNB",
    "BOME", "BRETT", "BSV", "BTC", "CAKE", "CASHCAT", "CC", "CELO", "CFX", "CHIP", "COMP", "CRV", "DASH", "DOGE",
    "DOT", "DYDX", "DYM", "EIGEN", "ENA", "ENS", "ETC", "ETH", "ETHFI", "FARTCOIN", "FET", "FIL", "FOGO", "GALA",
    "GMT", "GMX", "GOAT", "GRAM", "GRASS", "GRIFFAIN", "HBAR", "HEMI", "HMSTR", "HYPE", "HYPER", "ICP", "IMX", "INIT",
    "INJ", "IO", "JTO", "JUP", "KAITO", "KAS", "LAYER", "LDO", "LINEA", "LINK", "LIT", "LTC", "MANTA", "ME", "MEGA",
    "MELANIA", "MEME", "MERL", "MET", "MINA", "MNT", "MON", "MOODENG", "MORPHO", "MOVE", "NEAR", "NIL", "NOT", "NXPC",
    "ONDO", "OP", "ORDI", "PAXG", "PENDLE", "PENGU", "PEOPLE", "PNUT", "POL", "POLYX", "POPCAT", "PROVE", "PUMP",
    "PURR", "PYTH", "RENDER", "RESOLV", "REZ", "RSR", "RUNE", "S", "SAGA", "SAND", "SEI", "SKR", "SKY", "SNX", "SOL",
    "SPX", "STABLE", "STBL", "STRK", "STX", "SUI", "SUPER", "SUSHI", "SYRUP", "TAO", "TIA", "TNSR", "TRB", "TRUMP",
    "UNI", "VINE", "VIRTUAL", "VVV", "W", "WCT", "WIF", "WLD", "WLFI", "XAI", "XLM", "XMR", "XPL", "XRP", "YGG",
    "ZEC", "ZEN", "ZETA", "ZK", "ZORA", "ZRO", "kBONK", "kFLOKI", "kLUNC", "kNEIRO", "kPEPE", "kSHIB",
]  # fmt: skip

#: 20 large perps for the manual-basket shapes.
BASKET = [
    "AAVE", "ADA", "APT", "ARB", "AVAX", "BCH", "BNB", "BTC", "DOGE", "ETH", "HYPE", "LINK", "LTC", "NEAR", "OP",
    "SOL", "SUI", "TAO", "UNI", "XRP",
]  # fmt: skip

BUFFERED = {
    "rebalance": "buffered",
    "buffer_threshold": 0.2,
    "buffer_mode": "relative",
    "rebalance_method": "to_edge",
    "min_trade_size": 0.0,
}


class _Ids:
    """Deterministic block ids (a hash of the fixture name and a counter), so a rerun writes identical files."""

    def __init__(self, seed: str) -> None:
        self.seed = seed
        self.n = 0

    def __call__(self) -> str:
        self.n += 1
        return hashlib.sha256(f"{self.seed}:{self.n}".encode()).hexdigest()[:12]


def _graph(name, blocks, *, globals_, universe, execution):
    return {
        "name": name,
        "blocks": blocks,
        "factories": [],
        "globals": globals_,
        "universe": universe,
        "execution": execution,
    }


def cols3() -> dict:
    """The smallest shape that reaches the 3-column packer: one 3-way parallel, 8 blocks, under the budget."""
    i = _Ids("cols3")

    def c(component, **params):
        return {"id": i(), "type": "component", "component": component, "params": params}

    blocks = [
        {
            "id": i(),
            "type": "parallel",
            "branches": {
                "trend": [c("PriceDataLoader"), c("EWMA", window=20)],
                "momentum": [c("PriceDataLoader"), c("ROC", period=14)],
                "reversion": [c("PriceDataLoader"), c("RSI", period=14)],
            },
        },
        c("ForecastCombiner"),
        c("EqualWeightSizer", target_leverage=1.0),
    ]
    universe = {"mode": "manual", "market": "perp", "top_n": None, "assets": list(BASKET)}
    return _graph(
        "three_branch_shape",
        blocks,
        globals_={"target_timeframe": "4h"},
        universe=universe,
        execution=dict(BUFFERED),
    )


def xl_branches() -> dict:
    """One parallel of eight branches (19 blocks), the widest parallel the card is held to."""
    i = _Ids("xl_branches")

    def c(component, **params):
        return {"id": i(), "type": "component", "component": component, "params": params}

    branches = {
        "trend": [c("PriceDataLoader"), c("EWMA", window=20)],
        "momentum": [c("PriceDataLoader"), c("ROC", period=14)],
        "reversion": [c("PriceDataLoader"), c("RSI", period=14)],
        "breakout": [c("PriceDataLoader"), c("DonchianChannel", period=20)],
        "funding": [
            c("FundingDataLoader"),
            c("EWMATransform", span=24),
            c("ForecastScaler", avg_abs_target=10.0),
        ],
        "volume": [c("DollarVolumeLoader"), c("SignalROC", period=24)],
        "oi": [c("OpenInterestLoader"), c("Difference"), c("TargetSignalProjector")],
        "premium": [c("PremiumLoader"), c("SignalROC", period=24), c("TargetSignalProjector")],
    }
    blocks = [
        {"id": i(), "type": "parallel", "branches": branches},
        c("ForecastCombiner"),
        c("EqualWeightSizer", target_leverage=1.0),
    ]
    universe = {"mode": "manual", "market": "perp", "top_n": None, "assets": list(BASKET)}
    return _graph(
        "eight_branch_shape",
        blocks,
        globals_={"target_timeframe": "1h"},
        universe=universe,
        execution=dict(BUFFERED),
    )


def _forecast_system(i: _Ids, buckets: list[tuple[str, list[int]]]) -> list[dict]:
    """A bucketed forecast system: each bucket a parallel of crossover legs, combined and scaled."""

    def c(component, **params):
        return {"id": i(), "type": "component", "component": component, "params": params}

    out = [
        c("PriceDataLoader"),
        {"id": i(), "type": "slot_store", "slotName": "ohlcv"},
        c("RealizedVolatility", window=30),
        {"id": i(), "type": "slot_store", "slotName": "vol"},
    ]
    bucket_branches = {}
    for bucket, speeds in buckets:
        legs = {}
        for fast in speeds:
            legs[f"ewmac_{fast}_{fast * 4}"] = [
                {"id": i(), "type": "slot_load", "slotName": "ohlcv"},
                c("EWMA", window=fast),
                c("ForecastScaler", avg_abs_target=10.0),
            ]
        bucket_branches[bucket] = [
            {"id": i(), "type": "parallel", "branches": legs},
            c("ForecastCombiner"),
            c("EmpiricalFDM"),
        ]
    out += [
        {"id": i(), "type": "parallel", "branches": bucket_branches},
        c("ForecastCombiner"),
        c("EmpiricalFDM"),
        c("ForecastCapper", limit=20.0),
        c("VolWeightSizer", vol_slot="vol", target_leverage=1.0, max_weight=0.1),
    ]
    return out


def xl_universe() -> dict:
    """A top-170 universe resolved to 169 assets, over a bucketed forecast system of ordinary size."""
    i = _Ids("xl_universe")
    blocks = _forecast_system(
        i, [("fast", [2, 4, 8, 16]), ("medium", [8, 16, 32, 64]), ("slow", [16, 32, 64])]
    )
    universe = {"mode": "top_volume", "market": "perp", "top_n": 170, "assets": list(WIDE_UNIVERSE)}
    return _graph(
        "wide_universe_shape",
        blocks,
        globals_={"target_timeframe": "1d", "bar_offset": "12h"},
        universe=universe,
        execution={**BUFFERED, "buffer_threshold": 0.25, "buffer_mode": "reference"},
    )


#: The fast leg's indicator, cycled over the buckets after the first two, so the long shape names many stock
#: components (the fixture corpus's category check reads them) while the visible head stays plain EWMA buckets.
FAST_LEGS = ["ROC", "RSI", "MACD", "BollingerBands", "DonchianChannel", "ATR", "ADX", "Stochastic", "SuperTrend",
             "RelativeVolume", "ReturnVolatility"]  # fmt: skip


def xl_blocks() -> dict:
    """189 leaf blocks: a loader, 30 crossover buckets of six blocks, and a seven-block sizing tail."""
    i = _Ids("xl_blocks")

    def c(component, **params):
        return {"id": i(), "type": "component", "component": component, "params": params}

    blocks = [
        c("PriceDataLoader"),
        {"id": i(), "type": "slot_store", "slotName": "ohlcv"},
    ]
    for n, fast in enumerate(range(2, 32)):
        leg = c("EWMA", window=fast) if n < 2 else c(FAST_LEGS[(n - 2) % len(FAST_LEGS)])
        blocks += [
            {
                "id": i(),
                "type": "parallel",
                "branches": {
                    "fast": [leg],
                    "slow": [c("EWMA", window=fast * 4)],
                },
            },
            c("Crossover", fast_key="fast", slow_key="slow"),
            c("ForecastScaler", avg_abs_target=10.0),
            c("ForecastCapper", limit=20.0),
            {"id": i(), "type": "slot_store", "slotName": f"ewmac_{fast}"},
        ]
    blocks += [
        c("ForecastCombiner"),
        c("EmpiricalFDM"),
        c("VolatilityStandardizer"),
        c("CrossSectionalZScore"),
        c("QuantileRankTransform"),
        c("ForecastCapper", limit=20.0),
        c("ForecastWeightNormalizer", target_leverage=1.0),
    ]
    universe = {"mode": "top_volume", "market": "perp", "top_n": 170, "assets": list(WIDE_UNIVERSE)}
    return _graph(
        "long_pipeline_shape",
        blocks,
        globals_={"target_timeframe": "1d", "bar_offset": "12h"},
        universe=universe,
        execution={**BUFFERED, "buffer_threshold": 0.25, "buffer_mode": "reference"},
    )


#: file label -> (builder, the quantity it must carry). Read back from the written view, so a builder edit that
#: misses the target fails here rather than in a card check.
SHAPES = {
    "xl_blocks": (xl_blocks, lambda s: count_blocks(s["blocks"]) == 189),
    "xl_branches": (
        xl_branches,
        lambda s: (
            max(len(b["branches"]) for b in s["blocks"] if b["type"] == "parallel") == 8
            and count_blocks(s["blocks"]) == 21
        ),
    ),
    "xl_universe": (xl_universe, lambda s: len(s["universe"]["assets"]) == 169),
    "cols3": (
        cols3,
        lambda s: (
            [len(b["branches"]) for b in s["blocks"] if b["type"] == "parallel"] == [3]
            and count_blocks(s["blocks"]) <= 12
        ),
    ),
}


def main(argv: list[str]) -> int:
    out_dir = Path(argv[argv.index("--out") + 1]) if "--out" in argv else HERE
    assert len(WIDE_UNIVERSE) == 169 == len(set(WIDE_UNIVERSE)), len(WIDE_UNIVERSE)
    for label, (builder, holds) in SHAPES.items():
        graph = builder()
        view = build_view(graph, {"name": graph["name"], "status": "valid"}, mobile=False)
        assert view is not None and holds(view["structure"]), (
            label,
            view and view["structure"].get("blocks"),
        )
        # The supersession election key (`at`, `seq`) reads the clock; a fixture carries none, so a rerun is identical.
        view.pop("at", None)
        view.pop("seq", None)
        envelope = {"strategy": {"name": graph["name"], "status": "valid"}, "view": view}
        path = out_dir / f"strategy_{label}.envelope.json"
        path.write_text(json.dumps(envelope, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"{path.name}: {count_blocks(view['structure']['blocks'])} blocks")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
