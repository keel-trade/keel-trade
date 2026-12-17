"""The study card's face names its x axis (Q-10725; host walk 2026-12-17, D10).

On claude.ai the costs view read as "Sharpe as costs rise" with ticks "0 1 2 3 4 6" and the delay view as "Sharpe
when trading late" with "0 1 2 3": nothing said what the numbers count. keel-api serves each axis's name
(``card_data.*.x.label``: "Cost multiple", "Days late"), but the face (Q-7895) hid ``.st-axis-row``. The face now
draws it under the ticks.

The fixtures are the real ``study-chk_v3`` envelope (``research.card_fixtures``) with its key chart replaced by the
envelope's own served gallery chart for that view, which is what a read of that one view serves as its key: nothing
invented. Drawn by ``c_study_card_check.mjs`` in real Chromium, both host dialects, 360 and 760 px.

Seed (2026-12-17, reversed by reversing the edit): ``.sf-chart .st-axis-row`` hidden again in ``card-study.css`` ->
both arms red (the name is not in the face's text) while each arm's title assertion (its derived key drew) holds.
Control: the envelope's own served key draws on the same harness run, green through the seed.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest


HERE = Path(__file__).resolve().parent
CARDS = HERE / "fixtures" / "cards"
FIXTURES = CARDS / "study"
HARNESS = CARDS / "c_study_card_check.mjs"
PLAYWRIGHT = HERE.parents[3] / "services" / "keel-app" / "node_modules" / "playwright"

#: The derived fixture -> (the served gallery chart it takes as its key, the axis name the face must draw).
KEYED = {
    "chk_v3-key-costs": ("Sharpe as costs rise", "Cost multiple"),
    "chk_v3-key-late": ("Sharpe when trading late", "Days late"),
}
def _browser() -> None:
    if not shutil.which("node") or not PLAYWRIGHT.exists():
        if os.environ.get("CI"):
            pytest.fail("node or keel-app's playwright is missing under CI (test_card_browser.py)")
        pytest.skip("no node or keel-app playwright here")


def _keyed(title: str) -> dict:
    fx = json.loads((FIXTURES / "study-chk_v3.json").read_text(encoding="utf-8"))
    out = copy.deepcopy(fx)
    seen = 0
    for holder in ((out.get("_meta") or {}).get("keel/card") or {}, out.get("structuredContent") or {}):
        data = holder.get("card_data")
        if not isinstance(data, dict):
            continue
        chart = next(c["chart"] for c in data["charts"] if c.get("title") == title)
        data["key"] = copy.deepcopy(chart)
        seen += 1
    assert seen, "study-chk_v3 serves no card_data"
    return out


@pytest.fixture(scope="module")
def drawn(tmp_path_factory) -> dict:
    _browser()
    from keel.widgets import build_card_html

    tmp = tmp_path_factory.mktemp("walk1217-study")
    html = build_card_html("study")
    card = tmp / "study.html"
    card.write_text(html, encoding="utf-8")
    fixtures = tmp / "fixtures"
    fixtures.mkdir()
    for name, (title, _axis) in KEYED.items():
        (fixtures / f"{name}.json").write_text(json.dumps(_keyed(title)), encoding="utf-8")
    (fixtures / "study-chk_v3.json").write_bytes((FIXTURES / "study-chk_v3.json").read_bytes())
    cmd = ["node", str(HARNESS), "--card", str(card), "--fixtures", str(fixtures)]
    cmd += ["--widths", "360,760", "--themes", "dark", "--full", "0"]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    assert proc.returncode == 0, proc.stderr[-3000:]
    return json.loads(proc.stdout)


def _faces(drawn: dict, name: str) -> list[dict]:
    return [r for r in drawn["renders"] if r["name"] == name and r["layout"] == "face-study"]


@pytest.mark.parametrize("name", sorted(KEYED))
def test_q10725_the_face_names_its_x_axis(drawn: dict, name: str) -> None:
    title, axis = KEYED[name]
    faces = _faces(drawn, name)
    assert len(faces) == 4, [(r["name"], r["layout"]) for r in drawn["renders"]]  # 2 dialects x 2 widths
    for r in faces:
        key = (r["dialect"], r["width"])
        assert not r["errors"] and not r["renderError"], (key, r["errors"], r["renderError"])
        assert title in r["text"], (key, r["text"][:400])  # non-vacuity: the derived key is the chart drawn
        assert axis in r["text"], (key, r["text"][:600])


def test_control_the_served_key_still_draws(drawn: dict) -> None:
    faces = _faces(drawn, "study-chk_v3")
    assert len(faces) == 4
    for r in faces:
        assert not r["errors"] and not r["renderError"], (r["errors"], r["renderError"])
