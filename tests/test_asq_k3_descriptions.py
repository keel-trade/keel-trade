"""The hosted copy of lane K3's ten tools says when each applies and what it is not for (spec 01 §3, ASQ-7, ASQ-10).

Research, screens, paper and the monitor: the December copy said what each tool does and, for six of the ten, nothing
of when to use it or which sibling the other case belongs to (report L §3: Keel's guards had removed the "when" both
directories ask for). On claude.ai the description is the one always-present channel besides a result's text (report
H §3.1), so a missing "when" there is missing everywhere.

Read off the list production serves every account (screens, paper and Research on, the new hosted definitions): each
description passes every rule a hosted description answers to (lane R's ``description_violations``), carries "Use this
when" and "Not for", and names the sibling the usual confusion is with; the parameter text that changed says what
each value means and where an id comes from, and passes ``parameter_violations``.

SEEDS (run 2026-12-21, each reversed by reversing the edit): in ``screener_list.py`` drop "Use this when the person
asks which screens there are or names a screen they already have. " from ``_LISTED_LEVEL1_SCREENER_LIST`` ->
``test_each_description_says_when_and_what_it_is_not_for[keel_screener_list]`` reds alone; in ``_output_schemas.py``
drop "check: " from ``_PLAN_WORDS_MORE["template"]`` -> ``test_the_template_says_what_each_study_is`` reds alone.
"""

from __future__ import annotations

import pytest
from keel.tools.outcomes._toolsets import LEVEL1_CAPABILITIES, Level1State, level1_context

from tests._listed_head_fixtures import listed_surface_snapshot
from tests.test_asq_rules import description_violations, parameter_violations


#: Each tool and the siblings its description names for the other case.
SIBLINGS: dict[str, tuple[str, ...]] = {
    "keel_research_plan": ("keel_backtest_run", "keel_strategy_compose", "keel_research_run"),
    "keel_research_run": ("keel_backtest_run", "keel_research_get"),
    "keel_research_get": ("keel_backtest_summarize",),
    "keel_screener_run": ("keel_backtest_run", "keel_screener_view", "keel_screener_view_set"),
    "keel_screener_list": ("keel_screener_run", "keel_screener_view"),
    "keel_screener_view": (
        "keel_screener_run",
        "keel_backtest_summarize",
        "keel_screener_view_set",
    ),
    "keel_screener_view_set": ("keel_strategy_compose", "keel_screener_view"),
    "keel_paper_deploy": ("keel_live_monitor", "keel_paper_control"),
    "keel_paper_control": ("keel_paper_deploy", "keel_live_monitor"),
    "keel_live_monitor": ("keel_backtest_summarize", "keel_paper_control", "keel_app_link"),
}

NEW = Level1State(on=True, capabilities=LEVEL1_CAPABILITIES, hosted_definitions="new")
_PRODUCTION = {"KEEL_LISTED_SCREENS_HOSTS": "all", "KEEL_LISTED_PAPER_HOSTS": "all"}


@pytest.fixture(scope="module")
def hosted(paper_sdk_released_module) -> dict[str, dict]:
    """The list production serves: ``{tool: {"description", "inputSchema"}}``."""
    with level1_context(NEW):
        snapshot = listed_surface_snapshot(_PRODUCTION, research=True)
    return {t["name"]: t for t in snapshot["tools"]}


@pytest.fixture(scope="module")
def paper_sdk_released_module():
    from tests._paper_sdk import paper_sdk_release

    with paper_sdk_release():
        yield


def test_the_ten_tools_are_on_the_list_production_serves(hosted):
    assert set(SIBLINGS) <= set(hosted) and len(SIBLINGS) == 10


@pytest.mark.parametrize("name", sorted(SIBLINGS))
def test_each_description_says_when_and_what_it_is_not_for(hosted, name):
    text = hosted[name]["description"]
    assert "Use this when" in text, name
    assert "Not for" in text, name
    assert text.index("Use this when") < text.index("Not for"), name
    assert description_violations(name, text) == [], name


@pytest.mark.parametrize("name", sorted(SIBLINGS))
def test_each_description_names_its_siblings(hosted, name):
    text = hosted[name]["description"]
    missing = [sibling for sibling in SIBLINGS[name] if sibling not in text]
    assert not missing, (name, missing)


@pytest.mark.parametrize("name", sorted(SIBLINGS))
def test_every_parameters_text_passes_the_hosted_rules(hosted, name):
    props = hosted[name]["inputSchema"].get("properties") or {}
    assert props, name  # not vacuous: every one of the ten takes arguments
    hits = [
        hit
        for key, prop in props.items()
        for hit in parameter_violations(f"{name}.{key}", prop.get("description") or "")
    ]
    assert not hits, hits


def test_the_template_says_what_each_study_is(hosted):
    """The five study types, each by what it measures, on the plan and on the run's direct form."""
    for name in ("keel_research_plan", "keel_research_run"):
        schema = hosted[name]["inputSchema"]["properties"]["template"]
        text = schema["description"]
        for value in schema["enum"]:
            assert f"{value}:" in text, (name, value)
        assert len(schema["enum"]) == 5


def test_the_days_say_what_an_omitted_window_is(hosted):
    """A study left without days measures the last 365 days, not the backtest's window (report I §2.3: a Check read
    0 of 6 after a +55.7% full-history backtest); keel-api's ``TEMPLATE_DAYS`` is the number."""
    text = hosted["keel_research_plan"]["inputSchema"]["properties"]["days"]["description"]
    assert "The template's are the 365 days up to the last day of data" in text
    assert "not a backtest's window" in text


def test_the_words_chat_api_shares_are_byte_for_byte(hosted):
    """chat-api's in-app research tools copy ``template``, ``days``, ``split``, ``coins`` and the read's ``view`` from
    ``_PLAN_WORDS`` / ``_GET_WORDS`` (its ``tests/test_research_conformance.py`` pins them equal; its tool file is a
    chat bundle member). What the MCP tools add is a sentence after each shared line, never an edit of it."""
    from keel.tools.outcomes import _output_schemas as words

    assert (
        words._PLAN_WORDS["template"]
        == "The template form: which study to plan. Send it with subjects."
    )
    assert (
        words._PLAN_WORDS["split"]
        == "A date that divides the days into before and after (YYYY-MM-DD)."
    )
    assert (
        words._GET_WORDS["view"]
        == "A chart's index or exact title: read that chart's rows (25 a page)."
    )
    plan = hosted["keel_research_plan"]["inputSchema"]["properties"]
    # Review C (2026-12-21): the MCP tools word two of those lines' last sentence as a fact
    # (``_PLAN_WORDS_MCP_EDITS``, an edit applied where the MCP tools read the line); the shared tables above stay
    # as they are, and nothing else in a line moves.
    served = dict(words._PLAN_WORDS)
    for key, (old, new) in words._PLAN_WORDS_MCP_EDITS.items():
        assert served[key].count(old) == 1, key
        served[key] = served[key].replace(old, new)
    assert set(words._PLAN_WORDS_MCP_EDITS) == {"template", "subjects"}
    for key, more in words._PLAN_WORDS_MORE.items():
        assert plan[key]["description"].startswith(served[key] + " " + more[:20]), key
    assert plan["subjects"]["description"] == served["subjects"]
    get = hosted["keel_research_get"]["inputSchema"]["properties"]
    assert (
        get["view"]["description"] == words._GET_WORDS["view"] + " " + words._GET_WORDS_MORE["view"]
    )


def test_the_view_edit_says_where_its_revision_comes_from(hosted):
    """``keel_screener_view_set``: every hosted call of it in production errored (report J: 4 of 4)."""
    props = hosted["keel_screener_view_set"]["inputSchema"]["properties"]
    assert (
        "keel_screener_view(include_view_source=true)" in props["expected_revision"]["description"]
    )
    assert "keel_screener_view(include_view_source=true)" in props["view"]["description"]


def test_ids_say_where_they_come_from(hosted):
    said = {
        ("keel_screener_run", "strategy_id"): "keel_screener_list",
        ("keel_screener_view", "run_id"): "keel_screener_run",
        ("keel_research_run", "plan_id"): "keel_research_plan",
        ("keel_research_get", "study_id"): "as a run's answer or the list gives it",
        ("keel_paper_deploy", "strategy_id"): "keel_strategy_search",
        ("keel_paper_control", "deployment_id"): "keel_live_monitor",
    }
    for (tool, key), source in said.items():
        text = hosted[tool]["inputSchema"]["properties"][key]["description"]
        assert source in text, (tool, key, text)


@pytest.mark.parametrize("name", sorted(SIBLINGS))
def test_the_cli_and_the_local_server_read_the_hosted_text(hosted, name):
    """ASQ-18, one text per consumer: with level 1 on, the full profile's description (the CLI, a local server) is
    the hosted text, with the facts only those surfaces act on after it (a local file, the level 1 inputs)."""
    from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
    from keel.tools.outcomes._mcp_adapter import effective_description

    _bootstrap()
    on = Level1State(on=True, capabilities=LEVEL1_CAPABILITIES)
    with level1_context(on), _toolsets.research_served_context(True):
        local = effective_description(OUTCOMES[name])
    assert local.startswith(hosted[name]["description"]), name
    assert "Use this when" in local and "Not for" in local
