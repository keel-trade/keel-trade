"""Q-10061: the deploy-preflight card names its sizing basis in words, and fills Expected DD.

keel-api serves ``deploy_intent.suggested_config.sizing_basis`` as an OBJECT (``{rule, backtest_run_id, …}``), and the
card printed ``String(basis)``: "Sizing basis [object Object]" on every preview with a size. Its fixture carried a
string the server never served, so the browser check could not see it. The "Expected DD" tile read a key the server
never serves and was always empty. The card now names the rule in words (no ids, Q-1630) and reads the worst tested
drawdown at the size from ``sizing_basis.worst_case_loss_usd``.

Drawn in jsdom (``fixtures/cards/c_preflight_basis_check.mjs``, keel-app's jsdom, no browser): the card is the page
in ChatGPT's dialect, as ``c_card_phone_check.mjs`` feeds it.

Seeded red (2026-12-16, reversed by reversing the edit): ``String(sizing.sizing_basis)`` restored reds the two served
rules and the unknown-rule arm; the older string payload (the control) stays green.
"""

from __future__ import annotations

import copy
import json
import pathlib
import shutil
import subprocess

import pytest


HERE = pathlib.Path(__file__).resolve().parent
CHECK = HERE / "fixtures" / "cards" / "c_preflight_basis_check.mjs"
JSDOM = HERE.parents[3] / "services" / "keel-app" / "node_modules" / "jsdom"
ENVELOPE = json.loads((HERE / "fixtures" / "cards" / "c_preflight.envelope.json").read_text("utf-8"))

#: What keel-api serves with level 1 on (D-03), as ``test_deploy_intent_go_live_size.py``'s vector A.
SERVED_APP = {
    "sizing_usd": 750,
    "sizing_basis": {
        "rule": "capital_guide_suggested_v1",
        "backtest_run_id": "btr_gls_a_v2",
        "version": 2,
        "commit_id": "cmt_gls_a_v2",
        "minimum_usd": 500,
        "suggested_usd": 750,
        "closest_usd": 1500,
        "max_drawdown_pct": 21.2,
        "worst_case_loss_usd": 159,
        "good_result": False,
    },
}
#: Today's answer (level 1 off, or a client that does not ask).
SERVED_TODAY = {
    "sizing_usd": 500.0,
    "sizing_basis": {
        "rule": "drawdown_conservative_v1",
        "backtest_run_id": "btr_gls_a_v1_good",
        "max_drawdown_pct": 10.0,
        "worst_case_loss_usd": 50,
        "good_result": True,
    },
}


@pytest.fixture(scope="module")
def card(tmp_path_factory) -> pathlib.Path:
    if shutil.which("node") is None:
        pytest.skip("node is not installed")
    if not JSDOM.exists():
        pytest.skip(f"jsdom is not installed at {JSDOM}")
    from keel.widgets import build_card_html

    path = tmp_path_factory.mktemp("preflight") / "preflight.html"
    path.write_text(build_card_html("preflight"), encoding="utf-8")
    return path


def _draw(card: pathlib.Path, suggested: dict, tmp_path: pathlib.Path) -> dict:
    env = copy.deepcopy(ENVELOPE)
    env["deploy_intent"]["suggested_config"] = suggested
    env_file = tmp_path / "env.json"
    env_file.write_text(json.dumps(env), encoding="utf-8")
    proc = subprocess.run(
        ["node", str(CHECK), str(JSDOM), str(card), str(env_file)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.stdout.strip(), proc.stderr[-2000:]
    drawn = json.loads(proc.stdout)
    assert drawn["errors"] == [], drawn["errors"]
    assert "Sizing" in drawn["text"]  # not vacuous: the card drew its body
    return drawn


def _basis(drawn: dict) -> str | None:
    return next((row[1] for row in drawn["rows"] if row and row[0] == "Sizing basis"), None)


def test_the_apps_size_names_its_basis_and_its_worst_case(card, tmp_path):
    drawn = _draw(card, SERVED_APP, tmp_path)
    assert _basis(drawn) == "Suggested minimum, from this version's backtest"
    assert "[object Object]" not in drawn["text"]
    assert "btr_" not in drawn["text"] and "cmt_" not in drawn["text"]
    assert "Expected DD−$159" in drawn["text"]


def test_todays_drawdown_size_names_its_basis(card, tmp_path):
    drawn = _draw(card, SERVED_TODAY, tmp_path)
    assert _basis(drawn) == "Worst tested drawdown"
    assert "[object Object]" not in drawn["text"]
    assert "Expected DD−$50" in drawn["text"]


def test_an_unknown_rule_says_nothing_rather_than_wire_text(card, tmp_path):
    drawn = _draw(card, {"sizing_usd": 300, "sizing_basis": {"rule": "some_future_rule_v9"}}, tmp_path)
    assert _basis(drawn) is None
    assert "[object Object]" not in drawn["text"] and "some_future_rule" not in drawn["text"]


def test_control_an_older_string_basis_reads_as_before(card, tmp_path):
    drawn = _draw(card, ENVELOPE["deploy_intent"]["suggested_config"], tmp_path)
    assert _basis(drawn) == "max drawdown budget"
    assert "Expected DD−$3,575" in drawn["text"]
