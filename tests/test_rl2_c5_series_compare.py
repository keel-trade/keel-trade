"""Round L2, lane C5: series and compare (plan ``specs/_work/06-round-l2-plan.md`` §3.8, L2-56 to L2-58).

* L2-56 (T19, A-7): ``keel_series`` over five runs answered 404,507 characters and the host cut it whole (W31, all
  three models). Its answer is now paged by size: the days one answer holds scale with the runs and columns so it
  stays under `PAGE_BOUND` (30,000 characters since FR1 lane P), with ``next_start``, ``next`` and ``left_out`` naming the whole read and every
  day left out. Nothing inside a day is cut and every served number is relayed as served.
* L2-57 (T27): a compare whose runs belong to two or more strategies offers the set read (``members``) in ``more``.
* L2-58 (A-5): the compare-study line is one sentence.

Each arm drives the real handler over a recording client; nothing talks to a network. The series fixture has the
shape of W31's saved answer (a row of eleven numbers a day, about 315 characters) with this test's own ids and
numbers.
"""

from __future__ import annotations

import copy
import json
import re
from datetime import date, timedelta
from typing import Any

import pytest
from keel.errors import KeelError, ValidationError
from keel.tools.outcomes import _toolsets
from keel.tools.outcomes import series as series_tool
from keel.tools.outcomes._base import ToolContext


SERIES_ON = _toolsets.Level1State(on=True, capabilities=frozenset({"series"}))
RUNS = [f"btr_01c5run{k}aaaaaaaaaaaaaaaaaaa" for k in range(8)]


class Client:
    """Answers by path; records every call. A path with no answer is an error the test sees."""

    def __init__(self, answers: dict[str, Any]):
        self.answers = answers
        self.calls: list[tuple[str, str, dict]] = []

    def _answer(self, method: str, path: str, payload: dict) -> Any:
        self.calls.append((method, path, payload))
        key = f"{method} {path}"
        if key not in self.answers:
            raise AssertionError(f"unexpected call {key} {payload}")
        answer = self.answers[key]
        return copy.deepcopy(answer(payload) if callable(answer) else answer)

    def get(self, path, headers=None, **params):
        return self._answer("GET", path, params)

    def post(self, path, json=None, headers=None, **params):
        return self._answer("POST", path, json or {})


# ── a stand-in for GET /v1/backtests/{id}/series (utils.backtest_series.series) ─────────────────────────────


def _row(day: date, i: int, k: int) -> dict:
    """One day's row with full-precision floats, as the service serves them (about 315 characters)."""
    return {
        "day": day.isoformat(),
        "equity": 10000 + i * 13.371234567891 + k * 0.731234567891234,
        "return": 0.0012345678901234 * ((i % 7) - 3) + k * 1e-6,
        "pnl": 12.345678901234567 * ((i % 5) - 2),
        "exposure": 0.98765432109876 - k * 0.01,
        "net_exposure": 0.123456789012345,
        "price": 11.23456789012345,
        "funding": -0.0123456789012345,
        "cost": -0.567890123456789,
        "turnover": 0.0345678901234567,
        "gap_days": 0,
    }


def _rows(first: str, count: int, k: int) -> list[dict]:
    start = date.fromisoformat(first)
    return [_row(start + timedelta(days=i), i, k) for i in range(count)]


def _refused(asked: str, first: str, last: str) -> ValidationError:
    """keel-api's ``DAY_OUTSIDE_RUN`` 422, as ``keel.errors`` reads it."""
    err = ValidationError(
        f"{asked} is outside the run, which covers {first} to {last}.",
        error_code="DAY_OUTSIDE_RUN",
    )
    err.detail = {"code": "DAY_OUTSIDE_RUN", "first": first, "last": last}
    return err


def _service(run_id: str, rows: list[dict], *, coins: int = 0, weight_coins: int = 0):
    """The series read of one run: refuses a bound outside the run, serves at most 4,000 days and 92 days of
    weights, and states its volatility over the days it served (a number the stretch moves, so a test can tell)."""

    def serve(params: dict) -> dict:
        first, last = rows[0]["day"], rows[-1]["day"]
        start, end = params.get("start"), params.get("end")
        for bound in (start, end):
            if bound and (bound < first or bound > last):
                raise _refused(bound, first, last)
        part = [
            r for r in rows if (not start or r["day"] >= start) and (not end or r["day"] <= end)
        ]
        served = part[:4000]
        block = {
            "job_id": run_id,
            "source": "kept",
            "first": served[0]["day"],
            "last": served[-1]["day"],
            "count": len(served),
            "next_start": part[4000]["day"] if len(part) > 4000 else None,
            "days": served,
            "warmup": {"days_included": True, "traded_from": first, "numbers": "counted"},
            "volatility": {
                "value": 0.1 + len(served) / 10_000,
                "measure": "volatility.research.daily",
                "days": len(served),
                "warmup_days": "dropped",
            },
            "measures": {
                "volatility": "volatility.research.daily",
                "turnover": "turnover.engine.traded.day",
            },
            "funding_basis": "split",
            "not_kept": [],
            "restore": None,
        }
        wanted = set((params.get("include") or "").split(","))
        if "by_coin" in wanted:
            block["by_coin"] = [
                {
                    "coin": f"C{c:03d}",
                    "orders": 100 + c,
                    "traded": 123456.78901234 + c,
                    "turnover": 0.0123456789,
                    "fees": 12.3456789 + c,
                }
                for c in range(coins)
            ]
        if "weights" in wanted:
            held = served[:92]
            block["weights"] = {
                "basis": "held",
                "days": [
                    {"day": r["day"], "w": {f"C{c:03d}": 0.0123456789 for c in range(weight_coins)}}
                    for r in held
                ],
                "next_start": served[92]["day"] if len(served) > 92 else None,
            }
        return block

    return serve


def _client(runs: dict[str, list[dict]], **kw: Any) -> Client:
    return Client(
        {
            f"GET /v1/backtests/{run_id}/series": _service(run_id, rows, **kw)
            for run_id, rows in runs.items()
        }
    )


def _series(args: dict, client: Client) -> dict:
    with _toolsets.level1_context(SERIES_ON):
        return series_tool.TOOL.handler(args, ToolContext(api_client=client)).to_envelope()


def _chars(env: dict) -> int:
    """What the local server sends (``_mcp_adapter``: ``json.dumps(result.to_envelope(), default=str)``)."""
    return len(json.dumps(env, default=str))


def _call_args(call: str) -> dict:
    """The arguments of a ``keel_series ids=[…] read=… start=… [end=…] [include=[…]]`` line."""
    m = re.fullmatch(
        r"keel_series ids=(\[[^\]]*\]) read=(\w+) start=(\S+)(?: end=(\S+))?(?: include=(\[[^\]]*\]))?",
        call,
    )
    assert m, call
    args: dict[str, Any] = {
        "ids": json.loads(m.group(1).replace("'", '"')),
        "read": m.group(2),
        "start": m.group(3),
    }
    if m.group(4):
        args["end"] = m.group(4)
    if m.group(5):
        args["include"] = json.loads(m.group(5).replace("'", '"'))
    return args


def _follow(first_args: dict, client: Client) -> tuple[list[dict], dict[str, list[str]]]:
    """Read page after page through every read each answer names; every page's days by run."""
    pending, pages = [first_args], []
    seen: dict[str, list[str]] = {}
    while pending:
        env = _series(pending.pop(0), client)
        pages.append(env)
        for block in env["series"]:
            seen.setdefault(block["job_id"], []).extend(r["day"] for r in block["days"])
        if env.get("next"):
            pending.append(_call_args(env["next"]))
        for call in (env.get("left_out") or {}).get("reads") or []:
            pending.append(_call_args(call))
        assert len(pages) < 60, "the pages never end"
    return pages, seen


# ── L2-56: the series answer paged by size ───────────────────────────────────────────────────────────────────


W31_START, W31_END = "2026-04-13", "2026-12-14"  # W31's five runs, 246 days each


def _w31() -> dict[str, list[dict]]:
    return {run_id: _rows(W31_START, 246, k) for k, run_id in enumerate(RUNS[:5])}


#: W31 wave 2 (FR1 lane P): Claude Code cut both whole-window reads at 63,755 characters (its cut is 25,000 tokens of
#: this dense JSON) and passed a 25,400-character page whole.
HOST_CUT_SEEN = 63_755
PAGE_SEEN_WHOLE = 25_400


def test_a_page_fits_inside_the_host_cut_with_margin():
    """# SEED: PAGE_BOUND = 60_000 (round L2's) → red: a page that size is within 6% of the size the host cut.
    Control: the bound still holds the page the host passed whole, so pages do not shrink past what worked."""
    assert series_tool.PAGE_BOUND <= HOST_CUT_SEEN // 2, series_tool.PAGE_BOUND
    assert series_tool.PAGE_BOUND >= PAGE_SEEN_WHOLE, series_tool.PAGE_BOUND


def test_five_runs_over_246_days_answer_under_the_bound_with_next_start():
    runs = _w31()
    client = _client(runs)
    env = _series({"ids": RUNS[:5], "start": W31_START, "end": W31_END}, client)
    # Non-vacuity: the rows alone, as served, are about W31's 404,507 characters.
    served = sum(len(json.dumps(rows)) for rows in runs.values())
    assert served > 6 * series_tool.PAGE_BOUND, served
    assert _chars(env) <= series_tool.PAGE_BOUND, _chars(env)
    # One read per run, as today: paging costs no second request.
    assert len(client.calls) == 5
    days = [[r["day"] for r in block["days"]] for block in env["series"]]
    assert all(d == days[0] for d in days) and len(days[0]) >= 12, len(days[0])
    last = days[0][-1]
    following = (date.fromisoformat(last) + timedelta(days=1)).isoformat()
    assert env["next_start"] == following
    assert env["next"] == (f"keel_series ids={RUNS[:5]} read=daily start={following} end={W31_END}")
    line = env["left_out"]["line"]
    assert line.startswith(
        f"Days {W31_START} to {last}: {len(days[0])} of the 246 days from {W31_START}"
    )
    assert env["left_out"]["days"] == {
        "first": following,
        "last": W31_END,
        "count": 246 - len(days[0]),
    }
    assert f"More days: {env['next']}." in env["summary"]


def test_a_page_loses_no_fact():
    runs = _w31()
    client = _client(runs)
    env = _series({"ids": RUNS[:5], "start": W31_START, "end": W31_END}, client)
    whole = [_service(r, runs[r])({"start": W31_START, "end": W31_END}) for r in RUNS[:5]]
    for block, served in zip(env["series"], whole, strict=True):
        # Every served number but the days past the page is relayed as served: the run's whole read, its
        # volatility over that read, its warm-up, measures and what it did not keep.
        for key in (
            "job_id",
            "source",
            "first",
            "last",
            "count",
            "warmup",
            "volatility",
            "measures",
            "not_kept",
        ):
            assert block[key] == served[key], key
        # The days held are the served days, unchanged, up to the page's last day.
        assert block["days"] == served["days"][: len(block["days"])]
        assert block["page"] == {
            "first": block["days"][0]["day"],
            "last": block["days"][-1]["day"],
            "count": len(block["days"]),
        }
        assert block["next_start"] == served["days"][len(block["days"])]["day"]
    # Each run's summary line is today's whole-read line, with the page's days after it.
    assert "246 days, 2026-04-13 to 2026-12-14 (kept)" in env["summary"]
    assert "volatility 0.12 a year (volatility.research.daily, 246 days)" in env["summary"]


def test_reading_the_pages_serves_every_day_once_each_page_under_the_bound():
    runs = _w31()
    client = _client(runs)
    pages, seen = _follow({"ids": RUNS[:5], "start": W31_START, "end": W31_END}, client)
    assert len(pages) > 1
    assert all(_chars(p) <= series_tool.PAGE_BOUND for p in pages)
    for run_id, rows in runs.items():
        assert seen[run_id] == [r["day"] for r in rows]
    assert "next" not in pages[-1] and "left_out" not in pages[-1]


def test_one_run_that_fits_is_today_s_answer():
    # W31 Opus's 08 read was one run, 122 days, 39,610 characters, read whole; under FR1's 30,000 bound one run of
    # 80 days is the read that fits.
    rows = _rows(W31_START, 80, 0)
    client = _client({RUNS[0]: rows})
    env = _series({"ids": [RUNS[0]], "start": W31_START, "end": rows[-1]["day"]}, client)
    served = _service(RUNS[0], rows)({"start": W31_START, "end": rows[-1]["day"]})
    assert _chars(env) <= series_tool.PAGE_BOUND
    assert env == {
        "share_url": None,
        "read": "daily",
        "series": [served],
        "summary": (
            f"{RUNS[0]}: 80 days, 2026-04-13 to 2026-07-01 (kept); trading from 2026-04-13 (the first day after "
            # F133 (L1-33): a read from the first day after warm-up says its first day held.
            "warm-up); first day held 2026-04-13; volatility 0.11 a year (volatility.research.daily, 80 days)"
        ),
    }


def test_runs_over_different_days_name_a_read_each_can_take():
    # One run over the year, one that starts in June, one that ends in March: every named read is one the
    # service takes, and following them serves every day of every run once.
    runs = {
        RUNS[0]: _rows("2025-01-01", 365, 0),
        RUNS[1]: _rows("2025-06-01", 214, 1),
        RUNS[2]: _rows("2025-01-01", 90, 2),
    }
    client = _client(runs)
    env = _series({"ids": RUNS[:3]}, client)
    assert _chars(env) <= series_tool.PAGE_BOUND
    assert env["series"][1]["days"] == [] and env["series"][1]["page"]["count"] == 0
    pages, seen = _follow({"ids": RUNS[:3]}, client)
    assert all(_chars(p) <= series_tool.PAGE_BOUND for p in pages)
    for run_id, rows in runs.items():
        assert seen[run_id] == [r["day"] for r in rows]
    # The run that starts in June is read from its own first day, not refused.
    reads = [c for p in pages for c in (p.get("left_out") or {}).get("reads") or []]
    assert any(f"ids=['{RUNS[1]}'] read=daily start=2025-06-01" in c for c in reads), reads


def test_weights_never_run_past_the_days_the_service_served_them():
    runs = {RUNS[0]: _rows("2025-01-01", 200, 0), RUNS[1]: _rows("2025-01-01", 200, 1)}
    client = _client(runs, weight_coins=12)
    env = _series({"ids": RUNS[:2], "include": ["weights"]}, client)
    assert _chars(env) <= series_tool.PAGE_BOUND
    for block in env["series"]:
        days = [r["day"] for r in block["days"]]
        assert [w["day"] for w in block["weights"]["days"]] == days
        assert block["weights"]["next_start"] == block["next_start"]
    assert "include=['weights']" in env["next"]
    pages, seen = _follow({"ids": RUNS[:2], "include": ["weights"]}, client)
    for run_id, rows in runs.items():
        assert seen[run_id] == [r["day"] for r in rows]


def test_by_coin_over_the_read_is_named_when_it_alone_would_pass_the_bound():
    runs = {run_id: _rows("2025-01-01", 60, k) for k, run_id in enumerate(RUNS)}
    client = _client(runs, coins=120)
    env = _series({"ids": RUNS, "include": ["by_coin"]}, client)
    assert _chars(env) <= series_tool.PAGE_BOUND
    fields = env["left_out"]["fields"]
    gone = [i for i, block in enumerate(env["series"]) if "by_coin" not in block]
    assert gone and set(fields) == {f"series[{i}].by_coin" for i in gone}
    for i in gone:
        call = fields[f"series[{i}].by_coin"].split(": ", 1)[1]
        args = _call_args(call)
        assert args["ids"] == [RUNS[i]] and args["include"] == ["by_coin"]
        alone = _series(args, client)
        assert len(alone["series"][0]["by_coin"]) == 120 and _chars(alone) <= series_tool.PAGE_BOUND
    kept = [i for i in range(len(RUNS)) if i not in gone]
    assert kept and all(len(env["series"][i]["by_coin"]) == 120 for i in kept)


def test_totals_are_not_paged():
    totals = {"stretch": {"start": "2026-01-01", "end": "2026-03-31", "days": 90}, "line": "x"}
    client = Client({f"GET /v1/backtests/{r}/totals": totals for r in RUNS[:2]})
    env = _series({"ids": RUNS[:2], "read": "totals"}, client)
    assert "left_out" not in env and "next_start" not in env


def test_off_the_tool_is_not_there():
    with _toolsets.level1_context(_toolsets.LEVEL1_OFF):
        with pytest.raises(KeelError) as raised:
            series_tool.TOOL.handler({"ids": [RUNS[0]]}, ToolContext(api_client=Client({})))
    assert raised.value.detail["reason"] == "level1_off"


# ── L2-58 (A-5): the compare-study line is one sentence, every fact kept ───────────────────────────────────


def _sentences(text: str) -> int:
    return len(re.findall(r"[.!?](?=\s|$)", text))


def test_the_compare_study_line_is_one_sentence_and_keeps_its_facts():
    from keel.errors import NotFoundError

    from tests.test_r3c_c_answers import ON, SET_STRATEGY, _me, _two_versions

    quant = [{"template": "compare", "higher_plans": [{"id": "quant", "name": "Quant"}]}]
    included = _two_versions(ON, _me(["check", "compare"]))
    lacking = _two_versions(ON, _me(["check"], quant))
    unread = _two_versions(ON, NotFoundError("Not Found"))
    for env in (included, lacking, unread):
        line = env["study_compare"]["line"]
        assert _sentences(line) == 1, line
        # What the study measures, as before.
        assert "too small to matter" in line and "how alike the versions' returns are" in line, line
    # The call, and the plans that have it, as before.
    for env in (included, unread):
        line = env["study_compare"]["line"]
        assert (
            "keel_research_plan" in line and 'template="compare"' in line and "2 versions" in line
        )
        assert env["next_call"]["args"] == {
            "template": "compare",
            "subjects": [f'Strategy("{SET_STRATEGY}@1")', f'Strategy("{SET_STRATEGY}@2")'],
        }
    # Q-9811 (D-15): a compare answer is not a limit, so it says the plan does not include the study and names no
    # other plan (the study's wall names them, when one is planned).
    assert lacking["study_compare"]["line"].endswith("this plan does not include it.")
    assert "Quant" not in json.dumps(lacking["study_compare"])
    assert "more_plans" not in lacking["study_compare"] and "next_call" not in lacking


# ── L2-57 (T27): a compare across strategies offers the read of them together ──────────────────────────────


OTHER_STRATEGIES = [f"str_01c5strat{k}aaaaaaaaaaaaaaaaa" for k in range(3)]


def _across(state, ids: list[str], strategies: list[str], window: tuple[str, str] | None = None):
    """A compare of ``ids``, run ``i`` a run of ``strategies[i]`` (lane 3c's set harness, its own ids)."""
    from keel.tools.outcomes import backtest_compare as compare_tool

    from tests.test_r3c_c_answers import _set_client

    client = _set_client()
    for index, run_id in enumerate(ids):
        key = f"GET /v1/backtests/{run_id}"
        client.answers[key] = {
            **client.answers[key],
            "strategy_id": strategies[index],
            "strategy_name": f"Book {index}",
        }
        if window and index:
            client.answers[key].update(start_date=window[0], end_date=window[1])
    with _toolsets.level1_context(state):
        return compare_tool.BACKTEST_COMPARE.handler(
            {"backtest_ids": ids}, ToolContext(api_client=client)
        ).to_envelope()


def _members(env: dict) -> list[dict]:
    """The set read entries of ``more`` (the compare's ``tried`` rows add their own breakdown read, F117, L1-13)."""
    return [m for m in env.get("more") or [] if (m.get("args") or {}).get("members")]


def test_a_three_strategy_compare_offers_the_members_read_in_more():
    from keel.tools.outcomes import backtest_compare as compare_tool

    from tests.test_r3c_c_answers import ON, SET_IDS

    ids = SET_IDS[:3]
    env = _across(ON, ids, OTHER_STRATEGIES)
    (entry,) = [m for m in env["more"] if m["args"].get("members")]
    assert entry["tool"] == "keel_backtest_compare" and entry["args"] == {"members": ids}
    for fact in (
        "return, volatility, Sharpe and drawdown",
        "correlation",
        "share of the set's return and risk",
    ):
        assert fact in entry["adds"], entry["adds"]
    assert "`weights`" in entry["adds"]
    # The named call is one the tool takes: its body names every run, and nothing else is needed.
    body, refs, named = compare_tool._together_body(entry["args"])
    assert refs == ids and named is None
    # An optional read, never the next call (Opus follows a next call).
    assert (env.get("next_call") or {}).get("tool") != "keel_backtest_compare"
    # Two strategies are a set too.
    two = _across(ON, SET_IDS[:2], OTHER_STRATEGIES[:2])
    assert [m["args"] for m in _members(two)] == [{"members": SET_IDS[:2]}]


def test_control_runs_of_one_strategy_off_or_no_members_offer_no_set_read():
    from tests.test_r3c_c_answers import OFF, ON, SET_IDS, SET_STRATEGY

    one = _across(ON, SET_IDS[:3], [SET_STRATEGY] * 3)
    assert not _members(one)
    assert not _members(_across(OFF, SET_IDS[:3], OTHER_STRATEGIES))
    no_members = _toolsets.Level1State(on=True, capabilities=frozenset({"series", "find"}))
    assert not _members(_across(no_members, SET_IDS[:3], OTHER_STRATEGIES))


def test_runs_sharing_under_the_set_read_floor_are_not_offered_it():
    from tests.test_r3c_c_answers import ON, SET_IDS

    # The baseline covers 2025-06-01 to 2026-12-01; the others start 2026-11-21: ten days shared, under 30.
    env = _across(ON, SET_IDS[:3], OTHER_STRATEGIES, window=("2026-11-21", "2026-12-01"))
    assert not _members(env)
    # Thirty days shared is enough.
    env = _across(ON, SET_IDS[:3], OTHER_STRATEGIES, window=("2026-11-01", "2026-12-01"))
    assert [m["args"] for m in _members(env)] == [{"members": SET_IDS[:3]}]


def test_with_the_integrator_rows_the_model_reads_more():
    """I-1's rows (applied by the round L2 integrator): ``more`` in the comparison kind's level 1 structured keys and
    text lines."""
    from keel.tools.outcomes import _channels

    from tests.test_r3c_c_answers import ON, SET_IDS

    env = _across(ON, SET_IDS[:3], OTHER_STRATEGIES)
    assert "more" in _channels.CHANNEL_MAP["comparison"].level1_structured
    assert ("more", "more", None) in _channels.LEVEL1_TEXT_LINES["comparison"]
    structured, _card = _channels.partition(env, "comparison", move_card=False)
    assert structured["more"] == env["more"]
    assert "more" not in _channels.unassigned_paths(env, "comparison")
    (said,) = [x for x in _channels.level1_lines(env, "comparison") if x.startswith("more: ")]
    # agent-surface-quality (lane K2): the entry is said as its call and what it adds, not as compact JSON.
    assert "keel_backtest_compare(members=[" in said and SET_IDS[0] in said and " adds " in said
