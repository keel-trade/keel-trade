"""The hosted description budget with level 1 (QD-85; the founder's F4).

The founder's ceiling for the hosted connector's tool descriptions was 15,000
characters, 17,000 with paper (F4); agent-surface-quality raised it for the
spec 01 §3 description shape (ASQ-10, 2026-12-21: ``SCREENS_ON_CEILING`` /
``SCREENS_PAPER_ON_CEILING`` in ``test_listed_screens.py``, the one home of the
figures). Level 1 lists two tools there, ``keel_record`` and ``keel_find``
(QD-85), only for a caller whose ``/v1/me`` block says
``hosted_definitions: "new"``. Their room comes from shortening existing hosted
descriptions that instruct the model (``listed_level1_description``, served to
the same caller), never from cutting a fact.

Every hosted list is measured here, in both definitions:

* the reviewed definitions (level 1 off, unbound or on-but-reviewed): today's
  lists, byte for byte (the head fixture and ``build_chatgpt_submission.py
  --check`` hold that; this file only re-measures them);
* the new definitions: the shortened copy, and the two tools where they fit.

The two tools need 893 characters. The two screens lists without paper cannot
find them (screens alone sits at its 15,000 ceiling today, and the shortenings
free about 630 there), so ``_toolsets.listed_level1_tools`` serves the two tools
on every list but those: with paper (17,000), which is every host on staging and
in production (``values-*.yaml``: ``KEEL_LISTED_PAPER_HOSTS: all``), and without
screens. This file goes green once the integrator's lines in
``handoffs/R3-F.md`` (``LISTED_LEVEL1_TOOLS``, that condition) are applied.

SEEDS (run 2026-12-14, each reverted by reversing the edit):

* put ", ask the user first" back into ``paper_control.py``'s
  ``_LISTED_LEVEL1_PAPER_CONTROL``: ``test_the_new_copy_describes_rather_than_steers``
  reds naming it; the budget arms stay green.
* drop "`keel_backtest_summarize`" from ``backtest_compare.py``'s level 1 copy:
  ``test_the_new_copy_only_shortens_and_names_everything_it_named`` reds.
* serve the two tools on every list (no screens condition): the ``screens`` and
  ``screens+research`` new arms red over their 15,000 ceiling.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from keel.data import claims as sdk_claims
from keel.tools.outcomes import OUTCOMES
from keel.tools.outcomes._toolsets import (
    LEVEL1_CAPABILITIES,
    Level1State,
    level1_context,
    xyz_active_context,
)

from tests._listed_head_fixtures import listed_surface_snapshot
from tests.test_listed_screens import (
    _COMPOSE_PINNED,
    DESCRIPTION_MAX_CHARS,
    SCREENS_ON_CEILING,
    SCREENS_PAPER_ON_CEILING,
)
from tests.test_policy_scan import FORBIDDEN_TEXT_RE, IMPERATIVE_RE, STEERING_RE


#: QD-85: what level 1 lists on the hosted connector.
#: Q-11050 (option B, 2026-12-17): keel_backtest_cancel and keel_shares_list joined, their room taken from the
#: shortenings marked Q-11050 below (keel_shares_end stays local only: sharing.revoke, S-7).
HOSTED_LEVEL1_TOOLS = frozenset(
    {
        "keel_find",
        "keel_record",
        "keel_backtest_cancel",
        "keel_shares_list",
        "keel_indicator_screen",
    }
)

#: The existing hosted tools that carry shorter copy for the new definitions (handoffs/D7.md, QD-85).
SHORTENED = frozenset(
    {
        "keel_account_status",  # Q-11050
        "keel_app_link",  # Q-11050
        "keel_backtest_compare",
        "keel_backtest_positions",  # agent-surface-quality K2: new copy where the reviewed copy was the only one
        "keel_backtest_run",
        "keel_backtest_summarize",  # agent-surface-quality K2
        "keel_backtest_watch",
        "keel_components_get",  # agent-surface-quality K1: new copy where the reviewed copy was the only one
        "keel_components_get_many",
        "keel_components_search",
        "keel_connection_check",
        "keel_feedback",
        "keel_help",  # agent-surface-quality K1
        "keel_library_fork",
        "keel_library_get",
        "keel_library_list",  # agent-surface-quality K1
        "keel_live_monitor",
        "keel_paper_control",
        "keel_paper_deploy",
        "keel_plan_usage",  # agent-surface-quality K1 (an edit: its reviewed copy differs with paper)
        "keel_screener_list",  # agent-surface-quality K3: one text for every host (spec 01 §3)
        "keel_screener_run",
        "keel_screener_view",  # agent-surface-quality K3
        "keel_screener_view_set",
        "keel_strategy_compose",
        "keel_strategy_diff",
        "keel_strategy_fork",
        "keel_strategy_history",  # agent-surface-quality K1
        "keel_strategy_notes_add",  # Q-11050
        "keel_strategy_notes_read",
        "keel_strategy_readiness",  # Q-11050
        "keel_strategy_restore",
        "keel_strategy_search",
    }
)

#: Shortened by edits to each host's reviewed copy (it differs by host), so on a host whose copy carries none of the
#: edited text the tool is served as reviewed: the screen tools' Research copy is already short.
EDITED = frozenset(
    {
        "keel_live_monitor",
        # keel_screener_run and keel_screener_view_set carried edits until agent-surface-quality (lane K3): each now
        # carries one whole text, served on every host (ASQ-18), so they left this set.
        "keel_strategy_compose",
        # Q-11050: edits to each host's copy
        "keel_account_status",
        "keel_app_link",
        "keel_strategy_notes_add",
        "keel_strategy_readiness",
        # agent-surface-quality K1: one sentence added to each host's copy (paper on and off differ)
        "keel_plan_usage",
    }
)

#: Reworded, not shortened (round L2, lane C3, handoffs/RL2-C3.md): one equal-length ``(old, new)`` edit each, so no
#: character is added (QD-85) and every backticked name is kept. L2-48 says the answer's ``recent_runs`` holds the last
#: runs by ``run_id``; L2-49 says a share's page is fixed and not editable.
REWORDED = frozenset({"keel_share_create", "keel_strategy_get"})

#: A named thing the new copy leaves out on purpose: the library's suggestion of where new web users start, which
#: steers the model to one entry and states nothing about the tool.
#: I-1 (round 3c): the library read and fork no longer name a backtest, which steered a hosted fork-and-run through a
#: read and a run first (5 to 6 calls against 3, ``J02-hosted-three-tiers.md``); a fork's answer carries its next call.
DROPPED_ON_PURPOSE = {
    "keel_library_fork": {"`ma-crossover-crypto`", "`keel_backtest_run`"},
    "keel_library_get": {"`keel_backtest_run`"},
}

#: The instructions to the model the shortenings take out (handoffs/D7.md). None may remain in the new copy.
DIRECTIVE_PHRASES = (
    "ask the user",
    "when the user asks or agrees",
    "before a fork",
    "watch again",
    "the entry point",
    "start from",
    "change only the asked-for",
    "see `keel_plan_usage`",
    "is a step you take",
    "when a call fails for an environmental reason",
)

NEW = Level1State(on=True, capabilities=LEVEL1_CAPABILITIES, hosted_definitions="new")

_SCREENS = {"KEEL_LISTED_SCREENS_HOSTS": "all"}
_PAPER = {"KEEL_LISTED_PAPER_HOSTS": "all"}

#: Every hosted list: (label, screens, paper, research).
ARMS = [
    ("base", False, False, False),
    ("research", False, False, True),
    ("screens", True, False, False),
    ("screens+research", True, False, True),
    ("paper", False, True, False),
    ("paper+research", False, True, True),
    ("screens+paper", True, True, False),
    ("screens+paper+research", True, True, True),  # production: every listed host today
]
ARM_IDS = [a[0] for a in ARMS]

_CODE = re.compile(r"`[^`]+`")


def _served(screens: bool, paper: bool, research: bool, *, new: bool) -> dict[str, str]:
    env = {**(_SCREENS if screens else {}), **(_PAPER if paper else {})} or None
    if new:
        with level1_context(NEW):
            snapshot = listed_surface_snapshot(env, research=research)
    else:
        snapshot = listed_surface_snapshot(env, research=research)
    return {t["name"]: t.get("description", "") for t in snapshot["tools"]}


@pytest.fixture(scope="module")
def lists() -> dict[str, dict[str, dict[str, str]]]:
    """``{arm: {"reviewed": {tool: text}, "new": {tool: text}}}`` for every hosted list."""
    return {
        label: {
            "reviewed": _served(screens, paper, research, new=False),
            "new": _served(screens, paper, research, new=True),
        }
        for label, screens, paper, research in ARMS
    }


def test_the_ceilings_are_the_founders():
    """F4's 15,000 / 17,000, raised once for the spec 01 §3 shape (agent-surface-quality R item 4, ASQ-10): 24,000
    without paper, 26,000 with it. A different figure is a budget decision, recorded here and in the lane handoff."""
    assert (SCREENS_ON_CEILING, SCREENS_PAPER_ON_CEILING) == (24_000, 26_000)
    assert DESCRIPTION_MAX_CHARS == 1_200


def test_the_hosted_level1_tools_are_qd85s_two():
    from keel.tools.outcomes import _toolsets

    assert _toolsets.LISTED_LEVEL1_TOOLS == HOSTED_LEVEL1_TOOLS
    for name in HOSTED_LEVEL1_TOOLS:
        assert name in OUTCOMES and _toolsets.level1_declaration(name) is not None, name


def test_the_shortened_tools_are_exactly_the_ones_that_carry_new_copy():
    carries = {n for n, t in OUTCOMES.items() if t.listed_level1_description is not None}
    assert carries == SHORTENED | REWORDED, sorted(carries ^ (SHORTENED | REWORDED))
    edited = {n for n in carries if not isinstance(OUTCOMES[n].listed_level1_description, str)}
    assert edited == EDITED | REWORDED, sorted(edited ^ (EDITED | REWORDED))


def test_every_edit_applies_on_some_hosted_list(lists):
    """An edit whose text no host's reviewed copy carries would be dead copy that hides a moved sentence."""
    reviewed = [lists[label]["reviewed"] for label in ARM_IDS]
    for name in EDITED | REWORDED:
        for old, _new in OUTCOMES[name].listed_level1_description:
            hits = [served[name].count(old) for served in reviewed if name in served]
            assert hits and max(hits) == 1, (name, old[:60], hits)


def test_an_edit_that_occurs_twice_is_refused_and_a_malformed_one_at_import():
    from types import SimpleNamespace

    from keel.tools.outcomes._base import check_listed_level1_edits, listed_level1_text

    twice = SimpleNamespace(name="keel_x", listed_level1_description=(("old", "new"),))
    with pytest.raises(ValueError, match="occurs 2 times"):
        listed_level1_text(twice, "old and old")
    assert listed_level1_text(twice, "no edit here") == "no edit here"
    assert listed_level1_text(twice, "the old text") == "the new text"
    for bad in ((), (("", "x"),), (("x", "x"),), (("x",),), ["x", "y"]):
        with pytest.raises(ValueError, match="listed_level1_description"):
            check_listed_level1_edits("keel_x", bad)


@pytest.mark.parametrize("label,screens,paper,research", ARMS, ids=ARM_IDS)
@pytest.mark.parametrize("definitions", ["reviewed", "new"])
def test_every_hosted_list_fits_its_budget(lists, label, screens, paper, research, definitions):
    served = lists[label][definitions]
    ceiling = SCREENS_PAPER_ON_CEILING if paper else SCREENS_ON_CEILING
    total = sum(map(len, served.values()))
    print(
        f"AIM  hosted {definitions:8} {label:22} {len(served)} tools {total:>6} / {ceiling}: {ceiling - total} left"
    )
    # Not vacuous: the list is the one this arm serves, tool for tool.
    reviewed_count = 29 + 2 * paper + 4 * screens + 3 * research
    level1 = (
        HOSTED_LEVEL1_TOOLS if (definitions == "new" and (paper or not screens)) else frozenset()
    )
    assert len(served) == reviewed_count + len(level1), sorted(served)
    assert HOSTED_LEVEL1_TOOLS & set(served) == level1
    assert total <= ceiling, (label, definitions, total, ceiling)


@pytest.mark.parametrize("label,screens,paper,research", ARMS, ids=ARM_IDS)
def test_the_new_definitions_move_only_the_shortened_tools(lists, label, screens, paper, research):
    reviewed, new = lists[label]["reviewed"], lists[label]["new"]
    moved = {n for n in reviewed if new[n] != reviewed[n]}
    assert moved <= SHORTENED | REWORDED, sorted(moved - (SHORTENED | REWORDED))
    whole = (SHORTENED - EDITED) & set(reviewed)
    assert whole <= moved, sorted(whole - moved)
    assert len(whole) >= 14  # not vacuous: every list carries the whole-text shortenings
    assert set(new) - set(reviewed) == (
        HOSTED_LEVEL1_TOOLS if (paper or not screens) else frozenset()
    )


def test_the_new_copy_only_shortens_and_names_everything_it_named(lists):
    """Every new text keeps each length rule of the hosted list (200 to DESCRIPTION_MAX_CHARS characters, under 2,048
    bytes; compose held at its pin) and names every tool, field and value the reviewed text named (backticked), but
    the one dropped on purpose.

    Until agent-surface-quality (2026-12-21) a new text also had to be SHORTER than the reviewed one, because the room
    for level 1's tools came from shortening (QD-85). ASQ-10 raised the budget instead (the total arms above and
    ``test_listed_screens`` hold it), and spec 01 §3 gives every host one text by default, so a new text equal to or
    longer than its reviewed text is allowed. What stays is the length rule and the never-cut-a-name rule."""
    checked = 0
    for label, screens, _paper, _research in ARMS:
        reviewed, new = lists[label]["reviewed"], lists[label]["new"]
        for name in (SHORTENED | REWORDED) & set(reviewed):
            old, text = reviewed[name], new[name]
            if name == "keel_strategy_compose":
                assert len(text) <= _COMPOSE_PINNED[screens], (label, len(text))
            else:
                assert 200 <= len(text) <= DESCRIPTION_MAX_CHARS, (label, name, len(text))
            assert len(text.encode()) < 2_048, (label, name)
            lost = set(_CODE.findall(old)) - set(_CODE.findall(text))
            assert lost == DROPPED_ON_PURPOSE.get(name, set()), (label, name, sorted(lost))
            checked += 1
    assert checked >= len(SHORTENED | REWORDED)  # not vacuous


def test_the_new_copy_describes_rather_than_steers(lists):
    """The shortenings take instructions out and put none in: no steering or imperative wording, no money word
    the reviewed text did not already carry, and none of the directive phrases D7 removed."""
    found_in_reviewed = set()
    for label, *_ in ARMS:
        reviewed, new = lists[label]["reviewed"], lists[label]["new"]
        for name in (SHORTENED | REWORDED) & set(reviewed):
            text, old = new[name], reviewed[name]
            assert not STEERING_RE.search(text), (label, name, STEERING_RE.search(text))
            assert not IMPERATIVE_RE.search(text), (label, name, IMPERATIVE_RE.search(text))
            words = {m.lower() for m in FORBIDDEN_TEXT_RE.findall(text)}
            assert words <= {m.lower() for m in FORBIDDEN_TEXT_RE.findall(old)}, (
                label,
                name,
                words,
            )
            for phrase in DIRECTIVE_PHRASES:
                assert phrase not in text.lower(), (label, name, phrase)
                if phrase in old.lower():
                    found_in_reviewed.add(phrase)
    # Not vacuous: the reviewed copy carried the phrases this guards against.
    assert len(found_in_reviewed) >= 8, sorted(found_in_reviewed)


# ── L2-70 (A-12): the hosted input descriptions, pinned per list ─────────────────────────────────────────────────

#: F-15 (the Opus audit): the new definitions added 9,241 characters of input descriptions that no budget counted.
#: The figures after round L2 (measured by this file's own walk, 2026-12-15, the round L2 integrator); each list's
#: total may shrink, never grow: a new hosted input with a description, or a longer one, reds here (QD-85). Re-pin
#: only for a change the founder approved, with the new figure measured here. Raised 2026-12-21 (agent-surface-quality
#: R item 4, ASQ-10): each list's round L2 figure plus 20%, rounded up to 500, for spec 01 §3's parameter text
#: (accepted forms, where an id comes from, what each enum value means). Round L2's figures, in order: 13,952 /
#: 21,885, 21,026 / 29,415, 16,012 / 20,898, 23,086 / 28,428, 14,657 / 23,289, 21,731 / 30,819, 16,717 / 25,510,
#: 23,791 / 33,040.
INPUT_DESCRIPTION_PINS: dict[tuple[str, str], int] = {
    ("base", "reviewed"): 17_000,
    ("base", "new"): 26_500,
    ("research", "reviewed"): 25_500,
    ("research", "new"): 35_500,
    ("screens", "reviewed"): 19_500,
    ("screens", "new"): 25_500,
    ("screens+research", "reviewed"): 28_000,
    ("screens+research", "new"): 34_500,
    ("paper", "reviewed"): 18_000,
    ("paper", "new"): 28_000,
    ("paper+research", "reviewed"): 26_500,
    ("paper+research", "new"): 37_000,
    ("screens+paper", "reviewed"): 20_500,
    ("screens+paper", "new"): 31_000,
    ("screens+paper+research", "reviewed"): 29_000,
    ("screens+paper+research", "new"): 40_000,
}


def _description_chars(value) -> int:
    """Every ``description`` string's length under ``value`` (an input schema), at any depth."""
    if isinstance(value, dict):
        return sum(
            len(v) if k == "description" and isinstance(v, str) else _description_chars(v)
            for k, v in value.items()
        )
    if isinstance(value, list):
        return sum(_description_chars(v) for v in value)
    return 0


def _input_chars(screens: bool, paper: bool, research: bool, *, new: bool) -> int:
    env = {**(_SCREENS if screens else {}), **(_PAPER if paper else {})} or None
    if new:
        with level1_context(NEW):
            snapshot = listed_surface_snapshot(env, research=research)
    else:
        snapshot = listed_surface_snapshot(env, research=research)
    return sum(_description_chars(t.get("inputSchema") or {}) for t in snapshot["tools"])


def test_the_pins_cover_every_hosted_list_in_both_definitions():
    assert set(INPUT_DESCRIPTION_PINS) == {
        (label, d) for label, *_ in ARMS for d in ("reviewed", "new")
    }


@pytest.mark.parametrize("label,screens,paper,research", ARMS, ids=ARM_IDS)
@pytest.mark.parametrize("definitions", ["reviewed", "new"])
def test_every_hosted_lists_input_descriptions_stay_within_their_pin(
    label, screens, paper, research, definitions
):
    """SEED (2026-12-15, reversed by edit): " SEED" appended to keel_share_create's `target_type` description reds
    the 8 lists whose served schema carries that description; with it reversed all 16 pass."""
    total = _input_chars(screens, paper, research, new=definitions == "new")
    pin = INPUT_DESCRIPTION_PINS[(label, definitions)]
    print(f"AIM  hosted inputs {definitions:8} {label:22} {total:>6} / {pin}")
    assert total > 10_000  # not vacuous: the walk reads the served input schemas
    assert total <= pin, (label, definitions, total, pin)


# ── The new definitions with xyz live: production's list for a level 1 caller (R9T2, 2026-12-16) ──────────────────

#: xyz is live in production, so a caller's ``keel_strategy_compose`` carries the live last sentence (longer than
#: HEAD's), and ``KEEL_UNIVERSE_PICKS`` is on there (``values-prod.yaml``), which picks the longer live sentence.
#: ``test_xyz_compose_copy.py`` measures the REVIEWED lists live; nothing measured the NEW definitions live, and that
#: list (screens+paper+research, level 1's two tools in) is the fullest one served after tonight's sheet (QD-112).
#: Both switch values are measured.
#:
#: Measured 2026-12-16 (R9T2): picks on, screens+paper 16,984 (16 left) and screens+paper+research 16,976 (24 left).
#: Re-measured 2026-12-17 (Q-11050, keel_backtest_cancel and keel_shares_list in, the Q-11050 shortenings): picks on,
#: screens+paper 16,990 (10 left) and screens+paper+research 16,950 (50 left).
#:
#: SEED (2026-12-16, reversed by writing the file's bytes back, sha checked): 40 characters appended to
#: ``_LIVE_LAST_SENTENCE`` in ``strategy_compose.py`` reds the two picks-on screens+paper arms (16 green).
_VECTORS = Path(__file__).resolve().parents[4] / "libs" / "db" / "market_claims_vectors.json"


@pytest.fixture(params=["on", "off"], ids=["picks-on", "picks-off"])
def xyz_live(request, monkeypatch):
    if not _VECTORS.is_file():
        pytest.skip("monorepo lane: the claims vectors live in libs/db")
    from pipeline_engine import universe_picks_switch as sw

    doc = json.loads(_VECTORS.read_text(encoding="utf-8"))["sets"][0]["doc"]
    assert doc["supported_builder_dexes"]  # not vacuous: a dex is live in this document
    monkeypatch.setattr(sdk_claims, "load_doc", lambda: doc)
    monkeypatch.setenv(sw.ENV_VAR, request.param)
    sw.reset_universe_picks_switch()
    yield request.param
    sw.reset_universe_picks_switch()


@pytest.mark.parametrize("label,screens,paper,research", ARMS, ids=ARM_IDS)
def test_every_new_list_fits_its_budget_with_xyz_live(xyz_live, label, screens, paper, research):
    env = {**(_SCREENS if screens else {}), **(_PAPER if paper else {})} or None
    with level1_context(NEW):
        head = listed_surface_snapshot(env, research=research)
        with xyz_active_context(True):
            live = listed_surface_snapshot(env, research=research)
    ceiling = SCREENS_PAPER_ON_CEILING if paper else SCREENS_ON_CEILING
    by_name = {t["name"]: t.get("description", "") for t in head["tools"]}
    served = {t["name"]: t.get("description", "") for t in live["tools"]}
    total = sum(map(len, served.values()))
    print(
        f"AIM  hosted new+xyz picks-{xyz_live:3} {label:22} {len(served)} tools {total:>6} / {ceiling}: "
        f"{ceiling - total} left"
    )
    # Not vacuous: the same tools, and compose really carries the live sentence.
    assert list(served) == list(by_name)
    assert served["keel_strategy_compose"] != by_name["keel_strategy_compose"]
    assert total <= ceiling, (label, total, ceiling)
