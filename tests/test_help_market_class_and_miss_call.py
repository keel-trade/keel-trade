"""``keel_help`` on a market-class question, and every miss carrying a ready call (agent-surface-quality F4).

Staging verification 2026-12-21 (report N's one hard error, still there): ``keel_help`` with "gold" or "gold and
stocks" was ``not_found`` with ``next_call: null``. A market-class question now reads the ``markets`` topic (the
caller's live claims: what Keel trades beyond crypto) and, where that topic is not served, Universe Selection
(``_help_aliases.QUESTION_ALIASES``). A miss that is still a miss stays ``not_found`` (nothing is guessed) and carries
the call that reads the nearest thing it names, or the listing of every topic when nothing is near.

SEED (run 2026-12-21, reversed by reversing the exact edit): the market-class alias removed -> the alias arms red
(not_found); the miss's ``next_call`` removed -> the two miss arms red; the controls stay green.
"""

from __future__ import annotations

import pytest
from keel.errors import KeelError
from keel.tools.outcomes import OUTCOMES, ToolContext, _bootstrap, _toolsets
from keel.tools.outcomes import help as help_tool


_bootstrap()

LEVEL1 = _toolsets.Level1State(on=True, capabilities=frozenset())


def _call(topic: str) -> dict:
    return OUTCOMES["keel_help"].handler({"topic": topic}, ToolContext()).to_envelope()


@pytest.fixture(params=["on", "off"])
def level1(request):
    state = LEVEL1 if request.param == "on" else _toolsets.LEVEL1_OFF
    with _toolsets.level1_context(state):
        yield request.param


@pytest.mark.parametrize("question", ["gold", "gold and stocks", "stocks", "fx", "commodities"])
def test_a_market_class_question_reads_the_markets_topic(question, level1):
    with _toolsets.xyz_active_context(True):
        assert "markets" in help_tool._bundled_index()  # non-vacuity: the topic is served here
        env = _call(question)
    assert env["topic"] == "markets", env
    assert env["asked"] == question
    assert "nearest, markets" in env["note"]


def test_crypto_only_reads_universe_selection(level1):
    with _toolsets.xyz_active_context(False):
        assert "markets" not in help_tool._bundled_index()
        env = _call("gold and stocks")
    assert env["topic"] == "universe_selection", env


def test_a_miss_with_a_near_section_carries_the_call_that_reads_it():
    with _toolsets.level1_context(_toolsets.LEVEL1_OFF), pytest.raises(KeelError) as caught:
        _call("trade_management")
    err = caught.value
    assert err.error_code == "not_found"
    assert err.next_call["tool"] == "keel_help"
    nearest = err.next_call["args"]["topic"]
    assert nearest and nearest in err.suggestion  # the same nearest the words name
    assert _call(nearest)["body"]  # and it reads


def test_a_miss_nothing_mentions_carries_the_listing_call():
    with _toolsets.level1_context(LEVEL1), pytest.raises(KeelError) as caught:
        _call("zzqqxxvv")
    err = caught.value
    assert err.error_code == "not_found"
    assert err.next_call == {
        "tool": "keel_help",
        "args": {},
        "reason": "No topic or section mentions 'zzqqxxvv'; the listing names every topic, one line each.",
    }
    with _toolsets.level1_context(LEVEL1):
        envelope = err.to_envelope()
    assert envelope["next_call"]["tool"] == "keel_help"  # served on the envelope, level 1 on


def test_control_a_doc_name_still_wins():
    env = _call("risk_management")
    assert env["topic"] == "risk_management" and "asked" not in env


def test_control_a_strategy_question_is_not_a_market_class_question():
    with _toolsets.xyz_active_context(True), _toolsets.level1_context(LEVEL1):
        env = _call("how do I size positions")
    assert env.get("topic") != "markets" and env["matches"]  # the passages, as before


# ─── The singular words "equity" and "commodity" are not a market-class question (pre-release review, fix lane F6) ──
#
# Review D, 2026-12-21: the alias matches a whole word anywhere in the question and runs before the level 1 search, so
# "equity curve", "return on equity", "sharpe on equity" and "commodity channel index" answered the markets topic
# instead of the search passages they got before F4. The singulars are dropped; the plurals stay.
#
# SEED (run 2026-12-21, reversed by reversing the exact edit): "equity" and "commodity" put back in the alias -> the
# four strategy-question arms red; the plural arms stay green.

from keel.tools.outcomes import _help_aliases  # noqa: E402


@pytest.mark.parametrize(
    "question", ["equity curve", "return on equity", "sharpe on equity", "commodity channel index"]
)
def test_a_strategy_question_naming_equity_or_commodity_is_not_a_market_class_question(
    question, level1
):
    assert _help_aliases.question_address(question, lambda _address: True) is None
    with _toolsets.xyz_active_context(True):
        assert (
            "markets" in help_tool._bundled_index()
        )  # non-vacuity: the markets topic is served here
        try:
            env = _call(question)
        except KeelError as miss:  # a miss reaches the search's own miss, never the markets topic
            assert miss.error_code == "not_found"
            return
    assert env.get("topic") != "markets", env
    assert "nearest, markets" not in (env.get("note") or "")


@pytest.mark.parametrize("question", ["gold", "stocks", "commodities", "equities"])
def test_control_the_plurals_still_read_the_markets_topic(question, level1):
    assert _help_aliases.question_address(question, lambda _address: True) == "markets"
    with _toolsets.xyz_active_context(True):
        env = _call(question)
    assert env["topic"] == "markets", env
