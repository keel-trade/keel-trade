"""Section reads of a skill, a rule and a step, and a listing that names the section form (F138, open list L4-24).

A whole doc topic listed its sections and ``<topic>#<section>`` read one (L2-62), but the three namespaces did not:
``skill:strategy-creation#step-6-save`` went to the skill lookup whole and missed (14,827 characters is the smallest
read of that skill), and nothing in the no-topic listing named the ``#section`` form or the ``refresh`` topic to a
caller with level 1 off. Now a skill's whole answer lists its sections, ``skill:``, ``rule:`` and ``step:`` take a
section, and the listing says both on every account (``refresh`` only where the screen topic it reads is served).

SEEDS (2026-12-16, each reversed by reversing the exact edit):
  * the ``_SECTION_MARK in topic`` route before the namespace prefixes removed -> the six section arms red (skill on
    and off, the folded name, rule, missing section, step); the two listing arms and the control green;
  * ``SECTION_INFO`` left out of the listing's info -> both listing arms red; the withheld-refresh control green.
"""

from __future__ import annotations

import pytest
from keel.errors import KeelError
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes import help as help_tool
from keel.tools.outcomes._base import ToolContext


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset())
OFF = _toolsets.LEVEL1_OFF


def _ask(topic: str | None, state=ON) -> dict:
    with _toolsets.level1_context(state):
        args = {} if topic is None else {"topic": topic}
        return OUTCOMES["keel_help"].handler(args, ToolContext()).to_envelope()


@pytest.mark.parametrize("state", [ON, OFF], ids=["level1-on", "level1-off"])
def test_a_skill_lists_its_sections_and_each_reads_alone(state) -> None:
    whole = _ask("skill:strategy-creation", state)
    listed = whole["sections"]
    assert len(listed) >= 3, listed  # not vacuous: the skill's text (either level) has three sections or more
    assert all(a.startswith("skill:strategy-creation#") for a in listed)
    for address in listed:
        env = _ask(address, state)
        assert env["topic"] == address and env["source"] == "skill"
        assert env["body"].startswith("#") and env["body"] in whole["body"]
        assert len(env["body"]) < len(whole["body"])


def test_a_skill_section_folds_case_and_separators() -> None:
    first = _ask("skill:strategy-creation", OFF)["sections"][0]
    slug = first.split("#", 1)[1]
    asked = "skill:Strategy_Creation#" + slug.replace("-", " ").title()
    assert _ask(asked, OFF)["topic"] == first


def test_a_rule_section_reads_alone() -> None:
    whole = _ask("rule:TYPE_MISMATCH")
    env = _ask("rule:type_mismatch#Why")
    assert env["topic"] == "rule:TYPE_MISMATCH#why" and env["source"] == "rule"
    assert env["body"].startswith("#") and env["body"] in whole["body"]


@pytest.mark.parametrize("state", [ON, OFF], ids=["level1-on", "level1-off"])
def test_a_missing_section_names_the_skills_sections(state) -> None:
    listed = _ask("skill:strategy-creation", state)["sections"]
    with pytest.raises(KeelError) as err:
        _ask("skill:strategy-creation#no-such-section", state)
    assert err.value.error_code == "not_found"
    assert all(a in (err.value.suggestion or "") for a in listed)


def test_a_step_page_without_sections_says_so() -> None:
    with _toolsets.research_served_context(True):
        assert _ask("step:Backtest")["body"]  # the step itself is served
        with pytest.raises(KeelError) as err:
            _ask("step:Backtest#inputs")
    assert err.value.error_code == "not_found"
    assert "has no sections" in (err.value.suggestion or "")


@pytest.mark.parametrize("state", [ON, OFF], ids=["level1-on", "level1-off"])
def test_the_listing_names_the_section_form_and_refresh(state) -> None:
    info = _ask(None, state)["info"]
    assert help_tool.SECTION_INFO in info
    assert '`topic="refresh"`' in info
    assert _ask("refresh", state)["topic"] == help_tool.SECTION_ALIASES["refresh"]


def test_control_refresh_is_not_named_where_screens_are_not_served(monkeypatch) -> None:
    monkeypatch.setattr(_toolsets, "screens_served", lambda: False)
    info = _ask(None, OFF)["info"]
    assert '`topic="refresh"`' not in info
