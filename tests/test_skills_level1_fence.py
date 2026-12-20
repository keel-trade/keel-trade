"""The level 1 fence in a skill, and the store rendering (quant-direction-and-plans L2-64; lane E2, round L2).

Two things are held here.

* **Off is today's bytes.** ``<!-- level1: on|off -->`` fences let one SKILL.md carry the level 1 text beside today's.
  Every rendering a caller reads with level 1 off (``compose_skill`` on both profiles, which the MCP prompts,
  ``keel_help skill:<name>``, ``keel skills`` and the ChatGPT package all go through) must stay byte-identical to
  what it rendered before the fence existed. ``fixtures/skills_level1_off_golden.json`` holds those eighteen digests,
  taken at c63f5b8bfe from the code before this change. It is never regenerated: lane E1 writes its edits inside
  ``level1: on`` fences (and moves the old line into ``level1: off``), and this file is what proves it did.
  One deliberate rebase since: QD-103 (founder, 2026-12-15) removed the off text's ask-gates on every account; the
  golden's ``rebased`` key names the fourteen renderings that moved, and handoff FR1-P lists each line.
  A second on 2026-12-19: five skills reword "pass" (the Claude plugin directory's credential scan reads it as a
  password); the ``rebased`` key names the ten renderings that moved.
  A third on 2026-12-20: backtest-and-analyze drops "$X" (the directory reads it as a variable); two renderings.
* **The store rendering** (``render_store``, spec 02 §7.4): only the Agent Skills frontmatter keys, the reference
  index in the body, every fence resolved. It is what skills over MCP serve (``keel.mcp.skills_over_mcp``) and what
  the ChatGPT package can take.

SEEDS (2026-12-15, run on a scratch copy of the SDK, each reverted by reversing the edit, the file green after each;
before the change the file does not import: ``render_store`` and ``STORE_FRONTMATTER_KEYS`` did not exist):
1. In ``render_body_for_profile``, keep a line when ANY open fence matches instead of all of them:
   ``test_a_profile_fence_and_a_level1_fence_both_have_to_match`` reds, the other 13 stay green.
2. In ``render_body_for_profile``, read ``wanted["level1"]`` as ``"on"`` always: the golden arm
   (``test_every_level1_off_rendering_is_todays_bytes``) stays GREEN, because today's nine carry no fence, while
   ``test_the_golden_reds_when_an_off_rendering_changes``' fenced arm and three fence tests red. That is why the
   seeded golden arm exists: the golden alone cannot see a broken off branch until a skill is fenced.
3. In ``render_store``, emit ``references:`` in the frontmatter: ``test_the_store_rendering_has_only_agent_skills_
   keys`` reds, the other 13 stay green.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest
import yaml
from keel import skills
from keel.skills import (
    BUNDLED_SKILLS,
    STORE_FRONTMATTER_KEYS,
    compose_skill,
    load_skill,
    render_body_for_profile,
    render_reference_index,
    render_store,
)


GOLDEN = Path(__file__).parent / "fixtures" / "skills_level1_off_golden.json"
PROFILES = ("full", "listed")
# The Agent Skills specification's name rule (agentskills.io; skills-ref's validator and fastmcp's SkillFrontmatter).
_NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_FENCE_LINE = re.compile(r"^\s*<!--\s*/?(profile|level1)\b")
_REAL_READ = skills._read_skill_file


@pytest.fixture(autouse=True)
def _fresh_skill_cache():
    skills.load_skill.cache_clear()
    skills.list_skills.cache_clear()
    yield
    skills.load_skill.cache_clear()
    skills.list_skills.cache_clear()


def _digest(text: str) -> dict:
    raw = text.encode("utf-8")
    return {"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}


def _off_drift(render) -> list[str]:
    """Every ``profile/skill`` whose level 1 off rendering is not today's golden bytes."""
    golden = json.loads(GOLDEN.read_text())["renderings"]
    return [
        f"{profile}/{name}"
        for profile in PROFILES
        for name in BUNDLED_SKILLS
        if _digest(render(name, profile)) != golden[profile][name]
    ]


def _with_appended(monkeypatch, name: str, extra: str) -> None:
    """Serve ``name``'s SKILL.md with ``extra``'s lines appended to its body, no blank line added (a seed; the
    file on disk is untouched). Each call replaces the previous seed: it always wraps the real reader."""

    def read(skill_name: str) -> str:
        raw = _REAL_READ(skill_name)
        if skill_name != name:
            return raw
        assert raw.endswith("\n") and not raw.endswith("\n\n"), "the seed assumes one final newline"
        return raw + extra + "\n"

    monkeypatch.setattr(skills, "_read_skill_file", read)
    skills.load_skill.cache_clear()
    skills.list_skills.cache_clear()


# ── off is today's bytes ───────────────────────────────────────────────────


def test_every_level1_off_rendering_is_todays_bytes():
    golden = json.loads(GOLDEN.read_text())["renderings"]
    # Non-vacuity: the golden names both profiles and exactly the nine bundled skills.
    assert set(golden) == set(PROFILES)
    assert all(set(golden[p]) == set(BUNDLED_SKILLS) for p in PROFILES)
    assert len(BUNDLED_SKILLS) == 9

    assert _off_drift(lambda n, p: compose_skill(n, profile=p, level1=False)) == []
    # A caller that names no level 1 state reads the off text.
    assert _off_drift(lambda n, p: compose_skill(n, profile=p)) == []


def test_the_golden_reds_when_an_off_rendering_changes(monkeypatch):
    """Proof the check can fail, and that a fenced edit is the way to change a skill without touching off."""
    target = "overfit-check"
    _with_appended(monkeypatch, target, "An unfenced new line.")
    assert _off_drift(lambda n, p: compose_skill(n, profile=p)) == [
        f"full/{target}",
        f"listed/{target}",
    ]

    _with_appended(
        monkeypatch,
        target,
        "<!-- level1: on -->\nA level 1 line.\n<!-- /level1 -->",
    )
    assert _off_drift(lambda n, p: compose_skill(n, profile=p)) == []
    on = compose_skill(target, profile="listed", level1=True)
    assert "A level 1 line." in on
    assert not [line for line in on.splitlines() if _FENCE_LINE.match(line)]


# ── the fence itself ───────────────────────────────────────────────────────

_DOC = "a\n<!-- level1: on -->\nb\n<!-- /level1 -->\n<!-- level1: off -->\nc\n<!-- /level1 -->\nd\n"


def test_level1_on_and_off_each_keep_their_own_block():
    for profile in PROFILES:
        assert render_body_for_profile(_DOC, profile, name="t", level1=True) == "a\nb\nd\n"
        assert render_body_for_profile(_DOC, profile, name="t", level1=False) == "a\nc\nd\n"
        assert render_body_for_profile(_DOC, profile, name="t") == "a\nc\nd\n"


def test_a_profile_fence_and_a_level1_fence_both_have_to_match():
    inner = (
        "a\n<!-- profile: full -->\n<!-- level1: on -->\nb\n<!-- /level1 -->\nc\n"
        "<!-- /profile -->\nd\n"
    )
    outer = (
        "a\n<!-- level1: on -->\n<!-- profile: listed -->\nb\n<!-- /profile -->\nc\n"
        "<!-- /level1 -->\nd\n"
    )
    assert render_body_for_profile(inner, "full", name="t", level1=True) == "a\nb\nc\nd\n"
    assert render_body_for_profile(inner, "full", name="t", level1=False) == "a\nc\nd\n"
    assert render_body_for_profile(inner, "listed", name="t", level1=True) == "a\nd\n"
    assert render_body_for_profile(outer, "listed", name="t", level1=True) == "a\nb\nc\nd\n"
    assert render_body_for_profile(outer, "full", name="t", level1=True) == "a\nc\nd\n"
    assert render_body_for_profile(outer, "listed", name="t", level1=False) == "a\nd\n"


@pytest.mark.parametrize(
    "bad",
    [
        "<!-- level1: on -->\nx\n",  # never closed
        "<!-- level1: maybe -->\nx\n<!-- /level1 -->\n",  # unknown tag
        "x\n<!-- /level1 -->\n",  # a close with no open
        "<!-- level1: on -->\n<!-- level1: off -->\nx\n<!-- /level1 -->\n<!-- /level1 -->\n",  # same kind nested
        # crossed: the outer fence closes while the inner one is open
        "<!-- profile: full -->\n<!-- level1: on -->\nx\n<!-- /profile -->\n<!-- /level1 -->\n",
        "<!-- level1: on -->\nx\n<!-- /profile -->\n",  # a close of a kind that is not open
    ],
)
def test_every_malformed_level1_fence_raises(bad):
    for level1 in (True, False):
        with pytest.raises(ValueError):
            render_body_for_profile(bad, "listed", name="t", level1=level1)


def test_level1_is_a_bool():
    with pytest.raises(TypeError):
        render_body_for_profile("x\n", "listed", name="t", level1="on")


# ── the store rendering ────────────────────────────────────────────────────


def _split_store(text: str) -> tuple[dict, str]:
    assert text.startswith("---\n"), text[:40]
    head, body = text[4:].split("\n---\n", 1)
    return yaml.safe_load(head), body


def test_the_store_rendering_has_only_agent_skills_keys():
    seen = 0
    for name in BUNDLED_SKILLS:
        source = load_skill(name)
        for profile in PROFILES:
            for level1 in (True, False):
                reader = source.for_reader(level1)  # the level1: frontmatter block, with level 1 on
                text = render_store(name, profile=profile, level1=level1)
                front, body = _split_store(text)
                assert tuple(front) == STORE_FRONTMATTER_KEYS == ("name", "description")
                assert front["name"] == name and _NAME.match(name) and len(name) <= 64
                assert front["description"] == " ".join(reader.description.split())
                assert 1 <= len(front["description"]) <= 1024
                # the index is the body's last section, and no fence line is left anywhere
                assert body.endswith("\n\n" + render_reference_index(reader))
                assert not [line for line in text.splitlines() if _FENCE_LINE.match(line)]
                rendered = render_body_for_profile(
                    source.body, profile, name=name, level1=level1
                ).strip("\n")
                assert body == "\n" + rendered + "\n\n" + render_reference_index(reader)
                seen += 1
    assert seen == len(BUNDLED_SKILLS) * 4 == 36


def test_the_store_rendering_names_its_reader():
    with pytest.raises(TypeError):
        render_store("overfit-check")  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        render_store("overfit-check", profile="listed")  # type: ignore[call-arg]
    with pytest.raises(ValueError):
        render_store("overfit-check", profile="hosted", level1=True)


def test_the_store_rendering_differs_by_level1_only_where_fenced(monkeypatch):
    # Every bundled skill carries level 1 text and a level1: frontmatter block since lane SKILLS (Q-11030), so the
    # subject is a skill with none: the target's name, a plain frontmatter and one body line, plus the seed.
    target = "overfit-check"
    unfenced = (
        "---\nname: overfit-check\ndescription: >\n  Probe a result. Use when asked.\nreferences:\n"
        '  - step: 1\n    topic: trading_domain\n    why: "the complexity ladder"\n---\n\n# Method\n\nBody line.\n'
    )
    assert "level1" not in unfenced and "level1" in _REAL_READ(target)
    extra = "<!-- level1: on -->\nOn line.\n<!-- /level1 -->\n<!-- level1: off -->\nOff line.\n<!-- /level1 -->"

    def read(skill_name: str) -> str:
        return unfenced + extra + "\n" if skill_name == target else _REAL_READ(skill_name)

    monkeypatch.setattr(skills, "_read_skill_file", read)
    skills.load_skill.cache_clear()
    skills.list_skills.cache_clear()
    on = render_store(target, profile="listed", level1=True)
    off = render_store(target, profile="listed", level1=False)
    assert on != off
    on_lines, off_lines = on.splitlines(), off.splitlines()
    assert len(on_lines) == len(off_lines)
    differing = [(a, b) for a, b in zip(on_lines, off_lines) if a != b]
    assert differing == [("On line.", "Off line.")]
