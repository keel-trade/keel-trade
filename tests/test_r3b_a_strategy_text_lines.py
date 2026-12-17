"""The strategy kind's level 1 keys are lines of the text the model reads (round 3b item 27; RW-60).

On claude.ai, and on any host that shows only the text block, the model reads ``view.markdown`` plus the catalogue
lines plus ``level1_lines`` (``_mcp_adapter.view_tool_result``). Round 3 gave the backtest and comparison kinds their
lines (R3-G); the strategy kind had none, so the walkers met: a config diff whose text is the second version's card
with no verdict (W12r-3, ``mcp-w12-01-diff``), strategy get's books and stage only in structuredContent, a save of
settings' ``variation`` and the ``similar`` hint unread (b1, b2 W07), and a fork's family read as the old card (a1 S0).

The envelopes below copy the shapes of those recorded answers (walk r3-a1, r3-b2), with no real id. Level 1 off, a
recorded answer gains no line (``fixtures/payloads``), so its text is today's bytes.
"""

from __future__ import annotations

import json

import pytest
from keel.tools.outcomes import _bootstrap
from keel.tools.outcomes._channels import LEVEL1_TEXT_LINES, level1_lines


_bootstrap()

_PAYLOADS = __import__("pathlib").Path(__file__).parent / "fixtures" / "payloads"
_VIEW = {
    "kind": "strategy",
    "name": "walk-ma",
    "version": 2,
    "markdown": "**walk-ma** · v2 · valid · 1d",
}

#: keel_strategy_diff, two versions with level 1 on (``mcp-w12-01-diff``'s shape).
CONFIG_DIFF = {
    "run_id": "str_a",
    "mode": "config",
    "ref_a": "1",
    "ref_b": "2",
    "strategy_id": "str_a",
    "a": {"ref": "str_a@1", "version": 1},
    "b": {"ref": "str_a@2", "version": 2},
    "level": "form",
    "same": {"text": False, "program": False, "computation": False, "form": True, "shape": True},
    "words": "The same but for their numbers.",
    "changed_by_class": {"quantity": 2, "choice": 0, "clock": 0, "coin_rule": 0, "execution": 0},
    "settings": [{"setting": "Fast window (EWMA)", "class": "quantity", "aligned": "same"}],
    "ambiguous": [],
    "structure": {"only_in_a": [], "only_in_b": [], "pins": []},
    "parts": {"clock": "computation", "rule": "form"},
    "summary_text": (
        "The same but for their numbers. 2 settings differ: Fast window (EWMA): 20 → 10; "
        "Slow window (EWMA): 50 → 30."
    ),
    "view": _VIEW,
}

#: keel_strategy_get with level 1 on (``h-w12-02-strategy-get``'s shape).
STANDING = {
    "run_id": "str_a",
    "metadata": {"id": "str_a", "status": "DRAFT"},
    "view": _VIEW,
    "study_ref": 'Strategy("str_a@4")',
    "stage": "on_paper",
    "books": ["dep_a"],
    "had_book": True,
    "family": {"ref": "fam:str_a", "forked_from": None, "library": "ma-crossover-crypto"},
    "parts": {"clock": "1d", "coin_rule": "manual", "components": ["Crossover", "EWMA"]},
    "ref": "str_a@4",
}

#: keel_strategy_compose, a save of settings with the hint (``mcp-s0-04-compose-settings``, b2 W07's `similar`).
SETTINGS_SAVE = {
    "run_id": "str_a",
    "strategy_id": "str_a",
    "version": 2,
    "validation": {"ok": True, "errors": [], "warnings": []},
    "variation": {
        "ref": 'str_a@1{globals.target_timeframe="1d"}',
        "base": "str_a@1",
        "description": "Timeframe (re-clocks the strategy; lookbacks count bars of this clock): 4h → 1d",
        "unchanged": False,
        "settings": [{"named": "globals.target_timeframe", "status": "carried"}],
        "changes": [],
    },
    "similar": {
        "strategies": [{"ref": "str_b@2", "match": "same_shape", "settings_differ": 1}],
        "looked_at": 7,
        "bound": 50,
        "complete": True,
    },
    "view": _VIEW,
    "next": "Saved v2 14s after v1.",
}

#: keel_library_fork / keel_strategy_fork with level 1 on (``mcp-s0-02-library-fork``'s shape).
FORK = {
    "run_id": "str_c",
    "strategy_id": "str_c",
    "family": {
        "ref": "fam:str_c",
        "new": True,
        "forked_from": None,
        "library": "macd-crossover-crypto",
    },
    "carried": {"source": "keel/macd-crossover-crypto", "entry_version": "2"},
    "not_carried": ["earlier versions", "backtests", "studies", "books", "notes"],
    "view": _VIEW,
}


def _labels(lines: list[str]) -> list[str]:
    return [line.split(":", 1)[0] for line in lines]


def test_a_config_diff_says_its_verdict():
    lines = level1_lines(CONFIG_DIFF, "strategy")
    assert lines[0] == (
        "diff: The same but for their numbers. 2 settings differ: Fast window (EWMA): 20 → 10; "
        "Slow window (EWMA): 50 → 30."
    )
    assert _labels(lines) == ["diff", "parts"]


def test_strategy_get_says_where_it_stands():
    lines = level1_lines(STANDING, "strategy")
    assert lines[:2] == ["stage: on_paper", "books: dep_a"]
    assert _labels(lines) == ["stage", "books", "family", "parts"]
    assert lines[2].startswith('family: {"ref":"fam:str_a"')
    # No running book: whether it ever had one is said instead.
    bare = {**STANDING, "books": [], "had_book": True}
    assert "had a book: true" in level1_lines(bare, "strategy")


def test_a_save_of_settings_says_its_change_and_the_hint():
    lines = level1_lines(SETTINGS_SAVE, "strategy")
    assert _labels(lines) == ["variation", "similar"]
    # L1-45 (R3b-int:198): each in one sentence of its served words, never compact JSON.
    assert lines[0] == (
        "variation: Timeframe (re-clocks the strategy; lookbacks count bars of this clock): 4h → 1d; "
        "settings: globals.target_timeframe carried."
    )
    assert lines[1] == (
        "similar: str_b@2 (same shape, 1 setting differs); all 7 of the account's other strategies looked at."
    )


def test_a_fork_says_its_family_and_what_it_carried():
    lines = level1_lines(FORK, "strategy")
    assert _labels(lines) == ["family", "carried", "not carried"]
    assert '"new":true' in lines[0]
    assert lines[2] == "not carried: earlier versions, backtests, studies, books, notes"


def test_a_failed_standing_read_is_said():
    lines = level1_lines(
        {"view": _VIEW, "standing_error": "Where str_a@4 stands was not read (timeout)."},
        "strategy",
    )
    assert lines == ["not read: Where str_a@4 stands was not read (timeout)."]


def test_off_a_step_diff_says_nothing_new():
    """Level 1 off, the step diff carries `summary_text` too (Q-1898), and its view draws the change: no line. The
    same text beside `level` is the level 1 diff's verdict (the arm above)."""
    step_diff = {
        "mode": "version",
        "ref_a": "1",
        "ref_b": "2",
        "added": [],
        "removed": [],
        "changed": [{"step": "EWMA"}],
        "summary_text": "1 changed: EWMA.",
        "view": _VIEW,
    }
    assert level1_lines(step_diff, "strategy") == []
    assert level1_lines({**step_diff, "level": "form"}, "strategy") == ["diff: 1 changed: EWMA."]


@pytest.mark.parametrize("payload", ["strategy_get", "compose_dry"])
def test_off_a_recorded_answer_gains_no_line(payload):
    """A real recorded hosted answer with level 1 off: no level 1 line, so its text is today's. Non-vacuity: the
    answer carries a view and several keys, and the strategy kind has rows."""
    envelope = json.loads((_PAYLOADS / f"{payload}.json").read_text())["structuredContent"]
    assert "view" in envelope and len(envelope) >= 6
    assert LEVEL1_TEXT_LINES["strategy"]
    assert level1_lines(envelope, "strategy") == []


@pytest.mark.parametrize(
    "tool, envelope, line",
    [
        ("keel_strategy_diff", CONFIG_DIFF, "diff: The same but for their numbers."),
        ("keel_strategy_get", STANDING, "stage: on_paper"),
        # L1-45: said in words, never compact JSON
        ("keel_strategy_compose", SETTINGS_SAVE, "variation: Timeframe (re-clocks"),
        ("keel_library_fork", FORK, "not carried: earlier versions"),
        ("keel_strategy_fork", FORK, 'family: {"ref":"fam:str_c"'),
    ],
)
def test_the_text_block_carries_them(tool, envelope, line):
    """Through the adapter (its R3-G hook is on the branch): the text block a text-only host gives the model."""
    from keel.tools.outcomes._mcp_adapter import view_tool_result

    text = view_tool_result(json.dumps(envelope), tool).content[0].text
    assert text.startswith("**walk-ma**") or "**walk-ma**" in text
    assert line in text
