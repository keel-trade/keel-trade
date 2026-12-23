"""One hosted skill set through every door (agent-surface-quality F4; staging verification 2026-12-21).

Staging: ``/.well-known/skills/index.json`` listed nine hosted skills and said ``keel_help(topic="skills")`` lists
them, while on the hosted server ``keel_help(topic="skills")`` and ``prompts/list`` showed eight for every account,
``keel_help(topic="skill:deploy-and-monitor")`` answered "not a skill" even for a level 1 caller, and only the Skills
extension's ``skills/list`` served the ninth. The two help aliases whose first address is that skill ("going live",
"paper trading") fell back to ``operating_core``. Cause: ``keel_help``'s ``_skill_names`` and the prompt registration
both read ``listed_excluded_skills()`` with no level 1 state, so the level 1 admission (Q-11033) reached the Skills
extension only. Both now read the caller's own state (``keel.mcp.server.caller_excluded_skills``); the prompts are
registered for every skill some caller is served and a per-request fence withholds the rest.

The live-money rule stays: a listed caller whose level 1 is off is served none of ``deploy-and-monitor``'s off text,
through any door (the control arms below).

SEED (run 2026-12-21, reversed by reversing the exact edit): ``_skill_names`` back to
``listed_excluded_skills()`` -> the help-list, ``skill:`` and alias arms red (eight, "not found",
``operating_core``), the prompt arms and every control stay green; the prompt registration back to
``listed_excluded_skills()`` -> the three prompt arms red (eight listed, the prompt unknown), every control
stays green.
"""

from __future__ import annotations

import asyncio
import importlib.util

import pytest
from fastmcp.exceptions import NotFoundError
from keel.errors import KeelError
from keel.mcp.server import LISTED_LEVEL1_ADMITTED_SKILLS, create_server
from keel.mcp.skills_over_mcp import SKILLS_CAPABILITY, served_skill_names
from keel.skills import BUNDLED_SKILLS, compose_skill
from keel.tools.outcomes import OUTCOMES, _bootstrap
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._toolsets import (
    LEVEL1_OFF,
    LISTED_SCREENS_HOSTS_ENV,
    SERVER_PROFILE_ENV,
    Level1State,
    level1_context,
)

from tests.test_skills_manifest import SDK_ROOT, monorepo_only


_bootstrap()

HANDLER = OUTCOMES["keel_help"].handler
ADMITTED = "deploy-and-monitor"
LEVEL1_HOSTED = Level1State(
    on=True, capabilities=frozenset({SKILLS_CAPABILITY}), hosted_definitions="new"
)


def _help(topic: str) -> dict:
    return HANDLER({"topic": topic}, ToolContext()).to_envelope()


def _prompt_names() -> list[str]:
    async def go():
        return [p.name for p in await create_server().list_prompts()]

    return asyncio.run(go())


def _render_prompt(name: str):
    async def go():
        return await create_server().render_prompt(name)

    return asyncio.run(go())


def _hosted_split() -> list[str]:
    spec = importlib.util.spec_from_file_location(
        "build_skills_manifest", SDK_ROOT / "scripts" / "build_skills_manifest.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    served, _excluded = module.hosted_skill_split()
    return served


@pytest.fixture
def hosted_listed(monkeypatch):
    """The hosted connector as prod runs it: the listed profile with screens for every host."""
    monkeypatch.setenv(SERVER_PROFILE_ENV, "listed")
    monkeypatch.setenv(LISTED_SCREENS_HOSTS_ENV, "all")


def test_the_sets_this_file_reasons_over_are_non_empty():
    assert ADMITTED in LISTED_LEVEL1_ADMITTED_SKILLS
    assert ADMITTED in BUNDLED_SKILLS and len(BUNDLED_SKILLS) == 9


@monorepo_only
def test_level1_help_lists_the_hosted_split(hosted_listed):
    with level1_context(LEVEL1_HOSTED):
        names = [row["name"] for row in _help("skills")["skills"]]
    assert names == _hosted_split()
    assert ADMITTED in names and len(names) == 9


@monorepo_only
def test_level1_prompts_list_the_hosted_split(hosted_listed):
    with level1_context(LEVEL1_HOSTED):
        names = _prompt_names()
    assert names == _hosted_split()


def test_level1_doors_agree(hosted_listed):
    with level1_context(LEVEL1_HOSTED):
        help_names = [row["name"] for row in _help("skills")["skills"]]
        prompt_names = _prompt_names()
        extension = list(served_skill_names(LEVEL1_HOSTED))
    assert help_names == prompt_names == extension
    assert ADMITTED in help_names


def test_level1_skill_topic_serves_the_level1_text(hosted_listed):
    with level1_context(LEVEL1_HOSTED):
        env = _help(f"skill:{ADMITTED}")
        prompt = _render_prompt(ADMITTED)
    assert env.get("skill") == ADMITTED, env
    assert env["body"] == compose_skill(ADMITTED, level1=True)
    assert env["body"] != compose_skill(
        ADMITTED, level1=False
    )  # the level 1 text, not the off text
    assert compose_skill(ADMITTED, level1=True) in prompt.messages[0].content.text


@pytest.mark.parametrize("question", ["how do I go live", "going live", "paper trading"])
def test_level1_aliases_resolve_to_the_skill(hosted_listed, question):
    with level1_context(LEVEL1_HOSTED):
        env = _help(question)
    assert env.get("skill") == ADMITTED, env
    assert env["asked"] == question


# ─── Controls: level 1 off on the listed profile keeps withholding the skill ────────────────────────────────────────


def test_control_off_help_and_prompts_withhold_it(hosted_listed):
    with level1_context(LEVEL1_OFF):
        help_names = [row["name"] for row in _help("skills")["skills"]]
        prompt_names = _prompt_names()
        with pytest.raises(KeelError) as refused:
            _help(f"skill:{ADMITTED}")
        with pytest.raises(NotFoundError):
            _render_prompt(ADMITTED)
    assert ADMITTED not in help_names and help_names == prompt_names
    assert len(help_names) == 8  # non-vacuity: everything else is still served
    assert refused.value.error_code == "not_found"


@pytest.mark.parametrize("question", ["going live", "paper trading"])
def test_control_off_aliases_fall_back(hosted_listed, question):
    with level1_context(LEVEL1_OFF):
        env = _help(question)
    assert env.get("skill") != ADMITTED
    assert env["asked"] == question


def test_control_full_profile_serves_every_skill(monkeypatch):
    monkeypatch.delenv(SERVER_PROFILE_ENV, raising=False)
    with level1_context(LEVEL1_OFF):
        assert _prompt_names() == list(BUNDLED_SKILLS)
        assert [row["name"] for row in _help("skills")["skills"]] == list(BUNDLED_SKILLS)


# ─── The admitted skill's DESCRIPTION is the level 1 reader's (pre-release review, fix lane F6) ─────────────────────
#
# Review D, 2026-12-21: on listed, a level 1 caller's ``prompts/list`` entry and ``keel_help(topic="skills")`` row for
# ``deploy-and-monitor`` carried the OFF description ("Take a validated, backtested strategy live on Hyperliquid ...
# "go live", "start trading this" ...") while the body served was the level 1 paper-and-monitoring text, and the
# Skills extension (``render_store`` -> ``for_reader``) already described it by the level 1 text.
#
# SEED (run 2026-12-21, reversed by reversing the exact edit): the prompt registration back to
# ``_one_line(sk.description)`` -> the prompt arm red; ``_skill_rows`` without the ``for_reader`` line -> the help arm
# red; the off and full-profile controls stay green.

_LIVE_WORDS = ("go live", "start trading", "live on hyperliquid")


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _prompt_descriptions() -> dict[str, str]:
    async def go():
        return {p.name: p.description for p in await create_server().list_prompts()}

    return asyncio.run(go())


def _help_descriptions() -> dict[str, str]:
    return {row["name"]: row["description"] for row in _help("skills")["skills"]}


def test_the_off_description_carries_the_live_words_the_level1_one_does_not():
    """Non-vacuity: the two descriptions differ, and the words the arms below look for are in the off one."""
    from keel.skills import load_skill

    skill = load_skill(ADMITTED)
    off, on = (
        _one_line(skill.description).lower(),
        _one_line(skill.for_reader(True).description).lower(),
    )
    assert off != on
    assert all(word in off for word in _LIVE_WORDS)
    assert not any(word in on for word in _LIVE_WORDS)


def test_level1_listed_describes_the_skill_by_its_level1_text(hosted_listed):
    from keel.skills import load_skill

    level1_text = _one_line(load_skill(ADMITTED).for_reader(True).description)
    with level1_context(LEVEL1_HOSTED):
        prompt_desc = _prompt_descriptions()[ADMITTED]
        help_desc = _help_descriptions()[ADMITTED]
    assert prompt_desc == level1_text
    assert help_desc == level1_text
    for desc in (prompt_desc, help_desc):
        assert not any(word in desc.lower() for word in _LIVE_WORDS), desc


def test_control_off_listed_still_does_not_see_the_skill(hosted_listed):
    with level1_context(LEVEL1_OFF):
        prompts = _prompt_descriptions()
        rows = _help_descriptions()
    assert ADMITTED not in prompts and ADMITTED not in rows
    assert len(prompts) == len(rows) == 8  # non-vacuity: the rest is still described


@pytest.mark.parametrize("state", [LEVEL1_OFF, LEVEL1_HOSTED], ids=["off", "on"])
def test_control_full_profile_description_is_unchanged(monkeypatch, state):
    from keel.skills import load_skill

    monkeypatch.delenv(SERVER_PROFILE_ENV, raising=False)
    off_text = _one_line(load_skill(ADMITTED).description)
    with level1_context(state):
        assert _prompt_descriptions()[ADMITTED] == off_text
        assert _help_descriptions()[ADMITTED] == off_text
