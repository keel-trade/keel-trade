"""A config diff's text line says every setting that differs, which could not be paired and what is on one side only
(open list L1-16, R3b-int:196).

The text block leaves the `settings` line out beside the diff line (`_channels`, covered by `level`), and the diff
line quoted four settings, then "(+N more)": the model never read the rest. `ambiguous` and `structure` were
counts only ("1 could not be paired", "2 steps … on one side only") and the component pins not at all. The line now
quotes every setting, names each unpaired group and each one-sided step, and the pins that differ.

Seeds (each applied by an exact edit, then reversed):
* `SUMMARY_ROWS: int | None = None` → `= 4`: the every-row arm reds.
* `_one_sided_words` returns `"?"`: the one-side arm reds; the verdict control stays green.
"""

from __future__ import annotations

from keel.tools.outcomes.strategy_diff import config_summary


def _row(name: str, a, b) -> dict:
    return {"setting": name, "a": {"value": a}, "b": {"value": b}}


def test_every_differing_setting_is_quoted():
    rows = [_row(f"Window {i}", i, i + 1) for i in range(6)]
    line = config_summary({"words": "The same but for their numbers.", "settings": rows})
    assert "6 settings differ" in line
    assert all(f"Window {i}: {i} → {i + 1}" in line for i in range(6))
    assert "more)" not in line


def test_unpaired_one_sided_and_pins_are_named():
    answer = {
        "words": "Different shapes.",
        "settings": [],
        "ambiguous": [{"component": "EWMA", "param": "window", "a": [{}, {}], "b": [{}, {}]}],
        "structure": {
            "only_in_a": [{"where": "step[2]", "component": "RSI", "setting": "RSI period"}],
            "only_in_b": [],
            "pins": [{"component": "EWMA", "a": 1, "b": 2}],
        },
    }
    line = config_summary(answer)
    assert "1 could not be paired (EWMA window: 2 in a, 2 in b)" in line
    assert "on one side only (only in a: RSI period (step[2]))" in line
    assert "Component versions differ: EWMA v1 → v2." in line


def test_CONTROL_an_identical_answer_is_its_verdict_alone():
    answer = {
        "words": "Identical text.",
        "settings": [],
        "ambiguous": [],
        "structure": {"only_in_a": [], "only_in_b": [], "pins": []},
    }
    assert config_summary(answer) == "Identical text."
