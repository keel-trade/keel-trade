"""Backtest submits and record writes carry one Idempotency-Key per call (open list L2-13, L2-27; Q-6799, Q-9913).

keel-api's `POST /v1/backtests` and `POST /v1/records` answer a resent request under the same key with what the
first one made (R11-API). The client never resends a write whose request reached the server (Q-2273 L1), so before
this a lost answer (a timeout, an uncoded 5xx) ended the call "may have been applied". Now each call sends a key,
and an uncoded failure is resent once under the SAME key; a coded refusal is never resent; the variation route,
which takes no key, is never resent.

Seeds (each applied by an exact edit, then reversed):
* `post_keyed` sends no headers: the backtest and record key arms red; the coded-refusal control stays green.
* `post_keyed` resends under a fresh key (`write_key(kind)` inside the retry): the same-key arms red.
* `resend=path != VARIATIONS_PATH` → `resend=True`: the variation arm reds.
"""

from __future__ import annotations

import pytest
from keel.errors import KeelError
from keel.tools.outcomes import OUTCOMES, _bootstrap
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._idempotent import UNCODED, post_keyed


_bootstrap()


class _Flaky:
    """A client whose first `fail` POSTs raise `error`, then answer `answer`; every POST's (path, headers) kept."""

    def __init__(self, answer: dict, error: KeelError | None = None, fail: int = 0):
        self.answer, self.error, self.fail = answer, error, fail
        self.posts: list[tuple[str, dict | None]] = []

    def post(self, path, json=None, *, headers=None, **params):
        self.posts.append((path, dict(headers) if headers else None))
        if len(self.posts) <= self.fail:
            raise self.error
        return self.answer

    def get(self, path, **params):
        return {}


def _uncoded() -> KeelError:
    return KeelError("Keel did not respond in time.", retryable=True)


def _coded() -> KeelError:
    err = KeelError("Not allowed.", error_code="validation_error")
    err.detail = {"code": "BACKTEST_TOO_LARGE"}
    return err


def test_uncoded_is_what_a_lost_answer_carries():
    assert _uncoded().error_code in UNCODED  # non-vacuity: the seed failure is one the rule resends


def test_post_keyed_sends_one_key_and_resends_under_it():
    client = _Flaky({"id": "x"}, _uncoded(), fail=1)
    assert post_keyed(client, "/v1/records", json={}, kind="record") == {"id": "x"}
    assert len(client.posts) == 2
    (_, first), (_, second) = client.posts
    assert first and first["Idempotency-Key"].startswith("sdk-record-")
    assert second == first


def test_CONTROL_a_coded_refusal_is_never_resent():
    client = _Flaky({"id": "x"}, _coded(), fail=1)
    with pytest.raises(KeelError):
        post_keyed(client, "/v1/backtests", json={}, kind="backtest")
    assert len(client.posts) == 1


def _run(args: dict, client: _Flaky) -> None:
    ctx = ToolContext(api_client=client, is_tty=False, app_url="https://app.usekeel.io")
    OUTCOMES["keel_backtest_run"].handler({"wait": False, **args}, ctx)


def test_a_backtest_submit_carries_a_key_and_a_lost_answer_is_resent_under_it():
    client = _Flaky({"id": "bt_1", "status": "queued", "strategy_id": "str_x"}, _uncoded(), fail=1)
    _run({"strategy_id": "str_x"}, client)
    assert [p for p, _ in client.posts] == ["/v1/backtests", "/v1/backtests"]
    keys = {h["Idempotency-Key"] for _, h in client.posts}
    assert len(keys) == 1 and next(iter(keys)).startswith("sdk-backtest-")


def test_two_backtest_calls_send_two_keys():
    client = _Flaky({"id": "bt_1", "status": "queued", "strategy_id": "str_x"})
    _run({"strategy_id": "str_x"}, client)
    _run({"strategy_id": "str_x"}, client)
    assert len({h["Idempotency-Key"] for _, h in client.posts}) == 2


def test_a_variation_run_is_never_resent():
    """The variation route takes no key, so a lost answer there is reported, not resent (one charge at most)."""
    from keel.tools.outcomes import _toolsets
    from keel.tools.outcomes.backtest_run import VARIATIONS_PATH

    client = _Flaky({"id": "bt_v", "status": "queued", "strategy_id": "str_x"}, _uncoded(), fail=1)
    on = _toolsets.Level1State(on=True, capabilities=frozenset({"variations"}))
    with _toolsets.level1_context(on), pytest.raises(KeelError):
        _run({"strategy_id": "str_x", "version": 2, "set": {"step[0].period": 7}}, client)
    assert [p for p, _ in client.posts] == [VARIATIONS_PATH]


def test_a_record_write_carries_a_key_and_a_lost_answer_is_resent_under_it():
    import importlib

    from keel.tools.outcomes import _toolsets

    importlib.import_module("keel.tools.outcomes.record")
    record = {"record_id": "rec_1", "kind": "finding", "fact": "f", "about": {"ref": "str_a@3"}}
    client = _Flaky(record, _uncoded(), fail=1)
    ctx = ToolContext(api_client=client, is_tty=False, app_url="https://app.usekeel.io")
    on = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES)
    with _toolsets.level1_context(on):
        OUTCOMES["keel_record"].handler({"kind": "finding", "about": "str_a@3", "fact": "f"}, ctx)
    writes = [h for p, h in client.posts if p == "/v1/records"]
    assert len(writes) == 2
    assert writes[0]["Idempotency-Key"].startswith("sdk-record-") and writes[0] == writes[1]
