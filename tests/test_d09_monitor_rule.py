"""D-09: the monitor serves the paper P&L rule (``_paper_pnl``) on every paper row and on a paper book's overview.

Driven through the real ``keel_live_monitor`` handler over a recording client (level 1 on):

* the all-books paper rows carry ``book_return.measured``: false for a book whose only value is its start's own,
  true for a book marked since; the answer says what the flag means;
* a young book's overview serves ``pnl`` (not measured) and says so in its notes in place of a start-only return;
  a book marked since its start serves its P&L including open positions, copied from the equity read's last point.

SEED (2026-12-16, reversed by reversing the edit): ``out["book_return"] = {**row["book_return"], "measured": ...}``
removed from ``live_monitor._paper_row`` -> the rows arm reds; ``out["pnl"] = pnl`` removed from ``_book_blocks`` ->
both overview arms red. The marked row and the older-service control stay green on their own assertions.
"""

from __future__ import annotations

from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._paper_pnl import NOT_MEASURED_TEXT


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset({"books_events", "books_return"}))
START = "2026-12-15 22:16:21.040405+00:00"


class Recorder:
    def __init__(self, routes: dict) -> None:
        self.routes = routes
        self.calls: list[tuple[str, dict]] = []

    def get(self, path, *, headers=None, **params):
        self.calls.append((path, dict(params)))
        if path not in self.routes:
            raise AssertionError(f"unexpected GET {path}")
        answer = self.routes[path]
        return answer(params) if callable(answer) else answer


def _monitor(args: dict, client) -> dict:
    ctx = ToolContext(api_client=client, app_url="https://app.usekeel.io")
    with _toolsets.level1_context(ON):
        return OUTCOMES["keel_live_monitor"].handler(args, ctx).to_envelope()


def _row(dep: str, pnl: float, as_of: str) -> dict:
    return {
        "deployment_id": dep,
        "name": dep,
        "status": "LIVE",
        "deployed_at": START,
        "total_pnl": 0.0,
        "venue": {"code": "PAPER", "capital_class": "practice"},
        "book_return": {
            "starting_capital": 10000.0,
            "account_value": 10000.0 + pnl,
            "pnl_including_open": pnl,
            "return_pct_including_open": pnl / 100,
            "realized_pnl": 0.0,
            "as_of": as_of,
        },
    }


def test_the_paper_rows_carry_the_rules_verdict():
    young = _row("dep_young", 0.0, "2026-12-15T22:16:21.040405+00:00")
    marked = _row("dep_marked", -9.79, "2026-12-15T22:22:54.987217+00:00")
    summaries = {
        "real": {"capital_class": "real", "included": ["book_return"], "deployments": []},
        "practice": {"capital_class": "practice", "included": ["book_return"], "deployments": [young, marked]},
    }
    client = Recorder({"/v1/deployments/portfolio/summary": lambda p: summaries[p["capital_class"]]})
    env = _monitor({}, client)
    rows = {r["deployment_id"]: r for r in env["paper"]["deployments"]}
    assert rows["dep_young"]["book_return"]["measured"] is False
    assert rows["dep_marked"]["book_return"]["measured"] is True
    assert rows["dep_marked"]["book_return"]["pnl_including_open"] == -9.79  # the figure is copied, never moved
    assert "`book_return.measured` false means not yet measured" in env["total_pnl_means"]


def _overview(points: list[dict]) -> dict:
    row = {
        "deployment_id": "dep_p",
        "strategy_id": "str_a",
        "status": "LIVE",
        "deployed_at": START,
        "venue": {"code": "PAPER", "capital_class": "practice"},
    }
    routes = {
        "/v1/deployments/dep_p": row,
        "/v1/deployments/dep_p/stats": {},
        "/v1/deployments/dep_p/equity": {
            "points": points,
            "baseline_value": 10000.0,
            "current_value": points[-1]["equity"],
        },
        "/v1/deployments/dep_p/executions": [],
        "/v1/paper/dep_p/book": {"deployment_id": "dep_p", "status": "LIVE"},
        "/v1/paper/dep_p/comparison": {"points": []},
    }
    return _monitor({"deployment_id": "dep_p"}, Recorder(routes))


def test_a_young_books_overview_is_not_yet_measured():
    env = _overview([{"timestamp": "2026-12-15T22:16:21.040405+00:00", "equity": 10000.0, "pnl": 0.0, "twr_pct": 0.0}])
    assert env["pnl"]["measured"] is False and env["pnl"]["card"].startswith("Not yet measured")
    assert NOT_MEASURED_TEXT in env["book_notes"]
    assert not any(n.startswith("Return including open positions") for n in env["book_notes"])


def test_a_marked_books_overview_serves_its_pnl_including_open_positions():
    env = _overview(
        [
            {"timestamp": "2026-12-15T22:16:21.040405+00:00", "equity": 10000.0, "pnl": 0.0, "twr_pct": 0.0},
            {"timestamp": "2026-12-15T22:16:38.512000+00:00", "equity": 9990.26, "pnl": -9.74, "twr_pct": -0.0974},
        ]
    )
    assert env["pnl"]["measured"] is True and env["pnl"]["pnl_including_open"] == -9.74
    assert env["curve"]["pnl_including_open"] == -9.74
    assert any(n.startswith("Return including open positions") for n in env["book_notes"]), env["book_notes"]
