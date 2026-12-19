"""Level 3 lane L3E: the cards follow both hosts' rules on content, links and design (card audit 2026-12-16).

Founder (2026-12-16): cards are for the person; tools, CLI and text are mostly for the agent. Claude's MCP Apps
design guidelines and ChatGPT's plugin UI guidelines both bound what an inline card may draw; this module holds the
card to them, in real Chromium at 720 and 358 px (``fixtures/cards/c_card_rule_check.mjs``, the L3B harness).

F1 — the height budget. Both hosts cap an inline card and clip what exceeds it (Claude: "The host also caps inline
height and clips content that exceeds it"; ChatGPT: "Card layout can expand its height to match its contents up to
the height of the mobile display area"). Neither publishes the number. ``PHONE_BUDGET`` is 680 px at 358 px wide:
the 358 px look is a 393 × 852 pt phone (iPhone 15 and 16) less two 16 px gutters (rounded down, as the walk's
stills draw it), and that phone's conversation area under its status bar (59 pt) and a host's title bar (~56 pt)
and over its home indicator (34 pt) is about 700 pt; 680 keeps 20 px for the host's own frame. Every card kind is
measured on its heaviest committed fixture, as the hosted connector (``listed``) and the local server (``full``)
serve it.

SEEDS (each by reversing the edit, 2026-12-16): see each arm's docstring.
"""

from __future__ import annotations

import copy
import json
import os
import pathlib
import re
import shutil
import subprocess

import pytest


HERE = pathlib.Path(__file__).resolve().parent
CARDS = HERE / "fixtures" / "cards"
CHECK = CARDS / "c_card_rule_check.mjs"
PLAYWRIGHT = HERE.parents[3] / "services" / "keel-app" / "node_modules" / "playwright"
APP = "https://app.usekeel.io"

#: F1's budget at 358 px (the module docstring says where the number comes from).
PHONE_BUDGET = 680
PHONE = 358

COSTS = "$10,000 starting capital · fees 4.5 bps and slippage 4.5 bps per fill (platform defaults)"
TRIED = "2 versions tried, by you or your agent. Across your account: 6 versions tried."
UNIVERSE = "Top 100 by volume · Crypto"
EXPOSURE = (
    "Held positions on 379 of 379 bars · net long 306, net short 73 · gross on held bars avg 0.93×, max 1.03× · "
    "first position Dec 2, 2025"
)
SIDES = (
    "1,820 positions: 912 long, 908 short · 1,468 flips · long P&L −$2,927.75, short P&L +$2,015.59"
)
BASKET = [
    {
        "code": "BASKET_MAX_TRADABLE",
        "message": "At most 98 of 99 markets were tradable at once (from Apr 23, 2026 to Jun 17, 2026, 15% of this "
        "run); 2 stopped trading during it. To test the most markets together, run from Apr 23, 2026 to Jun 17, 2026.",
    },
    {
        "code": "SYMBOL_DELISTED",
        "message": "SUSHI left the venue on Mar 14; it is excluded from Mar 14 onward.",
    },
    {
        "code": "SYMBOL_ABSENT",
        "message": "APT has no history before Feb 2; it enters the universe there.",
    },
]


def _fixture(name: str) -> dict:
    return json.loads((CARDS / name).read_text(encoding="utf-8"))


def _result(env: dict, text: str = "", meta: dict | None = None) -> dict:
    return {
        "content": [{"type": "text", "text": text}],
        "structuredContent": env,
        "_meta": meta or {},
        "isError": False,
    }


def _bt_worst(*, level1: bool = True) -> dict:
    """The l2-298 summarize answer's shape: every line the run's view can carry, eleven tiles, a curve and the
    basket's three notes. ``level1=False`` is the same run as a caller with level 1 off gets it."""
    legacy = _fixture("c_backtest.envelope.json")
    env: dict = {
        "hero_url": f"{APP}/backtests/btr_x?tab=tearsheet",
        "status": "completed",
        "curve": legacy["curve"],
        "notes": {"assets": copy.deepcopy(BASKET)},
        "cost_model": {"fees_bps": 4.5, "slippage_bps": 4.5, "init_cash": 10000.0, "line": COSTS},
        "view": {
            "kind": "backtest",
            "size": "evidence",
            "name": "Funding carry",
            "version": 1,
            "status": "completed",
            "window": {
                "start": "2026-01-03",
                "end": "2026-09-13",
                "last_bar": "2026-09-12",
                "days": 253,
            },
            "metrics": legacy["summary_metrics"],
            "net_of": ["fees", "slippage", "carry"],
            "config": {"universe": UNIVERSE, "clock": "1d"},
            "exposure_line": EXPOSURE,
            "sides_line": SIDES,
        },
    }
    if level1:
        env["tried"] = {"sentence": TRIED}
        env["conditions"] = {"coins": {"count": 99, "names": ["BTC"] * 99}}
    return env


#: J05's four strategies: labels that wrap to three lines each on a phone before F1.
LONG_LABELS = [
    "Taker net flow, 7d lookback varied · No setting changes.",
    "Large-trader net print flow, 7d lookback varied · Period (difference): 7 → 14; Window (rolling Z score "
    "transform): 7 → 14",
    "Open interest change, 7d lookback varied · Period (difference): 7 → 14; Window (rolling Z score transform): "
    "7 → 14",
    "Perp premium fade, 7d lookback varied · Window (rolling Z score transform): 7 → 30",
]


def _compare_worst(*, level1: bool = True) -> dict:
    env = _fixture("compare_4.envelope.json")
    env["hero_url"] = env.get("hero_url") or f"{APP}/strategies/str_x/edit"
    for run, label in zip(env["view"]["runs"], LONG_LABELS):
        run["label"] = label
    env["view"]["warnings"] = [
        "Different strategies with the same universe; their pipelines differ."
    ]
    env["cost_model"] = {"fees_bps": 4.5, "slippage_bps": 4.5, "init_cash": 10000.0, "line": COSTS}
    if level1:
        env["tried"] = [{"ref": "str_x", "sentence": TRIED}]
        env["coins"] = {"line": UNIVERSE}
    return env


def _study(name: str) -> dict:
    return json.loads((CARDS / "study" / name).read_text(encoding="utf-8"))


def _cases(cards: dict[str, pathlib.Path]) -> dict[str, dict]:
    both = ("full", "listed")
    cases: dict[str, dict] = {}
    fit: list[tuple[str, str, dict]] = []
    for profile in both:
        fit += [
            (f"backtest/{profile}", f"backtest-{profile}", _result(_bt_worst())),
            (f"backtest-off/{profile}", f"backtest-{profile}", _result(_bt_worst(level1=False))),
            (f"compare/{profile}", f"compare-{profile}", _result(_compare_worst())),
            (f"compare-off/{profile}", f"compare-{profile}", _result(_compare_worst(level1=False))),
            (
                f"compare-8/{profile}",
                f"compare-{profile}",
                _result(_fixture("compare_8.envelope.json")),
            ),
            (
                f"live-portfolio/{profile}",
                f"live-{profile}",
                _result(_fixture("c_live_portfolio.envelope.json")),
            ),
            (
                f"live-positions/{profile}",
                f"live-{profile}",
                _result(_fixture("c_live_positions.envelope.json")),
            ),
            (
                f"live-overview/{profile}",
                f"live-{profile}",
                _result(_fixture("c_live_overview.envelope.json")),
            ),
        ]
        for name in (
            "strategy_xl_blocks",
            "strategy_xl_branches",
            "strategy_xl_universe",
            "strategy_confluence",
        ):
            fit.append(
                (
                    f"{name}/{profile}",
                    f"strategy-{profile}",
                    _result(_fixture(f"{name}.envelope.json")),
                )
            )
    fit += [
        ("screener/full", "screener-full", _result(_fixture("c_screener.envelope.json"))),
        ("preflight/full", "preflight-full", _result(_fixture("c_preflight.envelope.json"))),
    ]
    for name in (
        "study-map_v3",
        "study-ent_hi",
        "study-chk_v3",
        "study-sig_lowvol",
        "study-cmp_v3v4",
        "list",
    ):
        fit.append((f"{name}/full", "study-full", _study(f"{name}.json")))
    for key, card, result in fit:
        cases[f"fit/{key}"] = {
            "card": str(cards[card]),
            "width": PHONE,
            "modes": ["inline", "fullscreen"],
            "result": result,
        }
    # Expand keeps what the inline card leaves out (F1's control).
    cases["full/backtest/listed"] = {
        "card": str(cards["backtest-listed"]),
        "width": 720,
        "display": "fullscreen",
        "modes": ["inline", "fullscreen"],
        "result": _result(_bt_worst()),
    }
    # Each later finding adds its own cases (one function per finding, below).
    for add in EXTRA_CASES:
        cases.update(add(cards))
    return cases


#: One function per finding: ``cards`` (kind-profile -> html path) -> its cases. Filled in below, finding by finding.
EXTRA_CASES: list = []


@pytest.fixture(scope="module")
def drawn(tmp_path_factory) -> dict:
    if shutil.which("node") is None:
        pytest.skip("node is not installed; the cards are card script")
    if not PLAYWRIGHT.exists():
        pytest.skip(f"Playwright is not installed at {PLAYWRIGHT}")
    from keel.widgets import CARD_KINDS, build_card_html

    root = tmp_path_factory.mktemp("card-hosts")
    cards: dict[str, pathlib.Path] = {}
    saved = os.environ.get("KEEL_SERVER_PROFILE")
    try:
        for profile in ("full", "listed"):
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
    cases = _cases(cards)
    cases_file = root / "cases.json"
    cases_file.write_text(json.dumps(cases), encoding="utf-8")
    proc = subprocess.run(
        ["node", str(CHECK), "--cases", str(cases_file)],
        capture_output=True,
        text=True,
        timeout=600,
        cwd=HERE.parents[4],
    )
    if not proc.stdout.strip():
        pytest.fail(f"the card check produced no measurements.\n{proc.stderr[-2000:]}")
    return {"cases": cases, "out": json.loads(proc.stdout)}


def test_the_harness_is_not_vacuous(drawn: dict) -> None:
    out = drawn["out"]
    assert set(out) == set(drawn["cases"]), sorted(set(drawn["cases"]) ^ set(out))
    kinds = {k.split("/")[1].split("-")[0].split("_")[0] for k in out if k.startswith("fit/")}
    assert {"backtest", "compare", "live", "strategy", "screener", "preflight", "study"} <= kinds, (
        kinds
    )
    for key, probe in out.items():
        assert probe["text"], key
        assert not probe["errors"], (key, probe["errors"])
        assert probe["height"] > 40, (key, probe["height"])


def _fit_keys() -> list[str]:
    keys = []
    for profile in ("full", "listed"):
        keys += [
            f"backtest/{profile}",
            f"backtest-off/{profile}",
            f"compare/{profile}",
            f"compare-off/{profile}",
            f"compare-8/{profile}",
            f"live-portfolio/{profile}",
            f"live-positions/{profile}",
            f"live-overview/{profile}",
        ]
        keys += [
            f"{n}/{profile}"
            for n in (
                "strategy_xl_blocks",
                "strategy_xl_branches",
                "strategy_xl_universe",
                "strategy_confluence",
            )
        ]
    keys += ["screener/full", "preflight/full"]
    keys += [
        f"{n}/full"
        for n in (
            "study-map_v3",
            "study-ent_hi",
            "study-chk_v3",
            "study-sig_lowvol",
            "study-cmp_v3v4",
            "list",
        )
    ]
    return keys


@pytest.mark.parametrize("key", _fit_keys())
def test_every_card_fits_a_phone_display_area(drawn: dict, key: str) -> None:
    """F1: at 358 px every card kind, on its heaviest committed fixture, is no taller than ``PHONE_BUDGET``.

    Seed: HEAD's card scripts, ``host-adapter*.js``, ``card.css`` and ``card-study.css`` -> 17 of 36 arms red on
    both profiles: backtest 907 (level 1 off 789), compare 1,043 (off 925, eight runs 853), the live portfolio
    1,015 and positions 743, the former deep strategy fixture 816, the entries study 687; the rest fit before (the screener, the
    preflight, the other studies and strategies), and the harness and Expand arms stay green."""
    probe = drawn["out"][f"fit/{key}"]
    assert probe["height"] <= PHONE_BUDGET, (key, probe["height"])


def test_the_backtest_card_keeps_coins_costs_tried_and_leaves_the_agent_lines_to_expand(
    drawn: dict,
) -> None:
    """F1: the person's lines stay on the phone's card; the exposure, sides and basket lines (the text block's
    ``exposure:``, ``sides:``, ``basket:``) are Expand's."""
    for profile in ("full", "listed"):
        notes = drawn["out"][f"fit/backtest/{profile}"]["notes"]
        text = drawn["out"][f"fit/backtest/{profile}"]["text"]
        assert (
            f"Coins: 99 coins · {UNIVERSE}" in notes
            and f"Costs: {COSTS}" in notes
            and TRIED in notes
        ), notes
        assert EXPOSURE not in text and SIDES not in text, text
        assert "At most 98 of 99 markets" not in text and "more in Keel" not in text, text


def test_control_expand_still_draws_the_agent_lines(drawn: dict) -> None:
    text = drawn["out"]["full/backtest/listed"]["text"]
    assert EXPOSURE in text and SIDES in text and "At most 98 of 99 markets" in text, text


def test_the_phone_compare_names_each_line_once_beside_its_row(drawn: dict) -> None:
    """F1: the legend repeated every label in mono under the table; on a phone each row carries its swatch."""
    for profile in ("full", "listed"):
        text = drawn["out"][f"fit/compare/{profile}"]["text"]
        assert text.count("Taker net flow") == 1, text


# ── F3 (Q-9792): the study plan card's count line, whole on a phone ─────────────────────────────────────────────────
#
# Claude: "adapt content to narrower viewports"; ChatGPT: "function reliably … on both desktop and mobile, including
# any UI components". At 358 px the row's count line was clamped to two lines beside Open and Show steps: "2 of 2
# studies left; resets Jan 14. Planning, readin…", so the runs-without sentence never reached a phone. A level 1 plan
# now draws the count line whole, under the actions, and what does not count sits in Show steps.

ALLOWANCE = "2 of 2 studies left; resets Jan 14."
FREE_ACTIONS = "Planning, reading, saving and runs that reuse every result do not count."
WITHOUT = "This account's plan runs this Check without: Every setting, Re-picking the settings as you go, Nearby settings."
STEPS = ".rr-act[aria-expanded]"


def _plan(*, level1: bool = True) -> dict:
    """l2-312's Free plan as the SDK serves it: keel-api's allowance whole, split by the SDK with level 1 on."""
    words = {
        "card_line": "Plan · Check of Momentum long-short",
        "work": "18 runs, 1 reused, 1 doesn't apply · under a minute",
        "card_allowance": f"{ALLOWANCE} {FREE_ACTIONS}",
    }
    env = {
        "run_allowed": True,
        "plan_id": "pln_x",
        "links": {"app": f"{APP}/research/new?plan=pln_x"},
        "study": {"title": "Check of Momentum long-short", "kind_label": {"short": "Check"}},
        "words": words,
        "steps": [
            {"id": "base", "label": "The backtest", "runnable": True, "to_run": 2},
            {"id": "grid", "label": "Every setting", "runnable": False,
             "locked": {"words": "not included in this account's plan."}},
        ],
        "view": {"kind": "study", "mode": "plan", "size": "receipt"},
    }  # fmt: skip
    if level1:
        from keel.tools.outcomes.research_plan import split_free_actions

        words["card_runs_without"] = WITHOUT
        env = split_free_actions(env)
    return env


def _f3_cases(cards: dict[str, pathlib.Path]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for width in (720, PHONE):
        for name, level1 in (("plan", True), ("plan-off", False)):
            result = _result(_plan(level1=level1), WITHOUT if level1 else "")
            out[f"{name}/{width}"] = {
                "card": str(cards["study-full"]),
                "width": width,
                "result": result,
            }
            out[f"{name}-steps/{width}"] = {
                "card": str(cards["study-full"]),
                "width": width,
                "result": result,
                "click": STEPS,
            }
    return out


EXTRA_CASES.append(_f3_cases)


@pytest.mark.parametrize("width", [720, PHONE])
def test_f3_a_level1_plan_draws_its_count_line_whole(drawn: dict, width: int) -> None:
    """The count line and the runs-without sentence, uncut, the full width under the actions on a phone; what does
    not count is not in the closed row.

    Seeds (2026-12-16, each reversed and the bytes checked): HEAD's ``card-study.js``, ``card-study.css`` and
    ``host-adapter.js`` -> the 358 arm red (cut beside the actions) and both Show steps arms red, 3 of 6; the SDK's
    ``split_free_actions`` made a no-op -> all five F3 arms red (the closed row says what does not count). The level 1
    off control stays green through both."""
    probe = drawn["out"][f"plan/{width}"]
    assert probe["provenance"] == f"{ALLOWANCE} {WITHOUT}", probe["provenance"]
    assert probe["provClipped"] is False, probe
    assert FREE_ACTIONS not in probe["text"], probe["text"]
    if width == PHONE:
        assert probe["actsOwnLine"] is True, probe


@pytest.mark.parametrize("width", [720, PHONE])
def test_f3_what_does_not_count_is_in_show_steps(drawn: dict, width: int) -> None:
    probe = drawn["out"][f"plan-steps/{width}"]
    assert FREE_ACTIONS in probe["text"] and "Every setting" in probe["text"], probe["text"]
    assert probe["provenance"] == f"{ALLOWANCE} {WITHOUT}", probe["provenance"]


def test_control_f3_a_level1_off_plan_row_draws_as_today(drawn: dict) -> None:
    """QD-86: with level 1 off the row is today's: the whole served allowance on the count line, the actions beside
    it on a phone, nothing added to Show steps."""
    for width in (720, PHONE):
        probe = drawn["out"][f"plan-off/{width}"]
        assert probe["provenance"] == f"{ALLOWANCE} {FREE_ACTIONS}", probe["provenance"]
        assert drawn["out"][f"plan-off-steps/{width}"]["text"].count(FREE_ACTIONS) == 1
    assert drawn["out"][f"plan-off/{PHONE}"]["actsOwnLine"] is False


def test_f3_the_split_reads_keel_api_s_own_sentence() -> None:
    """``FREE_ACTIONS_WORDS`` is a copy of keel-api's ``research.words._FREE_ACTIONS`` (its one owner): read from the
    source, so a rewording there reds here instead of leaving the sentence on the count line unsplit."""
    from keel.tools.outcomes.research_plan import FREE_ACTIONS_WORDS, split_free_actions

    words_py = HERE.parents[3] / "libs" / "research" / "words.py"
    found = re.search(r'^_FREE_ACTIONS = "([^"]+)"$', words_py.read_text(encoding="utf-8"), re.M)
    assert found, words_py
    assert FREE_ACTIONS_WORDS == found.group(1) == FREE_ACTIONS
    # The unlimited account's line ends with it too; any other allowance is left as served.
    unlimited = {
        "words": {"card_allowance": f"This account has no limit on studies. {FREE_ACTIONS}"}
    }
    assert split_free_actions(unlimited)["words"] == {
        "card_allowance": "This account has no limit on studies.",
        "card_free_actions": FREE_ACTIONS,
    }
    other = {"words": {"card_allowance": "2 of 2 studies left; resets Jan 14."}}
    assert split_free_actions(other) is other


# ── F4 (Q-9793): a refusal card draws a person's line, never the agent's message ─────────────────────────────────────
#
# Claude §5A ("helpful feedback rather than generic error messages") and the founder's rule (cards are for the
# person) met in one row: l2-308's refused plan drew "A map needs axes: 1 to 3 settings to vary, each
# SettingAxis(address, [values], name=…) …", the agent's call shape. Level 1 serves ``detail.card_words`` (the person's
# line by the refusal's cause, ``keel.tools.outcomes._card_words``) on every card tool's refusal, and every error line
# draws it. With level 1 off a refusal carries no cause and draws as today (QD-86).

#: Code shapes no card's words may carry: a call, a bracketed list, a snake_case field, an id, a backtick.
CODE_SHAPES = (
    (re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\("), "a call"),
    (re.compile(r"\[[^\]\n]*\]"), "brackets"),
    (re.compile(r"\b[a-z][a-z0-9]*_[a-z0-9_]+\b"), "snake_case"),
    (re.compile(r"\b(?:btr|str|dep|pln|cmt|stu|acc|org|res|shr)_[0-9a-z]{6,}\b"), "an id"),
    (re.compile(r"`"), "a backtick"),
)
AXES_MESSAGE = (
    "A map needs axes: 1 to 3 settings to vary, each SettingAxis(address, [values], name=…) with an address copied "
    "from the strategy's list of settings."
)
BT_MESSAGE = "Cannot backtest — start_date 2026-09-01 is after end_date 2026-08-01."
CMP_MESSAGE = "Cannot compare — run_ids needs 2 to 8 ids; got ['btr_01m9wnyjc73f4p1jvwyhfax70w']."
STRAT_MESSAGE = "Strategy str_01m9x4a0245q70wtzceryawhft@9 was not found; keel_strategy_search(query=…) lists them."


def code_shapes(text: str) -> list[tuple[str, str]]:
    return [
        (what, m.group(0)) for pattern, what in CODE_SHAPES for m in pattern.finditer(text or "")
    ]


def _refusal(code: str, message: str, cause: str | None, link: str | None = None) -> dict:
    env: dict = {"code": code, "message": message, "detail": {"code": code}, "retryable": False}
    if link:
        env["detail"]["links"] = {"app": link}
    if cause:
        from keel.tools.outcomes._card_words import refusal_card_words

        env = refusal_card_words({**env, "cause": cause})
    return env


#: (case name, card kind, code, message, cause)
F4_REFUSALS = (
    ("axes", "study", "usage_error", AXES_MESSAGE, "invalid_input"),
    ("bt-refused", "backtest", "invalid_input", BT_MESSAGE, "invalid_input"),
    ("cmp-refused", "compare", "usage_error", CMP_MESSAGE, "invalid_input"),
    ("strat-missing", "strategy", "not_found", STRAT_MESSAGE, "not_found"),
)


def _f4_cases(cards: dict[str, pathlib.Path]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for width in (720, PHONE):
        for name, kind, code, message, cause in F4_REFUSALS:
            profile = "full" if kind == "study" else "listed"
            for suffix, level1 in (("", True), ("-off", False)):
                env = _refusal(
                    code,
                    message,
                    cause if level1 else None,
                    f"{APP}/research" if kind == "study" else None,
                )
                out[f"{name}{suffix}/{width}"] = {
                    "card": str(cards[f"{kind}-{profile}"]),
                    "width": width,
                    "result": {**_result(env, message), "isError": True},
                }
    return out


EXTRA_CASES.append(_f4_cases)


def test_f4_the_card_words_cover_every_cause_and_carry_no_code() -> None:
    from keel.errors import REFUSAL_CAUSES
    from keel.tools.outcomes._card_words import REFUSAL_CARD_FALLBACK, REFUSAL_CARD_WORDS

    assert set(REFUSAL_CARD_WORDS) == set(REFUSAL_CAUSES)
    for cause, words in [*REFUSAL_CARD_WORDS.items(), ("fallback", REFUSAL_CARD_FALLBACK)]:
        assert not code_shapes(words), (cause, words)
        assert not re.search(r"\b(Free|Starter|Trader|Quant|Pro)\b", words), (cause, words)


@pytest.mark.parametrize("name", [r[0] for r in F4_REFUSALS])
@pytest.mark.parametrize("width", [720, PHONE])
def test_f4_a_level1_refusal_draws_the_person_line(drawn: dict, name: str, width: int) -> None:
    """Every card that draws a refusal draws ``detail.card_words``; no code shape is in its words.

    Seeds (2026-12-16, reversed, bytes checked): HEAD's card scripts and adapters -> 6 of 8 red, the backtest,
    compare and strategy arms at both widths (each drew the agent's message; the study card already drew served card
    words); ``refusal_card_words`` returning the envelope unchanged -> all 8 red and the adapter arm. The level 1 off
    control and the words arm stay green through both."""
    from keel.tools.outcomes._card_words import REFUSAL_CARD_WORDS

    cause = dict((r[0], r[4]) for r in F4_REFUSALS)[name]
    probe = drawn["out"][f"{name}/{width}"]
    words = probe["words"]
    assert REFUSAL_CARD_WORDS[cause] in words, (name, words)
    assert not code_shapes(words), (name, code_shapes(words), words)


def test_control_f4_a_level1_off_refusal_draws_as_today(drawn: dict) -> None:
    """QD-86: with level 1 off (no ``cause``) each card draws today's line, the message's code shapes included."""
    for width in (720, PHONE):
        for name, _kind, _code, message, _cause in F4_REFUSALS:
            words = drawn["out"][f"{name}-off/{width}"]["words"]
            assert code_shapes(words), (name, words)


def test_f4_the_adapter_serves_the_line_and_keeps_the_text(monkeypatch) -> None:
    """Through the real MCP adapter: a card tool's level 1 refusal gains ``detail.card_words`` in structuredContent,
    the text block keeps the agent's message whole, and a refusal with no cause (level 1 off) is unchanged."""
    from keel.tools.outcomes._mcp_adapter import view_tool_result

    on = {
        "code": "usage_error",
        "message": AXES_MESSAGE,
        "suggested_next_action": {"tool": None, "args": {}},
        "detail": {"code": "usage_error"},
        "cause": "invalid_input",
    }
    result = view_tool_result(json.dumps(on), "keel_research_plan")
    assert result.structured_content["detail"]["card_words"].startswith("This can't run as asked")
    assert AXES_MESSAGE in result.content[0].text
    off = {k: v for k, v in on.items() if k != "cause"}
    assert (
        "card_words"
        not in view_tool_result(json.dumps(off), "keel_research_plan").structured_content["detail"]
    )
    # A server's own card words win; a tool with no card is left alone.
    served = {**on, "detail": {"code": "usage_error", "card_words": "Not ready yet."}}
    assert view_tool_result(json.dumps(served), "keel_research_plan").structured_content["detail"][
        "card_words"
    ] == ("Not ready yet.")
    assert (
        "card_words"
        not in view_tool_result(json.dumps(on), "keel_feedback").structured_content["detail"]
    )


# ── Q-9802: a varied run's label is words, never config ─────────────────────────────────────────────────────────────
#
# The claude.ai host walk drew a compare card's run labels as raw config: `v1 varied · Weights (forecast combiner):
# {"carry": 0.3, "momentum": 0.7} → {"carry": 0, "momentum": 1}`. The words are keel-api's (``services/variations.py``
# ``change_words``, pinned by ``services/keel-api/tests/test_variation_change_words.py``); the card draws them as
# served. These labels are exactly what keel-api now writes, and what it wrote before.

VARIED_LABELS = [
    "v1",
    "v1 varied · Weights (forecast combiner): carry 0.3 → 0, momentum 0.7 → 1",
    "v1 varied · Weights (forecast combiner): carry 0.3 → 1, momentum 0.7 → 0",
]
VARIED_LABELS_JSON = [
    "v1",
    'v1 varied · Weights (forecast combiner): {"carry": 0.3, "momentum": 0.7} → {"carry": 0, "momentum": 1}',
    'v1 varied · Weights (forecast combiner): {"carry": 0.3, "momentum": 0.7} → {"carry": 1, "momentum": 0}',
]


def _compare_varied(labels: list[str]) -> dict:
    env = _fixture("compare_4.envelope.json")
    env["view"]["runs"] = env["view"]["runs"][:3]
    for run, label in zip(env["view"]["runs"], labels):
        run["label"] = label
    return env


def _varied_cases(cards: dict[str, pathlib.Path]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for width in (720, PHONE):
        for profile in ("full", "listed"):
            for name, labels in (("varied", VARIED_LABELS), ("varied-json", VARIED_LABELS_JSON)):
                out[f"{name}/{profile}/{width}"] = {
                    "card": str(cards[f"compare-{profile}"]),
                    "width": width,
                    "modes": ["inline", "fullscreen"],
                    "result": _result(_compare_varied(labels)),
                }
    return out


EXTRA_CASES.append(_varied_cases)


def test_q9802_a_varied_compare_card_draws_no_code(drawn: dict) -> None:
    """Seen red first (2026-12-16): the same arm over the labels keel-api stored before Q-9802 (``varied-json``, kept
    below as the control that the scan discriminates) finds braces and quotes at both widths on both profiles."""
    for width in (720, PHONE):
        for profile in ("full", "listed"):
            text = drawn["out"][f"varied/{profile}/{width}"]["text"]
            assert "carry 0.3" in text, text  # not vacuous: the varied label is drawn
            assert not code_shapes(text) and not re.search(r'[{}"]', text), (
                profile,
                width,
                code_shapes(text),
            )
            stored = drawn["out"][f"varied-json/{profile}/{width}"]["text"]
            assert re.search(r'[{}"]', stored), (profile, width)


# ── F6 (Q-9791): no card names a plan (founder QD-104) ──────────────────────────────────────────────────────────────
#
# ChatGPT §5.1: "Plugins must not display subscription plans, initiate new subscriptions, or promote upgrades." The
# paper start card drew "Last paper slot in use (1 of 1). Trader, Quant and Pro run more."; the plan-limit card drew
# "Backtests: 50 of 50 used on Free" and "Trader and Pro include more. Plans are changed in the Keel web app."; the
# screener's limit row drew the agent's message, plans and all. Every account, both hosts (the card bytes are shared).
# The agent still reads every plan word in ``message`` and ``talking_points``.

PLAN_NAMES = re.compile(r"\b(Free|Starter|Trader|Quant|Pro)\b")
LAST_SLOT_BLOCK = {"unit": "paper_strategies_max", "limit": 1, "used": 1, "remaining": 0,
                   "more_plans": ["Trader", "Quant", "Pro"]}  # fmt: skip
LAST_SLOT_NOTICE = "Last paper slot in use (1 of 1). Trader, Quant and Pro run more."


def _paper_start() -> dict:
    return {
        "deployment_id": "dep_x",
        "action": "start",
        "simulated_capital": 10000,
        "hero_url": f"{APP}/paper/dep_x?tab=overview",
        "render": {"paper": {"name": "Momentum long-short", "version": "v4", "state": "PAPER",
                             "capital": 10000, "next_run": "16 Dec 2026 at 00:00 UTC", "clock": "1d"}},
        "quota": [dict(LAST_SLOT_BLOCK)],
        "quota_notice": LAST_SLOT_NOTICE,
    }  # fmt: skip


def _quota_403(unit: str, label: str, limit: int, **extra: object) -> str:
    return json.dumps(
        {
            "title": "Forbidden",
            "status": 403,
            "detail": "Insufficient entitlements",
            "code": extra.pop("code", "quota_exhausted"),
            "quota": {"kind": "insufficient", "unit": unit, "label": label, "limit": limit, "used": limit,
                      "remaining": 0, "plan": "free", "plan_name": "Free",
                      "higher_plans": [{"plan": "trader", "name": "Trader"}, {"plan": "pro", "name": "Pro"}],
                      **extra},
        }
    )  # fmt: skip


def _wall(body: str, tool: str) -> tuple[dict, str]:
    """The structuredContent a host hands the card for a plan wall on ``tool``, through the real SDK path (the 403,
    ``maybe_quota_handoff`` where the tool turns it into a handoff, ``view_tool_result``), and its text block."""
    from keel.errors import translate_http_error
    from keel.tools.outcomes._handoff import maybe_quota_handoff
    from keel.tools.outcomes._mcp_adapter import view_tool_result

    mp = pytest.MonkeyPatch()
    try:
        mp.setattr("keel.tools.outcomes._handoff._is_anon_session", lambda: False)
        err = translate_http_error(403, body)
        handoff = None
        if tool != "keel_screener_run":
            handoff = maybe_quota_handoff(
                err, blocked_action=tool, retry_call={"tool": tool, "args": {}}
            )
        env = (handoff or err).to_envelope()
        result = view_tool_result(json.dumps(env), tool)
    finally:
        mp.undo()
    return result.structured_content, result.content[0].text


#: (case, card, tool, 403 body, the card's plan-free headline)
F6_WALLS = (
    ("wall-backtest", "backtest", "keel_backtest_run",
     _quota_403("backtest_runs", "backtests", 50, period="weekly", reset_epoch=1790553600),
     "Backtests: 50 of 50 used on this plan"),
    ("wall-paper", "live", "keel_paper_deploy",
     _quota_403("paper_strategies_max", "paper strategies", 1, code="quota_cap_reached"),
     "Paper strategies: 1 of 1 running on this plan"),
    ("wall-screens", "screener", "keel_screener_run",
     _quota_403("screeners_max", "screens", 3, code="quota_cap_reached"),
     "Screens: 3 of 3 on this plan"),
)  # fmt: skip


def _f6_cases(cards: dict[str, pathlib.Path]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for width in (720, PHONE):
        for profile in ("full", "listed"):
            out[f"paper-slot/{profile}/{width}"] = {
                "card": str(cards[f"live-paper-{profile}"]),
                "width": width,
                "result": _result(_paper_start(), LAST_SLOT_NOTICE),
            }
        for name, kind, tool, body, _headline in F6_WALLS:
            structured, text = _wall(body, tool)
            profile = "full" if kind == "screener" else "listed"
            card = f"live-paper-{profile}" if kind == "live" else f"{kind}-{profile}"
            out[f"{name}/{width}"] = {
                "card": str(cards[card]),
                "width": width,
                "result": _result(structured, text),
            }
    return out


EXTRA_CASES.append(_f6_cases)


def test_f6_no_card_names_a_plan(drawn: dict) -> None:
    """Every card this module draws, every kind and state, both profiles, both widths: no plan name in what it draws.

    Seed (2026-12-16, reversed, bytes checked): HEAD's ``card-live-paper.js``, adapters, ``card-screener.js``,
    ``_handoff.py``, ``_card_words.py`` and ``_mcp_adapter.py`` -> red on the paper slot arms ("Trader, Quant and Pro
    run more."), the backtest and paper walls ("on Free", "Trader and Pro include more.") and the screens wall."""
    named = {
        key: PLAN_NAMES.findall(probe["text"])
        for key, probe in drawn["out"].items()
        if PLAN_NAMES.search(probe["text"])
    }
    assert len(drawn["out"]) > 60, len(
        drawn["out"]
    )  # not vacuous: every kind and the walls were drawn
    assert named == {}, named


def test_f6_the_paper_slot_line_is_the_fact(drawn: dict) -> None:
    for width in (720, PHONE):
        for profile in ("full", "listed"):
            notes = drawn["out"][f"paper-slot/{profile}/{width}"]["notes"]
            assert "Last paper slot in use (1 of 1)." in notes, notes


@pytest.mark.parametrize("wall", F6_WALLS, ids=[w[0] for w in F6_WALLS])
def test_f6_a_wall_keeps_its_numbers_and_the_agent_keeps_the_plans(
    drawn: dict, wall: tuple
) -> None:
    """The card says the person's numbers on "this plan"; the text and ``message`` still name the plans."""
    name, _kind, tool, body, headline = wall
    for width in (720, PHONE):
        assert headline in drawn["out"][f"{name}/{width}"]["words"], drawn["out"][
            f"{name}/{width}"
        ]["words"]
    structured, text = _wall(body, tool)
    assert "Free" in structured["message"] and "Trader" in structured["message"], structured[
        "message"
    ]
    assert "Trader" in text
    assert not PLAN_NAMES.search(json.dumps(structured["limit_view"])), structured["limit_view"]


# ── F5 and F14 (Q-9794): Read together as labelled numbers; "versions", the person's word ───────────────────────────
#
# W41's read together drew the agent's sentence: "What-if at the given weights, over the 343 days every member has
# (2026-01-06 to 2026-12-14): return -19.72%, volatility 20.97%, Sharpe -1.01, max drawdown -22.69%." (ISO dates, a
# hyphen for minus). The card now draws the set's own numbers under their names and its window in the card's dates;
# the sentence stays the agent's. Every number drawn is in that sentence. Read together is level 1 only.

TOGETHER_LINE = (
    "What-if at the given weights, over the 343 days every member has (2026-01-06 to 2026-12-14): return -19.72%, "
    "volatility 20.97%, Sharpe -1.01, max drawdown -22.69%."
)
TOGETHER_SET = {"kind": "what_if", "members": 4, "total_return": -0.19724076565679116, "vol": 0.2096608357995884,
                "sharpe": -1.0097044886839577, "max_drawdown": -0.22692975197568266, "days": 343,
                "first_day": "2026-01-06", "last_day": "2026-12-14"}  # fmt: skip


def _together(*, with_set: bool = True) -> dict:
    together: dict = {"kind": "what_if"}
    if with_set:
        together["set"] = dict(TOGETHER_SET)
    return {
        "mode": "together",
        "together": together,
        "summary_text": TOGETHER_LINE,
        "lines": [TOGETHER_LINE],
    }


def _f5_cases(cards: dict[str, pathlib.Path]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for width in (720, PHONE):
        for profile in ("full", "listed"):
            for name, with_set in (("together", True), ("together-noset", False)):
                out[f"{name}/{profile}/{width}"] = {
                    "card": str(cards[f"compare-{profile}"]),
                    "width": width,
                    "result": _result(_together(with_set=with_set), TOGETHER_LINE),
                }
    return out


EXTRA_CASES.append(_f5_cases)


@pytest.mark.parametrize("profile", ["full", "listed"])
@pytest.mark.parametrize("width", [720, PHONE])
def test_f5_read_together_draws_labelled_numbers_and_the_card_s_dates(
    drawn: dict, profile: str, width: int
) -> None:
    """Seed (2026-12-16, reversed, bytes checked): HEAD's ``card-compare.js`` and ``card-compare-listed.js`` -> all
    four arms red (the agent's sentence, ISO dates and hyphen minus); the no-set control stays green."""
    probe = drawn["out"][f"together/{profile}/{width}"]
    assert probe["numLabels"] == ["Return", "Volatility", "Sharpe", "Max drawdown"], probe
    assert probe["numValues"] == ["−19.72%", "20.97%", "−1.01", "−22.69%"], probe
    assert all(probe["labelsShown"]) and probe["numsShown"], probe
    # Laid out, not run together ("Return−19.72%Volatility20.97%…" in the first L3E stills): name over number.
    assert probe["numsColumn"] == [True] * 4, probe["numsColumn"]
    words = probe["errLine"]
    assert "Jan 6 – Dec 14, 2026 · 343 days · what-if at the given weights" in words, words
    assert not re.search(r"\d{4}-\d{2}-\d{2}|(?<![\w])-\d", words), words
    for value in probe["numValues"]:  # the card rule: every number drawn is in what the model reads
        assert value.replace("−", "-") in TOGETHER_LINE, value


def test_control_f5_an_answer_without_the_set_block_draws_its_sentence(drawn: dict) -> None:
    for width in (720, PHONE):
        for profile in ("full", "listed"):
            assert TOGETHER_LINE in drawn["out"][f"together-noset/{profile}/{width}"]["errLine"]


def test_f14_the_tried_sentence_says_versions() -> None:
    """keel-api's served sentence (``research.ledger.tried_sentence``, ``research.words.tried_sentence_words``) is
    drawn on the backtest and compare cards as served; it says "versions", the product's word for a tried config
    (the deflated Sharpe's "388 versions tried"). Read from source: the SDK venv does not import ``libs/research``.
    Seed: either source's "version"/"versions" back to "config"/"configs" -> red."""
    root = HERE.parents[3] / "libs" / "research"
    for name in ("ledger.py", "words.py"):
        src = (root / name).read_text(encoding="utf-8")
        assert "'version' if n == 1 else 'versions'" in src, name
        assert "'config' if n == 1" not in src and "No configs tried" not in src, name


# ── F9 (Q-9795): nothing measured is one line, never "Unavailable · unavailable" tiles ──────────────────────────────
#
# Card audit F9 and the founder's ChatGPT host walk (2026-12-16, "all the unavailable, not good",
# `level-3-stills/hosts/chatgpt/chatgpt-5-live-card.jpg`): a day-old book's live card drew three tiles reading
# "Unavailable · unavailable" under "MAIN PERPS PROFIT", "MAIN PERPS RETURN" and "ACCOUNT NAV RETURN", then "Measured
# results · unavailable" and "No measured history is currently available."; the all-books card of an account with one
# paper book and no real-money book drew the same three real-money tiles above the paper table and its one real number.
# Every account (level 1 on or off): the doubled word breaks no listing rule but reads as a broken card on both hosts.

DOUBLED = re.compile(r"\b(\w+) · \1\b", re.I)
NOTHING = {
    "pnl": None,
    "quality": "unavailable",
    "return_pct": None,
    "return_quality": "unavailable",
}


def _report(
    kind: str, *, reasons: list[str], perps: dict | None = None, nav: float | None = None
) -> dict:
    return {"contract_version": "account_performance.v1", "scope": {"kind": kind}, "reason_codes": reasons,
            "return_quality": "estimated" if nav is not None else "unavailable", "exact_twr_pct": None,
            "estimated_return_pct": nav, "performance_quality": "estimated" if nav is not None else "unavailable",
            "perps_performance": perps or dict(NOTHING), "points": []}  # fmt: skip


def _book(
    *, level1: bool = True, paper: bool = True, perps: dict | None = None, nav: float | None = None
) -> dict:
    """J11's day-old paper book (``paper``), or a real-money one, as the monitor's overview serves it."""
    env: dict = {
        "view": "overview",
        "hero_url": f"{APP}/{'paper' if paper else 'live'}/dep_x?tab=overview",
        "data": {"name": "Momentum long-short", "status": "Paper" if paper else "Live", "deployed_version_string": "v4",
                 "deployed_at": "2026-12-15 16:20:34+00:00", "next_run_at": "2026-12-16T00:00:00Z",
                 "venue": {"code": "PAPER" if paper else "HL", "capital_class": "practice" if paper else "real"}},
        "stats": _report("account", reasons=["reporting_membership_unavailable"], perps=perps, nav=nav),
        "next_run": {"at": "2026-12-16T00:00:00Z", "text": "Next run: 16 Dec 2026 at 00:00 UTC."},
        "freshness": {"source": "keel_backend_records", "mode": "recorded_state"},
    }  # fmt: skip
    if paper:
        env["graduation"] = {"carry_over": {"simulated_capital": "10000"}}
    if level1 and paper:
        env["book"] = {"deployment_id": "dep_x", "status": "RUNNING"}
    return env


def _all_books(*, level1: bool = True) -> dict:
    """l2-298's all-books answer for an account with one paper book and no real-money book (keel-api's portfolio
    report over ``empty_scope``), as the founder's ChatGPT walk drew it."""
    env: dict = {
        "view": "portfolio",
        "hero_url": f"{APP}/paper",
        "paper_label": "Paper (simulated)",
        "paper": {"capital_class": "practice", "total_account_value": 9991.61, "active_count": 1, "total_count": 1,
                  "deployments": [{"deployment_id": "dep_x", "name": "Momentum + Funding Strategy on Hyperliquid",
                                   "status": "Paper", "deployed_version_string": "v2", "total_pnl": 0.0,
                                   "book_return": {"starting_capital": 10000.0, "account_value": 9991.61,
                                                   "pnl_including_open": -8.39, "return_pct_including_open": -0.084}}],
                  "included": ["book_return"]},
        "data": _report("portfolio", reasons=["empty_scope"]),
        "freshness": {"source": "keel_backend_records", "mode": "recorded_state"},
    }  # fmt: skip
    if level1:
        env["portfolio_note"] = (
            "No live account: every book here is a paper book (simulated), listed under `paper` first; the live totals "
            "below are empty."
        )
    return env


#: R10A item 4: ``live_monitor.first_measure_block`` for ``_book()``'s row and next run, as the answer serves it.
_FIRST_MEASURE = {
    "at": "2026-12-16T00:00:00Z",
    "when": "16 Dec 2026 at 00:00 UTC",
    "text": (
        "First record against Keel's run of this version after 16 Dec 2026 at 00:00 UTC: the first bar after the "
        "book's start closes then (its next run), and its record is written the night after. Its P&L including open "
        "positions is measured before that, from its first marked account value."
    ),
}


#: D-09: ``_paper_pnl.pnl_measure`` as the monitor serves it, before and after a mark since the book's start, and a
#: paper book's legacy stats (Q-9167: a paper run's own stats compute on read; ``net_pnl`` leaves open positions out).
_D09_UNMEASURED = {
    "measured": False,
    "label": "P&L incl. open positions",
    "text": "P&L incl. open positions: not yet measured.",
    "card": "Not yet measured · first measure with its first fills",
}
_D09_MEASURED = {
    "measured": True,
    "label": "P&L incl. open positions",
    "pnl_including_open": -9.74,
    "return_pct_including_open": -0.0974,
    "as_of": "2026-12-15T22:16:38Z",
    "text": "P&L incl. open positions: -$9.74 (-0.10%), as of 15 Dec 2026 at 22:16 UTC, simulated.",
}
_D09_STATS = {
    "net_pnl": -7.31,
    "today_pnl": -1.11,
    "max_drawdown_pct": 0.1,
    "total_return_pct": -0.1,
    "sharpe": None,
}


def _d09_rows() -> dict:
    """Two books of one all-books answer: one marked since its start (-$8.39), one whose only value is its start
    ($0.00, `measured` false)."""
    env = _all_books()
    rows = env["paper"]["deployments"]
    rows[0]["book_return"]["measured"] = True
    rows.append({"deployment_id": "dep_y", "name": "Funding carry", "status": "Paper", "deployed_version_string": "v1",
                 "total_pnl": 0.0, "book_return": {"starting_capital": 10000.0, "account_value": 10000.0,
                                                   "pnl_including_open": 0.0, "return_pct_including_open": 0.0,
                                                   "measured": False}})  # fmt: skip
    return env


def _d09_receipt(first_trade: str) -> dict:
    """``keel_paper_deploy``'s answer with its card facts (``render.paper``), as the SDK builds them at level 1."""
    return {
        "deployment_id": "dep_x",
        "status": "Paper",
        "simulated_capital": 10000,
        "venue": {"code": "PAPER", "capital_class": "practice"},
        "render": {"paper": {"name": "Funding carry", "version": "v1", "state": "Paper", "clock": "1d",
                             "next_run": "17 Dec 2026 at 00:00 UTC", "capital": 10000, "first_trade": first_trade}},
    }  # fmt: skip


#: (case, card, envelope, text the model reads)
def _f9_cases(cards: dict[str, pathlib.Path]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    arms = {
        "young": ("live-paper", _book()),
        "young-off": ("live-paper", _book(level1=False)),
        # R10A item 4: the answer serves when the first measure can land (level 1); the card says it
        "young-first": ("live-paper", {**_book(), "first_measure": _FIRST_MEASURE}),
        "young-live": ("live", _book(paper=False)),
        "all-books": ("live-paper", _all_books()),
        "all-books-off": ("live-paper", _all_books(level1=False)),
        # A live card without the paper fragment never leaves the block out (it could not draw the paper books).
        "all-books-nostamp": ("live", _all_books()),
        "measured": ("live-paper", _book(perps={"pnl": 12.5, "quality": "estimated", "return_pct": 0.42,
                                                "return_quality": "estimated"}, nav=0.4)),
        "measured-part": ("live-paper", _book(perps={"pnl": 12.5, "quality": "estimated", "return_pct": None,
                                                     "return_quality": "unavailable"}, nav=0.4)),
        # D-09: the paper P&L rule served as `pnl` (legacy stats, Q-9167) and on the rows (`book_return.measured`)
        "d09-unmeasured": ("live-paper", {**_book(), "stats": _D09_STATS, "pnl": _D09_UNMEASURED}),
        "d09-unmeasured-typed": ("live-paper", {**_book(), "pnl": _D09_UNMEASURED, "first_measure": _FIRST_MEASURE}),
        "d09-measured": ("live-paper", {**_book(), "stats": _D09_STATS, "pnl": _D09_MEASURED}),
        "d09-rows": ("live-paper", _d09_rows()),
        # D-09: a paper start's receipt, now (keel-api's default) and waiting for its next scheduled run
        "d09-start-now": ("live-paper", _d09_receipt("now")),
        "d09-start-next": ("live-paper", _d09_receipt("next_scheduled_run")),
    }  # fmt: skip
    for width in (720, PHONE):
        for profile in ("full", "listed"):
            for name, (card, env) in arms.items():
                out[f"{name}/{profile}/{width}"] = {
                    "card": str(cards[f"{card}-{profile}"]),
                    "width": width,
                    "result": _result(env, json.dumps(env)),
                }
    return out


EXTRA_CASES.append(_f9_cases)

F9_WIDTHS = [(w, p) for w in (720, PHONE) for p in ("full", "listed")]


def test_f9_no_card_draws_unavailable_or_a_doubled_word(drawn: dict) -> None:
    """Every card this module draws. Seed (2026-12-16, reversed, bytes checked): HEAD's ``card-live.js`` -> red on
    every young, all-books and partly measured arm ("Unavailable · unavailable")."""
    bad = {
        key: (DOUBLED.findall(p["text"]), "Unavailable" in p["text"])
        for key, p in drawn["out"].items()
        if DOUBLED.search(p["text"]) or "Unavailable" in p["text"]
    }
    assert bad == {}, bad


@pytest.mark.parametrize(("width", "profile"), F9_WIDTHS)
def test_f9_a_young_book_is_one_line_and_what_is_known(
    drawn: dict, width: int, profile: str
) -> None:
    """A paper book (level 1 on, and off: the control draws the same) and a real-money one: "Not yet measured", then
    the starting balance (a paper book's) and the next run; no tile, no "Measured results" line."""
    for name in ("young", "young-off"):
        probe = drawn["out"][f"{name}/{profile}/{width}"]
        assert "Not yet measured · no return is recorded yet" in probe["notes"], (
            name,
            probe["notes"],
        )
        assert (
            "Starting balance\t$10,000" in probe["text"]
            and "Next run\t16 Dec 2026 at 00:00 UTC" in probe["text"]
        )
        assert "Main perps" not in probe["text"] and "Measured results" not in probe["text"], probe[
            "text"
        ]
    live = drawn["out"][f"young-live/{profile}/{width}"]
    assert "Not yet measured · no return is recorded yet" in live["notes"], live["notes"]
    assert (
        "Next run\t16 Dec 2026 at 00:00 UTC" in live["text"]
        and "Starting balance" not in live["text"]
    )


@pytest.mark.parametrize(("width", "profile"), F9_WIDTHS)
def test_r10a_a_young_book_says_when_its_first_measure_lands(
    drawn: dict, width: int, profile: str
) -> None:
    """R10A item 4: the answer serves ``first_measure`` (from the book's schedule), and the card draws "first measure
    after <when>" from it, never "no return is recorded yet"; the time it prints is the served ``when``, which the
    model reads in the same answer. The young arms above (no ``first_measure``) are the control.

    Seed (2026-12-16, reversed): ``firstMeasureLine`` returning null in ``card-live.js`` -> red at every width and
    profile; the control arms green."""
    probe = drawn["out"][f"young-first/{profile}/{width}"]
    assert "Not yet measured · first measure after 16 Dec 2026 at 00:00 UTC" in probe["notes"], (
        probe["notes"]
    )
    assert "no return is recorded yet" not in probe["text"], probe["text"]
    assert (
        _FIRST_MEASURE["when"] in _FIRST_MEASURE["text"]
    )  # every time the card prints is one the model reads
    assert "Starting balance\t$10,000" in probe["text"]


@pytest.mark.parametrize(("width", "profile"), F9_WIDTHS)
def test_d09_a_paper_book_reads_not_yet_measured_until_a_mark_then_its_pnl_including_open(
    drawn: dict, width: int, profile: str
) -> None:
    """D-09's one rule on the card: no mark since the start -> the served line, no tiles (and it wins over R10A's
    record line); a mark -> "P&L incl. open" with the served figure, never ``net_pnl`` under "Net P&L"; a row whose
    only value is its start -> "not yet measured" in its P&L column. Controls: the young arms above (no ``pnl``).

    Seed (2026-12-16, reversed by edit): ``pnlNotMeasuredLine`` returning null in ``card-live.js`` -> the two
    unmeasured arms red; ``br.measured === false`` dropped from ``bookPnlColumn`` -> the rows arm reds (its row reads $0.00)."""
    for name in ("d09-unmeasured", "d09-unmeasured-typed"):
        probe = drawn["out"][f"{name}/{profile}/{width}"]
        assert "Not yet measured · first measure with its first fills" in probe["notes"], (
            name,
            probe["notes"],
        )
        assert (
            "net p&l" not in probe["text"].lower() and "first measure after" not in probe["text"]
        ), probe["text"]
        # the waiting face (legacy stats, no fill) and the not-measured face (typed stats) both say when it runs
        assert "Next run\t16 Dec 2026 at 00:00 UTC" in probe["text"], probe["text"]
    measured = drawn["out"][f"d09-measured/{profile}/{width}"]["text"]
    # tile labels are drawn upper case (CSS), so the label is read case-blind
    assert "p&l incl. open" in measured.lower() and "9.74" in measured, measured
    assert "net p&l" not in measured.lower() and "7.31" not in measured, measured
    rows = drawn["out"][f"d09-rows/{profile}/{width}"]["text"]
    assert "8.39" in rows and "not yet measured" in rows, rows


@pytest.mark.parametrize(("width", "profile"), F9_WIDTHS)
def test_d09_a_paper_starts_receipt_says_when_its_first_run_is(
    drawn: dict, width: int, profile: str
) -> None:
    """D-09: a start that runs at once says "First run: now" with its fills simulated at live prices, the answer's
    ``first_trade.text`` shortened (Q-10720); one that waits says its first run is its next scheduled run. Seeds
    (reversed by edit): 2026-12-16, the ``START_NEXT_RUN`` branch removed from ``renderReceipt`` in
    ``card-live-paper.js`` -> the next arm reds, the now arm stays green; 2026-12-17, ``LINES.start`` back to "the
    first run is queued now" -> the now arm reds (and ``test_paper_card``'s start receipt); the pause and stop
    receipts stay green."""
    now = drawn["out"][f"d09-start-now/{profile}/{width}"]
    assert (
        "Started. First run: now, with fills simulated at live prices within about a minute."
        in now["notes"]
    ), now["notes"]
    assert "queued" not in now["text"], now["text"]
    nxt = drawn["out"][f"d09-start-next/{profile}/{width}"]
    assert (
        "Started. First run: its next scheduled run. Nothing runs or fills before it."
        in nxt["notes"]
    ), nxt["notes"]
    assert "Next run\t17 Dec 2026 at 00:00 UTC" in nxt["text"], nxt["text"]


@pytest.mark.parametrize(("width", "profile"), F9_WIDTHS)
def test_f9_an_account_with_no_real_money_book_leads_with_its_paper_books(
    drawn: dict, width: int, profile: str
):
    """No real-money tiles, no measured line: the paper section is the card's first block, its P&L the number.
    The level 1 off control (no ``portfolio_note``) draws the same."""
    for name in ("all-books", "all-books-off"):
        text = drawn["out"][f"{name}/{profile}/{width}"]["text"]
        assert (
            "Main perps" not in text and "NAV return" not in text and "Measured results" not in text
        ), text
        assert "Not yet measured" not in text, text
        body = text.split("All running strategies", 1)[-1]
        assert body.lstrip().startswith("Paper (simulated)"), body[:120]
        assert "8.39" in body, body


@pytest.mark.parametrize(("width", "profile"), F9_WIDTHS)
def test_control_f9_a_measured_book_keeps_its_tiles(drawn: dict, width: int, profile: str) -> None:
    """Values that exist stay tiles, as before (green through the seed)."""
    whole = drawn["out"][f"measured/{profile}/{width}"]["text"]
    assert (
        "12.5 USDC · estimated" in whole
        and "0.42% · estimated" in whole
        and "Measured results" in whole
    )


@pytest.mark.parametrize(("width", "profile"), F9_WIDTHS)
def test_f9_one_missing_value_is_one_line_never_a_tile(
    drawn: dict, width: int, profile: str
) -> None:
    part = drawn["out"][f"measured-part/{profile}/{width}"]
    assert "12.5 USDC · estimated" in part["text"] and "0.42%" not in part["text"]
    assert "Main perps return: not yet measured" in part["notes"], part["notes"]


# ── F8 (Q-9796): a level 1 row's link names where it opens; no raw URL in its tooltip ───────────────────────────────
#
# Claude: "Provide enough context in your UI that the destination URL shown in the modal is recognizable to the
# user." The receipt rows (a backtest run, the study plan) drew a bare "Open ↗" with the id URL as its title. A level 1
# row now says "Open run in Keel ↗" / "Open plan in Keel ↗" and carries no title; a level 1 off row is today's.


def _bt_receipt(*, level1: bool = True) -> dict:
    env = _fixture("c_bt_receipt_completed.envelope.json")
    if level1:
        env["tried"] = {"sentence": TRIED}
    return env


def _f8_cases(cards: dict[str, pathlib.Path]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for width in (720, PHONE):
        for profile in ("full", "listed"):
            for name, level1 in (("bt-receipt", True), ("bt-receipt-off", False)):
                out[f"{name}/{profile}/{width}"] = {
                    "card": str(cards[f"backtest-{profile}"]),
                    "width": width,
                    "result": _result(_bt_receipt(level1=level1)),
                }
    return out


EXTRA_CASES.append(_f8_cases)


@pytest.mark.parametrize(("width", "profile"), F9_WIDTHS)
def test_f8_a_level1_row_names_its_destination(drawn: dict, width: int, profile: str) -> None:
    """Seed (2026-12-16, reversed, bytes checked): HEAD's adapters, ``card-backtest.js`` and ``card-study.js`` -> the
    run and plan arms red ("Open ↗", the URL as title); the level 1 off control green."""
    run = drawn["out"][f"bt-receipt/{profile}/{width}"]
    # Below 480 px the one-line row keeps "Open ↗" (its labelled numbers need the width; the link's aria-label names
    # the destination); from 480 px it says where it opens. No width puts the URL in a tooltip.
    text = "Open ↗" if width == PHONE else "Open run in Keel ↗"
    named = [a for a in run["links"] if a["text"] == text]
    assert named and all(a["title"] is None for a in named), run["links"]
    assert run["numsShown"] and run["rowOverflow"] in (0, None), run
    plan = drawn["out"][f"plan/{width}"]
    assert [a["text"] for a in plan["links"]] == ["Open plan in Keel ↗"], plan["links"]
    assert all(a["title"] is None for a in plan["links"]), plan["links"]


def test_control_f8_a_level1_off_row_is_as_today(drawn: dict) -> None:
    for width in (720, PHONE):
        for profile in ("full", "listed"):
            links = drawn["out"][f"bt-receipt-off/{profile}/{width}"]["links"]
            assert any(a["text"] == "Open ↗" and a["title"] for a in links), links
        plan = drawn["out"][f"plan-off/{width}"]["links"]
        assert [a["text"] for a in plan] == ["Open ↗"] and plan[0]["title"], plan


@pytest.mark.parametrize(("width", "profile"), F9_WIDTHS)
def test_f9_a_card_without_the_paper_fragment_still_says_what_is_not_measured(
    drawn: dict, width: int, profile: str
):
    """Seen in the L3E stills (a paper answer drawn on the listed card without the paper fragment): the all-books card
    drew its header and nothing else. The no-real-book rule holds only where ``card-live-paper.js`` draws the paper
    section (``H.drawsPaperSection``). Seed: the guard taken out -> red at every width and profile."""
    probe = drawn["out"][f"all-books-nostamp/{profile}/{width}"]
    assert "Not yet measured · no return is recorded yet" in probe["notes"], probe["notes"]
