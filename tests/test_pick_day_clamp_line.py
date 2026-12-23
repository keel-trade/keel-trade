"""A pick day before the earliest the coin rule allows runs as of that earliest day, and the run's answer says so
(agent-surface-quality D3; usage review report J §2(b)).

keel-api (``routers/backtest_variations._picked``) now runs such a day as of the earliest and serves
``variation.pick_day = {asked, applied, earliest, clamped: true, words}``; ``backtest_run._applied_fields`` puts the
words on the ``applied`` line the model reads (the text block on claude.ai).

SEED (run 2026-12-21, reversed by reversing the exact edit): drop the clamped-words block in ``_applied_fields`` ->
the clamp arm reds (the line says only "pick day 2025-03-30" and never which day was asked); the control stays green.
"""

from __future__ import annotations

from keel.tools.outcomes.backtest_run import INPUT_SCHEMA, _applied_fields


#: keel-api's words since F2 (``routers/backtest_variations._picked`` and ``clamp_window_words``): both days, that the
#: day used is later than the one asked, and, when the run starts before it, that.
WORDS = (
    "Coins picked as of 2025-03-30, later than the 2025-03-25 asked: 2025-03-30 is the earliest day this coin rule "
    "allows (dollar volume starts on 2025-03-23 and the rule reads the window before its day). The run starts on "
    "2025-03-25, before the day its coins were picked as of."
)


def _submission(*, clamped: bool) -> dict:
    pick = {
        "asked": "2025-03-25" if clamped else "2025-03-30",
        "applied": "2025-03-30T00:00:00+00:00",
        "earliest": "2025-03-30",
    }
    if clamped:
        pick.update(clamped=True, words=WORDS)
    return {
        "id": "btr_1",
        "variation": {
            "base": {"ref": "str_x@2"},
            "description": "pick day 2025-03-30",
            "pick_day": pick,
        },
    }


def test_a_clamped_pick_day_is_said_on_the_applied_line() -> None:
    out = _applied_fields(_submission(clamped=True), conditions=False, varied=True)
    assert out["applied_line"] == f"A variation of str_x@2: pick day 2025-03-30. {WORDS}"
    assert "later than the 2025-03-25 asked" in out["applied_line"]
    assert (
        "The run starts on 2025-03-25, before the day its coins were picked as of."
        in out["applied_line"]
    )


def test_control_a_pick_day_on_or_after_the_earliest_reads_as_before() -> None:
    out = _applied_fields(_submission(clamped=False), conditions=False, varied=True)
    assert (
        out["applied_line"] == "A variation of str_x@2: pick day 2025-03-30."
    )  # non-vacuity: the line exists


def test_the_input_text_says_an_early_day_runs_as_of_the_earliest() -> None:
    text = INPUT_SCHEMA["properties"]["pick_day"]["description"]
    # review C (after F2): the day used is the FIRST day the rule allows, later than the day asked
    assert "refused" not in text and "runs as of that first day" in text
