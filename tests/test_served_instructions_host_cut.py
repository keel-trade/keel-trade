"""SG4: the instructions prod serves fit the host cut in both claims texts (hip3-markets S06 §5.3, §5.14).

The cut is Claude Code's 4,096 characters (UTF-16 code units, ``assemble.host_chars``), measured 2026-12-15 in
round L2 (L2-59); the 2,048 bytes this module first cited were never that cut.

``test_served_instructions_fit_the_host_cut`` reads the mcp-server chart's prod values
(``infrastructure/helm/mcp-server/values-prod.yaml``): ``KEEL_SERVER_PROFILE`` from ``serverProfile`` (rendered by
``templates/deployment.yaml``), ``KEEL_TOOLSETS`` from ``toolsets``, ``KEEL_EXECUTION_MODE=hosted`` and every
``env:`` entry. It binds each ``LISTED_HOSTS`` key in turn and measures ``instructions_for(research_served=True)``,
the largest string a listed caller is served, for a caller in each claims text: ``crypto_only`` (HEAD's head) and
``live`` with each phase's ``identity`` from S07a's texts in the head. Every one is at most ``INSTRUCTIONS_MAX_CHARS``.
The chart and the claims vectors are monorepo files, so this module is the monorepo lane's (like
``test_surface_routing.py``).

SEED (S06 §5.14 SG4, the arm below; reverted by the monkeypatch): the live head restores today's sentence plus "Use
it to backtest and track them." sixty times over (2,100 characters) and the measurement exceeds the cut. Control: the
real live head fits.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path

import pytest
import yaml
from keel.data import claims as sdk_claims
from keel.tools.outcomes import _bootstrap
from keel.tools.outcomes._toolsets import LISTED_HOSTS, listed_host_context

from pipeline_engine.reference.system import assemble


MONO_ROOT = Path(__file__).resolve().parents[4]
CHART = MONO_ROOT / "infrastructure" / "helm" / "mcp-server" / "values-prod.yaml"
VECTORS = MONO_ROOT / "libs" / "db" / "market_claims_vectors.json"

pytestmark = pytest.mark.skipif(
    not (CHART.is_file() and VECTORS.is_file()),
    reason="monorepo lane: the mcp-server chart and the claims vectors live outside the wheel",
)

_LISTED_FLAGS = ("KEEL_LISTED_PAPER_HOSTS", "KEEL_LISTED_SCREENS_HOSTS")


def _chart_env() -> dict[str, str]:
    values = yaml.safe_load(CHART.read_text())
    env = {
        "KEEL_SERVER_PROFILE": str(values.get("serverProfile") or "full"),
        "KEEL_TOOLSETS": str(values["toolsets"]),
        "KEEL_EXECUTION_MODE": "hosted",
    }
    if values.get("listedClient"):
        env["KEEL_LISTED_CLIENT"] = str(values["listedClient"])
    for entry in values.get("env") or []:
        if "value" in entry:
            env[str(entry["name"])] = str(entry["value"])
    return env


@contextmanager
def _prod_env(env: Mapping[str, str]) -> Iterator[None]:
    saved = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    try:
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _live_docs() -> list[dict]:
    """A live document per identity text: the classes sentence (S07a's live text) and the crypto one (a document
    whose live identity is the crypto_only sentence), so every phase's identity is measured in the head."""
    doc = json.loads(VECTORS.read_text())["sets"][0]["doc"]
    crypto = json.loads(json.dumps(doc))
    crypto["claims"]["identity"]["live"] = doc["claims"]["identity"]["crypto_only"]
    return [doc, crypto]


@contextmanager
def _claims_doc(doc: dict) -> Iterator[None]:
    saved = sdk_claims.load_doc
    sdk_claims.load_doc = lambda: doc
    assemble._live_sections.cache_clear()
    try:
        yield
    finally:
        sdk_claims.load_doc = saved
        assemble._live_sections.cache_clear()


def _largest_served() -> tuple[int, dict]:
    """The largest served instructions in characters (``assemble.host_chars``) over every host and claims text,
    with what was measured."""
    from keel.mcp.server import instructions_for

    env = _chart_env()
    seen: dict = {"hosts": [], "texts": 0, "research_line": True}
    largest = 0
    line = assemble.section("research").terse
    with _prod_env(env):
        _bootstrap()
        for host in LISTED_HOSTS:
            seen["hosts"].append(host)
            with listed_host_context(host):
                strings = [instructions_for(research_served=True)]
                for doc in _live_docs():
                    with _claims_doc(doc):
                        strings.append(instructions_for(research_served=True, xyz_active=True))
            for text in strings:
                seen["texts"] += 1
                seen["research_line"] = seen["research_line"] and line in text
                largest = max(largest, assemble.host_chars(text))
            # Not vacuous: the live head really differs from the crypto_only one on this host.
            assert strings[1] != strings[0]
    return largest, seen


def test_the_chart_read_finds_the_listed_profile_and_both_flags() -> None:
    env = _chart_env()
    assert env["KEEL_SERVER_PROFILE"] == "listed"
    for flag in _LISTED_FLAGS:
        assert env.get(flag), flag


def test_served_instructions_fit_the_host_cut() -> None:
    largest, seen = _largest_served()
    print(f"SG4 largest served instructions: {largest} characters")
    assert largest <= assemble.INSTRUCTIONS_MAX_CHARS, largest
    # Non-vacuity: every host was bound, every string carries the Research line, three texts per host.
    assert seen["hosts"] == list(LISTED_HOSTS) and len(LISTED_HOSTS) >= 2
    assert seen["texts"] == 3 * len(LISTED_HOSTS)
    assert seen["research_line"] is True


def test_seed_a_longer_live_head_breaks_the_cut(monkeypatch) -> None:
    first = assemble.LIVE_SECTION_EDITS["head"][0][0]
    pad = " Use it to backtest and track them."
    # Sized from the cut, not a fixed count: Q-10187 (6ef7c7535b) took 85 characters out of the head, and 60 pads
    # then left the seeded string at 4,077, under the cut, so the seed proved nothing.
    seeded = first + pad * (assemble.INSTRUCTIONS_MAX_CHARS // len(pad) + 1)
    with monkeypatch.context() as m:
        m.setitem(assemble.LIVE_SECTION_EDITS, "head", ((first, seeded),))
        assemble._live_sections.cache_clear()
        largest, _ = _largest_served()
    assemble._live_sections.cache_clear()
    print(f"SG4 seeded: {largest} characters")
    assert largest > assemble.INSTRUCTIONS_MAX_CHARS, largest
    control, _ = _largest_served()
    assert control <= assemble.INSTRUCTIONS_MAX_CHARS  # control
