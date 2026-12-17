"""SG3, the SDK half (hip3-markets S06 §5.14, S06-AC4): ``_resolve_body`` names
every selector its declaration sets.

``keel.tools.local.universe_resolve`` hand-builds its ``/v1/universe/resolve``
request because the wheel does not ship ``db`` (``resolver_kwargs``, the one
mapping the platform's call sites share, is out of reach). A hand-built body is
the shape that dropped ``lookback`` and ``volume_quartiles`` once (v16 staging
audit §6.1): a selector it forgets resolves on the server's default, a
different list with no error. So the selector list is read from the platform's
own ``DECLARATION_SELECTORS`` (by ``ast``: ``libs/db`` does not import in the
SDK's venv), and every name in it must reach the body when declared. A selector
added there with no case here fails, naming it.

The control arms hold the HEAD side (S00 §3.1): for every declaration with no
``asset_classes`` (or crypto alone, its one spelling of absent) the body equals,
key order included, the body ``universe_resolve`` built before ``_resolve_body``
existed (``_head_body``, copied verbatim), and the request ``universe_resolve``
sends is that body.

SEEDED (S06-A1-sdk): deleting the ``asset_classes`` line from ``_resolve_body``
reds ``test_each_declared_selector_reaches_the_body[asset_classes]`` ("dropped
the declared selector 'asset_classes'"),
``test_a_class_universe_is_resolved_with_its_classes`` and
``test_every_class_is_sent_in_vocabulary_order`` (3 red); the other eleven
selector arms and every HEAD control stay green (35). Deleting the ``lookback``
lines reds ``[lookback]``, the two HEAD controls that declare it and the
``universe_resolve`` request control (4 red, 34 green).
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest
from keel.errors import ValidationError
from keel.tools.local import _resolve_body, universe_resolve

from pipeline_engine.dsl.spec import (
    ASSET_CLASSES,
    InvalidAssetClasses,
    UniverseSpec,
    dollar_volume_floor_to_emit,
    normalise_asset_classes,
)


# tests/ -> keel-sdk -> keel-trade -> packages -> <repo root>
REPO_ROOT = Path(__file__).resolve().parents[4]
RESOLVER = REPO_ROOT / "libs" / "db" / "queries" / "universe_resolver.py"


def declaration_selectors() -> tuple[str, ...]:
    """``DECLARATION_SELECTORS`` as the platform declares it, read by ``ast``."""
    tree = ast.parse(RESOLVER.read_text(encoding="utf-8"))
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else []
        if any(isinstance(t, ast.Name) and t.id == "DECLARATION_SELECTORS" for t in targets):
            return tuple(ast.literal_eval(node.value))
    raise AssertionError(f"DECLARATION_SELECTORS is not assigned in {RESOLVER}")


SELECTORS = declaration_selectors()

#: selector -> (a declaration that sets it, the body entries it must produce).
#: The floor's deprecated alias is sent under its own name only beside the
#: current one (the ambiguity is the server's to refuse, DV6b); alone it is
#: written under the current name (``test_the_floor_alias_alone_is_sent_as_the_floor``).
CASES: dict[str, tuple[UniverseSpec, dict[str, Any]]] = {
    "mode": (UniverseSpec(mode="category", categories=["defi"]), {"mode": "category"}),
    "market": (UniverseSpec(mode="top_volume", market="perp", top_n=3), {"market": "perp"}),
    "symbols": (UniverseSpec(mode="manual", symbols=["BTC", "ETH"]), {"symbols": ["BTC", "ETH"]}),
    "categories": (
        UniverseSpec(mode="category", categories=["defi", "l1"]),
        {"categories": ["defi", "l1"]},
    ),
    "top_n": (UniverseSpec(mode="top_volume", top_n=7), {"top_n": 7}),
    "exclusions": (
        UniverseSpec(mode="top_volume", top_n=3, exclusions=["BTC"]),
        {"exclusions": ["BTC"]},
    ),
    "inclusions": (
        UniverseSpec(mode="top_volume", top_n=3, inclusions=["HYPE"]),
        {"inclusions": ["HYPE"]},
    ),
    "lookback": (UniverseSpec(mode="top_volume", top_n=3, lookback="90d"), {"lookback": "90d"}),
    "volume_quartiles": (
        UniverseSpec(mode="top_volume", volume_quartiles=["q1", "q2"]),
        {"volume_quartiles": ["q1", "q2"]},
    ),
    "min_trailing_dollar_volume": (
        UniverseSpec(mode="top_volume", top_n=3, min_trailing_dollar_volume=1_000_000.0),
        {"min_trailing_dollar_volume": 1_000_000.0},
    ),
    "min_trailing_notional_proxy": (
        UniverseSpec(
            mode="top_volume",
            top_n=3,
            min_trailing_dollar_volume=2_000_000.0,
            min_trailing_notional_proxy=1_000_000.0,
        ),
        {"min_trailing_dollar_volume": 2_000_000.0, "min_trailing_notional_proxy": 1_000_000.0},
    ),
    "asset_classes": (
        UniverseSpec(mode="top_volume", top_n=10, asset_classes=["stocks", "crypto"]),
        # Normalised: unique members in ASSET_CLASSES order.
        {"asset_classes": ["crypto", "stocks"]},
    ),
    # The universe-picks selectors (design §3.2), sent AS DECLARED: the server's
    # `universe_picks` reading refuses an invalid value with its did-you-mean.
    "picks": (
        UniverseSpec(
            mode="top_volume",
            picks=[{"classes": ["crypto"], "top_n": 50}, {"classes": ["stocks"], "top_n": 10}],
        ),
        {"picks": [{"classes": ["crypto"], "top_n": 50}, {"classes": ["stocks"], "top_n": 10}]},
    ),
    "all": (UniverseSpec(mode="top_volume", asset_classes=["stocks"], all=True), {"all": True}),
    "top_fraction": (
        UniverseSpec(mode="top_volume", asset_classes=["commodities"], top_fraction=0.5),
        {"top_fraction": 0.5},
    ),
    "min_history": (
        UniverseSpec(mode="top_volume", top_n=20, asset_classes=["stocks"], min_history="180d"),
        {"min_history": "180d"},
    ),
    "exclude_tags": (
        UniverseSpec(mode="top_volume", top_n=20, asset_classes=["stocks"], exclude_tags=["etf"]),
        {"exclude_tags": ["etf"]},
    ),
}


def test_the_ast_read_finds_the_platforms_selectors():
    """Non-vacuity: the list is read, and is the list it claims to be."""
    assert len(SELECTORS) >= 12, SELECTORS
    assert "asset_classes" in SELECTORS and "lookback" in SELECTORS


def test_every_platform_selector_has_a_case():
    missing = [name for name in SELECTORS if name not in CASES]
    assert missing == [], (
        f"DECLARATION_SELECTORS gained {missing}: add each to keel.tools.local._resolve_body "
        "and a case here"
    )


@pytest.mark.parametrize("name", SELECTORS)
def test_each_declared_selector_reaches_the_body(name):
    declaration, expected = CASES[name]
    body = _resolve_body(declaration)
    for key, value in expected.items():
        assert key in body, f"_resolve_body dropped the declared selector {name!r} ({key})"
        assert body[key] == value, f"selector {name!r}: body[{key!r}] = {body[key]!r}"


def test_the_floor_alias_alone_is_sent_as_the_floor():
    body = _resolve_body(
        UniverseSpec(mode="top_volume", top_n=3, min_trailing_notional_proxy=1_000_000.0)
    )
    assert body["min_trailing_dollar_volume"] == 1_000_000.0
    assert "min_trailing_notional_proxy" not in body


# ── HEAD's body (S00 §3.1): every declaration without classes ──────────────


def _head_body(u: UniverseSpec) -> dict[str, Any]:
    """``universe_resolve``'s body as HEAD built it, verbatim (before S06 A1)."""
    body: dict[str, Any] = {
        "mode": u.mode,
        "market": u.market or "perp",
    }
    if u.symbols:
        body["symbols"] = list(u.symbols)
    if u.categories:
        body["categories"] = list(u.categories)
    if u.top_n is not None:
        body["top_n"] = u.top_n
    if u.exclusions:
        body["exclusions"] = list(u.exclusions)
    if u.inclusions:
        body["inclusions"] = list(u.inclusions)
    if u.lookback:
        body["lookback"] = u.lookback
    if u.volume_quartiles:
        body["volume_quartiles"] = list(u.volume_quartiles)
    floor_fields = dict(dollar_volume_floor_to_emit(u))
    body.update(floor_fields)
    if u.resolved:
        body["current_resolved"] = list(u.resolved)
    return body


#: The selectors HEAD never had: a declaration using one is not a HEAD declaration, so the
#: byte-for-byte control below excludes it (its arm is `test_each_declared_selector_reaches_the_body`).
PICK_MODEL_SELECTORS = ("asset_classes", "picks", "all", "top_fraction", "min_history", "exclude_tags")


def _crypto_declarations() -> list[UniverseSpec]:
    out = [d for name, (d, _) in CASES.items() if name not in PICK_MODEL_SELECTORS]
    out += [
        UniverseSpec(mode="top_volume", top_n=3, asset_classes=["crypto"]),
        UniverseSpec(mode="top_volume", top_n=30, resolved=["BTC", "ETH"]),
        UniverseSpec(mode="manual", symbols=["BTC", "xyz:SP500"], resolved=["BTC"]),
        UniverseSpec(
            mode="top_volume",
            top_n=5,
            lookback="30d",
            volume_quartiles=["q1"],
            exclusions=["BTC"],
            inclusions=["HYPE"],
            min_trailing_notional_proxy=5e5,
            resolved=["ETH", "SOL"],
        ),
        UniverseSpec(mode="manual", market=None, symbols=["BTC"]),
    ]
    return out


@pytest.mark.parametrize("index", range(len(_crypto_declarations())))
def test_a_declaration_without_classes_gets_heads_body(index):
    u = _crypto_declarations()[index]
    body = _resolve_body(u)
    assert list(body.items()) == list(_head_body(u).items())


class _RecordingClient:
    def __init__(self, answer: dict[str, Any]) -> None:
        self.answer = answer
        self.posts: list[tuple[str, dict]] = []

    def post(self, path: str, json: dict) -> dict:
        self.posts.append((path, json))
        return self.answer


_PIPELINE = 'Pipeline([PriceDataLoader(timeframe="1h"), ROC(period=8)], name="m")\n'
_RESOLVED = {"resolved": ["BTC", "ETH", "SOL"], "resolved_at": "2026-11-25T00:00:00+00:00"}


def test_universe_resolve_sends_heads_request_for_a_crypto_universe():
    from pipeline_engine.dsl import parse_strategy

    source = f'Universe(mode="top_volume", top_n=3, lookback="30d")\n\n{_PIPELINE}'
    client = _RecordingClient(_RESOLVED)
    out = universe_resolve(source, client=client)
    assert client.posts == [
        ("/v1/universe/resolve", _head_body(parse_strategy(source).universe)),
    ]
    assert "class_counts" not in out


def test_a_class_universe_is_resolved_with_its_classes():
    source = (
        'Universe(mode="top_volume", top_n=3, asset_classes=["stocks", "crypto"])\n\n' + _PIPELINE
    )
    counts = {"crypto": 2, "stocks": 1}
    client = _RecordingClient({**_RESOLVED, "class_counts": counts})
    out = universe_resolve(source, client=client)
    [(_, body)] = client.posts
    assert body["asset_classes"] == ["crypto", "stocks"]
    assert out["class_counts"] == counts


@pytest.mark.parametrize(
    "declared",
    [["equities"], [], "stocks", ["stocks", 3]],
    ids=["unknown_word", "empty", "string", "non_string_member"],
)
def test_an_invalid_value_is_refused_before_any_request(declared):
    source = f'Universe(mode="top_volume", top_n=3, asset_classes={declared!r})\n\n{_PIPELINE}'
    source = source.replace("'", '"')
    client = _RecordingClient(_RESOLVED)
    with pytest.raises(ValidationError) as exc:
        universe_resolve(source, client=client)
    assert exc.value.error_code == "INVALID_UNIVERSE"
    with pytest.raises(InvalidAssetClasses) as raw:
        normalise_asset_classes(declared)
    assert str(exc.value) == str(raw.value)
    assert client.posts == []


def test_every_class_is_sent_in_vocabulary_order():
    body = _resolve_body(
        UniverseSpec(mode="top_volume", top_n=50, asset_classes=list(reversed(ASSET_CLASSES)))
    )
    assert body["asset_classes"] == list(ASSET_CLASSES)
