"""Round L2, lane C2 (studies): the SDK half of the plan's §3.5 rows (``specs/_work/06-round-l2-plan.md``).

Every arm builds no network request (the suite's airlock): a stand-in client answers what keel-api serves. Level 1 is
bound per arm with ``_toolsets.level1_context``; the suite's own caller is pinned off (``tests/conftest.py``), so an
arm that binds nothing is today's answer. Each item's seed is named in its arm's docstring and is reversed by
reversing the edit.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import click
from click.testing import CliRunner
from keel.tools.outcomes import OUTCOMES, _bootstrap, _channels, _cli_adapter, _toolsets
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._research_view import no_card_data


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset(_toolsets.LEVEL1_CAPABILITIES))
OFF = _toolsets.LEVEL1_OFF
_DATA = Path(__file__).resolve().parents[1] / "keel" / "data"


class _Client:
    """Answers every GET with what ``answer(path, params)`` returns, and records the calls."""

    def __init__(self, answer):
        self.answer = answer
        self.calls: list[tuple[str, str, dict]] = []

    def get(self, path, **params):
        # ``_research_commands.call`` sends a GET's query as keyword arguments, ``None`` values left out
        self.calls.append(("get", path, params))
        return self.answer(path, params)


def _ctx(answer) -> tuple[ToolContext, _Client]:
    client = _Client(answer)
    ctx = ToolContext()
    ctx.get_client = lambda: client
    return ctx, client


def _printed_json(result, tool_name: str) -> str:
    """What ``keel <command> --format json`` prints for this result."""

    @click.command()
    def show():
        _cli_adapter._render(result, "json", tool_name=tool_name)

    return CliRunner().invoke(show).output


def _timeless(extra: dict) -> dict:
    """An answer without its card election key's time and sequence (``view.at``, ``view.seq``), which differ per call."""
    view = {k: v for k, v in (extra.get("view") or {}).items() if k not in ("at", "seq")}
    return {**extra, "view": view}


# ── L2-41: research steps with no name ───────────────────────────────────────────────────────────────────────────────


def _catalogue() -> dict:
    """keel-api's ``GET /v1/research/steps`` with no name: the generated catalogue's 43 steps (the SDK's vendored
    copy of ``libs/research/steps/step_catalog.json``) and a grammar."""
    steps = json.loads((_DATA / "research_step_catalog.json").read_text())["steps"]
    return {
        "catalog_version": "keel.research.steps/1#43",
        "steps": steps,
        "steps_total": len(steps),
        "grammar": {
            "references": [{}] * 4,
            "addresses": {},
            "builders": [],
            "rules": {"A": {}, "B": {}},
        },
    }


def _steps(args: dict, state) -> tuple[object, _Client]:
    whole = _catalogue()

    def answer(path, params):
        assert path == "/v1/research/steps"
        if params.get("name"):
            return {
                "catalog_version": whole["catalog_version"],
                "steps": [s for s in whole["steps"] if s["name"] == params["name"]],
                "steps_total": 1,
                "grammar": None,
            }
        return whole

    ctx, client = _ctx(answer)
    with _toolsets.level1_context(state):
        return OUTCOMES["keel_research_steps"].handler(args, ctx), client


def test_l2_41_steps_with_no_name_is_an_index_under_10000_characters():
    """L2-41 (T19, A-24): with no name the CLI printed the whole catalogue (313 KB on staging; the vendored copy is
    146 KB). With level 1 on it is each step's name, label and one line, the count, and the commands that read one or
    every step. SEED: drop the index branch in ``research_cli._steps`` -> red (the size and the index arms)."""
    result, client = _steps({}, ON)
    printed = _printed_json(result, "keel_research_steps")
    whole = _catalogue()
    assert len(whole["steps"]) == 43  # not vacuous
    assert len(printed) < 10_000, len(printed)
    env = json.loads(printed)
    assert env["steps_total"] == 43 and len(env["steps"]) == 43
    assert {tuple(sorted(r)) for r in env["steps"]} == {("about", "label", "name")}
    assert [r["name"] for r in env["steps"]] == [s["name"] for s in whole["steps"]]
    assert "grammar" not in env  # its counts stay in the text, keel_help reads it
    text = env["view"]["markdown"]
    for name in ("Backtest", "CostStress", "RepickSettings"):
        assert name in text
    assert "keel research steps --name <name>" in text and "keel research steps --all" in text
    assert "grammar (4 reference forms and 2 rules with their fixes)" in text
    # one request, as today's
    assert [(c[0], c[1], c[2].get("name")) for c in client.calls] == [
        ("get", "/v1/research/steps", None)
    ]


def test_l2_41_one_step_by_name_and_all_are_todays_answer():
    """L2-41 controls: ``--name CostStress`` and ``--all`` answer as today, with level 1 on."""
    one, _ = _steps({"name": "CostStress"}, ON)
    one_off, _ = _steps({"name": "CostStress"}, OFF)
    assert _timeless(one.extra) == _timeless(one_off.extra)
    assert one.extra["steps"][0].get("params") is not None  # the step in full
    every, _ = _steps({"all": True}, ON)
    every_off, _ = _steps({}, OFF)
    assert _timeless(every.extra) == _timeless(every_off.extra)
    assert len(every.extra["steps"]) == 43 and "params" in every.extra["steps"][0]


def test_l2_41_level1_off_is_todays_catalogue_and_no_all_flag():
    """L2-41, off: the whole catalogue, every step on its own line, and ``all`` is not in the published schema."""
    result, _ = _steps({}, OFF)
    text = result.extra["view"]["markdown"]
    assert text.startswith("Steps (43)\n- ")
    assert len(text.splitlines()) >= 43 + 2
    assert len(result.extra["steps"]) == 43 and "params" in result.extra["steps"][0]
    from keel.tools.outcomes._base import without_level1_inputs

    schema = OUTCOMES["keel_research_steps"].input_schema
    assert "all" in schema["properties"]  # declared, level 1
    assert "all" not in without_level1_inputs(schema)["properties"]  # today's schema


# ── L2-81: a study run waits inside its call; a still-running answer is short ────────────────────────────────────────


class _Clock:
    """A fake clock: ``time.sleep`` advances it, ``time.monotonic`` reads it, so a 90 s study takes no wall time."""

    def __init__(self):
        self.now = 1_000.0

    def sleep(self, seconds):
        self.now += float(seconds)

    def monotonic(self):
        return self.now


STUDY = "stu_01aaaaaaaaaaaaaaaaaaaaaaaa"


def _running_read(*, left_s=None) -> dict:
    """A study read while it runs, in the shape J05's ``34-keel_research_get`` served (made-up values): the footing,
    counts, what was tried, the locked steps and the card ride every poll today."""
    return {
        "study": {"study_id": STUDY, "version": 1, "revision": 1, "title": "Settings map of Momentum",
                  "kind_label": {"key": "map", "name": "Map a strategy's settings", "short": "Settings map"},
                  "state": "running", "evidence_hash": "e" * 64, "presentation_hash": "p" * 64,
                  "run_set_id": "rus_01aaaaaaaaaaaaaaaaaaaaaaaa", "linked_to": [], "linked_to_total": 0},
        "footing": {"days": {"start": "2025-06-01", "end": "2026-06-01"}, "data": "snap_x",
                    "data_words": "Data as of May 31, 2026",
                    "coins": {"count": 20, "chosen": "Top 20 by volume", "hash": "7" * 64},
                    "costs": {"fee": 0.00045, "slippage": 0.00045}, "costs_words": "9 bp a fill"},
        "counts": {"runs": {"planned": 14, "done": 0, "reused": 0, "failed_platform": 0}, "words": "x" * 300},
        "tried": {"sentence": "y" * 400, "family": {"configs": 12}, "account": {"configs": 40}},
        "locked": {"steps": ["split"], "words": "z" * 300},
        "card_summary": {"state_words": "Running", "numbers": [], "title": "Settings map of Momentum"},
        "card_data": {"schema": "card/2", "chips": ["Running"], "copy": "w" * 1500},
        "progress": {"progress_seq": 3, "children": 14, "done": 4,
                     "by_status": {"done": 4, "running": 2, "queued": 8},
                     "words": "4 of 12 settings done", "receipt": "Running · 4 of 12 settings done",
                     "time_words": "Running 1 min", "left_words": "about 1 min left",
                     "estimate_left_s": left_s},
        "next_call": {"tool": "keel_research_get", "args": {"study_id": STUDY, "version": 1},
                      "reason": "The study is still running (about 1 min left); read it again in about 60 s.",
                      "after_s": 60},
        "links": {"app": f"https://app.example.test/research/{STUDY}"},
        "steps": [{"id": "map", "status": "running"}] * 3,
        "views": [{"index": 0, "title": "Your bars"}],
        "page": {"words": "q" * 150},
        "can_run": False,
        "can_retry": False,
    }  # fmt: skip


def _done_read() -> dict:
    env = _running_read()
    env["study"] = {**env["study"], "state": "completed"}
    env.pop("progress")
    env.pop("next_call")
    env["headline"] = {"words": "Best Sharpe 1.02 at lookback 10"}
    env["checks"] = {"count": 0, "met": 0, "rows": []}
    return env


def _study_service(clock: _Clock, done_at: float):
    """keel-api's study routes for a study that runs until the fake clock reaches ``done_at``."""

    def answer(path, params):
        if path == "/v1/research/runs":
            return _running_read()
        assert path == f"/v1/research/studies/{STUDY}", path
        return _done_read() if clock.now >= done_at else _running_read()

    class Client(_Client):
        def post(self, path, json=None, **params):  # noqa: A002 - the client's own keyword
            self.calls.append(("post", path, params))
            return self.answer(path, params)

    client = Client(answer)
    ctx = ToolContext()
    ctx.get_client = lambda: client
    return ctx, client


def _patch_clock(monkeypatch, clock: _Clock, *, hosted: bool):
    import time as time_module

    import keel.hosting

    monkeypatch.setattr(time_module, "sleep", clock.sleep)
    monkeypatch.setattr(time_module, "monotonic", clock.monotonic)
    monkeypatch.setattr(keel.hosting, "is_hosted", lambda: hosted)


def test_l2_81_the_wait_is_under_every_hosts_limit(monkeypatch):
    """L2-81: hosted 50 s (under ChatGPT's one minute, claude.ai's reported 60 s and Claude Code's 60 s to answer);
    a terminal 300 s; the local server and the CLI's JSON the backtest run's 90 s. SEED: ``study_wait_s`` returning
    ``_poll_budget_s(ctx)`` alone -> the hosted arm reds."""
    import keel.hosting
    from keel.tools.outcomes.research_run import HOSTED_WAIT_S, study_wait_s

    monkeypatch.setattr(keel.hosting, "is_hosted", lambda: True)
    assert study_wait_s(ToolContext()) == HOSTED_WAIT_S == 50.0
    assert study_wait_s(ToolContext(is_tty=True)) == 300.0
    monkeypatch.setattr(keel.hosting, "is_hosted", lambda: False)
    assert study_wait_s(ToolContext()) == 90.0


def test_l2_81_a_90s_study_answers_done_in_its_run_call_or_one_read(monkeypatch):
    """L2-81 (A-18): on the hosted connector a 90 s study is still running after the run call's 50 s, and answers in
    about 1 KB with the read that waits for it; that one read waits inside its call and answers the finished study.
    SEED: drop ``_while_running`` in ``research_get._handler`` -> the read answers still running (red)."""
    clock = _Clock()
    _patch_clock(monkeypatch, clock, hosted=True)
    ctx, client = _study_service(clock, done_at=clock.now + 90)
    with _toolsets.level1_context(ON):
        ran = OUTCOMES["keel_research_run"].handler({"plan_id": "pln_x"}, ctx)
        first = ran.to_envelope()
        assert first["study"]["state"] == "running"
        # what a model reads: the structured content (Claude Code) and the text (a host that draws cards); the
        # run card's own data rides ``_meta`` (the study kind's card row), read by no model
        structured, card = _channels.partition(first, "study", move_card=True)
        assert len(json.dumps(structured, ensure_ascii=False)) < 2_000, structured
        assert "card_data" in card and len(first["view"]["markdown"]) < 1_000
        for gone in (
            "footing",
            "counts",
            "tried",
            "locked",
            "page",
            "steps",
            "views",
            "card_summary",
        ):
            assert gone not in first, gone
        assert first["progress"]["words"] == "4 of 12 settings done"
        assert first["next_call"]["tool"] == "keel_research_get"
        text = first["view"]["markdown"]
        assert "4 of 12 settings done" in text and "about 1 min left" in text
        assert "Waited 50 s in this call" in text
        reads_before = len(client.calls)
        got = OUTCOMES["keel_research_get"].handler({"study_id": STUDY}, ctx).to_envelope()
    assert got["study"]["state"] == "completed" and got.get("headline")
    assert clock.now - 1_000.0 >= 90
    # the read polled the state alone, then read the finished study whole once
    polls = client.calls[reads_before:]
    assert polls and all(c[0] == "get" for c in polls)
    assert [c for c in polls if c[2].get("card")] == [polls[0], polls[-1]]


def test_l2_81_a_read_past_the_bound_answers_at_once_and_level1_off_is_today(monkeypatch):
    """L2-81 controls: a served estimate past the bound answers at once (no wait), short; with level 1 off a read of a
    running study answers at once with the whole study, as today."""
    clock = _Clock()
    _patch_clock(monkeypatch, clock, hosted=True)

    def answer(path, params):
        return _running_read(left_s=600)

    ctx, client = _ctx(answer)
    with _toolsets.level1_context(ON):
        short = OUTCOMES["keel_research_get"].handler({"study_id": STUDY}, ctx).to_envelope()
    assert clock.now == 1_000.0 and len(client.calls) == 1
    assert "footing" not in short and short["progress"]["estimate_left_s"] == 600
    ctx, client = _ctx(lambda path, params: _running_read())
    with _toolsets.level1_context(OFF):
        today = OUTCOMES["keel_research_get"].handler({"study_id": STUDY}, ctx).to_envelope()
    assert clock.now == 1_000.0 and len(client.calls) == 1
    assert today["footing"] and today["tried"] and today["counts"]


def test_l2_81_research_watch_polls_the_state_and_answers_short_while_running(monkeypatch):
    """L2-81: ``keel research watch`` (CLI, JSON: 90 s) polls the state alone, reads the study whole once at the end,
    and answers short while it still runs. SEED: drop the level 1 branch in ``research_cli._watch`` -> red (every
    poll asks for the card, and the answer is the whole study). Control: level 1 off is today's loop."""
    clock = _Clock()
    _patch_clock(monkeypatch, clock, hosted=False)
    ctx, client = _study_service(clock, done_at=clock.now + 600)
    with _toolsets.level1_context(ON):
        got = OUTCOMES["keel_research_watch"].handler({"study_id": STUDY}, ctx).to_envelope()
    assert 90 <= clock.now - 1_000.0 < 95
    carded = [c for c in client.calls if c[2].get("card")]
    assert len(client.calls) > 40 and carded == [client.calls[-1]]
    assert got["study"]["state"] == "running" and "footing" not in got
    clock = _Clock()
    _patch_clock(monkeypatch, clock, hosted=False)
    ctx, client = _study_service(clock, done_at=clock.now + 600)
    with _toolsets.level1_context(OFF):
        today = OUTCOMES["keel_research_watch"].handler({"study_id": STUDY}, ctx).to_envelope()
    assert all(c[2].get("card") for c in client.calls) and today["footing"]


# ── L2-32: every check row in structured content ─────────────────────────────────────────────────────────────────────

#: I-1's proposed fit order for the study kind with level 1 (the integrator's ``_channels._STUDY.fit_steps``, handed in
#: ``handoffs/RL2-C2.md``): the card-only and restated members first, the reason a check has no number after them,
#: the rows last.
I1_STUDY_FIT_STEPS = (
    ("checks.rows_note",),
    ("checks.rows[].bar", "checks.rows[].op"),
    ("card_summary.numbers[].sample", "card_summary.top5"),
    ("card_summary.numbers",),
    ("footing", "words", "progress"),
    # Q-10581 (d431f57b42): level 1's view rows leave before the reasons and the rows, so a 9-check read keeps all.
    ("views.rows",),
    # AF F8: so does ``page``, the app's grouping of the views, which no model reads.
    ("page",),
    ("checks.rows[].withheld_reason",),
    ("checks.rows",),
)


def _w40_with_eight_rows() -> dict:
    """W40's Check read (``43-keel_research_get``, ids and hashes replaced; its card cut to a stand-in) served 5 rows
    of 8: the three it left out, in the shape of its own rows."""
    env = json.loads(
        (Path(__file__).parent / "fixtures" / "rl2_c2" / "check_five_rows_w40.json").read_text()
    )
    rows = env["checks"]["rows"]
    labels = (
        "Sharpe without its best 3 coins",
        "Beats shuffled dates",
        "Sharpe discounted for versions tried",
    )
    extra = [
        {**rows[2], "label": label, "ref": f"r{i}", "bar_index": 5 + i}
        for i, label in enumerate(labels)
    ]
    env["checks"]["rows"] = rows + extra
    return env


def test_l2_32_a_check_read_holds_every_row_under_8000_bytes():
    """L2-32 (T11, W40 Opus): structured content kept 5 of a Check's 8 rows, and the note that the text listed them
    all was the first thing the fit removed; in Claude Code the model never reads that text. With level 1 every row
    stays, under 8,000 B with I-1's fit order (rows last), the reason a check has no number kept. SEED: ``rows`` back
    to ``rows[:STRUCTURED_CHECK_ROWS]`` in ``structured_study`` -> red. Control: level 1 off keeps 5 and today's
    order."""
    env = _w40_with_eight_rows()
    assert len(env["checks"]["rows"]) == 8  # not vacuous
    # the integrator applied I-1's order as the study kind's level 1 fit (round L2): the spec itself, no stand-in
    assert _channels.CHANNEL_MAP["study"].level1_fit_steps == I1_STUDY_FIT_STEPS
    with _toolsets.level1_context(ON):
        structured, _card = _channels.partition(env, "study", move_card=True)
    rows = structured["checks"]["rows"]
    assert len(rows) == 8 and "rows_note" not in structured["checks"]
    assert len(json.dumps(structured, separators=(",", ":"), ensure_ascii=False).encode()) <= 8_000
    assert any(r.get("withheld_reason") for r in rows)
    with _toolsets.level1_context(OFF):
        today, _card = _channels.partition(env, "study", move_card=True)
    assert len(today["checks"]["rows"]) == 5


# ── L2-31: a data page's rows in structured content for a client that draws no card ──────────────────────────────────


def _w18_page() -> dict:
    """W18's map read (``09-keel_research_get``, view 0: 9 settings of one lookback axis; ids and hashes replaced): the
    served page, its rows as the card held them."""
    return json.loads(
        (Path(__file__).parent / "fixtures" / "rl2_c2" / "map_page_w18.json").read_text()
    )


def _data_read(page_for, state, *, args=None, draws_cards=False):
    """As below; ``draws_cards`` is what the client declared (I-13): False a client that draws no card, True a card
    client, None one that said nothing."""
    with _toolsets.client_cards_context(draws_cards):
        return _read(page_for, state, args=args)


def _read(page_for, state, *, args=None):
    """``keel_research_get(study_id, view=0)`` against a service whose study read names view 0 and whose data route
    answers ``page_for(params)``."""
    study = {
        "study": {"study_id": STUDY, "version": 1, "title": "Settings map of Momentum long-short"},
        "views": [{"index": 0, "title": "Your bars", "of": "map"}],
        "links": {"app": f"https://app.example.test/research/{STUDY}"},
    }

    def answer(path, params):
        if path.endswith("/data"):
            return page_for(params)
        return study

    ctx, client = _ctx(answer)
    with _toolsets.level1_context(state):
        result = OUTCOMES["keel_research_get"].handler(
            {"study_id": STUDY, "view": 0, **(args or {})}, ctx
        )
    return result.to_envelope(), client


def test_l2_31_w18s_map_rows_are_in_structured_content_for_a_client_with_no_card():
    """L2-31 (T13, A-15): W18's map rows rode only the card, which no host gives a model; Opus rebuilt the 9-cell map
    with 17 backtests (51 calls against 7). With level 1 on, for a client that draws no card, the 9 rows are in
    structured content, each trimmed to its axes, values and reference, and what they restate leaves the facts: the
    answer is no longer than today's plus the rows less the cuts, under 8,000 bytes. SEED: ``no_card_data``
    returning the page unchanged -> red (the rows' ``words`` and ``cell``, and the size). Control: off, the read and
    the card are today's."""
    page = _w18_page()
    got, client = _data_read(lambda params: copy.deepcopy(page), ON)
    assert len([c for c in client.calls if c[1].endswith("/data")]) == 1  # 9 rows fit: one read
    assert len(got["data"]) == 9
    with _toolsets.level1_context(OFF):
        today, today_card = _channels.partition(got, "study", move_card=True)
    # I-13 (the integrator): the partition keeps the rows and applies ``no_card_data`` for a no-card client itself
    with _toolsets.level1_context(ON), _toolsets.client_cards_context(False):
        structured, card = _channels.partition(got, "study", move_card=True)
    with _toolsets.level1_context(ON), _toolsets.client_cards_context(True):
        card_client, card_client_card = _channels.partition(got, "study", move_card=True)
    assert (
        "data" not in card_client and len(card_client_card["data"]) == 9
    )  # a card client: today's split
    assert no_card_data(structured) == structured  # applied once, by the partition
    rows = structured["data"]
    assert len(rows) == 9 and "data" not in card
    assert set(rows[0]) == {"result", "lookback", "sharpe", "cagr", "max_drawdown", "total_return", "days",
                            "turnover", "reference"}  # fmt: skip
    assert rows[1]["lookback"] == 10 and rows[1]["sharpe"] == page["data"][1]["sharpe"]
    assert all("result" not in end["at"] for rng in structured["facts"]["ranges"].values()
               for end in (rng["low"], rng["high"]))  # fmt: skip
    assert all("words" not in a for a in structured["facts"]["around_yours"])
    size = len(json.dumps(structured, separators=(",", ":"), ensure_ascii=False).encode())
    today_size = len(json.dumps(today, separators=(",", ":"), ensure_ascii=False).encode())
    trimmed_rows = len(json.dumps(rows, separators=(",", ":"), ensure_ascii=False).encode())
    assert size <= today_size + trimmed_rows and size < 8_000, (size, today_size, trimmed_rows)
    assert len(today_card["data"]) == 9  # a card client: the rows ride the card, as today


def test_l2_31_a_page_the_bound_cannot_hold_is_read_again_at_its_size():
    """L2-31: 25 map rows do not fit under 8,000 bytes; the page is read again at the size that fits, so keel-api's
    own cursor names the rest. SEED: ``model_sized_pages`` returning False -> red. Control: level 1 off reads 25."""
    page = _w18_page()
    rows = [{**page["data"][i % 9], "lookback": 5 + i, "reference": f"ref{i}"} for i in range(40)]

    def page_for(params):
        n = int(params.get("limit") or 25)
        return {**copy.deepcopy(page), "data": rows[:n],
                "pagination": {"cursor": f"cur{n}", "has_more": True}}  # fmt: skip

    got, client = _data_read(page_for, ON)
    reads = [c for c in client.calls if c[1].endswith("/data")]
    assert [c[2]["limit"] for c in reads][0] == 25 and len(reads) == 2
    fit = reads[1][2]["limit"]
    assert 5 <= fit < 25 and len(got["data"]) == fit and got["pagination"]["cursor"] == f"cur{fit}"
    assert f"cur{fit}" in got["view"]["markdown"]  # the text's More: names the rest
    today, client = _data_read(page_for, OFF)
    assert [c[2]["limit"] for c in client.calls if c[1].endswith("/data")] == [25]
    assert len(today["data"]) == 25
    # I-13: a card client, and a client that said nothing (the CLI), read 25 with level 1 on
    for draws in (True, None):
        carded, client = _data_read(page_for, ON, draws_cards=draws)
        assert [c[2]["limit"] for c in client.calls if c[1].endswith("/data")] == [25], draws
        assert len(carded["data"]) == 25


def test_q9724_an_explicit_limit_past_the_bound_is_read_again_at_its_size():
    """Q-9724 (W39-w2 `08`, `09`): a no-card client read a view with ``limit=25``, the page went past the bound, its
    rows moved to the card and the answer carried none ("has_more" and no row, twice). An explicit limit is now held
    to the size that fits, as the default is. SEED: the ``not args.get("limit")`` guard back -> red (one read, no
    re-read). Controls: an explicit limit that fits is read once, as asked; a card client reads what it asked."""
    page = _w18_page()
    rows = [{**page["data"][i % 9], "lookback": 5 + i, "reference": f"ref{i}"} for i in range(40)]

    def page_for(params):
        n = int(params.get("limit") or 25)
        return {**copy.deepcopy(page), "data": rows[:n],
                "pagination": {"cursor": f"cur{n}", "has_more": True}}  # fmt: skip

    got, client = _data_read(page_for, ON, args={"limit": 25})
    reads = [c[2]["limit"] for c in client.calls if c[1].endswith("/data")]
    assert reads[0] == 25 and len(reads) == 2, reads
    assert 5 <= reads[1] < 25 and len(got["data"]) == reads[1] > 1
    assert got["pagination"]["cursor"] == f"cur{reads[1]}"
    small, client = _data_read(page_for, ON, args={"limit": 3})
    assert [c[2]["limit"] for c in client.calls if c[1].endswith("/data")] == [3]
    assert len(small["data"]) == 3
    carded, client = _data_read(page_for, ON, args={"limit": 25}, draws_cards=True)
    assert [c[2]["limit"] for c in client.calls if c[1].endswith("/data")] == [25]


# ── L2-36: the runs line prints a frozen count's served words ────────────────────────────────────────────────────────


def test_l2_36_the_runs_line_prints_as_counted_when_it_ran():
    """L2-36: keel-api serves ``counts.versions_tried.counted_words`` (level 1) when a stored Check's count differs
    from today's; the text's runs line says it beside the count. SEED: drop ``counted_words`` from ``_runs_line``'s
    words -> red. Control: a count served without it reads as today."""
    from keel.tools.outcomes._research_view import _runs_line

    vt = {"count": 43, "family_name": "Momentum", "counted_words": "as counted when it ran"}
    env = {"counts": {"runs": {"words": "9 runs, 0 reused, none failed"}, "versions_tried": vt}}
    assert _runs_line(env) == (
        "Runs: 9 runs, 0 reused, none failed · versions tried for Momentum: 43 (as counted when it ran)"
    )
    today = {"counts": {"runs": {"words": "9 runs"}, "versions_tried": {"count": 43}}}
    assert _runs_line(today) == "Runs: 9 runs · versions tried: 43"


# ── L2-91: each view named by what it holds ──────────────────────────────────────────────────────────────────────────


def _check_with_views() -> dict:
    """W40's Check (the fixture above) with the view rows a study read serves (``StudyViewRow``: index, title,
    family, of), as a finished Check's views are drawn."""
    env = _w40_with_eight_rows()
    env["views"] = [
        {"index": 0, "title": "Your bars", "family": "Checks", "of": "checks"},
        {"index": 1, "title": "Costs from none to six times", "family": "Curve", "of": "costs"},
        {"index": 2, "title": "Trading 1 to 3 days late", "family": "Curve", "of": "late"},
        {"index": 3, "title": "Exits by reason", "family": "Table", "of": "exits.by_reason"},
    ]
    return env


def test_l2_91_a_finished_checks_answer_has_one_line_a_view_by_what_it_holds():
    """L2-91 (A-20): a study's views were named by section, not by what each held; W39 read nine views (250,000
    characters) to find exits by reason. With level 1 the text has one line a view, by its index, its title and what
    it holds (the served words of the check rows read from its step), and structured content lists them too. SEED:
    ``_views_line`` ignoring ``level1`` -> red. Control: off, today's one line and the count."""
    from keel.tools.outcomes._research_view import structured_study, study_text

    env = _check_with_views()
    text = study_text(env, level1=True)
    assert "- 1 Costs from none to six times: Sharpe at twice the costs: −0.20" in text
    assert "- 3 Exits by reason" in text
    assert "Charts (4)" in text
    with _toolsets.level1_context(ON):
        views = structured_study(env)["views"]
    assert views["total"] == 4 and [r["index"] for r in views["rows"]] == [0, 1, 2, 3]
    assert views["rows"][2]["holds"].startswith("Sharpe a day late: ")
    today = study_text(env, level1=False)
    assert (
        "Charts (4): Your bars · Costs from none to six times" in today and "- 1 Costs" not in today
    )
    with _toolsets.level1_context(OFF):
        assert structured_study(env)["views"] == {"total": 4}
