"""Which credential a process acts with: one, named, never tried in turn."""

from __future__ import annotations

import json

import httpx
import pytest
import respx
from click.testing import CliRunner
from keel.auth import clear_credentials, credential_view, get_status, use_owner
from keel.cli.main import cli
from keel.client import KeelClient
from keel.config import load_config, load_file_config, save_config
from keel.errors import AuthError, UsageError
from keel.signer import use_signer
from keel.token_store import store_oauth_tokens, store_wallet_session

from ._wallet_fakes import API, TOKEN, WALLET_ENV, FakeKeel, StubWallet, stored_session


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for name in WALLET_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("KEEL_API_URL", API)
    yield
    use_signer(None)


@pytest.fixture
def keel():
    with respx.mock(assert_all_called=False) as router:
        yield FakeKeel(router)


def _login():
    store_oauth_tokens(access_token="acct", refresh_token="r", expires_in=3600, api_url=API)


def _used(keel) -> str:
    keel.script = [httpx.Response(200, json={})]
    KeelClient().get("/v1/me")
    return keel.requests[-1].headers["authorization"]


def test_the_only_credential_is_used(keel):
    _login()
    assert _used(keel) == "Bearer acct"
    clear_credentials()
    store_wallet_session(stored_session())
    assert _used(keel) == f"Bearer {TOKEN}"


@pytest.mark.parametrize("account", ["login", "env key"])
def test_both_with_no_choice_is_an_error_and_sends_nothing(keel, monkeypatch, account):
    if account == "login":
        _login()
    else:
        monkeypatch.setenv("KEEL_API_KEY", "acct")
    use_signer(StubWallet().signer)
    for call in (lambda c: c.get("/v1/me"), lambda c: c.post("/v1/backtests", json={})):
        with pytest.raises(AuthError) as caught:
            call(KeelClient())
        assert caught.value.error_code == "owner_choice_required"
        for way in ("keel auth use account", "keel auth use wallet", "KEEL_OWNER=account"):
            assert way in caught.value.suggestion
        assert caught.value.recovery_tool is None
    assert keel.requests == []


@pytest.mark.parametrize("account", ["login", "env key"])
def test_a_named_owner_decides(keel, monkeypatch, account):
    if account == "login":
        _login()
    else:
        monkeypatch.setenv("KEEL_API_KEY", "acct")
    store_wallet_session(stored_session())
    use_signer(StubWallet().signer)
    monkeypatch.setenv("KEEL_OWNER", "account")
    assert _used(keel) == "Bearer acct"
    monkeypatch.setenv("KEEL_OWNER", "wallet")
    assert _used(keel) == f"Bearer {TOKEN}"
    assert load_config().refresh_token is None


def test_the_environment_overrides_the_file(monkeypatch):
    _login()
    store_wallet_session(stored_session())
    use_owner("wallet")
    assert load_config().selected_owner == "wallet"
    monkeypatch.setenv("KEEL_OWNER", "account")
    config = load_config()
    assert (config.selected_owner, config.selected_by, config.api_key) == (
        "account",
        "KEEL_OWNER",
        "acct",
    )


def test_a_failed_owner_is_not_replaced_by_the_other(keel, monkeypatch):
    _login()
    monkeypatch.setenv("KEEL_OWNER", "wallet")
    with pytest.raises(AuthError) as caught:
        KeelClient().get("/v1/me")
    assert caught.value.error_code == "wallet_not_configured" and keel.requests == []


def _anonymous_workspace():
    _login()
    config = load_file_config()
    config.anon_org_id = "org_anon"
    save_config(config)


def test_status_leaves_the_owner_choice_to_the_view_that_says_it():
    from keel.tools.outcomes._cli_adapter import signed_out_lead

    signed_out = {"authenticated": False, "credential": {}}
    assert signed_out_lead("keel_account_status", signed_out)[0].startswith("Not signed in")
    choice = {"authenticated": False, "credential": {"choice_required": True, "choose": "x"}}
    assert signed_out_lead("keel_account_status", choice) is None


def test_an_anonymous_workspace_is_no_account_to_choose_beside_a_wallet(keel, monkeypatch):
    _anonymous_workspace()
    assert load_config().selected_owner == "account"  # alone, it is still what this process uses
    store_wallet_session(stored_session())
    use_signer(StubWallet().signer)
    assert _used(keel) == f"Bearer {TOKEN}"
    assert "anonymous workspace" in load_config().selected_by
    # Nothing of it is lost: its tokens stay in the file, and naming the account reaches it.
    assert (load_file_config().api_key, load_file_config().anon_org_id) == ("acct", "org_anon")
    monkeypatch.setenv("KEEL_OWNER", "account")
    assert _used(keel) == "Bearer acct"


def test_a_misspelt_choice_is_refused(monkeypatch):
    monkeypatch.setenv("KEEL_OWNER", "walet")
    with pytest.raises(UsageError, match="KEEL_OWNER must be account or wallet"):
        load_config()


def test_selecting_an_owner_never_rewrites_the_stored_login(keel, monkeypatch):
    _login()
    use_signer(StubWallet().signer)
    monkeypatch.setenv("KEEL_OWNER", "wallet")
    keel.script = [httpx.Response(200, json={})]
    KeelClient().get("/v1/me")
    stored = load_file_config()
    assert (stored.api_key, stored.refresh_token) == ("acct", "r")


# ── status ───────────────────────────────────────────────────────────────────


def test_status_with_no_choice_answers_locally(keel):
    _login()
    use_signer(StubWallet().signer)
    status = get_status()
    assert status["authenticated"] is False and status["credential"]["choice_required"] is True
    assert status["credential"]["wallet"]["address"] == "0xe239…5BC6"
    assert keel.requests == []


def test_a_status_never_signs(keel):
    wallet = StubWallet()
    use_signer(wallet.signer)
    status = get_status()
    assert status["credential_source"] == "wallet" and status["credential"]["owner"] == "wallet"
    assert wallet.messages == [] and keel.requests == []


def test_status_of_a_signed_in_wallet(keel):
    store_wallet_session(stored_session())
    use_signer(StubWallet().signer)
    keel.script = [httpx.Response(200, json={"principal": {"id": "prn_w"}, "org": None})]
    status = get_status()
    assert status["credential"]["wallet"]["signed_in"] is True
    assert "entitlements" not in status and TOKEN not in str(status)


def test_the_account_view_is_unchanged_without_a_wallet():
    _login()
    view = credential_view()
    assert (view["owner"], view["credential_source"], view["wallet"]) == (
        "account",
        "stored login",
        None,
    )


# ── the commands ─────────────────────────────────────────────────────────────


def _run(*args):
    return CliRunner().invoke(cli, ["--format", "json", "auth", *args])


def test_auth_wallet_signs_in_and_says_how_to_select_it(keel):
    _login()
    use_signer(StubWallet().signer)
    result = _run("wallet")
    assert result.exit_code == 0, result.output
    assert "0xe239" in result.output and "keel auth use wallet" in result.output
    assert TOKEN not in result.output
    assert _run("use", "wallet").exit_code == 0
    assert load_config().api_key == TOKEN


def test_auth_wallet_without_a_wallet_names_the_setting():
    result = _run("wallet")
    assert result.exit_code == 4 and "KEEL_WALLET_KEY_FILE" in result.output


def test_auth_status_shows_the_owner_and_the_masked_wallet(keel):
    _login()
    use_signer(StubWallet().signer)
    result = _run("status")
    assert result.exit_code == 0, result.output
    assert "choice_required" in result.output and "0xe239…5BC6" in result.output.encode().decode(
        "unicode_escape" if "\\u2026" in result.output else "utf-8"
    )


def test_logout_clears_both():
    _login()
    store_wallet_session(stored_session())
    with respx.mock:
        respx.post(f"{API}/v1/auth/oauth/revoke").respond(200)
        assert _run("logout").exit_code == 0
    stored = load_file_config()
    assert stored.api_key is None and stored.wallet_session is None


def _human(*args):
    return CliRunner().invoke(cli, ["--format", "human", *args]).output


def test_at_a_prompt_the_choice_is_said_with_its_commands(keel):
    _login()
    use_signer(StubWallet().signer)
    for said in (_human("auth", "whoami"), _human("auth", "status"), _human("status")):
        assert "keel auth use account" in said and "keel auth use wallet" in said
        assert "Not signed in" not in said
    assert keel.requests == []


def test_at_a_prompt_a_refusal_with_no_tool_still_says_what_to_do():
    said = _human("auth", "wallet")
    assert "KEEL_WALLET_KEY_FILE" in said and "selected" not in said


def test_auth_status_at_a_prompt_is_a_few_lines(keel):
    _login()
    keel.script = [
        httpx.Response(200, json={"org": {"id": "org_a", "name": "Desk", "plan": "free"}}),
        httpx.Response(200, json={"balances": [{"unit": "backtest_runs"}]}),
    ]
    said = _human("auth", "status")
    assert "Signed in with your Keel account: Desk (free plan)." in said and "stored login" in said
    assert len(said.splitlines()) < 6 and "backtest_runs" not in said


def test_a_login_beside_a_wallet_says_how_later_commands_use_it(keel):
    from keel.cli.commands.auth import _login_summary

    _login()
    assert not any("auth use" in line for line in _login_summary({})["next"])
    use_signer(StubWallet().signer)
    assert _login_summary({})["next"][0].startswith("keel auth use account")
    use_owner("account")
    assert not any("auth use" in line for line in _login_summary({})["next"])


def test_auth_wallet_says_its_workspace_and_whether_it_exists_yet(keel):
    use_signer(StubWallet().signer)
    said = json.loads(_run("wallet").output)
    said = said.get("result", said)
    assert (said["org_id"], said["org_created"]) == ("org_w", False)


@pytest.mark.parametrize("limit", [None, "2.50"])
@pytest.mark.parametrize("server", ["today", "older"])
def test_status_of_a_wallet_says_it_pays_per_run_and_no_quota(keel, monkeypatch, limit, server):
    """An older server still lists a wallet's metered units at zero."""
    if limit:
        monkeypatch.setenv("KEEL_X402_MAX_USD", limit)
    store_wallet_session(stored_session())
    use_signer(StubWallet().signer)
    cap = {"unit": "live_strategies_max", "granted": 20, "spent": 0, "available": 20}
    zero = {"unit": "backtest_runs", "granted": 0, "spent": 0, "available": 0}
    me = {"principal": {"id": "prn_w"}, "org": {"id": "org_w", "name": "Wallet", "plan": "wallet"}}
    keel.script = [
        httpx.Response(200, json=me),
        httpx.Response(200, json={"balances": [cap, *([zero] if server == "older" else [])]}),
    ]
    from keel.tools.outcomes import OUTCOMES, _bootstrap
    from keel.tools.outcomes._base import ToolContext

    _bootstrap()
    body = OUTCOMES["keel_account_status"].handler(
        {}, ToolContext(is_tty=False, app_url="https://app.usekeel.io")
    )
    body = body.to_envelope()
    said = body["view"]["markdown"]
    assert "This wallet pays for each run; it has no plan allowance." in said
    assert f"One call may cost at most ${limit or '1.00'} (KEEL_X402_MAX_USD)." in said
    assert "backtest runs left" not in said and "0 of 0" not in said and "wallet plan" not in said
    assert [e["unit"] for e in body["entitlements"]["summary"]] == ["live_strategies_max"]
