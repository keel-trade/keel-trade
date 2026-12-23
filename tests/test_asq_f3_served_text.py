"""The served text fixes of review C (agent-surface-quality fix lane F3, 2026-12-21): M3, M5 and the scanner list.

Review C read every string the hosted connector serves (the 42 tool descriptions and their parameter text, level 1
on, as production serves them) against the two directories' rules as ``decisions.md`` records them ("What the
directories actually say") and against what ChatGPT's scanner flagged in September (Q-1748, Q-1804, Q-1947: text
that reads as an order to the model). Each arm reads the surface through the real listed server
(``_listed_head_fixtures.listed_surface_snapshot``), never a constant.

* **M3**: a description opens with what the tool does, in the third person ("Saves …", "Finds …"), never as an
  order ("Save …", "Find …").
* **M5**: no static text promises a comparison of plans (ChatGPT is served none: ASQ-9, O-2); the help topic on
  plans says what a refusal names for the host that asked.
* **The scanner list**: sixteen parameter and result lines said as facts ("Takes no other argument.", "Not a study
  input: …", "Omitted: …"), each keeping its fact.

SEEDS (2026-12-21, each an exact edit reversed by its exact inverse, ``PYTHONDONTWRITEBYTECODE=1``): see each test.
"""

from __future__ import annotations

import re

import pytest
from keel import plans_link
from keel.tools.outcomes._toolsets import LEVEL1_CAPABILITIES, Level1State, level1_context

from tests._listed_head_fixtures import listed_surface_snapshot


HOSTS_ALL = {"KEEL_LISTED_SCREENS_HOSTS": "all", "KEEL_LISTED_PAPER_HOSTS": "all"}


@pytest.fixture(scope="module")
def served() -> dict:
    """The hosted connector's surface as production serves it: level 1 on with the new definitions, screens, paper
    and research listed. ``{"tools": [...], "instructions": str}``."""
    new = Level1State(on=True, capabilities=LEVEL1_CAPABILITIES, hosted_definitions="new")
    with level1_context(new):
        return listed_surface_snapshot(HOSTS_ALL, research=True)


def _descriptions(served: dict) -> dict[str, str]:
    return {tool["name"]: tool["description"] for tool in served["tools"]}


def _parameter_text(served: dict) -> dict[tuple[str, str], str]:
    """Every described input of every served tool: ``(tool, parameter)`` -> its text (top-level properties)."""
    out: dict[tuple[str, str], str] = {}
    for tool in served["tools"]:
        for name, prop in ((tool.get("inputSchema") or {}).get("properties") or {}).items():
            if isinstance(prop, dict) and isinstance(prop.get("description"), str):
                out[(tool["name"], name)] = prop["description"]
    return out


#: Bare verbs a description could open with as an order to the model. The third-person form of each ("Saves",
#: "Finds") states what the tool does; a noun phrase or a question ("Which coins rank …") is neither.
IMPERATIVE_OPENERS = frozenset(
    "Add Ask Build Call Cancel Change Check Compare Copy Create Explain Fetch Find Fork Get Give List Look Make Open "
    "Pass Pause Plan Publish Read Record Report Restore Return Run Save Search Send Set Show Start Stop Summarize "
    "Tell Test Use Wait Watch Write".split()
)


def test_m3_no_served_description_opens_as_an_order(served) -> None:
    """Review C M3: ``keel_record`` ("Save what was learned …"), ``keel_find`` ("Find what …"),
    ``keel_strategy_notes_add`` ("Add a note to …") and ``keel_plan_usage`` ("Report the org's …") opened with a bare
    verb, the form the scanner flagged in September. All 42 are swept.

    SEED: ``record.LISTED_DESCRIPTION`` back to "Save what was learned" -> red on ``keel_record`` alone."""
    descriptions = _descriptions(served)
    assert len(descriptions) == 43
    opening = {name: text.split(None, 1)[0].strip(":,") for name, text in descriptions.items()}
    orders = {name: word for name, word in opening.items() if word in IMPERATIVE_OPENERS}
    assert orders == {}
    assert opening["keel_record"] == "Saves" and opening["keel_find"] == "Finds"
    assert opening["keel_strategy_notes_add"] == "Adds" and opening["keel_plan_usage"] == "Reports"
    # not vacuous: the sweep reads third-person verbs (most tools) and would read their bare forms
    third_person = [w for w in opening.values() if w.endswith("s") and w[:-1] in IMPERATIVE_OPENERS]
    assert len(third_person) >= 20, sorted(opening.values())


def test_m5_no_served_static_text_promises_a_plan_comparison(served) -> None:
    """Review C M5: ``keel_plan_usage``'s description said "its limits and which plans include more", which ChatGPT
    is never served. No description and no parameter text says which plans include more, on any host (one text for
    every host, ASQ-18); what a plan read returns where plans are shown rides its answer.

    SEED: the first of ``plan_status.PLAN_USAGE_LEVEL1_EDITS`` removed -> red on ``keel_plan_usage``. The server
    instructions still carry the sentence (``operating_core.md``, a chat bundle member: see the lane's handoff), so
    they are pinned here as they are, and this arm reds the day they change without it."""
    promise = re.compile(
        r"plans? (?:that )?(?:include|run|cover)s? (?:more|faster|it)|which plans", re.I
    )
    texts = {
        **_descriptions(served),
        **{f"{t}.{p}": text for (t, p), text in _parameter_text(served).items()},
    }
    assert len(texts) > 150
    assert {name: text for name, text in texts.items() if promise.search(text)} == {}
    usage = _descriptions(served)["keel_plan_usage"]
    assert usage.startswith(
        "Reports the account's Keel plan and each limit with its numbers and reset; sign-in, identity and visible "
        "tools are `keel_account_status`."
    )
    assert (
        "spends no quota" in usage and "timeframe" in usage
    )  # the facts the reviewed text carried stay
    assert promise.search(
        "its limits and which plans include more"
    )  # the reader finds the old sentence
    # owed (the corpus is a chat bundle member, not edited by this lane): the instructions' sentence
    assert "the reset and which plans include more, not prices" in served["instructions"]


@pytest.mark.parametrize(
    "client,names",
    [
        ("ChatGPT", "names the numbers and the reset, and"),
        ("Codex", "names the numbers and the reset, and"),
        ("Claude", "names the numbers, the reset and which plans include more, and"),
        (None, "names the numbers, the reset and which plans include more, and"),
    ],
)
def test_m5_the_help_topic_on_plans_says_what_this_host_is_served(client, names) -> None:
    """The help topic on plans is rendered for the caller, so it says what a refusal names on that host.

    SEED: ``help._plan_result`` reading ``plans_shown()`` as true always -> red on the ChatGPT and Codex arms."""
    from keel.tools.outcomes import help as help_tool

    with plans_link.client_context(client):
        body = help_tool._plan_result("plan").extra["body"]
    assert names in body
    assert ("which plans" in body) is (client not in ("ChatGPT", "Codex"))
    assert "the same call is refused the same way until then." in body


#: The scanner list: ``(tool, parameter)`` -> (what it says now, the order it replaced).
SCANNER_PARAMETERS = {
    ("keel_research_plan", "template"): ("Goes with `subjects`.", "Send it with subjects."),
    ("keel_research_plan", "subjects"): (
        "A keel_strategy_search row's `study_ref` is one.",
        "Copy `study_ref`",
    ),
    ("keel_research_plan", "delay"): ("Not a study input: ", "Leave out:"),
    ("keel_research_plan", "exposure_multiple"): ("Not a study input: ", "Leave out:"),
    ("keel_research_plan", "vol_cap"): ("Not a study input: ", "Leave out:"),
    ("keel_research_plan", "axes"): (
        "each address is one that keel_research_get(subject=…) lists",
        "copy each address",
    ),
    ("keel_research_run", "plan_id"): ("Takes no other argument.", "Send it alone."),
    ("keel_research_run", "subjects"): (
        "A keel_strategy_search row's `study_ref` is one.",
        "Copy `study_ref`",
    ),
    ("keel_research_get", "library"): ("Takes no other argument.", "Send it with nothing else."),
    ("keel_research_get", "subject"): ("alone or with `include`.", "send it alone"),
    ("keel_backtest_run", "start_date"): (
        "Variants (another clock, parameters or universe) compare over one window when each carries the first "
        "run's start_date and end_date",
        "then pass its start_date/end_date",
    ),
    ("keel_paper_deploy", "schedule"): ("Omitted: the platform default.", "Omit for"),
    ("keel_share_create", "permission"): (
        "Either one, or both if the two match;",
        "Give either one",
    ),
}


def test_the_scanner_list_reads_as_facts(served) -> None:
    """Review C's scanner list: each line now states its fact, and none keeps the order it replaced.

    SEED: ``_output_schemas._PLAN_WORDS_MCP_EDITS`` emptied -> red on the plan's and the direct run's ``template``
    and ``subjects`` (4 arms' worth: 3 rows); ``_RUN_WORDS["plan_id"]`` back to "Send it alone." -> red on that row."""
    text = _parameter_text(served)
    for key, (now, before) in SCANNER_PARAMETERS.items():
        assert key in text, key
        assert now in text[key], (key, text[key])
        assert before not in text[key], (key, text[key])
    descriptions = _descriptions(served)
    deploy = descriptions["keel_paper_deploy"]
    assert "one call starts it; there is no second, confirming call." in deploy
    assert "confirmation step" not in deploy
    # one form of the allowance clause wherever a call spends one (review C: the screen run and the study run agreed
    # in fact and differed in form)
    assert (
        "uses one study from the plan's allowance (`keel_plan_usage`)."
        in descriptions["keel_research_run"]
    )
    assert (
        "Uses one backtest from the plan's allowance (`keel_plan_usage`)."
        in descriptions["keel_screener_run"]
    )
    assert not [name for name, said in descriptions.items() if "; see `keel_plan_usage`" in said]
    # no served parameter still opens a sentence with one of the orders the list replaced
    orders = re.compile(r"(?:^|[.;:] )(?:Send it|Leave out|Copy `|Give either|Omit for)\b")
    assert {key: said for key, said in text.items() if orders.search(said)} == {}
    assert orders.search("The plan to run. Send it alone.")  # the reader finds the old form


def test_the_synonym_conflict_states_what_the_tool_takes() -> None:
    """Lane D's refusal of one input sent under two names with different values said "Re-call `tool` with one
    `name`."; it states the fact, and still names the call to make as the next action.

    SEED: the reason back to "Re-call" -> red."""
    from keel.tools.outcomes import _mcp_adapter as adapter

    envelope = adapter._synonym_conflict(
        "keel_backtest_run", "start", "start_date", "2025-01-01", "2025-02-01", {}
    )
    reason = envelope["suggested_next_action"]["reason"]
    assert reason == "`keel_backtest_run` takes one `start_date`."
    assert "Re-call" not in str(envelope)
    assert envelope["suggested_next_action"]["tool"] == "keel_backtest_run"


def test_the_accuracy_nits(served) -> None:
    """Review C's accuracy nits: ``keel_app_link``'s ``id`` text names every id its description and its handler
    accept; ``keel_backtest_positions`` says where a run's id comes from as its siblings do; a record's read-back
    line no longer says "every record" of a read that is capped.

    SEED: ``open_in_app``'s ``id`` text without the study and project ids -> red on the first arm."""
    from keel.tools.outcomes import open_in_app, record

    text = _parameter_text(served)
    link = text[("keel_app_link", "id")]
    for prefix in ("str_", "btr_", "dep_", "stu_", "prj_"):
        assert f"`{prefix}...`" in link, prefix
        assert open_in_app.kind_for_id(f"{prefix}{'a' * 26}") is not None, (
            prefix
        )  # the handler takes it
        assert f"`{prefix}...`" in _descriptions(served)["keel_app_link"], prefix
    assert "23 characters" in link
    positions = text[("keel_backtest_positions", "backtest_id")]
    assert "the `run_id` that `keel_backtest_run` returns" in positions
    for sibling in ("keel_backtest_summarize", "keel_backtest_watch"):
        assert "the `run_id` that `keel_backtest_run` returns" in text[(sibling, "backtest_id")]
    assert "lists the records about it" in record.FIND_LINE_ABOUT
    assert "every record" not in record.FIND_LINE_ABOUT


def test_the_component_read_says_what_it_answers_for_a_near_name(served) -> None:
    """After lane F2: ``keel_components_get`` answers a name in another case, a known alias, or one letter off a name
    of six letters or more with the registered name (``components_help.served_name``), so its description no longer
    says only "`name` is case-sensitive".

    SEED: the description's sentence back to "`name` is case-sensitive." -> red."""
    from keel.tools.outcomes import components_help

    said = _descriptions(served)["keel_components_get"]
    assert (
        "A `name` in another case, a known alias, or one letter off a name of six letters or more is answered with "
        "the registered name, the one to write, and the answer says so." in said
    )
    assert "`name` is case-sensitive." not in said
    # the facts the sentence states are the code's
    assert components_help.ONE_EDIT_MIN == 6
    assert components_help.served_name("rsi") == ("RSI", "case")
    assert components_help.served_name("RSI") == ("RSI", "registered")


def test_the_pick_day_text_says_which_day_a_clamped_run_uses() -> None:
    """After lane F2: a ``pick_day`` earlier than the first day the coin rule allows runs as of that FIRST day (the
    clamp's words say it is later than the day asked); the parameter text said "runs as of that day".

    SEED: the text back to "A day before the earliest the rule allows runs as of that day" -> red."""
    from keel.tools.outcomes import get

    text = get("keel_backtest_run").input_schema["properties"]["pick_day"]["description"]
    assert (
        "A day earlier than the first the rule allows runs as of that first day, and the answer says so."
        in text
    )
    assert "runs as of that day," not in text


def test_the_recover_skill_is_offered_for_its_two_triggers_only() -> None:
    """Review C: ``recover-from-error``'s level 1 description triggered on the bare words "always ..." and
    "never ...", far wider than the skill: any sentence with "always" could offer a skill about refused calls. Its
    body covers two things, and the description now names those two: a call that keeps failing or is refused, and a
    standing rule the person states for every later run (or asks to read back).

    SEED: the old description restored -> red on the bare triggers."""
    from keel import skills

    said = " ".join(skills.load_skill("recover-from-error").for_reader(True).description.split())
    assert said.startswith("Use when a Keel call keeps failing or being refused,")
    assert "states a standing rule for every later Keel run" in said
    assert "what Keel has kept about how they work" in said
    for bare in ('"always', '"never', "remember how I work"):
        assert bare not in said, bare
    assert "Not for a single refusal whose answer already names its fix." in said
    assert len(said) <= 1_024
    # not vacuous: the reader is the level 1 text, which differs from the base one
    base = " ".join(skills.load_skill("recover-from-error").for_reader(False).description.split())
    assert base != said and base.startswith("Triage repeated")
