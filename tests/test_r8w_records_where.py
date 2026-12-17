"""Where a recorded decision is seen, said in the answers (R8W item 6; host walk 2026-12-16b, claude.ai P6).

The agent recorded a decision with ``keel_record``, was asked "Where do I see my notes?", read the strategy's notes
(``notes: []``) and answered "your notes list is empty … I saved it as a decision record, which Keel keeps
separately", "I can't see the app's layout", and offered to write the same text a second time. Level 3 (L3A) linked
``keel_record``'s ``hero_url`` to ``/records`` and put ``records_line`` on ``keel_find`` and the notes tools; the
record's own answer still named no page in words (only "View in Keel: <url>"), and an empty notes read said nothing
of where records are. Now:

* ``keel_record`` (every kind, a decision included) carries ``records_line``, narrowed as its ``hero_url`` is;
* ``keel_strategy_notes_read`` with no notes carries ``no_notes_line`` beside ``records_line``: records written with
  keel_record are kept apart from notes, and the records page lists both. A read that has notes does not.

Level 1 only (keel_record and the page exist only there); off, the notes read is today's (no key added).

SEEDS (each reversed by reversing the edit):
  * ``record._handler`` without the ``"records_line"`` entry -> the decision and preference arms red.
  * ``strategy_memory._read_handler`` without the ``no_notes_line`` assignment -> the empty-read arm red; the
    read-with-notes control and the off control stay green.
"""

from __future__ import annotations

import pytest
from keel.tools.outcomes import OUTCOMES, _toolsets
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes.record import RECORDS_LINE
from keel.tools.outcomes.strategy_memory import NO_NOTES_LINE


APP = "https://staging-app.example.test"
STRATEGY = "str_01m9xwdkz153cwk5qcv57sshzm"
ON = _toolsets.Level1State(on=True, capabilities=frozenset({"find", "overview", "records"}))
OFF = _toolsets.LEVEL1_OFF


class Client:
    def __init__(self, answers):
        self.answers = answers

    def get(self, path, **params):
        return self.answers[("GET", path)]

    def post(self, path, json=None, **params):
        return self.answers[("POST", path)]


def call(name, args, client, state=ON):
    with _toolsets.level1_context(state):
        return (
            OUTCOMES[name].handler(args, ToolContext(api_client=client, app_url=APP)).to_envelope()
        )


@pytest.fixture(autouse=True)
def _registered():
    import keel.tools.outcomes.record  # noqa: F401
    import keel.tools.outcomes.strategy_memory  # noqa: F401


def _record(kind, about=("strategy", STRATEGY), **more):
    return {
        "record_id": "rec_" + "a" * 26,
        "origin": "record",
        "kind": kind,
        "about": {"kind": about[0], "ref": about[1]} if about else None,
        "author_role": "agent",
        "source": "mcp_listed",
        "created_at": "2026-12-16T10:00:00+00:00",
        **more,
    }


def test_a_decision_record_names_the_records_page():
    client = Client({("POST", "/v1/records"): _record("decision", choice="keep")})
    env = call("keel_record", {"kind": "decision", "about": STRATEGY, "choice": "keep"}, client)
    page = f"{APP}/records?about={STRATEGY}"
    assert env["hero_url"] == page
    assert env["records_line"] == RECORDS_LINE.format(url=page)


def test_a_preference_names_the_preferences_page():
    pref = _record("preference", about=None, prefers={"name": "cash", "value": 10000.0})
    client = Client(
        {("POST", "/v1/records"): pref, ("GET", "/v1/records/preferences"): {"preferences": []}}
    )
    env = call("keel_record", {"kind": "preference", "prefers": {"name": "cash", "value": 1}}, client)
    assert env["records_line"] == RECORDS_LINE.format(url=f"{APP}/records?kind=preference")
    assert env["hero_url"] == f"{APP}/records?kind=preference"


def _notes(notes):
    return Client(
        {
            ("GET", f"/v1/strategies/{STRATEGY}/memory"): {
                "strategy_id": STRATEGY,
                "data": notes,
                "notes": notes,
                "last_updated": None,
            }
        }
    )


def test_an_empty_notes_read_says_records_are_kept_apart():
    env = call("keel_strategy_notes_read", {"strategy_id": STRATEGY}, _notes([]))
    assert env["notes"] == []
    assert env["no_notes_line"] == NO_NOTES_LINE
    assert "keel_record" in NO_NOTES_LINE and "records page lists both" in NO_NOTES_LINE
    assert env["records_line"].endswith(f"{APP}/records?about={STRATEGY}")


def test_control_a_read_with_notes_carries_no_such_line():
    note = {"memory_id": "mem_1", "content": "kept the buffer at 0.3", "created_at": "2026-12-16T10:00:00Z"}
    env = call("keel_strategy_notes_read", {"strategy_id": STRATEGY}, _notes([note]))
    assert env["notes"] and "no_notes_line" not in env and "records_line" in env


def test_control_level1_off_is_todays_answer():
    env = call("keel_strategy_notes_read", {"strategy_id": STRATEGY}, _notes([]), state=OFF)
    assert "no_notes_line" not in env and "records_line" not in env
