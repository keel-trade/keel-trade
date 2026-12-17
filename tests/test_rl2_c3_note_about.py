"""Lane C3 of round L2: L2-52 (A-11), a note written with about says where it went and the read that lists it (level 1 on)."""

from __future__ import annotations

from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets


_bootstrap()
ON = _toolsets.Level1State(on=True, capabilities=frozenset(_toolsets.LEVEL1_CAPABILITIES))


# ── L2-52 (A-11): a note written with `about` says where it went and the read that lists it ──


def test_a_note_about_a_thing_names_the_read_that_lists_it():
    """W03 wrote the note, could not read it back with memory-read (it lists the strategy's notes, not records),
    wrote it again and re-read three times."""
    from keel.tools.outcomes import strategy_memory
    from keel.tools.outcomes._base import ToolContext

    class _Client:
        def __init__(self):
            self.calls: list[tuple] = []

        def post(self, path, json=None, **params):
            self.calls.append((path, json))
            return {
                "record_id": "rec_01",
                "kind": "finding",
                "about": {"kind": "version", "ref": "str_a@3"},
                "fact": json["fact"],
            }

    client = _Client()
    with _toolsets.level1_context(ON):
        out = strategy_memory.STRATEGY_MEMORY_WRITE.handler(
            {"strategy_id": "str_a", "note": "Gap 12 bps on day 9.", "about": " str_a@3 "},
            ToolContext(api_client=client),
        ).to_envelope()
    assert [c[0] for c in client.calls] == ["/v1/records"]  # one write, nothing else read
    assert "rec_01" in out["words"] and "str_a@3" in out["words"]
    assert "keel_strategy_notes_read does not list it" in out["words"]
    assert out["more"] == [
        {
            "tool": "keel_find",
            "args": {"question": "near", "ref": "str_a@3"},
            "adds": "the records about it, this one among them",
        }
    ]
    # The read it names takes those arguments.
    find = OUTCOMES["keel_find"].input_schema["properties"]
    assert "near" in find["question"]["enum"] and "ref" in find


def test_a_note_without_about_carries_no_words():
    """Control arm: a strategy note (no `about`) is today's answer."""
    from keel.tools.outcomes import strategy_memory
    from keel.tools.outcomes._base import ToolContext

    class _Client:
        def post(self, path, json=None, **params):
            return {"memory_id": "mem_1", "created_at": "t"}

    with _toolsets.level1_context(ON):
        out = strategy_memory.STRATEGY_MEMORY_WRITE.handler(
            {"strategy_id": "str_a", "note": "n"}, ToolContext(api_client=_Client())
        ).to_envelope()
    assert "words" not in out and "more" not in out
