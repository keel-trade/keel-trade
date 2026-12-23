"""agent-surface-quality S2: a summary, a compare and a run make their reads together, not one after another.

Report M (2026-12-21): `keel_backtest_summarize` 973 ms p50 (8 requests, the `/series` read alone 344 ms in prod
and 105 KB), `keel_backtest_compare` 11 requests for two runs in five rounds, `keel_backtest_run` 3.2 s around a
1.6 s run. Now, with no answer changed (the lane's byte-for-byte proof over recorded staging answers, handoff S2):

* one :class:`ReadPool` a call: its reads and its `parallel_map` reads share it, at most MAX_PARALLEL_READS in flight;
* :class:`PrefetchClient`: a read started early answers exactly the same later request, once; anything else is sent;
* `/v1/measures` (the same list for every account) is kept per keel-api for MEASURES_TTL_S;
* a summary's unasked series read asks `days=turnover` (keel-api cuts each day's row to the turnover the answer
  counts), and its curve, level 1 and config reads start together once the run's row is read;
* a compare starts every run's curve, then its sources, verdict, totals, tried and plan reads, once the rows are read;
* a run reads its version's source (and settings) while it waits, and its readiness beside the wait.

SEEDS (2026-12-21, each reversed by reversing the exact edit; the arm that reds is named):
* `parallel_map` ignores the active pool (`active = None`) -> `test_a_calls_reads_share_one_pool` red.
* `PrefetchClient.get` always sends (`started = None`) -> `test_a_started_read_answers_its_request_once` red.
* `measures_list` never keeps (`url = None`) -> `test_the_measures_list_is_read_once_per_keel_api` red.
* summarize's `days=None if asked == "daily" else "turnover"` -> `days=None` -> the turnover arm red.
* summarize reads its curve where it did (`curve_read = None` and the old sequential read) -> the overlap arm red.
* backtest_run skips `_prefetch_finished_reads` (returns the bare client) -> the wait arm red.
* compare starts no curve early (curves read where they were, after the prefetches) -> the compare arm red.
"""

from __future__ import annotations

import threading
import time
from unittest.mock import patch

import pytest
from keel.errors import KeelError
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes import _backtest_view as view
from keel.tools.outcomes._base import ToolContext

from .test_backtest_latency_budget import FakeKeelApi, _detail
from .test_outcomes_backtest_compare import METRICS_A, METRICS_B


LEVEL1 = _toolsets.Level1State(on=True, capabilities=frozenset(_toolsets.LEVEL1_CAPABILITIES))


@pytest.fixture
def ctx():
    _bootstrap()
    return ToolContext(is_tty=False, app_url="https://app.usekeel.io")


# ── the pool, the prefetching client, the measures list ──────────────────────────────────────────────────────


def test_a_calls_reads_share_one_pool():
    """Three reads started on the call's pool and an 8-wide `parallel_map` inside it: never more than
    MAX_PARALLEL_READS in flight together, results in order, the first failure in order raised."""
    lock, state = threading.Lock(), {"now": 0, "peak": 0}

    def read(item):
        with lock:
            state["now"] += 1
            state["peak"] = max(state["peak"], state["now"])
        time.sleep(0.02)
        with lock:
            state["now"] -= 1
        if item == "bad":
            raise KeelError("bad read")
        return item

    with view.ReadPool() as pool:
        started = [pool.start(read, f"s{i}") for i in range(3)]
        assert view.parallel_map(read, list(range(8))) == list(range(8))
        assert [pool.take(f) for f in started] == ["s0", "s1", "s2"]
        with pytest.raises(KeelError, match="bad read"):
            view.parallel_map(read, ["a", "bad", "c"])
    # Non-vacuity: the reads did overlap; the bound held.
    assert 2 <= state["peak"] <= view.MAX_PARALLEL_READS


class _Client:
    def __init__(self, url: str | None = "https://api.example"):
        self.calls: list[tuple] = []
        if url is not None:
            self._config = type("Config", (), {"api_url": url})()

    def get(self, path, **params):
        self.calls.append(("GET", path, params))
        if path == "/v1/fail":
            raise KeelError("refused")
        return {"path": path, "params": params, "measures": [{"id": "sharpe.a", "definition": "A"}]}

    def post(self, path, json=None, **params):
        self.calls.append(("POST", path, json))
        return {"posted": json}


def test_a_started_read_answers_its_request_once():
    client = _Client()
    with view.ReadPool() as pool:
        memo = view.PrefetchClient(client, pool)
        memo.prefetch_get("/v1/x", a=1)
        memo.prefetch_get("/v1/fail")
        memo.prefetch_post("/v1/find", {"q": 1})
        time.sleep(0.05)
        assert memo.get("/v1/x", a=1) == {
            "path": "/v1/x",
            "params": {"a": 1},
            "measures": [{"id": "sharpe.a", "definition": "A"}],
        }
        assert memo.post("/v1/find", json={"q": 1}) == {"posted": {"q": 1}}
        with pytest.raises(KeelError, match="refused"):
            memo.get("/v1/fail")
        started = len(client.calls)
        # Asked again, or asked otherwise: sent, as before.
        memo.get("/v1/x", a=1)
        memo.get("/v1/x", a=2)
    assert started == 3
    assert client.calls[3:] == [("GET", "/v1/x", {"a": 1}), ("GET", "/v1/x", {"a": 2})]


def test_the_measures_list_is_read_once_per_keel_api(monkeypatch):
    monkeypatch.setattr(view, "_MEASURES_CACHE", {})
    kept = _Client("https://api.one")
    first = view.measures_list(kept)
    first["measures"].append("changed by a caller")
    second = view.measures_list(kept)
    assert len(kept.calls) == 1
    assert second["measures"] == [{"id": "sharpe.a", "definition": "A"}]
    # Another keel-api, and a client that names none, each read for themselves (non-vacuity of the key).
    other = _Client("https://api.two")
    view.measures_list(other)
    bare = _Client(url=None)
    view.measures_list(bare)
    view.measures_list(bare)
    assert len(other.calls) == 1 and len(bare.calls) == 2
    # Past its time, the list is read again.
    monkeypatch.setattr(view, "MEASURES_TTL_S", 0.0)
    view.measures_list(kept)
    assert len(kept.calls) == 2


# ── keel_backtest_summarize ─────────────────────────────────────────────────────────────────────────────────


class _SummaryApi(FakeKeelApi):
    """The latency fake, plus the level 1 run reads, with an optional meeting point for two reads."""

    def __init__(self, details, meet: tuple[str, str] | None = None):
        super().__init__(details)
        self.meet = meet
        self.barrier = threading.Barrier(2, timeout=5) if meet else None
        self.series_params: list[dict] = []

    def post(self, path, json=None, **_kw):
        self._record(path)
        return {}

    def get(self, path, **kw):
        if self.meet and any(path.endswith(end) for end in self.meet):
            self.barrier.wait()
        if path.endswith("/series"):
            self._record(path)
            self.series_params.append(dict(kw))
            return {
                "count": 2,
                "days": [{"turnover": 0.1}, {"turnover": 0.0}],
                "volatility": {"value": 0.3},
            }
        if path.endswith(("/record", "/totals")):
            self._record(path)
            return {}
        return super().get(path, **kw)


def _summarize(api, ctx, **args):
    with (
        patch("keel.client.KeelClient.get", side_effect=api.get),
        patch("keel.client.KeelClient.post", side_effect=api.post),
        _toolsets.level1_context(LEVEL1),
    ):
        return (
            OUTCOMES["keel_backtest_summarize"]
            .handler({"backtest_id": "btr_a", **args}, ctx)
            .to_envelope()
        )


def test_an_unasked_series_is_read_for_its_turnover_and_an_asked_one_whole(ctx):
    api = _SummaryApi({"btr_a": _detail("btr_a", "cmt_a", METRICS_A, 1)})
    _summarize(api, ctx)
    _summarize(api, ctx, series="daily")
    assert [p.get("days") for p in api.series_params] == ["turnover", None]


def test_a_summary_reads_its_curve_beside_its_series(ctx):
    """The curve and the series meet: met only when both are in flight at once."""
    api = _SummaryApi(
        {"btr_a": _detail("btr_a", "cmt_a", METRICS_A, 1)}, meet=("/curve", "/series")
    )
    env = _summarize(api, ctx)
    assert env["status"] == "completed" and "/v1/backtests/btr_a/series" in api.calls


# ── keel_backtest_run ───────────────────────────────────────────────────────────────────────────────────────


class _RunApi(FakeKeelApi):
    def __init__(self, details):
        super().__init__(details)
        self.order: list[str] = []
        self.polls = 0

    def post(self, path, json=None, **_kw):
        if path == "/v1/backtests":
            self.submitted_at = time.monotonic()
            with self._lock:
                self.order.append("submit")
            return {
                "id": "btr_run",
                "status": "queued",
                "strategy_id": "str_1",
                "commit_id": "cmt_a",
                "sequence_number": 2,
            }
        return {}

    def get(self, path, **kw):
        if path == "/v1/backtests/btr_run":
            with self._lock:
                self.polls += 1
                done = self.polls >= 3
                self.order.append("completed" if done else "running")
            self._record(path)
            return self.details["btr_run"] if done else {"id": "btr_run", "status": "RUNNING"}
        if path.endswith("/source"):
            with self._lock:
                self.order.append("source")
        return super().get(path, **kw)


def test_a_run_reads_its_versions_source_while_it_waits(ctx):
    api = _RunApi({"btr_run": _detail("btr_run", "cmt_a", METRICS_A, 2)})
    with (
        patch("keel.client.KeelClient.get", side_effect=api.get),
        patch("keel.client.KeelClient.post", side_effect=api.post),
        patch("keel.tools.outcomes.backtest_run._POLL_FAST_INTERVAL_S", 0.05),
    ):
        env = (
            OUTCOMES["keel_backtest_run"]
            .handler({"strategy_id": "str_1", "end_date": "2025-09-01"}, ctx)
            .to_envelope()
        )
    # Non-vacuity: the run was polled to completion and its config line drawn from the source.
    assert env["status"] == "completed" and api.polls >= 3
    assert env.get("strategy_config")
    assert api.order.count("source") == 1
    assert api.order.index("source") < api.order.index("completed")


# ── keel_backtest_compare ───────────────────────────────────────────────────────────────────────────────────


class _CompareApi(FakeKeelApi):
    def __init__(self, details):
        super().__init__(details)
        self.barrier = threading.Barrier(2, timeout=5)
        self.met = False

    def post(self, path, json=None, **_kw):
        self._record(path)
        return {}

    @staticmethod
    def _first(path: str) -> bool:
        return path.rsplit("/", 2)[1] == FIRST

    def get(self, path, **kw):
        if path.endswith("/totals"):
            self._record(path)
            if self._first(path):
                self.barrier.wait()
                self.met = True
            return {}
        if path.endswith("/curve") and self._first(path):
            self.barrier.wait()
        return super().get(path, **kw)


FIRST = f"btr_{0:026d}"


def test_a_compare_reads_its_totals_beside_its_curves(ctx):
    """Run 1's curve and run 1's totals meet: met only when both are in flight at once."""
    ids = [f"btr_{i:026d}" for i in range(2)]
    details = {
        run_id: _detail(
            run_id, "cmt_a" if i == 0 else "cmt_b", METRICS_A if i == 0 else METRICS_B, i + 1
        )
        for i, run_id in enumerate(ids)
    }
    api = _CompareApi(details)
    with (
        patch("keel.client.KeelClient.get", side_effect=api.get),
        patch("keel.client.KeelClient.post", side_effect=api.post),
        _toolsets.level1_context(LEVEL1),
    ):
        env = OUTCOMES["keel_backtest_compare"].handler({"backtest_ids": ids}, ctx).to_envelope()
    assert env["view"]["kind"] == "comparison" and api.met


# ── keel_screener_run ───────────────────────────────────────────────────────────────────────────────────────


class _Queued:
    """A screen that stays queued: every status read answers QUEUED (the run is then reported in flight)."""

    def __init__(self):
        self.reads = 0

    def post(self, path, json=None, headers=None, **params):
        return {"run_id": "res_" + "a" * 26, "status": "QUEUED"}

    def get(self, path, **params):
        self.reads += 1
        return {"run_id": "res_" + "a" * 26, "status": "QUEUED"}


def test_a_screen_is_first_read_after_half_a_second(monkeypatch):
    """The wait reads every half second for its first seconds, then every 2 s (it slept 2 s before every read)."""
    slept: list[float] = []
    clock = {"now": 1000.0}

    def sleep(seconds):
        slept.append(seconds)
        clock["now"] += seconds

    monkeypatch.setattr("keel.tools.outcomes.screener_run.time.sleep", sleep)
    monkeypatch.setattr("keel.tools.outcomes.screener_run.time.monotonic", lambda: clock["now"])
    monkeypatch.setattr("keel.tools.outcomes.screener_run._poll_budget_s", lambda ctx: 14)
    client = _Queued()
    OUTCOMES["keel_screener_run"].handler(
        {"strategy_id": "str_" + "a" * 26}, ToolContext(api_client=client)
    )
    # Non-vacuity: the wait ran its whole budget, reading after each sleep.
    assert client.reads == len(slept) and sum(slept) >= 14
    assert slept[0] == 0.5
    assert set(slept[:20]) == {0.5} and set(slept[20:]) == {2.0}
