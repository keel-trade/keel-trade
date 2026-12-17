"""The ONE reading of "which symbols does this Universe trade" (Q-1147).

Every runtime and every submit-time guard used to read ``Universe.resolved``
and nothing else, while the write-time validators admitted a manual basket
with ``symbols`` and no ``resolved`` on the strength of a claim — "the
resolver derives resolved from symbols" — that described no code. This
module IS that code, held in one place so the resolver
(``dsl/resolver.py``), the backtest and eval workers, and keel-api's
``assert_universe_resolved`` cannot disagree again about what a declaration
means.

Rules, in order:

1. ``resolved`` present (non-None) → it is the answer, verbatim — including
   an explicit ``[]``, which means "resolved to zero assets" and stays a
   refusal (``EMPTY_UNIVERSE``) for every caller. Never widened here.
2. ``mode == "manual"`` with ``symbols`` and ``resolved`` absent → the typed
   basket: ``symbols`` minus ``exclusions`` plus ``inclusions``, de-duplicated
   in declaration order. No venue call — a manual basket names the traded set
   exactly, so there is nothing to resolve.
3. Anything else → ``None`` ("not resolved"): a criteria mode that has not
   been resolved yet, or a manual declaration with no symbols.

Accepts the DSL ``UniverseSpec`` and the compiled-blob ``universe`` dict
(``dsl/resolver.py`` persists the same keys), so one helper serves both the
parse-time and the blob-time readers.

Two readings since the member rule (hip3-markets S01 §5.9):
:func:`listed_universe_symbols` is the list the rules above give (what
compile injects, and what every identity, limit and count reader reads), and
:func:`effective_universe_symbols` is its MEMBERS, the list minus what the
member rule removes for an org with builder dexes active. With xyz off for the
org the two are the same list (S00 §3.1). :func:`apply_member_rule` narrows a
reconstructed pipeline's loaders to the members.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any


__all__ = [
    "SYMBOL_NOT_IN_CLASS",
    "TradedMarkets",
    "UniverseHasNoMembers",
    "apply_member_rule",
    "effective_universe_symbols",
    "is_builder_symbol",
    "listed_universe_symbols",
    "manual_basket",
    "member_rule_removals",
    "symbol_dex_name",
    "symbol_dex_vectors",
    "symbol_not_in_class_sentence",
    "traded_markets",
    "universe_class_exclusions",
    "universe_trades_nothing_reason",
    "write_symbol_dex_vectors",
]


def _field(universe: Any, name: str) -> Any:
    if isinstance(universe, dict):
        return universe.get(name)
    return getattr(universe, name, None)


def _symbol_list(raw: Any) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, (list, tuple)):
        raise ValueError(f"Universe symbol field must be a list, got {type(raw).__name__}")
    out: list[str] = []
    for item in raw:
        if not isinstance(item, str) or not item.strip():
            raise ValueError("Universe symbol lists must contain non-blank strings")
        out.append(item.strip())
    return out


def manual_basket(
    symbols: list[str] | tuple[str, ...] | None,
    exclusions: list[str] | tuple[str, ...] | None = None,
    inclusions: list[str] | tuple[str, ...] | None = None,
) -> list[str]:
    """``symbols`` minus ``exclusions`` plus ``inclusions``, order preserved,
    de-duplicated. The manual-mode basket rule, shared by the resolver's
    runtime fallback and keel-api's save-time bake so the stored
    ``resolved`` and the runtime reading are the same list."""
    excluded = set(_symbol_list(exclusions))
    out: list[str] = []
    seen: set[str] = set()
    for symbol in _symbol_list(symbols):
        if symbol in excluded or symbol in seen:
            continue
        seen.add(symbol)
        out.append(symbol)
    for symbol in _symbol_list(inclusions):
        if symbol in seen:
            continue
        seen.add(symbol)
        out.append(symbol)
    return out


def listed_universe_symbols(universe: Any) -> list[str] | None:
    """The symbols a Universe declaration LISTS, or ``None`` when it has no
    answer yet (see the module docstring for the three rules). This is the
    reading every runtime had before the member rule (S01 §5.9), renamed and
    unchanged: compile injects it into the loaders, and every identity,
    fingerprint, authoring, limit and count reader reads it, so none of their
    keys or verdicts moves for a stored strategy.

    ``universe`` is a ``UniverseSpec`` or the compiled-blob dict; ``None``
    (no declaration) returns ``None``.
    """
    if universe is None:
        return None
    resolved = _field(universe, "resolved")
    if resolved is not None:
        return _symbol_list(resolved)
    mode = _field(universe, "mode") or "manual"
    symbols = _field(universe, "symbols")
    if mode == "manual" and symbols:
        return manual_basket(
            symbols, _field(universe, "exclusions"), _field(universe, "inclusions")
        )
    return None


def effective_universe_symbols(
    universe: Any, *, active_builder_dexes: Sequence[str] = ()
) -> list[str] | None:
    """The MEMBERS of a Universe: the listed list minus what the member rule
    removes (S01 §5.9), or ``None`` when the declaration has no answer.

    The rule narrows only for an org with builder dexes active
    (``active_builder_dexes`` is ``db.venue_identity.active_builder_dexes(org)``
    or keel-api's async twin): with xyz off for the org, or with no argument,
    the members ARE the listed list, so every reader behaves as HEAD (S00
    §3.1, §3.5 E-2). A reader that decides which markets a run loads,
    reconciles or describes as traded reads this; every other reader reads
    :func:`listed_universe_symbols`.
    """
    listed = listed_universe_symbols(universe)
    if listed is None:
        return None
    removed = set(member_rule_removals(universe, active_builder_dexes=active_builder_dexes))
    if not removed:
        return listed
    return [symbol for symbol in listed if symbol not in removed]


def member_rule_removals(universe: Any, *, active_builder_dexes: Sequence[str]) -> list[str]:
    """What the member rule removes from the listed list for this org:
    :func:`universe_class_exclusions` when the org has builder dexes active,
    ``[]`` otherwise (S00 §3.1: with xyz off nothing narrows). For a reader
    that keeps its own HEAD reading of the list and subtracts these. Never
    raises on a declaration's contents."""
    if not active_builder_dexes:
        return []
    return universe_class_exclusions(universe)


#: The per-asset run note for a member the rule removed (S01 §6 row 18, §7).
#: S02 renders it beside the other per-asset notes; eval runs log it.
SYMBOL_NOT_IN_CLASS = "SYMBOL_NOT_IN_CLASS"


def symbol_not_in_class_sentence(symbol: str, universe: Any) -> str:
    """The ``SYMBOL_NOT_IN_CLASS`` sentence for one removed member (S01 §7),
    with the reason of the rule's arm that removed it."""
    from pipeline_engine.dsl.spec import InvalidValue, universe_declared_classes

    mode = _field(universe, "mode") or "manual"
    if mode == "manual":
        reason = (
            "this basket has no resolved list, so it trades native perps only until it is saved"
        )
    else:
        classes = universe_declared_classes(universe)
        if classes is None or isinstance(classes, InvalidValue) or is_builder_symbol(symbol):
            reason = "the universe has no asset class, so it trades crypto only"
        else:
            reason = "the universe's asset classes do not include crypto"
    return f"{symbol} is in this universe's list but was not traded: {reason}."


#: "Universe not resolved" — the sentence eval-worker refuses an empty or
#: absent listed list with today (``services/eval-worker/src/handler.py``).
#: Each worker keeps its own HEAD sentence for that case (S00 §3.1); this is
#: the function's answer for callers with no sentence of their own.
_NOT_RESOLVED_SENTENCE = (
    "Universe not resolved — cannot evaluate with empty asset list. "
    "Resolve the universe before deploying."
)


def universe_trades_nothing_reason(
    universe: Any, *, active_builder_dexes: Sequence[str] = ()
) -> str | None:
    """The one "nothing to trade" predicate (S01 §5.9): ``None`` when the
    members are non-empty; today's "Universe not resolved" sentence when the
    listed list is empty or absent; otherwise (a non-empty list whose every
    member the rule removed, only possible for an org with builder dexes
    active) the sentence eval-worker, backtest-worker and eval-shard all
    refuse with. Never raises on a declaration's contents."""
    from pipeline_engine.dsl.spec import RESOLVE_UNIVERSE_AGAIN

    try:
        listed = listed_universe_symbols(universe)
    except ValueError:
        listed = None
    if not listed:
        return _NOT_RESOLVED_SENTENCE
    removed = set(member_rule_removals(universe, active_builder_dexes=active_builder_dexes))
    if any(symbol not in removed for symbol in listed):
        return None
    return (
        "Every market in this universe's list is outside its asset class, so there is "
        f"nothing to trade. {RESOLVE_UNIVERSE_AGAIN}."
    )


class UniverseHasNoMembers(ValueError):
    """The member rule removed every listed member. :func:`apply_member_rule`
    raises it instead of writing ``symbols = []``, because a loader with no
    symbols falls into venue discovery (Q-1147) and loads everything."""


def apply_member_rule(
    pipeline: Any, universe: Any, *, active_builder_dexes: Sequence[str]
) -> tuple[str, ...]:
    """Narrow a RECONSTRUCTED pipeline's loaders to the members (S01 §5.9).

    Every data loader (nested pipelines and parallel branches included)
    whose ``symbols`` equal the listed list gets the members; a loader that
    names its own markets is left alone. The removed members are recorded on
    the pipeline as the runtime attribute ``class_excluded_`` (never
    serialised; S02 renders one ``SYMBOL_NOT_IN_CLASS`` note per member) and
    returned in list order. With nothing removed (every org with xyz off,
    every list with no member outside its class) it touches nothing and
    returns ``()``. When every member is removed it raises
    :class:`UniverseHasNoMembers` and writes nothing; the workers refuse
    first, through :func:`universe_trades_nothing_reason`.

    Compile is unchanged: the blob keeps the listed list, so this runs at
    every runtime reconstruction (``strategy_registry.loader``'s
    ``_from_compiled_backtest`` and ``_resolve_dsl_source``) and nowhere a
    pipeline is compiled, fingerprinted, validated or compared.
    """
    removed = member_rule_removals(universe, active_builder_dexes=active_builder_dexes)
    if not removed:
        return ()
    listed = listed_universe_symbols(universe) or []
    removed_set = set(removed)
    members = [symbol for symbol in listed if symbol not in removed_set]
    if not members:
        raise UniverseHasNoMembers(
            universe_trades_nothing_reason(universe, active_builder_dexes=active_builder_dexes)
        )
    from pipeline_engine.base.step import StepCategory
    from pipeline_engine.dsl.resolver import _walk_all_steps

    for step in _walk_all_steps(list(getattr(pipeline, "steps", None) or [])):
        if getattr(step, "category", None) != StepCategory.DATA_LOADER:
            continue
        if "symbols" not in getattr(type(step), "INFRA_PARAMS", set()):
            continue
        symbols = getattr(step, "symbols", None)
        if isinstance(symbols, (list, tuple)) and list(symbols) == listed:
            step.symbols = list(members)
    excluded = tuple(removed)
    pipeline.class_excluded_ = excluded
    return excluded


# ── Market identity and the crypto boundary (S01 §5.5, §5.9) ────────────────


# ── Market identity and the crypto boundary (S01 §5.5, §5.9) ────────────────


def symbol_dex_name(symbol: str) -> str | None:
    """The builder dex a symbol names: the DSL's pinned twin of
    ``db.queries.trading.instrument_dex_name`` (this module does not import
    libs/db). A bare symbol (``BTC``, ``kPEPE``) is native: ``None``.
    ``<dex>:<name>`` (``xyz:SP500``) names ``<dex>``. Anything else (an empty
    side, a second colon) is not a name the venue issues and raises
    ``ValueError``. The two are pinned by
    ``dsl/fixtures/symbol_dex_vectors.json``, which keel-app's
    ``symbolDexName`` reads too.
    """
    dex, sep, name = symbol.partition(":")
    if not sep:
        return None
    if not dex or not name or ":" in name:
        raise ValueError(f"symbol {symbol!r} is not a native or <dex>:<name> perp")
    return dex


#: The inputs of the cross-language vectors (S01 §5.5): native, a native
#: ticker with a lower-case prefix, a builder market, and the four shapes that
#: are not a venue name.
_SYMBOL_DEX_VECTOR_INPUTS: tuple[str, ...] = (
    "BTC",
    "kPEPE",
    "xyz:SP500",
    "xyz:",
    ":NVDA",
    "a:b:c",
    "",
)

SYMBOL_DEX_VECTORS_PATH = Path(__file__).parent / "dsl" / "fixtures" / "symbol_dex_vectors.json"


def symbol_dex_vectors() -> dict[str, Any]:
    """Each vector input with this module's answer: ``dex`` (or ``raises``)
    and ``is_builder``. keel-app's ``symbolDexName`` / ``isBuilderSymbol``
    must give the same answers and raise on the same inputs."""
    cases = []
    for symbol in _SYMBOL_DEX_VECTOR_INPUTS:
        try:
            case: dict[str, Any] = {"symbol": symbol, "dex": symbol_dex_name(symbol)}
        except ValueError:
            case = {"symbol": symbol, "raises": True}
        case["is_builder"] = is_builder_symbol(symbol)
        cases.append(case)
    return {
        "_comment": (
            "GENERATED by pipeline_engine.universe_symbols.write_symbol_dex_vectors "
            "(S01 §5.5). keel-app's symbolDexName must give every answer and raise on "
            "every input marked raises."
        ),
        "cases": cases,
    }


def write_symbol_dex_vectors(path: Path = SYMBOL_DEX_VECTORS_PATH) -> None:
    """Regenerate ``dsl/fixtures/symbol_dex_vectors.json``."""
    path.write_text(json.dumps(symbol_dex_vectors(), ensure_ascii=False, indent=2) + "\n")


def is_builder_symbol(symbol: object) -> bool:
    """True exactly when :func:`symbol_dex_name` names a dex. Never raises: a
    string that does not parse (``a:b:c``, ``:NVDA``) and a non-string are not
    builder-dex, so the member rule keeps them as today's runtime does."""
    if not isinstance(symbol, str):
        return False
    try:
        return symbol_dex_name(symbol) is not None
    except ValueError:
        return False


def universe_class_exclusions(universe: Any) -> list[str]:
    """The members of the listed list outside the declaration's side of the
    crypto boundary, in list order, de-duplicated (S01 §5.9 rules 1-4). Never
    raises on a declaration's contents.

    1. A manual basket with ``resolved``: nothing (HM-19, the list loads as
       written).
    2. A manual basket without ``resolved``: every builder-dex symbol of the
       typed basket (it trades native perps only until a save bakes it).
    3. A ``top_volume`` or ``category`` list, with a valid ``asset_classes``:
       a native member when the classes exclude crypto, a builder-dex member
       when they name no other class (absent classes are crypto).
    4. An invalid ``asset_classes``: nothing (an invalid value narrows
       nothing; the validator and the gates report it).

    A member named in ``inclusions`` is the author naming a market and is
    never excluded; a member that does not parse is not builder-dex. The
    validator's UNIVERSE_CLASS_EXCLUDED warning reads this function, so the
    warning and the runtime rule cannot disagree.
    """
    from pipeline_engine.dsl.spec import CRYPTO_CLASS, InvalidValue, universe_declared_classes

    if universe is None:
        return []
    # The classes the declaration selects, flat or across every pick
    # (UNIVERSE-DESIGN §3.2): a top_volume declaration with picks keeps the
    # natives when any pick names crypto and the builder members when any
    # pick names another class. Without picks this is asset_classes' own
    # reading, unchanged.
    classes = universe_declared_classes(universe)
    if isinstance(classes, InvalidValue):
        return []
    mode = _field(universe, "mode") or "manual"
    if mode == "manual":
        if _field(universe, "resolved") is not None:
            return []
        keep_native, keep_builder = True, False
    elif mode in ("top_volume", "category"):
        keep_native = classes is None or CRYPTO_CLASS in classes
        keep_builder = classes is not None and any(c != CRYPTO_CLASS for c in classes)
    else:
        return []
    try:
        listed = listed_universe_symbols(universe) or []
        named = set(_symbol_list(_field(universe, "inclusions")))
    except ValueError:
        return []
    out: list[str] = []
    for symbol in listed:
        if symbol in named or symbol in out:
            continue
        builder = is_builder_symbol(symbol)
        if (builder and not keep_builder) or (not builder and not keep_native):
            out.append(symbol)
    return out


# ── The markets a deploy trades (S01 §5.12, §6 row 17) ───────────────────────


@dataclass(frozen=True)
class TradedMarkets:
    """The markets a compiled strategy trades: its universe's members, then
    every data loader's own markets (S01 §5.12). The one answer to "does this
    deploy trade a builder-dex market", read by the live gate, S04b's consent
    trigger, HM-8's cap and S05's deploy preview."""

    #: ``effective_universe_symbols(blob["universe"])``: the listed list minus
    #: the member rule's removals for the org's active builder dexes.
    members: tuple[str, ...]
    #: Every loader's own ``symbols`` that differ from the listed list,
    #: deduplicated in walk order. A loader whose list IS the listed list
    #: contributes nothing beyond ``members`` (the rule narrows it at run time).
    loader_markets: tuple[str, ...]

    @property
    def all(self) -> tuple[str, ...]:
        """``members`` then ``loader_markets``, deduplicated."""
        return tuple(dict.fromkeys((*self.members, *self.loader_markets)))


def _blob_leaf_steps(steps: Any):
    """Every leaf step of a compiled blob's ``steps`` (nested pipelines and
    parallel branches included), the walk ``platform_auth.app_risk_limits``
    makes. Never raises on a malformed step: it is skipped."""
    if not isinstance(steps, (list, tuple)):
        return
    for step in steps:
        if not isinstance(step, Mapping):
            continue
        branches = step.get("branches")
        if isinstance(branches, Mapping):
            for branch in branches.values():
                inner = branch.get("steps") if isinstance(branch, Mapping) else branch
                yield from _blob_leaf_steps(inner)
            continue
        if step.get("class") == "Pipeline" and isinstance(step.get("steps"), (list, tuple)):
            yield from _blob_leaf_steps(step["steps"])
            continue
        yield step


def traded_markets(
    blob: Mapping[str, Any], *, active_builder_dexes: Sequence[str] = ()
) -> TradedMarkets:
    """The markets the compiled ``blob`` trades (S01 §5.12), for an org with
    ``active_builder_dexes`` active (the member rule's reading; ``()`` keeps
    the listed list, HEAD). Reads the blob dict, no database; never raises on
    a declaration's or a step's contents."""
    universe = blob.get("universe") if isinstance(blob, Mapping) else None
    try:
        listed = listed_universe_symbols(universe) or []
        members = (
            effective_universe_symbols(universe, active_builder_dexes=active_builder_dexes) or []
        )
    except ValueError:
        listed, members = [], []
    loader: list[str] = []
    steps = blob.get("steps") if isinstance(blob, Mapping) else None
    for step in _blob_leaf_steps(steps):
        if step.get("category") != "data_loader":
            continue
        parameters = step.get("parameters")
        symbols = parameters.get("symbols") if isinstance(parameters, Mapping) else None
        if not isinstance(symbols, (list, tuple)):
            continue
        own = [s for s in symbols if isinstance(s, str)]
        if own == listed:
            continue
        loader.extend(own)
    return TradedMarkets(
        members=tuple(dict.fromkeys(members)), loader_markets=tuple(dict.fromkeys(loader))
    )
