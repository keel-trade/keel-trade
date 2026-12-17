"""The CLI's level 1 JSON leaves out the card's blocks (round 3d item 3D-27; the plan's §2; all five re-walks).

`keel <run, summarize, compare, research run/get/list> --format json` printed 26,000 to 100,000 characters: the whole
envelope, two-space indented, with the blocks only a chat host's card draws (the equity curve's points, `card_data`,
`render`, the stored metrics). Decided (R3D.md, QD-86/QD-87/QD-77): with level 1 on the JSON is compact and leaves
those blocks out, each named in `left_out`; `--full` prints today's answer. With level 1 off nothing changes: no
`--full` flag, same keys, same indent, same bytes.

Every arm builds no network request (the suite's airlock).
"""

from __future__ import annotations

import dataclasses
import json

import click
import pytest
from click.testing import CliRunner
from keel.output import format_json
from keel.tools.outcomes import OUTCOMES, _bootstrap, _channels, _cli_adapter, _toolsets
from keel.tools.outcomes._base import OutcomeResult


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset(_toolsets.LEVEL1_CAPABILITIES))
OFF = _toolsets.LEVEL1_OFF
RUN = "btr_01aaaaaaaaaaaaaaaaaaaaaaaa"
STRATEGY = "str_01cccccccccccccccccccccccc"
HERO = f"https://app.example.test/backtests/{RUN}"


def _run_extra() -> dict:
    """The shape of a finished run's answer (b1 28-03), with made-up values: a year of curve points is the bulk."""
    points = [
        [f"2025-{1 + i // 100:02d}-{1 + i % 28:02d}", 10_000.0 + i * 1.25, -0.01 * (i % 7)]
        for i in range(900)
    ]
    return {
        "status": "completed",
        "strategy_id": STRATEGY,
        "summary_metrics": {"sharpe": 1.23, "total_return_pct": 12.5, "max_drawdown_pct": -8.1},
        "curve": {
            "points": points,
            "start": "2025-01-01",
            "end": "2025-12-31",
            "source_points": 365,
        },
        "render": {"kind": "backtest", "hints": ["x" * 40 for _ in range(20)]},
        "metrics_raw": {f"m{i}": i * 0.5 for i in range(120)},
        "view": {
            "kind": "backtest",
            "markdown": "**demo v3** Sharpe 1.23",
            "metrics": {"sharpe": 1.23},
            "tiles": [{"label": f"tile {i}", "value": i} for i in range(12)],
            "more_tiles": [{"label": f"more {i}", "value": i} for i in range(20)],
            "url_line": HERO,
        },
        "next": {"tool": "keel_backtest_summarize", "args": {"backtest_id": RUN}},
    }


def _result() -> OutcomeResult:
    return OutcomeResult(run_id=RUN, hero_url=HERO, extra=_run_extra())


def _printed(
    tool_name: str | None, fmt: str, *, full: bool = False, result: OutcomeResult | None = None
) -> str:
    answer = result or _result()

    @click.command()
    def show():
        _cli_adapter._render(answer, fmt, tool_name=tool_name, full=full)

    return CliRunner().invoke(show).output


# ── Level 1 on ──────────────────────────────────────────────────────────────────────────────────────────────────


def test_level1_json_is_compact_without_the_card_blocks():
    """Red before: the whole envelope, indented, over 25,000 characters."""
    with _toolsets.level1_context(ON):
        today = _printed(None, "json")  # a tool with no cut: today's answer, level 1 on
        out = _printed("keel_backtest_run", "json")
    assert len(today) > 25_000
    assert len(out) < 25_000 and "\n" not in out.rstrip("\n")
    parsed = json.loads(out)
    assert "points" not in parsed["curve"] and parsed["curve"]["end"] == "2025-12-31"
    for gone in ("render", "metrics_raw"):
        assert gone not in parsed
    assert "tiles" not in parsed["view"] and parsed["view"]["markdown"] == "**demo v3** Sharpe 1.23"
    assert parsed["summary_metrics"]["sharpe"] == 1.23
    left = parsed["left_out"]
    assert "--full" in left["line"]
    assert set(left["fields"]) == {
        "curve.points",
        "render",
        "metrics_raw",
        "view.tiles",
        "view.more_tiles",
        "view.url_line",
    }
    # 3D-28's neighbour (round 3b item 23): the next call still carries its command.
    assert parsed["next"]["command"].startswith("keel backtest summarize")


def test_level1_full_is_todays_answer():
    with _toolsets.level1_context(ON):
        today = _printed(None, "json")
        full = _printed("keel_backtest_run", "json", full=True)
    assert full == today


def test_level1_tsv_is_unchanged_and_human_is_the_person_view():
    """3D-27 cut only the JSON. Level 3 item 8 (G4) then gave the backtest reads a person view at a prompt
    (``_cli_human``; ``test_cli_human_views.py``): its words, then every field behind --format json. A tool with no
    person view still prints today's human output."""
    from keel.tools.outcomes._cli_human import EVERY_FIELD_LINE

    with _toolsets.level1_context(ON):
        assert _printed("keel_backtest_run", "tsv") == _printed(None, "tsv")
        human = _printed("keel_backtest_run", "human")
        today = _printed(None, "human")
    assert human.startswith("**demo v3** Sharpe 1.23\n") and EVERY_FIELD_LINE in human
    assert "metrics_raw" not in human and len(human) < len(today) / 10
    assert EVERY_FIELD_LINE not in today and "metrics_raw: {" in today


# ── Level 1 off: byte for byte ─────────────────────────────────────────────────────────────────────────────────


def test_off_json_is_byte_for_byte_todays():
    """The off arm: exactly what `emit` printed before this change, `format_json` of the envelope."""
    with _toolsets.level1_context(OFF):
        for tool in _cli_adapter.CLI_COMPACT_CUTS:
            assert _printed(tool, "json") == format_json(_result().to_envelope()) + "\n", tool
            assert _printed(tool, "json", full=True) == format_json(_result().to_envelope()) + "\n"


@pytest.mark.parametrize("tool_name", sorted(_cli_adapter.CLI_COMPACT_CUTS))
def test_full_is_a_flag_only_with_level1_on(tool_name):
    tool = OUTCOMES[tool_name]
    with _toolsets.level1_context(OFF):
        off = _cli_adapter._build_click_command(tool)
    with _toolsets.level1_context(ON):
        on = _cli_adapter._build_click_command(tool)
    assert "cli_full_answer" not in {p.name for p in off.params}
    assert "cli_full_answer" in {p.name for p in on.params}
    with _toolsets.level1_context(OFF):
        assert "--full" not in CliRunner().invoke(off, ["--help"]).output


def test_the_flag_reaches_the_render_and_never_the_handler(monkeypatch):
    """Through Click: `--full` is popped before the handler, which never sees it."""
    seen: list[dict] = []

    def handler(args, _ctx):
        seen.append(dict(args))
        return _result()

    tool = dataclasses.replace(OUTCOMES["keel_backtest_run"], handler=handler)
    with _toolsets.level1_context(ON):
        cmd = _cli_adapter._build_click_command(tool)
        cut = CliRunner().invoke(cmd, [STRATEGY, "--format", "json"])
        full = CliRunner().invoke(cmd, [STRATEGY, "--format", "json", "--full"])
    assert cut.exit_code == 0 and full.exit_code == 0, (cut.output, full.output)
    assert "left_out" in json.loads(cut.output)
    assert "left_out" not in json.loads(full.output) and full.output.startswith("{\n  ")
    assert (
        all("cli_full_answer" not in args and "full" not in args for args in seen)
        and len(seen) == 2
    )


# ── The cut ─────────────────────────────────────────────────────────────────────────────────────────────────────


def test_a_compare_that_left_out_fields_keeps_its_own():
    """3C-23 already cuts a set of three or more runs; its `left_out` keeps its fields and gains the card's."""
    envelope = {
        "render": {"kind": "comparison"},
        "view": {
            "runs": [{"label": "a", "curve": [1, 2]}, {"label": "b", "curve": [3]}],
            "markdown": "| a | b |",
        },
        "left_out": {
            "line": "A compare of 3 runs serves the table.",
            "fields": {"metrics_raw_by_run": "summarize"},
        },
    }
    out = _cli_adapter.cli_compact_answer("keel_backtest_compare", envelope)
    assert out["view"]["runs"] == [{"label": "a"}, {"label": "b"}]
    assert set(out["left_out"]["fields"]) == {"metrics_raw_by_run", "render", "view.runs[].curve"}
    assert out["left_out"]["line"].startswith("A compare of 3 runs serves the table. ")
    assert envelope["view"]["runs"][0]["curve"] == [1, 2], "the envelope given is not changed"


def test_a_study_list_row_is_its_id_title_state_dates_and_read():
    row = {
        "study_id": "stu_01dddddddddddddddddddddddd",
        "title": "carry speeds",
        "kind_label": {"key": "custom"},
        "state": "completed",
        "state_words": "Done",
        "finished_at": "2026-12-15T08:22:27+00:00",
        "version": 1,
        "card_summary": {"thumb": [1] * 400},
        "headline": "Top group turnover",
        "maker": "your_agent",
        "project_ids": [],
    }
    out = _cli_adapter.cli_compact_answer(
        "keel_research_list",
        {"studies": [row], "card_data": {"rows": [1]}, "view": {"markdown": "list"}},
    )
    (served,) = out["studies"]
    assert served == {
        "study_id": row["study_id"],
        "title": "carry speeds",
        "kind_label": {"key": "custom"},
        "state": "completed",
        "state_words": "Done",
        "finished_at": row["finished_at"],
        "version": 1,
        "command": f"keel research get {row['study_id']}",
    }
    assert "card_data" not in out and "markdown" not in out["view"]


def test_a_study_keeps_its_data_rows():
    """A data page's rows (`data`) are what was asked for: kept; the card and the text leave."""
    envelope = {
        "data": [{"horizon": 1}],
        "card_data": {"charts": []},
        "view": {"markdown": "| 1 |", "mode": "data"},
    }
    out = _cli_adapter.cli_compact_answer("keel_research_get", envelope)
    assert out["data"] == [{"horizon": 1}] and out["view"] == {"mode": "data"}
    assert set(out["left_out"]["fields"]) == {"card_data", "view.markdown"}


def _kind(tool_name: str) -> str:
    # The study list draws the study kind (its row cards are `_channels._LIST_ROW_CARD`); it has no view tool row.
    return _channels.KIND_BY_TOOL.get(tool_name) or "study"


def _covered(path: str, spec: _channels.ChannelSpec) -> bool:
    homes = spec.card | spec.drop
    return any(path == home or path.startswith(home + ".") for home in homes)


def test_every_cut_is_a_card_or_drop_row_of_its_kind():
    """What the CLI leaves out is what the connector already keeps out of the model's answer: never a field only the
    model reads. Non-vacuous: every tool has paths, every tool exists; the check refuses a structured row."""
    assert len(_cli_adapter.CLI_COMPACT_CUTS) == 7
    paths = 0
    for tool_name, cuts in _cli_adapter.CLI_COMPACT_CUTS.items():
        assert tool_name in OUTCOMES, tool_name
        spec = _channels.CHANNEL_MAP[_kind(tool_name)]
        assert cuts, tool_name
        for path, words in cuts:
            assert _covered(path, spec), (tool_name, path)
            assert words and "`" not in words
            paths += 1
    assert paths > 30
    assert not _covered("summary_metrics", _channels.CHANNEL_MAP["backtest"])
    assert not _covered("data_rows", _channels.CHANNEL_MAP["study"])
