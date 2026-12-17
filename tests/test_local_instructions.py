"""The local server's instructions carry the PAPER, SCREENS and RESEARCH lines (round L2, L2-82).

The Opus audit's A-23 said the local server's instructions lack the three lines the hosted connector has. The
session record (`keel-artifacts/projects/fable/quant-direction-and-plans/level-2-runs/
_lane-D-instructions-received/`, 2026-12-15) says otherwise: a local `keel mcp serve` whose caller is served
Research, with `keel_paper_deploy` loaded (the default toolsets), handed Claude Code all three, whole. The server
already passes ``research_served`` from its caller's ``/v1/me`` and ``paper_loaded`` from its own toolsets; the
SCREENS line is on every full profile. These tests pin that, on the path the server takes (``create_server``), so
the lines cannot drop silently. Already so with level 1 off; nothing here is behind the switch.

L2-79 (06 §4), with level 1 on and on the local server only: the build line also names a screen or a signal, and a
caller served Research gets one clause for studies (plan a template with ``show_source``, edit its source). Off, and
on every hosted or listed string, today's bytes (``tests/test_instructions_cut.py`` holds the goldens).
"""

from __future__ import annotations

import pytest
from keel.tools.outcomes import _bootstrap
from keel.tools.outcomes._toolsets import Level1State, level1_context, research_served_context

from pipeline_engine.reference.system import assemble


_LOCAL_ENV = ("KEEL_EXECUTION_MODE", "KEEL_SERVER_PROFILE", "KEEL_TOOLSETS", "KEEL_LISTED_CLIENT")


@pytest.fixture
def local_server_env(monkeypatch):
    """A local ``keel mcp serve``: not hosted, not the listed profile, the default toolsets."""
    for name in _LOCAL_ENV:
        monkeypatch.delenv(name, raising=False)
    _bootstrap()


_LEVEL1_ON = Level1State(on=True)


def _served_instructions(*, research: bool, level1: bool = False) -> str:
    from keel.mcp.server import create_server

    with research_served_context(research):
        if not level1:
            return create_server().instructions
        with level1_context(_LEVEL1_ON):
            return create_server().instructions


def _line(section_id: str) -> str:
    return assemble.section(section_id).terse


def test_a_local_caller_served_research_gets_the_paper_screens_and_research_lines(
    local_server_env,
) -> None:
    text = _served_instructions(research=True)
    for section_id in ("paper", "screens", "research"):
        assert assemble.section(section_id).terse in text, section_id
    assert (
        "keel_screener_run" in text and "keel_research_plan" in text and "keel_paper_deploy" in text
    )
    # The full-local profile, not the hosted one (its SURFACE line), and inside the cut.
    assert assemble.section("surface-local").terse in text
    assert assemble.host_chars(text) <= assemble.INSTRUCTIONS_MAX_CHARS


def test_a_local_caller_not_served_research_has_no_research_line(local_server_env) -> None:
    """Control: the RESEARCH line follows the caller's ``/v1/me``; PAPER and SCREENS do not depend on it."""
    text = _served_instructions(research=False)
    assert assemble.section("research").terse not in text
    for section_id in ("paper", "screens"):
        assert assemble.section(section_id).terse in text, section_id


# ─── L2-79: the local build line with level 1 on ─────────────────────────


def test_level1_on_the_local_build_line_names_a_screen_or_signal_and_a_study(
    local_server_env,
) -> None:
    off = _served_instructions(research=True)
    on = _served_instructions(research=True, level1=True)
    # Round L2 integrator: the two lines live in screens_core.md and research_core.md (every file under system/ is a
    # chat strategy prompt carrier, which carries no screen or research text), so they follow the SCREENS and
    # RESEARCH lines and the build line is today's.
    assert _line("sequence") in off and _line("sequence") in on
    assert _line("screens-local-level1") in on and _line("study-local-level1") in on
    assert "A signal is built the same way as a screen" in on and "show_source" in on
    # Only the two lines joined; the first 512 characters, the PAPER, SCREENS and RESEARCH lines and the cut hold.
    assert (
        on.replace("\n\n" + _line("screens-local-level1"), "").replace(
            "\n\n" + _line("study-local-level1"), ""
        )
        == off
    )
    assert on[: assemble.HEAD_MAX_CHARS] == off[: assemble.HEAD_MAX_CHARS]
    for section_id in ("paper", "screens", "research"):
        assert _line(section_id) in on, section_id
    assert assemble.host_chars(on) <= assemble.INSTRUCTIONS_MAX_CHARS
    # The base register's own lint (no directive, imperative or opinion word) passes on the new string.
    violations, scanned = assemble.register_violations({"full-local level1": on})
    assert not violations and scanned == 1


def test_level1_on_without_research_has_no_study_clause(local_server_env) -> None:
    """Control: a caller not served Research is never pointed at keel_research_plan."""
    on = _served_instructions(research=False, level1=True)
    assert _line("screens-local-level1") in on
    assert _line("study-local-level1") not in on and "keel_research_plan" not in on


def test_level1_never_moves_a_hosted_string(monkeypatch) -> None:
    """A hosted server builds the same string whatever the bound caller's level 1 says."""
    from keel.mcp.server import instructions_for

    for name in _LOCAL_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("KEEL_EXECUTION_MODE", "hosted")
    _bootstrap()
    off = instructions_for(research_served=True)
    with level1_context(_LEVEL1_ON):
        on = instructions_for(research_served=True)
    assert on == off
    assert (
        _line("surface-hosted") in off and _line("sequence") in off
    )  # not vacuous: the hosted string


def test_the_served_document_never_carries_a_level1_line() -> None:
    """``keel_help topic=operating_core`` serves the base document; the level 1 lines are instructions variants of
    the build line it already serves, so it is today's on every profile and with no profile."""
    level1_lines = (_line("screens-local-level1"), _line("study-local-level1"))
    documents = {None: assemble.base_document()} | {
        p: assemble.base_document(profile=p, paper_loaded=True) for p in assemble.PROFILE_TAGS
    }
    for profile, document in documents.items():
        assert not [line for line in level1_lines if line in document], profile
    assert _line("sequence") in documents[None] and len(documents) == 4  # not vacuous
