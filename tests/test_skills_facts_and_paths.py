"""Three skill lines the sweeps left (open list L4-18, L4-19 and L3-32's skill half).

* L4-18 (FR3-integrator §10 item 2, QD-103): screen-creation and recover-from-error still told the agent "Don't split
  the screen into several runs to get past the limit" (and "Say the limit once"). The fact form is FR3's served
  wall line: a screen split into several runs to get past the limit goes around the plan.
* L4-19 (F128): portfolio-review named ``~/.keel/context.md`` for ``keel://context/user``, which reads
  ``context.md`` in the Keel config directory since L2-45 (``$KEEL_CONFIG_DIR``, else ``~/.keel``).
* L3-32 (Q-6787, research-lab "Show, don't judge"): overfit-check gave Keel's verdict, ROBUST / MIXED / OVERFIT, with
  "a yellow flag; two are red" and "robust to ±20% or it is not an edge". It now reports what held and what moved
  against the person's own bar, with no grade. (The in-app half, chat-api's show_failure_modes, is lane LN4-C's.)

All three are level 1 off text (the level 1 renderings of portfolio-review and overfit-check are withheld), so
``fixtures/skills_level1_off_golden.json`` is rebased on purpose for the seven renderings that moved.

SEEDS (2026-12-16, each reversed by reversing the exact edit, sha checked): screen-creation's old line back reds
the split arm; portfolio-review's ``(`~/.keel/context.md`)`` back reds the path arm; overfit-check's "give one verdict
(ROBUST / MIXED / OVERFIT)" back in its description reds the grade arm. Each seed also reds the golden arm.
"""

from __future__ import annotations

import re
from pathlib import Path

import keel
from keel.skills import compose_skill


SKILLS = Path(keel.__file__).parent / "skills"


def _file(name: str) -> str:
    return (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")


def test_the_coin_limit_lines_are_facts() -> None:
    for name in ("screen-creation", "recover-from-error"):
        text = " ".join(_file(name).split())
        assert "SCREEN_COINS_OVER_PLAN" in text, name  # not vacuous: the coin-limit passage is read
        assert "Don't split" not in text and "Say the limit once" not in text, name
        assert "split into several runs to get past the limit goes around the plan" in text or (
            "split into several runs to get past the limit, or the coins left out run as further screens, goes "
            "around the plan" in text
        ), name


def test_portfolio_review_names_the_config_directory() -> None:
    body = compose_skill("portfolio-review", profile="full", level1=False)
    assert "keel://context/user" in body  # not vacuous: the full profile's local paragraph is rendered
    assert "`$KEEL_CONFIG_DIR`" in body
    assert "(`~/.keel/context.md`)" not in body


_GRADE = re.compile(r"\b(?:ROBUST|MIXED|OVERFIT)\b|yellow flag|two are red|or it is not an edge|one verdict")


def test_overfit_check_gives_no_grade() -> None:
    text = _file("overfit-check")
    assert "## Step 5" in text and "description:" in text  # not vacuous: the whole file, frontmatter included
    assert not _GRADE.findall(text), _GRADE.findall(text)
    assert "the person's own bar" in " ".join(text.split("---")[1].split())  # the description
    assert "No grade is given." in " ".join(text.split())


def test_control_the_grade_pattern_matches_the_old_words() -> None:
    old = (
        "give one verdict (ROBUST / MIXED / OVERFIT). Sign of returns: one negative disjoint window is a yellow "
        "flag; two are red. Parameter sensitivity: robust to ±20% or it is not an edge."
    )
    assert len(_GRADE.findall(old)) == 7
    assert not _GRADE.findall("A fragile result is answered with robustness, and overfitting is a question.")
