"""A variation run is never a strategy card's evidence (open list L1-17, the SDK twin of keel-api's Q-9912).

`keel_backtest_run(..., set={...})` records the BASE version's commit on its run row, with the varied text's
`source_hash`, so by version and window `choose_evidence` read it as the version's own newest full-window run and the
strategy card quoted settings the version does not hold (FR2-P2 29b). keel-api's headline rule now leaves out every
run with a `strategy.run_variations` row; the listing marks none, so the SDK asks: a run whose commit and hash are the
version's own (known from the reads already made) needs no read; any other is asked once with
`GET /v1/backtests/{id}?include=variation`.

Driven through the REAL `keel_strategy_get` handler with a faked keel-api.

Seeds (each applied by an exact edit, then reversed):
* `asked[id(row)] = is_variation(row) is True` → `= False`: the variation arms red; every control stays green.
* `known_hashes` returns `{}`: the no-read arm reds (a plain HEAD run is read about); the picks stay right.
"""

from __future__ import annotations

import json
import pathlib
from unittest.mock import MagicMock

from keel.tools.outcomes._strategy_view import VARIATION_CHECKS, choose_evidence


#: A recorded strategy read (its graph draws the view the evidence rides), as `test_strategy_version_view` uses.
RECORDED = json.loads(
    (
        pathlib.Path(__file__).resolve().parent
        / "fixtures"
        / "channels"
        / "strategy_get.envelope.json"
    ).read_text()
)
SID = RECORDED["metadata"]["id"]
HEAD = RECORDED["metadata"]["current_sequence"]
HEAD_SOURCE = RECORDED["view"]["source"]["text"]
COMMIT = "cmt_head"
HASH = "a" * 64
VARIED = "b" * 64
FULL = ("2024-07-27", "2026-09-23")
HALF = ("2025-08-25", "2026-09-23")


def _run(run_id, window, completed, sharpe, *, source_hash=HASH, commit=COMMIT, seq=HEAD):
    return {
        "id": run_id,
        "status": "completed",
        "sequence_number": seq,
        "commit_id": commit,
        "source_hash": source_hash,
        "start_date": window[0],
        "end_date": window[1],
        "completed_at": completed,
        "metrics": {
            "sharpe_ratio": sharpe,
            "total_return_pct": 10.0,
            "max_drawdown": 5.0,
            "total_trades": 9,
        },
    }


PLAIN = _run("btr_plain", FULL, "2026-09-23T09:00:00Z", 1.1)
VARIATION = _run("btr_varied", FULL, "2026-09-23T12:00:00Z", 2.9, source_hash=VARIED)
HALF_PLAIN = _run("btr_half", HALF, "2026-09-23T13:00:00Z", 0.4)


def _get(runs: list, variations: set[str], *, level1: bool = True) -> tuple[dict, list]:
    from keel.tools.outcomes import _bootstrap, get
    from keel.tools.outcomes._base import ToolContext

    _bootstrap()
    reads: list = []
    client = MagicMock()

    def fake_get(path, **kw):
        reads.append((path, kw))
        if path == f"/v1/strategies/{SID}":
            return {**RECORDED["metadata"], "head_commit_id": COMMIT, "head_source_hash": HASH}
        if path.endswith("/versions/HEAD/source"):
            return {
                "source": HEAD_SOURCE,
                "sequence_number": HEAD,
                "commit_id": COMMIT,
                "source_hash": HASH,
            }
        if path == "/v1/backtests":
            return {"data": runs, "pagination": {}}
        if path.startswith("/v1/backtests/"):
            run_id = path.rsplit("/", 1)[1]
            row = next(r for r in runs if r["id"] == run_id)
            if not level1 or kw.get("include") != "variation":
                return dict(row)
            return {**row, "variation": {"ref": "var_1"} if run_id in variations else None}
        return {}

    client.get.side_effect = fake_get
    ctx = ToolContext(api_client=client, app_url="https://app.usekeel.io", is_tty=False)
    env = (
        get("keel_strategy_get")
        .handler({"strategy_id": SID, "skip_readiness": True}, ctx)
        .to_envelope()
    )
    return env, reads


#: The evidence carries no run id; each fixture run has its own Sharpe.
_BY_SHARPE = {1.1: "btr_plain", 2.9: "btr_varied", 0.4: "btr_half"}


def _evidence_run(env: dict):
    evidence = (env.get("view") or {}).get("evidence") or {}
    return _BY_SHARPE.get(evidence.get("sharpe"))


def test_a_newer_variation_run_is_not_the_evidence():
    env, _ = _get([VARIATION, PLAIN], {"btr_varied"})
    assert _evidence_run(env) == "btr_plain"


def test_CONTROL_the_same_run_read_as_plain_is_the_evidence():
    """The check reacts to the served variation, not to the hash: served null, the newer run is taken."""
    env, _ = _get([VARIATION, PLAIN], set())
    assert _evidence_run(env) == "btr_varied"


def test_a_plain_head_run_needs_no_variation_read():
    env, reads = _get([PLAIN, HALF_PLAIN], set())
    assert _evidence_run(env) == "btr_plain"
    assert not [
        p for p, kw in reads if p.startswith("/v1/backtests/") and kw.get("include") == "variation"
    ]


def test_a_version_whose_full_runs_are_all_variations_falls_to_its_plain_sub_window_run():
    env, _ = _get([VARIATION, HALF_PLAIN], {"btr_varied"})
    assert _evidence_run(env) == "btr_half"
    assert env["view"]["evidence"].get("sub_window") is True


def test_with_level1_off_the_run_is_taken_as_before():
    """No `variation` key served (level 1 off): the check cannot tell, and the choice is today's."""
    env, _ = _get([VARIATION, PLAIN], {"btr_varied"}, level1=False)
    assert _evidence_run(env) == "btr_varied"


def test_more_variations_than_the_checks_leave_the_choice_to_the_metadata():
    rows = [
        _run(f"btr_v{i}", FULL, f"2026-09-23T{10 + i:02d}:00:00Z", 2.0, source_hash=VARIED)
        for i in range(VARIATION_CHECKS + 1)
    ]
    evidence, decided = choose_evidence(rows, version=HEAD, is_variation=lambda row: True)
    assert (evidence, decided) == (None, False)


def test_CONTROL_without_a_check_the_rule_is_unchanged():
    evidence, decided = choose_evidence([VARIATION, PLAIN], version=HEAD)
    assert decided and evidence["sharpe"] == 2.9
