"""``keel_indicator_screen`` and the inputs it shares (agentic-finance spec 04 §A; contracts "SDK, CLI and tool names").

The bodies are the Indicators API's own shapes (``services/indicator-api`` ``formats.py``) plus lane Q's ``billing``.

SEEDS (each reversed by edit): the ``dry_run is not True`` check in ``_orders.dry_run_answer`` removed reds
``test_a_service_that_ignores_dry_run_is_never_read_as_one``; ``funding`` left out of
``_base.LISTED_REFUSED_ARGUMENTS`` reds ``test_a_listed_host_never_publishes_funding_and_refuses_it``.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from keel.errors import EntitlementError, KeelError, UsageError
from keel.tools.outcomes import OUTCOMES, _bootstrap, _orders, _toolsets
from keel.tools.outcomes import indicator_screen as tool
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._mcp_adapter import _make_handler
from keel.tools.outcomes._toolsets import LEVEL1_CAPABILITIES, Level1State, level1_context


_bootstrap()

ON = Level1State(on=True, capabilities=LEVEL1_CAPABILITIES)
NAME = "keel_indicator_screen"
BAR = "2026-12-22T20:00:00Z"
META = {"indicator": "rsi", "settings": {"period": 14}, "tf": "1h", "cells": 3}
LATEST = {
    "meta": META,
    "data": [
        {"coin": "BTC", "value": 61.23456789, "bar": BAR},
        {"coin": "ETH", "value": 71.5, "bar": BAR},
        {"coin": "NEW", "value": None, "bar": BAR},
    ],
    "billing": {"funding": "plan", "units": 3},
}


class Client:
    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def get(self, path, *, funding=None, **params):
        self.calls.append((path, params, funding))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def call(args, answer, **ctx):
    client = Client(answer)
    with level1_context(ON):
        out = OUTCOMES[NAME].handler(args, ToolContext(api_client=client, **ctx)).to_envelope()
    return out, client


@pytest.fixture
def listed(monkeypatch):
    monkeypatch.setenv("KEEL_SERVER_PROFILE", "listed")
    monkeypatch.setenv("KEEL_EXECUTION_MODE", "hosted")


def test_what_is_rsi_on_btc_now_is_one_call_with_defaults():
    out, client = call({"slug": "RSI", "universe": "BTC, ETH,NEW"}, LATEST)
    assert client.calls == [
        ("/v1/indicators/rsi", {"universe": "BTC,ETH,NEW", "tf": "1h", "at": "latest"}, None)
    ]
    assert out["rows"] == [
        {"coin": "ETH", "value": 71.5},
        {"coin": "BTC", "value": 61.2346},
        {"coin": "NEW", "value": None},
    ]
    assert out["as_of"] == BAR and out["cells"] == 3
    assert out["summary"] == (
        "RSI (relative strength index) (period 14) on 1h bars, at the close of 22 Dec 2026 at 20:00 UTC: 3 coins, "
        "highest value first."
    )
    assert any("too few bars" in n for n in out["notes"])


def test_rank_and_top_order_and_cut_the_rows_and_say_so():
    out, _ = call({"slug": "rsi", "universe": "all", "rank": "lowest", "top": 1}, LATEST)
    assert out["rows"] == [{"coin": "BTC", "value": 61.2346}]
    assert "1 of 3 coins, lowest value first" in out["summary"]


def test_the_latest_values_offer_the_history_and_the_history_offers_the_component():
    out, _ = call({"slug": "rsi", "universe": "BTC,ETH", "params": {"period": 21}}, LATEST)
    offered = out["next_call"]
    assert offered["tool"] == NAME and offered["args"] == {
        "slug": "rsi",
        "universe": "ETH",
        "timeframe": "1h",
        "mode": "history",
        "params": {"period": 21},
    }
    index = ["2026-12-22T18:00:00Z", "2026-12-22T19:00:00Z"]
    body = {"meta": META, "index": index, "values": {"ETH": [1.0, None]}}
    out, _ = call({"slug": "rsi", "universe": "ETH", "mode": "history"}, body)
    assert out["next_call"]["tool"] == "keel_components_get" and out["next_call"]["args"] == {
        "name": "RSI"
    }
    assert out["bars"] == {"first": index[0], "last": index[1], "count": 2, "every": "1h"}
    assert out["rows"] == [{"coin": "ETH", "last": None, "values": [1.0, None]}]


NOW = datetime(2026, 12, 22, 20, 17, tzinfo=timezone.utc)


def query(**args):
    entry = tool.find_indicator(args.pop("slug", "rsi"))
    return tool.build_query(args, entry, NOW)


def test_history_defaults_to_a_hundred_bars_on_the_grid_and_a_long_one_asks_for_the_summary():
    assert query(universe="BTC", mode="history") == {
        "universe": "BTC",
        "tf": "1h",
        "start": "2026-12-18T16:00Z",
    }
    asked = query(
        universe="top:50", mode="history", start="2026-01-01", end="2026-02-01", timeframe="1d"
    )
    assert asked["start"], asked["end"] == ("2026-01-01T00:00Z", "2026-02-01T00:00Z")
    assert asked["format"] == "summary"  # 50 coins times 31 bars
    assert "format" not in query(
        universe="top:10", mode="history", start="2026-01-01", end="2026-02-01", timeframe="1d"
    )
    body = {
        "meta": {**META, "window": {"start": "2026-01-01T00:00:00Z"}},
        "data": [
            {
                "coin": "BTC",
                "last": 5,
                "last_bar": BAR,
                "mean": 4,
                "min": 1,
                "max": 9,
                "last_percentile": 50,
            }
        ],
    }
    out, _ = call({"slug": "rsi", "universe": "all", "mode": "history"}, body)
    assert out["rows"] == [{"coin": "BTC", "last": 5, "mean": 4, "min": 1, "max": 9}]
    assert "longer than one answer carries bar by bar" in out["summary"]


@pytest.mark.parametrize(
    ("args", "said"),
    [
        ({"slug": "rssi", "universe": "BTC"}, "rsi"),
        ({"slug": "funding", "universe": "BTC"}, "keel_screener_run"),
        ({"slug": "rsi", "universe": " "}, "top:50"),
        ({"slug": "rsi", "universe": "BTC", "params": {"length": 9}}, "period (default 14)"),
        ({"slug": "rsi", "universe": "BTC", "start": "2026-01-01"}, 'mode="history"'),
        ({"slug": "rsi", "universe": "BTC", "mode": "history", "start": "last week"}, "2026-01-01"),
    ],
)
def test_what_the_tool_can_refuse_is_refused_before_a_request(args, said):
    client = Client(LATEST)
    with level1_context(ON), pytest.raises(UsageError) as err:
        OUTCOMES[NAME].handler(args, ToolContext(api_client=client))
    assert said in f"{err.value} {err.value.suggestion}" and client.calls == []


def test_the_services_fix_is_the_next_step():
    refused = UsageError("period must be between 2 and 1000", error_code="arg_out_of_range")
    refused.detail = {
        "code": "arg_out_of_range",
        "fix": "use period=14 (default) or any integer 2..1000",
    }
    with pytest.raises(KeelError) as err:
        call({"slug": "rsi", "universe": "BTC", "params": {"period": 1}}, refused)
    assert err.value.suggestion == "Use period=14 (default) or any integer 2..1000."


def test_a_setting_out_of_its_range_names_the_call_that_works():
    """agentic-finance F10 (one refused call in every rig pass, no next call). Seed: ``err.next_call = call`` removed
    reds the first two."""

    def refused_with(params, param="period", code="arg_out_of_range"):
        refused = UsageError("out of range", error_code=code)
        refused.detail = {"code": code, "fix": "use another", "param": param}
        args = {"slug": "rsi", "universe": "BTC", "params": params}
        with level1_context(ON), pytest.raises(KeelError) as err:
            OUTCOMES[NAME].handler(args, ToolContext(api_client=Client(refused)))
        with level1_context(ON):
            return err.value.to_envelope().get("next_call")

    low = refused_with({"period": 1})
    assert (low["tool"], low["args"]) == (
        NAME,
        {"slug": "rsi", "universe": "BTC", "params": {"period": 2}},
    )
    assert refused_with({"period": 5000})["args"]["params"] == {"period": 1000}
    # Controls: a value this release's range allows, a setting it does not know, and another refusal guess nothing.
    assert refused_with({"period": 50}) is None
    assert refused_with({"period": 1}, param="length") is None
    assert refused_with({"period": 1}, code="invalid_arg") is None


def test_a_price_level_indicator_says_its_order_is_not_a_comparison():
    body = {**LATEST, "meta": {**META, "settings": {"period": 20}}}
    out, _ = call({"slug": "sma", "universe": "BTC,ETH,NEW"}, body)
    assert any("own price units" in n for n in out["notes"])
    out, _ = call({"slug": "rsi", "universe": "BTC,ETH,NEW"}, body)
    assert not any("own price units" in n for n in out["notes"])  # control


@pytest.mark.parametrize(
    "body", [{}, {"meta": META}, {"meta": META, "data": [{"coin": "BTC"}]}, []]
)
def test_a_body_it_cannot_read_raises(body):
    with pytest.raises(KeelError) as err:
        call({"slug": "rsi", "universe": "BTC"}, body)
    assert err.value.error_code == "invalid_response"


# ── the dry run ──────────────────────────────────────────────────────────────

DRY = {
    "dry_run": True,
    "resolved": {"indicator": "rsi@1", "coins": 50, "bars": 1},
    "reused": False,
    "cost": {"funding": "plan", "units": 50},
    "effects": [],
}


@pytest.mark.parametrize("ctx", [{}, {"dry_run": True}], ids=["mcp", "cli"])
def test_a_dry_run_says_what_it_would_use_and_offers_the_call(ctx):
    args = {"slug": "rsi", "universe": "top:50", **({} if ctx else {"dry_run": True})}
    out, client = call(args, DRY, **ctx)
    assert client.calls[0][1]["dry_run"] == "true"
    assert out["summary"] == (
        "Nothing ran, nothing was saved and nothing was used. It would use 50 indicator values from the plan's "
        "allowance."
    )
    assert out["resolved"] == DRY["resolved"]
    assert out["next_call"]["args"] == {"slug": "rsi", "universe": "top:50"}


def test_a_service_that_ignores_dry_run_is_never_read_as_one():
    with pytest.raises(KeelError) as err:
        call({"slug": "rsi", "universe": "BTC", "dry_run": True}, LATEST)
    assert err.value.detail == {"reason": "dry_run_not_confirmed"}


@pytest.mark.parametrize(
    "cost", [None, {}, {"units": {"teapots": 1}}, {"units": True}, {"quote": {}}]
)
def test_a_cost_it_cannot_read_is_never_shown_as_free(cost):
    with pytest.raises(KeelError):
        call({"slug": "rsi", "universe": "BTC", "dry_run": True}, {**DRY, "cost": cost})


def test_the_cli_dry_run_is_refused_when_the_service_has_none():
    """The CLI hands ``--dry-run`` on the context, which the level 1 guard does not read."""
    with level1_context(Level1State(on=True, capabilities=frozenset({"records"}))):
        with pytest.raises(UsageError) as err:
            _orders.asked_dry_run("keel_backtest_run", {}, ToolContext(dry_run=True))
        assert err.value.detail["reason"] == "level1_input_unsupported"
        assert _orders.asked_dry_run("keel_backtest_run", {}, ToolContext()) is False


# ── what pays ────────────────────────────────────────────────────────────────


def test_funding_reaches_the_client_and_a_quote_is_said_locally():
    quote = {
        **DRY,
        "cost": {
            "funding": "x402",
            "quote": {"price_usd": "0.02", "expires_at": "2026-12-22T21:00:00Z"},
        },
    }
    out, client = call(
        {"slug": "rsi", "universe": "BTC", "dry_run": True, "funding": "x402"}, quote
    )
    assert client.calls[0][2] == "x402"
    assert "It would cost $0.02 in USDC" in out["summary"]
    _, client = call({"slug": "rsi", "universe": "BTC"}, LATEST)
    assert client.calls[0][2] is None  # control: none named, none sent


NEVER_HOSTED = ("x402", "USDC", "wallet", "price", "pay", "upgrade", "$")


def test_a_listed_host_never_publishes_funding_and_refuses_it(listed):
    from keel.tools.outcomes._mcp_adapter import effective_input_schema

    new = Level1State(on=True, capabilities=LEVEL1_CAPABILITIES, hosted_definitions="new")
    with level1_context(new):
        for name in ("keel_indicator_screen",):
            schema = effective_input_schema(OUTCOMES[name])
            assert "funding" not in schema["properties"], name
            assert "dry_run" in schema["properties"], name  # control: only funding is withheld
        run = _make_handler(OUTCOMES[NAME], frozenset())
        refused = json.loads(run(slug="rsi", universe="BTC", funding="x402"))
        assert "unexpected argument(s) funding" in json.dumps(refused)
        with pytest.raises(UsageError):
            _orders.funding_given(NAME, {"funding": "plan"}, ToolContext())


def test_a_hosted_answer_names_no_price_or_payment(listed):
    new = Level1State(on=True, capabilities=LEVEL1_CAPABILITIES, hosted_definitions="new")
    for args, body in (
        ({"slug": "rsi", "universe": "BTC,ETH,NEW"}, LATEST),
        ({"slug": "rsi", "universe": "BTC", "dry_run": True}, DRY),
    ):
        with level1_context(new):
            out = OUTCOMES[NAME].handler(args, ToolContext(api_client=Client(body))).to_envelope()
        said = json.dumps(out)
        assert not [w for w in NEVER_HOSTED if w in said], said
        assert "billing" not in out and "funding" not in out.get("cost", {})
    with (
        level1_context(new),
        pytest.raises(KeelError),
    ):  # a quote on a listed host is refused, never shown
        _orders.dry_run_answer(
            NAME, {**DRY, "cost": {"quote": {"price_usd": "0.02"}}}, {}, unit="indicator_cells"
        )


def test_the_plan_limit_is_the_plan_limit_wall():
    from keel.tools.outcomes._handoff import HandoffRequired

    limit = EntitlementError(
        "indicator cells allowance used",
        input={
            "unit": "indicator_cells",
            "unit_label": "indicator values",
            "limit": 2000,
            "current": 2000,
        },
    )
    limit.recovery_tool = None  # as translate_http_error's plan-limit branch sets it
    with pytest.raises(HandoffRequired):
        call({"slug": "rsi", "universe": "BTC"}, limit)
    with pytest.raises(EntitlementError):  # control: a scope refusal is not a plan limit
        call({"slug": "rsi", "universe": "BTC"}, EntitlementError("scope missing"))


def test_a_prompt_prints_the_coins_and_the_next_command():
    from keel.tools.outcomes._cli_human import human_view

    out, _ = call({"slug": "rsi", "universe": "BTC,ETH,NEW"}, LATEST)
    out["next_call"]["command"] = "keel indicator screen rsi"
    lines = human_view(NAME, out)
    assert (
        "  ETH  71.5" in lines and "  NEW  none" in lines and "Indicator values used: 3." in lines
    )
    assert "next: keel indicator screen rsi" in lines
    out, _ = call({"slug": "rsi", "universe": "top:50", "dry_run": True}, DRY)
    lines = human_view(NAME, out)
    assert lines[0].startswith("Nothing ran") and not any("rows" in line for line in lines)


# ── the bundled catalog ──────────────────────────────────────────────────────


def test_the_bundled_catalog_is_the_services_and_carries_no_price():
    source = (
        Path(__file__).resolve().parents[4]
        / "services/indicator-api/catalog/indicator_api_catalog.json"
    )
    if not source.exists():
        pytest.skip("not in the monorepo (the public mirror ships the SDK alone)")
    served = json.loads(source.read_text())
    bundled = tool.catalog()
    assert [e["slug"] for e in bundled["indicators"]] == [e["slug"] for e in served["indicators"]]
    for mine, theirs in zip(bundled["indicators"], served["indicators"], strict=True):
        args = theirs["versions"][str(theirs["latest"])]["args"]
        assert [(a["name"], a["default"]) for a in mine["args"]] == [
            (a["name"], a["default"]) for a in args
        ]
    assert bundled["timeframes"] == tool.INPUT_SCHEMA["properties"]["timeframe"]["enum"]
    assert "$" not in json.dumps(bundled)


def test_it_is_off_until_the_service_lists_it():
    assert "indicators" in LEVEL1_CAPABILITIES
    off = Level1State(on=True, capabilities=LEVEL1_CAPABILITIES - {"indicators"})
    with level1_context(off):
        assert not _toolsets.level1_tool_served(NAME)
    with level1_context(ON):
        assert _toolsets.level1_tool_served(NAME)
