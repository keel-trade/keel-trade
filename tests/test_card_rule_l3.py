"""Level 3's card rule, labels and reasons (spec 03 §7.8 items 5 and 7; walk findings F-C1, F-C5, F-C6, F-C7, F-C9).

The rule (G2): every number a card prints is in what the model reads (a chart's points excepted), and every backtest
and compare card shows the coins, the cost rates and the versions tried. Items 7: the one-line backtest card names
its three numbers, and an error card says its reason in one line.

Browser arms draw the served card HTML (``keel.widgets.build_card_html``, both profiles where both serve the card)
in real Chromium through the MCP Apps dialect (``fixtures/cards/c_card_rule_check.mjs``). Python arms drive the
SDK's own text: the study text's key chart line (F-C6) and the comparison's level 1 coins block and its text line
(F-C1).

SEEDS (each by reversing the edit, 2026-12-16):

* HEAD's card scripts and ``_research_view.py`` together (``git show HEAD:<path>``, restored byte-checked) -> 14 red:
  every fix arm below; 9 green: the harness, every control and the level 1 off arms.
* ``card-backtest.js`` without its ``assumptionLines`` call -> the two backtest arms red (no "Coins:" / "Costs:"
  / tried line); the level 1 off control stays green.
* ``host-adapter.js`` and ``host-adapter-listed.js`` drawing the bare numbers again (HEAD's three ``el("span", …)``)
  -> the receipt arms red on the missing names; the value arm's numbers are unchanged.
* ``card-compare*.js`` without the ``mode === "together"`` branch -> the together arms red ("no runs were
  returned."); the no-view control stays green.
* ``card-study.js`` without ``words(cause.words)`` -> the refusal arm reds on the message's "has no results yet".
* ``card-study.js`` provenance back to ``w.card_allowance`` alone -> the plan arm reds; its run-not-allowed
  control stays green. ``research_plan.plan_result`` without its ``card_runs_without`` -> the level 1 arm reds.
* ``_research_view.study_text`` without the ``key_chart_line`` call -> the key chart arm reds; the level 1 off arm
  stays green.
* ``backtest_compare.coins_block`` returning before its level 1 check is read -> the level 1 off arm reds.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess

import pytest


HERE = pathlib.Path(__file__).resolve().parent
CHECK = HERE / "fixtures" / "cards" / "c_card_rule_check.mjs"
PLAYWRIGHT = HERE.parents[3] / "services" / "keel-app" / "node_modules" / "playwright"
APP = "https://app.usekeel.io"

COSTS = "$10,000 starting capital · fees 4.5 bps and slippage 4.5 bps per fill (platform defaults)"
TRIED = "2 configs tried, by you or your agent. Across your account: 6 configs tried."
UNIVERSE = "Top 100 by volume · Crypto"
WINDOW = {"start": "2025-12-01", "end": "2026-12-15", "last_bar": "2026-12-14", "days": 379}
METRICS = {
    "sharpe": 0.8431,
    "total_return_pct": 9.7576,
    "max_drawdown_pct": -9.1019,
    "win_rate_pct": 48.23,
}

#: The text block a backtest answer carries (the model's channel on claude.ai): the lines the new card lines copy.
BT_TEXT = "\n".join(
    [
        "**Funding carry** · v1 · completed · Dec 1, 2025 – Dec 14, 2026 · 12 months",
        "Return +9.8% · Max drawdown −9.1% · Sharpe 0.84 · Win rate 48.2%",
        f"config: v1: universe {UNIVERSE} · clock 1d",
        f"costs: {COSTS}",
        "conditions: Asked for 2025-12-01 to 2026-12-15. 99 coins in the run, picked by top_volume.",
        f"tried: {TRIED}",
    ]
)


def _bt_envelope(*, size: str = "evidence", level1: bool = True) -> dict:
    """A backtest answer; ``level1=False`` is the same answer as a caller with level 1 off gets it (no ``tried``,
    no ``conditions``; ``cost_model`` and ``view.config`` are served to every account)."""
    env: dict = {
        "hero_url": f"{APP}/backtests/btr_x?tab=tearsheet",
        "status": "completed",
        "view": {
            "kind": "backtest",
            "size": size,
            "name": "Funding carry",
            "version": 1,
            "status": "completed",
            "window": WINDOW,
            "metrics": METRICS,
            "net_of": ["fees", "slippage", "carry"],
            "config": {"universe": UNIVERSE, "clock": "1d"},
        },
    }
    env["cost_model"] = {"fees_bps": 4.5, "slippage_bps": 4.5, "init_cash": 10000.0, "line": COSTS}
    if level1:
        env["tried"] = {"sentence": TRIED}
        env["conditions"] = {"coins": {"count": 99, "names": ["BTC"] * 99}}
    return env


def _result(env: dict, text: str) -> dict:
    return {
        "content": [{"type": "text", "text": text}],
        "structuredContent": env,
        "_meta": {},
        "isError": "code" in env and "view" not in env,
    }


def _compare_envelope(*, level1: bool = True) -> dict:
    run = {
        "status": "completed",
        "metrics": METRICS,
        "window": WINDOW,
        "url": f"{APP}/backtests/btr_a",
    }
    env = {
        "hero_url": f"{APP}/strategies/str_x/edit",
        "cost_model": {"fees_bps": 4.5, "slippage_bps": 4.5, "init_cash": 10000.0, "line": COSTS},
        "tried": [{"ref": "str_x", "sentence": TRIED}],
        "coins": {"line": UNIVERSE},
        "view": {
            "kind": "comparison",
            "size": "comparison",
            "name": "Funding carry",
            "window": WINDOW,
            "baseline": 0,
            "warnings": [],
            "notes": [],
            "rows": [
                {"key": "total_return_pct", "label": "Return"},
                {"key": "sharpe", "label": "Sharpe"},
            ],
            "runs": [
                dict(run, label="v1 · window 10", version=1),
                dict(run, label="v2 · window 30", version=2),
            ],
            "deltas": [None, {"sharpe": 0.24, "total_return_pct": 3.25}],
        },
    }
    if not level1:
        env.pop("tried")
        env.pop("coins")
    return env


COMPARE_TEXT = "\n".join(
    [
        "**Funding carry** · 2 runs · Dec 1, 2025 – Dec 14, 2026",
        f"costs: {COSTS}",
        f"tried: {TRIED}",
        f"coins: {UNIVERSE}",
    ]
)

TOGETHER_LINE = (
    "What-if at the given weights, over the 343 days every member has (2026-01-06 to 2026-12-14): return -19.72%, "
    "volatility 20.97%, Sharpe -1.01, max drawdown -22.69%."
)
TOGETHER = {
    "mode": "together",
    "together": {"kind": "what_if"},
    "summary_text": TOGETHER_LINE,
    "lines": [TOGETHER_LINE],
}

CAUSE = "Before and after the split: not included in this account's plan."
REFUSAL = {
    "code": "RESEARCH_NOT_RUN_YET",
    "message": "This part of the study has no results yet.",
    "what_was_expected": f"{CAUSE} Waiting will not change this.",
    "suggested_next_action": {"tool": None, "args": {}},
    "detail": {
        "code": "RESEARCH_NOT_RUN_YET",
        "cause": {"cause": "locked", "words": CAUSE, "next": "Waiting will not change this."},
        "links": {"app": f"{APP}/research/stu_x"},
    },
}

ALLOWANCE = "2 of 2 studies left; resets Jan 14. Planning, reading, saving and runs that reuse every result do not count."
WITHOUT = (
    "This account's plan runs this Check without: Every setting, Re-picking the settings as you go."
)


WALL = "This study can't run yet, and nothing was charged."


def _plan_envelope(*, run_allowed: bool = True, level1: bool = True) -> dict:
    locked = {"words": "not included in this account's plan."}
    env = {
        "run_allowed": run_allowed,
        "links": {"app": f"{APP}/research/new?plan=pln_x"},
        "study": {"title": "Check of Momentum long-short", "kind_label": {"short": "Check"}},
        "words": {
            "card_line": "Plan · Check · Check of Momentum long-short",
            "work": "18 runs, 1 reused · under a minute",
            "card_allowance": ALLOWANCE,
            "card_runs_without": WITHOUT,
        },
        "steps": [
            {"id": "base", "label": "The backtest", "runnable": True, "to_run": 2},
            {"id": "grid", "label": "Every setting", "runnable": False, "locked": locked},
            {
                "id": "repick",
                "label": "Re-picking the settings as you go",
                "runnable": False,
                "locked": locked,
            },
            {"id": "repick2", "label": "Every setting", "runnable": False, "locked": locked},
        ],
        "view": {"kind": "study", "mode": "plan", "size": "receipt"},
    }
    if not level1 or not run_allowed:
        # The SDK serves the line on a level 1 plan that may run only (`runs_without_line`).
        env["words"].pop("card_runs_without")
    if not run_allowed:
        env["words"]["card_limit"] = WALL
    return env


# ── The browser arms ────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def drawn(tmp_path_factory) -> dict:
    if shutil.which("node") is None:
        pytest.skip("node is not installed; the card rule is card script")
    if not PLAYWRIGHT.exists():
        pytest.skip(f"Playwright is not installed at {PLAYWRIGHT}")
    from keel.widgets import build_card_html

    root = tmp_path_factory.mktemp("card-rule")
    cards: dict[str, pathlib.Path] = {}
    saved = os.environ.get("KEEL_SERVER_PROFILE")
    try:
        for profile in ("full", "listed"):
            if profile == "listed":
                os.environ["KEEL_SERVER_PROFILE"] = "listed"
            else:
                os.environ.pop("KEEL_SERVER_PROFILE", None)
            for kind in ("backtest", "compare", "study"):
                path = root / f"{kind}-{profile}.html"
                path.write_text(build_card_html(kind), encoding="utf-8")
                cards[f"{kind}-{profile}"] = path
    finally:
        if saved is None:
            os.environ.pop("KEEL_SERVER_PROFILE", None)
        else:
            os.environ["KEEL_SERVER_PROFILE"] = saved
    cases: dict[str, dict] = {}
    for profile in ("full", "listed"):
        bt = str(cards[f"backtest-{profile}"])
        cmp = str(cards[f"compare-{profile}"])
        cases[f"bt/{profile}"] = {"card": bt, "result": _result(_bt_envelope(), BT_TEXT)}
        cases[f"bt-control/{profile}"] = {
            "card": bt,
            "result": _result(_bt_envelope(level1=False), BT_TEXT),
        }
        for width in (720, 358):
            cases[f"receipt/{profile}/{width}"] = {
                "card": bt,
                "width": width,
                "result": _result(_bt_envelope(size="receipt"), BT_TEXT),
            }
            cases[f"receipt-off/{profile}/{width}"] = {
                "card": bt,
                "width": width,
                "result": _result(_bt_envelope(size="receipt", level1=False), BT_TEXT),
            }
        cases[f"compare/{profile}"] = {
            "card": cmp,
            "result": _result(_compare_envelope(), COMPARE_TEXT),
        }
        cases[f"compare-off/{profile}"] = {
            "card": cmp,
            "result": _result(_compare_envelope(level1=False), COMPARE_TEXT),
        }
        cases[f"together/{profile}"] = {"card": cmp, "result": _result(TOGETHER, TOGETHER_LINE)}
        cases[f"noview/{profile}"] = {
            "card": cmp,
            "result": _result({"share_url": None}, "No runs."),
        }
    study = str(cards["study-full"])
    cases["refusal"] = {"card": study, "result": _result(REFUSAL, REFUSAL["message"])}
    cases["plan"] = {"card": study, "result": _result(_plan_envelope(), WITHOUT)}
    cases["plan-off"] = {"card": study, "result": _result(_plan_envelope(level1=False), "")}
    cases["plan-walled"] = {"card": study, "result": _result(_plan_envelope(run_allowed=False), "")}
    cases_file = root / "cases.json"
    cases_file.write_text(json.dumps(cases), encoding="utf-8")
    proc = subprocess.run(
        ["node", str(CHECK), "--cases", str(cases_file)],
        capture_output=True,
        text=True,
        timeout=300,
        cwd=HERE.parents[4],
    )
    if not proc.stdout.strip():
        pytest.fail(f"the card rule check produced no measurements.\n{proc.stderr[-2000:]}")
    out = json.loads(proc.stdout)
    return {"cases": cases, "out": out}


#: Numbers as a person reads them (the walk kit's pattern, `level-3-kit/cards/render_answers.mjs`).
_NUM = re.compile(r"[+−-]?\$?\d[\d,]*(?:\.\d+)?(?:%|x|×| bps)?")


def _not_in_text(line: str, text: str) -> list[str]:
    missing = []
    for raw in _NUM.findall(line):
        bare = raw.replace("−", "-").lstrip("+")
        if bare not in text.replace("−", "-"):
            missing.append(raw)
    return missing


def test_the_harness_is_not_vacuous(drawn: dict) -> None:
    out = drawn["out"]
    assert set(out) == set(drawn["cases"]), sorted(set(drawn["cases"]) ^ set(out))
    for key, probe in out.items():
        assert probe["text"], key
        assert not probe["errors"], (key, probe["errors"])


@pytest.mark.parametrize("profile", ["full", "listed"])
def test_a_backtest_card_shows_its_coins_costs_and_tried(drawn: dict, profile: str) -> None:
    """F-C1: the backtest card leaves out what the model reads and says. Every number in the new lines is in the
    text block (the card rule)."""
    probe = drawn["out"][f"bt/{profile}"]
    notes = probe["notes"]
    assert f"Coins: 99 coins · {UNIVERSE}" in notes, notes
    assert f"Costs: {COSTS}" in notes, notes
    assert TRIED in notes, notes
    for line in (f"Coins: 99 coins · {UNIVERSE}", f"Costs: {COSTS}", TRIED):
        assert not _not_in_text(line, BT_TEXT), (line, _not_in_text(line, BT_TEXT))


@pytest.mark.parametrize("profile", ["full", "listed"])
def test_control_a_level1_off_answer_draws_no_assumption_line(drawn: dict, profile: str) -> None:
    """QD-86: with level 1 off the answer still carries `cost_model` and `view.config`; the card stays today's."""
    notes = drawn["out"][f"bt-control/{profile}"]["notes"]
    assert not [n for n in notes if n.startswith(("Coins:", "Costs:")) or "tried" in n], notes


@pytest.mark.parametrize("profile", ["full", "listed"])
@pytest.mark.parametrize("width", [720, 358])
def test_the_one_line_backtest_card_names_its_three_numbers(
    drawn: dict, profile: str, width: int
) -> None:
    """F-C5: `−5.06 −37.1% −40.6%` read as nothing; each number now sits under its name, and at 358 px the numbers
    are still shown (a labelled number is no wider than the bare one)."""
    probe = drawn["out"][f"receipt/{profile}/{width}"]
    assert probe["numLabels"] == ["Sharpe", "Return", "Max DD"], probe
    assert probe["numValues"] == ["0.84", "+9.8%", "−9.1%"], probe
    assert probe["numsShown"] and all(probe["labelsShown"]), probe
    assert probe["rowOverflow"] is not None and probe["rowOverflow"] <= 1, probe


@pytest.mark.parametrize("profile", ["full", "listed"])
@pytest.mark.parametrize("width", [720, 358])
def test_control_a_level1_off_receipt_keeps_its_bare_numbers(
    drawn: dict, profile: str, width: int
) -> None:
    probe = drawn["out"][f"receipt-off/{profile}/{width}"]
    assert probe["numLabels"] == [] and probe["numValues"] == [], probe
    assert "Sharpe" not in probe["text"] and "0.84" in probe["text"], probe["text"]


@pytest.mark.parametrize("profile", ["full", "listed"])
def test_control_a_level1_off_compare_draws_no_assumption_line(drawn: dict, profile: str) -> None:
    notes = drawn["out"][f"compare-off/{profile}"]["notes"]
    assert not [n for n in notes if n.startswith(("Coins:", "Costs:")) or "tried" in n], notes


@pytest.mark.parametrize("profile", ["full", "listed"])
def test_a_compare_card_shows_its_coins_costs_and_tried(drawn: dict, profile: str) -> None:
    notes = drawn["out"][f"compare/{profile}"]["notes"]
    for line in (f"Coins: {UNIVERSE}", f"Costs: {COSTS}", TRIED):
        assert line in notes, (line, notes)
        assert not _not_in_text(line, COMPARE_TEXT), line


@pytest.mark.parametrize("profile", ["full", "listed"])
def test_a_read_together_says_its_result_not_that_no_runs_came_back(
    drawn: dict, profile: str
) -> None:
    """F-C7 (W41): "Comparison unavailable — no runs were returned." was drawn over a good read together."""
    line = drawn["out"][f"together/{profile}"]["errLine"]
    assert "Read together" in line and "What-if at the given weights" in line, line
    assert "no runs were returned" not in line, line


@pytest.mark.parametrize("profile", ["full", "listed"])
def test_control_an_answer_with_no_view_still_says_no_runs(drawn: dict, profile: str) -> None:
    line = drawn["out"][f"noview/{profile}"]["errLine"]
    assert "no runs were returned" in line, line


def test_a_study_refusal_says_its_reason(drawn: dict) -> None:
    """F-C7 (J05): the reason is the cause, "not included in this account's plan", never "has no results yet"."""
    probe = drawn["out"]["refusal"]
    assert probe["refusal"] == CAUSE, probe["refusal"]
    assert "no results yet" not in probe["text"], probe["text"]


def test_a_plan_card_says_what_this_plan_runs_without(drawn: dict) -> None:
    """F-C9: the text says it; the card said only the count. No plan is named on the card (D-381)."""
    prov = drawn["out"]["plan"]["provenance"]
    assert prov == f"{ALLOWANCE} {WITHOUT}", prov
    assert not re.search(r"\b(Trader|Quant|Pro|Free)\b", prov), prov


@pytest.mark.parametrize("level1", [True, False])
def test_the_plan_answer_serves_the_card_its_runs_without_line_only_with_level1(
    level1: bool,
) -> None:
    """F-C9: the card composes no words (the study card carries no English, test_policy_scan); the SDK serves the
    text's own no-plan-name sentence as `words.card_runs_without`, level 1 only."""
    from keel.tools.outcomes.research_plan import plan_result

    env = {k: v for k, v in _plan_envelope().items() if k != "view"}
    env["words"] = {k: v for k, v in env["words"].items() if k != "card_runs_without"}
    env["plan_id"] = "pln_x"
    with mock_level1(level1):
        out = plan_result(env).to_envelope()
    served = (out.get("words") or {}).get("card_runs_without")
    if level1:
        assert served == WITHOUT, served
    else:
        assert served is None, served


def test_control_a_level1_off_plan_keeps_todays_row(drawn: dict) -> None:
    assert drawn["out"]["plan-off"]["provenance"] == ALLOWANCE


def test_control_a_plan_that_may_not_run_keeps_its_wall_only(drawn: dict) -> None:
    prov = drawn["out"]["plan-walled"]["provenance"]
    assert prov == WALL, prov


# ── The text arms (no browser) ──────────────────────────────────────────


def _heat_env(values_in_cells: bool = True) -> dict:
    return {
        "card_data": {
            "key": {
                "title": "Stop × target",
                "values_in_cells": values_in_cells,
                "x": {"label": "Target (fraction)"},
                "y": {"label": "Stop (fraction)"},
                "legend": {"label": "Mean result before fees and funding"},
                "read": {
                    "x": "2%|4%",
                    "y": ["1%|2%|3%"],
                    "cells": "0.40%|0.35%|0.47%|0.46%|0.43%|0.41%",
                },
            }
        }
    }


def test_the_key_chart_line_carries_every_cell_the_card_prints() -> None:
    """F-C6: a map's cells were on the card only (J06-w2: 20 values the model never read)."""
    from keel.tools.outcomes._research_view import key_chart_line

    line = key_chart_line(_heat_env())
    assert line == (
        "Stop × target (mean result before fees and funding), by Stop (fraction) down and Target (fraction) "
        "across 2%, 4%: 1%: 0.40% 0.35%; 2%: 0.47% 0.46%; 3%: 0.43% 0.41%."
    ), line
    for cell in _heat_env()["card_data"]["key"]["read"]["cells"].split("|"):
        assert cell in line
    assert key_chart_line(_heat_env(values_in_cells=False)) is None
    broken = _heat_env()
    broken["card_data"]["key"]["read"]["cells"] = "0.40%|0.35%"
    assert key_chart_line(broken) is None, "a grid whose sizes disagree is not written"


@pytest.mark.parametrize("level1", [True, False])
def test_the_study_text_carries_the_key_chart_only_with_level1(level1: bool) -> None:
    from keel.tools.outcomes._research_view import study_text

    env = {
        "study": {
            "study_id": "stu_x",
            "title": "Entries and exits of Funding extreme events",
            "state": "completed",
        },
        "links": {"app": f"{APP}/research/stu_x"},
        **_heat_env(),
    }
    text = study_text(env, level1=level1)
    assert ("0.47% 0.46%" in text) is level1, text


def test_the_compare_coins_block_and_its_text_line() -> None:
    """F-C1 (compare): the coins every run trades, from their own declarations, in the text the model reads."""
    from keel.tools.outcomes._channels import level1_lines
    from keel.tools.outcomes.backtest_compare import coins_block

    top = {"universe": {"mode": "top_volume", "top_n": 100}}
    basket = {"universe": {"mode": "manual", "symbols": ["BTC", "ETH"]}}
    with mock_level1(True):
        same = coins_block([top, top], ["v1", "v2"])
        differ = coins_block([top, basket], ["v1", "v2"])
    assert same and same["line"].startswith("Top 100"), same
    assert (
        differ
        and differ["line"].startswith("v1: Top 100")
        and "v2: Manual basket · 2 assets" in differ["line"]
    )
    lines = level1_lines({"view": {"kind": "comparison"}, "coins": same}, "comparison")
    assert f"coins: {same['line']}" in lines, lines


def test_the_compare_coins_name_each_runs_count_when_the_service_serves_it() -> None:
    """F182 (lane R10B): with each run's coin count (``GET /v1/compare``'s things) the line names the count after the
    shared universe, each run's count when they differ, each run's universe when those differ; ``counts`` rides
    beside it. Without a count for every run the line is the label, as before (control).

    Seeded 2026-12-16, reverted by reversing the edit: ``coins_block`` ignoring ``counts`` reds this test only;
    ``compare_coin_counts`` matching things by position instead of ``ref`` reds the reordered arm only."""
    from keel.tools.outcomes._channels import level1_lines
    from keel.tools.outcomes.backtest_compare import coins_block, compare_coin_counts

    top = {"universe": {"mode": "top_volume", "top_n": 100}}
    basket = {"universe": {"mode": "manual", "symbols": ["BTC", "ETH"]}}
    with mock_level1(True):
        same = coins_block([top, top], ["v1", "v2"], [98, 98])
        apart = coins_block([top, top], ["v1", "v2"], [98, 95])
        differ = coins_block([top, basket], ["v1", "v2"], [98, 2])
        unread = coins_block([], ["v1", "v2"], [98, 98])
        label = coins_block([top, top], ["v1", "v2"], None)
    top_100 = label["line"]  # control: no count served, today's line (the universe's own label)
    assert label == {"line": top_100} and top_100.startswith("Top 100"), label
    assert same == {"line": f"{top_100}; 98 in each run", "counts": [98, 98]}, same
    assert apart == {"line": f"{top_100}; v1: 98; v2: 95", "counts": [98, 95]}, apart
    assert differ["line"] == f"v1: 98 ({top_100}); v2: 2 (Manual basket · 2 assets)", differ
    assert differ["counts"] == [98, 2] and len(differ["by_run"]) == 2
    assert unread == {"line": "98 in each run", "counts": [98, 98]}
    lines = level1_lines({"view": {"kind": "comparison"}, "coins": apart}, "comparison")
    assert f"coins: {top_100}; v1: 98; v2: 95" in lines, lines

    things = [{"ref": "btr_b", "coins": 95}, {"ref": "btr_a", "coins": 98}]
    extra = {"comparable": {"things": things}}
    assert compare_coin_counts(extra, ["btr_a", "btr_b"]) == [98, 95]  # by ref, not position
    one_missing = {"comparable": {"things": [{"ref": "btr_a", "coins": 98}, {"ref": "btr_b"}]}}
    assert compare_coin_counts(one_missing, ["btr_a", "btr_b"]) is None
    assert compare_coin_counts({}, ["btr_a", "btr_b"]) is None


def test_control_with_level1_off_the_compare_has_no_coins() -> None:
    from keel.tools.outcomes.backtest_compare import coins_block

    top = {"universe": {"mode": "top_volume", "top_n": 100}}
    with mock_level1(False):
        assert coins_block([top, top], ["v1", "v2"]) is None


def mock_level1(on: bool):
    from unittest import mock

    return mock.patch("keel.tools.outcomes._toolsets.level1_on", lambda capability=None: on)
