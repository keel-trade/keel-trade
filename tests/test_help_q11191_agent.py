"""``keel_help`` answers ``agent``, ``agents`` and ``agent wallet`` on every profile (Q-11191).

An agent helping a user go live asked ``builder, fees, agent, account`` (2026-10-29): on the listed profile ``agent``
found nothing, and on the full profile it "hit" only through a passing word in ``view_language``. No skill mentions
the Hyperliquid agent wallet; ``operating_core`` (served on every profile) says real capital is a web-app step, and on
the listed profile that this connector connects no wallet. A principal probing internal names the
same day (``s3, database, internal, key, sign, withdraw``) must still get no alias answer.

SEEDS (each reversed, 2026-12-20; every control green under each):
  * the three ``TOPIC_ALIASES`` rows removed -> every ``agent`` arm red on the listed profile (a not_found) and on the
    full profile (the view_language passages, no ``operating_core``): 24 of 60.
  * ``_served``'s ``operating_core`` arm returning False -> every ``agent`` arm red (24 of 60).
"""

from __future__ import annotations

import pytest
from keel.errors import KeelError
from keel.tools.outcomes import ToolContext, _bootstrap, _toolsets
from keel.tools.outcomes import help as help_tool
from keel.tools.outcomes._toolsets import SERVER_PROFILE_ENV


_bootstrap()

STATES = {
    "on": _toolsets.Level1State(on=True, capabilities=frozenset()),
    "off": _toolsets.LEVEL1_OFF,
}

#: The names the go-live ask used, as agents type them.
AGENT_NAMES = ("agent", "agents", "agent wallet", "agent_wallet", "Agent-Wallet", "AGENTS")

#: The names one principal probed in a day (2026-10-29); none may read a doc by alias.
PROBES = ("s3", "database", "internal", "key", "sign", "withdraw")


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


def test_the_answer_carries_what_the_ask_needs(profile, level1):
    """Non-vacuity, on text no seed moves: the served base document says real capital is a web-app step, and the
    listed profile's says this connector connects no wallet."""
    body = help_tool._operating_core_result().extra["body"]
    assert "web app" in body and "keel_app_link" in body
    assert ("connect wallets" in body) is (profile == "listed")


@pytest.mark.parametrize("topic", AGENT_NAMES)
def test_an_agent_name_reads_the_operating_core(topic, profile, level1):
    extra = _ask(topic)
    assert extra["topic"] == "operating_core" and extra["body"]
    assert extra["asked"] == topic
    assert extra["note"] == f"No topic is named {topic!r}; this is the nearest, operating_core."


# ── Controls ────────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("topic", PROBES)
def test_control_a_probe_gets_no_alias(topic, profile, level1):
    """A probe stays what it was: a not_found, or (level 1) passages that match its words, never a doc by alias."""
    assert help_tool._nearest_served(help_tool._normalize_topic(topic)) is None
    try:
        extra = _ask(topic)
    except KeelError as raised:
        assert raised.error_code == "not_found"
        return
    assert "topic" not in extra and extra["matches"]


def test_control_nonsense_still_misses(profile, level1):
    with pytest.raises(KeelError) as raised:
        _ask("zzqqxx")
    assert raised.value.error_code == "not_found"


def test_control_a_doc_name_still_wins(profile, level1):
    extra = _ask("entry_exit_patterns")
    assert extra["topic"] == "entry_exit_patterns" and "asked" not in extra
