"""``keel paper renew``: the next paid month of a wallet's paper run (agentic-finance spec 08; keel-api
``routers/paper_orders.py``, whose ``terms_view`` and dry run are the bodies here).

SEEDS (each reversed by edit): the ``/renew`` row removed from ``client._COMPUTE`` reds
``test_a_renewal_is_paid_once_and_says_the_new_date``; ``_until`` answering "unknown" for a missing date reds
``test_an_answer_without_the_date_is_not_reported_as_a_renewal``.
"""

from __future__ import annotations

import json

import httpx
import pytest
import respx
from click.testing import CliRunner
from keel.signer import use_signer
from keel.tools.outcomes import OUTCOMES, _bootstrap
from keel.tools.outcomes._cli_adapter import register_all
from keel.tools.outcomes._toolsets import LEVEL1_CAPABILITIES, Level1State, level1_context

from tests._wallet_fakes import API, WALLET_ENV, FakeKeel, StubWallet, payment_required


_bootstrap()

ROUTE = "/v1/paper/dep_1/renew"
RENEWED = {
    "deployment_id": "dep_1",
    "status": "LIVE",
    "covered": True,
    "paid_through": "2027-02-20T09:30:00+00:00",
    "terms": [{"seq": 2, "order_id": "ord_2", "state": "active"}],
    "gaps": [],
    "order_id": "ord_2",
}


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for name in WALLET_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("KEEL_API_URL", API)
    monkeypatch.setenv("KEEL_API_KEY", "acct")
    monkeypatch.setenv("KEEL_OWNER", "account")
    monkeypatch.setenv("KEEL_FUNDING", "x402")
    use_signer(StubWallet().signer)
    yield
    use_signer(None)


@pytest.fixture
def keel():
    with respx.mock(assert_all_called=False) as router:
        yield FakeKeel(router)


def renew(*args: str, fmt: str = "json"):
    import click
    from keel.cli.main import cli

    root = click.Group("keel", params=cli.params, callback=cli.callback)
    with level1_context(Level1State(on=True, capabilities=LEVEL1_CAPABILITIES)):
        register_all(root, OUTCOMES)
        return CliRunner().invoke(root, ["--format", fmt, "paper", "renew", "dep_1", *args])


def body(request) -> dict:
    return json.loads(request.content)


def test_a_renewal_is_paid_once_and_says_the_new_date(keel, monkeypatch):
    monkeypatch.setenv("KEEL_X402_MAX_USD", "5")
    keel.script = [
        httpx.Response(402, json=payment_required("2000000")),
        httpx.Response(200, json=RENEWED),
    ]
    result = renew()
    assert result.exit_code == 0, result.output
    out = json.loads(result.stdout)
    assert out["summary"] == "Renewed. This paper run is paid through 2027-02-20 09:30 UTC."
    assert out["paid_through"] == RENEWED["paid_through"] and out["order_id"] == "ord_2"
    assert out["payment"]["price_usd"].startswith("2")
    assert [(r.url.path, body(r)) for r in keel.requests] == [(ROUTE, {}), (ROUTE, {})]


def test_a_repeat_says_nothing_was_paid_now(keel):
    keel.script = [httpx.Response(200, json=RENEWED | {"status": "PAUSED"})]
    result = renew(fmt="human")
    assert result.exit_code == 0, result.output
    assert "renewed already, so nothing was paid now" in result.stdout
    assert "It is paused" in result.stdout and "keel paper control" in result.stdout


def test_a_price_over_the_limit_is_not_paid(keel):
    keel.script = [httpx.Response(402, json=payment_required("2000000"))]
    result = renew()
    assert result.exit_code != 0 and len(keel.requests) == 1
    assert "spend_limit_exceeded" in result.stderr


@pytest.mark.parametrize("fmt", ["json", "human"])
def test_a_dry_run_shows_the_price_and_the_date_and_buys_nothing(keel, fmt):
    keel.script = [
        httpx.Response(
            200,
            json={
                "dry_run": True,
                "resolved": {"deployment_id": "dep_1", "paid_through": RENEWED["paid_through"]},
                "reused": False,
                "cost": {"funding": "x402", "quote": {"price_usd": "2", "quote_id": "qt_1"}},
                "effects": [],
            },
        ),
    ]
    result = renew("--dry-run", fmt=fmt)
    assert result.exit_code == 0, result.output
    assert [body(r) for r in keel.requests] == [{"dry_run": True}]
    assert "It would cost $2 in USDC" in result.stdout
    assert "would be paid through 2027-02-20 09:30 UTC" in result.stdout
    assert "keel paper renew dep_1" in result.stdout


def test_an_answer_without_the_date_is_not_reported_as_a_renewal(keel):
    keel.script = [httpx.Response(200, json=RENEWED | {"paid_through": None})]
    result = renew()
    assert result.exit_code != 0 and "is not confirmed" in result.stderr
