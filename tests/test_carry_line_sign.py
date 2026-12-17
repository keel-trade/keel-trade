"""Q-10632 (L4-C3 Sonnet, baseline): a backtest answer held the run's carry twice with opposite signs and no word.

``view.metrics.carry`` is the carry as P&L (plus when the strategy received funding); ``metrics_raw.funding
.cumulative_funding`` is the same money as a cost (plus when it paid). L4-C3's answer read ``carry: 3239.88`` beside
``cumulative_funding: -3239.88``, and the agent could not tell the person whether carry was income. The view now says
which way it went, in words, in ``view.carry_line`` and in the evidence text every host relays."""

from keel.tools.outcomes._backtest_view import build_backtest_view, carry_line

#: L4-C3-sonnet-l1off-j4 s1/07: the worker's funding block for a run that RECEIVED 3,239.88 in carry.
_RECEIVED = {"cumulative_funding": -3239.877318388203}


def _detail(funding: dict) -> dict:
    return {
        "id": "btr_x",
        "status": "COMPLETED",
        "strategy_name": "Carry test",
        "sequence_number": 1,
        "start_date": "2024-08-15",
        "end_date": "2026-12-16",
        "metrics": {
            "total_return_pct": 67.0,
            "max_drawdown_pct": -21.8,
            "sharpe": 0.94,
            "win_rate_pct": 47.4,
            "funding_included": True,
            "funding": funding,
        },
    }


def test_received_carry_says_received_in_the_view_and_the_text():
    """SEED (reversed by reversing the edit): `carry_line` returns the paid branch for a positive carry -> red."""
    view = build_backtest_view(_detail(_RECEIVED), size="evidence")
    # The P&L sign, as before: received is plus.
    assert view["metrics"]["carry"] > 0
    assert view["carry_line"] == "Carry received $3,239.88: funding paid to the strategy, counted in the return."
    assert view["carry_line"] in view["markdown"]


def test_paid_carry_says_paid():
    view = build_backtest_view(_detail({"cumulative_funding": 1456.52}), size="evidence")
    assert view["metrics"]["carry"] < 0
    assert view["carry_line"].startswith("Carry paid $1,456.52: funding the strategy paid")


def test_no_carry_modelled_has_no_line():
    """Control: a run the worker marked `funding_included: false` claims no carry, so no line either."""
    detail = _detail(_RECEIVED)
    detail["metrics"]["funding_included"] = False
    view = build_backtest_view(detail, size="evidence")
    assert "carry" not in view["metrics"] and "carry_line" not in view
    assert carry_line({}) is None and carry_line({"carry": 0.0}) == "No carry paid or received."


def test_the_receipt_stays_one_line():
    """Control: the receipt is ONE line plus the link (its own guard); the carry line is the evidence block's."""
    view = build_backtest_view(_detail(_RECEIVED), url="https://x/b")
    assert len(view["markdown"].strip().splitlines()) == 2
    assert "carry_line" in view
