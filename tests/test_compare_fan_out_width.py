"""One tool call holds at most MAX_PARALLEL_READS keel-api reads at once (Q-10202, Q-9956).

On 2026-12-15 one connector session's `keel_backtest_compare` calls (8 runs each) read every stage 8 wide; with a
few in flight they held every pooled connection of both keel-api pods. keel-api now refuses a Keel OAuth principal
past 6 requests in flight a pod (`services/keel-api/src/principal_concurrency.py`, DEFAULT_LIMIT); one call's reads
plus its audit write and its revocation check must fit under that, so an ordinary call is never refused.

Driven through the real compare handler over the full 8-run set, against the latency fake keel-api of
`test_backtest_latency_budget` with an in-flight counter on every read.

SEED (run): `MAX_PARALLEL_READS = 8` in `_backtest_view.py` → `test_an_8_run_compare_holds_at_most_4_reads` red
(8 in flight) and the pairing pin red; the control (`parallel_map` still overlaps reads) stays green.
"""

from __future__ import annotations

import threading
from unittest.mock import patch

import pytest
from keel.tools.outcomes import OUTCOMES
from keel.tools.outcomes._backtest_view import MAX_PARALLEL_READS
from keel.tools.outcomes._base import ToolContext

from .test_backtest_latency_budget import FakeKeelApi, _detail
from .test_outcomes_backtest_compare import METRICS_A, METRICS_B


#: keel-api's per-principal in-flight cap a pod (src/principal_concurrency.py DEFAULT_LIMIT: pool 10 minus 4).
KEEL_API_PRINCIPAL_CAP = 6
#: Besides its reads, a hosted call has its audit POST and its revocation check (GET /v1/me) on keel-api.
HOSTED_CALL_OVERHEAD = 2


@pytest.fixture
def ctx():
    return ToolContext(is_tty=False, app_url="https://app.usekeel.io")


class _Counting(FakeKeelApi):
    def __init__(self, details):
        super().__init__(details)
        self.in_flight = 0
        self.peak = 0
        self._count = threading.Lock()

    def get(self, path, **kw):
        with self._count:
            self.in_flight += 1
            self.peak = max(self.peak, self.in_flight)
        try:
            return super().get(path, **kw)
        finally:
            with self._count:
                self.in_flight -= 1


def _compare(n_runs: int, ctx) -> _Counting:
    ids = [f"btr_{i:026d}" for i in range(n_runs)]
    details = {
        run_id: _detail(
            run_id,
            "cmt_a" if i % 2 == 0 else "cmt_b",
            METRICS_A if i % 2 == 0 else METRICS_B,
            i + 1,
        )
        for i, run_id in enumerate(ids)
    }
    api = _Counting(details)
    with (
        patch("keel.client.KeelClient.get", side_effect=api.get),
        patch("keel.client.KeelClient.post", side_effect=api.post),
    ):
        env = OUTCOMES["keel_backtest_compare"].handler({"backtest_ids": ids}, ctx).to_envelope()
    # Non-vacuity: the compare drew all n runs and read every run's curve.
    assert env["view"]["kind"] == "comparison"
    assert sorted(c for c in api.calls if c.endswith("/curve")) == sorted(
        f"/v1/backtests/{i}/curve" for i in ids
    )
    return api


def test_an_8_run_compare_holds_at_most_4_reads(ctx):
    api = _compare(8, ctx)
    assert api.peak <= MAX_PARALLEL_READS == 4, f"{api.peak} keel-api reads in flight at once"


def test_control_reads_still_overlap(ctx):
    """The narrower width still runs reads together (the latency bar, Q-1886): 4 runs' curves are one round."""
    api = _compare(4, ctx)
    assert api.peak == 4


def test_one_hosted_call_fits_under_keel_apis_principal_cap():
    assert MAX_PARALLEL_READS + HOSTED_CALL_OVERHEAD <= KEEL_API_PRINCIPAL_CAP
