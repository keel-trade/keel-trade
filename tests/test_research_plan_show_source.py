"""``keel_research_plan(show_source=true)`` returns the document Keel built, in the text only (research spec 14
SC-11, §3.7, item 14; Q-8792).

An agent that changes what a study measures sends a whole ``study/1`` document. A plan never returned the one Keel
builds for a study type (``_channels`` drops ``source``; the text printed none), so the agent wrote one from the help
page's two examples: in production 7 of 14 document plans were refused, against 21 of 92 study-type plans. With
``show_source=true`` the text ends, before ``View in Keel``, with one plain line and the served document in a fenced
block. ``structuredContent`` and the card never carry it (D-353).

SEED (reversed by reversing the edit, 2026-12-03): ``plan_result`` ignoring ``show_source`` -> the two text arms
and the two channel arms' non-vacuity red (4 red); the default-off control, the no-source control and the schema arm
stay green (3). The channel half (``source`` never structured) is also pinned by ``test_research_plan_budget``.
"""

from __future__ import annotations

import json

import pytest

from tests.test_research_listed_strip import _call, _everything, _plan_body


SOURCE = 'study/1\nSubjects(v3=Strategy("str_momrot0000000000000000000@3"))\nSteps(base=Backtest(of="v3"))\n'


def _lines(result) -> list[str]:
    return "\n".join(getattr(b, "text", "") or "" for b in result.content or []).splitlines()


def _plan(profile: str, args: dict, body: dict | None = None):
    return _call(
        profile,
        "keel_research_plan",
        {"template": "check", **args},
        body or {**_plan_body(), "source": SOURCE},
    )


@pytest.mark.parametrize("profile", ["listed", "full"])
def test_the_text_ends_with_the_document_before_the_link(profile: str) -> None:
    lines = _lines(_plan(profile, {"show_source": True}))
    head = f"The study document Keel built for this plan ({len(SOURCE)} characters); an edit is sent back as source:"
    at = lines.index(head)
    assert lines[at + 1 : at + 2 + len(SOURCE.splitlines()) + 1] == [
        "```",
        *SOURCE.rstrip().splitlines(),
        "```",
    ]
    assert lines[-1].startswith("View in Keel: ") and lines[at - 1].endswith("runs this plan.")


@pytest.mark.parametrize("profile", ["listed", "full"])
def test_the_document_never_rides_structured_content_or_the_card(profile: str) -> None:
    result = _plan(profile, {"show_source": True})
    meta = getattr(result, "meta", None) or {}
    for carrier in (result.structured_content or {}, meta):
        flat = json.dumps(carrier, default=str)
        assert "Subjects(v3=" not in flat and '"source"' not in flat
    assert len(json.dumps(result.structured_content, separators=(",", ":")).encode()) <= 8_000
    assert "Subjects(v3=" in _everything(result)  # non-vacuity: it is in the text


def test_control_it_is_off_unless_asked_for() -> None:
    for args in ({}, {"show_source": False}):
        said = _everything(_plan("listed", args))
        assert "Subjects(v3=" not in said and "The study document Keel built" not in said


def test_control_an_answer_that_serves_no_source_adds_nothing() -> None:
    body = {k: v for k, v in _plan_body().items() if k != "source"}
    lines = _lines(_plan("listed", {"show_source": True}, body))
    assert not any("The study document Keel built" in x or x == "```" for x in lines)
    assert lines[-1].startswith("View in Keel: ")


def test_the_field_is_the_plan_tools_and_never_reaches_keel_api() -> None:
    from keel.tools.outcomes._output_schemas import RESEARCH_INPUT_SCHEMAS
    from keel.tools.outcomes.research_plan import plan_body

    prop = RESEARCH_INPUT_SCHEMAS["keel_research_plan"]["properties"]["show_source"]
    assert prop["type"] == "boolean" and 20 <= len(prop["description"]) <= 320
    assert "show_source" not in RESEARCH_INPUT_SCHEMAS["keel_research_run"]["properties"]
    assert plan_body({"template": "check", "show_source": True}) == {"template": "check"}
