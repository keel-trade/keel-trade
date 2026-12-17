"""On the CLI every call inside an answer names its command (round 3d item 3D-28; a1 w12-03b, a2, b1 01-05, 18-07,
28-02, b2 w07-10, c 21).

`cli_next` (round 3b item 23) gave a command to four top-level keys only. The calls deeper in an answer stayed
connector calls with no command: the overview's `list` and `table`, a running book's `tests.list`, a saved version's
`books_left[].next` (its arguments keyed `input`), a run's `sweep_note` (`keel_research_plan(...)` in a sentence) and a
screen's next page ("keel_screener_view with run_id=… and cursor=…"). Now the whole answer is walked, through the one
formatter (`cli_names`, `_research_commands.cli_call`). Level 1 on only: off, the CLI prints today's bytes.

Ids here are made up. Every arm builds no network request (the suite's airlock).
"""

from __future__ import annotations

import copy
import json

import click
from click.testing import CliRunner
from keel.output import format_json
from keel.tools.outcomes import _bootstrap, _cli_adapter, _toolsets
from keel.tools.outcomes._base import OutcomeResult


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset(_toolsets.LEVEL1_CAPABILITIES))
OFF = _toolsets.LEVEL1_OFF
BOOK = "dep_01aaaaaaaaaaaaaaaaaaaaaaaa"
STRATEGY = "str_01bbbbbbbbbbbbbbbbbbbbbbbb"
RES = "res_01cccccccccccccccccccccccc"


def _overview() -> dict:
    """The overview's shape (a1 w37-01): a running book's tried list and the folded stages' calls."""
    where = {"stage": "never_run", "had_book": False}
    return {
        "running": {
            "books": [
                {
                    "deployment_id": BOOK,
                    "tests": {
                        "count": 2,
                        "list": {"tool": "keel_find", "args": {"question": "tried", "ref": BOOK}},
                    },
                }
            ]
        },
        "folded": {
            "stages": [
                {
                    "stage": "never_run",
                    "list": {"tool": "keel_find", "args": {"question": "facets", "where": where}},
                    "sittings": [
                        {
                            "shapes": [
                                {
                                    "list": {
                                        "tool": "keel_find",
                                        "args": {"question": "facets", "where": where},
                                    },
                                    "table": {"tool": "keel_strategy_diff"},
                                }
                            ]
                        }
                    ],
                }
            ]
        },
    }


def _calls(value, found=None) -> list[dict]:
    found = [] if found is None else found
    if isinstance(value, dict):
        if isinstance(value.get("tool"), str):
            found.append(value)
        for item in value.values():
            _calls(item, found)
    elif isinstance(value, list):
        for item in value:
            _calls(item, found)
    return found


def test_the_overview_has_a_command_beside_every_tool():
    """Red before: `cli_next` read four top-level keys; none of these four calls gained a command."""
    with _toolsets.level1_context(ON):
        out = _cli_adapter.cli_next(_overview())
    calls = _calls(out)
    assert len(calls) == 4
    assert all(call.get("command", "").startswith("keel ") for call in calls), calls
    tests_list = out["running"]["books"][0]["tests"]["list"]
    assert tests_list["command"].startswith("keel find") and BOOK in tests_list["command"]
    assert tests_list["tool"] == "keel_find" and tests_list["args"] == {
        "question": "tried",
        "ref": BOOK,
    }
    assert (
        out["folded"]["stages"][0]["sittings"][0]["shapes"][0]["table"]["command"]
        == "keel strategy diff"
    )


def test_a_book_left_behind_names_its_command_from_input():
    """A saved version's books left on an older version carry `{"tool", "input"}` (keel-api `books_left`)."""
    answer = {
        "variation": {
            "books_left": [
                {
                    "deployment_id": BOOK,
                    "words": f"Paper book {BOOK} stays on v1; update it to run v5.",
                    "next": {
                        "tool": "keel_paper_control",
                        "input": {"deployment_id": BOOK, "action": "update"},
                    },
                }
            ]
        }
    }
    with _toolsets.level1_context(ON):
        out = _cli_adapter.cli_next(answer)
    command = out["variation"]["books_left"][0]["next"]["command"]
    assert (
        command.startswith("keel paper control")
        and BOOK in command
        and "--action update" in command
    )


def test_a_runs_sweep_note_names_keel_research_plan():
    note = (
        "A settings map runs variations like these as one study: "
        f'keel_research_plan(template="map", subjects=["Strategy(\\"{STRATEGY}@2\\")"]).'
    )
    with _toolsets.level1_context(ON):
        out = _cli_adapter.cli_next({"sweep_note": note, "status": "completed"})
    assert "keel_research_plan(" not in out["sweep_note"]
    assert "keel research plan --template map" in out["sweep_note"], out["sweep_note"]
    assert out["sweep_note"].startswith(
        "A settings map runs variations like these as one study: keel research plan"
    )


def test_a_screens_next_page_in_words_names_the_command():
    line = (
        f'Rows 26 to 50 of 120. Next page: keel_screener_view with run_id="{RES}" and cursor="c2".'
    )
    with _toolsets.level1_context(ON):
        out = _cli_adapter.cli_next({"rows": {"line": line}})
    said = out["rows"]["line"]
    assert "keel_screener_view" not in said and "keel screener view" in said, said
    assert RES in said and "--cursor c2" in said


def test_machine_values_and_records_do_not_move():
    """A tool named as a value (`via`), a record of a call made (call history), a call's own tool and arguments, and
    a strategy's source stay as they are."""
    answer = {
        "via": "keel_find",
        "history": [
            {"tool": "keel_backtest_run", "called_at": "2026-12-15T08:00:00Z", "status": "ok"}
        ],
        "source": 'Pipeline(...)  # keel_backtest_run(strategy_id="x")',
        "next": {
            "tool": "keel_backtest_summarize",
            "args": {"backtest_id": "btr_1", "note": "keel_find(x=1)"},
        },
    }
    before = copy.deepcopy(answer)
    with _toolsets.level1_context(ON):
        out = _cli_adapter.cli_next(answer)
    assert (
        out["via"] == "keel_find"
        and out["history"] == before["history"]
        and out["source"] == before["source"]
    )
    assert out["next"]["args"] == before["next"]["args"] and out["next"]["command"].startswith(
        "keel backtest"
    )
    assert answer == before, "the envelope given is not changed"


def _printed(envelope: dict, fmt: str) -> str:
    @click.command()
    def show():
        _cli_adapter._render(OutcomeResult(extra=envelope), fmt, tool_name="keel_overview")

    return CliRunner().invoke(show).output


def test_off_the_cli_prints_todays_bytes():
    """Level 1 off: `cli_next` is not called; the JSON is `format_json` of the envelope, byte for byte, and the calls
    carry no command."""
    envelope = {**_overview(), "sweep_note": 'keel_research_plan(template="map")'}
    with _toolsets.level1_context(OFF):
        out = _printed(envelope, "json")
    assert out == format_json(OutcomeResult(extra=envelope).to_envelope()) + "\n"
    assert '"command"' not in out


def test_on_the_cli_json_carries_the_commands():
    with _toolsets.level1_context(ON):
        parsed = json.loads(_printed(_overview(), "json"))
    assert len(_calls(parsed)) == 4 and all("command" in call for call in _calls(parsed))
