"""The names agents asked ``keel_help`` for that no doc carries answer (Q-11068).

Lane RC-A recovered the 90-day ``not_found`` topics from the audit's argument hashes. Still missing on the tree
before this change, level 1 on: ``skill:entry_exit`` (x15), ``overview``, ``docs``, ``monitoring``, ``wallet``,
``graduation``, ``metrics`` and ``rule:ON_CHANGE_TOLERANCE``. Each now answers with what covers it, never a guess:
a namespace miss reads the topic it names, a listing name reads the listing, and a name a skill covers reads the
first served address of ``TOPIC_ALIASES``. A doc's own name always wins; nonsense and skill typos stay misses.

SEEDS (each reversed, 2026-12-18; every control green under each):
  * ``help.py`` as it was before Q-11068 -> 90 of 106 arms red (every name arm; the alias tables do not exist).
  * ``_resolve``'s ``skill:`` route back to ``_skill_result(...)`` -> the ``skill:entry_exit`` arms, its section arm
    and its recovered-name arm red (4 combinations each).
  * the ``LISTING_TOPICS`` branch made ``if False:`` -> the listing-name arms, the overview/docs recovered-name arms
    and the doc-ref arm red.
  * ``_nearest_served`` returning None -> the four alias arms, their recovered-name arms and the served-address arm
    red on both profiles.
  * ``_namespace_close``'s skill arm returning [] -> the skill-typo control red where level 1 serves passages (2 of 4
    combinations): the typo would read passages instead of the skill's did-you-mean.
"""

from __future__ import annotations

import pytest
from keel.errors import KeelError
from keel.hosting import close_request_outcome, current_request_outcome, open_request_outcome
from keel.tools.outcomes import ToolContext, _bootstrap, _toolsets
from keel.tools.outcomes import help as help_tool
from keel.tools.outcomes._toolsets import SERVER_PROFILE_ENV


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset())
STATES = {"on": ON, "off": _toolsets.LEVEL1_OFF}

#: The names RC-A recovered that missed on the tree before (each a call agents made).
MISSED = (
    "skill:entry_exit",
    "overview",
    "docs",
    "monitoring",
    "wallet",
    "graduation",
    "metrics",
    "rule:ON_CHANGE_TOLERANCE",
)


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


def test_the_subjects_exist(profile, level1):
    """Non-vacuity on quantities no seed moves: the corpus, the skills and the alias tables are real."""
    assert len(help_tool._list_bundled_topics()) > 10
    assert "entry_exit_patterns" in help_tool._list_bundled_topics()
    assert "portfolio-review" in help_tool._skill_names()
    assert len(help_tool.TOPIC_ALIASES) >= 4 and {"overview", "docs"} <= help_tool.LISTING_TOPICS


@pytest.mark.parametrize("topic", MISSED)
def test_every_name_rc_a_recovered_answers(topic, profile, level1):
    extra = _ask(topic)
    assert extra["asked"] == topic
    assert extra.get("topic") or extra.get("topics")


def test_a_skill_that_is_a_topic_reads_the_topic(profile, level1):
    extra = _ask("skill:entry_exit")
    assert extra["topic"] == "entry_exit_patterns"
    assert extra["note"].startswith("'entry_exit' is not a skill")


def test_a_rule_that_is_a_topic_reads_the_topic(profile, level1):
    extra = _ask("rule:ON_CHANGE_TOLERANCE")
    assert extra["topic"] == "execution" and "on_change" in extra["body"]
    assert extra["note"].startswith("'ON_CHANGE_TOLERANCE' is not a rule code")


@pytest.mark.parametrize("topic", ["overview", "docs", "Overview", "help", "index"])
def test_a_listing_name_reads_the_listing(topic, profile, level1):
    extra = _ask(topic)
    listing = _ask_empty()
    assert extra["topics"] == listing["topics"] and len(listing["topics"]) > 10
    assert extra["info"].startswith(f"{topic!r} reads this listing")


def _ask_empty() -> dict:
    return help_tool._handler({}, ToolContext()).extra


@pytest.mark.parametrize(
    ("topic", "full", "listed"),
    [
        ("monitoring", "skill:portfolio-review", "skill:portfolio-review"),
        ("wallet", "skill:deploy-and-monitor", "operating_core"),
        ("graduation", "skill:deploy-and-monitor", "skill:portfolio-review"),
        ("metrics", "skill:backtest-and-analyze", "skill:backtest-and-analyze"),
    ],
)
def test_a_name_a_skill_covers_reads_the_first_served(topic, full, listed, profile, level1):
    """The listed profile withholds ``deploy-and-monitor`` only from a caller whose level 1 is off: a level 1 caller
    is served its level 1 text there too (agent-surface-quality F4), so it answers as on the full profile."""
    extra = _ask(topic)
    served = full if profile == "full" or level1 == "on" else listed
    assert extra["topic"] == served and extra["body"]
    assert extra["note"] == f"No topic is named {topic!r}; this is the nearest, {served}."


def test_a_namespace_topic_reads_one_section_too(profile, level1):
    """F138's section read goes through the same route: ``skill:entry_exit#<section>`` reads the topic's section."""
    whole = help_tool._resolve({"topic": "entry_exit_patterns"}, whole=True).extra
    first = help_tool.section_topics(whole["topic"], whole["body"])[0]
    anchor = first.partition("#")[2]
    extra = _ask(f"skill:entry_exit#{anchor}")
    assert extra["topic"] == first


def test_the_listing_name_records_the_index():
    token = open_request_outcome()
    try:
        _ask("overview")
        assert current_request_outcome().get("doc_ref") == "(index)"
    finally:
        close_request_outcome(token)


# ── Controls ────────────────────────────────────────────────────────────────────────────────────────────────────


def test_control_nonsense_still_misses(profile, level1):
    with pytest.raises(KeelError) as raised:
        _ask("zzqqxx")
    assert raised.value.error_code == "not_found"
    with pytest.raises(KeelError) as raised:
        _ask("skill:zzqqxx")
    assert raised.value.error_code == "not_found" and "Skill not found" in str(raised.value)


def test_control_a_skill_typo_keeps_the_skills_did_you_mean(profile, level1):
    with pytest.raises(KeelError) as raised:
        _ask("skill:strategy-creatoin")
    assert "Did you mean: strategy-creation" in raised.value.suggestion


def test_control_a_real_skill_and_rule_are_what_they_were(profile, level1):
    skill = _ask("skill:strategy-creation")
    assert skill["topic"] == "skill:strategy-creation" and "asked" not in skill
    rule = _ask("rule:TYPE_MISMATCH")
    assert rule["code"] == "TYPE_MISMATCH" and "asked" not in rule


def test_control_the_empty_listing_is_what_it_was(profile, level1):
    extra = _ask_empty()
    assert "asked" not in extra and extra["info"].startswith("No topic specified")


def test_control_no_alias_shadows_a_doc():
    """A doc's file name or declared name always wins: no alias or listing name is one (it would be dead)."""
    index = help_tool._bundled_index()
    declared = help_tool._declared_aliases(index)
    names = set(help_tool.TOPIC_ALIASES) | set(help_tool.LISTING_TOPICS)
    assert names and not (names & (set(index) | set(declared)))
    assert not (names & (help_tool.EXECUTION_TOPICS | help_tool.PLAN_TOPICS))
    assert not (names & set(help_tool.SECTION_ALIASES))


def test_every_alias_has_a_served_address_on_every_surface(profile, level1):
    unserved = [k for k in help_tool.TOPIC_ALIASES if help_tool._nearest_served(k) is None]
    assert unserved == []
