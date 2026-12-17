"""The two agent entry files state facts, never prohibitions (Q-10942, the rest of Q-10310, QD-103).

QD-103: knowledge, skills, server instructions and answers describe; they never tell the agent to ask, wait or hold,
and a prohibition is kept only as the fact it carries. Q-10310 turned the package readme's share and ``--yes`` lines
into facts and left the rest: the readme's "Do not invent Keel commands" and its "What Not To Do" list, and the
public ``AGENTS.md``'s "create a public link only when requested", "Do not invent wrapper or meta-tool names" (the
hand line and the generated tool inventory's closing line, ``check_surface_routing.py``), "do not assume Claude Code"
and "If a command is not shown by `keel --help`, do not call it". Each is now the fact it carried. The bundled
skills' last four "Do not" lines are read the same way (Q-10944).

SEED (recorded in the commit): "Do not invent Keel commands." put back into the readme reds the readme arm; the
inventory's old closing line put back into ``check_surface_routing.py`` reds the generator arm; the controls (the
facts are present; "Users do not need to run a daemon" is a fact about the person and stays) stay green. Q-10944:
portfolio-review's "do not roll everything up" put back reds the skills arm alone.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest


SDK = Path(__file__).resolve().parents[1]
REPO = SDK.parents[2]
README = SDK / "AGENTS.md"
PUBLIC = REPO / "services" / "keel-site" / "public" / "AGENTS.md"

#: The prohibition and asking forms these files used (QD-103). "do not need" (a fact about the person) is not one.
PROHIBITION = re.compile(
    r"\bDo not (?!need\b)\w+|[;(\u2014]\s*do not \w+|\bdo not (?:call|invent|assume|use|claim|add|try)\b"
    r"|\bonly when requested\b|\bIf unsure\b|\bWhat Not To Do\b",
)
SKILLS = sorted((SDK / "keel" / "skills").glob("*/SKILL.md"))


def _hits(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    return [line.strip() for line in text.splitlines() if PROHIBITION.search(line)]


def test_the_package_readme_states_facts() -> None:
    assert _hits(README) == []


def test_the_skills_state_facts() -> None:
    """The skills' last "Do not" lines (portfolio-review, strategy-fork-and-iterate, deploy-and-monitor,
    recover-from-error's "Do not loop" step) are facts too (non-vacuity: every bundled skill is read)."""
    assert len(SKILLS) >= 9
    assert {str(path.parent.name): _hits(path) for path in SKILLS if _hits(path)} == {}


@pytest.mark.skipif(not PUBLIC.exists(), reason="the public AGENTS.md lives in the monorepo only")
def test_the_public_agents_file_states_facts() -> None:
    assert _hits(PUBLIC) == []


def test_the_generated_inventory_closes_with_a_fact() -> None:
    from tests.test_surface_routing import _load_checker

    block = _load_checker().render_tool_inventory_block()
    assert not PROHIBITION.search(block), block[-300:]
    assert "there is no wrapper or meta-tool" in block


OVERLAY = REPO / "packages" / "keel-trade" / "public-overlay" / "README.md"


def _overlay_section(heading: str) -> str:
    text = OVERLAY.read_text(encoding="utf-8")
    start = text.index(heading)
    end = text.find("\n#", start + len(heading))
    return text[start : end if end != -1 else len(text)]


@pytest.mark.skipif(not OVERLAY.exists(), reason="the public overlay lives in the monorepo only")
def test_the_overlay_bundle_paragraph_points_at_the_one_statement() -> None:
    """Q-1469 (A8): the MCPB paragraph repeated the live boundary as a prohibition ("By default it cannot place
    orders or move funds"); it now points at "What the MCP exposes", the one place that states it."""
    from tests.test_surface_routing import _load_checker

    prohibition = _load_checker()._AS14_PROHIBITION_RE
    bundle = _overlay_section("### Claude Desktop — one-click (MCPB)")
    assert "keel_auth_login" in bundle  # non-vacuity: the arm reads the paragraph
    assert not prohibition.search(bundle), prohibition.search(bundle)
    assert "(#what-the-mcp-exposes)" in bundle
    # Control: the one statement is still there for the pointer to land on, and the pattern reads it.
    assert prohibition.search(_overlay_section("## What the MCP exposes"))


def test_control_the_facts_are_present() -> None:
    readme = README.read_text(encoding="utf-8")
    assert "Every Keel command is in `keel --help`" in readme
    assert "## Current Shapes" in readme
    if PUBLIC.exists():
        public = PUBLIC.read_text(encoding="utf-8")
        assert "`keel_share_create` publishes a strategy or a" in public
        assert "`keel --help` lists every current command" in public
        assert "Users do not need to run a daemon" in " ".join(public.split())


@pytest.mark.parametrize(
    "line",
    [
        "Do not invent Keel commands. If unsure, call `keel_help`.",
        "strategy or backtest); create a public link only when requested, via",
        "If a command is not shown by `keel --help`, do not call it. For current",
        "## What Not To Do",
        "- \"My main account\" means filter to it; do not roll everything up.",
        "## Step 6 \u2014 Do not loop",
    ],
)
def test_control_the_pattern_reads_the_old_lines(line: str) -> None:
    assert PROHIBITION.search(line)
