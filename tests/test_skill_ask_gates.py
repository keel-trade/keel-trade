"""QD-103 (founder, 2026-12-15): skills carry no ask-gate.

"we cant direct ... why would we wait, we shouldnt be asking user here, claude already will ask for many command ...
we want proactive for most all things, except a user goes live." A skill never makes the agent hold for the person's
yes before it builds, runs, saves, forks, compares or starts paper; the host already asks before the tool calls it
should. Going live with real money stays the person's step, stated as a fact. Guard G7's request rule
(``test_surface_layers``: a write into the account or a report to Keel follows the person's request) is a different
rule and stays.

SEEDS (FR1 lane P, 2026-12-15): HEAD's nine SKILL.md files (before this change) red ``test_skills_carry_no_ask_gate``
on 20 sentences across seven skills; the control arms hold both ways.
"""

from __future__ import annotations

import re
from pathlib import Path

from tests._surface_fixtures import sentences


ASK_GATE_RE = re.compile(
    r"\bask (?:the user|the person|them) (?:whether|which|before|first)\b"
    r"|\bconfirm (?:first|which)\b|\bonce (?:the user|they|the person) agrees?\b"
    r"|\bwaits? for (?:the )?(?:user|person)'s (?:approval|yes|go-ahead)\b"
    r"|\bonly on (?:a )?yes\b|\bthen ask\b|\bwant me to\b|\bagree the\b"
    r"|\blet the user scope\b|\bnever \w+ (?:one|it|anything) unasked\b"
    r"|\b(?:backtest|run) only when asked\b|\bwhen the user wants one\b"
    r"|\boffer (?:to|the|running)\b",
    re.IGNORECASE,
)


def ask_gates(text: str) -> list[str]:
    return [s for s in sentences(text) if ASK_GATE_RE.search(s)]


def test_skills_carry_no_ask_gate():
    """Every SKILL.md, level 1 on and off text alike (the file, not the listed
    render, so the level 1 fenced text is read too).

    # SEED: restore "start once the user agrees" in overfit-check, or "Backtest
    only when asked." in strategy-creation → red naming that sentence."""
    root = Path(__import__("keel").__file__).parent / "skills"
    files = sorted(root.glob("*/SKILL.md"))
    hits = [f"{f.parent.name}: {s[:160]}" for f in files for s in ask_gates(f.read_text())]
    assert not hits, "skills hold the agent for the person's yes (QD-103):\n" + "\n".join(hits)
    # Non-vacuity, on quantities no seed moves: every skill read, in full.
    assert len(files) == 9, [f.parent.name for f in files]
    assert sum(len(sentences(f.read_text())) for f in files) >= 600


def test_ask_gate_control_arms():
    gated = (
        "Before starting, say how many runs it needs and which windows, and start once the user agrees.",
        "Backtest only when asked.",
        "A larger change is proposed and waits for the user's approval.",
        "Only when it cannot be composed, build the nearest, name the gap and why, then ask.",
        "`keel_strategy_search(limit=5)` and confirm which one.",
        "At the saved-screen limit, offer running it without saving, or replacing one of theirs; never delete one unasked.",
    )
    plain = (
        "Before starting, say how many runs it needs and which windows.",
        "Going live is the person's step in the Keel web app.",
        "`bar_offset` only when asked.",
        "Save or run with it, without asking first, and say in one line what was kept.",
        "When the user asks to save it, `keel_strategy_notes_add` stores one note.",
        "A larger change is its own version: earlier versions stay restorable.",
    )
    assert [g for g in gated if not ask_gates(g)] == []
    assert [p for p in plain if ask_gates(p)] == []
