"""Two refusals use what they already know (Q-11193).

1. ``keel_strategy_compose`` on a 409 ``PARENT_VERSION_NOT_HEAD``: keel-api says what HEAD changed since the version
   the save named (``changed_since_expected``). When neither the source nor the pins moved, the next call is this same
   save on ``v{seq}``; otherwise a read of HEAD's source at ``v{seq}``. Never retried here (Q-2227): the 409 is
   raised, and exactly one write was sent.
2. ``keel_live_monitor`` with a per-deployment view and no ``deployment_id``: one list read of the active books of the
   classes this profile serves; exactly one is read, with a note that it was inferred; none or several refuse
   ``missing_deployment_id`` naming each book's call. The write tools keep refusing a missing id with no read.

SEEDS (each reversed, 2026-12-20; every control green under each):
  * compose's ``unchanged and isinstance(seq, int)`` made ``False`` -> the re-save arm red (it reads instead).
  * compose's ``unchanged`` dropping its ``lock is False`` test -> the lock-moved arm red.
  * live_monitor's ``len(books) == 1`` made ``False`` -> the one-book arms red (refused instead of read).
  * live_monitor's class filter (``paper or _venue_class(row) != "practice"``) made ``True`` -> the unlisted-paper
    arm red (a paper book the listed profile does not serve is inferred).
"""

from __future__ import annotations

import json

import pytest
from keel.errors import KeelError, translate_http_error
from keel.tools.outcomes import OUTCOMES, _bootstrap, get
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._toolsets import LISTED_PAPER_ENV, SERVER_PROFILE_ENV


_bootstrap()


# ── compose ─────────────────────────────────────────────────────────────────────────────────────────────────────


def _stub_validation(monkeypatch):
    """The same stub ``test_outcomes_strategy`` uses: validation passes, so the save reaches the write."""
    import keel.tools.outcomes.strategy_compose as mod

    monkeypatch.setattr(
        mod,
        "_try_local_validate",
        lambda src, **_kw: {"ok": True, "warnings": [], "errors": [], "lock": None},
    )
    monkeypatch.setattr(
        "keel.tools.remote.strategy_compile", lambda **kw: {"compiled": True}, raising=False
    )


class _Refusing:
    """A client whose one write is keel-api's 409 PARENT_VERSION_NOT_HEAD; every write is recorded."""

    def __init__(self, changed):
        self.writes: list = []
        body = {
            "type": "x/errors/conflict",
            "title": "Conflict",
            "status": 409,
            "detail": "parent_version v3 is not HEAD",
            "code": "PARENT_VERSION_NOT_HEAD",
            "current_head": {"sequence_number": 5, "commit_id": "c5"},
        }
        if changed is not None:
            body["changed_since_expected"] = changed
        self._body = json.dumps(body)

    def patch(self, path, json=None, **_kw):
        self.writes.append((path, json))
        raise translate_http_error(409, self._body)

    def get(self, path, **_kw):
        return {}

    def post(self, path, json=None, **_kw):
        return {}


def _compose_refusal(monkeypatch, changed) -> tuple[dict, _Refusing]:
    _stub_validation(monkeypatch)
    client = _Refusing(changed)
    with pytest.raises(KeelError) as exc:
        OUTCOMES["keel_strategy_compose"].handler(
            {"source": "from keel import *", "strategy_id": "str_abc", "parent_version": "v3"},
            ToolContext(api_client=client, is_tty=False),
        )
    return exc.value.to_envelope(), client


def test_compose_is_wired_to_the_real_refusal(monkeypatch):
    """Non-vacuity: the fixture reaches the handler's 409 branch (the code and HEAD come back)."""
    env, client = _compose_refusal(monkeypatch, None)
    assert env["code"] == "PARENT_VERSION_NOT_HEAD" and "(HEAD is v5)" in env["what_was_expected"]
    assert len(client.writes) == 1


def test_an_unchanged_head_names_the_same_save_on_head(monkeypatch):
    env, client = _compose_refusal(monkeypatch, {"source": False, "lock": False})
    assert env["suggested_next_action"]["tool"] == "keel_strategy_compose"
    assert env["suggested_next_action"]["args"] == {
        "strategy_id": "str_abc",
        "parent_version": "v5",
    }
    assert 'parent_version="v5"' in env["what_was_expected"]
    assert len(client.writes) == 1  # named, never retried


@pytest.mark.parametrize(
    "changed",
    [
        {"source": True, "lock": False},
        {"source": False, "lock": True},
        {"source": True, "lock": True},
    ],
)
def test_a_changed_head_reads_heads_source_first(monkeypatch, changed):
    env, client = _compose_refusal(monkeypatch, changed)
    assert env["suggested_next_action"]["tool"] == "keel_strategy_get"
    assert env["suggested_next_action"]["args"] == {
        "strategy_id": "str_abc",
        "include_source": True,
        "version": "v5",
    }
    assert len(client.writes) == 1


def test_control_an_answer_that_does_not_say_reads_head(monkeypatch):
    env, _ = _compose_refusal(monkeypatch, None)
    assert env["suggested_next_action"]["tool"] == "keel_strategy_get"


# ── live monitor ────────────────────────────────────────────────────────────────────────────────────────────────


def _book(dep: str, name: str, capital_class: str = "real") -> dict:
    return {
        "deployment_id": dep,
        "name": name,
        "status": "LIVE",
        "venue": {"capital_class": capital_class, "code": "hyperliquid"},
    }


class _Books:
    """A client whose deployments list is ``books``; every read is recorded as ``(path, params)``."""

    def __init__(self, books, fail: bool = False):
        self.books, self.fail, self.reads = books, fail, []

    def get(self, path, headers=None, **params):
        self.reads.append((path, params))
        if path == "/v1/deployments":
            if self.fail:
                raise KeelError("down", error_code="api_unavailable")
            return {"data": self.books, "pagination": {"next_cursor": None}}
        dep = path.split("/")[3]
        row = next((b for b in self.books if b["deployment_id"] == dep), None)
        if path.count("/") == 3:  # the detail row
            return row or {}
        return {"data": [], "pagination": {"next_cursor": None}}


@pytest.fixture(params=["full", "listed"])
def profile(request, monkeypatch):
    monkeypatch.setenv(SERVER_PROFILE_ENV, request.param)
    monkeypatch.delenv(LISTED_PAPER_ENV, raising=False)
    return request.param


def _monitor(client: _Books, args: dict):
    return get("keel_live_monitor").handler(
        args, ToolContext(api_client=client, app_url="https://app.usekeel.io")
    )


def test_one_running_book_is_read_and_said(profile):
    client = _Books([_book("dep_one", "Trend")])
    env = _monitor(client, {"view": "positions"}).to_envelope()
    assert [p for p, _ in client.reads] == [
        "/v1/deployments",
        "/v1/deployments/dep_one",
        "/v1/deployments/dep_one/positions",
    ]
    assert env["view"] == "positions"
    assert env["deployment_note"] == (
        "No `deployment_id` was given; this is the one running book, Trend (dep_one). "
        "Pass `deployment_id` to read another."
    )


def test_the_list_asks_only_for_the_classes_the_profile_serves(profile):
    client = _Books([_book("dep_one", "Trend")])
    _monitor(client, {"view": "overview"})
    (listing,) = [params for path, params in client.reads if path == "/v1/deployments"]
    assert listing == {"capital_class": "all" if profile == "full" else "real", "limit": 10}


def test_several_books_are_refused_with_one_call_each(profile):
    client = _Books([_book("dep_a", "Trend"), _book("dep_b", "Carry")])
    with pytest.raises(KeelError) as exc:
        _monitor(client, {"view": "trades"})
    err = exc.value
    assert err.error_code == "missing_deployment_id" and "2 books running" in str(err)
    assert [b["next_call"] for b in err.detail["books"]] == [
        {"tool": "keel_live_monitor", "args": {"deployment_id": d, "view": "trades"}}
        for d in ("dep_a", "dep_b")
    ]
    assert [p for p, _ in client.reads] == ["/v1/deployments"]  # nothing of the view was read


def test_no_book_is_refused(profile):
    client = _Books([])
    with pytest.raises(KeelError) as exc:
        _monitor(client, {"view": "positions"})
    assert exc.value.error_code == "missing_deployment_id"
    assert "no book is running" in str(exc.value) and exc.value.detail is None


def test_an_unreadable_list_is_said_as_that_never_as_no_book(profile):
    client = _Books([_book("dep_one", "Trend")], fail=True)
    with pytest.raises(KeelError) as exc:
        _monitor(client, {"view": "positions"})
    assert exc.value.error_code == "missing_deployment_id"
    assert "could not be listed" in str(exc.value)


def test_an_unlisted_paper_book_is_neither_inferred_nor_named(monkeypatch):
    """Listed with paper off: a practice row the list returns anyway is not a book this profile serves."""
    monkeypatch.setenv(SERVER_PROFILE_ENV, "listed")
    monkeypatch.delenv(LISTED_PAPER_ENV, raising=False)
    client = _Books([_book("dep_paper", "Paper", "practice")])
    with pytest.raises(KeelError) as exc:
        _monitor(client, {"view": "positions"})
    assert "no book is running" in str(exc.value) and "dep_paper" not in str(
        exc.value.to_envelope()
    )


def test_a_paper_book_is_inferred_where_paper_is_served(monkeypatch):
    monkeypatch.setenv(SERVER_PROFILE_ENV, "full")
    client = _Books([_book("dep_paper", "Paper", "practice")])
    env = _monitor(client, {"view": "positions"}).to_envelope()
    assert "dep_paper" in env["deployment_note"]


def test_control_a_named_deployment_reads_no_list(profile):
    client = _Books([_book("dep_a", "Trend"), _book("dep_b", "Carry")])
    env = _monitor(client, {"view": "positions", "deployment_id": "dep_b"}).to_envelope()
    assert "/v1/deployments" not in [p for p, _ in client.reads]
    assert "deployment_note" not in env


def test_control_no_arguments_is_still_the_portfolio(profile):
    client = _Books([_book("dep_one", "Trend")])
    env = _monitor(client, {}).to_envelope()
    assert env["view"] == "portfolio" and "deployment_note" not in env


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("keel_live_control", {"action": "pause"}),
        ("keel_live_update", {}),
        ("keel_paper_control", {"action": "pause"}),
    ],
)
def test_control_the_write_tools_still_refuse_a_missing_id(tool, args):
    client = _Books([_book("dep_one", "Trend")])
    with pytest.raises(KeelError) as exc:
        get(tool).handler(args, ToolContext(api_client=client, app_url="https://app.usekeel.io"))
    assert exc.value.error_code == "missing_deployment_id"
    assert client.reads == []
