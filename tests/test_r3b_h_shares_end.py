"""Round 3b item 14, the SDK half (RW-33; lane R3b-H): a tool ends a share link.

`keel_shares_list` named on every row the call that ends a link (`end`, a raw `DELETE` route) and no tool made it.
`keel_shares_end` (`shares_end.py`) finds the link in the account's list and sends that row's own end call. It takes
the id or the pasted link, answers an ended link without sending anything, and never sends a call that is not a
`DELETE` of the same link. L1-48 (Q-10360): the link is read by its id (`GET /v1/share-links/{id}`), one read in
place of paging up to 2,000 links; a service without that route is paged as before. The printed command for an id that begins with "-" puts it after "--" (the one CLI
formatter, `_research_commands.cli_call`), and that formatter writes a property's own flag (`--capital`).

The service routes it makes exist on the branch: `services/keel-api/src/services/account_shares.py` `_END_PATHS`
names, per kind, a route each router declares with `@router.delete` (sharing.py, live_sharing.py, paper.py,
research_workspace.py, screener_sharing.py).

Seeded red (2026-12-14, each reverted by reversing the edit): `_end_path` accepting any path reds
`test_a_row_naming_another_links_call_is_refused_unsent` alone; `cli_call` printing the positional first reds
`test_a_dash_id_prints_after_the_dashes` alone; `cli_call` writing `_flag_name(key)` reds
`test_the_formatter_writes_the_flag_the_cli_registers` alone (the plain-id arm, its control, stays green).
"""

from __future__ import annotations

import importlib
import json

import pytest
from keel.errors import KeelError, NotFoundError, translate_http_error
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._base import ToolContext


_bootstrap()

MODULE = "keel.tools.outcomes.shares_end"
DASH = "-dXjURKqWPs8CZ4eXdqA1"
PLAIN = "RLPLF4EaUX7IlFFP5hBRmk"
STUDY_SHARE = "-dXjURKqWPs8CZ4eXdqA1zz"  # a study share is 23 characters


@pytest.fixture
def shares_end():
    """``shares_end.py``, registered by ``_bootstrap`` (the round 3b integrator's line)."""
    assert "keel_shares_end" in OUTCOMES
    return importlib.import_module(MODULE)


def _row(share_id, kind="study", state="active", path=None):
    return {
        "share_id": share_id,
        "kind": kind,
        "url": f"https://app.usekeel.io/share/{share_id}",
        "target": {"type": kind, "id": "stu_1", "name": "My study"},
        "created_at": "2026-12-14T10:00:00Z",
        "expires_at": None,
        "ended_at": "2026-12-14T11:00:00Z" if state == "ended" else None,
        "state": state,
        "end": {"method": "DELETE", "path": path or f"/v1/research/shares/{share_id}"},
    }


class Links:
    """The account's list over two pages, the one link read (L1-48) unless ``one_read`` is False (a service from
    before it), and every GET and DELETE sent. A 404 is keel-api's own body, through the SDK's real translation."""

    def __init__(self, second_page, *, one_read=True):
        self.gets: list[dict] = []  # the list's page params
        self.reads: list[str] = []  # the one link read's paths
        self.deletes: list[str] = []
        self.one_read = one_read
        self.pages = {
            None: {"data": [_row(f"other{i:017d}") for i in range(3)], "next_cursor": "p2"},
            "p2": {"data": second_page, "next_cursor": None},
        }

    def get(self, path, **params):
        if path == "/v1/share-links":
            self.gets.append(params)
            return self.pages[params.get("cursor")]
        assert path.startswith("/v1/share-links/") and not params, path
        self.reads.append(path)
        if not self.one_read:  # the route absent: FastAPI's bare 404
            raise translate_http_error(404, json.dumps({"detail": "Not Found"}))
        share_id = path.rsplit("/", 1)[1]
        for page in self.pages.values():
            for row in page["data"]:
                if row["share_id"] == share_id:
                    return row
        raise translate_http_error(
            404,
            json.dumps(
                {
                    "detail": {
                        "code": "SHARE_LINK_NOT_FOUND",
                        "message": "There is no share link with that id in this workspace.",
                    }
                }
            ),
        )

    def delete(self, path, **params):
        self.deletes.append(path)
        return {}


def _end(module, share_id, client):
    return module._handler({"share_id": share_id}, ToolContext(api_client=client)).to_envelope()


def test_the_tool_is_local_only_level_1_and_destructive(shares_end):
    """Local only: sharing.revoke is out of the hosted connector by rule (S-7), so Q-11050 put the list on hosted and
    kept this one off."""
    tool = shares_end.TOOL
    assert tool.name == "keel_shares_end" and tool.cli_path == ("share", "end")
    assert tool.level1 == _toolsets.Level1("shares", local_only=True)
    assert tool.annotations["destructiveHint"] is True and tool.annotations["readOnlyHint"] is False
    assert tool.confirm_in_cli is True and tool.required_action == "sharing.revoke"
    assert not tool.hostable and tool.name not in _toolsets.LISTED_LEVEL1_TOOLS


@pytest.mark.parametrize(
    "kind,path", [("study", None), ("paper", f"/v1/paper/share-links/{PLAIN}")]
)
def test_a_link_is_ended_by_its_rows_own_call(shares_end, kind, path):
    client = Links([_row(PLAIN, kind=kind, path=path)])
    answer = _end(shares_end, PLAIN, client)
    # L1-48 (Q-10360): one read of the link, never a page of the list.
    assert client.reads == [f"/v1/share-links/{PLAIN}"] and client.gets == []
    assert client.deletes == [path or f"/v1/research/shares/{PLAIN}"]
    assert answer["ended_now"] is True and answer["state"] == "ended" and answer["kind"] == kind
    assert answer["view"]["markdown"].startswith("Ended the share link to My study")


def test_a_service_without_the_one_read_is_paged_as_before(shares_end):
    """The route absent (a bare 404, not its coded refusal): the list is read until the id is met."""
    client = Links([_row(PLAIN)], one_read=False)
    answer = _end(shares_end, PLAIN, client)
    assert client.reads == [f"/v1/share-links/{PLAIN}"]
    assert [g.get("cursor") for g in client.gets] == [None, "p2"]  # read until met
    assert all(g["limit"] == shares_end.PAGE for g in client.gets)
    assert client.deletes == [f"/v1/research/shares/{PLAIN}"] and answer["ended_now"] is True
    missing = Links([_row("another0000000000000x")], one_read=False)
    with pytest.raises(NotFoundError):
        _end(shares_end, PLAIN, missing)
    assert len(missing.gets) == 2 and missing.deletes == []


def test_a_pasted_link_ends_the_same_link(shares_end):
    client = Links([_row(PLAIN)])
    _end(shares_end, f"https://app.usekeel.io/share/{PLAIN}?ref=AB12&ch=x", client)
    assert client.deletes == [f"/v1/research/shares/{PLAIN}"]


def test_an_ended_link_sends_nothing(shares_end):
    client = Links([_row(PLAIN, state="ended")])
    answer = _end(shares_end, PLAIN, client)
    assert client.deletes == []
    assert answer["ended_now"] is False and answer["state"] == "ended"
    assert answer["view"]["markdown"].startswith("This link was already ended; nothing was sent.")


def test_a_link_not_in_the_list_is_not_found_and_nothing_is_sent(shares_end):
    client = Links([_row("another0000000000000x")])
    with pytest.raises(NotFoundError) as refused:
        _end(shares_end, PLAIN, client)
    # The route's coded refusal is the answer: one read, no page of the list, nothing sent.
    assert client.deletes == [] and client.gets == [] and len(client.reads) == 1
    assert "nothing was ended" in str(refused.value)


def test_a_row_naming_another_links_call_is_refused_unsent(shares_end):
    client = Links([_row(PLAIN, path="/v1/research/shares/someoneelse000000000")])
    with pytest.raises(KeelError) as refused:
        _end(shares_end, PLAIN, client)
    assert refused.value.error_code == "unexpected_response" and client.deletes == []


def test_the_list_names_the_tool(shares_end):
    from keel.tools.outcomes import shares_list

    client = Links([])
    text = shares_list._handler({}, ToolContext(api_client=client)).to_envelope()["view"][
        "markdown"
    ]
    assert text.splitlines()[-1].startswith('keel_shares_end(share_id="…") ends one')


def test_a_dash_id_prints_after_the_dashes(shares_end):
    from keel.tools.outcomes._research_commands import cli_call

    assert cli_call("keel_shares_end", {"share_id": DASH}) == f"keel share end -- {DASH}"
    assert cli_call("keel_shares_end", {"share_id": PLAIN}) == f"keel share end {PLAIN}"


def test_the_formatter_writes_the_flag_the_cli_registers(paper_sdk_released):
    from keel.tools.outcomes._research_commands import cli_call

    assert "keel_paper_deploy" in OUTCOMES
    assert cli_call("keel_paper_deploy", {"strategy_id": "str_x", "simulated_capital": 1000}) == (
        "keel paper deploy str_x --capital 1000"
    )


# ── The other share commands: a pasted link, and a dash id in the printed copy command ────────────────────────


class Unpublish:
    def __init__(self):
        self.deletes: list[str] = []

    def delete(self, path, **params):
        self.deletes.append(path)
        return {"share_id": PLAIN, "revoked": True}


def test_unpublish_takes_a_pasted_link_while_level_1_is_on():
    """Seeded red: `route` sending `args[key]` unparsed reds the on arm; the off arm (today's) stays green."""
    handler = OUTCOMES["keel_screener_unpublish"].handler
    on = Unpublish()
    with _toolsets.level1_context(
        _toolsets.Level1State(on=True, capabilities=frozenset({"shares"}))
    ):
        handler(
            {"share_id": f"https://app.usekeel.io/share/{PLAIN}?ref=AB12"},
            ToolContext(api_client=on),
        )
    assert on.deletes == [f"/v1/screener-shares/{PLAIN}"]
    off = Unpublish()
    with _toolsets.level1_context(_toolsets.LEVEL1_OFF):
        handler({"share_id": PLAIN}, ToolContext(api_client=off))
    assert off.deletes == [f"/v1/screener-shares/{PLAIN}"]


def test_the_screen_copy_command_puts_a_dash_id_after_the_dashes():
    from keel.tools.outcomes import screener_view

    for share, printed in (
        (DASH, f"keel screener copy -- {DASH}"),
        (PLAIN, f"keel screener copy {PLAIN}"),
    ):
        with pytest.raises(KeelError) as refused:
            screener_view._shared_view_source_refusal(share)
        assert f"`{printed}`" in refused.value.suggestion


def test_the_study_share_reads_take_a_pasted_link(monkeypatch):
    """Seeded red: `research_get._handler` and `research_cli._copy` sending the value unparsed red the on arm; the
    off arm (today's: the value as given) stays green."""
    from keel.tools.outcomes import research_cli, research_get

    link = f"https://app.usekeel.io/share/{STUDY_SHARE}?ref=AB12"
    seen: list = []

    class Stop(Exception):
        pass

    def read_study(args, ctx, **kw):
        seen.append(args["share_id"])
        raise Stop

    def call(ctx, method, path, **kw):
        seen.append(path)
        raise Stop

    monkeypatch.setattr(research_get, "read_study", read_study)
    monkeypatch.setattr(research_cli, "call", call)
    for state, expected in (
        (_toolsets.Level1State(on=True, capabilities=frozenset({"shares"})), STUDY_SHARE),
        (_toolsets.LEVEL1_OFF, None),
    ):
        seen.clear()
        with _toolsets.level1_context(state):
            for run in (
                lambda: research_get._handler({"share_id": link}, ToolContext(api_client=None)),
                lambda: research_cli._copy({"share_id": link}, ToolContext(api_client=None)),
            ):
                with pytest.raises((Stop, KeelError)):
                    run()
        if expected:
            assert seen == [STUDY_SHARE, f"/v1/research/shares/{STUDY_SHARE}/copies"]
        else:
            assert (
                STUDY_SHARE not in seen
            )  # off: the link is sent as given, or refused as one segment
