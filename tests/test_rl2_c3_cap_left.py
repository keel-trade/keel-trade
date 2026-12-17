"""Lane C3 of round L2: L2-50's check of account status's "N of N left" for a cap unit (a defect for every account).

keel-api serves a cap unit's balance (``live_strategies_max``, ``paper_strategies_max``) with ``available`` equal to
the cap itself and ``spent`` 0; what is in use is ``cap_current`` (``platform_auth.entitlements``, the cap branch).
``keel_plan_usage`` already reads it that way (``plan_status._cap_block``: ``limit - cap_current``), but account
status rendered ``available`` as what is left, so an account running its one live strategy read "1 of 1 live
strategies max left". The summary now carries ``cap_current`` where the server sends it, and the sentence counts
what is left from it. A balance without it reads as today.
"""

from __future__ import annotations

from keel.tools.outcomes import OUTCOMES, _bootstrap
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._status_view import quota_sentences


_bootstrap()


def _status(monkeypatch, balances: list[dict]) -> dict:
    monkeypatch.setenv("KEEL_SERVER_PROFILE", "full")
    monkeypatch.setenv("KEEL_EXECUTION_MODE", "local")
    monkeypatch.setenv("KEEL_API_KEY", "k")
    monkeypatch.setattr(
        "keel.auth.get_identity",
        lambda: {"org": {"id": "org_1", "name": "Acme", "plan": "free"}, "principal": {"id": "p"}},
    )
    monkeypatch.setattr(
        "keel.client.KeelClient.get", lambda self, path, **kw: {"balances": balances}
    )
    ctx = ToolContext(is_tty=False, app_url="https://app.usekeel.io")
    return OUTCOMES["keel_account_status"].handler({}, ctx).to_envelope()


#: A cap unit as keel-api's entitlements route serves it: the cap in `granted` and `available`, the count in use in
#: `cap_current`.
LIVE_IN_USE = {
    "unit": "live_strategies_max",
    "type": "cap",
    "granted": 1,
    "enabled": True,
    "cap_current": 1,
    "spent": 0,
    "reserved": 0,
    "available": 1,
}


def test_a_cap_unit_in_use_reads_what_is_left(monkeypatch):
    body = _status(monkeypatch, [LIVE_IN_USE])
    entry = next(e for e in body["entitlements"]["summary"] if e["unit"] == "live_strategies_max")
    assert entry["cap_current"] == 1
    said = body["view"]["markdown"]
    assert "0 of 1 live strategies max left" in said, said
    assert "1 of 1 live strategies max left" not in said


def test_a_cap_unit_with_room_reads_its_room():
    assert "1 of 2 live strategies max left" in quota_sentences(
        [{**LIVE_IN_USE, "granted": 2, "available": 2}]
    )


def test_a_balance_without_cap_current_reads_as_today():
    """Control arm: an older keel-api (no `cap_current`) keeps today's sentence."""
    plain = {"unit": "live_strategies_max", "granted": 2, "spent": 0, "available": 2}
    assert "2 of 2 live strategies max left" in quota_sentences([plain])
