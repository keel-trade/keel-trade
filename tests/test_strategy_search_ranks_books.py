"""Q-10636 (L4-11q, L4-11p; BASELINE-SUMMARY friction "ten reads to rank ten books"): ranking 10 or 20 paper books
by their backtests took one read per book (Opus 10 strategy gets, about 262 KB; Sonnet 10 readiness calls), because
no list answer carried a strategy's newest backtest or said which strategies run on paper.

`keel_strategy_search` rows now carry `latest_run` (keel-api's list already computes each strategy's headline run:
no extra read) and `paper_books` (ONE read of the org's running paper books), so one search ranks them.

SEED (2026-12-17, reversed by reversing the edit): `latest_run_of` returns None -> the ranking arm reds; the
no-run and no-book controls stay green.
"""

from __future__ import annotations

from unittest.mock import MagicMock


def _row(sid: str, sharpe: float | None, ret: float = 5.0, dd: float = 7.0) -> dict:
    row = {"strategy_id": sid, "name": sid, "updated_at": "2026-12-17T02:41:20Z", "current_sequence": 1}
    if sharpe is not None:
        row.update(
            latest_backtest_id=f"btr_{sid}",
            latest_backtest_sequence=1,
            latest_backtest_start_date="2025-12-01T00:00:00Z",
            latest_backtest_end_date="2026-12-15T00:00:00Z",
            latest_backtest_metrics={"sharpe_ratio": sharpe, "total_return": ret, "max_drawdown": dd},
        )
    return row


def _search(rows: list[dict], books: list[dict]) -> tuple[dict, list]:
    from keel.tools.outcomes import _bootstrap, get
    from keel.tools.outcomes._base import ToolContext

    _bootstrap()
    client = MagicMock()
    asked: list = []

    def fake_get(path, **kw):
        asked.append((path, kw))
        if path == "/v1/strategies":
            return {"data": rows, "pagination": {}}
        if path == "/v1/deployments":
            return {"data": books, "pagination": {}}
        return {}

    client.get.side_effect = fake_get
    ctx = ToolContext(api_client=client, app_url="https://app.usekeel.io", is_tty=False)
    return get("keel_strategy_search").handler({"limit": 20}, ctx).to_envelope(), asked


def _book(dep: str, sid: str) -> dict:
    return {"deployment_id": dep, "strategy_id": sid, "status": "LIVE", "deployed_version_string": "v1",
            "deployed_at": "2026-12-17T02:36:00Z"}  # fmt: skip


def test_one_search_ranks_the_running_books_by_their_backtests():
    rows = [_row(f"str_{i}", sharpe=s) for i, s in enumerate([0.8, -0.4, 1.2])]
    env, asked = _search(rows, [_book(f"dep_{i}", f"str_{i}") for i in range(3)])
    # Two reads in all: the list and the paper books, whatever the number of strategies.
    assert [p for p, _ in asked] == ["/v1/strategies", "/v1/deployments"]
    by_sharpe = sorted(env["results"], key=lambda r: r["latest_run"]["sharpe"])
    assert [r["strategy_id"] for r in by_sharpe] == ["str_1", "str_0", "str_2"]
    weakest = by_sharpe[0]
    assert weakest["latest_run"] == {
        "run_id": "btr_str_1", "version": 1, "start": "2025-12-01", "end": "2026-12-15",
        "sharpe": -0.4, "total_return_pct": 5.0, "max_drawdown_pct": -7.0,
    }  # fmt: skip
    assert weakest["paper_books"] == [
        {"book": "dep_1", "version": "v1", "state": "running", "since": "2026-12-17T02:36:00Z"}
    ]


def test_a_strategy_with_no_run_or_no_book_carries_neither():
    """Control: no run, no `latest_run`; a book of a strategy not on this page is not listed."""
    env, _ = _search([_row("str_a", sharpe=None)], [_book("dep_x", "str_elsewhere")])
    assert env["results"][0].keys() >= {"strategy_id", "name"}
    assert "latest_run" not in env["results"][0] and "paper_books" not in env["results"][0]


def test_an_empty_list_makes_no_paper_read():
    env, asked = _search([], [])
    assert env["results"] == [] and [p for p, _ in asked] == ["/v1/strategies"]

