"""The research tools at level 1 (tool spec §3.1 rows for plan, run, get and note; lane D5).

What the lane added to the research tools, each held dark by lane D1's switch:

* plan and run take ``study_roles`` (lane R2's set of configs: subject, baseline, control), sent only when ``/v1/me``
  lists ``study_configs``; the plan answer's ``config_set`` is its echo, and a role it does not hold is refused
  before anything is read as if it had (the run plans first, so nothing runs or is charged on a miss);
* a subject written inline as a variation in lane A3's reference grammar (``str_…@3{step[2].period=7}``) is sent as
  the study call that names it, so a row's ``reference`` is a subject as it is;
* a plan and a study read ask for the set's table (``config_set``) and what was tried (``tried``, lane C3), and the
  text prints each config's reference, role and return, Sharpe, drawdown, turnover and cost, and C3's sentence in
  place of "including N tried by Keel" (Q-9633);
* a data read asks for the cause of a missing part (X12, Q-9645): its words and what to do replace "Read the study
  to see which parts have run.", with the call that can change it;
* a study read says which steps the version ran without;
* ``keel_research_note`` takes ``about``, any reference, kept in the account's records (lane C1).

Off must equal today: with level 1 off nothing new is sent and every answer is today's; a caller whose service does
not list a capability gets that capability's input refused and none of its fields asked.

Seeded (2026-12-14, each reverted by reversing the edit; 32 tests, the rest green under each seed):

* ``asked_fields`` returning every name it is given reds the four arms that read with level 1 off or on elsewhere
  (``test_off_every_call_is_todays``, ``test_on_elsewhere_asks_for_no_new_field``,
  ``test_control_a_study_read_off_keeps_todays_words``, ``test_control_off_the_missing_part_reads_as_today``).
* ``roles_applied`` returning at once reds ``test_a_role_the_plan_did_not_hold_is_refused`` (both arms) and
  ``test_a_run_with_roles_plans_first_and_runs_nothing_on_a_miss``; the matching-roles arms stay green.
* ``apply_cause`` not being called from ``apply_research_refusal`` reds the locked and the retry arms; the running
  arm (answered by ``still_running`` before any refusal) and the off control stay green.
* ``tried_sentence`` returning None reds the plan's and the study read's level 1 arms; the off control (today's
  "tried by Keel" words) stays green.
"""

from __future__ import annotations

import copy
import json

import pytest
from keel.errors import KeelError, translate_http_error
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._research_commands import inline_subject
from keel.tools.outcomes._research_view import config_set_lines, ran_without_line

from tests.test_research_tools import FakeClient, _ctx, _study


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset({"study_configs", "tried", "records"}))
ON_ELSEWHERE = _toolsets.Level1State(on=True, capabilities=frozenset({"overview"}))
OFF = _toolsets.LEVEL1_OFF

V3 = "str_01jabcdefghjkmnpqrstvwxyz0@3"
FAST = f"{V3}{{step[2].period=7}}"
FAST_CALL = f'Setting("{V3}", set={{"step[2].period": 7}})'
HOLD = "keel/btc_hold@1"

_PLAN = {
    "plan_id": "pln_a",
    "words": {"work": "3 runs · under a minute"},
    "run_allowed": True,
    "study": {"title": "Four runs", "kind_label": {"name": "Custom study"}},
    "writes": "a new study",
    "links": {"app": "https://app.usekeel.io/research/new"},
}


def _set_block(roles: dict[str, str], *, figures: bool = False) -> dict:
    rows = []
    for sid, ref in (("v3", V3), ("fast", FAST), ("hold", HOLD)):
        row = {
            "id": sid,
            "study_role": roles.get(sid, "subject"),
            "counts_as_try": roles.get(sid) != "control",
            "reference": ref,
            "row": f"stu_a@1/out:runs.summary/row:{sid}",
        }
        if figures:
            row.update(
                total_return=0.41,
                sharpe=1.21,
                max_drawdown=-0.18,
                turnover=0.31,
                turnover_traded=0.27,
                cost=None if sid == "hold" else 0.012,
            )
        rows.append(row)
    return {
        "key": "config_set",
        "name": "A set of runs",
        "step": "runs",
        "size": 3,
        "bound": 25,
        "within_bound": True,
        "order": "as written",
        "cost_rule": "Fees paid over the run, as a fraction of starting capital.",
        "controls_counted": False,
        "rows": rows,
    }


_TRIED = {
    "rule": "level1",
    "sentence": "4 configs tried: 3 by you or your agent, 1 by a Keel study's own grid.",
}
_FORM = {"template": "compare", "subjects": [f'Strategy("{V3}")', FAST, f'Strategy("{HOLD}")']}


def _plan_answer(roles: dict[str, str] | None = None, **extra):
    def answer(payload):
        sent = payload["json"]
        out = copy.deepcopy(_PLAN)
        if "config_set" in (sent.get("include") or []) or sent.get("study_roles"):
            out["config_set"] = _set_block(
                roles if roles is not None else sent.get("study_roles") or {}
            )
        if "tried" in (sent.get("include") or []):
            out["tried"] = _TRIED
        out.update(extra)
        return out

    return answer


# ── Off equals today ─────────────────────────────────────────────────────────────────────────────────────────────


def test_off_every_call_is_todays() -> None:
    client = FakeClient(
        {
            ("post", "/v1/research/plans"): _plan_answer(),
            ("get", "/v1/research/studies/stu_a"): _study(),
        }
    )
    with _toolsets.level1_context(OFF):
        plan = OUTCOMES["keel_research_plan"].handler(dict(_FORM), _ctx(client))
        OUTCOMES["keel_research_get"].handler({"study_id": "stu_a"}, _ctx(client))
    sent = client.calls[0][2]["json"]
    assert sent == _FORM  # the inline variation goes as typed, no include, no roles
    assert "include" not in client.calls[1][2]
    assert "config_set" not in plan.extra and "A set of runs" not in plan.extra["view"]["markdown"]


@pytest.mark.parametrize("tool", ["keel_research_plan", "keel_research_run"])
@pytest.mark.parametrize("state", [OFF, ON_ELSEWHERE])
def test_roles_are_refused_where_the_service_does_not_list_them(tool: str, state) -> None:
    client = FakeClient({})
    with _toolsets.level1_context(state), pytest.raises(KeelError) as refused:
        OUTCOMES[tool].handler({**_FORM, "study_roles": {"hold": "control"}}, _ctx(client))
    assert refused.value.detail["reason"] == "level1_input_unsupported"
    assert client.calls == []  # nothing sent


def test_on_elsewhere_asks_for_no_new_field() -> None:
    """Level 1 on, service lists neither ``study_configs`` nor ``tried``: no include. The inline variation needs no
    service support, so it is written as its study call."""
    client = FakeClient({("post", "/v1/research/plans"): _plan_answer()})
    with _toolsets.level1_context(ON_ELSEWHERE):
        OUTCOMES["keel_research_plan"].handler(dict(_FORM), _ctx(client))
    sent = client.calls[0][2]["json"]
    assert "include" not in sent and "study_roles" not in sent
    assert sent["subjects"][1] == FAST_CALL


# ── A set of configs with study roles ───────────────────────────────────────────────────────────────────────────


def test_a_plan_with_roles_sends_them_and_prints_the_table() -> None:
    roles = {"v3": "baseline", "hold": "control"}
    client = FakeClient({("post", "/v1/research/plans"): _plan_answer()})
    with _toolsets.level1_context(ON):
        result = OUTCOMES["keel_research_plan"].handler(
            {**_FORM, "study_roles": roles}, _ctx(client)
        )
    sent = client.calls[0][2]["json"]
    assert sent["study_roles"] == roles and sent["include"] == ["config_set", "tried"]
    assert sent["subjects"] == [f'Strategy("{V3}")', FAST_CALL, f'Strategy("{HOLD}")']
    text = result.extra["view"]["markdown"]
    assert (
        "A set of runs: 3 configs, in the order written, within this account's bound of 25" in text
    )
    assert f"- v3 · baseline · {V3}" in text
    assert f"- hold · control, not counted as a try · {HOLD}" in text
    assert f"- fast · subject · {FAST}" in text
    assert "Tried: 4 configs tried" in text
    # a plan's rows carry no figures, so no cost rule
    assert "Cost:" not in text and "Sharpe" not in text


@pytest.mark.parametrize("served", [{"v3": "subject"}, None])
def test_a_role_the_plan_did_not_hold_is_refused(served) -> None:
    """The echo check: a row that disagrees, or no set block at all, is ``unexpected_response``."""
    if served is None:
        client = FakeClient({("post", "/v1/research/plans"): copy.deepcopy(_PLAN)})
    else:
        client = FakeClient({("post", "/v1/research/plans"): _plan_answer(roles=served)})
    with _toolsets.level1_context(ON), pytest.raises(KeelError) as refused:
        OUTCOMES["keel_research_plan"].handler(
            {**_FORM, "study_roles": {"v3": "baseline"}}, _ctx(client)
        )
    assert refused.value.error_code == "unexpected_response"
    assert refused.value.detail["reason"] == "level1_not_applied"
    assert len(client.calls) == 1


def test_a_run_with_roles_plans_first_and_runs_nothing_on_a_miss() -> None:
    client = FakeClient(
        {
            ("post", "/v1/research/plans"): _plan_answer(roles={}),
            ("post", "/v1/research/runs"): _study("running"),
        }
    )
    with _toolsets.level1_context(ON), pytest.raises(KeelError):
        OUTCOMES["keel_research_run"].handler(
            {**_FORM, "study_roles": {"hold": "control"}, "max_runs": 5, "wait": False},
            _ctx(client),
        )
    assert [c[1] for c in client.calls] == ["/v1/research/plans"]  # nothing submitted


def test_a_run_with_roles_that_hold_runs_the_direct_form() -> None:
    roles = {"hold": "control"}
    client = FakeClient(
        {
            ("post", "/v1/research/plans"): _plan_answer(),
            ("post", "/v1/research/runs"): _study("running"),
        }
    )
    with _toolsets.level1_context(ON):
        OUTCOMES["keel_research_run"].handler(
            {**_FORM, "study_roles": roles, "max_runs": 5, "wait": False}, _ctx(client)
        )
    assert [c[1] for c in client.calls] == ["/v1/research/plans", "/v1/research/runs"]
    run = client.calls[1][2]["json"]
    assert run["max_runs"] == 5 and run["plan"]["study_roles"] == roles
    assert run["plan"]["subjects"][1] == FAST_CALL


# ── A study read ─────────────────────────────────────────────────────────────────────────────────────────────────


def _done_study(**extra) -> dict:
    study = _study(**extra)
    study["counts"] = {
        "runs": {"words": "3 runs, 0 reused, none failed"},
        "versions_tried": {
            "count": 4,
            "family_name": "Momentum",
            "keel_words": "including 3 tried by Keel",
        },
    }
    study["steps"] = [
        {"id": "runs", "label": "The backtests", "run_state": {"state": "ran"}},
        {"id": "nearby", "label": "Nearby settings", "run_state": {"state": "locked"}},
    ]
    return study


def test_a_study_read_at_level1_prints_the_set_and_who_tried() -> None:
    def read(params):
        out = _done_study()
        if "config_set" in (params.get("include") or []):
            out["config_set"] = _set_block({"v3": "baseline"}, figures=True)
        if "tried" in (params.get("include") or []):
            out["tried"] = _TRIED
        return out

    client = FakeClient({("get", "/v1/research/studies/stu_a"): read})
    with _toolsets.level1_context(ON):
        result = OUTCOMES["keel_research_get"].handler({"study_id": "stu_a"}, _ctx(client))
    assert client.calls[0][2]["include"] == ["config_set", "tried"]
    text = result.extra["view"]["markdown"]
    assert "tried by Keel" not in text
    assert "Tried: 4 configs tried: 3 by you or your agent" in text
    v3 = next(line for line in text.splitlines() if line.startswith("- v3 "))
    for label in (
        "return",
        "Sharpe",
        "max drawdown",
        "target turnover a day",  # Q-9954's catalog label
        "traded turnover a day",
        "cost",
    ):
        assert f" · {label} " in v3, (label, v3)
    hold = next(line for line in text.splitlines() if line.startswith("- hold "))
    assert "cost not recorded" in hold
    assert "Cost: Fees paid over the run" in text
    assert "This version ran without: Nearby settings" in text


def test_control_a_study_read_off_keeps_todays_words() -> None:
    client = FakeClient({("get", "/v1/research/studies/stu_a"): lambda p: _done_study()})
    with _toolsets.level1_context(OFF):
        result = OUTCOMES["keel_research_get"].handler({"study_id": "stu_a"}, _ctx(client))
    text = result.extra["view"]["markdown"]
    assert "including 3 tried by Keel" in text
    assert "ran without" not in text and "A set of runs" not in text
    assert "include" not in client.calls[0][2]


# ── X12: why a part has no rows (Q-9645) ────────────────────────────────────────────────────────────────────────


def _data_refusal(cause: dict | None):
    body = {
        "detail": {
            "code": "RESEARCH_NOT_RUN_YET",
            "message": "This part of the study has no results yet.",
        }
    }
    if cause is not None:
        body["detail"]["cause"] = cause
    study = _done_study()
    study["views"] = [{"index": 1, "title": "Nearby", "of": "nearby.grid"}]

    def data(params):
        assert ("include" in params) == (cause is not None)
        raise translate_http_error(409, json.dumps(body))

    return FakeClient(
        {
            ("get", "/v1/research/studies/stu_a/versions/"): data,
            ("get", "/v1/research/studies/stu_a"): study,
        }
    )


def test_a_locked_part_says_why_and_offers_no_call() -> None:
    """Q-11068: the served cause is the answer's, in a read of the study (no failed call)."""
    cause = {
        "cause": "locked",
        "step": "nearby",
        "words": "Nearby settings is not included in this account's plan.",
        "next": "A Check runs on this plan.",
        "included": ["check"],
    }
    with _toolsets.level1_context(ON):
        result = OUTCOMES["keel_research_get"].handler(
            {"study_id": "stu_a", "view": 1}, _ctx(_data_refusal(cause))
        )
    words = "Nearby settings is not included in this account's plan. A Check runs on this plan."
    assert result.extra["part"] == {"view": 1, "state": "locked", "words": words}
    assert "next" not in result.extra
    assert result.extra["view"]["markdown"].startswith(f"Nearby: {words}\n")


def test_a_failure_a_retry_can_change_offers_the_retry() -> None:
    cause = {
        "cause": "failed",
        "step": "nearby",
        "side": "keel",
        "retry": True,
        "words": "It didn't finish.",
        "next": None,
    }
    with _toolsets.level1_context(ON):
        result = OUTCOMES["keel_research_get"].handler(
            {"study_id": "stu_a", "view": 1}, _ctx(_data_refusal(cause))
        )
    assert result.extra["part"]["state"] == "failed"
    assert result.extra["next"] == (
        'keel_research_plan(study_id="stu_a", retry=true) plans a retry of what did not finish.'
    )


def test_control_a_part_the_study_does_not_have_keeps_its_refusal() -> None:
    """A served ``unknown`` cause: the argument names no step or part, so it is the refusal it was."""
    cause = {
        "cause": "unknown",
        "step": "nearby",
        "words": "This study has no step named nearby.",
        "next": "Read the study for its steps and what each one writes.",
    }
    with _toolsets.level1_context(ON), pytest.raises(KeelError) as refused:
        OUTCOMES["keel_research_get"].handler(
            {"study_id": "stu_a", "view": 1}, _ctx(_data_refusal(cause))
        )
    env = refused.value.to_envelope()
    assert env["code"] == "RESEARCH_NOT_RUN_YET"
    assert env["what_was_expected"].startswith("This study has no step named nearby.")


def test_a_running_cause_answers_with_progress() -> None:
    cause = {
        "cause": "running",
        "step": "nearby",
        "words": "It is running.",
        "next": "Read it again.",
    }
    with _toolsets.level1_context(ON):
        result = OUTCOMES["keel_research_get"].handler(
            {"study_id": "stu_a", "view": 1}, _ctx(_data_refusal(cause))
        )
    assert result.extra["done"] is False


def test_off_the_missing_part_reads_the_study_with_the_served_message() -> None:
    """Q-11068: with no cause served (level 1 off), the refusal's own message is the part's words, in a read."""
    with _toolsets.level1_context(OFF):
        result = OUTCOMES["keel_research_get"].handler(
            {"study_id": "stu_a", "view": 1}, _ctx(_data_refusal(None))
        )
    assert result.extra["part"]["words"] == "This part of the study has no results yet."


# ── A variation written inline ──────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("written", "call"),
    [
        (FAST, FAST_CALL),
        (f"{V3}{{}}", f'Strategy("{V3}")'),
        (
            f'{V3}{{step[2].period=7,branch[fast].step[0].period=3,execution.x=["a",1]}}',
            f'Setting("{V3}", set={{"branch[fast].step[0].period": 3, "execution.x": ["a", 1], "step[2].period": 7}})',
        ),
        ("keel/btc_hold@1{universe.n=20}", 'Setting("keel/btc_hold@1", set={"universe.n": 20})'),
        (f'Strategy("{V3}")', f'Strategy("{V3}")'),  # every other text as written
        (V3, V3),
    ],
)
def test_inline_subject(written: str, call: str) -> None:
    assert inline_subject(written) == call


@pytest.mark.parametrize(
    "written",
    [f"{V3}{{step[2].period=}}", f"{V3}{{ROC#2.period=7}}", f"{V3}{{a=1,a=2}}", f"{V3}{{a}}"],
)
def test_a_variation_that_does_not_read_is_refused(written: str) -> None:
    with pytest.raises(KeelError) as refused:
        inline_subject(written)
    assert refused.value.error_code == "usage_error" and "is not a variation" in str(refused.value)


# ── A note on any reference ─────────────────────────────────────────────────────────────────────────────────────


def test_a_note_about_a_reference_is_kept_as_a_record() -> None:
    def record(payload):
        sent = payload["json"]
        return {
            "record_id": "rec_a",
            "kind": sent["kind"],
            "about": {"kind": "variation", "ref": FAST},
        }

    client = FakeClient({("post", "/v1/records"): record})
    with _toolsets.level1_context(ON):
        result = OUTCOMES["keel_research_note"].handler(
            {"anchor": "stu_a", "kind": "note", "body": "Faster is noisier.", "about": FAST},
            _ctx(client),
        )
    assert client.calls[0][2]["json"] == {
        "kind": "finding",
        "about": {"ref": FAST},
        "fact": "Faster is noisier.",
        "rests_on": ["stu_a"],
    }
    assert result.extra["view"]["markdown"].startswith(f"Kept as a finding on {FAST} (rec_a)")


def test_a_decision_about_a_reference_is_refused_before_any_request() -> None:
    client = FakeClient({})
    with _toolsets.level1_context(ON), pytest.raises(KeelError):
        OUTCOMES["keel_research_note"].handler(
            {"anchor": "stu_a", "kind": "decision", "body": "Keep.", "about": V3}, _ctx(client)
        )
    assert client.calls == []


def test_control_off_a_note_about_is_refused() -> None:
    with _toolsets.level1_context(OFF), pytest.raises(KeelError) as refused:
        OUTCOMES["keel_research_note"].handler(
            {"anchor": "stu_a", "kind": "note", "body": "x", "about": V3}, _ctx(FakeClient({}))
        )
    assert refused.value.detail["reason"] == "level1_input_unsupported"


# ── The pure builders ───────────────────────────────────────────────────────────────────────────────────────────


def test_config_set_lines_are_empty_without_a_block_and_name_every_row() -> None:
    assert config_set_lines(None) == []
    lines = config_set_lines(_set_block({}, figures=True))
    assert len([line for line in lines if line.startswith("- ")]) == 3  # non-vacuity
    over = {**_set_block({}), "within_bound": False, "bound": 2}
    assert "over this account's bound of 2" in config_set_lines(over)[0]


_TWO_PATHS = (
    "Unlike a backtest of the same days, this study keeps every coin it names (20 named, 19 with data), ends a day "
    "earlier and counts warm-up days as days of no return, so the two can differ."
)


def test_config_set_lines_say_each_rows_two_paths_words_once() -> None:
    """RW-8 (Q-10274's SDK half): the served sentence is printed once under the table, the rows named only when they
    differ; a block with no served words (null, absent) prints today's lines exactly."""
    plain = config_set_lines(_set_block({}, figures=True))
    assert not any(
        "Unlike a backtest" in line for line in plain
    )  # control: nothing served, nothing said
    block = _set_block({}, figures=True)
    for row in block["rows"]:
        row["two_paths_words"] = _TWO_PATHS
    lines = config_set_lines(block)
    assert lines[: len(plain)] == plain  # the table is unchanged
    assert lines[len(plain) :] == [_TWO_PATHS]  # once, not once per row
    block["rows"][2]["two_paths_words"] = None  # hold: no run found
    assert config_set_lines(block)[-1] == f"v3, fast: {_TWO_PATHS}"
    block["rows"][1]["two_paths_words"] = (
        "Unlike a backtest of the same days, this study ends a day earlier, so the two can differ."
    )
    assert config_set_lines(block)[-2:] == [
        f"v3: {_TWO_PATHS}",
        "fast: Unlike a backtest of the same days, this study ends a day earlier, so the two can differ.",
    ]


def test_ran_without_line_names_only_locked_steps() -> None:
    assert ran_without_line(_done_study()) == (
        "This version ran without: Nearby settings (not included in this account's plan)."
    )
    assert ran_without_line(_study()) is None
