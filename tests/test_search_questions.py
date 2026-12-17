"""The build-time questions are source, and current (08-search §9.7 stage 3; R37 item 3).

Each section and component carries four or five questions written once from its own text by a model blind to the
gate's query sets (the search lead's d2q sets; one section, written after them, and the four whose text changed since,
were written or checked from today's text by lane RL2b). They are an index field and never served. This file holds
the list of documents whose text changed since their questions were written (or that have none) empty, so a doc or
registry edit says which questions to rewrite.

Proof it can fail: a seeded edit to one section's text and a seeded new component are each named; the unchanged bundle
names none (the control).
"""

from __future__ import annotations

import json

from keel.search import build
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._base import ToolContext


_bootstrap()


def test_every_section_and_component_has_current_questions() -> None:
    assert build.stale_questions() == []


def test_the_questions_cover_the_index() -> None:
    """Non-vacuity: questions for every indexed section and every visible component, four or more each."""
    questions = build.bundled_questions()
    data = build.build_bundled_index()
    sections = [d["id"] for d in data["documents"] if d["kind"] == "section"]
    visible = [
        d["id"] for d in data["documents"] if d["kind"] == "component" and not d.get("deprecated")
    ]
    assert len(sections) > 250 and len(visible) > 250
    assert all(len(questions.get(i, [])) >= 4 for i in sections + visible)
    assert any("questions" in d["f"] for d in data["documents"])


def test_a_changed_section_is_named(monkeypatch) -> None:
    docs = build.bundled_docs()
    # one sentence more in one section's body (its heading, and so its address, unchanged)
    heading = "## Buffered execution (turnover)\n"
    assert heading in docs["risk_management"]
    docs["risk_management"] = docs["risk_management"].replace(
        heading, heading + "\nA sentence the questions were not written from.\n", 1
    )
    monkeypatch.setattr(build, "bundled_docs", lambda data=None: docs)
    stale = build.stale_questions()
    assert stale and all(
        s.startswith("risk_management#") and s.endswith(": changed") for s in stale
    )


def test_a_new_component_is_named(monkeypatch) -> None:
    comps = build.bundled_components() + [{"name": "SeasonalityProbe", "description": "new"}]
    monkeypatch.setattr(build, "bundled_components", lambda data=None: comps)
    assert build.stale_questions() == ["SeasonalityProbe: none"]


def test_the_questions_are_never_served() -> None:
    """A question is index data: no search or help answer quotes one."""
    question = build.bundled_questions()["risk_management#buffered-execution-turnover"][0]
    on = _toolsets.Level1State(on=True, capabilities=frozenset())
    with _toolsets.level1_context(on):
        answers = [
            OUTCOMES["keel_components_search"].handler(
                {"query": "buffer"}, ToolContext(api_client=None)
            ),
            OUTCOMES["keel_help"].handler(
                {"topic": "buffered execution to cut turnover"}, ToolContext()
            ),
        ]
    for answer in answers:
        assert question not in json.dumps(answer.to_envelope(), ensure_ascii=False)
