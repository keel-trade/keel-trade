"""Q-11050 (option B): keel_backtest_cancel and keel_shares_list on the hosted connector; keel_shares_end stays local.

A caller served the new definitions lists the two on every hosted list that carries level 1 (QD-85's screens
exception aside), with their hosted copy, their declared annotations (the cancel destructive, so a host asks before it
calls; the list a read) and no command-line text. ``keel_shares_end`` is never on hosted: its ``sharing.revoke`` is out
of the connector set by rule (S-7), so on hosted the list's answer names the shares page, never that tool.

SEED (2026-12-17, reversed by edit): ``keel_shares_list`` marked ``local_only=True`` again while
``LISTED_LEVEL1_TOOLS`` names it reds ``test_level1_switch.py::test_the_hosted_list_names_only_hostable_level1_tools``
with "keel_shares_list: marked local only" and nothing else (keel_find, keel_record and the cancel pass it: the
control), and here the arms that read the served list; the answer-line arms, which read no list, stay green.
SEED (2026-12-17, reversed by edit): the list's end line chosen as if local everywhere (``if True`` for
``local_tools_registered()``) reds ``test_the_list_names_the_end_where_it_is_served[hosted]`` alone; ``[local]`` is
its control.
"""

from __future__ import annotations

import pytest
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._toolsets import LEVEL1_CAPABILITIES, Level1State, level1_context

from tests._listed_head_fixtures import listed_surface_snapshot


_bootstrap()

HOSTED = ("keel_backtest_cancel", "keel_shares_list")
NEW = Level1State(on=True, capabilities=LEVEL1_CAPABILITIES, hosted_definitions="new")
PRODUCTION = {"KEEL_LISTED_SCREENS_HOSTS": "all", "KEEL_LISTED_PAPER_HOSTS": "all"}


@pytest.fixture(scope="module")
def served() -> dict[str, dict]:
    with level1_context(NEW):
        snapshot = listed_surface_snapshot(PRODUCTION, research=True)
    return {t["name"]: t for t in snapshot["tools"]}


def test_the_two_are_named_hosted_and_the_end_stays_local():
    assert set(HOSTED) <= _toolsets.LISTED_LEVEL1_TOOLS
    for name in HOSTED:
        assert OUTCOMES[name].hostable and not OUTCOMES[name].level1.local_only, name
    end = OUTCOMES["keel_shares_end"]
    assert end.level1.local_only and not end.hostable
    assert "keel_shares_end" not in _toolsets.LISTED_LEVEL1_TOOLS


def test_the_two_are_served_to_a_new_caller_and_the_end_is_not(served):
    assert set(HOSTED) <= set(served)
    assert "keel_shares_end" not in served
    reviewed = {t["name"] for t in listed_surface_snapshot(PRODUCTION, research=True)["tools"]}
    assert not set(HOSTED) & reviewed  # control: a caller served the reviewed definitions lists neither


def test_the_cancel_is_destructive_and_the_list_is_a_read(served):
    notes = served["keel_backtest_cancel"]["annotations"]
    assert notes["destructiveHint"] is True and notes["readOnlyHint"] is False
    assert OUTCOMES["keel_backtest_cancel"].rate_tier == "mutation"
    notes = served["keel_shares_list"]["annotations"]
    assert notes["readOnlyHint"] is True and notes["destructiveHint"] is False


def test_the_hosted_copy_names_no_command_line_and_no_absent_tool(served):
    for name in HOSTED:
        text = served[name]["description"] + str(served[name]["inputSchema"])
        assert "command line" not in text and "`--`" not in text, name
        assert "keel_shares_end" not in text, name
        assert served[name]["description"] == OUTCOMES[name].listed_description, name


class _Links:
    def get(self, path, **params):
        assert path == "/v1/share-links"
        return {"data": [], "next_cursor": None}


@pytest.mark.parametrize("hosted", [True, False], ids=["hosted", "local"])
def test_the_list_names_the_end_where_it_is_served(monkeypatch, hosted):
    """Hosted: the shares page, never keel_shares_end (absent there). Local (the control): keel_shares_end."""
    from keel.tools.outcomes import shares_list

    if hosted:
        monkeypatch.setenv("KEEL_SERVER_PROFILE", "listed")
        monkeypatch.setenv("KEEL_EXECUTION_MODE", "hosted")
    else:
        monkeypatch.delenv("KEEL_SERVER_PROFILE", raising=False)
        monkeypatch.delenv("KEEL_EXECUTION_MODE", raising=False)
    answer = shares_list._handler({}, ToolContext(api_client=_Links())).to_envelope()
    last = answer["view"]["markdown"].splitlines()[-1]
    if hosted:
        assert last == shares_list.HOSTED_END_LINE and "keel_shares_end" not in answer["view"]["markdown"]
    else:
        assert last.startswith('keel_shares_end(share_id="…") ends one')
