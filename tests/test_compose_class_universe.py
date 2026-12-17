"""A class universe through compose and the local tools (hip3-markets S06 §5.5.1, §5.7).

- **The dry run resolves a class universe.** A ``top_volume`` universe with no
  list and a valid ``asset_classes`` other than crypto alone asks the server's
  resolver (its pool only the server can rank), and the universe block carries
  ``asset_classes`` and the server's ``class_counts``, so a mixed universe's
  split is seen before it is saved (HM-10). The server's class refusals
  (``ASSET_CLASS_UNAVAILABLE``, ``BUILDER_DEX_NOT_AVAILABLE``) are raised like
  ``UNIVERSE_NOTHING_TRADEABLE``: the save would be refused the same way.
- **The declared view** (``_declarations.declaration_view``) carries the
  classes, so a class-only edit shows in a save's change block, and a source
  whose ``asset_classes`` was removed diffs as ``{"a": [...], "b": None}``.
- ``universe_set(asset_classes=)`` replaces, omitting keeps (CS-39), and
  ``_universe_to_dict`` reports the declared value.

Controls (S00 §3.1): a universe with no class (or crypto alone, or an invalid
value) makes HEAD's dry run, no resolve call and HEAD's block; a crypto
declaration's view is HEAD's dict exactly.

SEEDED (S06-A1-sdk): ``_needs_server_resolve`` without its ``_declared_classes``
arm reds the two resolve arms and the two refusal arms (4 red, 13 green: the
crypto, invalid and view controls stay green). ``declaration_view`` without
its ``asset_classes`` line reds the two change-block arms and the invalid-value
view (3 red, 14 green).
"""

from __future__ import annotations

from typing import Any

import pytest
from keel.errors import ValidationError
from keel.tools.outcomes import OUTCOMES, ToolContext, _bootstrap
from keel.tools.outcomes.strategy_compose import TOP_VOLUME_PICK_RULE


_RESOLVE = "/v1/universe/resolve"
_PIPELINE = 'Pipeline([ROC(period=8)], name="s")\n'


def _src(universe: str) -> str:
    return f"{universe}\n\n{_PIPELINE}"


STOCKS = _src('Universe(mode="top_volume", top_n=10, asset_classes=["stocks"])')
MIXED = _src('Universe(mode="top_volume", top_n=30, asset_classes=["crypto", "stocks"])')
CRYPTO = _src('Universe(mode="top_volume", top_n=30, market="perp")')
CRYPTO_ALONE = _src('Universe(mode="top_volume", top_n=30, asset_classes=["crypto"])')
INVALID = _src('Universe(mode="top_volume", top_n=30, asset_classes=["equities"])')
RESOLVED_STOCKS = _src(
    'Universe(mode="top_volume", top_n=2, asset_classes=["stocks"], '
    'resolved=["xyz:NVDA", "xyz:TSLA"], resolved_at="2026-11-25T00:00:00+00:00")'
)


@pytest.fixture(autouse=True)
def _outcomes():
    _bootstrap()
    from keel.tools.outcomes import strategy_compose  # noqa: F401


class _Client:
    def __init__(self, answers: dict[str, Any] | None = None) -> None:
        self.answers = answers or {}
        self.calls: list[tuple[str, str, Any]] = []

    def get(self, path: str, **params: Any) -> Any:
        self.calls.append(("GET", path, params))
        return {}

    def post(self, path: str, json: dict | None = None, **params: Any) -> Any:
        self.calls.append(("POST", path, json))
        answer = self.answers.get(path, {})
        if isinstance(answer, Exception):
            raise answer
        return answer

    def resolves(self) -> list[dict]:
        return [body for method, path, body in self.calls if (method, path) == ("POST", _RESOLVE)]


@pytest.fixture
def stub_validation(monkeypatch):
    import keel.tools.outcomes.strategy_compose as mod

    monkeypatch.setattr(
        mod,
        "_try_local_validate",
        lambda src, **_kw: {"ok": True, "warnings": [], "errors": [], "lock": None},
    )
    monkeypatch.setattr(
        "keel.tools.remote.strategy_compile", lambda **kw: {"compiled": True}, raising=False
    )


def _dry_run(source: str, client: _Client) -> dict:
    return (
        OUTCOMES["keel_strategy_compose"]
        .handler({"source": source, "dry_run": True}, ToolContext(api_client=client))
        .to_envelope()
    )


def _resolution(symbols: list[str], **extra: Any) -> dict:
    return {"resolved": symbols, "resolved_at": "2026-11-25T00:00:00+00:00", **extra}


# ── the dry run ────────────────────────────────────────────────────────────


def test_a_mixed_dry_run_previews_its_split(stub_validation):
    counts = {"crypto": 2, "stocks": 1}
    client = _Client({_RESOLVE: _resolution(["BTC", "xyz:NVDA", "ETH"], class_counts=counts)})
    u = _dry_run(MIXED, client)["universe"]
    assert client.resolves() == [
        {"mode": "top_volume", "market": "perp", "top_n": 30, "asset_classes": ["crypto", "stocks"]}
    ]
    assert u["source"] == "resolved" and u["as_stored"] is False
    assert u["resolved_count"] == 3
    assert u["asset_classes"] == ["crypto", "stocks"]
    assert u["class_counts"] == counts


def test_a_stocks_dry_run_resolves_through_the_callers_client(stub_validation):
    client = _Client({_RESOLVE: _resolution(["xyz:NVDA"], class_counts={"stocks": 1})})
    u = _dry_run(STOCKS, client)["universe"]
    assert [b["asset_classes"] for b in client.resolves()] == [["stocks"]]
    assert u["asset_classes"] == ["stocks"] and u["class_counts"] == {"stocks": 1}


@pytest.mark.parametrize("code", ["ASSET_CLASS_UNAVAILABLE", "BUILDER_DEX_NOT_AVAILABLE"])
def test_a_class_refusal_fails_the_dry_run(stub_validation, code):
    refusal = ValidationError("the server's sentence", error_code=code)
    client = _Client({_RESOLVE: refusal})
    with pytest.raises(ValidationError) as exc:
        _dry_run(STOCKS, client)
    assert exc.value.error_code == code
    assert len(client.resolves()) == 1


@pytest.mark.parametrize(
    "source", [CRYPTO, CRYPTO_ALONE, INVALID, RESOLVED_STOCKS], ids=lambda s: s[:60]
)
def test_no_resolve_call_without_a_class_to_rank(stub_validation, source):
    """Control: no class (or crypto alone), an invalid value (the validation
    block reports it), or a list already resolved: no call, as at HEAD."""
    client = _Client()
    env = _dry_run(source, client)
    assert client.resolves() == []
    assert "class_counts" not in env["universe"]


def test_a_crypto_dry_run_block_is_heads(stub_validation):
    """Control: HEAD's block, key for key."""
    u = _dry_run(CRYPTO, _Client())["universe"]
    assert u == {
        "mode": "top_volume",
        "market": "perp",
        "source": "unresolved",
        "as_stored": False,
        "resolved_count": None,
        "resolved_preview": [],
        # Round 3c 3C-30: a ranked universe's note also states when its list is picked and how long it is held.
        "note": (
            "No resolved list yet: the save resolves this universe server-side "
            "(a dry run does not save). " + TOP_VOLUME_PICK_RULE
        ),
    }


def test_an_invalid_value_is_reported_by_validation():
    from keel.tools.local import strategy_validate

    source = (
        'Globals(target_timeframe="1d")\n'
        'Universe(mode="top_volume", top_n=3, asset_classes=["equities"])\n'
        "Pipeline([PriceDataLoader(), ROC(period=8), ForecastScaler(avg_abs_target=10.0), "
        "ForecastCapper(limit=20.0), ForecastWeightNormalizer(target_leverage=1.0)], "
        'name="m")\n'
    )
    codes = [e.get("code") for e in strategy_validate(source)["errors"]]
    assert "INVALID_UNIVERSE" in codes


# ── the declared view ─────────────────────────────────────────────────────


def test_removing_the_classes_shows_in_the_change_block():
    from keel.tools.outcomes._declarations import declarations_between

    assert declarations_between(STOCKS, STOCKS.replace(', asset_classes=["stocks"]', "")) == {
        "universe": {"asset_classes": {"a": ["stocks"], "b": None}}
    }


def test_a_class_only_edit_shows_in_the_change_block():
    from keel.tools.outcomes._declarations import declarations_between

    assert declarations_between(STOCKS, MIXED.replace("top_n=30", "top_n=10")) == {
        "universe": {"asset_classes": {"a": ["stocks"], "b": ["crypto", "stocks"]}}
    }


def test_crypto_alone_is_no_change():
    from keel.tools.outcomes._declarations import declarations_between

    assert (
        declarations_between(CRYPTO, CRYPTO_ALONE.replace("top_n=30", 'top_n=30, market="perp"'))
        == {}
    )


def test_a_crypto_view_is_heads():
    """Control: HEAD's seven universe keys, no more."""
    from keel.tools.outcomes._declarations import declaration_view

    from pipeline_engine.dsl import parse_strategy

    assert declaration_view(parse_strategy(CRYPTO))["universe"] == {
        "mode": "top_volume",
        "market": "perp",
        "symbols": None,
        "categories": None,
        "top_n": 30,
        "exclusions": None,
        "inclusions": None,
    }


def test_an_invalid_value_is_viewed_as_declared():
    from keel.tools.outcomes._declarations import declaration_view

    from pipeline_engine.dsl import parse_strategy

    assert declaration_view(parse_strategy(INVALID))["universe"]["asset_classes"] == ["equities"]


# ── the local tools ───────────────────────────────────────────────────────


def test_universe_set_replaces_keeps_and_clears():
    from keel.tools.local import universe_get, universe_set

    first = universe_set(STOCKS, mode="top_volume", top_n=20, resolve=False)
    assert universe_get(first["source"])["universe"]["asset_classes"] == ["stocks"]
    mixed = universe_set(
        first["source"], mode="top_volume", top_n=20, asset_classes=["fx", "stocks"], resolve=False
    )
    # Written normalised (unique, in ASSET_CLASSES order).
    assert universe_get(mixed["source"])["universe"]["asset_classes"] == ["stocks", "fx"]
    cleared = universe_set(
        mixed["source"], mode="top_volume", top_n=20, asset_classes=["crypto"], resolve=False
    )
    assert "asset_classes" not in universe_get(cleared["source"])["universe"]


def test_universe_get_reports_the_declared_value_after_inclusions():
    from keel.tools.local import universe_get

    source = _src(
        'Universe(mode="top_volume", top_n=3, inclusions=["HYPE"], asset_classes=["stocks"])'
    )
    keys = list(universe_get(source)["universe"])
    assert keys.index("asset_classes") == keys.index("inclusions") + 1
    assert "asset_classes" not in universe_get(CRYPTO)["universe"]
