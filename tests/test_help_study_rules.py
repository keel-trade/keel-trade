"""Study codes in ``keel_help(topic="rule:<CODE>")`` and ``topic="rules"`` (research spec 14 §3.6, item 13; Q-8792).

``keel_help(topic="rule:STUDY_PLAN_HISTORY")`` answered "Rule not found" on staging (2026-12-03) while every strategy
code resolved: ``rule:<CODE>`` read ``pipeline_engine.dsl.catalog.RULES`` only, and the study checker's catalog
(``libs/research/rules.py``) is a separate registry that was never joined to it. A plan that is not ready now names
that topic as its next step (``test_research_next_call``), so every study code has to resolve.

The study catalog rides the wheel as data (``keel/data/research_rule_catalog.json``, a byte copy of
``libs/research/fixtures/study_rule_catalog.json`` made by ``scripts/build_data.py``; freshness in
``test_research_data``). The strategy path is untouched: ``test_help_rule_explain`` still pins it to the vendored
catalog.

SEEDS (each reversed by reversing the edit, md5 checked, 2026-12-03):
  * ``_rule_result`` without its study arm (the tree before) -> every arm that resolves a study code red (5); the
    strategy control, the catalog, the index, the unknown-code and the not-served arms stay green (5).
  * ``_study_rules`` ignoring ``research_served()`` -> the not-served control red; the other 9 stay green.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from keel.errors import KeelError
from keel.tools.outcomes import ToolContext, _bootstrap
from keel.tools.outcomes import help as help_tool
from keel.tools.outcomes._toolsets import research_served_context

from pipeline_engine.dsl.catalog import RULES


_bootstrap()

DATA = Path(__file__).resolve().parents[1] / "keel" / "data" / "research_rule_catalog.json"
CATALOG = {k: v for k, v in json.loads(DATA.read_text()).items() if k.startswith("STUDY_")}


def _call(topic: str, *, served: bool = True) -> dict:
    with research_served_context(served):
        return help_tool._handler({"topic": topic}, ToolContext()).to_envelope()


def test_the_catalog_is_the_study_checkers() -> None:
    """Non-vacuity: the whole catalog (91 codes, pinned to research spec 01 §7.2), every code ``STUDY_*``, none of
    them a strategy code (a code in both would be served by the strategy path and never reach this one)."""
    assert len(CATALOG) >= 91
    assert not set(CATALOG) & set(RULES)


def test_every_study_code_resolves() -> None:
    for code, rule in CATALOG.items():
        env = _call(f"rule:{code}")
        assert env["topic"] == f"rule:{code}" and env["source"] == "rule", code
        assert env["code"] == code and env["family"] == "study"
        assert env["summary"] == rule["summary"] and env["summary"] in env["body"]
        assert env["message_template"] == rule["message_template"]
        assert env["suggestion_template"] == rule["suggestion_template"]
        assert env["passes"] == [str(p) for p in rule["passes"]] and env["passes"]
        assert env["severity"] == rule["severity"]
        for topic in env["related"]:
            assert _call(topic)["body"]  # every related topic is a served doc


def test_a_study_code_has_the_payload_shape_a_strategy_code_has() -> None:
    """One reader for both families: every key a strategy rule's payload carries is on a study rule's."""
    strategy = _call("rule:TYPE_MISMATCH")
    study = _call("rule:STUDY_PLAN_HISTORY")
    assert set(strategy) <= set(study), sorted(set(strategy) - set(study))
    for key in strategy:
        assert isinstance(study[key], type(strategy[key])) or study[key] is None, key
    body = study["body"]
    assert body.startswith("# STUDY_PLAN_HISTORY — error (correctness)")
    assert "**Message:** Keel's {clock} data starts on {first}; the days start on {start}." in body
    assert "**Fix:** Start the days on {first} or later." in body
    assert "**Checked in:** pass 7 (the plan, when one is formed) of a study's check." in body


def test_a_rule_whose_words_are_written_per_issue_says_so() -> None:
    """A template that is one placeholder (``{message}``) is not printed as the rule's words."""
    per_issue = [c for c, r in CATALOG.items() if r["message_template"].strip() == "{message}"]
    assert per_issue  # non-vacuity: the catalog has such rules (the address family)
    body = _call(f"rule:{per_issue[0]}")["body"]
    assert "{message}" not in body
    assert "The issue itself carries the words and the fix for the value it met." in body


def test_case_and_separator_folding_reaches_a_study_code() -> None:
    assert _call("rule:study-plan-history")["code"] == "STUDY_PLAN_HISTORY"


def test_control_a_strategy_code_still_resolves_from_the_vendored_catalog() -> None:
    env = _call("rule:TYPE_MISMATCH")
    assert env["code"] == "TYPE_MISMATCH" and env["explain"] == RULES["TYPE_MISMATCH"].explain
    assert "family" not in env  # the strategy payload is what it was


def test_an_unknown_code_lists_both_families() -> None:
    with research_served_context(True), pytest.raises(KeelError) as exc:
        help_tool._handler({"topic": "rule:STUDY_PLAN_HISTORIES"}, ToolContext())
    err = exc.value
    assert err.error_code == "not_found"
    assert "Did you mean: STUDY_PLAN_HISTORY" in err.suggestion
    assert (
        "Known codes include: " in err.suggestion
        and "Study codes include: STUDY_" in err.suggestion
    )
    assert 'topic="rules"' in err.suggestion


def test_the_rules_index_lists_the_study_codes_beside_the_strategy_ones() -> None:
    env = _call("rules")
    assert {r["code"] for r in env["rules"]} == set(
        RULES
    )  # unchanged: the strategy validator's list
    assert {r["code"] for r in env["study_rules"]} == set(CATALOG)
    assert "## Study issue codes" in env["body"] and "**STUDY_PLAN_HISTORY**" in env["body"]
    assert f"{len(CATALOG)} study issue codes (STUDY_*)" in env["info"]


def test_control_study_codes_are_withheld_where_research_is_not_served() -> None:
    """As Research's help topics are (``research_topic_withheld``): the code is not found, the index lists the
    strategy codes alone, and its words name no study code."""
    with research_served_context(False), pytest.raises(KeelError) as exc:
        help_tool._handler({"topic": "rule:STUDY_PLAN_HISTORY"}, ToolContext())
    assert exc.value.error_code == "not_found" and "STUDY_" not in exc.value.suggestion
    env = _call("rules", served=False)
    assert "study_rules" not in env and "STUDY_" not in env["body"] and "STUDY_" not in env["info"]


def test_no_rendered_study_rule_names_a_cli_command() -> None:
    """Spec 14 §3.5: connector text names connector calls, never a CLI command (``keel research …``)."""
    cli = re.compile(r"\bkeel (?:research|strategy|backtest|help)\b")
    rendered = [_call(f"rule:{code}")["body"] for code in CATALOG]
    assert len(rendered) >= 91
    assert not [body.splitlines()[0] for body in rendered if cli.search(body)]
    assert cli.search("Run keel research steps to list them.")  # the scan can fail
