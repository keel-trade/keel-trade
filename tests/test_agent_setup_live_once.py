"""The package's agent setup guide states the live boundary once (Q-1469, AS-14).

``packages/keel-trade/docs/agent-setup.md`` is hand-written and carries no
agent-surface block, so the surface gate's AS-14 arm (``as14_errors`` in
``scripts/check_surface_routing.py``, which needs the generated handoff
sentence) does not read it. Its one statement is the paper line
``test_docs_paper_rows.py`` already pins ("live deploys hand off to the web
app"). Until 2026-12-16 a "## Live Safety" section restated it as a procedure
("places no orders", "do not try to deploy in the terminal", "NOT the way to go
live"). This file holds the guide to one statement with the checker's own
patterns, so the two cannot disagree about what a statement is.

Seed: the old section put back reds ``test_the_guide_states_the_live_boundary_once``.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest


SDK_ROOT = Path(__file__).resolve().parents[1]
GUIDE = SDK_ROOT.parent / "docs" / "agent-setup.md"
CHECKER_PATH = SDK_ROOT / "scripts" / "check_surface_routing.py"
#: The one statement, pinned for the paper rows as well.
ONE_STATEMENT = "Paper runs complete in band; live deploys hand off to the web app."


def _checker():
    spec = importlib.util.spec_from_file_location("check_surface_routing", CHECKER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _statements(text: str) -> tuple[list[str], list[str], list[str]]:
    checker = _checker()
    prose = checker._as14_prose(text)
    flat = re.sub(r"\s+", " ", prose)
    return (
        [m.group(0) for m in checker._AS14_MENTION_RE.finditer(flat)],
        [m.group(0) for m in checker._AS14_PROHIBITION_RE.finditer(flat)],
        [m.group(0) for m in checker._AS14_SAFETY_HEADING_RE.finditer(prose)],
    )


def test_the_guide_states_the_live_boundary_once():
    if not GUIDE.exists():  # pragma: no cover - the SDK published alone
        pytest.skip("monorepo only")
    text = GUIDE.read_text()
    assert text.count(ONE_STATEMENT) == 1
    mentions, prohibitions, headings = _statements(text)
    # Non-vacuity: the patterns see the one statement itself.
    assert mentions == ["live deploys"], mentions
    assert prohibitions == [], prohibitions
    assert headings == [], headings


def test_the_patterns_red_the_old_section_and_keep_the_paper_line():
    """Proof it can fail, on the guide's own former words; control: the paper
    line alone is one statement."""
    old = (
        "## Live Safety\n\n"
        "Going live is a human action in the Keel web app. `keel_live_deploy` places no\n"
        "orders and enumerates no accounts. Relay the `action_url` in prose; do not try\n"
        "to deploy in the terminal. The ceremony is NOT the way to go live.\n"
    )
    mentions, prohibitions, headings = _statements(ONE_STATEMENT + "\n\n" + old)
    assert len(mentions) > 1, mentions
    assert {"places no orders", "do not try to deploy", "NOT the way to go live"} <= set(
        prohibitions
    )
    assert headings == ["## Live Safety"]
    assert _statements(ONE_STATEMENT) == (["live deploys"], [], [])
