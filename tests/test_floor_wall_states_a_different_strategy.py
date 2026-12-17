"""Q-10631 (L4-02 Opus, BASELINE-SUMMARY product defect 1): the paper-clock refusal invited an untested strategy.

The wall said "Change `target_timeframe` to 1d to deploy it; the backtest stays as it is"
(`L4-02-opus-l1off-j2/sessions/1/answers/15-` `plan_findings[0].message`), and the card's `limit_view.reset` said
"Change the strategy's timeframe to 1d to deploy it." A daily version of a 4h strategy is a different strategy: the
4h backtest does not describe it, and a clock floor has no reset. The wall now states what runs here and that its own
backtest describes it; the card says it as its `note`.

SEED (2026-12-17, reversed by reversing the edit): `floor_change_line` returns the old sentence -> the three wall arms
red; the headline control stays green.
"""

from keel.errors import floor_change_line, floor_headline, floor_wall_lines

_INFO = {"floor": "1d", "requested": "4h", "applies": "paper", "plan": "free", "plan_name": "Free"}


def test_the_wall_says_a_slower_version_is_a_different_strategy():
    line = floor_change_line(_INFO)
    assert line == (
        "A version with `target_timeframe` 1d runs on paper here. It trades a different clock, so this 4h backtest "
        "does not describe it; its own backtest does."
    )
    assert "stays as it is" not in " ".join(floor_wall_lines(_INFO))


def test_the_live_side_and_the_card_say_the_same():
    assert floor_change_line({**_INFO, "applies": "live"}).startswith(
        "A version with `target_timeframe` 1d runs live here."
    )
    assert floor_change_line(_INFO, card=True) == (
        "A 1d version runs here. It trades a different clock, so it has its own backtest."
    )


def test_the_server_row_and_the_sdk_twin_agree():
    """The SDK's line is the server row's free way (platform_auth.limit_copy, pinned through the walls fixture)."""
    from keel.limit_copy import CLOCK_FLOOR_UNIT, PAPER_CLOCK_FLOOR_UNIT, render_limit

    for unit, where in ((PAPER_CLOCK_FLOOR_UNIT, "on paper"), (CLOCK_FLOOR_UNIT, "live")):
        wall = render_limit(
            unit, "at", plan_name="Free", higher_names=[], floor="1d", admitted="1d", requested="4h"
        )
        assert floor_change_line({**_INFO, "applies": "paper" if where == "on paper" else "live"}) in wall, wall


def test_the_headline_is_todays():
    """Control: the headline (the floor and the strategy's clock) does not move."""
    assert floor_headline(_INFO) == "Paper on Free runs daily; this strategy is 4h"
