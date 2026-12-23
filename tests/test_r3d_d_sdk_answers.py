"""Round 3d lane D: backtest, study and compose answers in the SDK (3D-1, 3D-26, 3D-29, 3D-31 to 3D-34).

Source: ``projects/fable/quant-direction-and-plans/specs/_work/04-round-3d-plan.md`` §3, lane D. Each item's tests
were seen red before its change (the seed is the change reversed) and green after.
"""

from __future__ import annotations

from keel.tools.outcomes import _bootstrap, _toolsets


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES)
OFF = _toolsets.LEVEL1_OFF


# ── 3D-1: a study's footing names its last covered day ─────────────────────

_FOOTING = {
    "days": {"start": "2025-01-01", "end": "2026-06-30"},
    "coins": {"count": 20, "chosen": "BTC, ETH and 18 more"},
    "costs": {"fee": 0.00045, "slippage": 0.00045},
}


def test_a_footing_names_the_last_day_covered_and_says_the_end_is_not_included() -> None:
    """b1 W17/W18 (RW-8): ``Days("2025-01-01", "2026-06-30")`` read "to Jun 30, 2026 · data as of Jun 30" and ended
    on Jun 29 (the end is exclusive), so a backtest to Jun 30 looked like the same dates and was a day longer."""
    from keel.tools.outcomes._research_view import footing_words

    line = footing_words(_FOOTING)
    assert line.startswith(
        "Days Jan 1, 2025 to Jun 29, 2026; the end, Jun 30, 2026, is not included · 20 coins"
    )
    assert line.endswith(" · data as of Jun 29, 2026")
    assert line.count("Jun 30") == 1  # only in "the end, …, is not included"


def test_a_footing_with_a_split_and_a_moved_start_keeps_them_before_the_end_clause() -> None:
    from keel.tools.outcomes._research_view import footing_words

    line = footing_words(
        {
            **_FOOTING,
            "days": {**_FOOTING["days"], "start_moved_from": "2024-12-01"},
            "split": "2026-01-01",
        }
    )
    assert line.startswith(
        "Days Jan 1, 2025 to Jun 29, 2026 (moved from Dec 1, 2024), split Jan 1, 2026;"
        " the end, Jun 30, 2026, is not included · "
    )


def test_control_a_footing_with_no_readable_window_prints_what_is_served() -> None:
    """Not vacuous: a footing whose days are missing or not after the start reads as before (no invented day)."""
    from keel.tools.outcomes._research_view import footing_words

    assert footing_words({**_FOOTING, "days": {}}).startswith("Days ? to ? · ")
    same = footing_words({**_FOOTING, "days": {"start": "2026-06-30", "end": "2026-06-30"}})
    assert same.startswith("Days Jun 30, 2026 to Jun 30, 2026 · ")
    assert "not included" not in same


# ── 3D-26: compose's base takes a number ───────────────────────────────────


def test_compose_base_takes_a_number_as_version_on_a_run_does() -> None:
    """b1 mcp-14-01, h-14-01; a2 h-67: ``keel_strategy_compose(base=2)`` was refused "base: Input should be a valid
    string" by FastMCP, which validates against the signature synthesised from the schema's type. The handler already
    sends the base as its decimal string."""
    import jsonschema
    from keel.tools.outcomes import OUTCOMES
    from keel.tools.outcomes import strategy_compose as compose
    from keel.tools.outcomes._mcp_adapter import _json_type_to_py, effective_input_schema

    with _toolsets.level1_context(ON):
        schema = effective_input_schema(OUTCOMES["keel_strategy_compose"])
    base = schema["properties"]["base"]
    assert base["type"] == ["integer", "string"]
    assert _json_type_to_py(base) == "int | str"
    for value in (2, "v3", "HEAD~1"):
        jsonschema.validate({"strategy_id": "str_x", "settings": {"a": 1}, "base": value}, schema)
    assert compose._variation_payload({"settings": {"a": 1}, "base": 2})["base"] == "2"


def test_control_compose_base_is_not_published_with_level1_off() -> None:
    from keel.tools.outcomes import OUTCOMES
    from keel.tools.outcomes._mcp_adapter import effective_input_schema

    with _toolsets.level1_context(OFF):
        schema = effective_input_schema(OUTCOMES["keel_strategy_compose"])
    assert "base" not in schema["properties"]


def test_compose_base_on_the_cli_reaches_the_handler() -> None:
    import dataclasses

    from click.testing import CliRunner
    from keel.tools.outcomes import OUTCOMES
    from keel.tools.outcomes._base import OutcomeResult
    from keel.tools.outcomes._cli_adapter import _build_click_command

    seen = []

    def handler(args, ctx):
        seen.append(args.get("base"))
        return OutcomeResult(extra={})

    with _toolsets.level1_context(ON):
        cmd = _build_click_command(
            dataclasses.replace(OUTCOMES["keel_strategy_compose"], handler=handler)
        )
        for given in ("2", "v3"):
            out = CliRunner().invoke(cmd, ["--strategy-id", "str_x", "--base", given])
            assert out.exit_code == 0, out.output
    assert [str(b) for b in seen] == ["2", "v3"]


# ── 3D-29: "on purpose" for the period leaves the old windows warning out; a set's summary names each run ──────

THIRD = "btr_01eeeeeeeeeeeeeeeeeeeeeeee"


def _period_detail(run_id: str, start: str, end: str) -> dict:
    from tests.test_r3b_backtest_answers import _base_detail

    return {**_base_detail(run_id), "start_date": start, "end_date": end}


def _period_compare(under_test: str | None):
    """The shape of b1 ``34-01``: the service's verdict with ``period`` under test (side by side on purpose), else
    the verdict of a plain compare (``not_comparable``: the period differs)."""
    from tests.test_r3b_backtest_answers import OTHER, RUN

    def answer(params: dict) -> dict:
        verdict = (
            {
                "verdict": "side_by_side",
                "answer": "Set side by side on purpose: period is under test and is what differs.",
                "under_test": {"kind": "condition", "name": "period", "differs": True},
            }
            if under_test == "period"
            else {"verdict": "not_comparable", "answer": "The period differs."}
        )
        return {
            "version": 1,
            "baseline": RUN,
            "under_test": under_test,
            "reference": f"cmp(base={RUN},{OTHER})",
            "verdicts": [{"baseline": RUN, "other": OTHER, "row": 7, **verdict}],
        }

    return answer


def _period_client(under_test: str | None):
    from tests.test_r3b_backtest_answers import OTHER, RUN, SRC, STRATEGY, _tolerant

    return _tolerant(
        {
            f"GET /v1/backtests/{RUN}": _period_detail(RUN, "2025-01-01", "2026-07-01"),
            f"GET /v1/backtests/{OTHER}": _period_detail(OTHER, "2026-07-01", "2026-12-14"),
            f"GET /v1/strategies/{STRATEGY}/versions/cmt_01base/source": {"source": SRC},
            "GET /v1/compare": _period_compare(under_test),
        }
    )


def _compare(args: dict, client, state=ON) -> dict:
    from keel.tools.outcomes import backtest_compare as compare_tool
    from keel.tools.outcomes._base import ToolContext

    from tests.test_r3b_backtest_answers import OTHER, RUN

    with _toolsets.level1_context(state):
        return compare_tool.BACKTEST_COMPARE.handler(
            {"backtest_ids": [RUN, OTHER], **args}, ToolContext(api_client=client)
        ).to_envelope()


def test_period_under_test_on_purpose_leaves_the_windows_warning_out_and_marks_it_superseded() -> (
    None
):
    """b1 34-01 (W34): "Set side by side on purpose: period is under test" beside "these runs are not comparable on it
    … pass its start_date/end_date to the others". The warning is moved to ``comparability_superseded``. (Lane F3,
    2026-12-21: the warning's approach sentence is in the third person, "… when each carries the first run's
    start_date and end_date", and this arm reads that marker.)"""
    env = _compare({"under_test": "period"}, _period_client("period"))
    assert env["comparable"]["under_test"] == "period"
    assert "carries the first run's start_date" not in env["view"]["markdown"]
    assert not any("carries the first run's start_date" in w for w in env["comparability_warnings"])
    (moved,) = env["comparability_superseded"]
    assert moved["superseded_by"] == "comparable"
    assert (
        moved["warning"].startswith("Windows do not overlap")
        and "carries the first run's start_date" in moved["warning"]
    )
    assert "period is under test" in moved["why"]


def test_control_a_compare_with_no_period_under_test_keeps_the_windows_warning() -> None:
    """Not vacuous: the same two windows with nothing under test (and level 1 off) keep today's warning."""
    env = _compare({}, _period_client(None))
    assert any(w.startswith("Windows do not overlap") for w in env["comparability_warnings"])
    assert "comparability_superseded" not in env
    off = _compare({}, _period_client(None), OFF)
    assert any(w.startswith("Windows do not overlap") for w in off["comparability_warnings"])
    assert "comparability_superseded" not in off


def _set_client():
    from tests.test_r3b_backtest_answers import OTHER, RUN, SRC, STRATEGY, _base_detail, _tolerant

    things = [
        {"ref": RUN, "kind": "result", "configs": ["cmt_01base"]},
        {"ref": OTHER, "kind": "result", "configs": [f"{STRATEGY}@1{{step[1].period=4}}"]},
        {"ref": THIRD, "kind": "result", "configs": [f"{STRATEGY}@1{{step[1].period=32}}"]},
    ]
    verdicts = [
        {
            "baseline": RUN,
            "other": other,
            "row": 10,
            "verdict": "comparable",
            "answer": "One setting differs.",
        }
        for other in (OTHER, THIRD)
    ]
    return _tolerant(
        {
            **{f"GET /v1/backtests/{r}": _base_detail(r) for r in (RUN, OTHER, THIRD)},
            f"GET /v1/strategies/{STRATEGY}/versions/cmt_01base/source": {"source": SRC},
            "GET /v1/compare": {
                "version": 1,
                "baseline": RUN,
                "things": things,
                "verdicts": verdicts,
            },
        }
    )


def test_a_set_of_a_version_and_two_variations_names_each_in_its_summary() -> None:
    """b1 28-04: a three-run ``summary_text`` of "v2 Sharpe -0.00; v2 Sharpe 0.06; v2 Sharpe -0.00": the summary was
    written before each variation's column label."""
    from keel.tools.outcomes import backtest_compare as compare_tool
    from keel.tools.outcomes._base import ToolContext

    from tests.test_r3b_backtest_answers import OTHER, RUN

    def run(state):
        with _toolsets.level1_context(state):
            return compare_tool.BACKTEST_COMPARE.handler(
                {"backtest_ids": [RUN, OTHER, THIRD]}, ToolContext(api_client=_set_client())
            ).to_envelope()

    env = run(ON)
    heads = [r["label"] for r in env["view"]["runs"]]
    assert len(set(heads)) == 3, heads
    parts = env["summary_text"].split("; ")
    assert [p.rsplit(" Sharpe ", 1)[0] for p in parts] == heads, env["summary_text"]
    off = run(OFF)
    assert [p.rsplit(" Sharpe ", 1)[0] for p in off["summary_text"].split("; ")] == [
        "v1",
        "v1",
        "v1",
    ]


# ── 3D-31: a pasted share link on research get ───────────────────────────────

SHARE_ID = "AchkV3oct19eightOfTen01"  # the recorded share's id (23 characters)


def _share_read(link: str, state) -> tuple[dict, list]:
    import json
    from pathlib import Path

    from keel.tools.outcomes import OUTCOMES
    from keel.tools.outcomes._base import ToolContext

    from tests.test_r3b_backtest_answers import Client

    shapes = json.loads(
        (Path(__file__).parent / "fixtures/research_server_shapes.json").read_text()
    )
    share = {k: v for k, v in shapes["share"].items() if k != "_provenance"}
    client = Client({f"GET /v1/research/shares/{SHARE_ID}": share})
    with _toolsets.level1_context(state):
        env = (
            OUTCOMES["keel_research_get"]
            .handler({"share_id": link}, ToolContext(api_client=client))
            .to_envelope()
        )
    return env, client.calls


def test_research_get_reads_a_pasted_share_link_as_its_id() -> None:
    """c 101 (W33): ``keel research get --share-id=https://…/share/<id>`` was refused "`share_id` must be at most 23
    characters (got 67)": the declared length is checked before the handler, which already read a link as its id.
    The link is cut first, on every surface and for every account, as ``keel share end`` does."""
    link = f"https://staging-app.example.ts.net/share/{SHARE_ID}?ref=AB12"
    for state in (ON, OFF):
        env, calls = _share_read(link, state)
        assert [(m, p) for m, p, _ in calls] == [("GET", f"/v1/research/shares/{SHARE_ID}")]
        assert env.get("code") is None, env


def test_control_a_share_id_that_is_too_long_and_no_link_is_still_refused_by_its_length() -> None:
    from keel.errors import ValidationError

    try:
        _share_read(SHARE_ID + "x" * 10, ON)
    except ValidationError as refused:
        assert "must be at most 23 characters" in str(refused)
    else:  # pragma: no cover
        raise AssertionError("a 33-character id was not refused")


# ── 3D-32: a finished run names the summarize that adds the funding split ─────


def test_a_finished_run_names_its_summarize_as_the_next_call() -> None:
    """a1 w16-01: a finished run's answer named no next call, while the P&L by source (the funding split), the
    volatility and each number's measure were one ``keel_backtest_summarize`` away.

    Round L2 (L2-21, audit A-9) moved the read from ``next_call`` to ``more``: Opus follows a next call, and the
    read only adds. The read is still named, with what it adds (``tests/test_rl2_c1_run_answers.py``)."""
    from tests.test_r3b_backtest_answers import RUN, _finished_run_client, _run

    env = _run({"wait": True}, _finished_run_client())
    assert env["status"] == "completed"
    assert "next_call" not in env
    (nxt,) = [m for m in env["more"] if m["tool"] == "keel_backtest_summarize"]
    assert nxt["args"] == {"backtest_id": RUN}
    assert "carry" in nxt["adds"] and "volatility" in nxt["adds"]


def test_control_off_or_unfinished_a_run_names_no_next_call() -> None:
    from tests.test_r3b_backtest_answers import _finished_run_client, _run

    assert "next_call" not in _run({"wait": True}, _finished_run_client(), OFF)
    assert "next_call" not in _run({"wait": False}, _finished_run_client())


# ── 3D-33: the costs line says where the costs came from ─────────────────────

SAVED = {
    "costs": {"fees": 0.0006, "slippage": 0.0006},
    "words": "Default applied: your saved costs, 12 bp a fill (fee 6 bp, slippage 6 bp).",
}
STORED_COSTS = {"fees": 0.0006, "slippage": 0.0006}


def _submitted(applied: dict | None, config: dict) -> dict:
    from tests.test_r3b_backtest_answers import SUBMITTED

    return {**SUBMITTED, "backtest_config": config, **({"applied": applied} if applied else {})}


def test_a_run_on_saved_costs_says_your_saved_default() -> None:
    """a2-quant 12 (W04): "fees 6 bps … (set for this run: fees, slippage)" when the costs were the account's saved
    default, which the same answer's ``applied_line`` said."""
    from tests.test_r3b_backtest_answers import Client, _run

    env = _run({}, Client({"POST /v1/backtests": _submitted({"defaults": SAVED}, STORED_COSTS)}))
    line = env["cost_model"]["line"]
    assert "set for this run" not in line, line
    assert line.endswith("(your saved default: fees, slippage)"), line
    assert env["cost_model"]["set_for_run"] == [
        "fees",
        "slippage",
    ]  # the field stays as it was (QD-86)


def test_a_continued_run_says_its_costs_and_cash_were_copied() -> None:
    """a2 h-25, mcp-26 (W35): a continued run read "(set for this run: capital, fees, slippage)" for frictions and
    cash the service copied from the source run."""
    from tests.test_r3b_backtest_answers import SOURCE, Client, _run

    groups = {
        "period": {"status": "copied"},
        "frictions": {"status": "copied", "fees": 0.00045, "slippage": 0.00045, "defaulted": []},
        "cash": {"status": "copied", "init_cash": 10000.0},
    }
    applied = {"continue_of": {"source": SOURCE, "groups": groups}}
    config = {"init_cash": 10000.0, "fees": 0.00045, "slippage": 0.00045}
    client = Client({"POST /v1/backtests": _submitted(applied, config)})
    env = _run({"continue_of": SOURCE}, client)
    line = env["cost_model"]["line"]
    assert line.endswith(f"(copied from {SOURCE}: capital, fees, slippage)"), line


def test_control_costs_sent_with_the_run_or_level1_off_keep_set_for_this_run() -> None:
    from tests.test_r3b_backtest_answers import Client, _run

    own = _run({}, Client({"POST /v1/backtests": _submitted(None, STORED_COSTS)}))
    assert own["cost_model"]["line"].endswith("(set for this run: fees, slippage)")
    off = _run(
        {}, Client({"POST /v1/backtests": _submitted({"defaults": SAVED}, STORED_COSTS)}), OFF
    )
    assert off["cost_model"]["line"].endswith("(set for this run: fees, slippage)")


# ── 3D-34: a held-during read's window line; a save's books left in the paper word ──────────────────────────


def _held_read(args: dict) -> dict:
    from tests.test_r3b_backtest_answers import RUN, Client, _held_trades, _positions

    client = Client(
        {f"GET /v1/backtests/{RUN}/trades": _held_trades, "GET /v1/measures": {"measures": []}}
    )
    return _positions({"start": "2026-08-01", "end": "2026-09-01", **args}, client)


def test_a_held_during_read_says_held_at_any_time_not_entered() -> None:
    """c 03 (W38): a held-during read said "Every position held at any time in the window" and, on the next line,
    "Positions entered from … up to …"."""
    line = _held_read({"held_during": True})["window_line"]
    assert "entered" not in line, line
    assert line == (
        "Positions held at any time from 2026-08-01 up to 2026-09-01, not including 2026-09-01"
        " (the last day included is 2026-08-31)."
    )


def test_control_a_plain_windowed_read_still_says_entered() -> None:
    from tests.test_r3b_backtest_answers import RUN, Client, _positions

    client = Client(
        {
            f"GET /v1/backtests/{RUN}/trades": lambda p: {
                "job_id": RUN,
                "scope": {"start": p.get("start"), "end": p.get("end")},
                "trips": [],
            }
        }
    )
    line = _positions({"start": "2026-08-01", "end": "2026-09-01"}, client, OFF)["window_line"]
    assert line.startswith("Positions entered from 2026-08-01 up to 2026-09-01"), line


#: The shape of a1 w12-03b: a save of settings that left two paper books on v1.
BOOKS_LEFT = [
    {
        "deployment_id": "dep_01aaaaaaaaaaaaaaaaaaaaaaaa",
        "kind": "paper",
        "status": "LIVE",
        "version": 1,
        "words": "Paper book dep_01aaaaaaaaaaaaaaaaaaaaaaaa stays on v1; update it to run v5.",
        "next": {
            "tool": "keel_paper_control",
            "input": {"deployment_id": "dep_01aaaaaaaaaaaaaaaaaaaaaaaa", "action": "update"},
        },
    },
    {
        "deployment_id": "dep_01bbbbbbbbbbbbbbbbbbbbbbbb",
        "kind": "live",
        "status": "LIVE",
        "version": 1,
        "next": {
            "tool": "keel_live_monitor",
            "input": {"deployment_id": "dep_01bbbbbbbbbbbbbbbbbbbbbbbb"},
        },
    },
]


def test_a_save_names_a_paper_book_left_in_the_paper_word_and_its_next_by_args() -> None:
    """a1 w12-03b: a save's ``books_left`` gave a running paper book as ``LIVE`` (a reader takes it for real capital)
    and its next call keyed ``input``, where every other next call in the SDK is ``{"tool", "args"}``."""
    from keel.tools.outcomes import strategy_compose as compose

    paper, live = compose.variation_block({"books_left": BOOKS_LEFT})["books_left"]
    assert paper["status"] == "Paper"  # keel-app's word for a running paper book (_paper_status)
    assert paper["next"] == {
        "tool": "keel_paper_control",
        "args": {"deployment_id": "dep_01aaaaaaaaaaaaaaaaaaaaaaaa", "action": "update"},
    }
    # A live book is live: its status stays; its next call takes the same key.
    assert live["status"] == "LIVE" and live["next"]["args"] == BOOKS_LEFT[1]["next"]["input"]
    assert BOOKS_LEFT[0]["status"] == "LIVE"  # the served answer is not changed in place
