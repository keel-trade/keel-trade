"""The study line on a backtest answer: the fifth run of one strategy in 30 minutes (Q-8761 part 1, agent-tool audit
F6; research spec 14 §3.7, §4 item 8).

keel-api counts (``routers/backtests._sweep_heads_up``: at least 5 user runs of the strategy by the org in 30
minutes) and serves ``sweep: {runs, minutes, settings_map}`` on the submit answer, else null. The SDK keeps no state
across calls, so it only words what is served: on a run that was accepted (completed, still running when the wait
ended, or not waited for: Q-8999 item 1), while Research is served for the request, one DATA field ``sweep_note`` and
its ``study:`` text line. With Settings maps on the account's plan it says a settings map
runs this as one study, with the map plan call; without, that a Check does, with the Check plan call, and that
Settings maps are not on this account's plan. No plan is named on either (spec 14 SC-6: a backtest answer is not a
limit).

The arms drive the real handler over a small stand-in for keel-api's rule (:class:`_Api`: the same count, the same
window, the same block), so "the fifth run" is a fifth call here, not a hand-set field:

  * the fifth run on a plan without maps, and on a plan with maps: the exact line;
  * controls, each byte-identical to the same call against a keel-api that serves no ``sweep``: four runs; five runs
    of five strategies; five runs with a gap over 30 minutes; and the fifth run with Research not served;
  * a run not waited for (Q-8999 item 1; staging 2026-12-03, six ``wait=false`` runs in two minutes said nothing):
    the same line from the same owner, the version read once from the run because the submit answer carries no
    ``sequence_number``; no read at all on the four earlier submits, none when keel-api serves the number on the
    submit, and no line (the answer otherwise byte-identical) when that read fails; a run still running when the
    wait ended carries it too;
  * the answer shapes that say nothing: a failed run, a block without its boolean, a run with no version;
  * through the real listed server: the ``study:`` line in the text and ``sweep_note`` in ``structuredContent``;
  * the listed word scans over both lines (``FORBIDDEN_TEXT_RE``, ``IMPERATIVE_RE``, ``STEERING_RE``), no plan name
    (``PLAN_NAME_RE``), and ``assert_plan_copy``.

SEEDS (2026-12-03, each applied by edit in ``backtest_run.sweep_note`` and reversed by the same edit, md5 checked):
  * the ``research_served()`` return removed -> ``test_control_research_not_served_…`` red, alone;
  * the Check line ending "Settings maps are included on Trader, Quant and Pro." (Q-8761's first wording) ->
    ``test_the_fifth_run_without_maps_…``, the listed-server arm, ``test_both_lines_pass_the_listed_scans…`` and the
    five block arms (on their exact-line control) red, 8 in all; the map arm and the four controls stay green.
  * Q-8999 item 1 (2026-12-03, by edit, reversed by the same edit): the three lines that attach the line on the
    ``wait=false`` return removed -> ``test_a_run_not_waited_for_carries_the_same_line``,
    ``test_the_listed_server_writes_the_study_line_on_an_unwaited_run`` and
    ``test_an_unwaited_run_reads_the_version_where_it_is_served`` red; every control and the waited arms green. The
    ``research_served()`` return in ``_served_sweep_note`` removed -> ``test_control_research_not_served_makes_no_read``
    red, alone.
In file: ``test_the_scans_can_fail`` puts a plan name and a steering word through the same readers.
Non-vacuity: every control first asserts the stand-in served (or would have served) what the arm is about.
"""

from __future__ import annotations

import asyncio
import json
import os
from unittest.mock import patch

import pytest
from keel.tools.outcomes import OUTCOMES
from keel.tools.outcomes import backtest_run as _bt_run_mod  # noqa: F401  (self-registers)
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._toolsets import research_served_context


SID = "str_momrot0000000000000000000"
#: L1-02 (R8-W.md:176): the offer says what planning spends, as every `more` entry does (Q-9806).
SPENDS = "Planning spends nothing; a run of the plan is what counts toward the studies allowance."
MAP_LINE = (
    "A settings map runs variations like these as one study: "
    f'keel_research_plan(template="map", subjects=["Strategy(\\"{SID}@3\\")"]). {SPENDS}'
)
CHECK_LINE = (
    "A Check tests this strategy against costs and delay as one study: "
    f'keel_research_plan(template="check", subjects=["Strategy(\\"{SID}@3\\")"]). {SPENDS} '
    "Settings maps are not on this account's plan."
)


class _Api:
    """keel-api's submit and reads, with ``_sweep_heads_up``'s rule: the block is served when this submit is at
    least the 5th of the strategy inside the last 30 minutes, else null. ``sweeps=False`` is a keel-api that never
    serves it (the baseline every control is compared with)."""

    RUNS, MINUTES = 5, 30

    def __init__(self, *, settings_map: bool, sweeps: bool = True, status: str = "completed"):
        self.settings_map, self.sweeps, self.status = settings_map, sweeps, status
        self.now = 0.0  # minutes
        self.submits: list[tuple[str, float]] = []
        self.served: list[dict | None] = []
        self.sequence: int | None = 3
        self.submit_sequence: int | None = None  # keel-api's submit answer carries none today
        self.reads = 0  # run reads (GET /v1/backtests/{id})
        self.read_fails = False

    def post(self, path, *, json=None, headers=None, **params):
        assert path == "/v1/backtests", path
        sid = json["strategy_id"]
        self.submits.append((sid, self.now))
        recent = sum(1 for s, at in self.submits if s == sid and self.now - at <= self.MINUTES)
        block = (
            {"runs": recent, "minutes": self.MINUTES, "settings_map": self.settings_map}
            if recent >= self.RUNS
            else None
        )
        self.served.append(block)
        out = {"id": "bt_sw", "status": "queued", "strategy_id": sid}
        if self.submit_sequence is not None:
            out["sequence_number"] = self.submit_sequence
        if self.sweeps:
            out["sweep"] = block
        return out

    def get(self, path, *, headers=None, **params):
        if path == "/v1/backtests/bt_sw":
            self.reads += 1
            if self.read_fails:
                from keel.errors import KeelError

                raise KeelError("unavailable", error_code="server_error")
            return {
                "id": "bt_sw",
                "status": self.status,
                "strategy_id": self.submits[-1][0],
                "sequence_number": self.sequence,
                "metrics": {"sharpe_ratio": 1.2},
            }
        if path == "/v1/backtests/bt_sw/curve":
            return {}
        if path == "/v1/backtests":
            return {"data": [], "pagination": {}}
        raise AssertionError(f"unexpected GET {path}")


@pytest.fixture(autouse=True)
def _fast_poll(monkeypatch):
    monkeypatch.setattr("keel.tools.outcomes.backtest_run._POLL_INTERVAL_S", 0.0)
    monkeypatch.setattr("keel.tools.outcomes.backtest_run._POLL_MAX_S", 0.05)


def _run(api: _Api, sid: str = SID, *, served: bool = True, wait: bool = True) -> dict:
    ctx = ToolContext(is_tty=False, app_url="https://app.usekeel.io")
    with (
        research_served_context(served),
        patch("keel.client.KeelClient.post", api.post),
        patch("keel.client.KeelClient.get", api.get),
    ):
        return (
            OUTCOMES["keel_backtest_run"]
            .handler({"strategy_id": sid, "wait": wait, "skip_readiness": True}, ctx)
            .to_envelope()
        )


def _runs(api: _Api, n: int, **kw) -> list[dict]:
    return [_run(api, **kw) for _ in range(n)]


def _bytes(env: dict) -> str:
    """The envelope as bytes, less the card's election stamp (``view.at``, the instant, and ``view.seq``, a
    per-process counter: `_base.election_key`), the two values that differ between any two calls."""
    view = {k: v for k, v in (env.get("view") or {}).items() if k not in ("at", "seq")}
    return json.dumps({**env, "view": view}, sort_keys=True)


def _same(a: dict, b: dict) -> bool:
    assert {"at", "seq"} <= set(a["view"]) and len(
        _bytes(a)
    ) > 500  # the stamp is all that is set aside
    return _bytes(a) == _bytes(b)


def _baseline(**kw) -> dict:
    """The same call against a keel-api that serves no ``sweep`` at all."""
    return _run(_Api(settings_map=False, sweeps=False), **kw)


def test_the_fifth_run_without_maps_says_a_check_does_and_names_no_plan() -> None:
    api = _Api(settings_map=False)
    envs = _runs(api, 5)
    assert [bool(b) for b in api.served] == [False, False, False, False, True]
    assert all("sweep_note" not in env for env in envs[:4])
    assert envs[4]["sweep_note"] == CHECK_LINE
    assert "sweep" not in envs[4]  # the served block is worded, not passed on


def test_the_fifth_run_with_maps_says_a_settings_map_runs_it() -> None:
    api = _Api(settings_map=True)
    envs = _runs(api, 6)
    assert api.served[4] == {"runs": 5, "minutes": 30, "settings_map": True}
    assert envs[4]["sweep_note"] == MAP_LINE and envs[5]["sweep_note"] == MAP_LINE
    assert all("sweep_note" not in env for env in envs[:4])


def test_control_four_runs_say_nothing() -> None:
    api = _Api(settings_map=False)
    envs = _runs(api, 4)
    assert api.served == [None] * 4 and len(api.submits) == 4
    assert all(_same(env, _baseline()) for env in envs)


def test_control_five_runs_of_five_strategies_say_nothing() -> None:
    api = _Api(settings_map=False)
    for n in range(5):
        sid = f"{SID[:-1]}{n}"
        assert _same(_run(api, sid), _baseline(sid=sid))
    assert api.served == [None] * 5 and len({s for s, _ in api.submits}) == 5


def test_control_a_gap_over_thirty_minutes_says_nothing() -> None:
    api = _Api(settings_map=False)
    envs = _runs(api, 4)
    api.now = 30.5  # the first four are outside the window when the fifth arrives
    envs.append(_run(api))
    assert api.served == [None] * 5
    assert all(_same(env, _baseline()) for env in envs)
    # not vacuous: without the gap the same fifth call is the one that carries the line
    api.now = 31.0
    assert "sweep_note" in _runs(api, 4)[-1]


def test_control_research_not_served_says_nothing() -> None:
    api = _Api(settings_map=False)
    envs = _runs(api, 5, served=False)
    assert api.served[4] == {
        "runs": 5,
        "minutes": 30,
        "settings_map": False,
    }  # keel-api did serve it
    assert _same(envs[4], _baseline(served=False))
    assert "sweep_note" not in envs[4]


def test_a_run_not_waited_for_carries_the_same_line() -> None:
    """Q-8999 item 1. Seed: the attach on the ``wait=false`` return removed -> red."""
    for settings_map, line in ((False, CHECK_LINE), (True, MAP_LINE)):
        api = _Api(settings_map=settings_map)
        envs = _runs(api, 6, wait=False)
        assert [bool(b) for b in api.served] == [False] * 4 + [True, True]
        assert all("sweep_note" not in env for env in envs[:4])
        assert envs[4]["sweep_note"] == line and envs[5]["sweep_note"] == line
        assert envs[4]["status"] == "queued" and "sweep" not in envs[4]
        # the same words a waited run of the same account reads
        assert _runs(_Api(settings_map=settings_map), 5)[4]["sweep_note"] == line


def test_an_unwaited_run_reads_the_version_where_it_is_served() -> None:
    # the submit answer carries no version: one run read, and only on the submits that served a block
    api = _Api(settings_map=False)
    envs = _runs(api, 4, wait=False)
    assert api.reads == 0 and all(_same(env, _baseline(wait=False)) for env in envs)
    assert _run(api, wait=False)["sweep_note"] == CHECK_LINE and api.reads == 1
    # a keel-api that serves the number on the submit: no read, and that number is the one named
    api = _Api(settings_map=False)
    api.submit_sequence, api.sequence = 7, 3
    env = _runs(api, 5, wait=False)[4]
    assert api.reads == 0 and env["sweep_note"] == CHECK_LINE.replace("@3", "@7")
    # control: the read failing leaves the accepted run's answer as it was, less the line
    api = _Api(settings_map=False)
    api.read_fails = True
    env = _runs(api, 5, wait=False)[4]
    assert api.served[4] and api.reads == 1 and _same(env, _baseline(wait=False))
    # a version no study reads (the run read has none either): no line
    api = _Api(settings_map=False)
    api.sequence = None
    assert "sweep_note" not in _runs(api, 5, wait=False)[4] and api.served[4]


def test_control_research_not_served_makes_no_read() -> None:
    api = _Api(settings_map=False)
    envs = _runs(api, 5, served=False, wait=False)
    assert api.served[4] and api.reads == 0
    assert _same(envs[4], _baseline(served=False, wait=False))


def test_a_run_still_running_when_the_wait_ended_carries_the_line() -> None:
    api = _Api(settings_map=True, status="running")
    envs = _runs(api, 5)
    assert envs[4]["status"] == "running" and "still running" in envs[4]["info"]
    assert envs[4]["sweep_note"] == MAP_LINE
    assert all("sweep_note" not in env for env in envs[:4])


def test_a_run_not_finished_or_not_readable_says_nothing() -> None:
    # a failed run
    api = _Api(settings_map=False, status="failed")
    assert "sweep_note" not in _runs(api, 5)[4] and api.served[4]
    # a run with no version: there is no subject a study reads, so no call is written
    api = _Api(settings_map=False)
    api.sequence = None
    assert "sweep_note" not in _runs(api, 5)[4] and api.served[4]


@pytest.mark.parametrize(
    "block", [{}, {"runs": 5, "minutes": 30}, {"settings_map": "yes"}, [], "x"]
)
def test_a_block_without_its_boolean_says_nothing(block) -> None:
    from keel.tools.outcomes.backtest_run import sweep_note

    with research_served_context(True):
        assert sweep_note(block, SID, 3) is None
        assert (
            sweep_note({"settings_map": False}, SID, 3) == CHECK_LINE
        )  # control: the boolean alone words it
        assert sweep_note({"settings_map": True}, "strat_not_a_study_id", 3) is None


def _listed(api: _Api, *, wait: bool = True):
    async def go():
        from keel.mcp.server import create_server

        return await create_server().call_tool(
            "keel_backtest_run", {"strategy_id": SID, "wait": wait}
        )

    saved = os.environ.get("KEEL_SERVER_PROFILE")
    os.environ["KEEL_SERVER_PROFILE"] = "listed"
    try:
        with (
            research_served_context(True),
            patch("keel.client.KeelClient.post", api.post),
            patch("keel.client.KeelClient.get", api.get),
        ):
            return asyncio.run(go())
    finally:
        if saved is None:
            os.environ.pop("KEEL_SERVER_PROFILE", None)
        else:
            os.environ["KEEL_SERVER_PROFILE"] = saved


def _text(result) -> list[str]:
    return "\n".join(getattr(b, "text", "") or "" for b in result.content or []).splitlines()


def test_the_listed_server_writes_the_study_line_and_the_field() -> None:
    api = _Api(settings_map=False)
    results = [_listed(api) for _ in range(5)]
    assert not any(r.is_error for r in results)
    for early in results[:4]:
        assert not [x for x in _text(early) if x.startswith("study:")]
        assert "sweep_note" not in early.structured_content
    fifth = results[4]
    assert _text(fifth).count(f"study: {CHECK_LINE}") == 1
    assert fifth.structured_content["sweep_note"] == CHECK_LINE
    # the listed output schema declares the field (tests/fixtures/listed_surface_head.json pins the schema)
    from keel.tools.outcomes._output_schemas import output_schema_for

    with patch.dict(os.environ, {"KEEL_SERVER_PROFILE": "listed"}):
        declared = output_schema_for("keel_backtest_run")["properties"]
    assert declared["sweep_note"] == {"type": "string"}


def test_the_listed_server_writes_the_study_line_on_an_unwaited_run() -> None:
    api = _Api(settings_map=True)
    results = [_listed(api, wait=False) for _ in range(5)]
    assert not any(r.is_error for r in results)
    for early in results[:4]:
        assert not [x for x in _text(early) if x.startswith("study:")]
        assert "sweep_note" not in early.structured_content
    fifth = results[4]
    assert _text(fifth).count(f"study: {MAP_LINE}") == 1
    assert fifth.structured_content["sweep_note"] == MAP_LINE
    assert [x for x in _text(fifth) if x.startswith("info: Submitted; not waiting")]


def _scan(line: str) -> list[str]:
    from keel.errors import assert_plan_copy

    from ._surface_fixtures import PLAN_NAME_RE
    from .test_policy_scan import FORBIDDEN_TEXT_RE, IMPERATIVE_RE, STEERING_RE

    hits = [
        m.group(0)
        for rx in (FORBIDDEN_TEXT_RE, IMPERATIVE_RE, STEERING_RE)
        for m in rx.finditer(line)
    ]
    hits += [f"plan name {m.group(0)}" for m in PLAN_NAME_RE.finditer(line)]
    try:
        assert_plan_copy(line)
    except Exception as err:  # noqa: BLE001 - the guard's own refusal is the finding
        hits.append(f"plan copy: {err}")
    return hits


def test_both_lines_pass_the_listed_scans_and_name_no_plan() -> None:
    api = _Api(settings_map=False)
    check = _runs(api, 5)[4]["sweep_note"]
    api = _Api(settings_map=True)
    mapped = _runs(api, 5)[4]["sweep_note"]
    assert check != mapped and "keel_research_plan(" in check and "keel_research_plan(" in mapped
    assert _scan(check) == [] and _scan(mapped) == []
    assert (
        "included on" not in check and "included on" not in mapped
    )  # not a limit: no served clause


def test_the_scans_can_fail() -> None:
    assert _scan("Settings maps are included on Trader, Quant and Pro.")
    assert _scan("You should plan a settings map.")
    assert _scan("A settings map runs variations like these as one study.") == []  # control
