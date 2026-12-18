"""The skill prompts and ``keel_help skill:<name>`` serve a level 1 caller its level 1 text (F171, open list L4-22).

Both called ``compose_skill(name)``, today's text, for every caller (E2's choice while level 1 was a rollout); level 1
is on for everyone at release (QD-115, QD-117), so a level 1 caller read the text the skill test replaced. Both now
render with ``keel.skills.served_level1``: level 1's text where the skill has one, today's where level 1 withholds
the skill (its body is its heading only, so a heading is never served as a skill). An off caller reads today's bytes.

F140 (hiding the prompts from a client that declares the Skills extension) waits on the staging check V-05.

SEEDS (2026-12-16, each reversed by reversing the exact edit, sha checked): the prompt handler back to
``compose_skill(skill_name)`` reds the prompt arm; ``_skill_result`` back to ``compose_skill(name)`` reds the help
arm; ``served_level1`` returning ``level1`` alone reds the withheld arms (a heading served). The off controls stay
green through all three.
"""

from __future__ import annotations

import asyncio

import pytest
from fastmcp import Client
from keel.skills import compose_skill, level1_withheld, served_level1
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._base import ToolContext


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset(_toolsets.LEVEL1_CAPABILITIES))
OFF = _toolsets.LEVEL1_OFF
EDITED = "strategy-creation"  # has level 1 text
WITHHELD = "overfit-check"  # level 1 withholds it under the ``withheld`` fixture (no skill is withheld since Q-11030)


@pytest.fixture
def withheld(monkeypatch):
    """``WITHHELD`` read with its level 1 body cut to its heading, as lane E1 left five skills until lane SKILLS gave
    each level 1 text (Q-11030). The mechanism (``served_level1``) still guards any skill withheld later."""
    from keel import skills

    real = skills._read_skill_file

    def read(name: str) -> str:
        raw = real(name)
        if name != WITHHELD:
            return raw
        head, sep, _ = raw.partition("<!-- level1: on -->")
        assert sep, "the subject carries a level 1 block to cut"
        return head.rstrip("\n") + "\n"

    monkeypatch.setattr(skills, "_read_skill_file", read)
    # A withheld skill is never on the served list (F167 refuses one there); the subject may be served for real.
    from keel.mcp import skills_over_mcp as som

    monkeypatch.setattr(som, "SERVED_OVER_MCP", tuple(n for n in som.SERVED_OVER_MCP if n != WITHHELD))
    skills.load_skill.cache_clear()
    skills.list_skills.cache_clear()
    yield
    skills.load_skill.cache_clear()
    skills.list_skills.cache_clear()


def _help(name: str, state) -> str:
    with _toolsets.level1_context(state):
        return OUTCOMES["keel_help"].handler({"topic": f"skill:{name}"}, ToolContext()).to_envelope()["body"]


def _prompt(name: str, state) -> str:
    from keel.mcp.server import create_server

    server = create_server()

    async def go() -> str:
        with _toolsets.level1_context(state):
            async with Client(server) as client:
                result = await client.get_prompt(name)
                return result.messages[0].content.text

    return asyncio.run(go())


def test_the_texts_differ_where_level1_has_its_own(withheld) -> None:
    # Not vacuous: the edited skill's two texts differ, and the withheld skill's level 1 body is its heading.
    assert compose_skill(EDITED, level1=True) != compose_skill(EDITED, level1=False)
    assert level1_withheld(WITHHELD) and not level1_withheld(EDITED)
    assert served_level1(EDITED, True) and not served_level1(WITHHELD, True)


def test_help_serves_a_level1_caller_its_level1_text() -> None:
    assert _help(EDITED, ON) == compose_skill(EDITED, level1=True)


def test_a_prompt_serves_a_level1_caller_its_level1_text() -> None:
    assert _prompt(EDITED, ON).strip() == compose_skill(EDITED, level1=True).strip()


@pytest.mark.parametrize("read", [_help, _prompt], ids=["help", "prompt"])
def test_a_withheld_skill_serves_todays_text_not_its_heading(read, withheld) -> None:
    assert read(WITHHELD, ON).strip() == compose_skill(WITHHELD, level1=False).strip()


@pytest.mark.parametrize("read", [_help, _prompt], ids=["help", "prompt"])
def test_control_an_off_caller_reads_todays_text(read) -> None:
    assert read(EDITED, OFF).strip() == compose_skill(EDITED, level1=False).strip()
