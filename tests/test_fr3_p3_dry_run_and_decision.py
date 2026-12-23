"""Fix round 3, lane P3: a clean dry run says what its save and backtest do (Q-9757, stand-in analysis F5), and a
compare of one strategy's runs says where a decision about it is kept (Q-9758, FR3 item 4). Both level 1 only, as
facts (QD-103): they describe the next calls, they never ask for them."""

from __future__ import annotations

from keel.tools.outcomes import _bootstrap, _toolsets
from keel.tools.outcomes._channels import level1_lines
from keel.tools.outcomes.backtest_compare import attach_decision_home
from keel.tools.outcomes.strategy_compose import (
    DRY_RUN_NOTE_NEW_MCP,
    DRY_RUN_NOTE_NEXT_MCP,
    dry_run_note,
)


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset())
OFF = _toolsets.LEVEL1_OFF
RECORDS = _toolsets.Level1State(on=True, capabilities=frozenset({"records"}))
RECORDS_FIND = _toolsets.Level1State(on=True, capabilities=frozenset({"records", "find"}))
CLEAN = {
    "validation": {"ok": True, "errors": [], "warnings": []},
    "compiled": True,
    "dry_run": True,
}


def _note(body, strategy_id, state) -> dict:
    with _toolsets.level1_context(state):
        return dry_run_note(body, strategy_id)


def test_a_clean_dry_run_says_what_its_save_does():
    got = _note(CLEAN, None, ON)
    assert got == {"dry_run_note": DRY_RUN_NOTE_NEW_MCP}
    # FR4-S (BATCH-11): the save's words only; the cost clause read as the person's allowance to spend
    assert got["dry_run_note"] == (
        "Compiled; nothing saved. The same call with dry_run=false saves it as version 1 of a new strategy."
    )
    assert (
        "backtest" not in got["dry_run_note"] and "keel_account_status" not in got["dry_run_note"]
    )
    # the text block's line (claude.ai's only channel)
    assert level1_lines({**CLEAN, **got, "view": {}}, "strategy") == [
        f"dry run: {DRY_RUN_NOTE_NEW_MCP}"
    ]


def test_a_dry_run_of_a_next_version_names_the_strategy():
    got = _note(CLEAN, "str_abc", ON)["dry_run_note"]
    assert got == DRY_RUN_NOTE_NEXT_MCP.format(strategy_id="str_abc")
    assert "the next version of str_abc, and its earlier versions stay in its history" in got


def test_the_cli_names_its_own_command():
    from keel import surface

    before = surface._SURFACE
    surface.set_surface("cli")
    try:
        got = _note(CLEAN, None, ON)["dry_run_note"]
    finally:
        surface._SURFACE = before
    assert got == (
        "Compiled; nothing saved. The same command without --dry-run saves it as version 1 of a new strategy."
    )
    assert (
        "dry_run=false" not in got and "keel_account_status" not in got and "keel status" not in got
    )


def test_off_a_failed_check_or_a_refused_compile_says_nothing():
    """Controls: level 1 off is today's answer; a validation error or a compile refusal has nothing to save."""
    assert _note(CLEAN, None, OFF) == {}
    failed = {**CLEAN, "validation": {"ok": False, "errors": [{"code": "X"}], "warnings": []}}
    assert _note(failed, None, ON) == {}
    assert _note({**CLEAN, "compiled": False}, None, ON) == {}
    errors_but_ok = {**CLEAN, "validation": {"ok": True, "errors": [{"code": "X"}]}}
    assert _note(errors_but_ok, None, ON) == {}


#: The compared runs a conclusion rests on (agent-surface-quality lane K2: the line carries the record call).
RUNS = ["btr_a", "btr_b"]


def _decision(strategy_id, state, run_ids=RUNS) -> dict:
    extra: dict = {}
    with _toolsets.level1_context(state):
        attach_decision_home(extra, strategy_id, run_ids)
    return extra


def test_a_compare_of_one_strategy_says_where_a_decision_is_kept():
    """Q-9758's opening, word for word; agent-surface-quality (lane K2, spec 01 §4 K) put the call that keeps it in
    place of "`keel_record` of kind decision, about str_abc, with its choice"."""
    got = _decision("str_abc", RECORDS_FIND)["decision_home"]
    assert got == (
        "A decision about str_abc (keep, change, set aside, retire) is kept in Keel as a record: "
        'keel_record(kind="decision", about="str_abc", choice=<keep, change, set_aside or retire>, '
        'rests_on=["btr_a", "btr_b"]). `keel_find` returns it in a later session.'
    )
    assert level1_lines({"decision_home": got, "view": {}}, "comparison") == [f"decision: {got}"]
    # keel_find not listed for this caller: the line names only what the caller can call
    only = _decision("str_abc", RECORDS)["decision_home"]
    assert "keel_find" not in only and only.endswith('rests_on=["btr_a", "btr_b"]).')


def test_runs_of_several_strategies_are_told_where_a_finding_is_kept():
    """Until agent-surface-quality the line was said for runs of ONE strategy only (report I §2.3: in 20 of 47
    compares); runs of several have no one strategy to decide on, and a finding about the baseline run to keep."""
    got = _decision(None, RECORDS_FIND)["decision_home"]
    assert got == (
        'What this comparison showed is kept in Keel as a record: keel_record(kind="finding", about="btr_a", '
        'fact=<what it showed, one sentence>, rests_on=["btr_a", "btr_b"]). `keel_find` returns it in a later '
        "session."
    )


def test_no_record_tool_no_runs_or_off_says_nothing():
    """Controls: a caller without ``keel_record`` (level 1 on, ``records`` not listed), no compared runs to rest
    on, and level 1 off."""
    assert _decision("str_abc", ON) == {}
    assert _decision(None, ON) == {}
    assert _decision("str_abc", RECORDS_FIND, run_ids=[]) == {}
    assert _decision("str_abc", OFF) == {}


# ── The whole dry-run path: the handler serves the line (the wiring, not only the helper) ────────────────────────

from typing import Any  # noqa: E402

import pytest  # noqa: E402

from keel.tools.outcomes import OUTCOMES, ToolContext  # noqa: E402


SOURCE = 'Universe(mode="manual", symbols=["BTC"])\n\nPipeline([ROC(period=8)], name="s")\n'


class _Client:
    def get(self, path: str, **params: Any) -> Any:
        return {}

    def post(self, path: str, json: dict | None = None, **params: Any) -> Any:
        return {}


@pytest.fixture
def compiles(monkeypatch):
    import keel.tools.outcomes.strategy_compose as mod

    monkeypatch.setattr(
        mod,
        "_try_local_validate",
        lambda src, **_kw: {"ok": True, "warnings": [], "errors": [], "lock": None},
    )
    monkeypatch.setattr(
        "keel.tools.remote.strategy_compile", lambda **kw: {"compiled": True}, raising=False
    )


def _dry_run(state, **args) -> dict:
    with _toolsets.level1_context(state):
        return (
            OUTCOMES["keel_strategy_compose"]
            .handler({"source": SOURCE, "dry_run": True, **args}, ToolContext(api_client=_Client()))
            .to_envelope()
        )


def test_the_dry_run_answer_carries_the_line_on_and_not_off(compiles):
    assert _dry_run(ON)["dry_run_note"] == DRY_RUN_NOTE_NEW_MCP
    assert "dry_run_note" not in _dry_run(OFF)


def _compare(state) -> dict:
    from keel.tools.outcomes import backtest_compare as compare_tool

    from tests.test_r3c_c_answers import SET_IDS, _set_client

    with _toolsets.level1_context(state):
        return compare_tool.BACKTEST_COMPARE.handler(
            {"backtest_ids": SET_IDS[:2]}, ToolContext(api_client=_set_client())
        ).to_envelope()


def test_the_compare_answer_carries_the_line_on_and_not_off():
    """The wiring: two versions of one strategy through the real compare handler."""
    from tests.test_r3c_c_answers import SET_STRATEGY

    env = _compare(RECORDS_FIND)
    assert env["decision_home"].startswith(f"A decision about {SET_STRATEGY} (keep, change")
    assert "decision_home" not in _compare(OFF)
