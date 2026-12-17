"""DSL spec data structures — the contract between parser, validator, and resolver.

All dataclasses in this module represent the parsed AST of a .strategy file.
They are pure data containers with no methods or validation logic.

Quick Start:
    >>> from pipeline_engine.dsl.spec import StrategyFile, ComponentRef
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from pipeline_engine.constants import MISSING  # noqa: F401 — re-export


@dataclass
class SourceLocation:
    """Source position for error messages.

    The context of a step is its path in the edit layer's grammar
    (``dsl/edits.py``, Q-7156): "step[N]", "step[N].branch[name].step[M]"
    (a single-step branch is its ``.step[0]``), "step[N].step[M]" (a nested
    pipeline), headed by "var[name]" or "factory[name]" inside a definition;
    a factory call and a slot step are located by their step path like any
    other. Declarations are "globals", "universe", "execution", "outputs",
    "pipeline"; a definition is "var[name]" / "factory[name]"; a variable used
    inside a parameter value is "param_ref[name]".

    ``end_line``/``end_col`` complete the position into a SPAN (Q-1697).
    Both DEFAULT to ``None`` so every existing constructor keeps working and
    a spec built from a GraphModel — which has no source text, and whose
    editor addresses blocks by ``blockId`` rather than by line — keeps
    reporting ``span: null``, which is correct for it. The parser fills them
    from ``ast``'s ``end_lineno``/``end_col_offset``, available on every node
    since Python 3.8 and dropped here since the bootstrap.

    COLUMNS ARE CHARACTER OFFSETS, not ``ast``'s UTF-8 BYTE offsets: the
    parser converts on the way in (``parser._loc``), because every consumer
    of a span slices the SOURCE TEXT with it (`source_lines[line-1][col:end_col]`)
    and a multi-byte character above the step would otherwise shift the
    caret. ``col`` has carried the raw byte offset since the bootstrap and is
    converted with it, so the two halves of a span are in one unit.
    """

    line: int
    col: int
    context: str
    # ``compare=False`` is load-bearing, not tidiness (Q-1697): a
    # SourceLocation's IDENTITY has always been "same start, same context",
    # and keel-api's save path compares parsed declarations field-by-field to
    # decide whether a re-save is a no-op (`universe_criteria`,
    # `test_criteria_ignore_the_resolution_outputs`). The END of a Universe
    # call moves when its baked `resolved=[...]` list changes while the
    # CRITERIA do not — so letting the span into equality would turn every
    # re-resolve into a spurious new commit. The span is positional metadata
    # for rendering a caret, never identity.
    end_line: int | None = field(default=None, compare=False)
    end_col: int | None = field(default=None, compare=False)


@dataclass
class VariableRef:
    """Reference to a previously defined variable."""

    name: str
    location: SourceLocation


@dataclass
class ComponentRef:
    """A reference to a component by name with parameters."""

    name: str
    params: dict[str, Any | VariableRef]
    location: SourceLocation


@dataclass
class SlotStoreSpec:
    """Store current pipeline data to a named slot (DSL syntax, not a component)."""

    slot_name: str
    location: SourceLocation


@dataclass
class SlotStoreValueSpec:
    """Store a fixed literal value into a named slot (DSL syntax)."""

    slot_name: str
    value: Any
    location: SourceLocation


@dataclass
class SlotLoadSpec:
    """Load data from a named slot into pipeline flow (DSL syntax, not a component)."""

    slot_name: str
    location: SourceLocation


@dataclass
class SlotExtractSpec:
    """Extract a single value from a dict (after Parallel). DSL syntax: Extract('key')."""

    key: str
    location: SourceLocation


@dataclass
class ParallelSpec:
    """Parallel branch specification (dict literal in DSL)."""

    branches: dict[str, list[StepSpec]]
    location: SourceLocation
    #: Branch keys written more than once in this dict literal (Q-7153). A
    #: dict keeps the LAST value for a repeated key (``branches`` does too, so
    #: nothing compiles differently); the parser records the repeat here so
    #: the validator can report NAME_DEFINED_TWICE instead of dropping the
    #: first branch silently. Empty for every graph-built or rebuilt spec.
    duplicate_keys: tuple[str, ...] = ()


@dataclass
class PipelineSpec:
    """Parsed pipeline specification."""

    steps: list[StepSpec]
    name: str | None
    location: SourceLocation
    #: Position-layer spec 03-R47: the registered-factory call this nested
    #: pipeline is the expansion of (validation only; never compiled or
    #: emitted — the resolver's own expansion carries only the canonical
    #: name). ``None`` for every other pipeline, so existing specs compare
    #: and serialise exactly as before.
    factory_call: "ComponentRef | None" = None
    #: True when the call's expansion was refused (an inexact ``$bars_of``, a
    #: ``$scope`` with no governing TradeManager): the issue is on the call,
    #: and the walk treats the call's output as unknown.
    factory_refused: bool = False
    #: Pinned source reference retained by the Use link step.
    use_ref: str | None = None


@dataclass
class FactoryParam:
    """A parameter in a factory definition."""

    name: str
    default: Any = field(default=MISSING)
    annotation: str | None = None


@dataclass
class FactoryDef:
    """A parameterized sub-pipeline template."""

    name: str
    params: list[FactoryParam]
    body: PipelineSpec
    location: SourceLocation


@dataclass
class FactoryCallSpec:
    """A call to a DSL-defined factory."""

    name: str
    args: dict[str, Any | VariableRef]
    location: SourceLocation


@dataclass
class VariableAssignment:
    """A variable definition: name = Pipeline(...) or name = literal."""

    name: str
    value: PipelineSpec | Any
    location: SourceLocation


@dataclass
class GlobalsSpec:
    """Top-level Globals declaration — pipeline-wide configuration."""

    target_timeframe: str | None = None
    bar_offset: str | None = None
    location: SourceLocation | None = None


@dataclass
class UniverseSpec:
    """Top-level Universe declaration — asset selection criteria + committed list."""

    mode: str = "manual"
    market: str = "perp"
    symbols: list[str] | None = None
    categories: list[str] | None = None
    top_n: int | None = None
    exclusions: list[str] | None = None
    inclusions: list[str] | None = None
    lookback: str | None = None
    volume_quartiles: list[str] | None = None
    # Dollar-liquidity floor (component-expansion spec 04 §1): keep assets
    # whose trailing-24h traded dollar volume (Σ trade price × size,
    # `SUM(pv_sum)` over `bars_1m`; there is none before 2025-03-23) as of resolution
    # ≥ this value (quote units). A THRESHOLD applied in every mode after
    # mode resolution and before exclusions/inclusions — never a top-N, so
    # the result size varies. Read it through `dollar_volume_floor(u)`, never
    # one field: the value may be declared under either name.
    min_trailing_dollar_volume: float | None = None
    # DEPRECATED alias of `min_trailing_dollar_volume` (dollar-volume DV6b),
    # SAME meaning. Kept as written so a saved strategy parses, compiles and
    # resolves exactly as before; the validator warns
    # (DEPRECATED_UNIVERSE_FIELD) and every writer emits the new name.
    # Declaring both in one Universe is an error (INVALID_UNIVERSE).
    min_trailing_notional_proxy: float | None = None
    # Asset classes for a top_volume universe (S01 §5.7, HM-6): a list of
    # ASSET_CLASSES members. Absent means crypto, so every existing strategy
    # is unchanged; ``["crypto"]`` is the same criterion. Read it through
    # ``normalise_asset_classes`` / ``asset_classes_or_invalid``, never raw:
    # the value is kept as declared, an invalid one included.
    asset_classes: list[str] | None = None
    # Universe picks (rollie-xyz UNIVERSE-DESIGN §3.2, 2026-12-07). The flat
    # spelling (``asset_classes`` + one size + ``min_history``) is ONE pick;
    # ``picks=[...]`` is two or more, each ``{"classes": [...], top_n |
    # top_fraction | all, "min_history"?}``. The five fields are kept AS
    # DECLARED; read them through ``universe_picks`` /
    # ``universe_picks_or_invalid`` / ``universe_declared_classes``, never raw.
    # ``picks`` beside any flat selection field is INVALID_UNIVERSE.
    picks: list[dict[str, Any]] | None = None
    # ``all=True``: every market of the pick's classes. A word, never a
    # number, so it has no shortfall and keeps following the listings.
    all: bool | None = None
    # The top ``floor(f × pool)`` of the pick's ranking, never fewer than one
    # while the pool has one, ``0 < f <= 1`` (the resolver's ``Pick.take``:
    # floor, so 0.5 of nine commodities is the four that q1 + q2 select).
    top_fraction: float | None = None
    # A pool predicate (not a post-filter): a market joins the pick only when
    # its first traded bar is at least this long before ``as_of``. A duration
    # (``"180d"``) so it keeps its meaning on every re-resolve.
    min_history: str | None = None
    # Keel-owned market tags (``UNIVERSE_TAGS``): ``["leveraged_etf"]``. A pool
    # predicate like ``min_history`` (N5): tagged markets leave each pick's pool
    # before it is ranked and taken; a named inclusion is never tagged out.
    exclude_tags: list[str] | None = None
    resolved: list[str] | None = None
    resolved_at: str | None = None
    groups: dict[str, list[str]] | None = None
    max_leverages: dict[str, float] | None = None
    # The resolution seal (Q-2434): written by the writers that RESOLVE a
    # top_volume / category list, verified by the validator and the submit
    # gate. ``pipeline_engine.dsl.universe_seal`` owns its meaning.
    resolution: str | None = None
    location: SourceLocation | None = None


#: The markets a strategy may name — Hyperliquid perpetuals, and nothing else
#: (Q-2363; founder ruling 2026-10-04: perp is the only market and the
#: default, and any other value is refused with a clear "not supported").
#: THE owner: ``Universe.market`` and every data loader's ``market_type`` are
#: checked against it (validator UNSUPPORTED_MARKET, the keel-api submit /
#: deploy gate). Nothing downstream honours another market — the simulation
#: and live execution read perps — so a value outside this tuple was never a
#: different market, only a perp run under a false label. libs/db's resolver
#: keeps a pinned twin (``db.queries.universe_resolver.SUPPORTED_MARKETS``;
#: it does not import the DSL).
SUPPORTED_MARKETS: tuple[str, ...] = ("perp",)

#: Markets Hyperliquid lists that Keel does not trade. Naming one is not a
#: typo, so its refusal omits the "Valid" list an unknown value gets.
VENUE_MARKETS_NOT_SUPPORTED: tuple[str, ...] = ("spot",)

#: THE most markets one Universe may hold, on every surface (Q-9494; founder
#: 2026-12-09: "just a simple 200 max symbol on backtest screen all tools").
#: About 200 native perps bounded every universe by themselves until universe
#: picks and xyz stocks ("top 200 crypto + all stocks" is about 300 markets,
#: a memory risk). Every reader takes it from here: the validator's
#: UNIVERSE_TOO_LARGE, the TS editor and validator (through the generated
#: ``validation_tables.json``), research's coin limit, and libs/db's resolver,
#: which keeps the pinned twin ``db.queries.universe_resolver.
#: MAX_UNIVERSE_SYMBOLS`` (it does not import the DSL;
#: ``universe_resolver_test.py`` pins the number and the sentence).
MAX_UNIVERSE_SYMBOLS = 200

#: UNIVERSE_TOO_LARGE's options, by what asks for too many markets: the
#: ``{options}`` of its message. Keyed by the field the validator counted
#: (``symbols``, ``top_n``, ``picks``, ``resolved``); the resolver's refusal
#: uses ``symbols`` for a manual basket, ``picks`` for a picks list and
#: ``resolved`` otherwise. Shipped to TS through ``validation_tables.json``.
UNIVERSE_TOO_LARGE_OPTIONS: dict[str, str] = {
    "symbols": "Remove markets from the list.",
    "top_n": "Lower top_n, or narrow it by category or quartile.",
    "picks": "Lower the picks' sizes, or drop a pick.",
    "resolved": "Lower top_n, or narrow it by category or quartile.",
}

#: The dexes a data loader may name (``dex_name``) — Hyperliquid's native
#: perp dex, and nothing else (Q-2414; founder ruling 2026-10-04: refused at
#: validation as "not supported yet"). Every registered loader defaults to
#: ``"native"``. A HIP-3 builder dex (``"xyz"``) or ``None`` ("every dex")
#: was never a different market — the backtest store holds native perps only
#: and execution has no HIP-3 support — only native-perp data under a false
#: label. HIP-3 SYMBOLS are refused separately, per symbol, by the universe
#: classifier (``db.queries.market_data.HIP3_NOT_SUPPORTED``).
SUPPORTED_DEXES: tuple[str, ...] = ("native",)

#: The venues a data loader may name — ``PriceDataLoader`` / ``SymbolLoader``
#: ``exchange`` and the stream loaders' ``source`` — Hyperliquid only
#: (Q-2415). Nothing serves or trades another venue: the cache key carries
#: none and live execution trades Hyperliquid. Twin of
#: ``db.venue_identity.HL_EXCHANGE_SLUG`` (this module does not import
#: libs/db; a test pins the two).
SUPPORTED_EXCHANGES: tuple[str, ...] = ("hyperliquid",)

#: The HIP-3 builder dexes Keel serves (S01 §5.5, HM-1). The DSL's pinned twin
#: of ``db.venue_identity.SUPPORTED_BUILDER_DEXES``, the owner: this module
#: does not import libs/db and is vendored to the SDK. A test that imports the
#: owner pins the two equal, and ``scripts/check_builder_dex_readiness.py``
#: reads this assignment with ``ast.literal_eval``, so keep it a literal. The
#: generated ``validation_tables.json`` key ``supported_builder_dexes`` is
#: written from here, so the TS side cannot drift. It says what the code
#: supports; whether xyz is ACTIVE for an org is the ``xyz.rollout`` flag
#: (S00 §2), which no DSL module reads.
SUPPORTED_BUILDER_DEXES: tuple[str, ...] = ("xyz",)

# ── Asset classes (S01 §5.2, HM-6) ──────────────────────────────────────────

#: Asset classes a Universe may select (HM-6). Order is the display order.
#: ``crypto`` is a native Hyperliquid perp (``dex_name IS NULL``), never a
#: venue category value; the other five are the venue's own ``perpCategories``
#: words after normalisation. libs/db keeps a pinned twin
#: (``db.queries.market_identity.ASSET_CLASSES``; it does not import the DSL).
ASSET_CLASSES: tuple[str, ...] = ("crypto", "stocks", "indices", "commodities", "fx", "preipo")
CRYPTO_CLASS: str = "crypto"

ASSET_CLASS_DISPLAY: dict[str, str] = {
    "crypto": "Crypto",
    "stocks": "Stocks",
    "indices": "Indices",
    "commodities": "Commodities",
    "fx": "FX",
    "preipo": "Pre-IPO",
}

#: Words people type for a class. Used only to SUGGEST in a refusal; never an
#: alias: ``asset_classes=["equities"]`` is INVALID_UNIVERSE, whose detail
#: says "did you mean 'stocks'?".
ASSET_CLASS_HINTS: dict[str, str] = {
    "equities": "stocks",
    "equity": "stocks",
    "stock": "stocks",
    "etf": "stocks",
    "etfs": "stocks",
    "index": "indices",
    "commodity": "commodities",
    "forex": "fx",
    "currency": "fx",
    "currencies": "fx",
    "pre-ipo": "preipo",
    "pre_ipo": "preipo",
}

#: The INVALID_UNIVERSE detail for a value that is not a non-empty list of
#: strings: not a list, empty, a non-string member, or a variable reference.
ASSET_CLASSES_SHAPE_DETAIL = (
    'Universe asset_classes must be a non-empty list of asset classes, for example ["stocks"]. '
    "Omit it for crypto."
)

#: The INVALID_UNIVERSE detail for a valid non-crypto value outside top_volume.
ASSET_CLASSES_MODE_DETAIL = (
    "Universe asset_classes applies to mode='top_volume'. A manual basket names its "
    "markets, and category mode picks crypto sectors."
)


#: ``{resolve_again}`` as the API and the validator render it (S01 §7): the
#: remedy for a list that no longer answers its declaration. Surfaces may
#: render their own action in its place; an unchanged re-save is never the
#: remedy, because it keeps the list it has.
RESOLVE_UNIVERSE_AGAIN = (
    "Resolve the universe again (the Universe block in the editor, `universe_resolve` in "
    "chat, `keel universe resolve`, or `refresh_universe=true` on `keel_strategy_compose`)"
)


class InvalidAssetClasses(ValueError):
    """A declared ``asset_classes`` is not a valid value; ``str(e)`` is the
    INVALID_UNIVERSE detail (S01 §7). Raised only by
    :func:`normalise_asset_classes` (and the resolver that calls it)."""


@dataclass(frozen=True)
class InvalidValue:
    """An invalid declared value, kept as declared (S01 §5.2).

    ``raw_json`` is the value's canonical JSON (:func:`declared_value_json`),
    so an invalid value compares and seals as itself and never equals a valid
    spelling — the ``_floor`` precedent of ``universe_seal``. Frozen, so it is
    hashable and compares by value inside ``universe_criteria``.
    """

    raw_json: str


def _declared_json_value(value: object) -> Any:
    """A declared value as JSON data, identical for the DSL source, the graph,
    the blob and the TS twin (``asset-classes.ts`` ``declaredValueJson``).

    A variable reference is ``{"$ref": name}`` (how the graph and the TS
    parser carry it, so a source and its graph seal alike); an integral float
    is an int (Python ``1.0`` and JS ``1`` agree, the ``universe_seal._number``
    rule); anything JSON cannot hold, a non-finite float included, is
    ``"<TypeName>"``.
    """
    if isinstance(value, VariableRef):
        return {"$ref": value.name}
    if value is None or isinstance(value, (bool, str, int)):
        return value
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return f"<{type(value).__name__}>"
        return int(value) if value.is_integer() else value
    if isinstance(value, (list, tuple)):
        return [_declared_json_value(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _declared_json_value(v) for k, v in value.items()}
    return f"<{type(value).__name__}>"


def declared_value_json(value: object) -> str:
    """The canonical JSON of a declared value (sorted keys, no spaces, UTF-8
    kept as written). The TS twin renders byte-identical text; the seal
    vectors pin the two."""
    return json.dumps(
        _declared_json_value(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def _unknown_asset_class_detail(item: str) -> str:
    hint = ASSET_CLASS_HINTS.get(item.strip().lower())
    did_you_mean = f"; did you mean '{hint}'?" if hint else "."
    return (
        f"Universe asset_classes has '{item}', which is not an asset class{did_you_mean} "
        f"Valid: {', '.join(ASSET_CLASSES)}."
    )


def normalise_asset_classes(value: object) -> tuple[str, ...] | None:
    """The one reading of a VALID ``asset_classes`` (S01 §5.2).

    - ``None`` returns ``None`` (absent: crypto).
    - A non-empty list or tuple of strings, each exactly a member of
      :data:`ASSET_CLASSES` (case-sensitive), returns the unique members in
      ``ASSET_CLASSES`` order, except that ``("crypto",)`` returns ``None``:
      crypto alone is the default and has one spelling.
    - Anything else raises :class:`InvalidAssetClasses` with the
      INVALID_UNIVERSE detail. A word from :data:`ASSET_CLASS_HINTS` is never
      accepted; it only names the class in the detail.
    """
    if value is None:
        return None
    if (
        not isinstance(value, (list, tuple))
        or not value
        or not all(isinstance(v, str) for v in value)
    ):
        raise InvalidAssetClasses(ASSET_CLASSES_SHAPE_DETAIL)
    for item in value:
        if item not in ASSET_CLASSES:
            raise InvalidAssetClasses(_unknown_asset_class_detail(item))
    chosen = set(value)
    classes = tuple(c for c in ASSET_CLASSES if c in chosen)
    return None if classes == (CRYPTO_CLASS,) else classes


def asset_classes_or_invalid(value: object) -> tuple[str, ...] | None | InvalidValue:
    """:func:`normalise_asset_classes`, or an :class:`InvalidValue` carrying
    the raw value's canonical JSON. Never raises: writers, the criteria and
    the seal use this form, so an invalid value is kept as declared and is
    reported by the validator, never by a crash."""
    try:
        return normalise_asset_classes(value)
    except InvalidAssetClasses:
        return InvalidValue(declared_value_json(value))


def asset_classes_to_emit(value: object, *, json_safe: bool = False) -> Any:
    """What a WRITER emits for a declared ``asset_classes``: nothing (``None``)
    when it normalises to absent, so every stored source, graph and blob
    without classes is byte-identical; the normalised list when valid; the
    value as declared when invalid (the validator reports it). ``json_safe``
    renders an invalid variable reference as ``{"$ref": name}`` for the
    compiled blob, which is JSON."""
    classes = asset_classes_or_invalid(value)
    if isinstance(classes, InvalidValue):
        if json_safe:
            return _declared_json_value(value)
        return value
    return None if classes is None else list(classes)


# ── Universe picks (rollie-xyz UNIVERSE-DESIGN §3.2, 2026-12-07) ────────────
#
# A pick is a class group with its own size: ``classes`` (a non-empty subset
# of ASSET_CLASSES) plus exactly one of ``top_n``, ``top_fraction`` or
# ``all``, plus an optional ``min_history``. The flat Universe spelling
# (``asset_classes`` + one size + ``min_history``) IS one pick, so every
# stored ``top_n`` strategy is a pick already; ``picks=[...]`` spells two or
# more. ``universe_picks`` is the ONE reading every surface uses — the
# resolver, the seal, the emitter, both validators — so the flat form and the
# list form cannot drift.

#: Keel-owned market tags a top_volume universe may exclude (design §5). The
#: venue files every ETF and pre-IPO name as ``stocks`` and the venue wins the
#: class (S01 T-20), so a kind of market is a TAG beside the class, never a
#: class. Region waits for a source. libs/db keeps the data (U-RESOLVE).
UNIVERSE_TAGS: tuple[str, ...] = ("etf", "leveraged_etf", "inverse_etf", "preipo")

#: The label words (design §3.3 "no leveraged ETFs").
UNIVERSE_TAG_DISPLAY: dict[str, str] = {
    "etf": "ETFs",
    "leveraged_etf": "leveraged ETFs",
    "inverse_etf": "inverse ETFs",
    "preipo": "pre-IPO names",
}

#: Words people type for a tag. Suggestions only, never aliases (the
#: ASSET_CLASS_HINTS discipline): ``exclude_tags=["leveraged"]`` is
#: INVALID_UNIVERSE whose detail says "did you mean 'leveraged_etf'?". The
#: same table as the resolver's ``market_identity.UNIVERSE_TAG_HINTS`` (pinned
#: equal in universe_picks_test), so the validator and the resolver suggest
#: the same tag for the same word.
UNIVERSE_TAG_HINTS: dict[str, str] = {
    "etfs": "etf",
    "fund": "etf",
    "funds": "etf",
    "leveraged": "leveraged_etf",
    "leveraged_etfs": "leveraged_etf",
    "leveraged-etf": "leveraged_etf",
    "levered": "leveraged_etf",
    "3x": "leveraged_etf",
    "inverse": "inverse_etf",
    "inverse_etfs": "inverse_etf",
    "inverse etf": "inverse_etf",
    "short": "inverse_etf",
    "pre-ipo": "preipo",
    "pre_ipo": "preipo",
    "pre ipo": "preipo",
    "preipos": "preipo",
    "pre-ipos": "preipo",
    "private": "preipo",
}

#: The one size a pick carries, in the order a writer prints them.
PICK_SIZE_FIELDS: tuple[str, ...] = ("top_n", "top_fraction", "all")
#: Every key a pick object may carry, in print order.
PICK_FIELDS: tuple[str, ...] = ("classes", "top_n", "top_fraction", "all", "min_history")
#: The Universe-level fields that spell ONE pick. ``picks`` excludes them all.
FLAT_PICK_FIELDS: tuple[str, ...] = ("asset_classes", "top_n", "top_fraction", "all", "min_history")
#: The fields whose presence means the declaration uses the picks model (the
#: seal's appended element, rule 8). ``asset_classes`` + ``top_n`` alone is
#: today's one flat pick and appends nothing.
PICK_MODEL_FIELDS: tuple[str, ...] = ("picks", "all", "top_fraction", "min_history")

#: ``min_history`` is a whole number of days ending in ``d``: "90d", "180d".
MIN_HISTORY_PATTERN = r"^[1-9][0-9]*d$"
_MIN_HISTORY_RE = re.compile(MIN_HISTORY_PATTERN)
#: Units people type for a duration and their day counts, for the
#: did-you-mean only ("6m" → "180d", "1y" → "365d", "2w" → "14d").
_MIN_HISTORY_UNIT_DAYS: dict[str, int] = {
    "d": 1,
    "day": 1,
    "days": 1,
    "w": 7,
    "wk": 7,
    "week": 7,
    "weeks": 7,
    "m": 30,
    "mo": 30,
    "month": 30,
    "months": 30,
    "y": 365,
    "yr": 365,
    "year": 365,
    "years": 365,
}
_MIN_HISTORY_HINT_RE = re.compile(r"^\s*([1-9][0-9]*)\s*([a-zA-Z]+)\s*$")

PICKS_MODE_DETAIL = (
    "Universe picks, all, top_fraction, min_history and exclude_tags apply to "
    "mode='top_volume'. A manual basket names its markets, and category mode picks "
    "crypto sectors."
)
PICKS_SHAPE_DETAIL = (
    'Universe picks must be a list of picks, each {"classes": [...]} with one size: '
    "top_n, top_fraction or all."
)
PICKS_EMPTY_DETAIL = "Universe picks must name at least one pick."
QUARTILES_BESIDE_FRACTION_DETAIL = (
    "Universe declares both volume_quartiles and top_fraction; these are two cuts of one "
    "ranking. Keep top_fraction (0.5 is the top half) and drop volume_quartiles."
)
_VALID_TAGS = f"Valid: {', '.join(UNIVERSE_TAGS)}."
#: The resolver's sentence exactly (``universe_resolver._EXCLUDE_TAGS_SHAPE_DETAIL``):
#: an empty list is refused, as ``asset_classes=[]`` is, never read as absent.
EXCLUDE_TAGS_SHAPE_DETAIL = (
    'Universe exclude_tags must be a non-empty list of market tags, for example ["etf"]. '
    f"{_VALID_TAGS}"
)


class InvalidUniversePicks(ValueError):
    """A declaration's picks (flat or listed) break a rule of §3.2; ``str(e)``
    is the INVALID_UNIVERSE detail. Raised only by :func:`universe_picks`
    (and the resolver that calls it)."""


class InvalidUniverseTags(ValueError):
    """A declared ``exclude_tags`` is not a valid value; ``str(e)`` is the
    INVALID_UNIVERSE detail. Raised only by :func:`normalise_exclude_tags`."""


@dataclass(frozen=True)
class UniversePick:
    """One pick, normalised: ``classes`` in ASSET_CLASSES order (never empty;
    ``("crypto",)`` for the default), exactly one size, an optional history
    floor. Frozen so it compares by value inside ``universe_criteria``."""

    classes: tuple[str, ...]
    top_n: int | None = None
    top_fraction: float | None = None
    all: bool = False
    min_history: str | None = None

    @property
    def size(self) -> tuple[str, Any]:
        """``("top_n", 50)`` | ``("top_fraction", 0.5)`` | ``("all", True)``."""
        if self.top_n is not None:
            return ("top_n", self.top_n)
        if self.top_fraction is not None:
            return ("top_fraction", self.top_fraction)
        return ("all", True)

    @property
    def min_history_days(self) -> int | None:
        return None if self.min_history is None else min_history_days(self.min_history)


def min_history_days(value: str) -> int:
    """``"180d"`` → 180. Raises :class:`InvalidUniversePicks` otherwise."""
    if not isinstance(value, str) or not _MIN_HISTORY_RE.match(value):
        raise InvalidUniversePicks(_min_history_detail("Universe", value))
    return int(value[:-1])


def _min_history_hint(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    match = _MIN_HISTORY_HINT_RE.match(value)
    if not match:
        return None
    days = _MIN_HISTORY_UNIT_DAYS.get(match.group(2).lower())
    return None if days is None else f"{int(match.group(1)) * days}d"


def _min_history_detail(label: str, value: object) -> str:
    hint = _min_history_hint(value)
    did_you_mean = f'; did you mean "{hint}"?' if hint else "."
    return (
        f'{label} min_history must be a number of days ending in d, such as "180d" for six '
        f"months{did_you_mean} Got {declared_value_json(value)}."
    )


def _unknown_tag_detail(item: str) -> str:
    """The resolver's sentence (``market_identity.unknown_tag_detail``) for
    a plain tag word; the item is quoted as written, not ``repr``-ed, so the
    TS twin renders the same bytes."""
    hint = UNIVERSE_TAG_HINTS.get(item.strip().lower())
    did_you_mean = f"; did you mean '{hint}'?" if hint else "."
    return (
        f"Universe exclude_tags has '{item}', which is not a market tag{did_you_mean} {_VALID_TAGS}"
    )


def normalise_exclude_tags(value: object) -> tuple[str, ...] | None:
    """The one reading of a VALID ``exclude_tags``: ``None`` is absent
    (nothing excluded); a non-empty list of :data:`UNIVERSE_TAGS` members
    returns the unique members in ``UNIVERSE_TAGS`` order. Anything else,
    ``[]`` included (the ``asset_classes`` rule, and what the resolver
    refuses), raises :class:`InvalidUniverseTags`; a hint word is never
    accepted."""
    if value is None:
        return None
    if (
        not isinstance(value, (list, tuple))
        or not value
        or not all(isinstance(v, str) for v in value)
    ):
        raise InvalidUniverseTags(EXCLUDE_TAGS_SHAPE_DETAIL)
    for item in value:
        if item not in UNIVERSE_TAGS:
            raise InvalidUniverseTags(_unknown_tag_detail(item))
    chosen = set(value)
    return tuple(t for t in UNIVERSE_TAGS if t in chosen)


def exclude_tags_or_invalid(value: object) -> tuple[str, ...] | None | InvalidValue:
    """:func:`normalise_exclude_tags`, or an :class:`InvalidValue` carrying the
    raw value's canonical JSON. Never raises."""
    try:
        return normalise_exclude_tags(value)
    except InvalidUniverseTags:
        return InvalidValue(declared_value_json(value))


def uses_pick_fields(universe: object) -> bool:
    """Whether the declaration uses the picks model (any of
    :data:`PICK_MODEL_FIELDS` declared). False for every strategy stored
    before 2026-12-07, which is what keeps their seals and sources unchanged."""
    return any(_universe_field(universe, name) is not None for name in PICK_MODEL_FIELDS)


def _universe_field(universe: object, name: str) -> Any:
    if isinstance(universe, dict):
        return universe.get(name)
    return getattr(universe, name, None)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check_size_value(label: str, name: str, value: Any) -> Any:
    """The validated size value under ``name`` (``top_n`` → int ≥ 1,
    ``top_fraction`` → 0 < f ≤ 1, ``all`` → True)."""
    # JSON has no int/float split, so an integral float reads as its int in
    # both engines (the ``_number`` rule): ``top_n=3.0`` is 3, ``top_fraction=1.0`` is 1.
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if name == "top_n":
        if not _is_int(value) or value < 1:
            raise InvalidUniversePicks(
                f"{label} top_n must be a whole number of 1 or more, got {declared_value_json(value)}."
            )
        return value
    if name == "top_fraction":
        if not _is_number(value) or value != value or not (0 < value <= 1):
            raise InvalidUniversePicks(
                f"{label} top_fraction must be a number above 0 and at most 1 (0.5 is the top "
                f"half), got {declared_value_json(value)}."
            )
        return value
    if value is not True:
        raise InvalidUniversePicks(
            f"{label} all must be True (every market of the class); leave it out otherwise."
        )
    return True


def _check_min_history(label: str, value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not _MIN_HISTORY_RE.match(value):
        raise InvalidUniversePicks(_min_history_detail(label, value))
    return value


def _pick_classes(label: str, value: object) -> tuple[str, ...]:
    """A pick's ``classes``, normalised (crypto alone stays ``("crypto",)``).
    The flat form (``label == "Universe"``) keeps ``asset_classes``' own
    detail verbatim; a listed pick's detail names ``Universe pick N classes``."""
    try:
        classes = normalise_asset_classes(value)
    except InvalidAssetClasses as e:
        detail = str(e)
        if label != "Universe":
            detail = detail.replace("Universe asset_classes", f"{label} classes", 1)
        raise InvalidUniversePicks(detail) from None
    return (CRYPTO_CLASS,) if classes is None else classes


def _one_size(label: str, fields: dict[str, Any], *, flat: bool) -> tuple[str, Any] | None:
    """The one declared size of ``fields`` (name, validated value); None when
    none is declared. Two or more raise."""
    declared = [name for name in PICK_SIZE_FIELDS if fields.get(name) is not None]
    if len(declared) > 1:
        first, second = declared[0], declared[1]
        if flat:
            raise InvalidUniversePicks(
                f"Universe sets {first} and {second}; declare exactly one size: top_n, "
                "top_fraction or all."
            )
        raise InvalidUniversePicks(
            f"{label} sets {first} and {second}; a pick has exactly one size: top_n, "
            "top_fraction or all."
        )
    if not declared:
        return None
    name = declared[0]
    return name, _check_size_value(label, name, fields[name])


def _listed_picks(raw: object, universe: object) -> tuple[UniversePick, ...]:
    for name in FLAT_PICK_FIELDS:
        if _universe_field(universe, name) is not None:
            raise InvalidUniversePicks(
                f"Universe declares picks and also {name}; with picks, each pick carries its "
                f"own classes and size. Drop {name} or the picks."
            )
    if not isinstance(raw, (list, tuple)):
        raise InvalidUniversePicks(PICKS_SHAPE_DETAIL)
    if not raw:
        raise InvalidUniversePicks(PICKS_EMPTY_DETAIL)
    picks: list[UniversePick] = []
    seen: dict[str, int] = {}
    for index, item in enumerate(raw, start=1):
        label = f"Universe pick {index}"
        if not isinstance(item, dict):
            raise InvalidUniversePicks(
                f'{label} must be an object such as {{"classes": ["stocks"], "top_n": 10}}.'
            )
        for key in item:
            if key not in PICK_FIELDS:
                close = _closest_pick_field(str(key))
                did_you_mean = f"; did you mean '{close}'?" if close else "."
                raise InvalidUniversePicks(
                    f"{label} has '{key}', which is not a pick field{did_you_mean} Fields: "
                    f"{', '.join(PICK_FIELDS)}."
                )
        if item.get("classes") is None:
            raise InvalidUniversePicks(f'{label} needs classes, for example ["stocks"].')
        classes = _pick_classes(label, item["classes"])
        size = _one_size(label, item, flat=False)
        if size is None:
            raise InvalidUniversePicks(
                f"{label} ({', '.join(classes)}) has no size; set top_n, top_fraction or all."
            )
        min_history = _check_min_history(label, item.get("min_history"))
        for c in classes:
            if c in seen:
                raise InvalidUniversePicks(
                    f"{c} appears in two picks; a class belongs to one pick."
                )
            seen[c] = index
        picks.append(_make_pick(classes, size, min_history))
    return tuple(picks)


#: Words people type for a pick field. Suggestions only, never aliases.
PICK_FIELD_HINTS: dict[str, str] = {
    "class": "classes",
    "asset_class": "classes",
    "asset_classes": "classes",
    "n": "top_n",
    "count": "top_n",
    "fraction": "top_fraction",
    "top_percent": "top_fraction",
    "history": "min_history",
    "min_listing_age": "min_history",
}


def _levenshtein(a: str, b: str) -> int:
    """Plain edit distance — the did-you-mean both engines compute alike
    (``difflib`` has no TS twin)."""
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        current = [i]
        for j, cb in enumerate(b, start=1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def _closest_pick_field(key: str) -> str | None:
    lowered = key.strip().lower()
    hint = PICK_FIELD_HINTS.get(lowered)
    if hint:
        return hint
    for name in PICK_FIELDS:
        if _levenshtein(lowered, name) <= 2:
            return name
    return None


def _make_pick(
    classes: tuple[str, ...], size: tuple[str, Any], min_history: str | None
) -> UniversePick:
    name, value = size
    return UniversePick(
        classes=classes,
        top_n=value if name == "top_n" else None,
        top_fraction=value if name == "top_fraction" else None,
        all=name == "all",
        min_history=min_history,
    )


def _flat_pick(universe: object) -> tuple[UniversePick, ...]:
    uses_model = uses_pick_fields(universe)
    fields = {name: _universe_field(universe, name) for name in PICK_SIZE_FIELDS}
    classes = _pick_classes("Universe", _universe_field(universe, "asset_classes"))
    if not uses_model:
        # Today's flat form, read without re-judging it: the existing validator
        # rules own top_n's shape, and a quartile band alone is a selection
        # (Q-2417) — every market of the pool, cut by the band afterwards.
        top_n = fields["top_n"]
        if top_n is None:
            return (UniversePick(classes=classes, all=True),)
        return (UniversePick(classes=classes, top_n=top_n),)
    size = _one_size("Universe", fields, flat=True)
    min_history = _check_min_history("Universe", _universe_field(universe, "min_history"))
    if size is None:
        if _universe_field(universe, "volume_quartiles"):
            size = ("all", True)
        else:
            raise InvalidUniversePicks(top_volume_needs_size_detail())
    return (_make_pick(classes, size, min_history),)


#: The INVALID_UNIVERSE detail for a top_volume Universe with no size at all
#: (the validator's existing arm, now naming every size word).
TOP_VOLUME_NEEDS_SIZE_DETAIL = (
    "Universe mode='top_volume' requires a size: top_n, top_fraction, all, picks or "
    "volume_quartiles."
)
#: Main's words for the same arm, served while ``KEEL_UNIVERSE_PICKS`` is off
#: (Q-9335): prod never names a size word it refuses.
TOP_VOLUME_NEEDS_SIZE_DETAIL_HEAD = (
    "Universe mode='top_volume' requires 'top_n' or 'volume_quartiles' to be set."
)


def flat_top_n_detail(top_n: object) -> str | None:
    """INVALID_UNIVERSE's detail for a declared flat ``top_n`` that is not a
    whole number of 1 or more ("Universe top_n must be a whole number of 1 or
    more, got 200.5."), in the pick reading's own words (Q-9521); None when
    ``top_n`` is absent or a whole number of 1 or more (an integral float is
    its int, ``200.0`` is 200). The validator reads it for a declaration using
    no pick field (:func:`_flat_pick` leaves such a ``top_n`` unjudged so the
    flat form reads as main's, and nothing else judged it, so ``200.5``, ``0``
    and ``-3`` validated and reached the resolver), and its STALE_UNIVERSE
    count arm runs only on a ``top_n`` this accepts. Every other declared
    value is refused too (Q-9522): text, a numeric string included (``"10"``;
    no declaration field coerces text, and the seal, the cap and the resolver
    read only numbers), a bool, a list, a dict and a variable reference (the
    resolver copies ``top_n`` verbatim, so a variable could never run). Until
    Q-9522 those validated, and the count arm crashed on text. TS
    ``flatTopNDetail`` is its twin."""
    if top_n is None:
        return None
    try:
        _check_size_value("Universe", "top_n", top_n)
    except InvalidUniversePicks as e:
        return str(e)
    return None


def top_volume_needs_size_detail() -> str:
    """The no-size INVALID_UNIVERSE detail: the picks words while
    ``KEEL_UNIVERSE_PICKS`` is on, main's words while it is off (Q-9335)."""
    from pipeline_engine.universe_picks_switch import universe_picks_enabled

    return (
        TOP_VOLUME_NEEDS_SIZE_DETAIL
        if universe_picks_enabled()
        else TOP_VOLUME_NEEDS_SIZE_DETAIL_HEAD
    )


def universe_picks(universe: object) -> tuple[UniversePick, ...]:
    """THE reading of a top_volume declaration's picks, in canonical order
    (by first class in ASSET_CLASSES order).

    Always populated for a valid ``top_volume`` declaration: the flat form
    arrives as ONE pick (``("crypto",)`` when no classes are declared), so the
    resolver has one code path. ``()`` for any other mode. Raises
    :class:`InvalidUniversePicks` with the INVALID_UNIVERSE detail on the
    first rule of §3.2 the declaration breaks (the same detail the validator
    reports). Accepts a ``UniverseSpec``, a blob's ``universe`` dict or a
    graph universe dict.
    """
    if (_universe_field(universe, "mode") or "manual") != "top_volume":
        return ()
    raw = _universe_field(universe, "picks")
    picks = _flat_pick(universe) if raw is None else _listed_picks(raw, universe)
    if _universe_field(universe, "volume_quartiles") and any(
        p.top_fraction is not None for p in picks
    ):
        raise InvalidUniversePicks(QUARTILES_BESIDE_FRACTION_DETAIL)
    return tuple(sorted(picks, key=lambda p: ASSET_CLASSES.index(p.classes[0])))


def _pick_model_raw_json(universe: object) -> str:
    """The canonical JSON of every pick-model field as declared — what an
    invalid selection seals and compares as (the ``_floor`` precedent)."""
    return declared_value_json(
        {
            name: _universe_field(universe, name)
            for name in ("asset_classes", "top_n", *PICK_MODEL_FIELDS)
        }
    )


def universe_picks_or_invalid(universe: object) -> tuple[UniversePick, ...] | InvalidValue:
    """:func:`universe_picks`, or an :class:`InvalidValue` carrying the raw
    pick-model fields' canonical JSON. Never raises: writers, the criteria
    and the seal use this form."""
    try:
        return universe_picks(universe)
    except (InvalidUniversePicks, InvalidAssetClasses):
        return InvalidValue(_pick_model_raw_json(universe))


def _declared_count(top_n: object) -> int | None:
    """A declared ``top_n`` as the number of markets it asks for: a whole
    number, or an integral float read as its int (the pick reading reads
    ``3.0`` as 3, and JS has one number type, so TS ``Number.isInteger``
    counts ``201.0`` too). None for anything else, a bool included. The flat
    ``top_n`` and every pick's ``top_n`` are counted by this one reading
    (Q-9519: a flat ``201.0`` passed the cap while ``201`` did not)."""
    if isinstance(top_n, float) and top_n.is_integer():
        top_n = int(top_n)
    return top_n if _is_int(top_n) else None


def _picks_top_n_total(picks: object) -> int | None:
    """The markets a ``picks`` list names by count: the sum of its picks'
    whole-number ``top_n`` (:func:`_declared_count`). None when no pick names
    a count. Read off the raw list, so a pick the reading refuses for another
    reason still counts here, in both engines (TS ``picksTopNTotal``)."""
    if not isinstance(picks, (list, tuple)):
        return None
    counts = []
    for pick in picks:
        top_n = _declared_count(pick.get("top_n") if isinstance(pick, dict) else None)
        if top_n is not None:
            counts.append(top_n)
    return sum(counts) if counts else None


def universe_over_cap(universe: object) -> tuple[str, int] | None:
    """THE reading of a Universe's DECLARED size against
    :data:`MAX_UNIVERSE_SYMBOLS` (Q-9494): ``(field, count)`` for the first of
    ``symbols`` (a list's entries as written), ``top_n`` (a whole number, an
    integral float as its int: :func:`_declared_count`), ``picks`` (the sum of
    its picks' ``top_n``, read the same way; ``all`` and ``top_fraction`` name
    no number) and ``resolved`` (the baked list) that asks for more, else None.
    The validator's UNIVERSE_TOO_LARGE and keel-api's run and deploy gate read
    this; TS ``universeOverCap`` is its twin. Accepts a ``UniverseSpec`` or a
    blob's ``universe`` dict."""
    symbols = _universe_field(universe, "symbols")
    resolved = _universe_field(universe, "resolved")
    sizes = (
        ("symbols", len(symbols) if isinstance(symbols, list) else None),
        ("top_n", _declared_count(_universe_field(universe, "top_n"))),
        ("picks", _picks_top_n_total(_universe_field(universe, "picks"))),
        ("resolved", len(resolved) if isinstance(resolved, list) else None),
    )
    for field_name, count in sizes:
        if count is not None and count > MAX_UNIVERSE_SYMBOLS:
            return field_name, count
    return None


def universe_declared_classes(universe: object) -> tuple[str, ...] | None | InvalidValue:
    """The classes a top_volume declaration selects, flat or across every
    pick: the union in ASSET_CLASSES order, ``None`` for crypto alone (the
    default), an :class:`InvalidValue` when the classes or the picks are
    invalid. The member rule and the class-boundary warning read THIS, never
    ``asset_classes`` alone. For any other mode it is ``asset_classes``' own
    reading (the validator reports a non-crypto value there)."""
    classes = asset_classes_or_invalid(_universe_field(universe, "asset_classes"))
    if isinstance(classes, InvalidValue):
        return classes
    if (_universe_field(universe, "mode") or "manual") != "top_volume":
        return classes
    if _universe_field(universe, "picks") is None and not uses_pick_fields(universe):
        return classes
    picks = universe_picks_or_invalid(universe)
    if isinstance(picks, InvalidValue):
        return picks
    chosen = {c for p in picks for c in p.classes}
    union = tuple(c for c in ASSET_CLASSES if c in chosen)
    return None if union == (CRYPTO_CLASS,) else union


def canonical_pick(pick: UniversePick, *, print_order: bool = False) -> dict[str, Any]:
    """One pick as JSON data. Canonical (sorted keys: ``all``, ``classes``,
    ``min_history``, ``top_fraction``, ``top_n``) for the seal and the blob;
    ``print_order`` puts ``classes`` first, then the size, then
    ``min_history`` for the emitter. An integral ``top_fraction`` is an int
    (the ``_number`` rule), so Python and JS render it alike."""
    name, value = pick.size
    out: dict[str, Any] = {"classes": list(pick.classes), name: _declared_json_value(value)}
    if pick.min_history is not None:
        out["min_history"] = pick.min_history
    if print_order:
        return out
    return {k: out[k] for k in sorted(out)}


def canonical_picks(picks: Sequence[UniversePick]) -> list[dict[str, Any]]:
    """The picks as canonical JSON data, in canonical order."""
    ordered = sorted(picks, key=lambda p: ASSET_CLASSES.index(p.classes[0]))
    return [canonical_pick(p) for p in ordered]


def folds_flat(picks: Sequence[UniversePick]) -> bool:
    """Whether a selection is today's one flat ``top_n`` pick — one pick,
    sized by ``top_n``, no history floor — and so prints, seals and compares
    exactly as a declaration written before picks existed (rule 8)."""
    return len(picks) == 1 and picks[0].top_n is not None and picks[0].min_history is None


def universe_selection_to_emit(universe: object) -> list[tuple[str, Any]]:
    """The selection as a WRITER prints it, as ``[(name, value)]`` in print
    order (rule 2, the canonical round trip):

    - a declaration using none of the pick fields: ``asset_classes`` through
      :func:`asset_classes_to_emit` and nothing else here (``top_n`` prints
      with the other flat fields), so every stored source is byte-identical;
    - one pick: FLAT — ``asset_classes`` (unless crypto), its one size, then
      ``min_history``;
    - two or more picks: ``picks=[...]`` in canonical order with ``classes``
      first, then the size, then ``min_history`` in each, and no flat field;
    - an invalid selection: every pick field as declared, so the validator's
      finding points at what was written.

    The emitter prints these first (after ``market``) and skips the same
    names in its flat loop. ``json_safe`` is not needed: a valid selection is
    plain data, and an invalid one is passed as declared like the classes.
    """
    classes_raw = _universe_field(universe, "asset_classes")
    if _universe_field(universe, "picks") is None and not uses_pick_fields(universe):
        classes = asset_classes_to_emit(classes_raw)
        return [] if classes is None else [("asset_classes", classes)]
    picks = universe_picks_or_invalid(universe)
    if isinstance(picks, InvalidValue) or not picks:
        out: list[tuple[str, Any]] = []
        for name in ("asset_classes", "picks", "top_n", "top_fraction", "all", "min_history"):
            value = _universe_field(universe, name)
            if value is not None:
                out.append((name, value))
        return out
    if len(picks) == 1:
        pick = picks[0]
        out = []
        if pick.classes != (CRYPTO_CLASS,):
            out.append(("asset_classes", list(pick.classes)))
        name, value = pick.size
        out.append((name, value))
        if pick.min_history is not None:
            out.append(("min_history", pick.min_history))
        return out
    return [("picks", [canonical_pick(p, print_order=True) for p in picks])]


def universe_blob_selection(universe: object) -> list[tuple[str, Any]]:
    """The pick-model fields as the compiled blob carries them (``dsl/resolver``):
    the canonical form of :func:`universe_selection_to_emit` minus
    ``asset_classes`` (the blob writes it through ``asset_classes_to_emit``
    already) and minus ``top_n`` when it is the one flat size (the blob writes
    it already), plus ``exclude_tags``. JSON-safe: an invalid value is passed
    as declared with a variable reference as ``{"$ref": name}``. Empty for a
    declaration without pick fields, so every existing blob is byte-identical.
    """
    out: list[tuple[str, Any]] = []
    if _universe_field(universe, "picks") is not None or uses_pick_fields(universe):
        picks = universe_picks_or_invalid(universe)
        if isinstance(picks, InvalidValue) or not picks:
            for name in PICK_MODEL_FIELDS:
                value = _universe_field(universe, name)
                if value is not None:
                    out.append((name, _declared_json_value(value)))
        elif len(picks) == 1:
            # The list spelling of one pick (``picks=[{...}]``) carries its
            # classes and top_n nowhere else; the flat spelling wrote them.
            pick = picks[0]
            declared_classes = asset_classes_or_invalid(_universe_field(universe, "asset_classes"))
            if pick.classes != (CRYPTO_CLASS,) and declared_classes is None:
                out.append(("asset_classes", list(pick.classes)))
            name, value = pick.size
            if name != "top_n" or _universe_field(universe, "top_n") is None:
                out.append((name, _declared_json_value(value)))
            if pick.min_history is not None:
                out.append(("min_history", pick.min_history))
        else:
            out.append(("picks", canonical_picks(picks)))
    tags = exclude_tags_to_emit(_universe_field(universe, "exclude_tags"))
    if tags is not None:
        out.append(("exclude_tags", _declared_json_value(tags)))
    return out


def exclude_tags_to_emit(value: object) -> Any:
    """What a WRITER emits for ``exclude_tags``: nothing (``None``) for
    absent, the normalised list when valid, the value as declared when
    invalid, ``[]`` included (the validator reports it)."""
    tags = exclude_tags_or_invalid(value)
    if isinstance(tags, InvalidValue):
        return value
    return None if tags is None else list(tags)


#: The data-loader parameters the loader half of UNSUPPORTED_MARKET judges,
#: by FIELD (never by class): every data loader whose signature declares one
#: is checked on its static value.
LOADER_MARKET_FIELDS: tuple[str, ...] = ("market_type", "dex_name", "exchange", "source")

#: Every field UNSUPPORTED_MARKET judges → (its supported values, whether
#: ``None`` is the field's own default — "not declared" — and so supported,
#: whether its refusal is "not supported yet"). ``market`` / ``market_type``
#: default to None (perp). ``dex_name`` / ``exchange`` / ``source`` default to
#: a supported string, so an explicit ``None`` is a declaration ("every dex",
#: "no venue") and is refused; an OMITTED loader field never arrives here as
#: None — the validator reads the registered default.
_MARKET_FIELDS: dict[str, tuple[tuple[str, ...], bool, bool]] = {
    "market": (SUPPORTED_MARKETS, True, False),
    "market_type": (SUPPORTED_MARKETS, True, False),
    "dex_name": (SUPPORTED_DEXES, False, True),
    "exchange": (SUPPORTED_EXCHANGES, False, True),
    "source": (SUPPORTED_EXCHANGES, False, True),
}


def unsupported_market_params(value: object, *, field: str = "market") -> dict[str, str] | None:
    """The ``UNSUPPORTED_MARKET`` template params for a declared market, dex
    or venue, or None when it is supported.

    ``value`` is ``Universe.market`` (``field="market"``) or one of a data
    loader's :data:`LOADER_MARKET_FIELDS`. For the two market fields ``None``
    is "not declared" — the default, perp — and is supported; every other
    value, the empty string included, must be in :data:`SUPPORTED_MARKETS`.
    ``dex_name`` must be in :data:`SUPPORTED_DEXES` and ``exchange`` /
    ``source`` in :data:`SUPPORTED_EXCHANGES`, ``None`` included; their
    sentence says "not supported yet" (Q-2414 / Q-2415).
    """
    supported, none_is_default, not_yet = _MARKET_FIELDS[field]
    if value is None and none_is_default:
        return None
    if isinstance(value, str) and value in supported:
        return None
    rendered = json.dumps(value, ensure_ascii=False) if isinstance(value, str) else repr(value)
    if not_yet:
        return {
            "field": field,
            "value": rendered,
            "yet": " yet",
            "scope": "native Hyperliquid perpetuals",
            "supported": json.dumps(supported[0]),
            "valid_note": "",
        }
    valid_note = (
        "" if value in VENUE_MARKETS_NOT_SUPPORTED else f" Valid: {', '.join(SUPPORTED_MARKETS)}."
    )
    return {
        "field": field,
        "value": rendered,
        "yet": "",
        "scope": "Hyperliquid perpetuals",
        "supported": json.dumps(SUPPORTED_MARKETS[0]),
        "valid_note": valid_note,
    }


def unsupported_market_message(value: object, *, field: str = "market") -> str | None:
    """The one ``UNSUPPORTED_MARKET`` sentence (the catalog's template), or
    None when ``value`` is supported — e.g. ``market="spot" is not supported —
    Keel trades Hyperliquid perpetuals only. Remove market= or use
    market="perp".`` or ``dex_name="xyz" is not supported yet — Keel trades
    native Hyperliquid perpetuals only. Remove dex_name= or use
    dex_name="native".`` Surfaces outside the validator (the keel-api gates)
    render through here so they cannot word it differently."""
    params = unsupported_market_params(value, field=field)
    if params is None:
        return None
    from pipeline_engine.dsl.catalog import RULES

    return RULES["UNSUPPORTED_MARKET"].message_template.format(**params)


#: The Universe dollar-volume floor field (dollar-volume DV6b).
DOLLAR_VOLUME_FLOOR_FIELD = "min_trailing_dollar_volume"

#: Deprecated Universe field names → the field each is an alias of. An alias
#: has EXACTLY its replacement's meaning; it is accepted by every surface that
#: parses a declaration and emitted by none. The one alias today:
#: ``min_trailing_notional_proxy`` — named for the candle proxy it measured
#: before DV1 (2026-09-24) made the floor traded dollar volume.
UNIVERSE_FIELD_ALIASES: dict[str, str] = {
    "min_trailing_notional_proxy": DOLLAR_VOLUME_FLOOR_FIELD,
}


class AmbiguousUniverseFieldError(ValueError):
    """A declaration sets a field AND its deprecated alias — which one wins is
    not a question the platform answers (the validator reports it as
    ``INVALID_UNIVERSE``; the resolver refuses it)."""


def ambiguous_universe_fields(declaration: object) -> list[tuple[str, str]]:
    """Every ``(alias, replacement)`` pair BOTH set on ``declaration``.

    ``declaration`` is anything carrying the fields as attributes
    (``UniverseSpec``, keel-api's ``ResolveUniverseRequest``) or a ``dict``
    (the compiled blob's ``universe`` map, a graph's universe).
    """

    def _get(name: str) -> Any:
        if isinstance(declaration, dict):
            return declaration.get(name)
        return getattr(declaration, name, None)

    return [
        (alias, target)
        for alias, target in UNIVERSE_FIELD_ALIASES.items()
        if _get(alias) is not None and _get(target) is not None
    ]


def dollar_volume_floor(declaration: object) -> float | None:
    """The declared dollar-volume floor, whichever name declared it.

    The ONE reader of the floor: ``min_trailing_dollar_volume``, or its
    deprecated alias ``min_trailing_notional_proxy`` (same meaning). Works on
    an attribute carrier or a ``dict`` (see :func:`ambiguous_universe_fields`).

    Raises:
        AmbiguousUniverseFieldError: both names are set. Never silently
            picks one — the validator reports this before any reader runs.
    """
    if ambiguous_universe_fields(declaration):
        raise AmbiguousUniverseFieldError(
            "Universe declares both min_trailing_dollar_volume and its deprecated "
            "alias min_trailing_notional_proxy — set only min_trailing_dollar_volume."
        )
    if isinstance(declaration, dict):
        new = declaration.get(DOLLAR_VOLUME_FLOOR_FIELD)
        old = declaration.get("min_trailing_notional_proxy")
    else:
        new = getattr(declaration, DOLLAR_VOLUME_FLOOR_FIELD, None)
        old = getattr(declaration, "min_trailing_notional_proxy", None)
    return new if new is not None else old


def dollar_volume_floor_to_emit(universe: UniverseSpec) -> list[tuple[str, Any]]:
    """The floor as a WRITER emits it: ``[(name, value)]``, possibly empty.

    A declared alias is written under its replacement's name (DV6b: every
    writer emits ``min_trailing_dollar_volume``). A declaration carrying BOTH
    names is emitted as written — rewriting it would pick a winner and hide
    the ambiguity the validator exists to report.
    """
    new = universe.min_trailing_dollar_volume
    old = universe.min_trailing_notional_proxy
    if new is not None and old is not None:
        return [(DOLLAR_VOLUME_FLOOR_FIELD, new), ("min_trailing_notional_proxy", old)]
    value = new if new is not None else old
    return [] if value is None else [(DOLLAR_VOLUME_FLOOR_FIELD, value)]


#: UniverseSpec fields that are the RESULT of a resolution, not its inputs:
#: the list, the instant it answers for, and the venue leverage map read
#: alongside it. They answer the criteria they were resolved for and no other.
UNIVERSE_RESOLUTION_FIELDS: frozenset[str] = frozenset(
    {"resolved", "resolved_at", "max_leverages", "resolution"}
)

#: UniverseSpec fields that are positional render metadata, never identity
#: (Q-1697: "the span is positional metadata for rendering a caret, never
#: identity"). The parse POSITION of the call moves with any edit above it.
UNIVERSE_POSITIONAL_FIELDS: frozenset[str] = frozenset({"location"})


def universe_criteria(universe: UniverseSpec) -> tuple:
    """The declaration's selection criteria as a comparable tuple — THE one
    "are these the same universe criteria?" owner (Q-2435).

    Every ``UniverseSpec`` field EXCEPT the resolution outputs
    (:data:`UNIVERSE_RESOLUTION_FIELDS`) and the parse position
    (:data:`UNIVERSE_POSITIONAL_FIELDS`). Derived from the dataclass, so a
    field added to ``UniverseSpec`` is compared by default (the fail-safe
    direction: an unknown field reads as "changed", which re-resolves); the
    spec test pins every field's classification so a new one is a decision.

    Three callers share it, so they cannot disagree: keel-api's PRIOR pin
    (an unchanged re-save keeps HEAD's resolution), keel-api's carried-list
    backstop (HEAD's list under different criteria is re-resolved), and
    :func:`universe_spec_with_declared_state` (both ``universe_set`` twins
    carry the resolution only when the criteria are unchanged).

    ``location`` is excluded because a comment line added above the Universe
    moved it and, with it, the whole tuple: the PRIOR pin then declined and an
    unrelated edit re-resolved the universe (measured in prod, 2026-09-21), and
    the constructor (which builds a spec with no location) could never equal a
    parsed declaration.

    A deprecated alias and its replacement are ONE criterion (DV6b): a re-save
    whose only change is the writer renaming the floor resolves identically.
    Both declared stays two entries — ambiguous is never "equal" to either
    spelling.
    """

    def _freeze(value: Any) -> Any:
        if isinstance(value, dict):
            return tuple(sorted((k, _freeze(v)) for k, v in value.items()))
        if isinstance(value, (list, tuple)):
            return tuple(_freeze(v) for v in value)
        return value

    from dataclasses import fields as _fields

    excluded = UNIVERSE_RESOLUTION_FIELDS | UNIVERSE_POSITIONAL_FIELDS
    values = {
        f.name: getattr(universe, f.name) for f in _fields(universe) if f.name not in excluded
    }
    for alias, target in UNIVERSE_FIELD_ALIASES.items():
        if values.get(target) is None and values.get(alias) is not None:
            values[target], values[alias] = values[alias], None
    # Asset classes compare as read (S01 §5.7): absent, ["crypto"] and
    # ["crypto", "crypto"] are one criterion, order never matters, and an
    # invalid value is its own InvalidValue, never equal to a valid spelling.
    if "asset_classes" in values:
        values["asset_classes"] = asset_classes_or_invalid(values["asset_classes"])
    from pipeline_engine.universe_picks_switch import (
        PICK_MODEL_FIELD_NAMES,
        declared_pick_fields,
        universe_picks_enabled,
    )

    if not universe_picks_enabled():
        # KEEL_UNIVERSE_PICKS off (Q-9335): main's reading, tuple for tuple
        # (universe_picks_switch_off_test pins it to release-v1.215's). A pick
        # field is refused at the API while off, so a declaration main accepts
        # sets none and the five are left out; one that sets any keeps it as
        # declared, so it can only ever read as changed (the re-resolving side).
        declared = set(declared_pick_fields(universe))
        return tuple(
            (name, _freeze(value))
            for name, value in values.items()
            if name not in PICK_MODEL_FIELD_NAMES or name in declared
        )
    # The selection compares as READ (UNIVERSE-DESIGN §3.2): a top_volume
    # declaration folds classes, size and floor into the one canonical
    # ``picks`` reading, so the flat spelling of one pick and ``picks=[one]``
    # are one criterion and a hand-written order of two picks is no change.
    # The tuple is only ever compared with another tuple from this function,
    # never stored, so folding today's flat form too changes no verdict: two
    # declarations that were equal field by field read as the same pick.
    if universe.mode == "top_volume":
        values["picks"] = universe_picks_or_invalid(universe)
        for name in ("asset_classes", "top_n", "all", "top_fraction", "min_history"):
            values[name] = None
    if "exclude_tags" in values:
        values["exclude_tags"] = exclude_tags_or_invalid(values["exclude_tags"])
    return tuple((name, _freeze(value)) for name, value in values.items())


def universe_spec_with_declared_state(
    existing: UniverseSpec | None,
    *,
    mode: str,
    market: str = "perp",
    symbols: list[str] | None = None,
    categories: list[str] | None = None,
    top_n: int | None = None,
    exclusions: list[str] | None = None,
    inclusions: list[str] | None = None,
    lookback: str | None = None,
    volume_quartiles: list[str] | None = None,
    min_trailing_dollar_volume: float | None = None,
    asset_classes: list[str] | None = None,
    picks: list[dict[str, Any]] | None = None,
    all: bool | None = None,
    top_fraction: float | None = None,
    min_history: str | None = None,
    exclude_tags: list[str] | None = None,
) -> UniverseSpec:
    """The replacement Universe for a CRITERIA edit — carrying what it is not editing.

    A ``universe set`` writes criteria. Everything else the declaration
    carries is STATE the caller said nothing about, and rebuilding the spec
    from the call's arguments alone deletes it silently:

    - ``groups`` — hand-authored symbol groups; ALWAYS carried;
    - ``min_trailing_dollar_volume`` — the dollar-liquidity floor, so the NEXT
      resolve silently returns a different universe; carried unless replaced;
    - ``resolved`` / ``resolved_at`` / ``max_leverages`` — the RESOLUTION.
      Carried only when the call leaves the criteria as declared
      (:func:`universe_criteria` equal): an edit that changes nothing must
      not un-resolve the strategy (``UNRESOLVED_UNIVERSE`` at the next
      submit, naming nothing the user did — audit 04 U-18).

    When the criteria DID change, the resolution is written as None (Q-2435).
    The old list answers the old criteria: carried, the save stored it
    verbatim, so "exclude BTC" still traded BTC and a switch to the "defi"
    category ran the previous top-20 under the new label. Every save resolves
    a Universe that carries no list (keel-api's bake, Q-1504), so dropping it
    costs nothing; the SDK's default ``universe_set`` resolves in the same
    call. Until 2026-10-03 a separate ``universe_resolve`` step followed every
    ``universe_set`` and replaced the carried list; Q-2283 removed that step,
    which is what turned the carry into a defect.

    Both ``universe_set`` implementations build their spec here (the rich
    ``pipeline_engine.mcp.tools`` one and the SDK's lightweight
    ``keel.tools.local`` twin, which reaches it through the vendored
    ``pipeline_engine.dsl`` subset), so the two cannot drift again: audit 04
    U-18 found the rich one dropping the floor and the leverage map, and the
    SDK one dropping those PLUS ``resolved``/``resolved_at``/``groups``.

    The floor is the one carried field with an argument: passing it REPLACES
    the declared value, omitting it KEEPS it. Criteria arguments are always
    written as given — including None, which is how a criterion is cleared.
    This is a WRITER: a floor carried from the deprecated alias
    ``min_trailing_notional_proxy`` is written as ``min_trailing_dollar_volume``
    (same meaning, DV6b). A declaration carrying both names is ambiguous and
    raises :class:`AmbiguousUniverseFieldError` unless the call replaces the
    floor.

    ``asset_classes`` is carried like the floor (S01 §5.7, CS-39): passing it
    REPLACES the declared value, omitting it KEEPS it, so a ``universe_set``
    that changes ``top_n`` on a stocks universe keeps it stocks. Clearing is
    an explicit ``["crypto"]``, which normalises to absent and is not
    printed. The carry applies only when the call's ``mode`` is
    ``top_volume``: classes apply to top-volume only, and carrying them into
    a manual or category declaration would make it INVALID_UNIVERSE. The
    value is copied as declared, an invalid one included, so validation
    still reports it.

    The picks model (UNIVERSE-DESIGN §3.2, 2026-12-07; top_volume only):
    ``picks``, ``top_n``, ``top_fraction`` and ``all`` are the SIZE and are
    written as given, like ``top_n`` always was — a call that passes ``picks``
    carries none of the existing flat classes (each pick names its own), and a call that passes
    none of them clears the size exactly as ``top_n=None`` did. ``min_history``
    and ``exclude_tags`` are carried like the floor: passing REPLACES, omitting
    KEEPS — ``min_history`` only from a flat declaration (inside ``picks`` it
    travels with its pick), and both only into a top_volume declaration.
    ``exclude_tags=[]`` CLEARS the tags (the declaration then carries none):
    an empty list is not a value a Universe may declare (INVALID_UNIVERSE,
    as the resolver refuses it), so the call's "no tags" is written as absent.
    """
    flat_existing = existing is not None and existing.picks is None
    if mode == "top_volume":
        declared_classes = (
            asset_classes
            if asset_classes is not None
            else (existing.asset_classes if flat_existing else None)
        )
        if picks is not None:
            # Each pick names its own classes, so the existing flat classes
            # are never carried beside picks; classes the CALL passes beside
            # picks are written as given and validation names the pair
            # (rule 2: never a silent winner).
            declared_classes = asset_classes
        declared_min_history = (
            min_history
            if min_history is not None
            else (existing.min_history if flat_existing and picks is None else None)
        )
        if exclude_tags is None:
            declared_tags = existing.exclude_tags if existing is not None else None
        elif isinstance(exclude_tags, (list, tuple)) and not exclude_tags:
            declared_tags = None  # "no tags": cleared, never declared empty
        else:
            declared_tags = exclude_tags
    else:
        declared_classes = None
        declared_min_history = None
        declared_tags = None
        picks = all = top_fraction = None
    candidate = UniverseSpec(
        mode=mode,
        market=market,
        symbols=symbols,
        categories=categories,
        top_n=top_n,
        exclusions=exclusions,
        inclusions=inclusions,
        lookback=lookback,
        volume_quartiles=volume_quartiles,
        min_trailing_dollar_volume=(
            min_trailing_dollar_volume
            if min_trailing_dollar_volume is not None
            else (dollar_volume_floor(existing) if existing else None)
        ),
        asset_classes=declared_classes,
        picks=picks,
        all=all,
        top_fraction=top_fraction,
        min_history=declared_min_history,
        exclude_tags=declared_tags,
        groups=existing.groups if existing else None,
    )
    if existing is not None and universe_criteria(candidate) == universe_criteria(existing):
        candidate.resolved = existing.resolved
        candidate.resolved_at = existing.resolved_at
        candidate.max_leverages = existing.max_leverages
        # The seal travels with the resolution it vouches for (Q-2434); when
        # the criteria changed it is dropped with the list.
        candidate.resolution = existing.resolution
    return candidate


@dataclass
class ExecutionSpec:
    """Top-level Execution declaration — how target weights translate into trades.

    ``explicit`` records which params the author actually set — keys present
    in the ``Execution(...)`` call (parser) or in the graph's execution dict
    (``graph_to_spec``). The other fields are back-filled registry defaults,
    indistinguishable from user input by value alone; ``explicit`` is what
    lets the emit policy (``execution_params_to_emit``) keep exactly what the
    user wrote instead of silently dropping mode-irrelevant params (B6).
    Programmatic constructors that want their params emitted must populate
    ``explicit`` — an empty set emits only ``always_emit`` params.
    """

    rebalance: str = "every_bar"
    on_change_tolerance: float = 1e-8
    buffer_threshold: float | None = None
    buffer_mode: str = "relative"
    rebalance_method: str = "to_center"
    min_trade_size: float = 0.0
    location: SourceLocation | None = None
    explicit: frozenset[str] = frozenset()


# ── Canonical metadata for Execution params ──────────────────────────────
# Single source of truth. Emitters, validators, UI, and consumers all
# derive their behavior from this registry. To add a param: add the field
# to ExecutionSpec above, then add an entry here. Everything else adapts.

EXECUTION_PARAM_META: dict[str, dict] = {
    "rebalance": {
        "type": "select",
        "default": "every_bar",
        "options": ["every_bar", "on_change", "buffered"],
        "always_emit": True,
        "description": "When the engine trades. every_bar: every bar. on_change: only when weights change. buffered: only when positions drift outside a buffer band.",
    },
    "on_change_tolerance": {
        "type": "number",
        "default": 1e-8,
        # Numeric range (spec 02 T-15): min/max/step live HERE, the single
        # source of truth. The Python validator, the TS editor validator
        # (rules/declarations.ts via the generated execution_param_meta.json),
        # and keel-api's /components/metadata all derive their range checks
        # from these keys — the three hardcoded literal copies are deleted.
        #
        # Shape since Q-2242 (param-domains plan, frozen format): `min`/`max`
        # are HARD limits, either may be absent (unbounded), `min_exclusive`
        # / `max_exclusive` only present when true, `typical` is guidance
        # (the old [min, max]) that no validator reads. spec 02 §Execution:
        # the consumers (nb/simulation.py:207 skip when |dw| < tol;
        # eval-worker handler admit when |dw| >= tol) have no upper limit and
        # tol=0 means "every change trades" — a valid, documented setting.
        "min": 0.0,
        "typical": [1e-12, 1e-4],
        "modes": ["on_change"],
        "description": "Weight changes smaller than this are ignored. Default 1e-8 filters floating-point noise.",
    },
    "buffer_threshold": {
        "type": "number",
        "default": None,
        # Hard range (0, inf) since Q-2242 — spec 02 §Execution: no consumer
        # has a numerical floor or ceiling (Q-0636 already found the band
        # math has none; a tiny band degenerates toward every_bar), and
        # brokers/base.py:282 treats threshold <= 0 as "buffer DISABLED",
        # which is why 0 itself is excluded — a buffered mode with no buffer
        # is a configuration error, not a band. The old [0.001, 0.5] (a
        # daily-frequency sanity rail) is now the typical guidance range.
        "min": 0.0,
        "min_exclusive": True,
        "typical": [0.001, 0.5],
        "step": 0.001,
        "modes": ["buffered"],
        "required_for": ["buffered"],
        "description": "Width of the no-trade buffer band. Fraction of target (relative), portfolio value (absolute), or trailing mean |target weight| (reference). Typical: 0.05-0.30 daily; cost-referenced intraday bands may need 0.001-0.01.",
    },
    "buffer_mode": {
        "type": "select",
        "default": "relative",
        "options": ["relative", "absolute", "reference"],
        "modes": ["buffered"],
        "description": "How the buffer band is computed. relative: fraction of target position size. absolute: fraction of portfolio value. reference: fraction of the asset's trailing 30-day mean |target weight| — proportional tolerance that does not pinch to zero as a signal decays.",
    },
    "rebalance_method": {
        "type": "select",
        "default": "to_center",
        "options": ["to_edge", "to_center"],
        "modes": ["buffered"],
        "description": "When position breaches the buffer: to_edge trades minimum to nearest band edge (20-40% less turnover). to_center trades all the way to target.",
    },
    "min_trade_size": {
        "type": "number",
        "default": 0.0,
        # Hard [0, inf) since Q-2242 — spec 02 §Execution: brokers/base.py:283
        # `weight_floored = min_trade_size > 0` (0 = disabled, documented); a
        # floor above 0.1 of portfolio weight is unusual but not invalid.
        "min": 0.0,
        "typical": [0.0, 0.1],
        "step": 0.001,
        "description": "Minimum trade size as portfolio weight fraction. Trades smaller than this are skipped. 0 = disabled.",
    },
}


def execution_params_to_emit(execution: ExecutionSpec) -> list[tuple[str, Any]]:
    """THE single Execution emit-inclusion policy (B6 fix) — both serializers use it.

    Returns ``(param_name, value)`` pairs in ``EXECUTION_PARAM_META`` order.
    A param is emitted iff:

    - it is flagged ``always_emit`` (``rebalance``), OR it is in
      ``execution.explicit`` (the user set it), AND
    - its value is not ``None`` (``None`` means unset — it is also not
      representable in the graph dict, where JSON ``null`` and absent are
      both read as "not set" by the TS emitter).

    ``spec_to_dsl`` renders this list as ``Execution(...)`` args and
    ``spec_to_graph`` dict-ifies the *same* list, so one save can never again
    persist a DSL and a graph that disagree about the Execution param set
    (final report B6: ``spec_to_dsl`` dropped set-but-mode-irrelevant params
    that ``spec_to_graph`` kept). Mode-irrelevant explicit params are KEPT —
    the validator's ``IRRELEVANT_EXECUTION_PARAM`` advisory informs instead
    of the emitter deleting user data.
    """
    out: list[tuple[str, Any]] = []
    for param_name, meta in EXECUTION_PARAM_META.items():
        if not meta.get("always_emit") and param_name not in execution.explicit:
            continue
        val = getattr(execution, param_name)
        if val is None:
            continue
        out.append((param_name, val))
    return out


# Derived constants (use these instead of hardcoding param names)
EXECUTION_PARAM_NAMES: set[str] = set(EXECUTION_PARAM_META.keys())
EXECUTION_VALID_REBALANCE: set[str] = set(EXECUTION_PARAM_META["rebalance"]["options"])
EXECUTION_VALID_BUFFER_MODE: set[str] = set(EXECUTION_PARAM_META["buffer_mode"]["options"])
EXECUTION_VALID_REBALANCE_METHOD: set[str] = set(
    EXECUTION_PARAM_META["rebalance_method"]["options"]
)


OUTPUT_ROLES: tuple[str, ...] = ("signal", "filter", "universe", "event", "regime")
OUTPUTS_MAX: int = 3
OUTPUT_NAME_PATTERN: str = r"^[A-Za-z_][A-Za-z0-9_]{0,63}$"
OUTPUT_NAME_RESERVED: frozenset[str] = frozenset(
    {
        "constructor",
        "prototype",
        "toString",
        "hasOwnProperty",
        "valueOf",
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


def output_name_problems(slots: Sequence[str]) -> list[tuple[str, str]]:
    """Name violations in slot order: pattern, prefix, reserved, duplicate."""
    problems: list[tuple[str, str]] = []
    seen: dict[str, str] = {}
    reserved = {name.casefold() for name in OUTPUT_NAME_RESERVED}
    for name in slots:
        if re.fullmatch(OUTPUT_NAME_PATTERN, name) is None:
            problems.append(
                (
                    name,
                    f"Output name '{name}' must match [A-Za-z_][A-Za-z0-9_]* (at most 64 chars): it becomes a file name. Rename the Store and the output together.",
                )
            )
        if name.startswith("__"):
            problems.append(
                (
                    name,
                    f"Output name '{name}' may not start with '__': it becomes a key in the published manifest. Rename the Store and the output together.",
                )
            )
        folded = name.casefold()
        if folded in reserved:
            problems.append(
                (
                    name,
                    f"Output name '{name}' is reserved (a browser object key or a Windows device name). Rename the Store and the output together.",
                )
            )
        if folded in seen:
            first = seen[folded]
            message = (
                f"Outputs(slots=[...]) names '{name}' twice"
                if first == name
                else f"Outputs(slots=[...]) names '{first}' and '{name}', which are the same name ignoring case"
            )
            problems.append((name, message))
        seen.setdefault(folded, name)
    return problems


@dataclass
class OutputsSpec:
    """Top-level stored slots a screener persists, in declaration order."""

    slots: list[str]
    roles: dict[str, str] | None = None
    location: SourceLocation | None = None


class DeclarationConflictError(ValueError):
    """A programmatically constructed file declares Execution and Outputs."""

    code = "DECLARATION_CONFLICT"


@dataclass
class StrategyFile:
    """Top-level parsed strategy file."""

    metadata: dict[str, str]
    factories: list[FactoryDef]
    variables: list[VariableAssignment]
    pipeline: PipelineSpec
    globals_: GlobalsSpec | None = None
    universe: UniverseSpec | None = None
    execution: ExecutionSpec | None = None
    outputs: OutputsSpec | None = None
    uses: list[dict[str, Any]] = field(default_factory=list)


def file_kind(strategy: StrategyFile) -> str:
    """Outputs alone marks a screener; neither declaration is a strategy draft."""
    if strategy.outputs is not None and strategy.execution is not None:
        raise DeclarationConflictError("a file declares Execution(...) or Outputs(...), never both")
    return "screener" if strategy.outputs is not None else "strategy"


from pipeline_engine.dsl.use import UseSpec  # noqa: E402 — source locations defined above


# Union type for steps in a pipeline
StepSpec = (
    UseSpec
    | ComponentRef
    | ParallelSpec
    | PipelineSpec
    | VariableRef
    | SlotStoreSpec
    | SlotStoreValueSpec
    | SlotLoadSpec
    | SlotExtractSpec
    | FactoryCallSpec
)


__all__ = [
    "OutputsSpec",
    "OUTPUTS_MAX",
    "OUTPUT_ROLES",
    "OUTPUT_NAME_PATTERN",
    "OUTPUT_NAME_RESERVED",
    "output_name_problems",
    "DeclarationConflictError",
    "file_kind",
    "DOLLAR_VOLUME_FLOOR_FIELD",
    "LOADER_MARKET_FIELDS",
    "MISSING",
    "ASSET_CLASSES",
    "ASSET_CLASSES_MODE_DETAIL",
    "ASSET_CLASSES_SHAPE_DETAIL",
    "ASSET_CLASS_DISPLAY",
    "ASSET_CLASS_HINTS",
    "CRYPTO_CLASS",
    "RESOLVE_UNIVERSE_AGAIN",
    "SUPPORTED_BUILDER_DEXES",
    "SUPPORTED_DEXES",
    "SUPPORTED_EXCHANGES",
    "SUPPORTED_MARKETS",
    "UNIVERSE_FIELD_ALIASES",
    "UNIVERSE_POSITIONAL_FIELDS",
    "UNIVERSE_RESOLUTION_FIELDS",
    "VENUE_MARKETS_NOT_SUPPORTED",
    "AmbiguousUniverseFieldError",
    "InvalidAssetClasses",
    "InvalidValue",
    "ComponentRef",
    "ExecutionSpec",
    "FactoryCallSpec",
    "FactoryDef",
    "FactoryParam",
    "GlobalsSpec",
    "ParallelSpec",
    "PipelineSpec",
    "SlotLoadSpec",
    "SlotExtractSpec",
    "SlotStoreSpec",
    "SlotStoreValueSpec",
    "SourceLocation",
    "StepSpec",
    "StrategyFile",
    "UniverseSpec",
    "VariableAssignment",
    "VariableRef",
    "ambiguous_universe_fields",
    "asset_classes_or_invalid",
    "asset_classes_to_emit",
    "declared_value_json",
    "dollar_volume_floor",
    "dollar_volume_floor_to_emit",
    "execution_params_to_emit",
    "normalise_asset_classes",
    "universe_criteria",
    "universe_spec_with_declared_state",
    "unsupported_market_message",
    "unsupported_market_params",
]
