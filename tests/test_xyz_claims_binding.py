"""The SDK's surfaces follow the caller's claims text (hip3-markets S00 §2, §3.8; S06 §5.2, §5.3, S06-AC9).

The hosted server binds ``xyz_active`` per request from the caller's ``/v1/me`` (``_toolsets.xyz_active_context``,
``services/mcp-server`` ``auth.xyz_active_from_me``), as it binds Research. The caller reads the ``live`` text only
when xyz is active for its org AND the bundled claims document names the dexes its live text covers (the chat's read,
``db.market_claims.phase_for``); every other caller, and every unbound surface (the CLI, a local server, the hosted
server's own build), reads ``crypto_only``: HEAD's bytes.

What follows the text: the instructions' head (``instructions_for``), ``keel_help``'s sections and the ``markets``
topic (served only live), and the ``keel://knowledge`` reads (``served_section``). The live document here is S07a's
vector set (``libs/db/market_claims_vectors.json``), so this module is the monorepo lane's.

SEEDS (each reverted by reversing the edit, 2026-11-26): ``claims_phase`` answering ``live`` unbound reds 8 arms
(the two binding arms, the off help listing, the four off sections, the operating-core arm's off half); the
instructions arms stay green under it, because ``instructions_for`` takes the caller's flag explicitly.
``served_section`` dropping ``live_claims`` from the base document reds the operating-core arm alone;
``_bundled_index`` adding ``markets`` unconditionally reds the off listing arm alone. The live arms are the
controls of each off arm and stay green.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from keel.data import claims as sdk_claims
from keel.data.knowledge import load_section, served_section
from keel.errors import KeelError
from keel.tools.outcomes import OUTCOMES, _bootstrap
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._toolsets import (
    claims_phase,
    served_live_claims,
    xyz_active,
    xyz_active_context,
)

from pipeline_engine.reference.system import assemble


_bootstrap()

SDK_ROOT = Path(__file__).resolve().parents[1]
VECTORS = SDK_ROOT.parents[2] / "libs" / "db" / "market_claims_vectors.json"

pytestmark = pytest.mark.skipif(
    not VECTORS.is_file(), reason="monorepo lane: the claims vectors live in libs/db"
)

#: The bundled knowledge sections the live text edits (``assemble.LIVE_EDITS`` keys the wheel ships).
LIVE_SECTIONS = ("universe_selection", "backtest_costs", "trading_domain", "strategy_paths")


def _live_doc() -> dict:
    """A claims document generated with a supported dex: its ``live`` texts name the classes."""
    doc = json.loads(VECTORS.read_text(encoding="utf-8"))["sets"][0]["doc"]
    assert doc["supported_builder_dexes"], "the vector set names no dex"
    return doc


@pytest.fixture
def live_doc(monkeypatch):
    doc = _live_doc()
    monkeypatch.setattr(sdk_claims, "load_doc", lambda: doc)
    assemble._live_sections.cache_clear()
    yield doc
    assemble._live_sections.cache_clear()


def _help(topic: str | None = None) -> dict:
    args = {} if topic is None else {"topic": topic}
    return OUTCOMES["keel_help"].handler(args, ToolContext()).extra


# ── The binding ──────────────────────────────────────────────────────────


def test_unbound_is_crypto_only_even_with_a_live_document(live_doc) -> None:
    assert xyz_active() is False
    assert claims_phase() == "crypto_only"
    assert served_live_claims() is None


def test_bound_active_reads_live_only_from_a_document_that_names_a_dex(live_doc, monkeypatch) -> None:
    with xyz_active_context(True):
        assert xyz_active() is True
        assert claims_phase() == "live"
        live = served_live_claims()
        assert live is not None and live["identity"] == live_doc["claims"]["identity"]["live"]
    with xyz_active_context(False):
        assert claims_phase() == "crypto_only" and served_live_claims() is None
    # The bundled document of this tree names no dex: an active org reads crypto_only from it (chat's read).
    bundled = json.loads((SDK_ROOT / "keel" / "data" / "market_claims.json").read_text())
    monkeypatch.setattr(sdk_claims, "load_doc", lambda: bundled)
    with xyz_active_context(True):
        expected = "live" if bundled["supported_builder_dexes"] else "crypto_only"
        assert claims_phase() == expected
    assert xyz_active() is False  # restored after each binding


def test_the_binding_refuses_a_non_bool() -> None:
    with pytest.raises(TypeError):
        with xyz_active_context("true"):  # type: ignore[arg-type]
            pass
    with pytest.raises(TypeError):
        sdk_claims.phase_for("yes")  # type: ignore[arg-type]


# ── The instructions (S06 §5.3) ──────────────────────────────────────────


@pytest.mark.parametrize("profile", ["listed", "full-hosted", "full-local"])
def test_off_instructions_are_heads_bytes(live_doc, monkeypatch, profile) -> None:
    from keel.mcp.server import instructions_for

    monkeypatch.setenv("KEEL_SERVER_PROFILE", "listed" if profile == "listed" else "full")
    if profile == "full-hosted":
        monkeypatch.setenv("KEEL_EXECUTION_MODE", "hosted")
    else:
        monkeypatch.delenv("KEEL_EXECUTION_MODE", raising=False)
    for research in (False, True):
        head_string = instructions_for(research_served=research)
        assert instructions_for(research_served=research, xyz_active=False) == head_string
        assert assemble.head() in head_string
        assert head_string.startswith(assemble.head())


@pytest.mark.parametrize("profile", ["listed", "full-hosted"])
def test_live_instructions_open_with_the_identity_claim(live_doc, monkeypatch, profile) -> None:
    from keel.mcp.server import instructions_for

    monkeypatch.setenv("KEEL_SERVER_PROFILE", "listed" if profile == "listed" else "full")
    monkeypatch.setenv("KEEL_EXECUTION_MODE", "hosted")
    identity = sdk_claims.claim("identity", phase="live")
    head_sentence = assemble.LIVE_SECTION_EDITS["head"][0][0]
    for research in (False, True):
        off = instructions_for(research_served=research)
        live = instructions_for(research_served=research, xyz_active=True)
        assert live.startswith(identity + " ")
        assert not off.startswith(identity)
        # Only the head's first sentence changed.
        assert off.startswith(head_sentence)
        assert live[len(identity) :] == off[len(head_sentence) :]


# ── keel_help and the knowledge reads (S06 §5.2, §5.5.3; S06-AC9) ────────


def test_off_help_lists_no_markets_topic_and_misses_it_as_head(live_doc) -> None:
    listing = _help()
    assert assemble.MARKETS_TOPIC not in listing["topics"]
    assert assemble.MARKETS_TOPIC not in {row["topic"] for row in listing["topic_index"]}
    with pytest.raises(KeelError) as err:
        _help("markets")
    assert err.value.error_code == "not_found"
    with pytest.raises(Exception):
        served_section("markets")


def test_live_help_serves_the_markets_topic(live_doc) -> None:
    with xyz_active_context(True):
        live = served_live_claims()
        listing = _help()
        assert assemble.MARKETS_TOPIC in listing["topics"]
        rows = {row["topic"]: row["summary"] for row in listing["topic_index"]}
        assert rows[assemble.MARKETS_TOPIC] == "Markets beyond crypto"
        extra = _help("markets")
        body = assemble.markets_text(live)
        assert extra["topic"] == "markets" and extra["body"] == body
        assert served_section("markets") == body  # keel://knowledge/markets: the one owner
        assert live["what_works"] in body and "{" not in body.replace("`{", "")
    # Not vacuous: the topic carries the S02 run-note codes the knowledge teaches.
    assert "SYMBOL_HISTORY_STARTS" in body and "BUILDER_DEX_EXPOSURE_SCALED" in body


@pytest.mark.parametrize("section", LIVE_SECTIONS)
def test_off_sections_are_their_files_byte_for_byte(live_doc, section) -> None:
    raw = load_section(section)
    assert served_section(section) == raw
    assert _help(section)["body"] == raw


@pytest.mark.parametrize("section", LIVE_SECTIONS)
def test_live_sections_carry_the_live_edits(live_doc, section) -> None:
    raw = load_section(section)
    with xyz_active_context(True):
        live = served_live_claims()
        expected = assemble.phase_text(f"system/{section}.md", raw, live)
        assert served_section(section) == expected
        assert _help(section)["body"] == expected
    assert expected != raw  # not vacuous: every listed section has a live edit


def test_live_universe_selection_teaches_asset_classes_and_keeping_them(live_doc) -> None:
    """S06-AC20's text clause, the knowledge half: keep `asset_classes` in a source you edit."""
    with xyz_active_context(True):
        body = served_section("universe_selection")
        what_works = served_live_claims()["what_works"]
    assert "`asset_classes`" in body and what_works in body
    assert "keep `asset_classes` in it when you edit a universe that has them" in body
    assert "keep `asset_classes` in it" not in load_section("universe_selection")


def test_operating_core_serves_the_live_identity_section(live_doc) -> None:
    off = served_section("operating_core")
    assert "quantitative crypto research platform" in off
    with xyz_active_context(True):
        live = served_section("operating_core")
        assert _help("operating_core")["body"] == live
    assert "quantitative research platform for Hyperliquid perps" in live
    assert "quantitative crypto research platform" not in live
    with xyz_active_context(False):
        assert served_section("operating_core") == off


def test_g4_the_live_served_bodies_carry_no_commerce_or_live_money(live_doc) -> None:
    """S06-AC9: the G4 served-bodies scan passes with the markets topic, over the listed surface a caller with
    xyz active reads (help docs and keel:// reads)."""
    from tests import _surface_fixtures as sf

    with xyz_active_context(True):
        # Past the process cache: a cached build would hand this caller's surface to every later scan.
        surface = sf.listed_surface.__wrapped__()
        markets_resource = served_section("markets")
    assert "markets" in surface.help_docs  # not vacuous: the live topic is in the scanned set
    bodies = {f"keel_help:{t}": b for t, b in surface.help_docs.items()}
    bodies.update(surface.resources)
    bodies["keel://knowledge/markets"] = markets_resource
    violations = []
    for owner, body in sorted(bodies.items()):
        topic = sf.normalize_topic(owner.rsplit("/", 1)[-1].rsplit(":", 1)[-1])
        for fam, match, sentence in sf.family_sentence_hits(body, scope="body"):
            if not sf.is_exempt("G4", topic, sentence):
                violations.append(f"{owner}: {fam} {match!r} — {sentence[:120]}")
    assert not violations, "\n".join(sorted(set(violations)))
    assert len(bodies) >= 35, len(bodies)
