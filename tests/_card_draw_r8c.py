"""Round 8 lane R8C: draw cards in real Chromium at a given width, theme and host dialect, and read what they draw.

The shared half of ``test_card_level1_r8c.py`` (the level 1 card changes, items 3 to 7) and
``test_card_phone_sizes_r8c.py`` (every card at every phone width, item 1): build every card's HTML as each server
profile serves it, run ``fixtures/cards/c_card_phone_check.mjs`` over a set of cases, and stamp a result as the SDK
serves it to a caller with level 1 on.
"""

from __future__ import annotations

import copy
import json
import os
import pathlib
import shutil
import subprocess

import pytest


HERE = pathlib.Path(__file__).resolve().parent
CHECK = HERE / "fixtures" / "cards" / "c_card_phone_check.mjs"
PLAYWRIGHT = HERE.parents[3] / "services" / "keel-app" / "node_modules" / "playwright"
PROFILES = ("full", "listed")


def with_level1(result: dict) -> dict:
    """The result as the SDK serves it with level 1 on: ``_meta["keel/card"]["level1"]`` (R8C item 7)."""
    out = copy.deepcopy(result)
    meta = out.get("_meta") or {}
    out["_meta"] = meta
    meta.setdefault("keel/card", {})["level1"] = True
    return out


def without_level1(result: dict) -> dict:
    """The result as the SDK serves it with level 1 off: no ``_meta["keel/card"]["level1"]``. The study card fixtures
    are captured with level 1 bound on (Q-9964), so an off arm built from one takes the flag out."""
    out = copy.deepcopy(result)
    card = (out.get("_meta") or {}).get("keel/card")
    if isinstance(card, dict):
        card.pop("level1", None)
    return out


def build_cards(root: pathlib.Path) -> dict[str, pathlib.Path]:
    """Every card's HTML as each profile serves it (``<kind>-<profile>``), plus the live card with its paper fragment
    (``live-paper-<profile>``, the hosted server with its paper switch on)."""
    from keel.widgets import CARD_KINDS, build_card_html

    cards: dict[str, pathlib.Path] = {}
    saved = os.environ.get("KEEL_SERVER_PROFILE")
    try:
        for profile in PROFILES:
            if profile == "listed":
                os.environ["KEEL_SERVER_PROFILE"] = "listed"
            else:
                os.environ.pop("KEEL_SERVER_PROFILE", None)
            for kind in CARD_KINDS:
                path = root / f"{kind}-{profile}.html"
                path.write_text(build_card_html(kind), encoding="utf-8")
                cards[f"{kind}-{profile}"] = path
            path = root / f"live-paper-{profile}.html"
            path.write_text(build_card_html("live", paper_stamp=True), encoding="utf-8")
            cards[f"live-paper-{profile}"] = path
    finally:
        if saved is None:
            os.environ.pop("KEEL_SERVER_PROFILE", None)
        else:
            os.environ["KEEL_SERVER_PROFILE"] = saved
    return cards


def require_browser() -> None:
    if shutil.which("node") is None:
        pytest.skip("node is not installed; the cards are card script")
    if not PLAYWRIGHT.exists():
        pytest.skip(f"Playwright is not installed at {PLAYWRIGHT}")


def run_check(cases: dict, workdir: pathlib.Path) -> dict:
    """``{case id: probe}`` for ``cases`` (see ``c_card_phone_check.mjs`` for both shapes)."""
    cases_file = workdir / "phone-cases.json"
    cases_file.write_text(json.dumps(cases), encoding="utf-8")
    proc = subprocess.run(
        ["node", str(CHECK), "--cases", str(cases_file)],
        capture_output=True,
        text=True,
        timeout=1800,
        cwd=HERE.parents[4],
    )
    if not proc.stdout.strip():
        raise RuntimeError(f"the phone check produced no measurements.\n{proc.stderr[-2000:]}")
    return json.loads(proc.stdout)
