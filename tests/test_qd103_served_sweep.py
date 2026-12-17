"""QD-103 sweep 2 (round 7 lane W2, 2026-12-16): no served text directs the agent's conduct toward the person.

"we cant direct ... we shouldnt be asking user here ... we want proactive for most all things, except a user goes
live" (QD-103). ``test_qd103_answer_phrasing`` reads five phrases in the plan-limit owners and the outcome tools; this
sweep reads the whole served surface for the whole conduct class:

* every string literal (not a docstring) of the SDK outside ``keel/widgets`` (the cards: lane L3E's, read by their
  own card tests), of mcp-server's ``src``, of ``libs/platform_auth`` and of ``libs/research`` (the words keel-api
  serves the research tools), and
* every markdown line served over MCP or the CLI: the reference sources (``libs/pipeline_engine/reference``,
  ``libs/research/reference``), the SDK's bundled copies (``keel/data``) and the skills.

Keel's in-app chat text (``system/chat``, ``patterns/chat``) is out of scope: the founder confirms in-app prompt
changes, and its directing lines are listed with a proposed fact in
``projects/fable/quant-direction-and-plans/orchestration/qd103-inapp-proposal.md``.

The conduct class: tell or ask the person, wait for them, hold until they agree, offer, and "don't retry" / "do not
block" (a retry's outcome is a fact: "a call before the reset is refused the same way"). A remedy for a call
("Narrow an axis") and going live with real money (the person's step) are not this class.

KEPT is a NAMED list, each with its reason; a kept line that no longer matches reds, so the list cannot outlive what
it excuses.

SEEDS (round 7 W2, each reversed by reversing the exact edit): ``keel/errors.py``'s consumable head back to
"don't retry before the reset" -> ``test_no_served_text_directs_the_agent`` red naming ``errors.py:1966``;
``feedback.py``'s note back to "do not retry and do not block on this — continue with the user's task" -> red naming
it; overfit-check's SKILL.md "say how many runs" -> "ask the user how many runs" (the markdown arm) -> red naming
``SKILL.md:40``; mcp-server's 500 detail with "Tell the user to try later." appended (the hosted arm) -> red naming
``src/errors.py:89``. The population, kept and control arms stay green through every seed.
"""

from __future__ import annotations

import re
from pathlib import Path

from tests.test_qd103_answer_phrasing import answer_strings


REPO = Path(__file__).resolve().parents[4]
SDK = Path(__file__).resolve().parents[1]

#: The conduct QD-103 retires from served text.
DIRECTS = re.compile(
    r"\b(?:do not|don't|never) re-?try\b"
    r"|\bdo not block\b|\bcontinue with the (?:user|person)'s task\b"
    r"|\b(?:ask|tell|confirm with|check with|let) the (?:user|person)\b"
    r"|\bask (?:them|first|before)\b|\btell them\b"
    r"|\bwaits? for the (?:user|person)\b|\bwaits? for (?:the )?(?:user|person)'s\b"
    r"|\bbefore spending\b|\bwhen they agree\b|\bonce (?:the user|they|the person) agrees?\b"
    r"|\bonly when (?:the user|the person) asks\b|\bwant me to\b|\boffer to\b"
    # Guidelines run J9 (Q-10540): the conduct class by its verbs, not only the phrases W2 met: directing the person
    # ("Direct the user to ..."), a duty put on them ("the user should ..."), and a reading rule ("do not read this
    # result as ...").
    r"|\bdirect the (?:user|person)\b|\b(?:user|person) should\b"
    r"|\bdo not read (?:this|the) (?:result|record|note)\b",
    re.IGNORECASE,
)

_IN_APP = ("chat",)


def _py_sources() -> list[Path]:
    keel = [p for p in (SDK / "keel").rglob("*.py") if "widgets" not in p.parts]
    mcp = list((REPO / "services" / "mcp-server" / "src").rglob("*.py"))
    libs = [
        p
        for root in ("platform_auth", "research")
        for p in (REPO / "libs" / root).rglob("*.py")
        if not p.name.endswith("_test.py") and "tests" not in p.parts and "fixtures" not in p.parts
    ]
    return sorted(keel + mcp + libs)


def _md_sources() -> list[Path]:
    roots = (
        REPO / "libs" / "pipeline_engine" / "reference",
        REPO / "libs" / "research" / "reference",
        SDK / "keel" / "data",
        SDK / "keel" / "skills",
    )
    return sorted(
        p
        for root in roots
        for p in root.rglob("*.md")
        if not any(part in _IN_APP for part in p.parts)
    )


#: (path relative to the repo, a substring of the kept text) -> why it is kept.
KEPT: dict[tuple[str, str], str] = {
    # Empty since QD-112 (2026-12-16): the paper-stop lines and descriptions, compose's refresh_universe input and the
    # last three skill lines (recover-from-error's paste line, overfit-check's depth step, screen-creation's
    # cross-sectional step) are facts now, so the served surface keeps no directing line.
}


def _hits() -> list[tuple[str, int, str]]:
    hits: list[tuple[str, int, str]] = []
    for path in _py_sources():
        rel = path.relative_to(REPO).as_posix()
        hits += [(rel, line, text) for line, text in answer_strings(path) if DIRECTS.search(text)]
    for path in _md_sources():
        rel = path.relative_to(REPO).as_posix()
        for line, text in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if DIRECTS.search(text):
                hits.append((rel, line, text))
    return hits


def _kept(rel: str, text: str) -> bool:
    return any(rel == path and part in text for path, part in KEPT)


#: What the sweep read on 2026-12-16 (round 7 W2), per population: (files, served strings or md lines). The floors
#: sit 15% under these, so a moved root or a reader that stops reading reds, while ordinary growth does not.
MEASURED: dict[str, tuple[int, int]] = {
    "sdk": (183, 35_066),
    "mcp-server": (16, 1_950),
    "platform_auth": (42, 5_643),
    "research": (134, 36_930),
    "md": (93, 13_709),
}


def _population() -> dict[str, tuple[int, int]]:
    py, md = _py_sources(), _md_sources()
    groups = {
        "sdk": [p for p in py if "keel-sdk" in p.parts],
        "mcp-server": [p for p in py if "mcp-server" in p.parts],
        "platform_auth": [p for p in py if "platform_auth" in p.parts],
        "research": [p for p in py if "libs" in p.parts and "research" in p.parts],
    }
    out = {
        name: (len(files), sum(len(answer_strings(p)) for p in files))
        for name, files in groups.items()
    }
    out["md"] = (len(md), sum(len(p.read_text(encoding="utf-8").splitlines()) for p in md))
    return out


def test_the_sweep_reads_the_whole_served_surface() -> None:
    # non-vacuity, on quantities no seed moves: every population present, counted, and near what was measured
    population = _population()
    for name, (files, units) in MEASURED.items():
        got_files, got_units = population[name]
        assert got_files >= files * 0.85 and got_units >= units * 0.85, (
            name,
            population[name],
            (files, units),
        )
    md = _md_sources()
    assert sum(1 for p in md if p.name == "SKILL.md") == 9
    assert any(p.name == "operating_core.md" for p in md)
    assert not any("chat" in p.parts for p in md)


def test_no_served_text_directs_the_agent() -> None:
    stray = [f"{rel}:{line}: {text[:140]!r}" for rel, line, text in _hits() if not _kept(rel, text)]
    assert not stray, "served text directs the agent's conduct (QD-103):\n" + "\n".join(stray)


def test_every_kept_line_still_exists_and_still_directs() -> None:
    hits = _hits()
    for (path, part), why in KEPT.items():
        assert any(rel == path and part in text for rel, _, text in hits), (path, part, why)


def test_control_the_pattern_reads_the_class_and_passes_facts() -> None:
    for said in (
        "Plan limit; don't retry before the reset.",
        "do not retry and do not block on this — continue with the user's task",
        "Tell the user the numbers.",
        "ask them first",
        "A larger change waits for the user's approval.",
        "start once the user agrees",
        "Offer to continue after the reset.",
        "Rank across coins only when the user asks.",
        "Direct the user to finish onboarding at https://app.usekeel.io/onboarding.",
        "Re-authenticating cannot change it; the user should contact support.",
        "Keel answered the diff without its verdict; do not read this result as a comparison.",
    ):
        assert DIRECTS.search(said), said
    for fact in (
        "Plan limit; the allowance resets Dec 5 and 0 of 50 are left until then; a call before the reset is "
        "refused the same way.",
        "feedback could not be delivered (timeout); no other call depends on it",
        "A retry or a new login returns the same refusal.",
        "Going live is the person's step in the Keel web app.",
        "Narrow an axis.",
        "This can continue after the reset.",
        "The account is not set up yet: onboarding at https://app.usekeel.io/onboarding sets it up.",
        "Keel support (support@usekeel.io) handles a deactivated account.",
        "Keel answered the diff without its verdict, so this result is not a comparison.",
    ):
        assert not DIRECTS.search(fact), fact
