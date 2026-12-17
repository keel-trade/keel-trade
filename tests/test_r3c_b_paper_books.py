"""Round 3c, lane B: paper books in ``keel_live_monitor`` and ``keel_deployments_list`` (quant-direction-and-plans
``specs/_work/03-round-3c-plan.md``, items 3C-11, 3C-12, 3C-13, 3C-19). Each held dark by level 1
(``books_events``); off, every answer is today's.

* 3C-12: a book's last run is read against its start. ``last_run.at`` is the close the run used, never when it ran
  (``signal_as_of_time``): W37's "last run 11 hours before the book began" was the start's first run on the last bar
  closed before it, so that run says so; a run recorded before the start is not served as the book's. A book with
  no evaluation says it is too young to rank, and its start and age are in words on the overview, the list and the
  portfolio.
* 3C-11: the evaluations the book has run and the ones in its comparison are said apart when they differ.
* 3C-13: rows hold no storage key, org, content hash, config id or cron string; a live book keeps its account id.
* 3C-19: the graduation block is served once, with what it gates beside it.

Every arm drives the real handler over a recording client (``test_d6_book_tools_level1.Recorder``).

SEEDS (2026-12-15, each reversed by reversing the edit): ``_last_run_block`` ignoring ``started_at`` reds both
last-run arms; ``row_without_internals`` returning the row unchanged reds the two internals arms (the off control
stays green); ``eval_counts_line`` returning ``None`` reds ``test_on_the_two_counts_are_said_apart``.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from keel.tools.outcomes import _bootstrap, _toolsets

from .test_d6_book_tools_level1 import (
    BOOK_READ,
    COMPARISON,
    EQUITY,
    ON,
    Recorder,
    _run,
)


_bootstrap()

START = datetime.now(UTC) - timedelta(hours=3)
START_TEXT = START.isoformat(sep=" ")
#: D-09: the book's equity read dated after its start (its start's own value, then a mark), as keel-api serves a
#: three-hour-old book's; the shared fixture's points (Nov 13, Dec 14) predate this START, and a last point before
#: the start is no measure (``_paper_pnl``).
EQUITY_SINCE_START = {
    **EQUITY,
    "points": [
        {"timestamp": START.isoformat(), "equity": 1000.0, "twr_pct": 0.0},
        {"timestamp": (START + timedelta(hours=1)).isoformat(), "equity": 964.0, "twr_pct": -3.6},
    ],
}
INTERNALS = ("s3_key", "org_id", "source_hash", "config_id")


def _row(**over):
    row = {
        "deployment_id": "dep_p",
        "strategy_id": "str_a",
        "name": "Momentum",
        "status": "LIVE",
        "schedule": "cron(59 11 * * ? *)",
        "next_run_at": "2099-01-01T12:00:00Z",
        "s3_key": "strategies/str_a/versions/abc/strategy.py",
        "source_hash": "abc",
        "org_id": "org_x",
        "account_id": "acc_paper",
        "config_id": "scf_x",
        "deployed_at": START_TEXT,
        "venue": {"code": "PAPER", "capital_class": "practice"},
        "parity": {"eval_count": 0, "is_day0": True},
        "graduation": {
            "ready": False,
            "criteria": {"evals": {"count": 1, "required": 20}},
            "carry_over": {"schedule": "cron(59 11 * * ? *)", "commit_seq": 1},
        },
    }
    row.update(over)
    return row


def _routes(row, executions=None):
    return {
        ("GET", "/v1/deployments/dep_p"): dict(row),
        ("GET", "/v1/deployments/dep_p/stats"): {},
        ("GET", "/v1/deployments/dep_p/equity"): EQUITY_SINCE_START,
        ("GET", "/v1/deployments/dep_p/executions"): executions or [],
        ("GET", "/v1/paper/dep_p/book"): BOOK_READ,
        ("GET", "/v1/paper/dep_p/comparison"): COMPARISON,
    }


def _execution(ran: datetime, bar: datetime) -> dict:
    return {
        "signal_status": "completed",
        "execution_status": "completed",
        "order_count": 0,
        "signal_as_of_time": bar.isoformat(sep=" "),
        "activity_at": ran.isoformat(sep=" "),
    }


def _overview(row, executions=None, state=ON):
    return _run(
        "keel_live_monitor", {"deployment_id": "dep_p"}, Recorder(_routes(row, executions)), state
    )


# ── 3C-12 ──────────────────────────────────────────────────────────────────────────────────────────────────────


def test_on_a_run_recorded_before_the_start_is_not_the_books(paper_sdk_released):
    before = START - timedelta(hours=11)
    env = _overview(_row(), [_execution(before, before)])
    assert env["last_run"]["text"].startswith("No run yet since this book started (")
    assert "placed no orders" not in json.dumps(env["last_run"])


def test_on_a_first_run_on_the_bar_before_the_start_says_so(paper_sdk_released):
    """W37: the start's first run used the 12:00 close, eleven hours before the 23:24 start."""
    bar = START - timedelta(hours=11)
    env = _overview(_row(), [_execution(START + timedelta(minutes=1), bar)])
    text = env["last_run"]["text"]
    assert text.startswith("The last run placed no orders")
    assert "the last bar closed before the book started" in text and "; it ran " in text


def test_off_the_last_run_is_todays(paper_sdk_released):
    bar = START - timedelta(hours=11)
    env = _overview(
        _row(), [_execution(START + timedelta(minutes=1), bar)], state=_toolsets.LEVEL1_OFF
    )
    assert (
        env["last_run"]["text"].endswith("close.")
        and "before the book" not in env["last_run"]["text"]
    )
    assert "ran_at" not in env["last_run"]


def test_on_a_book_with_no_evaluation_is_too_young_to_rank(paper_sdk_released):
    row = _row(graduation={"ready": False, "criteria": {"evals": {"count": 0}}})
    notes = _overview(row)["book_notes"]
    assert notes[0].startswith("Too young to rank: no evaluation has run since it started. Return")
    assert notes[1].startswith(
        "Too young to rank: no evaluation has run since it started (started "
    )
    assert "3 hours ago" in notes[1]


def test_on_a_book_with_an_evaluation_gives_its_age_and_count(paper_sdk_released):
    notes = _overview(_row())["book_notes"]
    assert notes[0].startswith("Return including open positions")
    assert any(
        n.startswith("Started ") and n.endswith("3 hours ago; 1 evaluation since.") for n in notes
    )


# ── 3C-11 ──────────────────────────────────────────────────────────────────────────────────────────────────────


def test_on_the_two_counts_are_said_apart(paper_sdk_released):
    notes = _overview(_row())["book_notes"]
    assert (
        "1 evaluation has run; 0 are in the comparison with Keel's run of its version "
        "(`graduation.criteria.evals.count` counts the first, `gap.eval_count` the second)."
    ) in notes
    # control: equal counts need no sentence
    same = _row(graduation={"ready": False, "criteria": {"evals": {"count": 0}}})
    assert not [n for n in _overview(same)["book_notes"] if "in the comparison with" in n]


# ── 3C-13 and 3C-19 ────────────────────────────────────────────────────────────────────────────────────────────


def test_on_the_overview_row_holds_no_internals_and_graduation_once(paper_sdk_released):
    env = _overview(_row())
    text = json.dumps(env)
    for key in (*INTERNALS, "account_id"):  # a paper book's account id goes too
        assert f'"{key}"' not in text, key
    assert "cron(" not in text
    assert env["data"]["next_run_at"] == "2099-01-01T12:00:00Z" and env["next_run"]["text"]
    assert "graduation" not in env["data"] and env["graduation"]["ready"] is False
    assert env["graduation_means"].startswith("`graduation` gates the go-live hand-off only")


def test_off_the_overview_row_is_todays(paper_sdk_released):
    env = _overview(_row(), state=_toolsets.LEVEL1_OFF)
    for key in INTERNALS:
        assert key in env["data"], key
    assert env["data"]["schedule"].startswith("cron(") and "graduation" in env["data"]
    assert "graduation_means" not in env


@pytest.mark.parametrize("capital_class", ["practice", "real"])
def test_on_the_deployments_list_rows_hold_no_internals(paper_sdk_released, capital_class):
    row = _row(venue={"code": "X", "capital_class": capital_class}, account_id="acc_1")
    client = Recorder({("GET", "/v1/deployments"): {"data": [row], "next_cursor": None}})
    env = _run("keel_deployments_list", {}, client, ON)
    (served,) = env["deployments"]
    text = json.dumps(served)
    assert all(f'"{k}"' not in text for k in INTERNALS) and "cron(" not in text
    if capital_class == "real":
        assert served["account_id"] == "acc_1"  # a live book keeps its account
    else:
        assert "account_id" not in served
    # F40 (open list L1-26): every book's row carries its age, a live book's as a paper book's.
    assert served["age"].endswith("3 hours ago")
    off = _run("keel_deployments_list", {}, client, _toolsets.LEVEL1_OFF)["deployments"][0]
    assert off["s3_key"] and off["schedule"].startswith("cron(") and "age" not in off


def test_on_the_portfolio_rows_carry_their_age_and_no_cron(paper_sdk_released):
    row = {
        "deployment_id": "dep_p",
        "schedule": "cron(59 11 * * ? *)",
        "deployed_at": START_TEXT,
        "venue": {"code": "PAPER", "capital_class": "practice"},
    }
    answers = iter(
        [
            {"capital_class": "real", "deployments": []},
            {"capital_class": "practice", "deployments": [row]},
        ]
    )
    client = Recorder({("GET", "/v1/deployments/portfolio/summary"): lambda: next(answers)})
    env = _run("keel_live_monitor", {}, client, ON)
    (paper,) = env["paper"]["deployments"]
    assert paper["age"].endswith("3 hours ago") and "schedule" not in paper
    # 3C-20: only paper books, so the answer leads with them and says there is no live account
    keys = list(env)
    assert keys.index("portfolio_note") < keys.index("paper") < keys.index("data")
    assert env["portfolio_note"].startswith("No live account: every book here is a paper book")


def test_on_a_live_portfolio_row_carries_its_age(paper_sdk_released):
    """F40 (open list L1-26): the live section's rows carry their age, as the paper section's do (3C-12).

    SEED: ``aged`` returning ``row_without_internals(row)`` alone reds this arm; the paper arm above stays green."""
    live = {
        "deployment_id": "dep_l",
        "schedule": "cron(59 11 * * ? *)",
        "deployed_at": START_TEXT,
        "venue": {"code": "HYPERLIQUID", "capital_class": "real"},
    }
    answers = iter(
        [
            {"capital_class": "real", "deployments": [live]},
            {"capital_class": "practice", "deployments": []},
        ]
    )
    client = Recorder({("GET", "/v1/deployments/portfolio/summary"): lambda: next(answers)})
    env = _run("keel_live_monitor", {}, client, ON)
    (row,) = env["data"]["deployments"]
    assert row["age"].endswith("3 hours ago") and "schedule" not in row


def test_off_a_paper_only_portfolio_is_todays(paper_sdk_released):
    answers = iter(
        [
            {"capital_class": "real", "deployments": []},
            {"capital_class": "practice", "deployments": [{"deployment_id": "dep_p"}]},
        ]
    )
    client = Recorder({("GET", "/v1/deployments/portfolio/summary"): lambda: next(answers)})
    env = _run("keel_live_monitor", {}, client, _toolsets.LEVEL1_OFF)
    keys = list(env)
    assert "portfolio_note" not in env and keys.index("data") < keys.index("paper")


# ── 3C-18 and 3C-20 (a pending block) ──────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("state", [ON, _toolsets.LEVEL1_OFF])
def test_an_empty_target_is_all_cash(paper_sdk_released, state):
    weights = {"signal_run_id": "srn_1", "as_of_time": "2026-12-15 00:00:00+00:00", "weights": []}
    client = Recorder(
        {
            ("GET", "/v1/deployments/dep_p"): _row(),
            ("GET", "/v1/deployments/dep_p/weights"): weights,
        }
    )
    env = _run("keel_live_monitor", {"deployment_id": "dep_p", "view": "weights"}, client, state)
    if state is ON:
        assert env["weights_note"] == (
            "The target is all cash as of the 15 Dec 2026 at 00:00 UTC close: the newest signal holds no position."
        )
    else:
        assert "weights_note" not in env


def test_on_a_pending_performance_block_says_its_reason(paper_sdk_released):
    pending = {
        "return_quality": "unavailable",
        "reason_codes": ["reporting_membership_unavailable"],
    }
    routes = _routes(_row())
    routes[("GET", "/v1/deployments/dep_p/stats")] = pending
    env = _run("keel_live_monitor", {"deployment_id": "dep_p"}, Recorder(routes), ON)
    assert env["book_notes"][-1] == (
        "`stats` and `curve` hold no return yet (reporting_membership_unavailable): Keel has not yet recorded this "
        "book's account as reporting for it. They are not zero; they are not measured yet."
    )
