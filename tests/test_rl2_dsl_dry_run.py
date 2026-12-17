"""K3 (L2-72), the SDK half: a failed dry run carries the contracts of what failed and the read of them.

After 11 type-flow failures in level 2, 7 were followed by 1 to 3 contract reads before the next write. With level 1
on, a dry run whose errors name components carries ``contracts`` (each one's one-line contract) and ``next_call``,
the batch read of their full contracts. Off, or with no error naming a component, the answer is today's.
"""

from __future__ import annotations

from keel.tools.outcomes import _toolsets
from keel.tools.outcomes.strategy_compose import FAILED_READ_REASON, failed_dry_run_reads


ON = _toolsets.Level1State(on=True, capabilities=frozenset())
OFF = _toolsets.LEVEL1_OFF
#: W12 Sonnet's error, as the validator words it with K3's fix member.
W12 = {
    "code": "COMPOSER_INPUT_TYPE_MISMATCH",
    "severity": "error",
    "message": (
        "Composer 'RegimeGate' role 'signal_key' references branch 'book' which outputs 'WeightSeries', but "
        "expects ForecastSeries."
    ),
    "suggestion": (
        "'RegimeGate' takes ForecastSeries, and branch 'book' ends in weights ('WeightConcatenator' makes them): "
        "place 'RegimeGate' before the sizing, so the branch ends on the signal and the sizer follows "
        "'RegimeGate' (signal → RegimeGate → sizer)."
    ),
}


def _reads(errors, state) -> dict:
    with _toolsets.level1_context(state):
        return failed_dry_run_reads(errors)


def test_a_failed_dry_run_carries_the_named_contracts_and_the_read():
    got = _reads([W12], ON)
    assert got["next_call"] == {
        "tool": "keel_components_get_many",
        "args": {"names": ["RegimeGate", "WeightConcatenator"]},
        "reason": FAILED_READ_REASON,
    }
    assert got["contracts"][0] == (
        "RegimeGate: dict → ForecastSeries; branches signal_key: ForecastSeries · index_key: GlobalSeries or "
        "SignalSeries; needs signal_key, index_key, condition"
    )
    assert got["contracts"][1].startswith("WeightConcatenator: dict → WeightSeries")
    # 'book' and 'WeightSeries' are a branch and a type, not components: not read
    assert len(got["contracts"]) == 2


def test_off_is_todays_answer():
    assert _reads([W12], OFF) == {}


def test_an_error_that_names_no_component_adds_nothing():
    """The control: a declaration's value refused, no component named."""
    clock = {
        "code": "INVALID_GLOBAL",
        "severity": "error",
        "message": "target_timeframe '30m' is not a clock Keel runs.",
        "suggestion": "Use one of: 1h, 4h, 1d.",
    }
    assert _reads([clock], ON) == {}
    assert _reads([], ON) == {}


def test_at_most_ten_names_the_batch_read_takes():
    names = [
        "ROC",
        "EWMA",
        "RSI",
        "MACD",
        "ForecastScaler",
        "ForecastCapper",
        "CrossSectionalZScore",
        "EqualWeightAllocator",
        "RegimeGate",
        "FillNaN",
        "Scale",
        "Lag",
    ]
    errors = [
        {"code": "X", "severity": "error", "message": f"'{n}' is wired wrong.", "suggestion": ""}
        for n in names
    ]
    got = _reads(errors, ON)
    assert got["next_call"]["args"]["names"] == names[:10]
    assert len(got["contracts"]) == 10


# ── K6 (L2-75): a dry run says what an absent declaration means ─────────────────────────────────────────────────

from keel.tools.outcomes.strategy_compose import (  # noqa: E402
    NO_EXECUTION_LINE,
    NO_OUTPUTS_LINE,
    absent_declarations,
)


_BARE = 'Globals(target_timeframe="1d")\nUniverse(mode="manual", symbols=["BTC"])\nPipeline([PriceDataLoader(), ROC(period=20)])\n'


def _absent(source, state) -> dict:
    with _toolsets.level1_context(state):
        return absent_declarations(source)


def test_a_file_with_no_execution_and_no_outputs_says_what_that_means():
    """J08 Opus and Haiku had set execution.* refused on a file with no Execution; J04's own signal was unreadable
    by a study for want of Outputs."""
    assert _absent(_BARE, ON) == {"declarations_absent": [NO_EXECUTION_LINE, NO_OUTPUTS_LINE]}
    assert "trades every bar" in NO_EXECUTION_LINE and "Outputs(slots=" in NO_OUTPUTS_LINE


def test_a_strategy_or_a_screen_carries_nothing_new():
    """The controls: a declared Execution (a strategy) or Outputs (a screen or signal) is an ordinary dry run."""
    strategy = _BARE.replace("Pipeline(", 'Execution(rebalance="on_change")\nPipeline(')
    screen = _BARE.replace("Pipeline(", 'Outputs(slots=["m"])\nPipeline(')
    assert _absent(strategy, ON) == {} and _absent(screen, ON) == {}
    assert _absent(_BARE, OFF) == {}
