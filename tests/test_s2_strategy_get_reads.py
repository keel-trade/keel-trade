"""agent-surface-quality S2: `keel_strategy_get` makes its reads together, with no read per listed run.

Report M (2026-12-21): since release-v1.220 the strategy read made six keel-api requests one after another (731 ms
p50, from 241), plus one `GET /v1/backtests/{id}?include=variation` per listed run whose hash was not the version's
(the N+1), plus the account's first 100 paper books to keep this strategy's. Now:

* the reads that wait on no other answer start together (`_backtest_view.ReadPool`), taken in the order they were
  always made, so the answer and the error a caller sees are unchanged;
* the run listing is asked `include=variation`, and keel-api states on every row what the per-run read would
  (`is_variation`), so no per-run read is made; a listing that marks nothing is read about as before;
* the paper books are asked for by the strategy's id.

The byte-for-byte proof over a fixed set of inputs (level 1 on and off, full and listed, HEAD, an older version,
a screen, a missing version, a missing strategy) is the lane's harness (handoff S2); these pin each mechanism.

SEEDS (2026-12-21, each reversed by reversing the exact edit):
* `ReadPool.start` runs the read at once (`f = Future(); f.set_result(fn(...))`) -> the concurrency arm reds (the
  barrier is never met), and so does the missing-strategy arm (the 404 is raised where the read starts, outside
  the handler's catch); the other two stay green.
* `variation_check` ignores `marks` -> the marked-listing arm reds (three per-run reads); the unmarked control
  stays green.
* `paper_books` drops `**narrow` -> the books arm reds.
"""

from __future__ import annotations

import json
import pathlib
import threading

import pytest
from keel.errors import NotFoundError


HERE = pathlib.Path(__file__).resolve().parent
RECORDED = json.loads((HERE / "fixtures" / "channels" / "strategy_get.envelope.json").read_text())
SID = RECORDED["metadata"]["id"]
HEAD = RECORDED["metadata"]["current_sequence"]
HEAD_SOURCE = RECORDED["view"]["source"]["text"]
COMMIT, HASH = "cmt_head", "a" * 64


def _run(run_id: str, digest: str, completed: str, sharpe: float) -> dict:
    return {
        "id": run_id,
        "status": "completed",
        "sequence_number": HEAD,
        "commit_id": COMMIT,
        "source_hash": digest,
        "start_date": "2024-07-27",
        "end_date": "2026-09-23",
        "completed_at": completed,
        "metrics": {
            "sharpe_ratio": sharpe,
            "total_return_pct": 10.0,
            "max_drawdown": 5.0,
            "total_trades": 9,
        },
    }


#: Three runs whose hash is not the version's (each was one read before S2), the newest two variations.
RUNS = [
    _run("btr_set_a", "b" * 64, "2026-09-23T14:00:00Z", 3.0),
    _run("btr_set_b", "c" * 64, "2026-09-23T13:00:00Z", 2.0),
    _run("btr_other", "d" * 64, "2026-09-23T12:00:00Z", 1.5),
]
VARIATIONS = {"btr_set_a", "btr_set_b"}


class _Api:
    """keel-api in memory. `marks` makes the listing answer `include=variation` (a keel-api with S2's param);
    `barrier` makes the first reads wait for each other (met only when they are in flight together)."""

    def __init__(
        self, *, marks: bool, barrier: threading.Barrier | None = None, missing: bool = False
    ):
        self.marks, self.barrier, self.missing = marks, barrier, missing
        self.asked: list[tuple[str, dict]] = []
        self._lock = threading.Lock()

    def _wait(self) -> None:
        if self.barrier is not None:
            self.barrier.wait()

    def get(self, path: str, **kw):
        with self._lock:
            self.asked.append((path, kw))
        if path == f"/v1/strategies/{SID}":
            self._wait()
            if self.missing:
                raise NotFoundError("strategy not found")
            return {**RECORDED["metadata"], "head_commit_id": COMMIT, "head_source_hash": HASH}
        if path.endswith("/versions/HEAD/source"):
            self._wait()
            return {
                "source": HEAD_SOURCE,
                "sequence_number": HEAD,
                "commit_id": COMMIT,
                "source_hash": HASH,
            }
        if path == "/v1/backtests":
            rows = [dict(r) for r in RUNS]
            for row in rows:
                if row["id"] in VARIATIONS:
                    row["variation"] = True
                if self.marks and kw.get("include") == "variation":
                    row["is_variation"] = row["id"] in VARIATIONS
            return {"data": rows, "pagination": {}}
        if path.startswith("/v1/backtests/"):
            run_id = path.rsplit("/", 1)[1]
            row = next(r for r in RUNS if r["id"] == run_id)
            return {**row, "variation": {"ref": "v"} if run_id in VARIATIONS else None}
        if path == "/v1/deployments":
            return {"data": [], "pagination": {}}
        return {}

    def post(self, path: str, json=None, **kw):  # noqa: A002
        with self._lock:
            self.asked.append((path, kw))
        return {}

    def per_run_reads(self) -> list[str]:
        return [p for p, _ in self.asked if p.startswith("/v1/backtests/")]


def _get(api: _Api, **args) -> dict:
    from keel.tools.outcomes import _bootstrap, _toolsets, get
    from keel.tools.outcomes._base import ToolContext

    _bootstrap()
    state = _toolsets.Level1State(on=True, capabilities=frozenset({"variations"}))
    ctx = ToolContext(api_client=api, app_url="https://app.usekeel.io", is_tty=False)
    with _toolsets.level1_context(state):
        return (
            get("keel_strategy_get")
            .handler({"strategy_id": SID, "skip_readiness": True, **args}, ctx)
            .to_envelope()
        )


def _stable(env: dict) -> str:
    """The answer without the view's build instant and sequence (`_base.election_key`), which differ per build."""
    env = json.loads(json.dumps(env, default=str))
    for key in ("at", "seq"):
        (env.get("view") or {}).pop(key, None)
    return json.dumps(env, sort_keys=True)


def _evidence_sharpe(env: dict):
    return ((env.get("view") or {}).get("evidence") or {}).get("sharpe")


def test_the_marked_listing_needs_no_read_per_run_and_answers_the_same():
    marked = _Api(marks=True)
    unmarked = _Api(marks=False)
    env_marked = _get(marked)
    env_unmarked = _get(unmarked)
    # Non-vacuity: the unmarked control reads about each run the version's hash does not cover, and the
    # evidence skips both variations to the third run.
    assert unmarked.per_run_reads() == [
        f"/v1/backtests/{r}" for r in ("btr_set_a", "btr_set_b", "btr_other")
    ]
    assert _evidence_sharpe(env_unmarked) == 1.5
    # The marked listing: no per-run read, the listing asked once with the include, the same answer.
    assert marked.per_run_reads() == []
    listing = [kw for p, kw in marked.asked if p == "/v1/backtests"]
    assert listing == [{"strategy_id": SID, "limit": 50, "include": "variation"}]
    assert _stable(env_marked) == _stable(env_unmarked)
    # The listing's mark never reaches the answer.
    assert "is_variation" not in json.dumps(env_marked)


def test_the_first_reads_are_in_flight_together():
    """The strategy row and the version source wait for each other: met only when both are in flight at once."""
    api = _Api(marks=True, barrier=threading.Barrier(2, timeout=5))
    env = _get(api)
    assert env["metadata"]["id"] == SID and env.get("view")


def test_the_books_are_asked_for_by_the_strategy():
    api = _Api(marks=True)
    _get(api)
    assert [kw for p, kw in api.asked if p == "/v1/deployments"] == [
        {"capital_class": "practice", "limit": 100, "strategy_id": SID}
    ]


def test_a_missing_strategy_still_says_so_first():
    """Every read started together; the strategy's own 404 is still the answer (the library read finds nothing)."""
    api = _Api(marks=True, missing=True)
    with pytest.raises(NotFoundError, match=f"Strategy not found: {SID}"):
        _get(api, version="v99")
