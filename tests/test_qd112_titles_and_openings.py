"""QD-112 (founder, 2026-12-16): the words a person reads when a host asks to run a Keel tool.

claude.ai's permission list shows each tool's title and about the first 70 characters of its description
(``level-3-stills/hosts/claude-ai/claude-ai-0b-permissions.jpg``); the card header repeats the title. Tonight's
sheet, applied directly and served to everyone (no ``level1.hosted_definitions`` flag):

* **C1, titles.** A title names the step in plain words, with no internal noun: fork, diff, commit, contract,
  readiness, deployments. The 23 changed titles are pinned here.
* **C2, the row's first words.** The first characters of every hosted description are plain words: no backticked
  tool name, id or argument, no routing cue ("Use when ..."), no "caller's org", no "server HEAD". What they pushed
  out moved later in the same text. The window is 64 characters, the shortest row the stills show cut at a word.
  It is read on the lists that serve Research (every host on staging and in production), in the reviewed and the
  new definitions.

``PENDING`` names any row not applied yet, with why; a pending tool that already passes reds, so the list cannot
outlive its reason. It is empty: the last two (compare, run) landed once lane R9P's edits to their files did.

SEEDS (R9T, 2026-12-16, each reversed by writing the file's original bytes back):
* ``library.py``'s fork title back to "Fork Library Entry": the internal-noun arm and the pin arm red, naming it.
* ``research_get.py``'s description opening back to "Use when the user asks about a study's results; ...": the
  opening arm reds naming keel_research_get in both definitions; the title arms stay green.
"""

from __future__ import annotations

import re

import pytest
from keel.tools.outcomes._toolsets import LEVEL1_CAPABILITIES, Level1State, level1_context

from tests._listed_head_fixtures import listed_surface_snapshot


#: C1: the 23 titles tonight's sheet changed, as served on the hosted list (and the local server).
C1_TITLES = {
    "keel_account_status": "Check Account and Plan",
    "keel_backtest_positions": "Read a Backtest's Positions",
    "keel_backtest_summarize": "Show Backtest Results",
    "keel_backtest_watch": "Wait for a Backtest to Finish",
    "keel_components_get": "Read a Strategy Component",
    "keel_components_get_many": "Read Strategy Components",
    "keel_components_search": "Search Strategy Components",
    "keel_help": "Read Keel Help",
    "keel_library_fork": "Copy a Library Strategy",
    "keel_library_get": "Read a Library Strategy",
    "keel_library_list": "Browse the Strategy Library",
    "keel_live_monitor": "Read Running Strategies",
    "keel_paper_control": "Change a Paper Run (Simulated)",
    "keel_paper_deploy": "Start a Paper Run (Simulated)",
    "keel_plan_usage": "Check Plan Limits",
    "keel_research_plan": "Plan a Study (Spends Nothing)",
    "keel_screener_view": "Show Screen Results",
    "keel_strategy_diff": "Compare Strategy Versions",
    "keel_strategy_fork": "Copy a Strategy",
    "keel_strategy_get": "Show a Strategy",
    "keel_strategy_history": "List Strategy Versions",
    "keel_strategy_readiness": "Check What a Strategy Still Needs",
    "keel_strategy_restore": "Restore an Earlier Version",
}

INTERNAL_NOUN = re.compile(r"\b(?:fork|diff|commit|contract|readiness|deployments?)\b", re.IGNORECASE)

#: C2: what the first words may not carry.
ROW = 64
NOT_PLAIN = re.compile(r"`|\bUse when\b|caller's org|server HEAD")

#: C2 rows not applied yet, with why (see the module docstring). Empty: every row is applied.
PENDING: dict[str, str] = {}

NEW = Level1State(on=True, capabilities=LEVEL1_CAPABILITIES, hosted_definitions="new")
_ENV = {"KEEL_LISTED_SCREENS_HOSTS": "all", "KEEL_LISTED_PAPER_HOSTS": "all"}


def _tools(*, new: bool) -> list[dict]:
    if new:
        with level1_context(NEW):
            return listed_surface_snapshot(_ENV, research=True)["tools"]
    return listed_surface_snapshot(_ENV, research=True)["tools"]


@pytest.fixture(scope="module")
def served() -> dict[str, list[dict]]:
    return {"reviewed": _tools(new=False), "new": _tools(new=True)}


def _title(tool: dict) -> str:
    return (tool.get("annotations") or {}).get("title") or tool.get("title") or ""


@pytest.mark.parametrize("definitions", ["reviewed", "new"])
def test_every_hosted_title_names_the_step_in_plain_words(served, definitions):
    tools = served[definitions]
    assert len(tools) >= 38  # not vacuous: the whole production list
    bad = [(t["name"], _title(t)) for t in tools if INTERNAL_NOUN.search(_title(t))]
    assert not bad, bad
    assert all(_title(t) for t in tools)


@pytest.mark.parametrize("definitions", ["reviewed", "new"])
def test_the_sheets_titles_are_served(served, definitions):
    titles = {t["name"]: _title(t) for t in served[definitions]}
    assert set(C1_TITLES) <= set(titles), sorted(set(C1_TITLES) - set(titles))
    assert {n: titles[n] for n in C1_TITLES} == C1_TITLES


@pytest.mark.parametrize("definitions", ["reviewed", "new"])
def test_the_permission_rows_first_words_are_plain(served, definitions):
    tools = served[definitions]
    rows = {t["name"]: t.get("description", "")[:ROW] for t in tools}
    assert len(rows) >= 38 and all(len(r) == ROW for r in rows.values())  # not vacuous
    bad = {n: r for n, r in rows.items() if NOT_PLAIN.search(r) and n not in PENDING}
    assert not bad, bad


def test_every_pending_row_still_needs_its_change(served):
    """A pending tool whose first words are already plain in both definitions is a stale exception."""
    still = {
        n
        for tools in served.values()
        for t in tools
        if (n := t["name"]) in PENDING and NOT_PLAIN.search(t.get("description", "")[:ROW])
    }
    assert still == set(PENDING), sorted(set(PENDING) - still)


def test_control_the_patterns_read_what_they_guard():
    for said in ("Fork Strategy", "Diff Strategy Versions", "Get Strategy Readiness", "Monitor Live Deployments"):
        assert INTERNAL_NOUN.search(said), said
    for plain in ("Copy a Strategy", "Compare Strategy Versions", "Read Running Strategies"):
        assert not INTERNAL_NOUN.search(plain), plain
    for said in (
        "Use when the user asks about a study's results; not for one",
        "Fork a verified Keel Library entry into the caller's org as an",
        "Submits a new backtest of a strategy at server HEAD unless",
        "Waits on a running backtest (from `keel_backtest_run`) until",
    ):
        assert NOT_PLAIN.search(said), said
    assert not NOT_PLAIN.search("Reads a study's results: each measurement against the user's bars")
