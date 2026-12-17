"""What an agent reads for a study plan that is not ready (research spec 14 §3.3 "Not ready, issues"; Q-8790).

Until Q-8790 a refused plan read ``Plan refused: N issues; nothing was planned or spent.``, one line per error, then
``Fix each, then plan again.``, and it dropped what Keel had noted (a refused plan carried no notes). On the MCP wire
it now reads: ``Not ready: N thing(s) to fix; nothing was planned or spent.``, one line per error with its fix and its
valid values, one ``Noted: …`` line per served note, the next call, then ``View in Keel``. The words ride the text
block and ``structuredContent.message`` (the one channel ChatGPT keeps when a card draws). The CLI keeps 07 §4.12's
"Plan refused: …" (``test_research_commands``, and the byte pin in ``test_research_plan_issues_not_is_error``).

Every arm calls the real tool through the real server (``keel.mcp.server.create_server``), keel-api answered by a
fake client that refuses with the 422 body.

SEEDS (each reversed by reversing the edit, md5 checked, 2026-12-03):
  * ``plan_not_ready`` without its ``message`` rewrite -> the six text arms red on their first line ("Plan
    refused: …" or the run route's fallback words); the two controls stay green.
  * ``not_ready_text`` without its ``Noted:`` lines -> the five arms that carry a note red; the one-issue arm and the
    two controls stay green.
"""

from __future__ import annotations

import pytest
from keel.errors import translate_http_error

from .test_research_refusal_card import APP, _dumps, _served_call, _words


REF = "str_momrot0000000000000000000@3"
COIN = {
    "code": "STUDY_COINS_UNKNOWN",
    "path": "/run/coins",
    "message": "MOG is not a coin Keel has data for.",
    "severity": "error",
    "valid": ["MOG-PERP", "MOGU", "MOODENG"],
}
AXIS = {
    "code": "STUDY_AXES_NOT_A_SETTING",
    "path": "/steps/map/axes/0",
    "message": "“band” is not one of the settings of Momentum rotation.",
    "severity": "error",
    "suggestion": "Send one of its settings.",
    "valid": ["ROC.period", "TopN.n"],
}
NOTE = {
    "code": "STUDY_PLAN_HISTORY",
    "path": "/run/days",
    "message": "Keel's data starts on May 12, 2023, so the study starts there.",
    "severity": "warning",
}
ARGS = {"template": "map", "subjects": [f'Strategy("{REF}")'], "axes": ["band=1,2,3"]}


def _refused(monkeypatch, profile: str, detail: dict, tool: str = "keel_research_plan", args=None):
    call, client = _served_call(monkeypatch, profile, detail, status=422)
    result = call(tool, dict(args or ARGS))
    assert client.paths, "the handler reached keel-api"  # non-vacuity
    return result


@pytest.mark.parametrize("profile", ["full", "listed"])
def test_two_issues_and_a_note_read_in_spec_order(monkeypatch, profile) -> None:
    detail = {"code": COIN["code"], "issues": [COIN, AXIS, NOTE]}
    result = _refused(monkeypatch, profile, detail)
    lines = _words(result.content[0].text).splitlines()
    assert lines[:6] == [
        "Not ready: 2 things to fix; nothing was planned or spent.",
        "/run/coins · MOG is not a coin Keel has data for.",
        "valid (3): MOG-PERP, MOGU, MOODENG",
        "/steps/map/axes/0 · “band” is not one of the settings of Momentum rotation. Send one of its settings.",
        "valid (2): ROC.period, TopN.n",
        "Noted: Keel's data starts on May 12, 2023, so the study starts there.",
    ]
    assert lines[-1] == f"View in Keel: {APP}/research"
    # one call sits between the notes and the link, the read of the subject's addresses (spec 14 §3.6: an axis
    # issue), said once; no general help topic
    assert lines[6:-1] == [
        f"The addresses of {REF}: " + 'keel_research_get(subject="Strategy(\\"' + REF + '\\")")'
    ]
    assert "Fix each, then plan again." not in lines and not any("Plan refused" in x for x in lines)
    # the same words where ChatGPT reads them
    structured = result.structured_content
    assert structured["message"].splitlines()[:6] == lines[:6]
    assert structured["ready"] is False and result.is_error is False


def test_one_issue_reads_one_thing(monkeypatch) -> None:
    result = _refused(monkeypatch, "listed", {"code": COIN["code"], "issues": [COIN]})
    assert _words(result.content[0].text).splitlines()[0] == (
        "Not ready: 1 thing to fix; nothing was planned or spent."
    )


def test_notes_served_beside_the_issues_are_noted_once(monkeypatch) -> None:
    """Lane A may serve a refused plan's notes as warning issues or as ``detail.notes`` (sentences, or rows with a
    ``message``): each is one ``Noted:`` line, as served, and a note served both ways is said once."""
    said = NOTE["message"]
    other = "The days end on Dec 2, 2026, the last day Keel has data for."
    detail = {
        "code": COIN["code"],
        "issues": [COIN, NOTE],
        "notes": [said, {"message": other}, "", None],
    }
    lines = _words(_refused(monkeypatch, "listed", detail).content[0].text).splitlines()
    assert [x for x in lines if x.startswith("Noted: ")] == [f"Noted: {said}", f"Noted: {other}"]


@pytest.mark.parametrize("max_runs", [None, 30])
def test_the_run_tools_direct_form_reads_the_same_words(monkeypatch, max_runs) -> None:
    """``keel_research_run`` sent the study itself compiles the same plan (with ``max_runs`` through the run route,
    without it through the plan route, Q-8430): its not-ready text is the plan tool's. Until Q-8790 the run route's
    refusal read the body's fallback words and no issue line."""
    args = {**ARGS, **({"max_runs": max_runs} if max_runs is not None else {})}
    detail = {"code": COIN["code"], "issues": [COIN, NOTE]}
    result = _refused(monkeypatch, "listed", detail, tool="keel_research_run", args=args)
    assert _words(result.content[0].text).splitlines()[:4] == [
        "Not ready: 1 thing to fix; nothing was planned or spent.",
        "/run/coins · MOG is not a coin Keel has data for.",
        "valid (3): MOG-PERP, MOGU, MOODENG",
        f"Noted: {NOTE['message']}",
    ]


def test_control_the_cli_keeps_its_words() -> None:
    """Control: the envelope the CLI prints is not the wire's: 07 §4.12's lead, its closing line, and no note."""
    from keel.tools.outcomes._research_commands import apply_research_refusal

    detail = {"code": COIN["code"], "issues": [COIN, NOTE]}
    err = translate_http_error(422, _dumps({"detail": detail}))
    apply_research_refusal(err, dict(ARGS), app_url=f"{APP}/research", tool="keel_research_plan")
    assert str(err).splitlines() == [
        "Plan refused: 1 issue; nothing was planned or spent.",
        "/run/coins · MOG is not a coin Keel has data for.",
        "valid (3): MOG-PERP, MOGU, MOODENG",
        "Fix each, then plan again.",
    ]


def test_control_a_refusal_with_no_error_issue_keeps_its_served_words(monkeypatch) -> None:
    """Control: a coded 422 that carries no study issue (a stale plan's kind of refusal) is not a plan with issues:
    its served sentence is the text, and it stays an error."""
    result = _refused(
        monkeypatch,
        "listed",
        {"code": "RESEARCH_PLAN_STALE", "message": "The data moved since this plan."},
    )
    assert result.is_error is True
    assert _words(result.content[0].text).splitlines()[0] == "The data moved since this plan."
