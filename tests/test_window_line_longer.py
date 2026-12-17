"""The default window says how more history is asked for, as a fact (round 7 lane W2, level 1 on only).

BATCH-14 standin 6 (J01, Sonnet, CLI and hosted): the first answer led with the 105-day default window, the one the
backtest ran when no start was given, and named no longer one. The `window:` line already said "the 30m default"; it
now ends ``· a longer window takes an earlier start_date`` when the default ran its whole span, so the agent decides
from the fact (QD-103: a fact, never "run a longer window"). Off, the line is today's byte for byte (QD-86).

Every line comes from the REAL `keel_backtest_summarize` handler through `operational_lines`, the text both the MCP
text block and the CLI print (``_cli_human.backtest_view``).

SEED (round 7 W2, reversed by reversing the edit): ``longer = level1_on()`` -> ``longer = True`` in
``window_line_for`` -> the level 1 off arm reds and ``test_window_line_rerun``'s default arm reds; the explicit and
cut-short arms stay green.
"""

from __future__ import annotations

import pytest
from keel.tools.outcomes import _toolsets
from keel.tools.outcomes._backtest_view import LONGER_WINDOW

from tests.test_window_line_rerun import DEFAULT_WINDOW, EXPLICIT_WINDOW, _window_line


ON = _toolsets.Level1State(on=True, capabilities=frozenset())

#: A default the data cut short: the stamp's span is 209 days, 60 of them ran (a young universe).
CUT_SHORT = {
    **DEFAULT_WINDOW,
    "ran": {
        "start": "2026-08-05",
        "end_exclusive": "2026-10-04",
        "last_bar": "2026-10-03",
        "days": 60,
    },
    "rerun": {"start_date": "2026-08-05", "end_date": "2026-10-04"},
}


@pytest.fixture
def ctx():
    from keel.tools.outcomes._base import ToolContext

    return ToolContext(is_tty=False, app_url="https://app.usekeel.io")


def _on(ctx, window):
    with _toolsets.level1_context(ON):
        return _window_line(ctx, window)[0]


def test_level1_a_whole_default_names_the_way_to_more_history(ctx):
    assert _on(ctx, DEFAULT_WINDOW) == (
        "window: 1h · Mar 9, 2026 – Oct 3, 2026 (209 days, the 1h default) · "
        "same window: start_date=2026-03-09 end_date=2026-10-04 · a longer window takes an earlier start_date"
    )


def test_control_level1_off_is_todays_line(ctx):
    line = _window_line(ctx, DEFAULT_WINDOW)[0]
    assert LONGER_WINDOW not in line
    assert line == (
        "window: 1h · Mar 9, 2026 – Oct 3, 2026 (209 days, the 1h default) · "
        "same window: start_date=2026-03-09 end_date=2026-10-04"
    )


def test_control_an_explicit_window_is_not_the_default(ctx):
    assert LONGER_WINDOW not in _on(ctx, EXPLICIT_WINDOW)


def test_control_a_default_the_data_cut_short_claims_no_longer_window(ctx):
    line = _on(ctx, CUT_SHORT)
    assert "(60 days, the 1h default)" in line  # non-vacuity: it is a default line
    assert LONGER_WINDOW not in line
