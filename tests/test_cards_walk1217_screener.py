"""The screen card's fixes from the 2026-12-17 host walk (lane CARDS; ``walk-2026-12-17/WALK-2026-12-17.md``).

Every arm draws the REAL card (``build_card_html("screener")``) over envelopes the REAL ``build_result`` built, in
both host dialects, in real Chromium (``fixtures/cards/c_walk1217_screener_check.mjs``), and reads what a person sees.

* Q-10713 (D7): a completed run read as a receipt drew only its head and the freshness line. It now draws the set's
  top rows and the count; a run in flight keeps its status line (control).
* Q-10712 (D6): the count line said the set's size and what was left out, never what was shown ("20 of 179 coins ·
  +15 more in Keel"). It now reads shown of set, then the rest, and the two add up.

Seeds and controls are recorded on each arm and in the ledger entries.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._screener_view import build_result
from keel.widgets import build_card_html

from tests.test_widgets_screener import CARD_COPY


ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / "tests/fixtures/cards/c_walk1217_screener_check.mjs"
PLAYWRIGHT = ROOT.parents[2] / "services" / "keel-app" / "node_modules" / "playwright"


def _source() -> dict:
    source = json.loads((ROOT / "tests/fixtures/cards/screener_fallback.json").read_text())
    source["completed"]["copy"]["card"] = dict(CARD_COPY)
    return source


def _states() -> dict:
    states = {}
    # D7: a completed run read with present="receipt" (keel_screener_view's receipt path).
    states["done-receipt"] = build_result(_source(), ToolContext(), size="receipt").to_envelope()
    # Control: a run still in flight read as a receipt keeps its one status line.
    flight = _source()
    flight["completed"] = None
    flight["run"] = {**flight["run"], "status": "RUNNING", "status_words": "Running"}
    states["flight-receipt"] = build_result(flight, ToolContext(), size="receipt").to_envelope()
    # D6: an unfiltered Lines face (some of 30 coins named) and a filtered Table face (5 of 8 in the screen, of 30).
    lines = _source()
    lines["completed"]["graphs"] = {"kinds": ["Lines", "Table"], "default": "Lines", "top_control": False}
    states["lines"] = build_result(lines, ToolContext(), size="view").to_envelope()
    table = _source()
    table["completed"]["graphs"] = {"kinds": ["Lines", "Table"], "default": "Table", "top_control": False}
    passing = ["ASSET28", "ASSET29", "ASSET27", "ASSET26", "ASSET25", "ASSET01", "ASSET02", "ASSET03"]
    table["completed"]["hero"]["passing"] = passing
    table["completed"]["headline"] = {"passing": len(passing), "of": 30}
    table["completed"]["passing"]["counts"]["passing"] = len(passing)
    states["table-filtered"] = build_result(table, ToolContext(), size="view").to_envelope()
    # Control: a keel-api that serves no `shown_of` templates keeps today's count (the card carries no English).
    old = json.loads(json.dumps(lines))
    for key in ("shown_of", "shown_of_pass"):
        old["completed"]["copy"]["card"].pop(key)
    states["lines-old-copy"] = build_result(old, ToolContext(), size="view").to_envelope()
    return states


@pytest.fixture(scope="module")
def drawn(tmp_path_factory) -> dict:
    if shutil.which("node") is None or not PLAYWRIGHT.exists():
        pytest.skip("needs node and keel-app's Playwright")
    path = tmp_path_factory.mktemp("walk1217") / "input.json"
    path.write_text(json.dumps({"html": build_card_html("screener"), "states": _states()}))
    result = subprocess.run(
        ["node", str(CHECK), str(path)], cwd=ROOT, text=True, capture_output=True, timeout=120
    )
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    for key, probe in out.items():
        assert not probe["errors"], (key, probe["errors"])
        assert probe["title"], key  # every arm drew its head (not vacuous)
    return out


WHERE = [(d, w) for d in ("openai", "mcp") for w in (390, 600)]


@pytest.mark.parametrize(("dialect", "width"), WHERE)
def test_q10713_a_completed_receipt_draws_its_top_rows_and_count(drawn, dialect, width):
    """Seed (2026-12-17, reversed by edit): the ``if (env.manifest && !run.error_words)`` arm in ``render()`` set to
    ``false`` -> red on every dialect and width (0 rows, the freshness line "A completed run." drawn); the in-flight
    control stays green."""
    probe = drawn[f"done-receipt/{dialect}/{width}"]
    assert probe["rows"] == 5, probe
    assert "ASSET28" in probe["text"], probe["text"]
    assert "A completed run." not in probe["text"], probe["text"]
    assert probe["noExpand"], probe
    # the receipt face has no Expand, so what is left is in Keel, never "in Expand"
    assert "25 more in Keel" in probe["count"] and "Expand" not in probe["count"], probe["count"]


@pytest.mark.parametrize(("dialect", "width"), WHERE)
def test_control_a_receipt_in_flight_keeps_its_status_line(drawn, dialect, width):
    probe = drawn[f"flight-receipt/{dialect}/{width}"]
    assert probe["rows"] == 0 and probe["status"] == "Running", probe


_MORE = r" · (\d+) more in (Expand|Keel)"


@pytest.mark.parametrize(("dialect", "width"), WHERE)
def test_q10712_the_count_reads_shown_of_the_set_then_the_rest_and_adds_up(drawn, dialect, width):
    """Seed (2026-12-17, reversed by edit): ``footLine``'s new count set to ``null`` (today's line) -> the unfiltered
    and filtered arms red ("30 coins · 22 more in …", "8 of 30 coins · 3 more in …"); the old-copy control green."""
    import re

    probe = drawn[f"lines/{dialect}/{width}"]
    hit = re.fullmatch(r"(\d+) of 30 coins" + _MORE, probe["count"])
    assert hit, probe["count"]
    assert int(hit.group(1)) + int(hit.group(2)) == 30, probe["count"]
    assert int(hit.group(1)) > 0
    probe = drawn[f"table-filtered/{dialect}/{width}"]
    assert probe["rows"] == 5, probe
    hit = re.fullmatch(r"5 of 8 in the screen \(30 coins\)" + _MORE, probe["count"])
    assert hit and hit.group(1) == "3", probe["count"]
    assert "+" not in probe["count"], probe["count"]


@pytest.mark.parametrize(("dialect", "width"), WHERE)
def test_control_an_envelope_without_the_new_templates_keeps_todays_count(drawn, dialect, width):
    import re

    probe = drawn[f"lines-old-copy/{dialect}/{width}"]
    assert re.fullmatch(r"30 coins" + _MORE, probe["count"]), probe["count"]
