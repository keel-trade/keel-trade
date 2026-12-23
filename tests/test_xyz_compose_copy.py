"""keel_strategy_compose's description and ``source`` text follow the caller's claims text (hip3-markets S06 §5.5.1,
S06-AC20's text clause; S00 §3.8).

In the ``live`` text (xyz active for the caller's org, bound per request; the bundled document naming a dex) the
description's last sentence is "Dropped: `universe.note`. `asset_classes` (top_volume): crypto (default), stocks, indices, commodities, fx;
`picks`: a count per class." (3 characters shorter than HEAD's), and the ``source`` text gains
S07a's ``what_works_listed`` plus the prefix and keep-the-classes sentences. Every other caller, and every unbound
surface (the CLI, a local server, the hosted build, the listed fixture), publishes HEAD's copy byte for byte. The
example stays crypto (HM-3). Every listed total stays inside its ceiling: each live total is HEAD's minus 3.

The ``refresh_hint`` (A1) needs no binding of its own: it rides keel-api's ``UNIVERSE_CLASS_EXCLUDED``, which the
validator emits only for an org with an active builder dex (``validator.active_builder_dexes``), the live text's
own condition; the arm below holds that a validation without the code carries no hint.

SEEDS (each reverted by reversing the edit, 2026-11-26): ``_caller_live_claims`` ignoring the binding
(``served_live_claims()`` → ``served_live_claims(True)``) reds 7 arms: the off arm, the frozen listed head, the four
totals (live no longer differs from the unbound build) and the live arm (its unbound baseline is live); dropping the
``what_works_listed`` placeholder from ``_LIVE_SOURCE_TAIL`` reds the live source arm and the rendering arm (2 red,
10 green).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from keel.data import claims as sdk_claims
from keel.tools.outcomes import OUTCOMES, _bootstrap
from keel.tools.outcomes._mcp_adapter import (
    LIVE_COPY_TOOLS,
    effective_description,
    effective_input_schema,
    input_schema_for,
    listed_description_for,
)
from keel.tools.outcomes._toolsets import served_live_claims, xyz_active_context
from keel.tools.outcomes.strategy_compose import (
    _DESCRIPTION_BASE,
    _HEAD_LAST_SENTENCE,
    _LIVE_LAST_SENTENCE,
    _add_refresh_hint,
    live_description,
    live_input_schema,
)

from tests._listed_head_fixtures import listed_surface_snapshot
from tests.test_listed_screens import (
    LISTED_BASE_CEILING,
    SCREENS_ON_CEILING,
    SCREENS_PAPER_ON_CEILING,
)
from tests.test_policy_scan import FORBIDDEN_PARAM_DESC_RE, FORBIDDEN_TEXT_RE


_bootstrap()


@pytest.fixture(autouse=True)
def _universe_picks_on(monkeypatch):
    """KEEL_UNIVERSE_PICKS on: this module pins the picks words (the ON arm); the OFF
    arm, main's words, is ``libs/pipeline_engine/universe_picks_switch_off_test.py``."""
    from pipeline_engine import universe_picks_switch as _sw

    monkeypatch.setenv(_sw.ENV_VAR, "on")
    _sw.reset_universe_picks_switch()
    yield
    _sw.reset_universe_picks_switch()


SDK_ROOT = Path(__file__).resolve().parents[1]
VECTORS = SDK_ROOT.parents[2] / "libs" / "db" / "market_claims_vectors.json"

#: How many characters the live sentence adds over HEAD's. It was three FEWER until the head sentence dropped its
#: "HIP-3 ... coming soon" promise (audit P2, QD-112): the head is 68 shorter, the live sentence is unchanged, so every
#: live total is what it was and the head totals gained the room. The screens+research listed surface sits at its
#: 15,000 ceiling, so the picks clause (universe-picks §4.5) is still paid for by a shorter dropped clause.
LIVE_DELTA = 65

pytestmark = pytest.mark.skipif(
    not VECTORS.is_file(), reason="monorepo lane: the claims vectors live in libs/db"
)

COMPOSE = OUTCOMES["keel_strategy_compose"]
_SCREENS = {"KEEL_LISTED_SCREENS_HOSTS": "all"}
_PAPER = {"KEEL_LISTED_PAPER_HOSTS": "all"}
KEEP_CLASSES = "keep `asset_classes` in the source when you edit a universe that has them"


@pytest.fixture
def live_doc(monkeypatch):
    doc = json.loads(VECTORS.read_text(encoding="utf-8"))["sets"][0]["doc"]
    assert doc["supported_builder_dexes"]
    monkeypatch.setattr(sdk_claims, "load_doc", lambda: doc)
    return doc


def _profiles(monkeypatch):
    """(name, setter) for the listed flags off, listed screens, and the full profile."""

    def listed(screens: bool):
        monkeypatch.setenv("KEEL_SERVER_PROFILE", "listed")
        monkeypatch.setenv("KEEL_EXECUTION_MODE", "hosted")
        if screens:
            monkeypatch.setenv("KEEL_LISTED_SCREENS_HOSTS", "all")
        else:
            monkeypatch.delenv("KEEL_LISTED_SCREENS_HOSTS", raising=False)

    def full():
        monkeypatch.setenv("KEEL_SERVER_PROFILE", "full")
        monkeypatch.delenv("KEEL_LISTED_SCREENS_HOSTS", raising=False)

    return [
        ("listed", lambda: listed(False)),
        ("listed-screens", lambda: listed(True)),
        ("full", full),
    ]


def test_head_ends_with_the_replaced_sentence_once() -> None:
    assert _DESCRIPTION_BASE.endswith(_HEAD_LAST_SENTENCE)
    # universe-picks design §4.5: the live sentence gained the picks clause and lost words
    # elsewhere, so it stays inside the listed ceilings below.
    assert len(_LIVE_LAST_SENTENCE) - len(_HEAD_LAST_SENTENCE) == LIVE_DELTA
    assert len(_LIVE_LAST_SENTENCE) == 135
    assert "`picks`: a count per class" in _LIVE_LAST_SENTENCE
    assert LIVE_COPY_TOOLS == frozenset({"keel_strategy_compose"})


def test_off_every_profile_publishes_heads_copy(live_doc, monkeypatch) -> None:
    for name, apply in _profiles(monkeypatch):
        apply()
        for bound in (None, False):
            if bound is None:
                text, schema = effective_description(COMPOSE), effective_input_schema(COMPOSE)
            else:
                with xyz_active_context(bound):
                    text, schema = effective_description(COMPOSE), effective_input_schema(COMPOSE)
            assert text.endswith(_HEAD_LAST_SENTENCE) or _HEAD_LAST_SENTENCE + "\n\n" in text, name
            assert _LIVE_LAST_SENTENCE not in text, name
            assert KEEP_CLASSES not in schema["properties"]["source"]["description"], name
        # The hosted per-caller selection with xyz off is the plain one, byte for byte.
        assert listed_description_for(COMPOSE, research_served=False) == effective_description(
            COMPOSE
        )
        assert input_schema_for(COMPOSE, research_served=False) == input_schema_for(
            COMPOSE, research_served=False, xyz_active=False
        )


def test_live_every_profile_publishes_the_live_copy(live_doc, monkeypatch) -> None:
    what_works_listed = live_doc["claims"]["what_works_listed"]["live"]
    for name, apply in _profiles(monkeypatch):
        apply()
        head_text = effective_description(COMPOSE)
        head_source = effective_input_schema(COMPOSE)["properties"]["source"]["description"]
        with xyz_active_context(True):
            text = effective_description(COMPOSE)
            schema = effective_input_schema(COMPOSE)
        assert text == head_text.replace(_HEAD_LAST_SENTENCE, _LIVE_LAST_SENTENCE), name
        assert len(text) - len(head_text) == LIVE_DELTA
        assert "coming soon" not in text and "HIP-3" not in text
        assert (
            "Universe(mode='top_volume', top_n=30, market='perp')" in text
        )  # the example stays crypto
        source = schema["properties"]["source"]["description"]
        assert source.startswith(head_source + " " + what_works_listed + " "), name
        assert source.endswith(KEEP_CLASSES + "."), name
        assert "{" not in source
        # Copy law: listed description and parameter text.
        assert not FORBIDDEN_TEXT_RE.search(_LIVE_LAST_SENTENCE)
        tail = source[len(head_source) :]
        assert not FORBIDDEN_PARAM_DESC_RE.search(tail), FORBIDDEN_PARAM_DESC_RE.search(tail)
        # Only the `source` text moved: every other property is HEAD's.
        head_props = effective_input_schema(COMPOSE)["properties"]
        assert {k: v for k, v in schema["properties"].items() if k != "source"} == {
            k: v for k, v in head_props.items() if k != "source"
        }
        # The hosted per-caller selection answers the same.
        assert listed_description_for(COMPOSE, research_served=False, xyz_active=True) == text


def test_live_copy_never_reaches_another_tool(live_doc) -> None:
    with xyz_active_context(True):
        assert served_live_claims() is not None
        for name in ("keel_backtest_run", "keel_help", "keel_components_search"):
            assert effective_description(OUTCOMES[name]) == OUTCOMES[name].description


def test_the_live_functions_refuse_a_moved_sentence_and_a_missing_source() -> None:
    with pytest.raises(ValueError, match="occurs 0 times"):
        live_description("no sentence here", {})
    with pytest.raises(ValueError, match="no `source` text"):
        live_input_schema({"properties": {}}, {"what_works_listed": "x"})
    schema = {"properties": {"source": {"type": "string", "description": "S."}}}
    out = live_input_schema(schema, {"what_works_listed": "W."})
    assert schema["properties"]["source"]["description"] == "S."  # never mutated
    assert out["properties"]["source"]["description"].startswith("S. W. Name a single market")


#: The listed ceilings (agent-surface-quality R item 4 raised them from 13,000 / 15,000 / 17,000; one home each).
_BASE_CEILING = LISTED_BASE_CEILING


@pytest.mark.parametrize(
    "env, ceiling",
    [
        ({}, _BASE_CEILING),
        (_SCREENS, SCREENS_ON_CEILING),
        (_PAPER, SCREENS_PAPER_ON_CEILING),
        ({**_SCREENS, **_PAPER}, SCREENS_PAPER_ON_CEILING),
    ],
    ids=["off", "screens", "paper", "screens+paper"],
)
def test_every_listed_total_stays_inside_its_ceiling_live(live_doc, env, ceiling) -> None:
    for research in (False, True):
        head = listed_surface_snapshot(env or None, research=research)
        with xyz_active_context(True):
            live = listed_surface_snapshot(env or None, research=research)
        head_total = sum(len(t.get("description", "")) for t in head["tools"])
        live_total = sum(len(t.get("description", "")) for t in live["tools"])
        assert live_total == head_total + LIVE_DELTA, (env, research)
        assert live_total <= max(ceiling, SCREENS_ON_CEILING if research else ceiling)
        assert [t["name"] for t in live["tools"]] == [t["name"] for t in head["tools"]]


def test_the_listed_build_with_nothing_bound_is_the_frozen_head(live_doc) -> None:
    """The listed fixture's world: no binding, so a live document changes nothing."""
    snapshot = listed_surface_snapshot(None)
    compose = next(t for t in snapshot["tools"] if t["name"] == "keel_strategy_compose")
    assert compose["description"].endswith(_HEAD_LAST_SENTENCE)
    assert KEEP_CLASSES not in json.dumps(compose["inputSchema"])


@pytest.mark.parametrize(
    "code, hinted", [("UNIVERSE_CLASS_EXCLUDED", True), ("UNRESOLVED_UNIVERSE", False)]
)
def test_the_refresh_hint_rides_the_servers_class_warning_only(code, hinted) -> None:
    universe: dict = {"mode": "top_volume"}
    _add_refresh_hint(universe, {"warnings": [{"code": code}], "errors": []})
    assert ("refresh_hint" in universe) is hinted
    empty: dict = {"mode": "top_volume"}
    _add_refresh_hint(empty, {})
    assert empty == {"mode": "top_volume"}  # a validation without the code: HEAD's block
