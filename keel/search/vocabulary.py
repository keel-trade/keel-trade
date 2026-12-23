"""The one hand-written vocabulary map of the search (spec 08-search §4.2, §5.1): a word a person or agent uses -> the
words Keel's own text uses for it. Index data, read at query time to add those words at half weight; never served,
so no description text is added (QD-85).

Held-out rule (R33; the gate in ``tests/test_search_gate.py``): the query set's held-out half (even ids) is never read
to write or change an entry here. The entries below are design A's map as measured in 08-search §4.3, written from
the misses before the split was fixed; a new entry comes only from a miss in the development half (odd ids) or from a
new wave of searches, and the gate's held-out and no-map arms say whether it generalises.
"""

from __future__ import annotations


VOCABULARY: dict[str, str] = {
    "carry": "funding",
    "invert": "negate",
    "flip": "negate",
    "inverse": "negate",
    "reverse": "negate",
    "prior": "previous session",
    "yesterday": "previous session day",
    "previous": "prior session",
    "lowest": "low minimum",
    "highest": "high maximum",
    "minimum": "low lowest",
    "maximum": "high highest",
    "min": "minimum low",
    "max": "maximum high",
    "smooth": "mean average",
    "smoothing": "mean average",
    "average": "mean",
    "momentum": "rate change roc return",
    "zscore": "z score",
    "standardize": "z score",
    "delay": "lag",
    "shift": "lag",
    "lagged": "lag",
    "pct": "percent rate change",
    "percent": "rate change roc",
    "whale": "large print",
    "prints": "print whale",
    "gate": "regime gate on off",
    "flat": "zero",
    "hysteresis": "hold band rank exit",
    "latch": "hold until exit",
    "buffer": "buffered turnover inertia",
    "turnover": "buffer",
    "liquidations": "liquidation",
    "sqrt": "square root",
    "stdev": "standard deviation",
    "fees": "cost fee",
    "slippage": "cost",
    "costs": "fee slippage",
    "decay": "weaker",
    "luck": "real placebo",
    "rebalance": "cadence calendar",
    "weekly": "week calendar",
    "monday": "week day calendar",
    "liquid": "volume",
    "liquidity": "volume",
    "universe": "coin asset",
    "coins": "asset",
    "coin": "asset",
    "short": "short",
    "bottom": "lowest rank",
    "top": "highest rank select",
    "rank": "rank select",
    "scale": "scale size",
    "partial": "reduce fraction",
    "trail": "trailing",
    "middle": "midpoint mean",
    "vwap": "volume weighted",
    "poc": "point control",
    "repaint": "repaint",
    "backtest": "backtest",
    # added 2026-12-15 from development-half miss k001 ("trade_management": the docs say TradeManager, never
    # "management"); held-out half unchanged
    "management": "manager",
    # added 2026-12-16 (lane LN4-B, open list L4-25): spec 02 §5.4 names "forward return" from the level 2 runs, a
    # study-shaped word with no study section; Keel's text says returns "1 to 30 days ahead" (the signal recipe)
    "forward": "ahead days",
}


#: Abbreviations a person types for a component's name (report N, agent-usage-review 2026-12-21: a new wave of
#: searches, appendix A; "ema" ranked MarketTrendRegimeFilter, TEMA and KeltnerChannel and never EWMA). A query word
#: (or the whole query, its words joined) that is a key here names its components: they are pinned in a ranked search
#: and kept first by a ``keyword``. The curated unknown-name hints (``pipeline_engine.dsl.component_names.
#: COMPONENT_NAME_HINTS``: ``RateOfChange`` is ``ROC``, ``EMA`` is ``EWMA``) are read the same way, so the two never
#: disagree; this map holds only what that table does not. Every target is asserted to be a registered component
#: (``tests/test_search_aliases.py``).
ABBREVIATIONS: dict[str, tuple[str, ...]] = {
    "ema": ("EWMA",),
    "bb": ("BollingerBands",),
    "bbands": ("BollingerBands",),
    "fvg": ("FairValueGap",),
    "ob": ("OrderBlock",),
    "bos": ("BreakOfStructure",),
    "choch": ("ChangeOfCharacter",),
    "psar": ("ParabolicSAR",),
    "stoch": ("Stochastic",),
}
