"""``keel_strategy_compose``'s ``refresh_universe`` (hip3-markets S06 §5.5.1, SG7's
SDK half; S06-AC20's compose arm).

- The flag is sent only when true, so every other save is the request it was.
- **No silent ignore.** keel-api drops request fields it does not know, so a
  keel-api without the field (or one mid-roll) answers a refresh save as an
  ordinary save. A save sent with the flag whose response does not say
  ``universe_resolution.refreshed: true`` raises
  ``universe_refresh_not_applied``, naming the strategy the save wrote.
- A refreshed save's ``universe.note`` says so, then the server's note.
- A dry run ignores the flag and says so.
- When validation carries ``UNIVERSE_CLASS_EXCLUDED``, the universe block
  gains ``refresh_hint`` in the surface's own spelling.
- The parameter is on every profile's schema and the CLI's ``--refresh-universe``.
- S06-AC20: a save of a stocks strategy whose source drops ``asset_classes``
  shows it removed in the change block (a written source keeps what it says).

SEEDED (S06-A1-refresh-api): ``_assert_refreshed`` returning at once (the
silent ignore) reds ``test_a_keel_api_that_ignores_the_flag_is_never_silent``
and ``test_a_create_that_was_not_refreshed_is_never_silent`` only (2 red);
every other arm stays green.
"""

from __future__ import annotations

from typing import Any

import pytest
from keel.errors import KeelError
from keel.tools.outcomes import OUTCOMES, ToolContext, _bootstrap


_PIPELINE = (
    "Pipeline([\n"
    "    PriceDataLoader(),\n"
    "    ROC(period=20),\n"
    "    ForecastScaler(avg_abs_target=10.0),\n"
    "    ForecastCapper(limit=20.0),\n"
    "    ForecastWeightNormalizer(target_leverage=1.0),\n"
    "], name='m')\n"
)


def _src(universe: str) -> str:
    return f"Globals(target_timeframe='1d')\n{universe}\n{_PIPELINE}"


BASKET = _src("Universe(mode='manual', symbols=['BTC', 'SOL', 'NEWC'])")
BAKED = _src(
    "Universe(mode='manual', symbols=['BTC', 'SOL', 'NEWC'], resolved=['BTC', 'NEWC', 'SOL'], "
    "resolved_at='2026-11-25T00:00:00+00:00')"
)
STOCKS = _src("Universe(mode='top_volume', top_n=10, asset_classes=['stocks'])")
CRYPTO = _src("Universe(mode='top_volume', top_n=10)")

REFRESHED = {
    "refreshed": True,
    "resolved_count": 3,
    "resolved": ["BTC", "NEWC", "SOL"],
    "dropped": [],
    "note": None,
}


@pytest.fixture(autouse=True)
def _outcomes():
    _bootstrap()
    from keel.tools.outcomes import strategy_compose  # noqa: F401


@pytest.fixture(autouse=True)
def _quiet_validation(monkeypatch):
    monkeypatch.setattr(
        "keel.tools.outcomes.strategy_compose._try_local_validate",
        lambda source, **_kw: {"ok": True, "warnings": [], "errors": [], "lock": None},
    )
    monkeypatch.setattr(
        "keel.tools.remote.strategy_compile", lambda **kw: {"compiled": True}, raising=False
    )


class _Api:
    """keel-api for one strategy: HEAD's source, and what a save answers."""

    def __init__(self, head: str, save_answer: dict[str, Any], stored: str | None = None) -> None:
        self.head = head
        self.save_answer = save_answer
        self.stored = stored
        self.calls: list[tuple[str, str, Any]] = []

    def get(self, path: str, **params: Any) -> Any:
        self.calls.append(("GET", path, params))
        if path.endswith("/versions/HEAD/source"):
            return {"source": self.head, "sequence_number": 1}
        if path == "/v1/strategies/str_abc":
            from pipeline_engine.dsl.emitter import spec_to_graph
            from pipeline_engine.dsl.parser import parse_strategy

            graph = spec_to_graph(parse_strategy(self.head)).to_dict()
            return {"strategy_id": "str_abc", "name": "m", "current_sequence": 2, "graph": graph}
        return {}

    def post(self, path: str, json: dict | None = None, **params: Any) -> Any:
        self.calls.append(("POST", path, json))
        if path == "/v1/strategies":
            if self.stored is not None:
                self.head = self.stored
            return {"strategy_id": "str_new", **self.save_answer}
        return {}

    def patch(self, path: str, json: dict | None = None) -> Any:
        self.calls.append(("PATCH", path, json))
        self.head = self.stored if self.stored is not None else (json or {}).get("source")
        return {"strategy_id": "str_abc", "current_sequence": 2, **self.save_answer}

    def saves(self) -> list[dict]:
        return [
            body
            for method, path, body in self.calls
            if method == "PATCH" or (method, path) == ("POST", "/v1/strategies")
        ]


def _compose(api: _Api, **args: Any) -> dict:
    return (
        OUTCOMES["keel_strategy_compose"]
        .handler(args, ToolContext(api_client=api, is_tty=False))
        .to_envelope()
    )


# ── the save ──────────────────────────────────────────────────────────────


def test_the_flag_is_sent_and_a_refreshed_save_says_so():
    api = _Api(BASKET, {"universe_resolution": REFRESHED}, stored=BAKED)
    env = _compose(api, strategy_id="str_abc", source=BASKET, refresh_universe=True)
    [save] = api.saves()
    assert save["refresh_universe"] is True
    assert env["universe"]["note"] == "Resolved again on this save: 3 markets."


def test_the_servers_note_follows_the_refreshed_sentence():
    note = "Resolved 2 of 3 symbols: BTC, SOL. Dropped NEWC — not a Hyperliquid perp symbol."
    resolution = {**REFRESHED, "resolved_count": 1, "note": note}
    api = _Api(BASKET, {"universe_resolution": resolution}, stored=BAKED)
    env = _compose(api, strategy_id="str_abc", source=BASKET, refresh_universe=True)
    assert env["universe"]["note"] == f"Resolved again on this save: 1 market. {note}"


def test_a_keel_api_that_ignores_the_flag_is_never_silent():
    """A keel-api without the field answers an ordinary save."""
    api = _Api(BASKET, {}, stored=BAKED)
    with pytest.raises(KeelError) as exc:
        _compose(api, strategy_id="str_abc", source=BASKET, refresh_universe=True)
    assert exc.value.error_code == "universe_refresh_not_applied"
    assert str(exc.value) == (
        "Keel did not resolve the universe again, so the strategy keeps the list it had. "
        "Any other change in this save was saved as usual."
    )
    assert exc.value.detail["strategy_id"] == "str_abc"
    assert len(api.saves()) == 1, "non-vacuity: the save was made"


def test_a_create_that_was_not_refreshed_is_never_silent():
    api = _Api(BASKET, {"current_sequence": 1, "universe_resolution": {"note": "x"}})
    with pytest.raises(KeelError) as exc:
        _compose(api, name="n", source=BASKET, refresh_universe=True)
    assert exc.value.error_code == "universe_refresh_not_applied"
    assert exc.value.detail["strategy_id"] == "str_new"


@pytest.mark.parametrize("flag", [None, False])
def test_CONTROL_without_the_flag_the_save_is_heads_request(flag):
    api = _Api(BASKET, {}, stored=BAKED)
    args = {"strategy_id": "str_abc", "source": BASKET}
    if flag is not None:
        args["refresh_universe"] = flag
    env = _compose(api, **args)
    [save] = api.saves()
    assert "refresh_universe" not in save
    assert "refresh_hint" not in env["universe"]
    assert "Resolved again" not in (env["universe"].get("note") or "")


def test_a_dry_run_ignores_the_flag_and_says_so():
    api = _Api(CRYPTO, {})
    env = _compose(api, source=CRYPTO, dry_run=True, refresh_universe=True)
    assert api.saves() == []
    assert env["universe"]["note"].endswith(
        "A dry run does not resolve again; the save with refresh_universe=true will."
    )


# ── the hint ──────────────────────────────────────────────────────────────

_EXCLUDED = {
    "severity": "warning",
    "code": "UNIVERSE_CLASS_EXCLUDED",
    "message": "xyz:SP500 is in the resolved list but …",
}


def _with_warning(monkeypatch, warning):
    monkeypatch.setattr(
        "keel.tools.outcomes.strategy_compose._try_local_validate",
        lambda source, **_kw: {"ok": True, "warnings": [warning], "errors": [], "lock": None},
    )


def test_a_class_exclusion_offers_the_refresh_in_mcp_words(monkeypatch):
    _with_warning(monkeypatch, _EXCLUDED)
    env = _compose(_Api(CRYPTO, {}), source=CRYPTO, dry_run=True)
    assert env["universe"]["refresh_hint"] == (
        "Saving again with `refresh_universe=true` refreshes this list; resolving again can "
        "change every market in it."
    )


def test_a_class_exclusion_offers_the_refresh_in_cli_words(monkeypatch):
    _with_warning(monkeypatch, _EXCLUDED)
    monkeypatch.setattr("keel.surface._SURFACE", "cli")
    env = _compose(_Api(CRYPTO, {}), source=CRYPTO, dry_run=True)
    assert "`--refresh-universe`" in env["universe"]["refresh_hint"]


def test_CONTROL_another_warning_offers_nothing(monkeypatch):
    _with_warning(monkeypatch, {**_EXCLUDED, "code": "STALE_UNIVERSE"})
    env = _compose(_Api(CRYPTO, {}), source=CRYPTO, dry_run=True)
    assert "refresh_hint" not in env["universe"]


# ── the schema ────────────────────────────────────────────────────────────


def test_every_profile_serves_the_parameter():
    from keel.tools.outcomes import strategy_compose as mod

    for schema in (mod.INPUT_SCHEMA, mod.LISTED_INPUT_SCHEMA, mod.LISTED_SCREENS_INPUT_SCHEMA):
        assert schema["properties"]["refresh_universe"] == mod.REFRESH_UNIVERSE_PARAM


def test_the_cli_takes_refresh_universe():
    from click.testing import CliRunner
    from keel.cli.main import cli

    result = CliRunner().invoke(cli, ["strategy", "compose", "--help"])
    assert result.exit_code == 0, result.output
    assert "--refresh-universe" in result.output


# ── S06-AC20: a written source keeps what it says ─────────────────────────


def test_a_save_that_drops_the_classes_shows_them_removed():
    api = _Api(STOCKS, {})
    env = _compose(api, strategy_id="str_abc", source=CRYPTO)
    [save] = api.saves()
    assert "asset_classes" not in save["source"], "the source is stored as written"
    declarations = env["view"]["change"]["declarations"]
    assert declarations["universe"]["asset_classes"] == {"a": ["stocks"], "b": None}
