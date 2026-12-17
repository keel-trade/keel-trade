"""The package readme describes; it does not tell the agent to ask (Q-10310, QD-103).

QD-103: knowledge, skills, instructions and answers describe; they never tell the
agent to ask, wait, confirm or tell the person, and the one yes that stays is
going live with real money. ``AGENTS.md`` here is the package readme and the
agent's first read. Until 2026-12-16 it said "Share only when the user
explicitly asks", "Do not create public share links unless the user asks" and
"add it only after the user has confirmed ... explaining what to ask the user"
(written 2026-05-23, before QD-103; the QD-103 sweep covered served texts, and
nothing read this file for the form). The facts stay: what a share publishes,
which commands take ``--yes`` in agent mode and what the CLI returns without it,
and that acting on real positions is the person's call.

Seed: the old step 11 put back reds ``test_the_readme_tells_the_agent_to_ask_nothing``.
"""

from __future__ import annotations

import re
from pathlib import Path


README = Path(__file__).resolve().parents[1] / "AGENTS.md"

#: The forms that make an agent stop and ask (or wait for a confirmation).
ASKING = re.compile(
    r"\bonly when the user\b"
    r"|\bunless the user (?:explicitly )?asks\b"
    r"|\bonly after the user\b"
    r"|\bwhat to ask the user\b"
    r"|\bask the user\b",
    re.IGNORECASE,
)


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def test_the_readme_tells_the_agent_to_ask_nothing():
    text = _flat(README.read_text(encoding="utf-8"))
    assert ASKING.findall(text) == []
    # Non-vacuity: the facts the old lines carried are still stated.
    assert "`keel_share_create` publishes a strategy or a backtest at a public" in text
    assert "take `--yes` in agent mode" in text
    assert "`cli_confirmation_required`" in text
    assert "the person's call" in text


def test_the_pattern_reds_the_old_lines_and_keeps_the_facts():
    for old in (
        "11. Share only when the user explicitly asks, via `keel_share_create`.",
        "- Do not create public share links unless the user asks.",
        "Agents should add it only after the user has confirmed the action.",
        "a structured `cli_confirmation_required` error explaining what to ask the user.",
    ):
        assert ASKING.search(old), old
    for fact in (
        "11. `keel_share_create` publishes a strategy or a backtest at a public usekeel.io/share page.",
        "Destructive CLI commands take `--yes` in agent mode.",
        "Acting on a running strategy's real positions is the person's call.",
    ):
        assert not ASKING.search(fact), fact
