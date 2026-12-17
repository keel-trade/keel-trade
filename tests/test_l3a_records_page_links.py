"""The records page in the answers, and no delete from any tool (level 3, spec 03 §7.8 item 1; G1, F-A1, F-T2).

Asked "where do I see my notes?", the agent on the hosted connector said it could not confirm the app shows them
anywhere (F-T2): there was no page, and ``/records`` was the 404 (F-A1). keel-app's ``/records`` now lists every
record, preference version and note; these arms hold the answers that point there:

* ``keel_record``: its ``hero_url`` (and so ``url_line``) is the records page, narrowed to what the record is about,
  or to the preferences for a preference;
* ``keel_find``: an overview, and any answer holding a record or a note, carries ``records_line``; an answer with
  none does not;
* ``keel_strategy_notes_read`` / ``_add``: with level 1 on and ``records`` listed, ``records_line`` narrowed to the
  strategy; off, the answer is today's (no new key).

And the other half of item 1: **no tool can delete a record.** keel-api's ``DELETE /v1/records/{id}`` admits only a
person's own app session (keel-api ``tests/test_records_routes.py`` arm 8 refuses an API key, a Keel OAuth token and
the in-app agent); here, no code in the SDK (the CLI, the local server, the hosted tools) or the MCP server sends a
DELETE to ``/v1/records``, and no registered tool's name offers one.

Seeds (2026-12-16, each reverted by reversing the edit): ``client.delete(f"/v1/records/{rid}")`` added to
``record.py`` reds ``test_no_code_in_the_sdk_or_mcp_server_deletes_a_record``; ``level1_on(RECORDS_CAPABILITY)`` →
``True`` in ``strategy_memory._with_records_line`` reds the off arm; ``holds_records`` answering True for every answer
reds the no-record arm.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from keel.tools.outcomes import OUTCOMES, _toolsets
from keel.tools.outcomes._base import ToolContext


APP = "https://staging-app.example.test"
STRATEGY = "str_01m9xwdkz153cwk5qcv57sshzm"
ON = _toolsets.Level1State(on=True, capabilities=frozenset({"find", "overview", "records"}))
OFF = _toolsets.LEVEL1_OFF
SDK = Path(__file__).resolve().parents[1] / "keel"
MCP = Path(__file__).resolve().parents[4] / "services" / "mcp-server"


class Client:
    def __init__(self, answers):
        self.answers = answers
        self.calls: list[tuple] = []

    def _answer(self, method, path, payload):
        self.calls.append((method, path, payload))
        answer = self.answers[(method, path)]
        return answer(payload) if callable(answer) else answer

    def get(self, path, **params):
        return self._answer("GET", path, params)

    def post(self, path, json=None, **params):
        return self._answer("POST", path, json)


def call(name, args, client, state=ON):
    with _toolsets.level1_context(state):
        return (
            OUTCOMES[name].handler(args, ToolContext(api_client=client, app_url=APP)).to_envelope()
        )


def _record(kind="finding", about=("strategy", STRATEGY), **more):
    return {
        "record_id": "rec_" + "a" * 26,
        "origin": "record",
        "kind": kind,
        "about": {"kind": about[0], "ref": about[1]} if about else None,
        "author_role": "agent",
        "source": "cli",
        "created_at": "2026-12-16T10:00:00+00:00",
        **more,
    }


@pytest.fixture(autouse=True)
def _registered():
    import keel.tools.outcomes.find  # noqa: F401
    import keel.tools.outcomes.record  # noqa: F401
    import keel.tools.outcomes.strategy_memory  # noqa: F401

    for name in ("keel_record", "keel_find", "keel_strategy_notes_read", "keel_strategy_notes_add"):
        assert name in OUTCOMES, name


def test_a_record_links_the_records_page_narrowed_to_its_thing():
    client = Client({("POST", "/v1/records"): _record()})
    env = call("keel_record", {"kind": "finding", "about": STRATEGY, "fact": "f"}, client)
    assert env["hero_url"] == f"{APP}/records?about={STRATEGY}"
    assert env["url_line"] == f"View in Keel: {APP}/records?about={STRATEGY}"


def test_a_preference_links_the_preferences():
    pref = _record(
        kind="preference", about=("account", None), prefers={"name": "cash", "value": 10000.0}
    )
    client = Client(
        {("POST", "/v1/records"): pref, ("GET", "/v1/records/preferences"): {"preferences": []}}
    )
    env = call(
        "keel_record", {"kind": "preference", "prefers": {"name": "cash", "value": 10000}}, client
    )
    assert env["hero_url"] == f"{APP}/records?kind=preference"


def test_find_names_the_page_when_its_answer_holds_records():
    since = {
        "question": "since",
        "cards": [
            {
                "at": "2026-12-15T22:21:37Z",
                "what": "record",
                "ref": "rec_" + "b" * 26,
                "name": "decision",
            }
        ],
        "total": 1,
        "next_cursor": None,
    }
    client = Client({("POST", "/v1/find"): since})
    env = call("keel_find", {"question": "since"}, client)
    assert env["records_line"] == (
        "Records, preferences and notes are listed in Keel, where a preference is changed and a record or note is "
        f"deleted: {APP}/records"
    )


def test_find_says_nothing_of_the_page_when_no_record_is_in_it():
    like = {
        "question": "like",
        "cards": [{"ref": STRATEGY, "kind": "strategy", "name": "Funding carry"}],
        "total": 1,
        "next_cursor": None,
    }
    client = Client({("POST", "/v1/find"): like})
    env = call("keel_find", {"question": "like", "ref": STRATEGY}, client)
    assert (
        "records_line" not in env and env["cards"] == like["cards"]
    )  # control: the answer itself is read


def test_strategy_notes_name_the_page_with_level1_on_and_nothing_off():
    answers = {
        ("GET", f"/v1/strategies/{STRATEGY}/memory"): {
            "strategy_id": STRATEGY,
            "notes": [],
            "last_updated": None,
        },
        ("POST", f"/v1/strategies/{STRATEGY}/memory"): {
            "memory_id": "mem_01JAAAAAAAAAAAAAAAAAAAAAAA"
        },
    }
    line = (
        "Records, preferences and notes are listed in Keel, where a preference is changed and a record or note is "
        f"deleted: {APP}/records?about={STRATEGY}"
    )
    for name, args in (
        ("keel_strategy_notes_read", {"strategy_id": STRATEGY}),
        ("keel_strategy_notes_add", {"strategy_id": STRATEGY, "note": "keeping it"}),
    ):
        on = call(name, args, Client(answers), state=ON)
        assert on["records_line"] == line, name
        off = call(name, args, Client(answers), state=OFF)
        assert "records_line" not in off, name
        # off is today's answer: the same keys as on, less the one line (and, for a read with no notes, the line
        # saying records are kept apart from notes: R8W item 6)
        added = {"records_line", "no_notes_line"} if name.endswith("_read") else {"records_line"}
        assert set(on) - set(off) == added, name
        assert off["hero_url"] == f"{APP}/strategies/{STRATEGY}/edit"


# ── No tool deletes a record ─────────────────────────────────────────────────────────────────────────────────────

#: A DELETE that names the records path, however the call is spelled (``client.delete(...)``, a request with the
#: method, a CLI path), on one line or across a call's arguments.
_DELETES = (
    re.compile(r"\.delete\(\s*f?[\"'][^\"']*/v1/records", re.S),
    re.compile(r"[\"']DELETE[\"'][^)]{0,200}/v1/records", re.S),
    re.compile(r"/v1/records[^)]{0,200}[\"']DELETE[\"']", re.S),
)


def _sources() -> list[Path]:
    roots = [SDK, MCP]
    return [
        p
        for root in roots
        for p in root.rglob("*.py")
        if "__pycache__" not in p.parts and "tests" not in p.parts
    ]


def test_no_code_in_the_sdk_or_mcp_server_deletes_a_record():
    sources = _sources()
    # not vacuous: both trees are read, and the records path is used (the write and the reads)
    assert len(sources) > 200 and any(p.is_relative_to(MCP) for p in sources)
    uses = [p for p in sources if "/v1/records" in p.read_text(encoding="utf-8")]
    assert len(uses) >= 2, uses
    found = [
        p.relative_to(SDK.parent).as_posix() if p.is_relative_to(SDK.parent) else p.as_posix()
        for p in sources
        if any(rx.search(p.read_text(encoding="utf-8")) for rx in _DELETES)
    ]
    assert found == [], (
        f"a tool would delete a record; only the person deletes, in the app: {found}"
    )
    # the patterns see a delete (control)
    assert all(
        rx.search(text)
        for rx, text in zip(
            _DELETES,
            (
                'client.delete(f"/v1/records/{rid}")',
                'client.request("DELETE", f"/v1/records/{rid}")',
                'client.request(f"/v1/records/{rid}", method="DELETE")',
            ),
            strict=True,
        )
    )


def test_no_registered_tool_offers_to_delete_a_record():
    import keel.tools.outcomes as outcomes

    outcomes._bootstrap() if hasattr(outcomes, "_bootstrap") else None
    names = list(OUTCOMES)
    assert len(names) > 40  # not vacuous: the registry is loaded
    offers = [
        n
        for n in names
        if re.search(r"record|note|preference|memory", n)
        and re.search(r"delete|remove|retract|forget|erase", n)
    ]
    assert offers == []
    assert (
        "keel_record" in names and OUTCOMES["keel_record"].annotations["destructiveHint"] is False
    )
