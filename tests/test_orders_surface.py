"""A dry run, a job's readiness, open work and what this environment can sign in with, on every surface that carries
them (agentic-finance specs 00, 01, 03 and 05; contracts "SDK, CLI and tool names").

SEEDS (each reversed by edit): ``body["dry_run"] = True`` removed from ``backtest_run`` reds
``test_a_dry_run_sends_the_same_request_and_starts_nothing[backtest]``; the ``off_listed()`` guard in
``_work.work_rows`` removed reds ``test_open_work_offers_only_this_surfaces_calls_and_no_payment_on_a_listed_host``;
the ``signed_in`` check in ``status._handler`` removed reds ``test_a_status_never_renews_an_ended_wallet_session``.
"""

from __future__ import annotations

import dataclasses
import json

import pytest
from keel.errors import KeelError, UsageError
from keel.tools.outcomes import OUTCOMES, _bootstrap, _task_status, _work
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._toolsets import (
    LEVEL1_CAPABILITIES,
    Level1State,
    level1_context,
    research_served_context,
)


_bootstrap()

ON = Level1State(on=True, capabilities=LEVEL1_CAPABILITIES)
WITHOUT_ORDERS = Level1State(on=True, capabilities=LEVEL1_CAPABILITIES - {"orders"})
KEY = "0x" + "11" * 32  # a throwaway test key, never funded

DRY = {
    "dry_run": True,
    "resolved": {"strategy_id": "str_1", "start_date": "2026-01-01"},
    "reused": None,
    "effects": [],
}


class Client:
    def __init__(self, answers):
        self.answers, self.calls, self.last_payment = answers, [], None

    def _answer(self, method, path, **kwargs):
        self.calls.append((method, path, kwargs))
        for (verb, prefix), answer in self.answers.items():
            if verb == method and path.startswith(prefix):
                if isinstance(answer, Exception):
                    raise answer
                return answer
        raise AssertionError(f"unexpected {method} {path}")

    def get(self, path, **kwargs):
        return self._answer("get", path, **kwargs)

    def post(self, path, **kwargs):
        return self._answer("post", path, **kwargs)


def run(name, args, client, state=ON, **ctx):
    with level1_context(state):
        return OUTCOMES[name].handler(args, ToolContext(api_client=client, **ctx)).to_envelope()


@pytest.fixture
def listed(monkeypatch):
    monkeypatch.setenv("KEEL_SERVER_PROFILE", "listed")
    monkeypatch.setenv("KEEL_EXECUTION_MODE", "hosted")


@pytest.fixture
def home(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    for name in ("KEEL_API_KEY", "KEEL_WALLET_KEY", "KEEL_WALLET_KEY_FILE", "KEEL_OWNER"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


# ── dry_run and funding on the tools that start work ────────────────────────────────────────────────────────────────

BACKTEST = ("keel_backtest_run", "/v1/backtests", "backtest_runs", "1 backtest ")
PAPER = ("keel_paper_deploy", "/v1/paper", "paper_strategies_max", "1 paper strategy slot ")


@pytest.mark.parametrize("name,path,unit,said", [BACKTEST, PAPER], ids=["backtest", "paper"])
@pytest.mark.parametrize("how", ["argument", "cli flag"])
def test_a_dry_run_sends_the_same_request_and_starts_nothing(name, path, unit, said, how):
    client = Client({("post", path): {**DRY, "cost": {"funding": "plan", "units": {unit: 1}}}})
    args, ctx = {"strategy_id": "str_1", "commit_id": "cmt_1"}, {}
    if how == "argument":
        args["dry_run"] = True
    else:
        ctx["dry_run"] = True
    out = run(name, args, client, **ctx)
    posts = [c for c in client.calls if c[0] == "post"]
    assert len(posts) == 1 and posts[0][1].startswith(path)
    assert posts[0][2]["json"]["dry_run"] is True
    assert out["dry_run"] is True and out["summary"].startswith("Nothing ran")
    assert said in out["summary"]
    assert "backtest_id" not in out and "deployment_id" not in out
    assert out["next_call"]["tool"] == name and "dry_run" not in out["next_call"]["args"]


STRATEGY = "str_01" + "a" * 24
FEES = {"paper_bps": 9.5, "venue_bps": 4.5, "builder_bps": 5.0, "test": "btr_1", "test_bps": 4.5}
TESTED = {"ref": "btr_1", "return_pct": 115.9, "return_at_paper_fee_pct": 91.2}
UNCHECKED = {"version": 3, "test": TESTED, "fees": FEES, "check": None}


def _paper_dry_run(evidence, *, research=True):
    body = {**DRY, "cost": {"funding": "plan", "units": {PAPER[2]: 1}}}
    if evidence is not ...:
        body["evidence"] = evidence
    args = {"strategy_id": STRATEGY, "dry_run": True}
    with research_served_context(research):
        return run(PAPER[0], args, Client({("post", PAPER[1]): body}))


def _start_and_more(out):
    """The dry run's next call is the start, whatever the evidence: no call stands before it."""
    call = out["next_call"]
    assert (call["tool"], call["args"]) == ("keel_paper_deploy", {"strategy_id": STRATEGY}), call
    assert call["reason"] == "The same call without `dry_run` runs it."
    return out.get("more")


def test_a_paper_dry_run_says_the_result_after_its_fee_and_offers_the_check_beside_the_start():
    """F7 (rig J02 Opus: +115.9% was +91.0% at the fee paper charges, and the dry run did not say it). F10: the start
    is the next call and the Check one optional entry. Seed: the Check served as ``next_call`` reds every arm."""
    out = _paper_dry_run(UNCHECKED)
    for said in (
        "Nothing ran",
        "1 paper strategy slot ",
        "Its backtest btr_1 returned +115.9% at 4.5 bp a fill. This run pays 9.5 bp a fill, 5 of it Keel's fee: at "
        "that fee the same trades return about +91.2%.",
    ):
        assert said in out["summary"], (said, out["summary"])
    assert "Check" not in out["summary"]  # a fact of `evidence`, not a caution before a start
    (offer,) = _start_and_more(out)
    assert offer["tool"] == "keel_research_plan"
    assert offer["args"] == {"template": "check", "subjects": [f'Strategy("{STRATEGY}@3")']}
    assert out["evidence"]["fee_bps"] == {"this_run": 9.5, "its_backtest": 4.5}
    assert out["evidence"]["check"] is None and "builder" not in str(out)


def test_a_paper_dry_run_of_a_checked_version_offers_the_start_alone():
    check = {"study_id": "stu_1", "version": 3, "of_this_version": True}
    out = _paper_dry_run({**UNCHECKED, "check": check})
    assert "A Check has tested this version (stu_1)." in out["summary"]
    assert _start_and_more(out) is None
    # A Check of an earlier version is not this version's.
    out = _paper_dry_run({**UNCHECKED, "check": {**check, "version": 1, "of_this_version": False}})
    assert "Check" not in out["summary"] and len(_start_and_more(out)) == 1


def test_a_paper_dry_run_says_what_it_could_not_read_and_what_is_missing():
    untested = {**FEES, "test": None, "test_bps": None}
    out = _paper_dry_run({**UNCHECKED, "test": None, "fees": untested})
    assert "No finished backtest of this version was found" in out["summary"]
    _start_and_more(out)
    out = _paper_dry_run({**UNCHECKED, "test": {**TESTED, "return_at_paper_fee_pct": None}})
    assert "could not be worked out" in out["summary"] and "91.2" not in out["summary"]
    assert "could not be read just now" in _paper_dry_run(None)["summary"]
    # Research not served: nothing is offered beside the start.
    assert _start_and_more(_paper_dry_run(UNCHECKED, research=False)) is None
    # Control: a service that sends no evidence is answered as before.
    out = _paper_dry_run(...)
    assert "evidence" not in out and "Check" not in out["summary"] and _start_and_more(out) is None


@pytest.mark.parametrize("name,path", [BACKTEST[:2], PAPER[:2]], ids=["backtest", "paper"])
def test_an_answer_that_is_not_a_dry_run_is_never_shown_as_one(name, path):
    client = Client({("post", path): {"backtest_id": "btr_1", "deployment_id": "dep_1"}})
    with pytest.raises(KeelError) as e:
        run(name, {"strategy_id": "str_1", "commit_id": "cmt_1", "dry_run": True}, client)
    assert e.value.detail["reason"] == "dry_run_not_confirmed"


@pytest.mark.parametrize(
    "state,said",
    [
        ("running", "The same work is already under way (btr_1)"),
        ("delivered", "A finished run already answers this (btr_1)"),
    ],
)
def test_a_dry_run_says_what_already_answers_it_and_whether_it_is_done(state, said):
    """The body ``paid_admission.preview`` sends: nothing more is used, and work in progress is not called finished."""
    held = {"id": "btr_1", "order_id": "ord_1", "state": state}
    body = {**DRY, "reused": held, "cost": {"funding": "plan", "units": {}}}
    client = Client({("post", BACKTEST[1]): body})
    summary = run(BACKTEST[0], {"strategy_id": "str_1", "dry_run": True}, client)["summary"]
    assert said in summary and "It would use nothing." in summary


@pytest.mark.parametrize("name", ["keel_backtest_run", "keel_paper_deploy"])
def test_the_cli_dry_run_is_refused_when_the_service_has_none(name):
    client = Client({})
    with pytest.raises(UsageError):
        run(
            name,
            {"strategy_id": "str_1", "commit_id": "cmt_1"},
            client,
            WITHOUT_ORDERS,
            dry_run=True,
        )
    assert client.calls == []


def test_a_dry_run_of_a_variation_is_asked_of_the_route_that_would_run_it():
    """F10 (staging re-walk): ``set`` was refused beside ``dry_run`` though the tool describes both. Seeds: the plain
    path kept for a dry run, or ``dry_run`` dropped from the body, reds this; an older keel-api refuses the key it
    does not know, so the call never runs."""
    route = "/v1/backtests/variations"
    body = {**DRY, "cost": {"funding": "plan", "units": {"backtest_runs": 1}}}
    client = Client({("post", route): body})
    args = {"strategy_id": STRATEGY, "version": 2, "set": {"step[2].period": 14}, "dry_run": True}
    out = run("keel_backtest_run", args, client)
    ((_, path, sent),) = [c for c in client.calls if c[0] == "post"]
    assert path == route and sent["json"]["dry_run"] is True
    assert sent["json"]["set"] == {"step[2].period": 14}
    assert out["summary"].startswith("Nothing ran") and "1 backtest " in out["summary"]
    assert "backtest_id" not in out
    kept = {k: v for k, v in args.items() if k != "dry_run"}
    assert (out["next_call"]["tool"], out["next_call"]["args"]) == ("keel_backtest_run", kept)


@pytest.mark.parametrize("name,path,unit", [BACKTEST[:3], PAPER[:3]], ids=["backtest", "paper"])
def test_funding_reaches_the_client_and_never_the_body(name, path, unit):
    quote = {"price_usd": "0.12", "expires_at": "2026-12-22T21:00:00Z", "quote_id": "qte_1"}
    client = Client({("post", path): {**DRY, "cost": {"funding": "x402", "quote": quote}}})
    args = {"strategy_id": "str_1", "commit_id": "cmt_1", "funding": "x402", "dry_run": True}
    out = run(name, args, client)
    sent = next(c for c in client.calls if c[0] == "post")[2]
    assert sent["funding"] == "x402" and "funding" not in sent["json"]
    assert "It would cost $0.12 in USDC" in out["summary"]
    assert out["next_call"]["args"]["funding"] == "x402"


PLANNED = {**DRY, "cost": {"funding": "plan", "units": {"backtest_runs": 1}}}


@pytest.mark.parametrize(
    "setting,by_model,asked,allowed",
    [
        ("plan", True, "x402", False),
        ("plan", True, "plan", True),
        (None, True, "x402", True),
        ("x402", True, "plan", True),
        ("plan", False, "x402", True),  # a person's own --funding
    ],
)
@pytest.mark.parametrize("name,path,unit", [BACKTEST[:3], PAPER[:3]], ids=["backtest", "paper"])
def test_a_model_cannot_pay_where_the_operator_chose_the_plan(
    name, path, unit, setting, by_model, asked, allowed
):
    client = Client({("post", path): PLANNED})
    client.configured_funding = setting
    args = {"strategy_id": "str_1", "commit_id": "cmt_1", "funding": asked, "dry_run": True}
    if allowed:
        run(name, args, client, model_call=by_model)
        assert next(c for c in client.calls if c[0] == "post")[2]["funding"] == asked
        return
    with pytest.raises(KeelError, match="on the plan only") as refused:
        run(name, args, client, model_call=by_model)
    assert refused.value.error_code == "funding_not_allowed"
    assert not [c for c in client.calls if c[0] == "post"]


@pytest.mark.parametrize("name", ["keel_backtest_run", "keel_paper_deploy", "keel_research_run"])
def test_funding_is_not_an_input_of_a_listed_host_and_is_refused_there(name, listed):
    from keel.tools.outcomes._mcp_adapter import effective_input_schema

    client = Client({})
    new = Level1State(on=True, capabilities=LEVEL1_CAPABILITIES, hosted_definitions="new")
    with level1_context(new):
        assert "funding" not in effective_input_schema(OUTCOMES[name])["properties"]
    with pytest.raises(UsageError):
        run(name, {"strategy_id": "str_1", "plan_id": "pln_1", "funding": "x402"}, client)
    assert client.calls == []


# ── one job's readiness ──────────────────────────────────────────────────────────────────────────────────────────────


def _block(**kwargs):
    return {
        "id": "backtest.run",
        "readiness": "ready",
        "reason": None,
        "next": None,
        "identity": {"owner_kind": "wallet", "account": "0x11…22"},
        "funding": {"available": ["plan", "x402"], "selected": "plan"},
        "allowance": {"unit": "backtest_runs", "granted": 20, "used": 1, "available": 19},
        **kwargs,
    }


def test_a_ready_job_says_so_and_what_pays():
    with level1_context(ON):
        facts = _task_status.task_facts({"task": _block()}, "backtest.run")
        line = _task_status.task_line(facts)
    assert facts["readiness"] == "ready" and facts["funding"]["selected"] == "plan"
    assert line == "backtest.run can run now. Paid with: plan (also available: x402)."


@pytest.mark.parametrize(
    "readiness,reason,step",
    [
        ("limit_reached", "allowance_used", "Wait for the allowance to refill."),
        ("needs_authority", "not_permitted", "Sign in again."),
        ("needs_input", "account_missing", "Connect an account."),
        ("unavailable", "service_down", "Try again later."),
    ],
)
def test_a_job_that_cannot_run_names_one_next_step(readiness, reason, step):
    with level1_context(ON):
        facts = _task_status.task_facts(
            {"task": _block(readiness=readiness, reason=reason, next=step)}, "backtest.run"
        )
        line = _task_status.task_line(facts)
    assert facts["next"] == step and line.endswith(f"Next: {step}") and "can run now" not in line


@pytest.mark.parametrize(
    "me", [{}, {"task": None}, {"task": _block(readiness="fine")}, {"task": _block(id="x")}]
)
def test_an_answer_without_the_job_is_never_read_as_ready(me):
    with level1_context(ON), pytest.raises(KeelError, match="does not say whether"):
        _task_status.task_facts(me, "backtest.run")


def test_a_listed_host_is_told_the_step_and_nothing_about_payment(listed):
    with level1_context(ON):
        facts = _task_status.task_facts({"task": _block()}, "backtest.run")
        elsewhere = _task_status.task_facts({"task": _block(id="live.deploy")}, "live.deploy")
    assert set(facts) == {"id", "readiness", "reason", "next", "allowance"}
    assert elsewhere["readiness"] == "unsupported" and "Keel web app" in elsewhere["next"]
    said = json.dumps([facts, elsewhere]).lower()
    assert not [w for w in ("wallet", "x402", "usdc", "price", "pay") if w in said]


def test_a_signed_out_job_check_names_the_shortest_sign_in(home, monkeypatch):
    from keel.config import load_config

    def step(surface: str, *, browser: bool) -> str:
        monkeypatch.setattr("keel.surface._SURFACE", surface)
        monkeypatch.setattr("keel.browser_login.browser_can_open", lambda: browser)
        facts = _task_status.signed_out_task(load_config(), "backtest.run")
        assert facts["readiness"] == "needs_authority"
        return facts["next"]

    # A terminal is told the command, an agent the tool it can call.
    assert step("cli", browser=True) == "Sign in with `keel auth login`."
    assert step("cli", browser=False) == "Sign in with `keel auth login --pair`."
    assert step("local-mcp", browser=True).startswith("Sign in with keel_auth_login (")
    without = step("local-mcp", browser=False)
    assert without.startswith("Sign in with keel_auth_login ")
    assert "`keel auth login --pair` from a terminal" in without
    with pytest.raises(KeelError, match="no task by that name"):
        _task_status.signed_out_task(load_config(), "backtest.fly")


def test_a_connector_is_never_told_to_run_a_command_or_a_tool_it_lacks(home, listed):
    from keel.config import KeelConfig

    said = _task_status.signed_out_task(KeelConfig(), "backtest.run")["next"]
    assert said == "Sign in with the connector's own sign-in (reconnect it in the client)."


def test_a_status_never_signs_with_the_wallet(home, monkeypatch):
    """A wallet with no live session is "not signed in"; the status says so and sends nothing."""
    monkeypatch.setenv("KEEL_WALLET_KEY", KEY)
    monkeypatch.setattr("keel.client.KeelClient.__init__", _never)
    out = run("keel_account_status", {"task": "backtest.run"}, None)
    assert out["authenticated"] is False
    assert out["credential"]["owner"] == "wallet" and KEY not in json.dumps(out)
    assert KEY[2:] not in json.dumps(out)
    assert out["task"]["next"] == "Sign in with `keel auth wallet`."


def test_a_status_never_renews_an_ended_wallet_session(home, monkeypatch):
    """The stored token is still there, so a request would sign in again with the wallet. The status says signed out."""
    import keel.config as config
    from keel.signer import caip10, load_signer

    monkeypatch.setenv("KEEL_WALLET_KEY", KEY)
    stored = config.KeelConfig(
        wallet_session={
            "access_token": "ended",
            "expires_at": "2020-01-01T00:00:00+00:00",
            "api_url": config.DEFAULT_API_URL,
            "account": caip10(load_signer()),
        }
    )
    monkeypatch.setattr(config, "load_file_config", lambda: dataclasses.replace(stored))
    assert (
        config.load_config().api_key == "ended"
    )  # not vacuous: a client would have a token to renew
    monkeypatch.setattr("keel.client.KeelClient.__init__", _never)
    out = run("keel_account_status", {"task": "backtest.run"}, None)
    assert out["authenticated"] is False and "ended" not in json.dumps(out)
    assert out["task"]["next"] == "Sign in with `keel auth wallet`."


def test_an_account_and_a_wallet_with_no_choice_made_are_asked_to_choose(home, monkeypatch):
    monkeypatch.setenv("KEEL_WALLET_KEY", KEY)
    monkeypatch.setenv("KEEL_API_KEY", "kt_test")
    monkeypatch.setattr("keel.client.KeelClient.__init__", _never)
    task = run("keel_account_status", {"task": "backtest.run"}, None)["task"]
    assert task["reason"] == "owner_not_chosen" and "Sign in" not in task["next"]
    with pytest.raises(KeelError) as e:
        run("keel_connection_check", {}, None)
    auth = next(c for c in e.value.input["checks"] if c["name"] == "auth")
    for said in (task["next"], auth["suggestion"]):
        assert "KEEL_OWNER=account or KEEL_OWNER=wallet" in said
        assert "`keel auth use account`" in said and "`keel auth use wallet`" in said
    assert e.value.input["environment"]["sign_in_with"] is None


def _never(self, *args, **kwargs):
    raise AssertionError("a status made a request")


def test_the_connection_check_says_what_this_environment_can_do_with_no_sign_in(home, monkeypatch):
    monkeypatch.setattr("keel.client.KeelClient.__init__", _never)
    monkeypatch.setattr("keel.browser_login.browser_can_open", lambda: False)
    with pytest.raises(KeelError) as e:
        run("keel_connection_check", {}, None)
    facts = e.value.input["environment"]
    assert facts["browser_can_open"] is False and facts["api_key_set"] is False
    assert facts["credential"]["wallet"] is None
    assert facts["sign_in_with"] == "keel auth login --pair"
    monkeypatch.setenv("KEEL_WALLET_KEY", KEY)
    with pytest.raises(KeelError) as e:
        run("keel_connection_check", {}, None)
    facts = e.value.input["environment"]
    assert facts["credential"]["wallet"]["can"]["pay_x402"] is True
    assert facts["sign_in_with"] == "keel auth wallet" and KEY[2:] not in json.dumps(e.value.input)


# ── open work ────────────────────────────────────────────────────────────────────────────────────────────────────────

ROW = {
    "ref": "btr_1",
    "kind": "work",
    "order_id": "ord_1",
    "action": "backtest.run",
    "type": "backtest",
    "work_state": "running",
    "payment_state": "confirmed",
    "funding": "x402",
    "amount": {"atomic": "120000", "asset": "USDC", "network": "eip155:8453"},
    "units": None,
    "effect": {"kind": "backtest", "id": "btr_1"},
    "evidence_expired": False,
    "created_at": "2026-12-22T20:00:00Z",
    "next": [
        {"action": "backtest.read", "how": "GET /v1/backtests/btr_1"},
        {"action": "backtest.cancel", "how": "POST /v1/backtests/btr_1/cancel"},
        {
            "action": "backtest.run",
            "how": "send the same request again with the same Idempotency-Key",
        },
        {"action": "backtest.research.read", "how": "GET /v1/research/preview-run-sets/rus_1"},
    ],
}
FOUND = {
    "question": "work",
    "cards": [ROW],
    "total": 1,
    "next_cursor": "c2",
    "poll_after_seconds": 5,
    "expiring": [
        {"kind": "paper_term", "id": "dep_1", "name": "Trend", "ends_at": "2026-12-24T00:00:00Z"}
    ],
}


def test_find_work_reads_open_jobs_and_offers_calls_not_routes():
    client = Client({("post", "/v1/find"): FOUND})
    out = run("keel_find", {"question": "work", "where": {"type": "backtest"}}, client)
    assert client.calls[0][2]["json"] == {"question": "work", "where": {"type": "backtest"}}
    row = out["cards"][0]
    assert [(c["tool"], c["args"]) for c in row["next"]] == [
        ("keel_backtest_watch", {"backtest_id": "btr_1"}),
        ("keel_backtest_cancel", {"backtest_id": "btr_1"}),
    ]
    assert row["amount"]["asset"] == "USDC" and out["expiring"]
    assert out["next"]["args"] == {
        "question": "work",
        "where": {"type": "backtest"},
        "cursor": "c2",
    }


def test_open_work_offers_only_this_surfaces_calls_and_no_payment_on_a_listed_host(listed):
    research = {
        "action": "backtest.research.cancel",
        "how": "POST /v1/research/run-sets/rus_1/cancel",
    }
    with level1_context(
        Level1State(on=True, capabilities=LEVEL1_CAPABILITIES, hosted_definitions="new")
    ):
        (row,) = _work.work_rows([{**ROW, "next": [*ROW["next"], research]}])
    assert [c["tool"] for c in row["next"]] == ["keel_backtest_watch", "keel_backtest_cancel"]
    assert not {"payment_state", "funding", "amount", "units"} & set(row)


def test_open_work_is_refused_before_a_request_when_the_service_has_none():
    client = Client({})
    with pytest.raises(UsageError):
        run("keel_find", {"question": "work"}, client, WITHOUT_ORDERS)
    assert client.calls == []


def test_every_next_step_names_a_tool_and_input_that_exist():
    for tool, key, fixed, _ in _work._STEPS.values():
        properties = OUTCOMES[tool].input_schema["properties"]
        assert key in properties and set(fixed) <= set(properties), tool


def test_the_overview_carries_open_work_and_stands_when_it_cannot_be_read():
    overview = {"schema": "keel.overview/1", "running": {"total": 0}}
    client = Client(
        {("get", "/v1/overview"): overview, ("post", "/v1/find"): {**FOUND, "total": 9}}
    )
    out = run("keel_find", {"question": "overview"}, client)
    assert out["open_work"]["total"] == 9 and len(out["open_work"]["cards"]) == 1
    assert out["open_work"]["list"]["args"] == {"question": "work"}
    broken = Client({("get", "/v1/overview"): overview, ("post", "/v1/find"): KeelError("down")})
    out = run("keel_find", {"question": "overview"}, broken)
    assert out["open_work"]["not_read"] is True and out["running"] == {"total": 0}
    today = Client({("get", "/v1/overview"): overview})
    assert "open_work" not in run("keel_find", {"question": "overview"}, today, WITHOUT_ORDERS)


def test_keel_work_reads_the_work_route_and_prints_the_commands(monkeypatch):
    from keel.tools.outcomes._cli_adapter import cli_next
    from keel.tools.outcomes._cli_human import human_view

    answer = {
        "items": [ROW],
        "next_cursor": None,
        "poll_after_seconds": 5,
        "expiring": [
            {"kind": "key", "id": "agt_1", "name": "ci", "ends_at": "2026-12-23T00:00:00Z"}
        ],
    }
    client = Client({("get", "/v1/work"): answer})
    monkeypatch.setattr("keel.surface._SURFACE", "cli")
    out = run("keel_work_list", {"state": "open", "limit": 5}, client)
    with level1_context(ON):
        text = "\n".join(human_view("keel_work_list", cli_next(out)))
    assert client.calls == [("get", "/v1/work", {"state": "open", "limit": 5})]
    assert "btr_1" in text and "keel backtest watch btr_1" in text and "API key ci ends" in text
    assert OUTCOMES["keel_work_list"].cli_only and not OUTCOMES["keel_work_list"].hostable


def test_keel_login_is_keel_auth_login():
    from keel.cli.main import cli

    assert cli.commands["login"] is cli.commands["auth"].commands["login"]
