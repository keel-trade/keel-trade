"""Agent-surface-quality, lane K1 (spec 01 §3): every K1 tool's hosted description says when the tool applies.

The usage review of 2026-12-21 found the hosted descriptions said what each tool is and never when it applies
(reports H §0 item 2, L §3): ``keel_record`` "says what a record is and never when one is worth writing", and it has
never been called on prod. Both directories ask for the "when" (decisions.md, "What the directories actually say").

Read on the production hosted list (screens, paper and Research, the new definitions): every K1 tool carries a "Use
this when" sentence after a plain opening, and each tool a sibling is confused with carries "Not for" naming it.
The opening rules stay ``test_qd112_titles_and_openings.py`` (the first 64 characters) and ``test_first_lines.py``
(the first sentence names the neighbour).

SEED (run 2026-12-21, reversed by reversing the exact edit): ``record.LISTED_DESCRIPTION`` back to its December text
reds all three arms naming ``keel_record``; every other tool stays green in the first two.
"""

from __future__ import annotations

import pytest
from keel.tools.outcomes import _bootstrap, _toolsets


_bootstrap()

NEW = _toolsets.Level1State(
    on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES, hosted_definitions="new"
)

#: Lane K1's tools: every hosted tool but the backtest, research, screen, paper and monitor ones (lanes K2 and K3).
OTHER_LANES = ("keel_backtest_", "keel_research_", "keel_screener_", "keel_paper_", "keel_live_")

#: The sibling each of these is most often confused with (report J §2(c), §2(f), §2(i)); its "Not for" names it.
NOT_FOR = {
    "keel_find": ("keel_components_search", "keel_help"),
    "keel_record": ("keel_strategy_compose", "keel_strategy_notes_add"),
    "keel_strategy_search": ("keel_library_list", "keel_find"),
    "keel_strategy_get": ("keel_strategy_compose",),
    "keel_account_status": ("keel_find",),
    "keel_help": ("keel_components_search",),
    "keel_strategy_fork": ("keel_library_fork",),
    "keel_strategy_notes_add": ("keel_record",),
    "keel_components_search": ("keel_help",),
    "keel_components_get": ("keel_components_search",),
    "keel_feedback": ("keel_connection_check",),
    "keel_share_create": ("keel_app_link",),
    "keel_shares_list": ("keel_share_create",),
}


@pytest.fixture(scope="module")
def hosted() -> dict[str, str]:
    """The production hosted list's descriptions, in the new definitions."""
    from tests._listed_head_fixtures import listed_surface_snapshot

    env = {"KEEL_LISTED_SCREENS_HOSTS": "all", "KEEL_LISTED_PAPER_HOSTS": "all"}
    with _toolsets.level1_context(NEW):
        tools = listed_surface_snapshot(env, research=True)["tools"]
    return {
        t["name"]: t.get("description", "") for t in tools if not t["name"].startswith(OTHER_LANES)
    }


def test_every_k1_description_says_when_the_tool_applies(hosted):
    # Not vacuous: the whole of lane K1, and agentic-finance's keel_indicator_screen.
    assert len(hosted) == 27, sorted(hosted)
    missing = sorted(n for n, text in hosted.items() if "Use this when" not in text)
    assert not missing, missing
    # The opening stays what the tool does: "Use this when" is never the first words (QD-112's row).
    early = sorted(n for n, text in hosted.items() if text.index("Use this when") < 40)
    assert not early, early


def test_a_confused_sibling_is_named_by_not_for(hosted):
    for name, siblings in NOT_FOR.items():
        text = hosted[name]
        assert "Not for" in text, name
        tail = text[text.index("Not for") :]
        lost = [s for s in siblings if f"`{s}`" not in tail]
        assert not lost, (name, lost)


def test_the_record_description_says_when_a_record_is_worth_writing(hosted):
    """Report H §0 item 2: the December copy said what a record is and never when one is worth writing."""
    text = hosted["keel_record"]
    for said in (
        "so a later conversation can pick it up",
        "has reached a conclusion",
        "before a test",
        "a rule for every later run",
        "`keel_find` returns records",
    ):
        assert said in text, said
