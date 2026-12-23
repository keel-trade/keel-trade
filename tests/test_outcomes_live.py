"""Smoke tests for the live outcome tools (deploy/monitor/control).

Each test mocks `KeelClient.get` / `post` / `delete` so we exercise the
handler dispatch and URL plumbing without touching the network.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, call

import pytest
from keel.config import KeelConfig
from keel.errors import KeelError, ValidationError
from keel.tools.outcomes import _bootstrap, get
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._handoff import HandoffRequired

from ._live_server import (
    DEPLOY,
    DIRECT_PREVIEW,
    INTENTS,
    PREVIEW,
    SIZED,
    live_server,
    posted,
    refusal,
)


@pytest.fixture(autouse=True)
def _bootstrap_outcomes():
    _bootstrap()


#: Every non-overview monitor read carries the agent-telemetry marker
#: (paper-trading-v2 S06 §3.5.1, R-61): it is not an owner visit.
TELEMETRY = {"X-Keel-Agent-Telemetry": "1"}


def _ctx(client: MagicMock) -> ToolContext:
    return ToolContext(api_client=client, app_url="https://app.usekeel.io")


# ─── keel_live_deploy ───────────────────────────────────────────────────


ASK = {"strategy_id": "strat_abc", "account_id": "acct_1"}


@pytest.fixture
def armed(tmp_path, monkeypatch):
    """This machine armed for acct_1, in its own home."""
    _arm_for_test(tmp_path, monkeypatch, "acct_1")


def _deploy(client: MagicMock, **args) -> dict:
    return get("keel_live_deploy").handler({**ASK, **args}, _ctx(client)).to_envelope()


def _refused(client: MagicMock, **args) -> KeelError:
    with pytest.raises(KeelError) as exc:
        _deploy(client, **args)
    return exc.value


@pytest.mark.parametrize("direct", [{}, {"direct": True}], ids=["omitted", "direct"])
def test_live_deploy_preview_returns_the_servers_sizing_and_token(tmp_path, monkeypatch, direct):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.chdir(tmp_path)
    preview = {"derived_schedule": "0 */4 * * *", "weights": [], "est_slippage": 3.2}
    client = live_server({PREVIEW: preview})

    env = _deploy(client, **direct)

    assert posted(client) == [DIRECT_PREVIEW, PREVIEW, INTENTS]
    assert client.post.call_args_list[0].kwargs["json"] == {**ASK, "start_now": True}
    # The mocked mint carries no handoff_url, so the fields are omitted, never invented.
    assert "handoff_url" not in env
    assert env.get("run_id") is None and env.get("hero_url") is None
    assert env["preview"]["derived_schedule"] == "0 */4 * * *"
    assert env["preview"]["est_slippage"] == 3.2
    assert env["sizing"]["max_notional_usd"] == "2000.00"
    assert env["sizing"]["limits"] == SIZED["limits"]
    assert env["confirmation_token"] == "ct_1"
    assert env["confirmation_expires_at"] == SIZED["confirmation_expires_at"]
    assert env["next_action"]["args"] == {
        **ASK,
        "direct": True,
        "preview": False,
        "confirmation_token": "ct_1",
    }
    # Not armed on this machine: the preview says so, and calls it what it is.
    assert "not a security control" in env["local_guard"]


@pytest.mark.parametrize(
    ("first_run", "start_now"),
    [(None, True), ("now", True), ("next_scheduled_run", False)],
    ids=["omitted-now", "now", "next-run"],
)
def test_live_deploy_confirms_exactly_what_it_previewed(armed, first_run, start_now):
    """D-09 (founder 2026-12-16): the direct deploy sends the first trade the app's confirm sends (`start_now`),
    default now. The server's token covers the whole body, so the call the preview hands back must send the same."""
    mint = {
        "handoff_url": "https://app.usekeel.io/deploy?intent=tok123",
        "intent_token": "tok123",
        "suggested_config": {"sizing_usd": 500, "sizing_basis": {"max_drawdown_pct": 12.0}},
    }
    client = live_server({INTENTS: mint, DEPLOY: {"deployment_id": "dep_42", "status": "LIVE"}})
    given = {} if first_run is None else {"first_run": first_run}

    preview = _deploy(client, schedule="0 0 * * *", **given)
    assert preview["handoff_url"] == mint["handoff_url"]
    assert preview["deploy_intent"]["suggested_config"]["sizing_usd"] == 500
    assert "local_guard" not in preview
    env = (
        get("keel_live_deploy").handler(preview["next_action"]["args"], _ctx(client)).to_envelope()
    )

    previewed = client.post.call_args_list[0].kwargs["json"]
    assert previewed == {**ASK, "schedule": "0 0 * * *", "start_now": start_now}
    deployed = client.post.call_args
    assert deployed.args == (DEPLOY,)
    assert deployed.kwargs["json"] == {**previewed, "confirmation_token": "ct_1"}
    assert env["run_id"] == "dep_42"
    assert env["hero_url"] == "https://app.usekeel.io/live/dep_42"


def test_live_deploy_retried_after_a_lost_answer_uses_the_same_key(armed):
    """One confirmation is one deployment: the retry carries the key the first try did; another token, another."""
    client = live_server()
    for token in ("ct_1", "ct_1", "ct_2"):
        _deploy(client, preview=False, direct=True, confirmation_token=token)
    keys = [c.kwargs["headers"]["Idempotency-Key"] for c in client.post.call_args_list]
    assert keys[0] == keys[1] != keys[2]
    assert "ct_1" not in keys[0]


def test_live_deploy_actual_requires_confirmation_token(armed):
    client = live_server()
    assert _refused(client, preview=False, direct=True).error_code == "missing_confirmation_token"
    client.post.assert_not_called()


def test_live_deploy_start_says_direct(armed):
    """The CLI asks the person before `direct=true, preview=false`, so no other shape may start one."""
    client = live_server()
    err = _refused(client, preview=False, confirmation_token="ct_1")
    assert err.error_code == "direct_required"
    client.post.assert_not_called()


def test_live_deploy_needs_this_machine_armed(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.chdir(tmp_path)
    client = live_server()
    err = _refused(client, preview=False, direct=True, confirmation_token="ct_1")
    assert err.error_code == "live_trading_disarmed"
    assert "not a security control" in err.suggestion
    client.post.assert_not_called()


SERVER_REFUSALS = [
    ("live_limits_unset", 403, "Set a live trading limit before going live from here."),
    ("live_limit_exceeded", 403, "This could hold $4,000.00, above your limit."),
    ("terms_required", 403, "Accept Keel's current terms before going live from here."),
    ("live_confirmation_required", 409, "This confirmation expired."),
    ("live_book_changed", 409, "Another strategy started at the same time."),
    ("account_value_unavailable", 503, "Hyperliquid's balance could not be read."),
]


@pytest.mark.parametrize(("code", "status", "words"), SERVER_REFUSALS)
@pytest.mark.parametrize("step", ["preview", "start"])
def test_live_deploy_keeps_the_servers_refusal(armed, code, status, words, step):
    """The server's own sentence and code with a next step, never read as a missing scope and sent to sign in."""
    err = refusal(code, words, status=status, reason="x")
    if step == "preview":
        got = _refused(live_server({DIRECT_PREVIEW: err}), direct=True)
    else:
        client = live_server({DEPLOY: err})
        got = _refused(client, preview=False, direct=True, confirmation_token="ct_1")
    assert not isinstance(got, HandoffRequired)
    assert (got.error_code, str(got)) == (code, words)
    assert got.detail["reason"] == "x"
    assert got.suggestion


def test_live_deploy_preview_names_what_blocks_it(armed):
    blocked = {"code": "live_limits_unset", "reason": "unset", "detail": "Set a limit first."}
    sized = {**SIZED, "blocked_by": blocked, "confirmation_token": None}
    env = _deploy(live_server({DIRECT_PREVIEW: sized}))
    assert env["blocked_by"]["detail"] == "Set a limit first."
    assert "owner" in env["blocked_by"]["next_step"]
    assert env["confirmation_token"] is None
    assert "next_action" not in env


def test_live_deploy_preview_without_a_verdict_is_an_error(armed):
    sized = {**SIZED, "confirmation_token": None}
    err = _refused(live_server({DIRECT_PREVIEW: sized}))
    assert err.error_code == "unexpected_response"


# ─── keel_live_deploy write-through guard (spec 08 R2) ───────────────────


def _ws_meta(strategy_id: str, base_hash: str):
    from keel.workspace import WorkspaceMeta

    return WorkspaceMeta(
        strategy_id=strategy_id,
        name="G",
        source_hash=base_hash,
        checked_out_at="2026-07-16T00:00:00Z",
        current_sequence=1,
    )


def test_live_deploy_preview_local_ahead_default_pushes_first(tmp_path, monkeypatch):
    """Preview on a locally-ahead strategy write-throughs by default."""
    from unittest.mock import patch

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.chdir(tmp_path)
    client = live_server()
    pushed = {
        "strategy_id": "strat_g",
        "status": "pushed",
        "source_hash": "NEW",
        "sequence": 5,
        "commit_id": "cmt_dep",
    }

    with (
        patch("keel.workspace.get_workspace", return_value=_ws_meta("strat_g", "BASE")),
        patch("keel.workspace.read_local_source", return_value="edited"),
        patch("keel.workspace._compute_hash", return_value="NEW"),
        patch("keel.workspace.push", return_value=pushed) as push_mock,
    ):
        env = (
            get("keel_live_deploy")
            .handler(
                {"strategy_id": "strat_g", "account_id": "acct_1", "preview": True, "direct": True},
                _ctx(client),
            )
            .to_envelope()
        )

    push_mock.assert_called_once()
    assert push_mock.call_args.kwargs["message"] == "Auto-push before live deploy"
    # Preview still ran (against the freshly pushed HEAD)
    assert posted(client) == [DIRECT_PREVIEW, PREVIEW, INTENTS]
    assert "cmt_dep" in env["sync_note"]
    assert "auto-pushed" in env["sync_note"].lower()


def test_live_deploy_preview_local_ahead_opt_out_raises(tmp_path, monkeypatch):
    """auto_push=False → preview refuses with `local_ahead` (no push, no preview)."""
    from unittest.mock import patch

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.chdir(tmp_path)
    client = MagicMock()

    with (
        patch("keel.workspace.get_workspace", return_value=_ws_meta("strat_g", "BASE")),
        patch("keel.workspace.read_local_source", return_value="edited"),
        patch("keel.workspace._compute_hash", return_value="NEW"),
        patch("keel.workspace.push") as push_mock,
    ):
        with pytest.raises(KeelError) as exc:
            get("keel_live_deploy").handler(
                {
                    "strategy_id": "strat_g",
                    "account_id": "acct_1",
                    "preview": True,
                    "direct": True,
                    "auto_push": False,
                },
                _ctx(client),
            )

    push_mock.assert_not_called()
    client.post.assert_not_called()
    assert exc.value.error_code == "local_ahead"


def test_live_deploy_preview_conflict_stops_never_forces(tmp_path, monkeypatch):
    """Local ahead AND server moved → sync_conflict; preview never runs."""
    from unittest.mock import patch

    from keel.errors import ConflictError

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.chdir(tmp_path)
    client = MagicMock()

    with (
        patch("keel.workspace.get_workspace", return_value=_ws_meta("strat_g", "BASE")),
        patch("keel.workspace.read_local_source", return_value="edited"),
        patch("keel.workspace._compute_hash", return_value="LOCAL"),
        patch(
            "keel.workspace.push",
            side_effect=ConflictError("Source hash mismatch"),
        ) as push_mock,
    ):
        with pytest.raises(KeelError) as exc:
            get("keel_live_deploy").handler(
                {"strategy_id": "strat_g", "account_id": "acct_1", "preview": True, "direct": True},
                _ctx(client),
            )

    push_mock.assert_called_once()
    assert push_mock.call_args.kwargs.get("force") is not True
    client.post.assert_not_called()
    assert exc.value.error_code == "sync_conflict"
    payload = exc.value.input or {}
    assert payload["base_hash"] == "BASE"
    assert payload["local_hash"] == "LOCAL"


def test_live_deploy_confirm_stops_if_local_moved_after_preview(tmp_path, monkeypatch):
    """Local edits between preview and confirm → stop; never deploy unpreviewed code."""
    from unittest.mock import patch

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.chdir(tmp_path)
    from keel.permissions import write_arm

    write_arm(account_id="acct_1")

    client = live_server()
    tool = get("keel_live_deploy")

    # Clean at preview time (no workspace at all).
    token = tool.handler(
        {"strategy_id": "strat_g", "account_id": "acct_1", "preview": True, "direct": True},
        _ctx(client),
    ).to_envelope()["confirmation_token"]
    client.post.reset_mock()

    # Local copy appears + is ahead by confirm time.
    with (
        patch("keel.workspace.get_workspace", return_value=_ws_meta("strat_g", "BASE")),
        patch("keel.workspace.read_local_source", return_value="edited"),
        patch("keel.workspace._compute_hash", return_value="NEW"),
        patch("keel.workspace.push") as push_mock,
    ):
        with pytest.raises(KeelError) as exc:
            tool.handler(
                {
                    "strategy_id": "strat_g",
                    "account_id": "acct_1",
                    "preview": False,
                    "direct": True,
                    "confirmation_token": token,
                },
                _ctx(client),
            )

    # Confirm phase NEVER pushes (that would deploy unpreviewed code) and
    # never reaches POST /v1/deployments.
    push_mock.assert_not_called()
    client.post.assert_not_called()
    assert exc.value.error_code == "local_ahead"
    assert "preview" in (exc.value.suggestion or "").lower()


def test_live_deploy_guard_noops_hosted(tmp_path, monkeypatch):
    """Hosted mode: no caller filesystem — the guard must not touch keel.workspace.

    The write-through guard used to be REACHED on a hosted surface and had to
    no-op there. Since the hosted direct-deploy hardening (2db4a7b6,
    2026-07-21) `direct=true` is refused BEFORE the guard runs, so the same
    property now holds one layer earlier and strictly more strongly: hosted
    never touches the caller filesystem AND never POSTs at all. The refusal
    itself is owned by test_hosted_mode.py::
    test_hosted_refuses_in_terminal_direct_deploy; what this test still pins is
    that nothing on the hosted path reaches `keel.workspace`.
    """
    from unittest.mock import patch

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("KEEL_EXECUTION_MODE", "hosted")
    client = live_server()

    with patch("keel.workspace.get_workspace") as gw, pytest.raises(KeelError) as exc:
        get("keel_live_deploy").handler(
            {"strategy_id": "strat_g", "account_id": "acct_1", "preview": True, "direct": True},
            _ctx(client),
        )

    assert exc.value.error_code == "direct_deploy_disabled"
    gw.assert_not_called()
    client.post.assert_not_called()


def test_live_deploy_preview_is_asked_again_after_a_push(tmp_path, monkeypatch):
    """`direct` omitted asks the server first; a push then moves the version, so the first token is not returned."""
    from unittest.mock import patch

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.chdir(tmp_path)
    client = live_server()
    with (
        patch("keel.workspace.get_workspace", return_value=_ws_meta("strat_abc", "BASE")),
        patch("keel.workspace.read_local_source", return_value="edited"),
        patch("keel.workspace._compute_hash", return_value="NEW"),
        patch("keel.workspace.push", return_value={"status": "pushed", "sequence": 5}),
    ):
        _deploy(client)
    assert posted(client) == [DIRECT_PREVIEW, DIRECT_PREVIEW, PREVIEW, INTENTS]


# ─── keel_live_deploy in the web app ─────────────────────────────────────


MINTED = {
    "handoff_url": "https://app.usekeel.io/deploy?intent=tokZ",
    "intent_token": "tokZ",
    "suggested_config": {"sizing_usd": 500, "sizing_basis": {"max_drawdown_pct": 10.0}},
}


def _assert_web_handoff(client: MagicMock, **args) -> None:
    err = _refused(client, **args)
    assert isinstance(err, HandoffRequired)
    env = err.to_envelope()
    assert env["code"] == "handoff_required"
    assert env["blocked_action"] == "live_deploy"
    assert env["action_url"] == MINTED["handoff_url"]
    assert env["resume"]["token"] == "tokZ"
    assert env["resume"]["verify_call"]["tool"] == "keel_live_deploy"
    assert env["cost"]["suggested_sizing_usd"] == 500
    assert DEPLOY not in posted(client)
    client.get.assert_not_called()


def test_live_deploy_direct_false_is_the_web_app():
    client = live_server({INTENTS: MINTED})
    _assert_web_handoff(client, direct=False)
    assert posted(client) == [INTENTS]


def test_live_deploy_a_login_without_the_live_scope_gets_the_web_app(tmp_path, monkeypatch):
    """`direct` omitted: keel-api's scope refusal is today's link, and no local edit was pushed on the way."""
    from unittest.mock import patch

    from keel.errors import translate_http_error

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.chdir(tmp_path)
    missing = translate_http_error(
        403,
        '{"detail": "Insufficient permissions", "reasons": ["scope:missing_scope:runner.create"]}',
    )
    client = live_server({DIRECT_PREVIEW: missing, INTENTS: MINTED})
    with (
        patch("keel.workspace.get_workspace", return_value=_ws_meta("strat_abc", "BASE")),
        patch("keel.workspace.read_local_source", return_value="edited"),
        patch("keel.workspace._compute_hash", return_value="NEW"),
        patch("keel.workspace.push") as push_mock,
    ):
        _assert_web_handoff(client)
    push_mock.assert_not_called()
    assert posted(client) == [DIRECT_PREVIEW, INTENTS]


def test_live_deploy_a_wallet_is_never_sent_to_the_web_app(armed, monkeypatch):
    """A wallet has no web login. Fails when `_owner_is_wallet` is not asked (the control below)."""
    monkeypatch.setattr("keel.tools.outcomes.live_deploy._owner_is_wallet", lambda: True)
    client = live_server({INTENTS: MINTED})
    err = _refused(client, account_id=None)
    assert err.error_code == "missing_account_id"
    assert "keel_accounts_connect" in err.suggestion
    env = _deploy(client, direct=False)
    assert env["confirmation_token"] == "ct_1"
    assert INTENTS not in posted(client)
    monkeypatch.setattr("keel.tools.outcomes.live_deploy._owner_is_wallet", lambda: False)
    _assert_web_handoff(client, account_id=None)


def test_live_deploy_default_no_account_does_not_enumerate_accounts():
    """No account_id, default path: still a web handoff — the org account
    list is never fetched (no keel_accounts_list, no /v1/accounts)."""
    client = MagicMock()
    client.post.return_value = {
        "handoff_url": "https://app.usekeel.io/deploy?intent=tokQ",
        "intent_token": "tokQ",
        "suggested_config": {"sizing_usd": None, "sizing_basis": None},
    }
    tool = get("keel_live_deploy")

    with pytest.raises(HandoffRequired) as exc:
        tool.handler({"strategy_id": "strat_abc"}, _ctx(client))

    env = exc.value.to_envelope()
    assert env["blocked_action"] == "live_deploy"
    assert env["action_url"] == "https://app.usekeel.io/deploy?intent=tokQ"
    client.get.assert_not_called()


def test_live_deploy_default_mint_unavailable_falls_back_to_deploy_url():
    """Mint yields no link (older API / missing scope) → the owned
    /deploy/{id} entry path is the fallback; resume points at monitoring."""
    client = MagicMock()
    client.post.return_value = {}  # no handoff_url → mint returns None
    tool = get("keel_live_deploy")

    with pytest.raises(HandoffRequired) as exc:
        tool.handler({"strategy_id": "strat_abc"}, _ctx(client))

    env = exc.value.to_envelope()
    assert env["action_url"] == "https://app.usekeel.io/deploy/strat_abc"
    assert "token" not in env["resume"]
    assert env["resume"]["verify_call"]["tool"] == "keel_live_monitor"


def test_live_deploy_intent_poll_works_regardless_of_direct():
    """The handoff-resume status poll (intent_token + preview) runs on the
    default surface — it's how the agent observes handoff completion."""
    client = MagicMock()
    client.post.return_value = {
        "status": "completed",
        "strategy_id": "strat_abc",
        "deployment_id": "dep_77",
        "deployment_status": "LIVE",
    }
    tool = get("keel_live_deploy")

    result = tool.handler({"strategy_id": "strat_abc", "intent_token": "tokP"}, _ctx(client))

    env = result.to_envelope()
    assert env["handoff_state"]["status"] == "completed"
    assert env["hero_url"] == "https://app.usekeel.io/live/dep_77"
    client.post.assert_called_once_with(
        "/v1/deployments/deploy-intents/status", json={"intent_token": "tokP"}
    )


def test_live_deploy_description_states_both_ways():
    text = get("keel_live_deploy").description
    for said in ("action_url", "WEB APP", "confirmation_token", "real orders", "live scope"):
        assert said in text, said


@pytest.mark.parametrize("value", [None, "1", "0"])
def test_live_deploy_the_old_env_switch_decides_nothing(tmp_path, monkeypatch, value):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.chdir(tmp_path)
    if value is None:
        monkeypatch.delenv("KEEL_ALLOW_DIRECT_DEPLOY", raising=False)
    else:
        monkeypatch.setenv("KEEL_ALLOW_DIRECT_DEPLOY", value)
    assert _deploy(live_server(), direct=True)["confirmation_token"] == "ct_1"


def test_live_deploy_cli_asks_before_a_start_and_not_before_a_preview():
    from keel.tools.outcomes._cli_adapter import _requires_cli_confirmation

    tool = get("keel_live_deploy")
    assert _requires_cli_confirmation(tool, {"direct": True, "preview": False})
    assert not _requires_cli_confirmation(tool, {"direct": True, "preview": True})
    assert not _requires_cli_confirmation(tool, {})


# ─── keel_live_monitor ──────────────────────────────────────────────────


def test_live_monitor_overview_returns_metadata():
    client = MagicMock()
    client.get.return_value = {
        "deployment_id": "dep_42",
        "strategy_id": "strat_abc",
        "status": "active",
    }
    tool = get("keel_live_monitor")

    result = tool.handler({"deployment_id": "dep_42"}, _ctx(client))

    # The overview row first; the card's stats + equity enrichment ride
    # behind it (Q-1505) and never replace it.
    # The detail read is the owner visit: no header (S06 §3.5.1, R-61); the
    # enrichment reads carry the agent-telemetry marker.
    assert client.get.call_args_list[0] == call("/v1/deployments/dep_42")
    assert [c.kwargs for c in client.get.call_args_list[1:]] == [
        {"headers": TELEMETRY},
        {"headers": TELEMETRY},
        {"headers": TELEMETRY, "limit": 1},
    ]
    assert [c.args[0] for c in client.get.call_args_list] == [
        "/v1/deployments/dep_42",
        "/v1/deployments/dep_42/stats",
        "/v1/deployments/dep_42/equity",
        # The newest run, for the overview's `last_run` sentence (doc 14 R5).
        "/v1/deployments/dep_42/executions",
    ]
    env = result.to_envelope()
    assert env["run_id"] == "dep_42"
    assert env["view"] == "overview"
    assert env["hero_url"] == "https://app.usekeel.io/live/dep_42?tab=overview"
    assert env["freshness"]["source"] == "keel_backend_records"
    assert env["freshness"]["mode"] == "recorded_state"
    assert env["freshness"]["realtime"] is False
    assert env["data"]["status"] == "active"


def test_live_monitor_overview_carries_stats_and_compact_curve():
    """The live card draws from the envelope alone (Q-1505): overview
    ships the stats slice verbatim and the equity series compacted to
    [[timestamp, equity, twr_pct], ...] — values copied, never
    recomputed, first and last points always kept."""
    from keel.tools.outcomes.live_monitor import _CURVE_MAX_POINTS

    n = 1000
    points = [
        {
            "timestamp": f"2026-06-{1 + (i % 28):02d}T00:00:00Z",
            "equity": 1000.0 + i,
            "twr_pct": i / 10,
        }
        for i in range(n)
    ]

    def _get(path, **params):
        if path.endswith("/stats"):
            return {"net_pnl": 123.4, "sharpe": 1.2}
        if path.endswith("/equity"):
            return {"points": points, "baseline_value": 1000.0, "current_value": 1999.0}
        return {"deployment_id": "dep_42", "name": "mom", "status": "active"}

    client = MagicMock()
    client.get.side_effect = _get
    env = get("keel_live_monitor").handler({"deployment_id": "dep_42"}, _ctx(client)).to_envelope()

    assert env["stats"] == {"net_pnl": 123.4, "sharpe": 1.2}
    curve = env["curve"]
    assert len(curve["points"]) == _CURVE_MAX_POINTS
    assert curve["points"][0] == ["2026-06-01T00:00:00Z", 1000.0, 0.0]
    assert curve["points"][-1] == [points[-1]["timestamp"], 1999.0, 99.9]
    assert curve["source_points"] == n
    assert curve["baseline_value"] == 1000.0
    assert curve["current_value"] == 1999.0
    # Strictly increasing equity in, strictly increasing out (no reordering).
    eqs = [p[1] for p in curve["points"]]
    assert eqs == sorted(eqs)


def test_live_monitor_overview_enrichment_is_best_effort():
    """A failing stats/equity read omits the block; the overview still
    answers (the enrichment is a render nicety, never a gate)."""

    def _get(path, **params):
        if path.endswith("/stats") or path.endswith("/equity"):
            raise KeelError("boom", error_code="upstream")
        return {"deployment_id": "dep_42", "status": "active"}

    client = MagicMock()
    client.get.side_effect = _get
    # A real client always carries a KeelConfig; a bare MagicMock would
    # fabricate ``_config.api_url`` as a MagicMock, which the enrichment's
    # performance-contract check (b76b7dde0e) cannot parse as a URL. This
    # origin never selected the contract, so the read stays best-effort; the
    # selected-origin arm (the error propagates) is pinned with a real
    # KeelClient in test_account_performance.py.
    client._config = KeelConfig(api_key="test", api_url="https://monitor-unselected.test")
    env = get("keel_live_monitor").handler({"deployment_id": "dep_42"}, _ctx(client)).to_envelope()
    assert env["data"]["status"] == "active"
    assert "stats" not in env
    assert "curve" not in env
    assert client.get.call_count >= 3  # detail + stats + equity were all attempted


def _assert_class_read_first(client) -> None:
    """A non-overview monitor view first reads the run's detail row once, with
    the agent-telemetry marker: keel-api serves the venue block there and on
    no per-view payload (QA B1). Then exactly one read of the view."""
    import re as _re
    from unittest.mock import call as _call

    assert client.get.call_count == 2, client.get.call_args_list
    view_path = client.get.call_args_list[-1].args[0]
    detail = _re.match(r"^/v1/deployments/[^/]+", view_path).group(0)
    assert client.get.call_args_list[0] == _call(detail, headers={"X-Keel-Agent-Telemetry": "1"})


def test_live_monitor_non_overview_views_do_not_enrich():
    client = MagicMock()
    client.get.return_value = {"points": []}
    get("keel_live_monitor").handler({"deployment_id": "dep_42", "view": "equity"}, _ctx(client))
    _assert_class_read_first(client)
    client.get.assert_called_with("/v1/deployments/dep_42/equity", headers=TELEMETRY)


def test_live_monitor_positions_view():
    client = MagicMock()
    client.get.return_value = {"account_value": 1000.0, "perp_positions": []}
    tool = get("keel_live_monitor")

    result = tool.handler({"deployment_id": "dep_42", "view": "positions"}, _ctx(client))

    _assert_class_read_first(client)
    client.get.assert_called_with("/v1/deployments/dep_42/positions", headers=TELEMETRY)
    env = result.to_envelope()
    assert env["view"] == "positions"
    assert env["hero_url"].endswith("?tab=positions")
    assert env["freshness"]["source"] == "hyperliquid_exchange"
    assert env["freshness"]["mode"] == "on_demand_exchange_query"


def test_live_monitor_executions_returns_executing_snapshot_without_polling():
    """EXECUTING is data, not a failure or a reason to wait for terminal state."""
    client = MagicMock()
    client.get.return_value = [
        {
            "execution_run_id": "exec_engine_123",
            "execution_status": "EXECUTING",
            "started_at": "2026-07-21T12:00:00Z",
            "ended_at": None,
        }
    ]
    tool = get("keel_live_monitor")

    result = tool.handler(
        {"deployment_id": "dep_42", "view": "executions", "limit": 25},
        _ctx(client),
    )

    _assert_class_read_first(client)
    client.get.assert_called_with("/v1/deployments/dep_42/executions", headers=TELEMETRY, limit=25)
    env = result.to_envelope()
    assert env["view"] == "executions"
    assert env["data"][0]["execution_status"] == "EXECUTING"
    assert env["data"][0]["ended_at"] is None


def test_live_monitor_trades_view_with_filters():
    client = MagicMock()
    client.get.return_value = {"items": [], "next_cursor": None}
    tool = get("keel_live_monitor")

    result = tool.handler(
        {
            "deployment_id": "dep_42",
            "view": "trades",
            "limit": 25,
            "symbol": "HYPE",
            "side": "BUY",
            "sort_by": "notional",
            "sort_dir": "desc",
        },
        _ctx(client),
    )

    _assert_class_read_first(client)
    client.get.assert_called_with(
        "/v1/deployments/dep_42/trades",
        headers=TELEMETRY,
        limit=25,
        symbol="HYPE",
        side="BUY",
        sort_by="notional",
        sort_dir="desc",
    )
    env = result.to_envelope()
    assert env["view"] == "trades"


def test_live_monitor_portfolio_ignores_deployment_id():
    client = MagicMock()
    client.get.return_value = {"deployments": []}
    tool = get("keel_live_monitor")

    result = tool.handler({"deployment_id": "all"}, _ctx(client))

    # The summary names its class (paper-trading-v2 S06 §3.5.5, R-71;
    # M2-sdk-portfolio-real), and the full profile reads the practice summary
    # second for the paper section (M8-portfolio-paper, AC-06-12): the reads
    # changed, the output did not (an empty practice summary adds nothing).
    assert client.get.call_args_list == [
        call("/v1/deployments/portfolio/summary", headers=TELEMETRY, capital_class="real"),
        call("/v1/deployments/portfolio/summary", headers=TELEMETRY, capital_class="practice"),
    ]
    assert "paper" not in result.to_envelope()
    env = result.to_envelope()
    assert env["view"] == "portfolio"
    assert env.get("run_id") is None
    assert env["freshness"]["source"] == "keel_snapshot_store"
    assert "lag" in env["freshness"]["note"]


def test_live_monitor_bare_call_returns_portfolio():
    """Called with no args, the tool returns the portfolio summary —
    matches the agent's intuition for 'how are my live deployments
    doing?'. v0.5.4-fix: schema previously required `deployment_id`,
    forcing the agent to ask 'which one?' even though the handler
    already supported the bare case."""
    client = MagicMock()
    client.get.return_value = {"deployments": []}
    tool = get("keel_live_monitor")

    result = tool.handler({}, _ctx(client))

    # The summary names its class (paper-trading-v2 S06 §3.5.5, R-71;
    # M2-sdk-portfolio-real), and the full profile reads the practice summary
    # second for the paper section (M8-portfolio-paper, AC-06-12): the reads
    # changed, the output did not (an empty practice summary adds nothing).
    assert client.get.call_args_list == [
        call("/v1/deployments/portfolio/summary", headers=TELEMETRY, capital_class="real"),
        call("/v1/deployments/portfolio/summary", headers=TELEMETRY, capital_class="practice"),
    ]
    assert "paper" not in result.to_envelope()
    env = result.to_envelope()
    assert env["view"] == "portfolio"


def test_live_monitor_schema_does_not_require_deployment_id():
    """Schema mirrors the handler's bare-call support."""
    tool = get("keel_live_monitor")
    assert "deployment_id" not in tool.input_schema["required"]


# ─── keel_live_control ──────────────────────────────────────────────────


def _arm_for_test(tmp_path, monkeypatch, account_id: str = "acct_x") -> None:
    """Arm live trading in a tmp HOME so live_control's arming gate passes."""
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.chdir(tmp_path)
    from keel.permissions import write_arm

    write_arm(account_id=account_id)


def test_live_control_pause_calls_correct_endpoint(tmp_path, monkeypatch):
    _arm_for_test(tmp_path, monkeypatch)
    client = MagicMock()
    client.post.return_value = {"status": "paused"}
    tool = get("keel_live_control")

    result = tool.handler({"deployment_id": "dep_42", "action": "pause"}, _ctx(client))

    client.post.assert_called_once_with("/v1/deployments/dep_42/pause")
    env = result.to_envelope()
    assert env["run_id"] == "dep_42"
    assert env["action"] == "pause"
    assert env["new_state"] == "paused"
    assert env["hero_url"] == "https://app.usekeel.io/live/dep_42"


def test_live_control_stop_uses_delete(tmp_path, monkeypatch):
    _arm_for_test(tmp_path, monkeypatch)
    client = MagicMock()
    client.delete.return_value = None
    tool = get("keel_live_control")

    tool.handler({"deployment_id": "dep_42", "action": "stop"}, _ctx(client))

    client.delete.assert_called_once_with("/v1/deployments/dep_42")
    client.post.assert_not_called()


def _stop(client: MagicMock) -> dict:
    env = (
        get("keel_live_control")
        .handler({"deployment_id": "dep_42", "action": "stop"}, _ctx(client))
        .to_envelope()
    )
    client.delete.assert_called_once_with("/v1/deployments/dep_42")
    return env["after_stop"]


def _left(positions, orders) -> MagicMock:
    client = MagicMock()

    def read(path, **_):
        answer = positions if path.endswith("/positions") else orders
        if isinstance(answer, Exception):
            raise answer
        return answer

    client.get.side_effect = read
    return client


def test_live_control_stop_reports_positions_and_open_orders_apart(tmp_path, monkeypatch):
    _arm_for_test(tmp_path, monkeypatch)
    held = [{"symbol": "BTC", "size": 0.1}]
    orders = [{"order_id": s, "status": s} for s in ("FILLED", "SUBMITTED", "CANCELED", "NEW_ONE")]
    left = _stop(_left({"perp_positions": held, "spot_balances": [{"coin": "USDC"}]}, orders))
    assert left["positions"] == held
    # A state this version does not know counts as not finished.
    assert [o["status"] for o in left["open_orders"]] == ["SUBMITTED", "NEW_ONE"]
    assert "holds 1 position" in left["note"] and "closes nothing" in left["note"]
    flat = _stop(_left({"perp_positions": []}, []))
    assert (flat["positions"], flat["open_orders"]) == ([], [])
    assert flat["note"] == "Trading stopped. The account holds no position."


def test_live_control_stop_never_reads_an_unread_account_as_flat(tmp_path, monkeypatch):
    _arm_for_test(tmp_path, monkeypatch)
    down = KeelError("down", error_code="server_error")
    left = _stop(_left(down, down))
    assert left["positions"] is None and left["open_orders"] is None
    assert "server_error" in left["positions_unread"] and left["open_orders_unread"]
    assert "could not be read" in left["note"]


@pytest.mark.parametrize("action", ["resume", "trigger"])
def test_live_control_keeps_the_owners_limit_refusal(tmp_path, monkeypatch, action):
    _arm_for_test(tmp_path, monkeypatch)
    client = MagicMock()
    client.post.side_effect = refusal("live_limit_exceeded", "Above your limit.")
    with pytest.raises(KeelError) as exc:
        get("keel_live_control").handler(
            {"deployment_id": "dep_42", "action": action}, _ctx(client)
        )
    assert not isinstance(exc.value, HandoffRequired)
    assert (exc.value.error_code, str(exc.value)) == ("live_limit_exceeded", "Above your limit.")


def test_live_control_invalid_action_raises_ValidationError():
    client = MagicMock()
    tool = get("keel_live_control")

    with pytest.raises(ValidationError):
        tool.handler({"deployment_id": "dep_42", "action": "obliterate"}, _ctx(client))

    client.post.assert_not_called()
    client.delete.assert_not_called()


# ─── Registration sanity ────────────────────────────────────────────────


def test_live_tools_registered_with_correct_toolset_and_hints():
    deploy = get("keel_live_deploy")
    monitor = get("keel_live_monitor")
    control = get("keel_live_control")

    assert monitor.toolset == "live-read"
    for tool in (deploy, control):
        assert tool.toolset == "live-write"

    # Destructive tools
    assert deploy.annotations["destructiveHint"] is True
    assert deploy.confirm_in_cli is True
    assert "confirmation_token" in deploy.input_schema["properties"]
    assert control.annotations["destructiveHint"] is True
    assert control.confirm_in_cli is True

    # Read-only tool
    assert monitor.annotations["readOnlyHint"] is True
    assert monitor.annotations["destructiveHint"] is False

    # The CLI-only write tools keep the canonical "Do NOT" guard clause;
    # the listed monitor states its neighbours as facts (Q-1804 — an
    # imperative routing clause reads as injection on ChatGPT).
    for tool in (deploy, control):
        assert "Do NOT use" in tool.description
    for text in (monitor.description, monitor.listed_description):
        assert "Do NOT" not in text
    assert "`keel_live_control`" in monitor.description
    assert "`keel_app_link`" in monitor.listed_description


# ─── quota visibility pass-through (spec 04 R5) ──────────────────────────


def test_live_deploy_passes_through_remaining_when_present(tmp_path, monkeypatch):
    """A sub-20% `remaining` block on the deploy response surfaces top-level."""
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.chdir(tmp_path)
    from keel.permissions import write_arm

    write_arm(account_id="acct_1")

    deployed = {"deployment_id": "dep_low", "status": "LIVE", "remaining": {"live_slots": 0}}
    client = live_server({DEPLOY: deployed})
    tool = get("keel_live_deploy")
    token = tool.handler(
        {"strategy_id": "strat_abc", "account_id": "acct_1", "preview": True, "direct": True},
        _ctx(client),
    ).to_envelope()["confirmation_token"]
    env = tool.handler(
        {
            "strategy_id": "strat_abc",
            "account_id": "acct_1",
            "preview": False,
            "direct": True,
            "confirmation_token": token,
        },
        _ctx(client),
    ).to_envelope()
    assert env["remaining"] == {"live_slots": 0}
    assert env["deployment"]["remaining"] == {"live_slots": 0}


def test_live_deploy_omits_remaining_when_absent(tmp_path, monkeypatch):
    """No `remaining` on the deploy response → no top-level envelope field."""
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.chdir(tmp_path)
    from keel.permissions import write_arm

    write_arm(account_id="acct_1")

    client = live_server({DEPLOY: {"deployment_id": "dep_ok", "status": "LIVE"}})
    tool = get("keel_live_deploy")
    token = tool.handler(
        {"strategy_id": "strat_abc", "account_id": "acct_1", "preview": True, "direct": True},
        _ctx(client),
    ).to_envelope()["confirmation_token"]
    env = tool.handler(
        {
            "strategy_id": "strat_abc",
            "account_id": "acct_1",
            "preview": False,
            "direct": True,
            "confirmation_token": token,
        },
        _ctx(client),
    ).to_envelope()
    assert "remaining" not in env
