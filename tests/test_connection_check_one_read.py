"""ASQ S3: ``keel_connection_check`` reads the account once, not twice.

Its "auth" check reads ``GET /v1/me`` to name who is signed in; its "api" check then sent the same request again
to prove the API is reachable and the token fresh (about 105 ms on the hosted connector, where the server has just
checked the token too). When the first read answers, it has already proven both, so the "api" check reads that
answer. When it does not answer, the "api" check sends its own request, exactly as before.

The network is mocked and nothing above it: the real ``KeelClient`` builds the real request (the ``/v1/me`` path
and the caller's bearer), and respx counts what goes out. The checks are compared whole, so the answer is the one
the two-read code gave.

Seeded (2026-12-21, each seen red and reversed by reversing the edit):

* the old behaviour (the "api" check always sends its own request) reds both ``test_one_read_when_the_account_
  answers`` arms on the request count;
* ``identity_read`` true from the start (the "api" check never sends one) reds ``test_the_api_check_sends_its_
  own_when_the_probe_did_not_answer`` and ``test_a_refused_token_fails_both_checks_as_before``.
"""

from __future__ import annotations

import os
from contextlib import contextmanager

import httpx
import pytest
import respx
from keel.errors import KeelError
from keel.tools.outcomes import OUTCOMES, _bootstrap
from keel.tools.outcomes._base import ToolContext


_bootstrap()

API = "https://api.usekeel.io"
ME = {
    "principal": {"id": "prn_1", "display_name": "Ada"},
    "org": {"id": "org_1", "name": "Ada's desk", "plan": "trader"},
    "credential_scopes": ["*.read"],
}
_PROFILE_ENV = ("KEEL_SERVER_PROFILE", "KEEL_EXECUTION_MODE", "KEEL_TOOLSETS")


@contextmanager
def _profile(profile: str):
    saved = {k: os.environ.get(k) for k in _PROFILE_ENV}
    for k in _PROFILE_ENV:
        os.environ.pop(k, None)
    if profile == "listed":
        os.environ.update(KEEL_SERVER_PROFILE="listed")
    try:
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


@pytest.fixture
def signed_in(monkeypatch, tmp_path):
    import keel.config as _config

    cfg = tmp_path / "config.yaml"
    cfg.write_text(f"api_key: dummy_test_key\napi_url: {API}\n")
    monkeypatch.setattr(_config, "CONFIG_FILE", cfg)
    monkeypatch.delenv("KEEL_API_KEY", raising=False)


def _checks(profile: str) -> dict[str, dict]:
    """Run the tool; its checks by name (from the result, or from the failure's own payload)."""
    with _profile(profile):
        try:
            checks = (
                OUTCOMES["keel_connection_check"]
                .handler({}, ToolContext(is_tty=False))
                .extra["checks"]
            )
        except KeelError as e:
            assert e.error_code == "diagnostics_failed"
            checks = e.input["checks"]
    return {c["name"]: c for c in checks}


@pytest.mark.parametrize("profile", ["listed", "full"])
def test_one_read_when_the_account_answers(signed_in, profile):
    with respx.mock(base_url=API, assert_all_called=False) as router:
        me = router.get("/v1/me").mock(return_value=httpx.Response(200, json=ME))
        checks = _checks(profile)

    assert me.call_count == 1  # was 2
    assert me.calls[0].request.headers["Authorization"] == "Bearer dummy_test_key"
    # the answer the two-read code gave, whole
    detail = {"org_name": "Ada's desk", "plan": "trader"}
    if profile == "full":
        detail = {
            "principal_id": "prn_1",
            "org_id": "org_1",
            **detail,
            "credential_source": "stored login",
        }
    assert checks["auth"] == {"name": "auth", "ok": True, "detail": detail}
    assert checks["api"] == {"name": "api", "ok": True, "detail": API}
    assert checks["toolsets"]["ok"] is True and checks["toolsets"]["detail"]["tool_count"] > 0


def test_the_api_check_sends_its_own_when_the_probe_did_not_answer(signed_in):
    """Control: the second read is still there when the first did not answer. The probe is refused (a 403, which
    the client does not retry), the "api" check's own request then succeeds: auth fails, api passes, as with two
    reads."""
    with respx.mock(base_url=API, assert_all_called=False) as router:
        me = router.get("/v1/me").mock(
            side_effect=[
                httpx.Response(403, json={"status": 403, "code": "forbidden", "detail": "no"}),
                httpx.Response(200, json=ME),
            ]
        )
        checks = _checks("full")

    assert me.call_count == 2
    assert checks["auth"]["ok"] is False and "Failed identity probe" in checks["auth"]["detail"]
    assert checks["api"] == {"name": "api", "ok": True, "detail": API}


def test_a_refused_token_fails_both_checks_as_before(signed_in):
    with respx.mock(base_url=API, assert_all_called=False) as router:
        me = router.get("/v1/me").mock(
            return_value=httpx.Response(
                401, json={"status": 401, "code": "token_revoked", "detail": "revoked"}
            )
        )
        checks = _checks("full")

    assert me.call_count == 2  # each check asked, and each was refused
    assert checks["auth"]["ok"] is False and checks["api"]["ok"] is False
    assert f"Could not reach {API}" in checks["api"]["detail"]


def test_signed_out_reads_nothing(monkeypatch, tmp_path):
    import keel.config as _config

    monkeypatch.setattr(_config, "CONFIG_FILE", tmp_path / "absent.yaml")
    monkeypatch.delenv("KEEL_API_KEY", raising=False)
    with respx.mock(base_url=API, assert_all_called=False) as router:
        me = router.get("/v1/me").mock(return_value=httpx.Response(200, json=ME))
        checks = _checks("full")
    assert me.call_count == 0
    assert checks["auth"]["ok"] is False
    assert checks["api"] == {"name": "api", "ok": False, "detail": "Skipped — no auth available."}
