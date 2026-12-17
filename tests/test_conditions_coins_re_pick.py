"""Q-10680: a run's ``conditions.coins`` carries why the run did not hold a listed coin (``why``) and a re-pick's
left-out names (``picked_out``), as the record route serves them. L4-C2 (both models) read the route's "have none"
for coins a re-pick dropped and told the person they had no data.

Seeded red (2026-12-17, reverted by reversing the edit): the pass-through's key list back to
``("named", "no_data", "line")`` reds the re-pick arm; the no-data control stays green.
"""

from __future__ import annotations

from keel.tools.outcomes import _bootstrap


_bootstrap()

_RECORD = {"record": {"coverage": {"coins": {"in_run": ["AAVE", "BTC", "ETH", "HYPE"]}}}}


def test_a_re_pick_rides_with_its_reason_and_the_coins_it_left_out() -> None:
    from keel.tools.outcomes._backtest_view import conditions_block

    gap = {
        "named": 5,
        "with_data": 3,
        "no_data": [],
        "picked_out": ["AVAX", "LINK"],
        "why": "re_pick",
        "line": "5 coins in the version's list (picked 2026-07-06); the run picked its coins by the rule again on"
        " 2026-12-17, and 3 of the list are in it (AVAX, LINK are not: the pick left them out, which says nothing"
        " about their data); the run also held 1 coins outside the list",
    }
    block = conditions_block({**_RECORD, "coins": gap})
    assert block["coins"]["why"] == "re_pick" and block["coins"]["picked_out"] == ["AVAX", "LINK"]
    assert block["coins"]["no_data"] == [] and "left them out" in block["coins"]["line"]


def test_control_a_coin_with_no_data_keeps_its_no_data_row() -> None:
    from keel.tools.outcomes._backtest_view import conditions_block

    gap = {"named": 5, "with_data": 4, "no_data": ["PONS"], "why": "no_data", "line": "x (PONS has none)"}
    block = conditions_block({**_RECORD, "coins": gap})
    assert block["coins"]["no_data"] == ["PONS"] and "picked_out" not in block["coins"]
