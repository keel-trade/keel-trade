"""Q-8399: asking for a shared screen's view source answers what it is and what to do next.

`keel_screener_view(share_id=…, include_view_source=true)` reads the share's envelope and then has no screen of the
caller's to read a view from. It used to answer the unsaved-source refusal, which is wrong for a share and names no
next step; an agent on Claude stopped there on 2026-11-19.
"""

from __future__ import annotations

import copy

import pytest
from keel.errors import KeelError
from keel.tools.outcomes import _bootstrap, get
from keel.tools.outcomes._base import ToolContext

from . import screener_view_fixtures as fx


SHARE = "RLPLF4EaUX7IlFFP5hBRmk"
UNSAVED = "a run of an unsaved source has no saved view"


class _Reads:
    """A share's (or an unsaved run's) envelope: it names no screen of the caller's."""

    def __init__(self):
        self.calls: list[str] = []
        self.envelope = copy.deepcopy(fx.top15())
        self.envelope["screener"].pop("strategy_id")

    def get(self, path, **_params):
        self.calls.append(path)
        assert path.endswith("/envelope"), path
        return self.envelope


def _refusal(args) -> tuple[KeelError, _Reads]:
    _bootstrap()
    client = _Reads()
    with pytest.raises(KeelError) as raised:
        get("keel_screener_view").handler(args, ToolContext(api_client=client))
    return raised.value, client


def test_a_hosts_agent_is_told_the_view_is_the_owners_and_given_the_copy_call(monkeypatch):
    """SEEDED 2026-11-24: the old next step (`keel_app_link`) reds this and the arm below; reversed."""
    monkeypatch.setenv("KEEL_SERVER_PROFILE", "listed")
    err, client = _refusal({"share_id": SHARE, "include_view_source": True})
    assert client.calls == [f"/v1/screener-shares/{SHARE}/envelope"]
    assert err.error_code == "invalid_arguments"
    assert "shared with you" in str(err) and "owner" in str(err)
    assert UNSAVED not in str(err)
    # The next call is the copy itself (Q-8395, founder 2026-11-24): a tool every host lists, with the argument it
    # takes. Until the fork tool took a screen's share id this was the screen's page in the app.
    assert err.recovery_tool == "keel_strategy_fork" and err.recovery_tool_args == {"source": SHARE}
    assert f'keel_strategy_fork(source="{SHARE}")' in err.suggestion
    assert "keel_app_link" not in err.suggestion
    assert "keel screener copy" not in (err.suggestion or "")


def test_the_copy_call_the_refusal_names_is_one_the_fork_tool_takes(monkeypatch):
    """Not vacuous: the recovery's tool is on the base listed set and its argument is a declared input."""
    from keel.tools.outcomes._toolsets import LISTED_PROFILE_TOOLS

    monkeypatch.setenv("KEEL_SERVER_PROFILE", "listed")
    err, _ = _refusal({"share_id": SHARE, "include_view_source": True})
    fork = get(err.recovery_tool)
    assert fork.name in LISTED_PROFILE_TOOLS
    assert set(err.recovery_tool_args) <= set(fork.input_schema["properties"])


def test_the_cli_is_given_its_copy_command(monkeypatch):
    monkeypatch.delenv("KEEL_SERVER_PROFILE", raising=False)
    err, _ = _refusal({"share_id": SHARE, "include_view_source": True})
    assert f"keel screener copy {SHARE}" in err.suggestion
    assert UNSAVED not in str(err)


def test_an_unsaved_runs_refusal_is_unchanged(monkeypatch):
    """The control: a run of an unsaved source keeps the words written for it."""
    monkeypatch.setenv("KEEL_SERVER_PROFILE", "listed")
    err, _ = _refusal({"run_id": "res_unsaved0000000000000000000", "include_view_source": True})
    assert UNSAVED in str(err)
    assert "shared with you" not in str(err)
