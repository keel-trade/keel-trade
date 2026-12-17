"""Pre-release guidelines text fixes (lane TXT, 2026-12-17; GUIDELINES-CHECKLIST-2026-12-17 rows C3, H2).

Both stores require a tool's text to match its behaviour (OpenAI §1.2(d) and §6.1, Claude §2B); QD-103 says the text
states facts. Each arm reads the text a caller is served and the behaviour it describes:

* ``keel_backtest_run`` (Q-10445): an identical re-run answers from the stored run and uses no backtest (D-04,
  Q-2439), so the hosted text no longer says every call submits a new one.
* ``keel_paper_deploy`` (Q-10446): the first run acts at once unless ``first_run`` says ``next_scheduled_run``
  (D-09); the tool text says so and the ``first_run`` input carries a description.
* ``keel_paper_control`` (Q-10447): every action the served ``action`` enum offers is named in the served
  description, on the hosted list (no ``replace``: D6 §6) and on the full profile with level 1 on (``replace``).
* The paper start's first-run line (Q-10448) says its fills are simulated.

SEEDS (2026-12-17, each reversed by reversing the edit):

* ``backtest_run.py``'s level 1 hosted text without "none if an identical re-run returns the stored run" -> the
  backtest arm reds.
* ``paper_deploy.py``: "and by default first acts, at once (`first_run`)," removed from the hosted text -> the
  paper start arm reds; the ``first_run`` description removed -> the same arm reds on the input.
* ``_level1_enums._off_surface`` returning False (``replace`` served on the hosted list) -> the hosted paper
  control arm reds naming ``replace``; the full-profile arms stay green (control).
* the first-run line's "simulated" removed -> the line arm reds.
"""

from __future__ import annotations

import pytest
from keel.tools.outcomes import OUTCOMES, _bootstrap
from keel.tools.outcomes._toolsets import LEVEL1_CAPABILITIES, Level1State, level1_context

from tests._listed_head_fixtures import listed_surface_snapshot


_bootstrap()

HOSTED_NEW = Level1State(on=True, capabilities=LEVEL1_CAPABILITIES, hosted_definitions="new")
_PROD_ENV = {"KEEL_LISTED_SCREENS_HOSTS": "all", "KEEL_LISTED_PAPER_HOSTS": "all"}


@pytest.fixture(scope="module")
def hosted() -> dict[str, dict]:
    """The production hosted list (screens, paper and research on) with the new definitions, by tool name."""
    with level1_context(HOSTED_NEW):
        snapshot = listed_surface_snapshot(_PROD_ENV, research=True)
    return {t["name"]: t for t in snapshot["tools"]}


def test_backtest_run_says_an_identical_rerun_uses_no_backtest(hosted):
    from keel.tools.outcomes.backtest_run import reused_fields

    text = hosted["keel_backtest_run"]["description"]
    assert (
        "Uses one backtest (`keel_plan_usage`), none if an identical re-run returns the stored run."
        in text
    ), text
    # The behaviour it describes: a reused answer relays the service's words, and they say nothing was spent.
    reused = reused_fields({"reused": {"ref": "btr_1", "at": "2026-12-16T00:00:00Z"}})["reused"]
    assert "no backtest was used" in reused["line"].lower()


def test_paper_deploy_says_the_first_run_acts_at_once_by_default(hosted):
    from keel.tools.outcomes.paper_deploy import PAPER_DEPLOY_LEVEL1_DESCRIPTION, first_trade_block

    tool = hosted["keel_paper_deploy"]
    assert "It starts, and by default first acts, at once (`first_run`)" in tool["description"], (
        tool["description"]
    )
    first_run = tool["inputSchema"]["properties"]["first_run"]
    assert first_run["enum"] == ["now", "next_scheduled_run"]
    words = first_run.get("description", "")
    assert "Omitted or `now`" in words and "at once" in words and "`next_scheduled_run`" in words, (
        words
    )
    assert "first run acts at once" in PAPER_DEPLOY_LEVEL1_DESCRIPTION  # the CLI and local text
    assert first_trade_block({})["when"] == "now"  # the behaviour: omitted is now


def _named(action: str, text: str) -> bool:
    stem = {"pause": "paus", "resume": "resum", "replace": "replac", "update": "updat"}.get(
        action, action
    )
    return stem in text.lower()


def test_paper_control_names_every_action_served_on_the_hosted_list(hosted):
    tool = hosted["keel_paper_control"]
    served = tool["inputSchema"]["properties"]["action"]["enum"]
    assert len(served) >= 5  # not vacuous
    missing = [a for a in served if not _named(a, tool["description"])]
    assert not missing, (missing, tool["description"])


@pytest.mark.parametrize("level1", [True, False], ids=["level1_on", "level1_off"])
def test_paper_control_names_every_action_served_on_the_full_profile(monkeypatch, level1):
    from keel.tools.outcomes._mcp_adapter import effective_description, effective_input_schema

    monkeypatch.setenv("KEEL_SERVER_PROFILE", "full")
    tool = OUTCOMES["keel_paper_control"]
    state = Level1State(
        on=level1, capabilities=frozenset({"books_events"}) if level1 else frozenset()
    )
    with level1_context(state):
        served = effective_input_schema(tool)["properties"]["action"]["enum"]
        text = effective_description(tool)
    assert ("replace" in served) is level1  # not vacuous: the level 1 arm serves replace
    missing = [a for a in served if not _named(a, text)]
    assert not missing, (missing, text)


def test_the_first_run_now_line_says_its_fills_are_simulated():
    from keel.tools.outcomes.paper_deploy import first_trade_block

    now = first_trade_block({})["text"]
    assert now.startswith("First run: now.") and "simulated at live prices" in now, now
    later = first_trade_block({"first_trade": "next_scheduled_run"})["text"]
    assert "live prices" not in later  # states no fill price, so needs no label (control)
