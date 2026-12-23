"""Anonymous workspaces: none is ever started; one that is stored still works and can be claimed (spec 05 R3/R4).

- config marker round-trip + logout clearing;
- a call with no credential is refused with the ways to sign in, on every CLI command, and sends nothing to
  ``/v1/auth/anonymous`` (the start is retired, agentic-finance 2026-12-22);
- auto-claim on `keel auth login` (browser + --key paths) including the
  expired-workspace degradation.

SEED (reversed by edit): in ``KeelClient._require_auth``, post to ``/v1/auth/anonymous`` before the refusal. Both
``test_no_command_starts_an_anonymous_workspace`` and ``test_the_sdk_names_no_anonymous_start_route`` red.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import click
import httpx
import keel
import keel.surface as surface_mod
import pytest
import respx
from click.testing import CliRunner
from keel.anon import (
    is_anon,
    maybe_claim_after_login,
)
from keel.client import KeelClient
from keel.config import KeelConfig, load_config, save_config
from keel.errors import AuthError


API = "https://api.test.io"


@pytest.fixture(autouse=True)
def _reset_surface(monkeypatch):
    monkeypatch.setattr(surface_mod, "_SURFACE", None)


@pytest.fixture
def cli_surface(monkeypatch):
    monkeypatch.setattr(surface_mod, "_SURFACE", "cli")


class TestConfigMarker:
    def test_round_trip(self):
        save_config(KeelConfig(api_key="tok", anon_org_id="org_anon_1"))
        loaded = load_config()
        assert loaded.anon_org_id == "org_anon_1"
        assert is_anon(loaded) is True

    def test_logout_clears_marker(self):
        from keel.token_store import clear_oauth_tokens

        save_config(KeelConfig(api_key="tok", anon_org_id="org_anon_1"))
        clear_oauth_tokens()
        assert load_config().anon_org_id is None

    def test_is_anon_false_without_key(self):
        save_config(KeelConfig(api_key=None, anon_org_id="org_anon_1"))
        assert is_anon() is False


def _leaves(group: click.Group, path: tuple[str, ...] = ()):
    for name, command in group.commands.items():
        if isinstance(command, click.Group):
            yield from _leaves(command, (*path, name))
        else:
            yield (*path, name), command


def _required_args(command: click.Command) -> list[str]:
    """A value for each argument and option the command insists on."""
    out: list[str] = []
    for param in command.params:
        if not param.required:
            continue
        if isinstance(param.type, click.Choice):
            value = str(param.type.choices[0])
        elif isinstance(param.type, (click.types.IntParamType, click.types.FloatParamType)):
            value = "1"
        else:
            value = "x"
        out += [value] if isinstance(param, click.Argument) else [param.opts[0], value]
    return out


#: They wait for a person or serve until stopped.
_NOT_WALKED = {("login",), ("auth", "login"), ("mcp", "serve")}


class TestNoCredential:
    @pytest.fixture
    def sent(self, monkeypatch, tmp_path):
        """Every HTTP request, answered 503 before it leaves; no browser and no other program opens."""
        requests: list[str] = []

        def answer(_self, request):
            requests.append(f"{request.method} {request.url.path}")
            return httpx.Response(503, json={"detail": "down"}, request=request)

        def no_program(*_args, **_kwargs):
            raise FileNotFoundError("no program starts in this test")

        monkeypatch.setattr(httpx.HTTPTransport, "handle_request", answer)
        monkeypatch.setattr("webbrowser.open", lambda *_a, **_k: False)
        monkeypatch.setattr("subprocess.Popen", no_program)
        monkeypatch.setattr("time.sleep", lambda _s: None)
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.chdir(tmp_path)
        for name in ("KEEL_WALLET_KEY", "KEEL_WALLET_KEY_FILE", "KEEL_OWNER", "KEEL_CONNECTOR_KEY"):
            monkeypatch.delenv(name, raising=False)
        # What turned the retired start on everywhere: it is read by nothing now.
        monkeypatch.setenv("KEEL_ANON_AUTO", "1")
        return requests

    def test_no_command_starts_an_anonymous_workspace(self, sent):
        from keel.cli.main import cli

        walked, refused = 0, 0
        for path, command in _leaves(cli):
            if path in _NOT_WALKED:
                continue
            result = CliRunner().invoke(
                cli, ["--format", "json", *path, *_required_args(command)], input=""
            )
            walked += 1
            refused += "keel auth login --pair" in result.output and result.exit_code == 4
            assert load_config().api_key is None, path
        assert not [r for r in sent if "anonymous" in r]
        # Not vacuous: the tree is whole, and most of it needs an owner and says how to become one.
        assert walked > 80 and refused > 40, (walked, refused)

    def test_the_sdk_names_no_anonymous_start_route(self):
        files = [p for p in Path(keel.__file__).parent.rglob("*.py")]
        assert len(files) > 100
        assert [p.name for p in files if "/v1/auth/anonymous" in p.read_text()] == []

    @pytest.mark.parametrize("surface", ["cli", "sdk"])
    def test_the_refusal_names_every_way_to_sign_in(self, sent, monkeypatch, surface):
        monkeypatch.setattr(surface_mod, "_SURFACE", surface)
        client = KeelClient(config=KeelConfig(api_url=API))
        with pytest.raises(AuthError) as caught:
            client.get("/v1/strategies")
        client.close()
        said = str(caught.value)
        for way in ("`keel auth login`", "--pair", "--key", "keel auth wallet"):
            assert way in said
        assert "keel doctor" in caught.value.suggestion
        # The MCP tool is named only where one could be called.
        assert ("keel_auth_login" in said) is (surface != "cli")
        assert sent == []

    @respx.mock
    def test_a_stored_anonymous_workspace_still_works(self, cli_surface):
        target = respx.get(f"{API}/v1/strategies").mock(
            return_value=httpx.Response(200, json={"data": []})
        )
        save_config(KeelConfig(api_key="stored_anon", anon_org_id="org_anon_1", api_url=API))
        client = KeelClient()
        client.get("/v1/strategies")
        client.close()
        assert target.calls.last.request.headers["authorization"] == "Bearer stored_anon"


def _mock_cl8_lists(*, account_strategies=0, anon_strategies=1, anon_backtests=0):
    """Spec 09 CL-8: maybe_claim_after_login now reads the anon workspace
    counts (anon bearer) and the account's has-work signal (real bearer)
    before claiming. Empty account → the original silent-claim path."""

    def strategies(request):
        if request.headers.get("authorization") == "Bearer fresh_anon_access" or (
            request.headers.get("authorization") == "Bearer fresh_anon"
        ):
            return httpx.Response(
                200, json={"data": [{"id": f"s{i}"} for i in range(anon_strategies)]}
            )
        return httpx.Response(
            200, json={"data": [{"id": f"a{i}"} for i in range(account_strategies)]}
        )

    respx.get(f"{API}/v1/strategies").mock(side_effect=strategies)
    respx.get(f"{API}/v1/backtests").mock(
        return_value=httpx.Response(
            200, json={"data": [{"id": f"b{i}"} for i in range(anon_backtests)]}
        )
    )


class TestAutoClaim:
    @respx.mock
    def test_claim_after_login_reowns_and_clears_marker(self, capsys):
        prior = KeelConfig(
            api_key="anon_access",
            api_url=API,
            refresh_token="krt_anon_refresh",
            anon_org_id="org_anon_1",
        )
        # Post-login state: real tokens, marker still present.
        save_config(
            KeelConfig(
                api_key="real_access",
                api_url=API,
                refresh_token="krt_real",
                anon_org_id="org_anon_1",
            )
        )
        respx.post(f"{API}/v1/auth/oauth/refresh").mock(
            return_value=httpx.Response(
                200,
                json={
                    "access_token": "fresh_anon_access",
                    "refresh_token": "krt_rotated",
                    "expires_in": 3600,
                },
            )
        )
        claim = respx.post(f"{API}/v1/orgs/claim").mock(
            return_value=httpx.Response(
                200,
                json={
                    "org_id": "org_anon_1",
                    "plan": "free",
                    "already_claimed": False,
                    "message": "Workspace claimed.",
                },
            )
        )
        _mock_cl8_lists()
        result = maybe_claim_after_login(prior)
        assert result["plan"] == "free"
        # The claim used the NEW credentials + the FRESH anon token.
        req = claim.calls.last.request
        assert req.headers["authorization"] == "Bearer real_access"
        assert b"fresh_anon_access" in req.content
        assert load_config().anon_org_id is None
        assert "claimed" in capsys.readouterr().err.lower()

    @respx.mock
    def test_expired_anon_org_degrades_to_notice(self, capsys):
        prior = KeelConfig(
            api_key="anon_access",
            api_url=API,
            refresh_token="krt_anon_refresh",
            anon_org_id="org_anon_1",
        )
        save_config(KeelConfig(api_key="real_access", api_url=API, anon_org_id="org_anon_1"))
        respx.post(f"{API}/v1/auth/oauth/refresh").mock(
            return_value=httpx.Response(401, json={"detail": "expired"})
        )
        assert maybe_claim_after_login(prior) is None
        assert load_config().anon_org_id is None
        assert "could not be claimed" in capsys.readouterr().err

    def test_no_marker_is_a_noop(self):
        assert maybe_claim_after_login(KeelConfig(api_key="x", api_url=API)) is None

    @respx.mock
    def test_browser_login_wires_auto_claim(self):
        """keel auth login end-to-end: OAuth result stored, claim invoked,
        identity enriched with the claim outcome."""
        from types import SimpleNamespace

        import keel.auth as auth_mod

        save_config(
            KeelConfig(
                api_key="anon_access",
                api_url=API,
                refresh_token="krt_anon_refresh",
                anon_org_id="org_anon_1",
            )
        )
        fake_result = SimpleNamespace(
            access_token="real_access",
            refresh_token="krt_real",
            expires_in=3600,
            scope="strategy.read",
        )
        respx.post(f"{API}/v1/auth/oauth/refresh").mock(
            return_value=httpx.Response(
                200, json={"access_token": "fresh_anon", "refresh_token": "r", "expires_in": 60}
            )
        )
        respx.post(f"{API}/v1/orgs/claim").mock(
            return_value=httpx.Response(
                200,
                json={
                    "org_id": "org_anon_1",
                    "plan": "free",
                    "already_claimed": False,
                    "message": "claimed",
                },
            )
        )
        respx.get(f"{API}/v1/me").mock(
            return_value=httpx.Response(
                200, json={"principal": {"id": "prn_real"}, "org": {"plan": "free"}}
            )
        )
        _mock_cl8_lists()
        with patch.object(auth_mod, "_default_client_name", return_value="Keel CLI/test"):
            with patch("keel.browser_login.run", return_value=fake_result):
                identity = auth_mod.browser_login(api_url=API)
        assert identity["claimed_anon_org"]["plan"] == "free"
        cfg = load_config()
        assert cfg.api_key == "real_access"
        assert cfg.anon_org_id is None
