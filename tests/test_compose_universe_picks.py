"""`keel_strategy_compose` under the universe-picks design (§4.5; chat M7).

- **A picks universe resolves on the dry run** (the pool and the counts only the
  server has), and its universe block carries the declared pick fields plus the
  server's `label`, `running_text`, `pick_counts` and `total`.
- **The card's header shows the resolved count and the server's label**, not the
  typed symbols' count (MIN-5): a basket that dropped three of four names reads
  "1".
- **Bare names get a did-you-mean** when the server's note left them bare: the
  dry run reads the markets Keel trades once and names the listed symbol
  (`NVDA` is `xyz:NVDA`); a name the server already suggested for, a name with no
  single match and a prefixed name are left alone.
- The declared view carries the pick fields, so an edit from "top 20 stocks" to
  "all stocks" shows in the change block.

Controls: a server note that already carries a did-you-mean triggers no
instruments read. A crypto `top_n` dry run resolves too with the switch on, so
its preview holds the count the save stores (Q-9505); off, it makes no call and
keeps HEAD's block (`test_compose_dry_run_cap.py`).

Seed (in process): `_uses_pick_model` answering False makes a picks dry run skip
the resolve (red); the unpatched call resolves (control).
"""

from __future__ import annotations

from typing import Any

import pytest
from keel.tools.outcomes import OUTCOMES, ToolContext, _bootstrap
from keel.tools.outcomes._toolsets import xyz_active_context


@pytest.fixture(autouse=True)
def _universe_picks_on(monkeypatch):
    """KEEL_UNIVERSE_PICKS on: this module pins the picks words (the ON arm); the OFF
    arm, main's words, is ``libs/pipeline_engine/universe_picks_switch_off_test.py``."""
    from pipeline_engine import universe_picks_switch as _sw

    monkeypatch.setenv(_sw.ENV_VAR, "on")
    _sw.reset_universe_picks_switch()
    yield
    _sw.reset_universe_picks_switch()


_RESOLVE = "/v1/universe/resolve"
_INSTRUMENTS = "/v1/universe/instruments"
_PARSE = "/v1/strategies/parse"
_PIPELINE = 'Pipeline([ROC(period=8)], name="s")\n'


def _src(universe: str) -> str:
    return f"{universe}\n\n{_PIPELINE}"


TWO_PICKS = _src(
    'Universe(mode="top_volume", picks=[{"classes": ["crypto"], "top_n": 2}, '
    '{"classes": ["stocks"], "top_n": 1, "min_history": "180d"}])'
)
ALL_STOCKS = _src('Universe(mode="top_volume", asset_classes=["stocks"], all=True)')
CRYPTO = _src('Universe(mode="top_volume", top_n=30, market="perp")')
BASKET = _src('Universe(mode="manual", symbols=["BTC", "NVDA", "GOLD", "OIL"], market="perp")')

PICK_COUNTS = [
    {
        "classes": ["crypto"],
        "size": {"top_n": 2},
        "min_history": None,
        "pool": 179,
        "after_history_floor": 179,
        "taken": 2,
    },
    {
        "classes": ["stocks"],
        "size": {"top_n": 1},
        "min_history": "180d",
        "pool": 107,
        "after_history_floor": 84,
        "taken": 1,
    },
]

INSTRUMENTS = [
    {"symbol": "BTC", "status": "active", "asset_class": "crypto"},
    {
        "symbol": "xyz:NVDA",
        "status": "active",
        "asset_class": "stocks",
        "display_name": "NVDA",
        "keywords": ["nvidia"],
    },
    {
        "symbol": "xyz:GOLD",
        "status": "active",
        "asset_class": "commodities",
        "display_name": "GOLD",
        "keywords": ["xau"],
    },
    {
        "symbol": "xyz:CL",
        "status": "active",
        "asset_class": "commodities",
        "display_name": "WTIOIL",
        "keywords": ["oil", "wti"],
    },
    {
        "symbol": "xyz:BRENTOIL",
        "status": "active",
        "asset_class": "commodities",
        "display_name": "BRENTOIL",
        "keywords": ["oil", "brent"],
    },
]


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
        return self.answers.get(path, {})

    def post(self, path: str, json: dict | None = None, **params: Any) -> Any:
        self.calls.append(("POST", path, json))
        answer = self.answers.get(path, {})
        if isinstance(answer, Exception):
            raise answer
        return answer

    def paths(self, method: str, path: str) -> list[Any]:
        return [body for m, p, body in self.calls if (m, p) == (method, path)]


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


def _dry_run(source: str, client: _Client, *, live: bool = False) -> dict:
    handler = OUTCOMES["keel_strategy_compose"].handler
    args = {"source": source, "dry_run": True}
    if live:
        with xyz_active_context(True):
            return handler(args, ToolContext(api_client=client)).to_envelope()
    return handler(args, ToolContext(api_client=client)).to_envelope()


def _resolution(symbols: list[str], **extra: Any) -> dict:
    return {"resolved": symbols, "resolved_at": "2026-12-07T00:00:00+00:00", **extra}


# ── the dry run resolves a picks universe and carries the counts ────────────


def test_two_picks_resolve_and_carry_the_label_and_pick_counts(stub_validation):
    client = _Client(
        {
            _RESOLVE: _resolution(
                ["BTC", "ETH", "xyz:NVDA"],
                class_counts={"crypto": 2, "stocks": 1},
                label="Top 2 crypto + Top 1 stocks · 6+ months listed",
                running_text="the 2 most traded crypto perps and the most traded stock listed at least six months",
                pick_counts=PICK_COUNTS,
                total=3,
            )
        }
    )
    u = _dry_run(TWO_PICKS, client)["universe"]
    (body,) = client.paths("POST", _RESOLVE)
    assert body["picks"] == [
        {"classes": ["crypto"], "top_n": 2},
        {"classes": ["stocks"], "top_n": 1, "min_history": "180d"},
    ]
    assert "top_n" not in body and "asset_classes" not in body
    assert u["source"] == "resolved" and u["resolved_count"] == 3
    assert u["picks"] == body["picks"]
    assert u["label"] == "Top 2 crypto + Top 1 stocks · 6+ months listed"
    assert u["running_text"].startswith("the 2 most traded crypto perps")
    assert u["pick_counts"] == PICK_COUNTS and u["total"] == 3
    assert u["class_counts"] == {"crypto": 2, "stocks": 1}


def test_all_stocks_resolves_and_reports_all_as_declared(stub_validation):
    client = _Client({_RESOLVE: _resolution(["xyz:NVDA", "xyz:TSLA"], class_counts={"stocks": 2})})
    u = _dry_run(ALL_STOCKS, client)["universe"]
    (body,) = client.paths("POST", _RESOLVE)
    assert body["all"] is True and body["asset_classes"] == ["stocks"] and "top_n" not in body
    assert u["all"] is True and u["asset_classes"] == ["stocks"]
    assert "label" not in u  # an older server reports none; nothing is guessed


def test_a_crypto_dry_run_resolves_its_count(stub_validation):
    """Q-9505: with the switch on, a flat crypto `top_n` resolves on the dry run
    (one call, the declaration as written), so the block holds the resolved
    list; a venue that supplies the whole `top_n` writes nothing down."""
    client = _Client({_RESOLVE: _resolution([f"C{i:02d}" for i in range(30)])})
    u = _dry_run(CRYPTO, client)["universe"]
    assert client.paths("POST", _RESOLVE) == [{"mode": "top_volume", "market": "perp", "top_n": 30}]
    assert u["source"] == "resolved" and u["resolved_count"] == 30
    assert "top_n_written_down" not in u and "note" not in u


def test_seed_a_pick_model_reading_of_false_skips_the_resolve(stub_validation, monkeypatch):
    """SEED: `_uses_pick_model` answering False leaves a picks dry run unresolved."""
    import keel.tools.outcomes.strategy_compose as mod

    with monkeypatch.context() as seed:
        seed.setattr(mod, "_uses_pick_model", lambda u: False)
        client = _Client({_RESOLVE: _resolution(["BTC"], pick_counts=PICK_COUNTS)})
        seeded = _dry_run(TWO_PICKS, client)["universe"]
        assert client.paths("POST", _RESOLVE) == [] and seeded["source"] == "unresolved"  # red arm
    client = _Client({_RESOLVE: _resolution(["BTC"], pick_counts=PICK_COUNTS)})
    control = _dry_run(TWO_PICKS, client)["universe"]
    assert len(client.paths("POST", _RESOLVE)) == 1 and control["pick_counts"] == PICK_COUNTS


# ── the header's total and label ────────────────────────────────────────────


def _parse_answer(source: str) -> dict:
    """What `/v1/strategies/parse` answers: a graph with the declared universe."""
    from pipeline_engine.dsl.parser import parse_strategy

    u = parse_strategy(source).universe
    universe = {"mode": u.mode, "market": u.market}
    if u.symbols:
        universe["symbols"] = list(u.symbols)
    if u.top_n is not None:
        universe["top_n"] = u.top_n
    return {
        "name": "s",
        "graph": {
            "globals": {"target_timeframe": "1d"},
            "universe": universe,
            "execution": {},
            # `_strategy_view._blocks` reads the top-level list under `blocks` or `steps`.
            "steps": [{"type": "component", "name": "ROC", "params": {"period": 8}}],
        },
    }


def test_the_header_total_is_the_resolved_count_and_the_label_the_servers(stub_validation):
    note = "Resolved 1 of 4 symbols: BTC. Dropped NVDA, GOLD, OIL — not a Hyperliquid perp symbol Keel recognizes."
    client = _Client(
        {
            _RESOLVE: _resolution(
                ["BTC"],
                resolution_note=note,
                dropped=["NVDA", "GOLD", "OIL"],
                class_counts={"crypto": 1},
                label="Manual basket · 1 market",
                total=1,
            ),
            _INSTRUMENTS: INSTRUMENTS,
            _PARSE: _parse_answer(BASKET),
        }
    )
    env = _dry_run(BASKET, client, live=True)
    header = env["view"]["header"]["universe"]
    assert header["total"] == 1  # not the four typed names (MIN-5)
    assert header["label"] == "Manual basket · 1 market"


def test_without_a_resolution_the_header_is_heads(stub_validation):
    """Control: a crypto dry run's header counts the declared top_n, HEAD's words."""
    client = _Client({_PARSE: _parse_answer(CRYPTO)})
    env = _dry_run(CRYPTO, client)
    header = env["view"]["header"]["universe"]
    assert header == {"label": "Top 30 by volume · HL perps", "total": 30, "symbols": []}


# ── bare-name did-you-mean (chat M7) ────────────────────────────────────────


def test_bare_names_the_server_left_bare_get_a_did_you_mean(stub_validation):
    note = "Resolved 1 of 4 symbols: BTC. Dropped NVDA, GOLD, OIL — not a Hyperliquid perp symbol Keel recognizes."
    client = _Client(
        {
            _RESOLVE: _resolution(["BTC"], resolution_note=note, dropped=["NVDA", "GOLD", "OIL"]),
            _INSTRUMENTS: INSTRUMENTS,
        }
    )
    u = _dry_run(BASKET, client)["universe"]
    (params,) = client.paths("GET", _INSTRUMENTS)
    assert params["include_unclassified"] == "true" and "stocks" in params["asset_classes"]
    # NVDA by ticker, GOLD by ticker; OIL is a keyword two markets share: nothing guessed.
    assert u["did_you_mean"] == {"NVDA": "xyz:NVDA", "GOLD": "xyz:GOLD"}
    assert u["note"] == (
        note + " Did you mean NVDA is listed as xyz:NVDA, GOLD is listed as xyz:GOLD? "
        "Write the listed symbol."
    )
    assert u["dropped"] == ["NVDA", "GOLD", "OIL"]


def test_a_note_that_already_suggests_triggers_no_read(stub_validation):
    """Control: the server's own did-you-mean (a scoped resolve) is left alone."""
    note = (
        "Resolved 1 of 2 symbols: BTC. Dropped NVDA — not a Hyperliquid perp symbol Keel "
        "recognizes; did you mean xyz:NVDA?"
    )
    client = _Client(
        {
            _RESOLVE: _resolution(["BTC"], resolution_note=note, dropped=["NVDA"]),
            _INSTRUMENTS: INSTRUMENTS,
        }
    )
    u = _dry_run(_src('Universe(mode="manual", symbols=["BTC", "NVDA"])'), client)["universe"]
    assert client.paths("GET", _INSTRUMENTS) == []
    assert "did_you_mean" not in u and u["note"] == note


def test_a_prefixed_or_unmatched_name_gets_no_suggestion(stub_validation):
    note = (
        "Resolved 1 of 3 symbols: BTC. Dropped para:AVGO — listed on Hyperliquid's para dex, "
        "which Keel does not trade; ZZZ — not a Hyperliquid perp symbol Keel recognizes."
    )
    client = _Client(
        {
            _RESOLVE: _resolution(["BTC"], resolution_note=note, dropped=["para:AVGO", "ZZZ"]),
            _INSTRUMENTS: INSTRUMENTS,
        }
    )
    u = _dry_run(_src('Universe(mode="manual", symbols=["BTC", "para:AVGO", "ZZZ"])'), client)[
        "universe"
    ]
    assert "did_you_mean" not in u and u["note"] == note


def test_an_instruments_failure_leaves_the_block_alone(stub_validation):
    note = "Resolved 1 of 2 symbols: BTC. Dropped NVDA — not a Hyperliquid perp symbol Keel recognizes."

    class _Failing(_Client):
        def get(self, path: str, **params: Any) -> Any:
            raise RuntimeError("down")

    client = _Failing({_RESOLVE: _resolution(["BTC"], resolution_note=note, dropped=["NVDA"])})
    u = _dry_run(_src('Universe(mode="manual", symbols=["BTC", "NVDA"])'), client)["universe"]
    assert "did_you_mean" not in u and u["note"] == note


# ── the declared view ───────────────────────────────────────────────────────


def test_a_size_change_shows_in_the_change_block():
    from keel.tools.outcomes._declarations import declarations_between

    stocks = _src('Universe(mode="top_volume", top_n=20, asset_classes=["stocks"])')
    assert declarations_between(stocks, ALL_STOCKS) == {
        "universe": {"all": {"a": None, "b": True}, "top_n": {"a": 20, "b": None}}
    }
    assert declarations_between(CRYPTO, TWO_PICKS) == {
        "universe": {
            "picks": {
                "a": None,
                "b": [
                    {"classes": ["crypto"], "top_n": 2},
                    {"classes": ["stocks"], "top_n": 1, "min_history": "180d"},
                ],
            },
            "top_n": {"a": 30, "b": None},
        }
    }


# ── G8 preview (Q-9334, exist F-04): an edit that adds named markets ──────────
#
# The F-04 repro: the saved strategy ranks the top 3 crypto; the edit keeps the
# list and adds inclusions. The save keeps the ranking and adds the names (G8),
# so the dry run must preview exactly that, through the server's same decision.
# Seeded (in process, scratch plugin): `_named_additions_prior` answering None
# makes the edit's dry run show the carried 3 with no named markets and no
# resolve call (red); the unpatched call previews 5 with kept_ranking (control).

_SID = "str_g8"
_HEAD_PATH = f"/v1/strategies/{_SID}/versions/HEAD/source"
_SAVED = _src(
    'Universe(mode="top_volume", top_n=3, market="perp", resolved=["BTC", "ETH", "SOL"], '
    'resolved_at="2026-07-06T20:37:14+00:00")'
)
_EDITED = _SAVED.replace('market="perp",', 'market="perp", inclusions=["xyz:GOLD", "xyz:NVDA"],')


def _edit_dry_run(source: str, client: _Client) -> dict:
    handler = OUTCOMES["keel_strategy_compose"].handler
    with xyz_active_context(True):
        return handler(
            {"source": source, "strategy_id": _SID, "dry_run": True}, ToolContext(api_client=client)
        ).to_envelope()


def _g8_client() -> _Client:
    return _Client(
        {
            _HEAD_PATH: {"source": _SAVED, "sequence_number": 1},
            _RESOLVE: _resolution(
                ["BTC", "ETH", "SOL", "xyz:GOLD", "xyz:NVDA"],
                kept_ranking=True,
                resolution_note="Kept the 3 markets ranked 2026-07-06T20:37:14+00:00 and added xyz:GOLD, xyz:NVDA.",
                label="Top 3 by volume · Crypto + 2 named",
                total=5,
            ),
        }
    )


def test_an_edit_adding_named_markets_previews_the_kept_ranking(stub_validation):
    assert "resolved=" in _EDITED and "inclusions=" in _EDITED  # non-vacuity: the list is carried
    client = _g8_client()
    u = _edit_dry_run(_EDITED, client)["universe"]
    (body,) = client.paths("POST", _RESOLVE)
    assert body["prior_source"] == _SAVED  # the save's own input, HEAD's source
    assert body["current_resolved"] == ["BTC", "ETH", "SOL"]
    assert u["resolved_count"] == 5 and u["kept_ranking"] is True
    assert u["note"].startswith("Kept the 3 markets ranked")


def test_control_an_unchanged_universe_and_an_off_switch_make_no_extra_read(
    stub_validation, monkeypatch
):
    """Nothing added (the saved inclusions already hold them), no strategy_id, or the switch off: the dry run is
    HEAD's (no HEAD read, no resolve)."""
    client = _g8_client()
    client.answers[_HEAD_PATH] = {"source": _EDITED, "sequence_number": 2}
    _edit_dry_run(_EDITED, client)
    assert client.paths("POST", _RESOLVE) == []
    client = _g8_client()
    _dry_run(_EDITED, client, live=True)
    assert client.paths("GET", _HEAD_PATH) == [] and client.paths("POST", _RESOLVE) == []
    from pipeline_engine import universe_picks_switch as sw

    monkeypatch.delenv(sw.ENV_VAR, raising=False)
    sw.reset_universe_picks_switch()
    client = _g8_client()
    u = _edit_dry_run(_EDITED, client)["universe"]
    assert client.paths("GET", _HEAD_PATH) == [] and client.paths("POST", _RESOLVE) == []
    assert "kept_ranking" not in u and u["resolved_count"] == 3  # HEAD's preview: the carried list
