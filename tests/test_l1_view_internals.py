"""The orders, trades and executions views lose the internals 3C-13 took off the rows (open list L1-27, F41).

3C-13 (round 3c) scrubbed the overview, the deployments list and the portfolio rows (storage key, org, content hash,
config id, cron string) on every surface with level 1 on; the per-book orders, trades and executions views kept
their payloads whole, so the same keys reached the model from them. Now each goes through the same scrub, at every
depth, with every cron `schedule`; a live book keeps its `account_id`.

Seed (reversed by reversing the edit): `view_without_internals` returns `data` → the three ON arms and the live arm
red; the OFF control stays green.
"""

from __future__ import annotations

import json

import pytest
from keel.tools.outcomes import _bootstrap, _toolsets

from .test_d6_book_tools_level1 import ON, Recorder, _run
from .test_r3c_b_paper_books import INTERNALS, _row


_bootstrap()

_ITEM = {
    "id": "x_1",
    "coin": "BTC",
    "s3_key": "strategies/str_a/versions/abc/strategy.py",
    "org_id": "org_x",
    "source_hash": "abc",
    "config_id": "scf_x",
    "account_id": "acc_1",
    "decision": {"schedule": "cron(59 11 * * ? *)", "config_id": "scf_x"},
}

_PATHS = {"orders": "orders", "trades": "trades", "executions": "executions"}


def _view(view: str, *, capital_class: str = "practice", state=ON) -> dict:
    row = _row(venue={"code": "X", "capital_class": capital_class})
    payload = {"items": [dict(_ITEM)], "data": [dict(_ITEM)]}
    client = Recorder(
        {
            ("GET", "/v1/deployments/dep_p"): row,
            ("GET", f"/v1/deployments/dep_p/{_PATHS[view]}"): payload,
        }
    )
    return _run("keel_live_monitor", {"deployment_id": "dep_p", "view": view}, client, state)


@pytest.mark.parametrize("view", sorted(_PATHS))
def test_on_a_paper_books_view_holds_no_internals(paper_sdk_released, view):
    env = _view(view)
    text = json.dumps(env["data"])
    assert '"coin": "BTC"' in text  # non-vacuity: the payload reached the answer
    for key in (*INTERNALS, "account_id"):
        assert f'"{key}"' not in text, key
    assert "cron(" not in text


def test_on_a_live_books_view_keeps_its_account(paper_sdk_released):
    text = json.dumps(_view("orders", capital_class="real")["data"])
    assert '"account_id": "acc_1"' in text
    assert all(f'"{k}"' not in text for k in INTERNALS) and "cron(" not in text


def test_CONTROL_off_the_view_is_todays(paper_sdk_released):
    text = json.dumps(_view("orders", state=_toolsets.LEVEL1_OFF)["data"])
    assert '"s3_key"' in text and "cron(" in text
