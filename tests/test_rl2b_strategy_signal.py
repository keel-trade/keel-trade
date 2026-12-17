"""Round L2b item 1, the SDK half (J04, both tiers): a strategy's own signal as a study subject.

``Output(...)`` of a strategy is refused ``STUDY_SUBJECT_KIND_MISMATCH`` (a strategy declares no outputs, by design),
and where the slot can be cut out of the strategy's source, keel-api serves the signal file and the component versions
to save it at as the issue's data (libs/research ``signal_file``). With level 1 on, that save is the next call, filled
in, and the file is said once (in the call, not again on the issue's ``valid`` line). Off: today's refusal, the file
on its issue's line. J04 Opus and Sonnet studied Keel's library momentum in place of the person's 20-day momentum.
"""

from __future__ import annotations

import json

from keel.errors import translate_http_error
from keel.tools.outcomes import _toolsets
from keel.tools.outcomes._research_commands import (
    apply_research_refusal,
    plan_not_ready,
    signal_file_save,
)


APP = "https://app.usekeel.io"
ON = _toolsets.Level1State(on=True, capabilities=frozenset())
OFF = _toolsets.LEVEL1_OFF
#: The shape libs/research's ``signal_file`` writes (the DSL emitter's canonical text).
FILE = (
    "Globals(target_timeframe='1d')\n\n"
    "Universe(mode='manual', symbols=['BTC', 'ETH'])\n\n"
    "Outputs(slots=['momentum'], roles={'momentum': 'signal'})\n\n"
    "Pipeline([\n    PriceDataLoader(),\n    ROC(period=20),\n    Store('momentum'),\n])\n"
)
LOCK = {"PriceDataLoader": 3, "ROC": 1}
KIND = {
    "code": "STUDY_SUBJECT_KIND_MISMATCH",
    "path": "/subjects/s2",
    "message": (
        "Momentum long-short v4 is a strategy: a strategy declares no outputs (a file has Execution or Outputs, "
        "never both), and Output(...) reads a declared one."
    ),
    "suggestion": (
        'Save the steps that make momentum as a signal file: the pipeline up to Store("momentum"), with '
        'Outputs(slots=["momentum"], roles={"momentum": "signal"}) in place of Execution(...); then study '
        'Output("<its id>@1", output="momentum").'
    ),
    "severity": "error",
    "valid": [FILE, json.dumps(LOCK, sort_keys=True)],
}
MIX = {
    "code": "STUDY_STEP_SUBJECT_TYPE",
    "path": "/subjects/mix_equal/args/0/members/1",
    "message": "A mix needs signals, and the signal is not a signal.",
    "severity": "error",
    "valid": ["Output"],
    "suggestion": "Mix signals only.",
}
ARGS = {
    "template": "compare",
    "subjects": [
        'Output("keel/carry_7d@1", output="carry_7d")',
        'Output("str_x@4", output="momentum")',
    ],
}


def _envelope(state, issues: list[dict]) -> dict:
    body = {"detail": {"code": issues[0]["code"], "issues": issues}}
    err = translate_http_error(422, json.dumps(body))
    with _toolsets.level1_context(state):
        env = apply_research_refusal(
            err, dict(ARGS), app_url=f"{APP}/research", tool="keel_research_plan"
        ).to_envelope()
    return plan_not_ready(env, "keel_research_plan", ARGS)


def test_the_save_of_the_signal_file_is_the_next_call_filled_in():
    env = _envelope(ON, [KIND, MIX])
    nxt = env["suggested_next_action"]
    assert nxt["tool"] == "keel_strategy_compose"
    assert nxt["args"] == {
        "source": FILE,
        "name": "Momentum long-short v4: momentum",
        "component_lock": LOCK,
    }
    # Q-9799 (1b201bc8a3): the save reason names the output as the next subject in words, not as DSL.
    assert "once saved, its momentum output is a study subject in place of this one" in env["what_was_expected"]
    # said once: the file is in the call, not again on the issue or in the text
    served = env["detail"]["issues"]
    assert "valid" not in served[0] and served[1]["valid"] == ["Output"]
    assert "PriceDataLoader()" not in json.dumps(env["detail"]) + env["message"]
    assert "valid (2)" not in env["message"]
    assert "is a strategy" in env["message"]


def test_off_is_todays_refusal_with_the_file_on_its_line():
    env = _envelope(OFF, [KIND, MIX])
    assert env["suggested_next_action"]["tool"] == "keel_help"
    assert env["detail"]["issues"][0]["valid"] == KIND["valid"]
    assert "valid (2): Globals(" in env["message"]


def test_a_kind_mismatch_with_no_file_keeps_its_next_step():
    """The control: the words alone (a slot the strategy does not store, a source the world does not hold) make no
    save; the refusal keeps the rule's help as today."""
    bare = {k: v for k, v in KIND.items() if k != "valid"}
    on, off = _envelope(ON, [bare]), _envelope(OFF, [bare])
    assert on["suggested_next_action"] == off["suggested_next_action"]
    assert on["suggested_next_action"]["tool"] == "keel_help"
    assert signal_file_save({"issues": [bare]}) is None
    # a universe-output kind mismatch carries no file either
    assert signal_file_save({"issues": [{**bare, "valid": ["x"]}]}) is None
