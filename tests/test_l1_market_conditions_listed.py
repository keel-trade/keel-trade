"""The hosted connector keeps a running book's held and settled banners (open list L1-21, Q-9186).

keel-api serves `market_conditions` on a deployment row (hip3-markets S05 §5.8.1: SETTLED, HELD, WINDING_DOWN,
OI_CAPPED, … each with the server's own `detail` sentence) and leaves it off when there is nothing to say. The listed
projection keeps an allow-list of row fields (`LISTED_DEPLOYMENT_FIELDS`), which did not name it, so an agent on the
hosted connector never learned that a market it trades was held or settled.

Seed (reversed by reversing the edit): `"market_conditions"` out of `LISTED_DEPLOYMENT_FIELDS` → the overview and
portfolio arms red; the clean-row control stays green.
"""

from __future__ import annotations

from keel.tools.outcomes._listed_projection import listed_live_data


CONDITION = {
    "kind": "HELD",
    "detail": "xyz:NVDA is held: the venue halted it and has not said why.",
    "markets": [{"symbol": "xyz:NVDA", "market_text": "NVDA (xyz)", "at": "2026-12-16T12:00:00Z"}],
}
ROW = {
    "deployment_id": "dep_a",
    "name": "Momentum",
    "status": "LIVE",
    "org_id": "org_x",
    "market_conditions": [CONDITION],
}


def test_an_overview_row_keeps_its_market_conditions():
    out = listed_live_data("overview", dict(ROW))
    assert out["market_conditions"] == [CONDITION]
    assert "org_id" not in out  # the allow-list still holds


def test_a_portfolio_row_keeps_its_market_conditions():
    out = listed_live_data("portfolio", {"deployments": [dict(ROW)]})
    assert out["deployments"][0]["market_conditions"] == [CONDITION]


def test_CONTROL_a_clean_row_carries_none():
    row = {k: v for k, v in ROW.items() if k != "market_conditions"}
    assert "market_conditions" not in listed_live_data("overview", row)
