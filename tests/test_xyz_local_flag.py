"""A LOCAL surface follows its caller's xyz state (hip3-markets S00 §3.8; Q-9551).

The hosted server binds ``xyz_active`` per request from the caller's ``/v1/me``. Unbound, every surface used to read
false, so after xyz went live for every org (2026-12-12) a logged-in user of the published wheel (the CLI, a local
``keel mcp serve``, the MCPB bundle) was still told "HIP-3 markets (e.g. `xyz:AAPL`) are not supported yet, coming
soon". Now an unbound read on a local, non-listed profile asks its own caller's ``/v1/me`` (``_xyz_local``, the
mirror of ``_research_local``), cached:

- the read: ``xyz_active: true`` -> live; absent or anything else -> crypto_only; no credential -> crypto_only, and
  no request is made (it would mint an anonymous org, and the generators that render the unbound surface stay
  deterministic); a failed read -> the last good answer on disk, else crypto_only;
- the scope: the hosted server's own build and every listed-profile process stay crypto_only with no request (the
  hosted server swaps a live caller's copy in per request), and a bound value always wins;
- the surfaces: keel_strategy_compose's published description and the local server's instructions read the live
  text for an org xyz is active for, HEAD's bytes otherwise.

The bundled claims document names xyz (``supported_builder_dexes``), so ``live`` is reachable from it.

Seeded red 2026-12-12 (each reverted by reversing the edit, the file green after each): ``active_from_me``
answering true for any dict reds the org-without-xyz arm and the instructions arm (the org-with-xyz arm, their
control, stays green); ``xyz_active`` without its ``is_hosted()`` guard reds the hosted arm alone; without its
``is_listed_profile()`` guard, the listed arm alone; ``local_xyz_active`` reading without a credential check, the
no-credential arm alone.
"""

from __future__ import annotations

import json

import httpx
import pytest
import respx
from keel.tools.outcomes import OUTCOMES
from keel.tools.outcomes import _bootstrap as _outcomes_bootstrap
from keel.tools.outcomes._mcp_adapter import effective_description
from keel.tools.outcomes._toolsets import (
    claims_phase,
    served_live_claims,
    xyz_active,
    xyz_active_context,
)


_outcomes_bootstrap()

API = "http://keel-api.test"
ME_ON = {"principal_id": "prn_1", "xyz_active": True}
ME_OFF = {"principal_id": "prn_1"}
HEAD_SENTENCE = "Unsupported Universe symbols are dropped and named in `universe.note`."


@pytest.fixture
def caller(monkeypatch, real_local_xyz_read):
    """A local caller acting as an API key against ``API``, on the local full profile."""
    monkeypatch.setenv("KEEL_API_KEY", "keel_test_key")
    monkeypatch.setenv("KEEL_API_URL", API)
    monkeypatch.delenv("KEEL_EXECUTION_MODE", raising=False)
    monkeypatch.delenv("KEEL_SERVER_PROFILE", raising=False)
    return real_local_xyz_read


def _compose_description() -> str:
    return effective_description(OUTCOMES["keel_strategy_compose"])


def test_an_org_with_xyz_reads_the_live_text(caller):
    with respx.mock(assert_all_called=True) as mock:
        route = mock.get(f"{API}/v1/me").mock(return_value=httpx.Response(200, json=ME_ON))
        assert caller.local_xyz_active() is True
        assert xyz_active() is True
        assert claims_phase() == "live"
        assert served_live_claims() is not None
        text = _compose_description()
        assert HEAD_SENTENCE not in text
        assert "`asset_classes` (top_volume)" in text
        assert route.call_count == 1  # one request per process


def test_an_org_without_xyz_reads_crypto_only(caller):
    with respx.mock(assert_all_called=True) as mock:
        mock.get(f"{API}/v1/me").mock(return_value=httpx.Response(200, json=ME_OFF))
        assert caller.local_xyz_active() is False
        assert xyz_active() is False
        assert claims_phase() == "crypto_only"
        assert served_live_claims() is None
        assert HEAD_SENTENCE in _compose_description()
    assert caller.active_from_me({"xyz_active": "true"}) is False
    assert caller.active_from_me({"xyz_active": 1}) is False
    assert caller.active_from_me([]) is False


def test_no_credential_is_crypto_only_and_makes_no_request(monkeypatch, real_local_xyz_read):
    monkeypatch.delenv("KEEL_API_KEY", raising=False)
    monkeypatch.delenv("KEEL_EXECUTION_MODE", raising=False)
    monkeypatch.delenv("KEEL_SERVER_PROFILE", raising=False)
    with respx.mock(assert_all_mocked=True) as mock:
        assert real_local_xyz_read.local_xyz_active() is False
        assert xyz_active() is False
        assert HEAD_SENTENCE in _compose_description()
        assert mock.calls.call_count == 0


def test_hosted_stays_crypto_only_with_no_request(caller, monkeypatch):
    """A hosted read outside the dispatch binding, with the caller's credentials bound (so a read COULD be made):
    the hosted build's text is crypto_only, and the server swaps a live caller's copy in per request."""
    from keel.hosting import bind_request_credentials, clear_request_credentials

    monkeypatch.setenv("KEEL_EXECUTION_MODE", "hosted")
    reset = bind_request_credentials(token="keel_test_key", api_url=API)
    try:
        with respx.mock(assert_all_called=False) as mock:
            mock.get(f"{API}/v1/me").mock(return_value=httpx.Response(200, json=ME_ON))
            assert xyz_active() is False
            assert claims_phase() == "crypto_only"
            assert mock.calls.call_count == 0
    finally:
        clear_request_credentials(reset)


def test_listed_stays_crypto_only_with_no_request(caller, monkeypatch):
    monkeypatch.setenv("KEEL_SERVER_PROFILE", "listed")
    with respx.mock(assert_all_called=False) as mock:
        mock.get(f"{API}/v1/me").mock(return_value=httpx.Response(200, json=ME_ON))
        assert xyz_active() is False
        assert claims_phase() == "crypto_only"
        assert mock.calls.call_count == 0


def test_a_bound_value_wins_and_reads_nothing(caller):
    with respx.mock(assert_all_called=False) as mock:
        mock.get(f"{API}/v1/me").mock(return_value=httpx.Response(200, json=ME_ON))
        with xyz_active_context(False):
            assert xyz_active() is False
        with xyz_active_context(True):
            assert xyz_active() is True
        assert mock.calls.call_count == 0


def test_the_disk_cache_spares_the_next_process_and_keeps_the_last_good_answer(caller):
    with respx.mock() as mock:
        mock.get(f"{API}/v1/me").mock(return_value=httpx.Response(200, json=ME_ON))
        assert caller.local_xyz_active() is True
    rows = json.loads(caller._cache_path().read_text())
    assert len(rows) == 1 and "keel_test_key" not in json.dumps(rows)  # keyed by a hash
    caller.forget()  # a new process within the TTL: no request
    with respx.mock(assert_all_mocked=True) as mock:
        assert caller.local_xyz_active() is True
        assert mock.calls.call_count == 0
    # Past the TTL, a failed read keeps the last good answer.
    key = next(iter(rows))
    rows[key]["at"] = 0
    caller._cache_path().write_text(json.dumps(rows))
    caller.forget()
    with respx.mock() as mock:
        mock.get(f"{API}/v1/me").mock(return_value=httpx.Response(503))
        assert caller.local_xyz_active() is True
    # With no answer on disk, a failed read is crypto_only.
    caller._cache_path().unlink()
    caller.forget()
    with respx.mock() as mock:
        mock.get(f"{API}/v1/me").mock(side_effect=httpx.ConnectError("down"))
        assert caller.local_xyz_active() is False


def test_the_local_server_instructions_follow_the_caller(caller):
    from keel.mcp.server import create_server

    with respx.mock() as mock:
        mock.get(f"{API}/v1/me").mock(return_value=httpx.Response(200, json=ME_ON))
        live = create_server().instructions or ""
    caller.forget()
    caller._cache_path().unlink()
    with respx.mock() as mock:
        mock.get(f"{API}/v1/me").mock(return_value=httpx.Response(200, json=ME_OFF))
        head = create_server().instructions or ""
    assert live != head
    # The crypto_only head since Q-10187 (6ef7c7535b) and LN4 (ea75d81864).
    assert head.startswith("Keel builds strategies for Hyperliquid's crypto perps")
    assert not live.startswith("Keel builds strategies for Hyperliquid's crypto perps")
    assert "Keel builds strategies for Hyperliquid" in live
