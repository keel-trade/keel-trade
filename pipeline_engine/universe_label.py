"""The ONE Universe label renderer (universe design §3.3, 2026-12-06).

Three surfaces say what a universe is — keel-api's ``label`` / ``running_text``
on ``POST /v1/universe/resolve`` and on every strategy response, the app's
Universe block and editor status line, and the chat and MCP cards — and
until this module each spelled its own words. Now one renderer owns them:

- :func:`universe_label` — the header ("Top 30 by volume · Crypto",
  "All stocks (107)", "Top half of commodities (4 of 9)",
  "Top 50 crypto + Top 10 stocks", "… + 2 named", "… · no leveraged ETFs");
- :func:`universe_running_text` — the same universe in a sentence ("the 30
  most traded crypto perps", "all 107 stocks", "the 20 most traded stocks
  listed at least six months").

Both read a DECLARATION (a ``UniverseSpec``, a graph or blob ``universe``
dict, or keel-api's request model: anything carrying the Universe fields as
attributes or keys) plus the COUNTS a resolve produced — ``resolved_count``,
``pick_counts`` (the resolver's per-pick numbers) and ``class_counts`` (the
resolved list by class). With no counts the words degrade honestly ("All
stocks", "Top half of commodities"): a number appears only when one was
measured, never a cap (the header's ``total`` was the cap until this batch,
lib MIN-5).

**The app's TypeScript renderer must match by fixture, not by a second copy
drifting**: :data:`FIXTURE_CASES` is rendered into
``universe_label_fixture.json`` beside this module and a byte-identical copy
under ``services/keel-app/src/components/strategy/universe/``; the TS test
reads the copy and asserts its own words against every case. Regenerate with
:func:`write_universe_label_fixture` after any change here, then run
``scripts/ci/prettier-pinned.sh --write`` on both paths (the pre-commit hook
owns the JSON layout); the co-located test refuses a stale committed fixture.

Quick Start:
    >>> from pipeline_engine.universe_label import universe_label
    >>> universe_label({"mode": "top_volume", "top_n": 30})
    'Top 30 by volume · Crypto'
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pipeline_engine.dsl.spec import ASSET_CLASS_DISPLAY, ASSET_CLASSES, CRYPTO_CLASS
from pipeline_engine.universe_picks_switch import universe_picks_enabled


__all__ = [
    "FIXTURE_CASES",
    "FIXTURE_PATH",
    "KEEL_APP_FIXTURE_PATH",
    "TAG_LABEL_WORDS",
    "TAG_RUNNING_WORDS",
    "history_words",
    "render_fixture",
    "universe_label",
    "universe_running_text",
    "write_universe_label_fixture",
]

#: The committed fixture and its byte-identical keel-app copy.
FIXTURE_PATH = Path(__file__).with_name("universe_label_fixture.json")
KEEL_APP_FIXTURE_PATH = (
    Path(__file__).resolve().parents[2]
    / "services"
    / "keel-app"
    / "src"
    / "components"
    / "strategy"
    / "universe"
    / "universe-label.fixture.json"
)

#: The tag words in a label ("no leveraged ETFs") and in running text
#: ("excluding leveraged ETFs"): the DSL's ``UNIVERSE_TAG_DISPLAY`` and the
#: data side's (``db.queries.market_identity``), pinned equal by the
#: co-located test.
TAG_LABEL_WORDS: dict[str, str] = {
    "etf": "ETFs",
    "leveraged_etf": "leveraged ETFs",
    "inverse_etf": "inverse ETFs",
    "preipo": "pre-IPO names",
}
TAG_RUNNING_WORDS: dict[str, str] = dict(TAG_LABEL_WORDS)

_NUMBER_WORDS = {
    1: "one",
    2: "two",
    3: "three",
    4: "four",
    5: "five",
    6: "six",
    7: "seven",
    8: "eight",
    9: "nine",
    10: "ten",
    11: "eleven",
    12: "twelve",
}


# ── Reading the declaration ─────────────────────────────────────────────────────


def _get(declaration: Any, name: str) -> Any:
    if isinstance(declaration, Mapping):
        return declaration.get(name)
    return getattr(declaration, name, None)


def _classes(value: Any) -> tuple[str, ...]:
    """A declared class list in display order, crypto for absent; an unknown
    word is kept as typed (a label never refuses, the validator does)."""
    if not isinstance(value, (list, tuple)) or not value:
        return (CRYPTO_CLASS,)
    known = [c for c in ASSET_CLASSES if c in value]
    unknown = [str(c) for c in value if c not in ASSET_CLASSES]
    return tuple(known + unknown) or (CRYPTO_CLASS,)


def _picks(declaration: Any) -> list[dict[str, Any]]:
    """The declaration's picks as dicts ``{classes, top_n, top_fraction, all,
    min_history}``: ``picks`` when declared, else the flat fields as one pick
    (design §3.2 rule 2). A ``top_volume`` universe with no size at all (a
    quartile-only declaration) is one crypto pick with no size."""
    raw = _get(declaration, "picks")
    if isinstance(raw, (list, tuple)) and raw:
        out = []
        for pick in raw:
            pick = pick if isinstance(pick, Mapping) else {}
            out.append(
                {
                    "classes": _classes(pick.get("classes")),
                    "top_n": pick.get("top_n"),
                    "top_fraction": pick.get("top_fraction"),
                    "all": pick.get("all") is True,
                    "min_history": pick.get("min_history"),
                }
            )
        return out
    return [
        {
            "classes": _classes(_get(declaration, "asset_classes")),
            "top_n": _get(declaration, "top_n"),
            "top_fraction": _get(declaration, "top_fraction"),
            "all": _get(declaration, "all") is True,
            "min_history": _get(declaration, "min_history"),
        }
    ]


def _days(min_history: Any) -> int | None:
    if not isinstance(min_history, str):
        return None
    text = min_history.strip()
    if not text.endswith("d") or not text[:-1].isdigit() or int(text[:-1]) < 1:
        return None
    return int(text[:-1])


def history_words(days: int) -> str:
    """A history floor in words: whole months read as months (90d "3 months",
    180d "6 months"), whole years as years (365d "1 year"), else days. The
    resolver (``db.queries.universe_resolver.history_words``) carries the same
    rule for its refusal; the co-located test pins the two."""
    if days % 365 == 0:
        years = days // 365
        return f"{years} year" if years == 1 else f"{years} years"
    if days % 30 == 0:
        months = days // 30
        return f"{months} month" if months == 1 else f"{months} months"
    return f"{days} day" if days == 1 else f"{days} days"


def _history_sentence_words(days: int) -> str:
    """The floor as a sentence reads it: "six months", "one year", "45 days"."""
    words = history_words(days)
    number, unit = words.split(" ", 1)
    return f"{_NUMBER_WORDS.get(int(number), number)} {unit}"


def _display(cls: str) -> str:
    return ASSET_CLASS_DISPLAY.get(cls, cls)


def _running(cls: str) -> str:
    """A class in running text: lower-cased, except a name with a capital after
    its first letter (FX, Pre-IPO), which keeps its capitals (S05 §5.3.4; the
    app's ``classRunning``)."""
    display = _display(cls)
    return display if any(ch.isupper() for ch in display[1:]) else display.lower()


def _join_and(words: Sequence[str]) -> str:
    words = list(words)
    if len(words) <= 1:
        return "".join(words)
    if len(words) == 2:
        return f"{words[0]} and {words[1]}"
    return ", ".join(words[:-1]) + f" and {words[-1]}"


def _fraction_words(fraction: float) -> str:
    """ "half", "quarter", "three quarters", else "40%"."""
    if math.isclose(fraction, 0.5):
        return "half"
    if math.isclose(fraction, 0.25):
        return "quarter"
    if math.isclose(fraction, 0.75):
        return "three quarters"
    pct = fraction * 100
    return f"{int(round(pct))}%" if math.isclose(pct, round(pct)) else f"{pct:g}%"


def _count(
    pick_counts: Sequence[Mapping[str, Any]] | None, classes: Sequence[str], key: str
) -> int | None:
    """``key`` from the ``pick_counts`` row for the pick of ``classes``.

    Rows pair with picks by their ``classes`` (as a set), never by position:
    the resolver answers in canonical order (by first class) while a
    declaration may list its picks in any order, so "picks=[commodities,
    stocks]" against rows [stocks, commodities] must still read each pick's
    own numbers (review M2). Picks never share a class, so at most one row
    matches; a row with no ``classes`` pairs with nothing."""
    if not pick_counts:
        return None
    want = frozenset(classes)
    for row in pick_counts:
        if not isinstance(row, Mapping):
            continue
        row_classes = row.get("classes")
        if isinstance(row_classes, (list, tuple)) and frozenset(row_classes) == want:
            value = row.get(key)
            return int(value) if isinstance(value, int) and not isinstance(value, bool) else None
    return None


def _tags(declaration: Any) -> list[str]:
    raw = _get(declaration, "exclude_tags")
    if not isinstance(raw, (list, tuple)):
        return []
    return [str(t) for t in raw]


def _inclusions(declaration: Any) -> list[str]:
    raw = _get(declaration, "inclusions")
    return [str(s) for s in raw] if isinstance(raw, (list, tuple)) else []


def _manual_count(declaration: Any, resolved_count: int | None) -> int | None:
    """A manual basket's number: the resolved list when one exists, else the
    typed ``symbols`` (the SDK chip's fallback, so an unresolved basket still
    reads "Manual basket · 2 markets")."""
    if resolved_count:
        return resolved_count
    symbols = _get(declaration, "symbols")
    return len(symbols) if isinstance(symbols, (list, tuple)) else None


# ── The label ───────────────────────────────────────────────────────────────────


def _label_clause(
    pick: Mapping[str, Any],
    index: int,
    *,
    several: bool,
    pick_counts: Sequence[Mapping[str, Any]] | None,
    class_counts: Mapping[str, int] | None,
) -> str:
    classes: tuple[str, ...] = pick["classes"]
    taken = _count(pick_counts, classes, "taken")
    pool = _count(pick_counts, classes, "after_history_floor")
    running = _join_and([_running(c) for c in classes])
    if pick["all"]:
        clause = f"All {running}"
        return f"{clause} ({taken})" if taken is not None else clause
    if pick["top_fraction"] is not None:
        clause = f"Top {_fraction_words(float(pick['top_fraction']))} of {running}"
        if taken is not None and pool is not None:
            clause += f" ({taken} of {pool})"
        return clause
    n = pick["top_n"] if pick["top_n"] is not None else "N"
    if several:
        return f"Top {n} {running}"
    # The one-pick flat form keeps today's words exactly (design §3.3 row 1).
    clause = f"Top {n} by volume · " + " + ".join(_display(c) for c in classes)
    if len(classes) > 1 and class_counts:
        split = [class_counts.get(c) for c in classes]
        if all(isinstance(v, int) for v in split):
            clause += " (" + " + ".join(str(v) for v in split) + ")"
    return clause


def _floor_suffixes(picks: Sequence[Mapping[str, Any]]) -> tuple[str | None, list[str | None]]:
    """One shared " · 6+ months listed" when every floored pick names the same
    floor, else a per-pick parenthesis; ``(shared, per_pick)``."""
    days = [_days(p["min_history"]) for p in picks]
    declared = sorted({d for d in days if d is not None})
    if not declared:
        return None, [None] * len(picks)
    if len(declared) == 1:
        return f"{history_words(declared[0]).replace(' ', '+ ', 1)} listed", [None] * len(picks)
    return None, [
        None if d is None else f"{history_words(d).replace(' ', '+ ', 1)} listed" for d in days
    ]


def _head_label(declaration: Any) -> str:
    """Main's words for a ranked universe (the SDK chip's ``top_n_label`` +
    ``asset_class_label``): "Top 30 by volume · Crypto", "Top N by volume ·
    Crypto + Stocks". Served while ``KEEL_UNIVERSE_PICKS`` is off."""
    top_n = _get(declaration, "top_n")
    classes = _classes(_get(declaration, "asset_classes"))
    return f"Top {top_n if top_n is not None else 'N'} by volume · " + " + ".join(
        _display(c) for c in classes
    )


def universe_label(
    declaration: Any,
    *,
    resolved_count: int | None = None,
    pick_counts: Sequence[Mapping[str, Any]] | None = None,
    class_counts: Mapping[str, int] | None = None,
    picks: bool | None = None,
) -> str:
    """The header label (design §3.3): clauses joined by " + " for several
    picks, then the inclusions ("+ 2 named") and the excluded tags
    ("· no leveraged ETFs"). Manual and category universes keep the live
    card's words ("Manual basket · 3 markets", "Categories: defi · Crypto").

    ``picks`` is the ``KEEL_UNIVERSE_PICKS`` switch (``None`` reads it): off,
    a ranked universe gets main's words exactly, with no "+ N named" and no
    tag clause (the prod state until the founder turns the feature on)."""
    mode = str(_get(declaration, "mode") or "manual")
    if mode == "manual":
        n = _manual_count(declaration, resolved_count)
        if n:
            return f"Manual basket · {n} market{'' if n == 1 else 's'}"
        return "Manual basket"
    if mode == "category":
        cats = _get(declaration, "categories")
        label = "Categories"
        if isinstance(cats, (list, tuple)) and cats:
            label += ": " + ", ".join(str(c) for c in cats)
        return label + " · " + _display(CRYPTO_CLASS)
    if not (universe_picks_enabled() if picks is None else picks):
        return _head_label(declaration)
    picks = _picks(declaration)
    several = len(picks) > 1
    shared_floor, per_pick = _floor_suffixes(picks)
    clauses = []
    for index, pick in enumerate(picks):
        clause = _label_clause(
            pick, index, several=several, pick_counts=pick_counts, class_counts=class_counts
        )
        if per_pick[index]:
            clause += f" ({per_pick[index]})"
        clauses.append(clause)
    label = " + ".join(clauses)
    if shared_floor:
        label += f" · {shared_floor}"
    inclusions = _inclusions(declaration)
    if inclusions:
        label += f" + {len(inclusions)} named"
    for tag in _tags(declaration):
        label += f" · no {TAG_LABEL_WORDS.get(tag, tag)}"
    return label


# ── The running text ────────────────────────────────────────────────────────────


def _running_clause(
    pick: Mapping[str, Any],
    index: int,
    *,
    pick_counts: Sequence[Mapping[str, Any]] | None,
    class_counts: Mapping[str, int] | None,
) -> str:
    classes: tuple[str, ...] = pick["classes"]
    taken = _count(pick_counts, classes, "taken")
    crypto_alone = classes == (CRYPTO_CLASS,)
    noun = "crypto perps" if crypto_alone else _join_and([_running(c) for c in classes])
    if pick["all"]:
        clause = f"all {taken} {noun}" if taken is not None else f"all {noun}"
    elif pick["top_fraction"] is not None:
        clause = f"the top {_fraction_words(float(pick['top_fraction']))} of {noun} by volume"
    else:
        n = pick["top_n"]
        if len(classes) > 1:
            clause = f"the {n if n is not None else ''} most traded across {noun}".replace(
                "the  most", "the most"
            )
            if class_counts:
                split = [(c, class_counts.get(c)) for c in classes]
                if all(isinstance(v, int) for _c, v in split):
                    clause += ": " + ", ".join(f"{v} {_running(c)}" for c, v in split)
        else:
            clause = f"the {n} most traded {noun}" if n is not None else f"the most traded {noun}"
    days = _days(pick["min_history"])
    if days is not None:
        clause += f" listed at least {_history_sentence_words(days)}"
    return clause


def universe_running_text(
    declaration: Any,
    *,
    resolved_count: int | None = None,
    pick_counts: Sequence[Mapping[str, Any]] | None = None,
    class_counts: Mapping[str, int] | None = None,
    picks: bool | None = None,
) -> str:
    """The universe in a sentence fragment for chat and notes (design §3.3):
    "the 30 most traded crypto perps", "the 50 most traded crypto perps and
    the 10 most traded stocks, plus xyz:GOLD, excluding leveraged ETFs".
    With the switch off (``picks``), the flat ``top_n`` sentence alone."""
    mode = str(_get(declaration, "mode") or "manual")
    if mode == "manual":
        n = _manual_count(declaration, resolved_count)
        return f"the {n} named market{'' if n == 1 else 's'}" if n else "the named markets"
    if mode == "category":
        cats = _get(declaration, "categories")
        if isinstance(cats, (list, tuple)) and cats:
            sectors = _join_and([str(c) for c in cats])
            return f"crypto in the {sectors} sector{'' if len(cats) == 1 else 's'}"
        return "crypto by sector"
    if not (universe_picks_enabled() if picks is None else picks):
        flat = {
            "classes": _classes(_get(declaration, "asset_classes")),
            "top_n": _get(declaration, "top_n"),
            "top_fraction": None,
            "all": False,
            "min_history": None,
        }
        return _running_clause(flat, 0, pick_counts=None, class_counts=class_counts)
    picks = _picks(declaration)
    text = _join_and(
        [
            _running_clause(pick, index, pick_counts=pick_counts, class_counts=class_counts)
            for index, pick in enumerate(picks)
        ]
    )
    inclusions = _inclusions(declaration)
    if inclusions:
        text += f", plus {_join_and(inclusions)}"
    tags = _tags(declaration)
    if tags:
        text += ", excluding " + _join_and([TAG_RUNNING_WORDS.get(t, t) for t in tags])
    return text


# ── The shared fixture ──────────────────────────────────────────────────────────

#: Every case the TS renderer is held to: ``(name, declaration, counts)``. The
#: design's §3.3 table first, then the edges a surface meets (no counts yet,
#: several tags, differing floors, manual and category).
FIXTURE_CASES: tuple[tuple[str, dict[str, Any], dict[str, Any]], ...] = (
    (
        "crypto_top_30",
        {"mode": "top_volume", "top_n": 30},
        {
            "resolved_count": 30,
            "pick_counts": [
                {
                    "classes": ["crypto"],
                    "size": {"top_n": 30},
                    "min_history": None,
                    "pool": None,
                    "after_history_floor": None,
                    "taken": 30,
                }
            ],
            "class_counts": {"crypto": 30},
        },
    ),
    (
        "stocks_all",
        {"mode": "top_volume", "asset_classes": ["stocks"], "all": True},
        {
            "resolved_count": 107,
            "pick_counts": [
                {
                    "classes": ["stocks"],
                    "size": {"all": True},
                    "min_history": None,
                    "pool": 107,
                    "after_history_floor": 107,
                    "taken": 107,
                }
            ],
            "class_counts": {"stocks": 107},
        },
    ),
    (
        "stocks_all_unresolved",
        {"mode": "top_volume", "asset_classes": ["stocks"], "all": True},
        {},
    ),
    (
        "commodities_top_half",
        {"mode": "top_volume", "asset_classes": ["commodities"], "top_fraction": 0.5},
        {
            "resolved_count": 4,
            "pick_counts": [
                {
                    "classes": ["commodities"],
                    "size": {"top_fraction": 0.5},
                    "min_history": None,
                    "pool": 9,
                    "after_history_floor": 9,
                    "taken": 4,
                }
            ],
            "class_counts": {"commodities": 4},
        },
    ),
    (
        "commodities_top_quarter_unresolved",
        {"mode": "top_volume", "asset_classes": ["commodities"], "top_fraction": 0.25},
        {},
    ),
    (
        "stocks_top_40_percent",
        {"mode": "top_volume", "asset_classes": ["stocks"], "top_fraction": 0.4},
        {
            "resolved_count": 43,
            "pick_counts": [
                {
                    "classes": ["stocks"],
                    "size": {"top_fraction": 0.4},
                    "min_history": None,
                    "pool": 107,
                    "after_history_floor": 107,
                    "taken": 43,
                }
            ],
            "class_counts": {"stocks": 43},
        },
    ),
    (
        "stocks_top_20_six_months",
        {"mode": "top_volume", "asset_classes": ["stocks"], "top_n": 20, "min_history": "180d"},
        {
            "resolved_count": 20,
            "pick_counts": [
                {
                    "classes": ["stocks"],
                    "size": {"top_n": 20},
                    "min_history": "180d",
                    "pool": 107,
                    "after_history_floor": 84,
                    "taken": 20,
                }
            ],
            "class_counts": {"stocks": 20},
        },
    ),
    (
        "two_picks",
        {
            "mode": "top_volume",
            "picks": [
                {"classes": ["crypto"], "top_n": 50},
                {"classes": ["stocks"], "top_n": 10},
            ],
        },
        {
            "resolved_count": 60,
            "pick_counts": [
                {
                    "classes": ["crypto"],
                    "size": {"top_n": 50},
                    "min_history": None,
                    "pool": 179,
                    "after_history_floor": 179,
                    "taken": 50,
                },
                {
                    "classes": ["stocks"],
                    "size": {"top_n": 10},
                    "min_history": None,
                    "pool": 107,
                    "after_history_floor": 107,
                    "taken": 10,
                },
            ],
            "class_counts": {"crypto": 50, "stocks": 10},
        },
    ),
    (
        # Declared out of canonical order, with the resolver's rows in canonical
        # order (stocks before commodities): each pick reads its own row by its
        # classes, never by position (review M2).
        "picks_out_of_order",
        {
            "mode": "top_volume",
            "picks": [
                {"classes": ["commodities"], "top_fraction": 0.5},
                {"classes": ["stocks"], "all": True},
            ],
        },
        {
            "resolved_count": 111,
            "pick_counts": [
                {
                    "classes": ["stocks"],
                    "size": {"all": True},
                    "min_history": None,
                    "pool": 107,
                    "after_history_floor": 107,
                    "taken": 107,
                },
                {
                    "classes": ["commodities"],
                    "size": {"top_fraction": 0.5},
                    "min_history": None,
                    "pool": 9,
                    "after_history_floor": 9,
                    "taken": 4,
                },
            ],
            "class_counts": {"stocks": 107, "commodities": 4},
        },
    ),
    (
        "two_picks_shared_floor",
        {
            "mode": "top_volume",
            "picks": [
                {"classes": ["crypto"], "top_n": 50},
                {"classes": ["stocks"], "top_n": 10, "min_history": "180d"},
            ],
        },
        {},
    ),
    (
        "two_picks_different_floors",
        {
            "mode": "top_volume",
            "picks": [
                {"classes": ["crypto"], "top_n": 50, "min_history": "365d"},
                {"classes": ["stocks"], "top_n": 10, "min_history": "90d"},
            ],
        },
        {},
    ),
    (
        "one_pick_two_classes",
        {"mode": "top_volume", "top_n": 60, "asset_classes": ["crypto", "stocks"]},
        {
            "resolved_count": 60,
            "pick_counts": [
                {
                    "classes": ["crypto", "stocks"],
                    "size": {"top_n": 60},
                    "min_history": None,
                    "pool": None,
                    "after_history_floor": None,
                    "taken": 60,
                }
            ],
            "class_counts": {"crypto": 24, "stocks": 36},
        },
    ),
    (
        "one_pick_two_classes_unresolved",
        {"mode": "top_volume", "top_n": 60, "asset_classes": ["stocks", "crypto"]},
        {},
    ),
    (
        "crypto_top_30_plus_two_named",
        {"mode": "top_volume", "top_n": 30, "inclusions": ["xyz:GOLD", "xyz:SP500"]},
        {"resolved_count": 32, "class_counts": {"crypto": 30, "commodities": 1, "indices": 1}},
    ),
    (
        "stocks_top_20_no_leveraged_etfs",
        {
            "mode": "top_volume",
            "asset_classes": ["stocks"],
            "top_n": 20,
            "exclude_tags": ["leveraged_etf"],
        },
        {"resolved_count": 20},
    ),
    (
        "picks_with_everything",
        {
            "mode": "top_volume",
            "picks": [
                {"classes": ["crypto"], "top_n": 50},
                {"classes": ["stocks"], "top_n": 10, "min_history": "180d"},
                {"classes": ["indices", "commodities"], "all": True},
            ],
            "inclusions": ["xyz:GOLD"],
            "exclude_tags": ["etf", "preipo"],
        },
        {
            "resolved_count": 77,
            "pick_counts": [
                {
                    "classes": ["crypto"],
                    "size": {"top_n": 50},
                    "min_history": None,
                    "pool": 179,
                    "after_history_floor": 179,
                    "taken": 50,
                },
                {
                    "classes": ["stocks"],
                    "size": {"top_n": 10},
                    "min_history": "180d",
                    "pool": 107,
                    "after_history_floor": 84,
                    "taken": 10,
                },
                {
                    "classes": ["indices", "commodities"],
                    "size": {"all": True},
                    "min_history": None,
                    "pool": 16,
                    "after_history_floor": 16,
                    "taken": 16,
                },
            ],
            "class_counts": {"crypto": 50, "stocks": 10, "indices": 7, "commodities": 10},
        },
    ),
    (
        "quartiles_only_crypto",
        {"mode": "top_volume", "volume_quartiles": ["q1"]},
        {"resolved_count": 44},
    ),
    (
        "manual_three",
        {"mode": "manual", "symbols": ["BTC", "ETH", "xyz:AAPL"]},
        {"resolved_count": 3},
    ),
    (
        "manual_empty",
        {"mode": "manual"},
        {},
    ),
    (
        "category_defi",
        {"mode": "category", "categories": ["defi", "layer1"]},
        {"resolved_count": 23},
    ),
)


def render_fixture() -> dict[str, Any]:
    """The fixture document: every :data:`FIXTURE_CASES` case with the words
    this renderer gives it, plus the tag and history vocabularies the TS twin
    reads."""
    cases = []
    for name, declaration, counts in FIXTURE_CASES:
        kwargs = {
            "resolved_count": counts.get("resolved_count"),
            "pick_counts": counts.get("pick_counts"),
            "class_counts": counts.get("class_counts"),
        }
        cases.append(
            {
                "name": name,
                "declaration": declaration,
                "counts": counts,
                "label": universe_label(declaration, picks=True, **kwargs),
                "running_text": universe_running_text(declaration, picks=True, **kwargs),
                # Main's words, served while KEEL_UNIVERSE_PICKS is off.
                "label_off": universe_label(declaration, picks=False, **kwargs),
            }
        )
    return {
        "_source": (
            "GENERATED by pipeline_engine.universe_label.write_universe_label_fixture(); "
            "do not edit. One renderer, three surfaces (universe design §3.3): the TS "
            "renderer in keel-app is tested against every case here."
        ),
        "tag_label_words": dict(TAG_LABEL_WORDS),
        "tag_running_words": dict(TAG_RUNNING_WORDS),
        "history_words": {
            str(d): {
                "label": f"{history_words(d).replace(' ', '+ ', 1)} listed",
                "sentence": _history_sentence_words(d),
            }
            for d in (1, 7, 30, 45, 60, 90, 180, 270, 365, 730)
        },
        "cases": cases,
    }


def fixture_text() -> str:
    return json.dumps(render_fixture(), indent=2, ensure_ascii=False) + "\n"


def write_universe_label_fixture() -> list[Path]:
    """Write the fixture and its keel-app copy; returns the paths written."""
    text = fixture_text()
    for path in (FIXTURE_PATH, KEEL_APP_FIXTURE_PATH):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return [FIXTURE_PATH, KEEL_APP_FIXTURE_PATH]
