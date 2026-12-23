"""``keel_help`` answers the product questions that had no page (agent-surface-quality Q7; report N §2.3).

Report N's help set (``fixtures/report_n_search_sets.json``, 40 questions) missed on going live, paper trading, getting
started, saving a note, the order minimum and a bare rule code (its ``UNIVERSE_NOTHING_TRADEABLE`` is no catalog
code in this tree; ``EMPTY_UNIVERSE`` is used), and ``mcp`` / ``cli`` were left open by Q-11191. Each
now reads the address that answers it (``_help_aliases.QUESTION_ALIASES``), on the full and the listed profile, level
1 on and off; a bare rule code reads its rule. The answer says what was asked and what it read.

Controls: a question the index already answers is unchanged ("how do I size positions" still reads position sizing);
a doc's own name still wins; an unknown UPPER_SNAKE word is not routed to a rule.

SEED (reversed by reversing the edit): ``question_address`` returning None -> every product-question arm red (the
passages come back); the rule-code hook removed -> the rule arm red; the controls stay green.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from keel.errors import KeelError
from keel.tools.outcomes import ToolContext, _bootstrap, _toolsets
from keel.tools.outcomes import help as help_tool
from keel.tools.outcomes._help_aliases import QUESTION_ALIASES
from keel.tools.outcomes._toolsets import SERVER_PROFILE_ENV


_bootstrap()

STATES = {
    "on": _toolsets.Level1State(on=True, capabilities=frozenset()),
    "off": _toolsets.LEVEL1_OFF,
}
SETS = json.loads((Path(__file__).parent / "fixtures" / "report_n_search_sets.json").read_text())
ACCEPTED = {row["query"]: row["accepted"] for row in SETS["help"]}

#: Each product question, as report N asked it or as agents write it, and what may answer it (report N's accepted set,
#: or for the two names Q-11191 left open, the base document).
QUESTIONS = {
    "how do I go live": ACCEPTED["how do I go live"],
    "paper trading": ACCEPTED["paper trading"],
    "getting started": ACCEPTED["getting started"],
    "how do I save a note": ["skill:backtest-and-analyze", "tool_usage", "preferences"],
    "minimum order size": ACCEPTED["minimum order size"],
    "mcp": ["operating_core"],
    "cli": ["operating_core"],
    "paper_trading": ACCEPTED["paper trading"],
}


@pytest.fixture(params=["full", "listed"])
def profile(request, monkeypatch):
    monkeypatch.setenv(SERVER_PROFILE_ENV, request.param)
    return request.param


@pytest.fixture(params=sorted(STATES))
def level1(request):
    with _toolsets.level1_context(STATES[request.param]):
        yield request.param


def _ask(topic: str) -> dict:
    return help_tool._handler({"topic": topic}, ToolContext()).extra


def _read(extra: dict) -> str:
    """The doc an answer read, without its section, with the report's spelling of the hyphenated topic."""
    return (
        str(extra["topic"]).partition("#")[0].replace("platform_operations", "platform-operations")
    )


def test_every_alias_address_exists():
    assert QUESTION_ALIASES  # non-vacuous
    for _phrases, addresses in QUESTION_ALIASES:
        assert any(help_tool._served(a) for a in addresses), addresses


@pytest.mark.parametrize("question", sorted(QUESTIONS))
def test_a_product_question_reads_what_answers_it(question, profile, level1):
    extra = _ask(question)
    assert extra["asked"] == question
    accepted = {a.partition("#")[0] for a in QUESTIONS[question]}
    # capability_boundaries answers the order minimum's ask only by how orders are sent; it is report N's accepted set
    assert _read(extra) in accepted | {"operating_core"}, extra.get("topic")
    assert extra["note"].startswith(f"No topic is named {question!r}; this is the nearest,")


@pytest.mark.parametrize("profile_name", ["full", "listed"])
def test_a_bare_rule_code_reads_its_rule(profile_name, monkeypatch):
    monkeypatch.setenv(SERVER_PROFILE_ENV, profile_name)
    extra = _ask("EMPTY_UNIVERSE")
    assert extra["topic"] == "rule:EMPTY_UNIVERSE"
    assert extra["asked"] == "EMPTY_UNIVERSE"
    assert "is a rule code" in extra["note"]


# ── Controls ────────────────────────────────────────────────────────────────────────────────────────────────────


def test_control_a_question_the_index_answers_is_unchanged(profile, level1):
    if level1 == "off":
        pytest.skip("level 1 off answers words with a not_found; unchanged by this lane")
    extra = _ask("how do I size positions")
    assert "asked" not in extra or "nearest" not in extra.get("note", "")


def test_control_a_docs_own_name_wins(profile, level1):
    extra = _ask("position_sizing")
    assert extra["topic"] == "position_sizing" and "asked" not in extra


def test_control_an_unknown_code_is_not_a_rule(profile, level1):
    try:
        extra = _ask("NOT_A_RULE_CODE_AT_ALL")
    except KeelError as raised:
        assert raised.error_code == "not_found"
        return
    assert not str(extra.get("topic", "")).startswith("rule:")
