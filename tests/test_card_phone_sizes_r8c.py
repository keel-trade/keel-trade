"""Round 8 lane R8C item 1: every card kind works at every phone width (QD-111).

Founder (2026-12-16): "skip the phone, you just have render cards on diff phone sizes and make sure works ok". So
every card kind, on its heaviest and its most common answers, is drawn in real Chromium at the six phone widths
people hold (320, 360, 375, 390, 414 and 430 px), both server profiles (``full``, the local server; ``listed``, the
hosted connector), level 1 on and off, through ``fixtures/cards/c_card_phone_check.mjs``. Light theme in Claude's
dialect at every width; the dark theme and ChatGPT's dialect at the narrowest and widest (the stills run draws every
look, ``level-3-stills/cards-phone/``).

What "works" means, from both hosts' rules (Claude: "Make every tap target at least 44pt, and adapt content to
narrower viewports without horizontal scrolling"; "Design for variable widths, from a 320pt minimum"; ChatGPT:
"function reliably … on both desktop and mobile, including any UI components"; "No nested scrolling"):

* the card is drawn at the width it was given, and nothing scrolls sideways, inside it or outside it;
* nothing is drawn past the card's edge, no text is cut without an ellipsis, no two runs of text overlap (HTML and
  chart text alike);
* every control on a level 1 card is at least 44 px tall (a level 1 off card keeps today's sizes, as the F12 ruling
  keeps the study tabs: ``LEVEL1_OFF_SMALL_TAPS`` names each one, so a new one is red);
* no page error.

A level 1 card here carries ``_meta["keel/card"]["level1"]``, as the SDK serves it with level 1 on (R8C item 7).

SEEDS: see each arm's docstring.
"""

from __future__ import annotations

import pathlib

import pytest

from tests._card_draw_r8c import PROFILES, build_cards, require_browser, run_check, with_level1
from tests.test_card_hosts_l3e import (
    APP,
    AXES_MESSAGE,
    BT_MESSAGE,
    CMP_MESSAGE,
    F6_WALLS,
    STRAT_MESSAGE,
    _all_books,
    _book,
    _bt_receipt,
    _bt_worst,
    _compare_worst,
    _fixture,
    _paper_start,
    _plan,
    _refusal,
    _result,
    _study,
    _together,
    _wall,
)
from tests.test_card_level1_r8c import _live_twins, _paper_twins
from tests.test_cards_walk1217_compare import OFF as _WALK_OFF
from tests.test_cards_walk1217_compare import WALK as _WALK
from tests.test_cards_walk1217_compare import _detail as _walk_detail
from tests.test_cards_walk1217_compare import _envelope as _walk_envelope


#: The phone widths people hold: the iPhone SE and small Androids (320, 360), the iPhone mini and 8 (375), the
#: iPhone 12 to 16 (390), the Plus and many Androids (414) and the Pro Max (430).
WIDTHS = (320, 360, 375, 390, 414, 430)
THEMES = ("light", "dark")


def _error(env: dict, text: str) -> dict:
    return {**_result(env, text), "isError": True}


def _wall_result(name: str) -> dict:
    for case, _kind, tool, body, _headline in F6_WALLS:
        if case == name:
            structured, text = _wall(body, tool)
            return _result(structured, text)
    raise KeyError(name)


def _measured() -> dict:
    return _book(
        perps={
            "pnl": 12.5,
            "quality": "estimated",
            "return_pct": 0.42,
            "return_quality": "estimated",
        },
        nav=0.4,
    )


def _windows_differ(**kw) -> dict:
    """Q-10930: the 2026-12-17 walk's three runs (one starts two months later), built through the compare tool, so
    the card draws the window line the tool serves today, never a stored sentence (``cmp-8``'s predates Q-2422)."""
    return _walk_envelope(
        [_walk_detail(i, start, cfg) for i, (start, cfg) in enumerate(_WALK)], **kw
    )


def variants() -> list[dict]:
    """Every card kind's answers, each as ``{name, card, profiles, on, off}``: ``card`` is the card's kind, or
    ``live-paper`` for the live card with its paper fragment (the hosted server's paper switch on); ``on`` is the
    level 1 answer and ``off`` the same answer with level 1 off (None where the answer exists only with level 1)."""
    both = PROFILES
    out: list[dict] = []

    def add(name, card, on, off=..., profiles=both):
        out.append(
            {
                "name": name,
                "card": card,
                "profiles": profiles,
                "on": on,
                "off": on if off is ... else off,
            }
        )

    # backtest
    add("bt-summary", "backtest", _result(_bt_worst()), _result(_bt_worst(level1=False)))
    add("bt-receipt", "backtest", _result(_bt_receipt()), _result(_bt_receipt(level1=False)))
    add("bt-refused", "backtest",
        _error(_refusal("invalid_input", BT_MESSAGE, "invalid_input"), BT_MESSAGE),
        _error(_refusal("invalid_input", BT_MESSAGE, None), BT_MESSAGE))  # fmt: skip
    add("bt-wall", "backtest", _wall_result("wall-backtest"))
    # compare
    add("cmp-4", "compare", _result(_compare_worst()), _result(_compare_worst(level1=False)))
    add("cmp-8", "compare", _result(_fixture("compare_8.envelope.json")))
    add("cmp-together", "compare", _result(_together(), "together"), None)
    add(
        "cmp-windows",
        "compare",
        _result(_windows_differ()),
        _result(_windows_differ(state=_WALK_OFF)),
    )
    add("cmp-refused", "compare",
        _error(_refusal("usage_error", CMP_MESSAGE, "invalid_input"), CMP_MESSAGE),
        _error(_refusal("usage_error", CMP_MESSAGE, None), CMP_MESSAGE))  # fmt: skip
    # live, and the paper receipt the live card draws
    add("live-young-paper", "live-paper", _result(_book()), _result(_book(level1=False)))
    add("live-young-real", "live", _result(_book(paper=False)))
    add("live-all-books", "live-paper", _result(_all_books()), _result(_all_books(level1=False)))
    add("live-measured", "live-paper", _result(_measured()))
    add("live-portfolio", "live", _result(_fixture("c_live_portfolio.envelope.json")))
    add("live-positions", "live", _result(_fixture("c_live_positions.envelope.json")))
    add("live-overview", "live", _result(_fixture("c_live_overview.envelope.json")))
    add("live-paper-twins", "live-paper", _result(_paper_twins()))
    add("live-twins", "live", _result(_live_twins()))
    add("paper-start", "live-paper", _result(_paper_start()))
    add("paper-wall", "live-paper", _wall_result("wall-paper"))
    # strategy
    for fx in ("strategy_xl_blocks", "strategy_xl_universe", "strategy_confluence", "strategy_receipt",
               "strategy_parse_error", "strategy_change"):  # fmt: skip
        add(fx.replace("_", "-"), "strategy", _result(_fixture(f"{fx}.envelope.json")))
    add("strategy-missing", "strategy",
        _error(_refusal("not_found", STRAT_MESSAGE, "not_found"), STRAT_MESSAGE),
        _error(_refusal("not_found", STRAT_MESSAGE, None), STRAT_MESSAGE))  # fmt: skip
    # screener (the listed bytes are the full bytes: the screen card is never the listed legacy adapter)
    add("screener", "screener", _result(_fixture("c_screener.envelope.json")))
    add("screener-wall", "screener", _wall_result("wall-screens"))
    # preflight: the local server only (LISTED_EXCLUDED_CARDS)
    add(
        "preflight", "preflight", _result(_fixture("c_preflight.envelope.json")), profiles=("full",)
    )
    # study (the listed bytes are the full bytes, as for the screen card)
    for fx in ("study-map_v3", "study-ent_hi", "study-chk_v3", "study-sig_lowvol", "study-cmp_v3v4", "list",
               "run-running"):  # fmt: skip
        add(fx, "study", _study(f"{fx}.json"))
    add("study-plan", "study", _result(_plan()), _result(_plan(level1=False)))
    add("study-refused", "study",
        _error(_refusal("usage_error", AXES_MESSAGE, "invalid_input", f"{APP}/research"), AXES_MESSAGE),
        _error(_refusal("usage_error", AXES_MESSAGE, None, f"{APP}/research"), AXES_MESSAGE))  # fmt: skip
    add("study-limit", "study", _study("refusal-limit.json"))
    for extra in EXTRA_VARIANTS:
        out.extend(extra())
    return out


#: Later items add their own answers (one function each, returning ``variants()``-shaped dicts).
EXTRA_VARIANTS: list = []


def matrix(
    cards: dict[str, pathlib.Path], *, full: bool = False, shots: pathlib.Path | None = None
) -> dict:
    """The cases: ``full`` draws every look (both themes and both dialects at every width, the stills run);
    otherwise light Claude at every width and the other three looks at 320 and 430 px."""
    cases: dict[str, dict] = {}
    for v in variants():
        for profile in v["profiles"]:
            for level, result in (("on", v["on"]), ("off", v["off"])):
                if result is None:
                    continue
                if level == "on":
                    result = with_level1(result)
                for host in ("claude", "chatgpt"):
                    # ChatGPT is served by the hosted connector only.
                    if host == "chatgpt" and profile != "listed":
                        continue
                    for theme in THEMES:
                        for width in WIDTHS:
                            if (
                                not full
                                and (host, theme) != ("claude", "light")
                                and width not in (320, 430)
                            ):
                                continue
                            key = f"{v['name']}/{profile}/{level}/{host}-{theme}/{width}"
                            case = {
                                "card": str(cards[f"{v['card']}-{profile}"]),
                                "width": width,
                                "theme": theme,
                                "host": host,
                                "result": result,
                            }
                            if shots is not None:
                                case["shot"] = str(
                                    shots
                                    / v["name"]
                                    / f"{profile}-{level}-{host}-{theme}-{width}.jpg"
                                )
                            cases[key] = case
    return cases


@pytest.fixture(scope="module")
def drawn(tmp_path_factory) -> dict:
    require_browser()
    root = tmp_path_factory.mktemp("card-phone")
    cards = build_cards(root)
    cases = matrix(cards)
    return {"cases": cases, "out": run_check(cases, root)}


def _keys(drawn: dict, *, level: str | None = None) -> list[str]:
    return [k for k in drawn["out"] if level is None or f"/{level}/" in k]


def test_the_phone_matrix_is_not_vacuous(drawn: dict) -> None:
    """Every card kind, both profiles, both levels, both themes, both dialects and all six widths were drawn, each at
    the width it was given, with text and no page error."""
    out, cases = drawn["out"], drawn["cases"]
    assert set(out) == set(cases), sorted(set(cases) ^ set(out))
    cards = {pathlib.Path(c["card"]).stem.rsplit("-", 1)[0] for c in cases.values()}
    assert {
        "backtest",
        "compare",
        "live",
        "live-paper",
        "strategy",
        "screener",
        "preflight",
        "study",
    } <= cards, cards
    looks = {(c["host"], c["theme"], c["width"]) for c in cases.values()}
    assert {("claude", "light", w) for w in WIDTHS} <= looks and (
        "chatgpt",
        "dark",
        320,
    ) in looks, looks
    assert {k.split("/")[2] for k in out} == {"on", "off"}
    for key, probe in out.items():
        assert probe["text"], key
        assert not probe["errors"], (key, probe["errors"])
        assert probe["width"] == cases[key]["width"], (key, probe["width"])


def _failures(drawn: dict, field: str, *, level: str | None = None) -> dict:
    return {k: drawn["out"][k][field] for k in _keys(drawn, level=level) if drawn["out"][k][field]}


def test_nothing_scrolls_sideways(drawn: dict) -> None:
    """Claude: "adapt content to narrower viewports without horizontal scrolling"; ChatGPT: "No nested scrolling"."""
    bad = {k: p["hscroll"] for k, p in drawn["out"].items() if p["hscroll"] > 0}
    assert bad == {}, bad
    assert _failures(drawn, "nestedScroll") == {}


def test_nothing_is_drawn_past_the_card_s_edge(drawn: dict) -> None:
    assert _failures(drawn, "outside") == {}


def test_no_text_is_cut(drawn: dict) -> None:
    """Text that does not fit wraps or ends in an ellipsis; it is never cut mid-glyph by a box."""
    assert _failures(drawn, "cut") == {}


def test_no_text_overlaps_other_text(drawn: dict) -> None:
    assert _failures(drawn, "overlap") == {}
    assert _failures(drawn, "svgOverlap") == {}


#: Controls a level 1 off card draws under 44 px today, kept as today (QD-86; the F12 ruling scopes the 44 px fix to
#: level 1). Each is (card element path, why it stays). A control not named here is red.
LEVEL1_OFF_SMALL_TAPS: dict[str, str] = {
    "div.sv-card>div.sv-cfgrow>span.sv-chip": "the strategy card's setting chips, 34 px (`.sv-narrow`)",
    "div.sv-card>div.sv-flow>button.sv-morerow": "the strategy card's Show N more blocks, 30 px",
    "div.sv-card>div.sv-sect>button.sv-r": "the strategy card's Show params, 30 px",
    # First drawn on a phone by the Library Confluence fixture (2026-12-19): the earlier deep fixture spent the
    # narrow budget before its parallel, so no counted row reached a phone. Same control on a wide card, same ruling.
    "div.sv-blk>div.sv-row>span.sv-badge": "the strategy card's counted parallel row's open, 34 px (`.sv-narrow`)",
}


def test_every_level1_control_is_44px_tall(drawn: dict) -> None:
    """Claude: "Make every tap target at least 44pt"."""
    assert _failures(drawn, "smallTaps", level="on") == {}


def test_a_level1_off_card_keeps_only_its_known_small_controls(drawn: dict) -> None:
    found = {t["el"] for taps in _failures(drawn, "smallTaps", level="off").values() for t in taps}
    assert found <= set(LEVEL1_OFF_SMALL_TAPS), sorted(found - set(LEVEL1_OFF_SMALL_TAPS))


def test_every_level1_tile_label_is_whole(drawn: dict) -> None:
    """An unreadable tile: at 12 px (F10) "ACCOUNT VALUE" and "MAIN PERPS PROFIT" ended in "…" from 360 to 414 px;
    a level 1 tile's label wraps. A level 1 off tile keeps today's ellipsis, its full label in the tooltip."""
    cut = {
        k: [e["text"] for e in p["ellipsis"] if e["el"].endswith("span.label")]
        for k, p in drawn["out"].items()
        if "/on/" in k and any(e["el"].endswith("span.label") for e in p["ellipsis"])
    }
    assert cut == {}, cut


def test_a_level1_wordmark_always_has_words_beside_it(drawn: dict) -> None:
    """Q-10931, Q-10932: on a level 1 card the wordmark's bar (R8C item 5) points at the card's name or headline on
    the same line, at every width: the live and paper heads drew "Keel |" alone at every width, a wall's at 320 px.
    Non-vacuous: the wordmark was drawn on Claude's level 1 cards. Seed (run 2026-12-17, reverted by reversing the
    edit): ``card.css``'s level 1 ``flex: 1 1 0`` rule for ``.head-meta`` and ``.pl-headline`` taken out -> red on
    ``live-*`` and ``paper-start`` at every width and ``paper-wall`` at 320 px; the level 1 off control below green."""
    drawn_brand = [k for k, p in drawn["out"].items() if "/on/" in k and p.get("brand")]
    assert len(drawn_brand) > 100, len(drawn_brand)
    alone = {k: p["brandAlone"] for k, p in drawn["out"].items() if "/on/" in k and p["brandAlone"]}
    assert alone == {}, alone


def test_control_a_level1_off_head_keeps_today_s_wrap(drawn: dict) -> None:
    """QD-86, and not vacuous: off, the live head still wraps whole under the wordmark (the rule is level 1's)."""
    off = [
        p
        for k, p in drawn["out"].items()
        if k.startswith("live-young-paper/") and "/off/claude-" in k
    ]
    assert off and all(p["brandAlone"] for p in off), [p["brandAlone"] for p in off]


#: F1's height budget (``test_card_hosts_l3e.PHONE_BUDGET``, 680 px at 358 px wide), held at every width.
PHONE_BUDGET = 680


def test_every_card_fits_the_phone_display_area(drawn: dict) -> None:
    """Seed: item 1's ``INLINE_BUDGET_NARROW_LEVEL1`` taken out (six blocks) -> red on the level 1 strategy card of the former deep fixture
    (its 44 px controls took it to 724 px from 320 to 390 px); with five it was still 686 at 320 to 375, so it is four.
    Seed (Q-10930, run 2026-12-17): ``build_comparison_view``'s ``shown = {}`` (the card draws the agent's whole window
    sentence again) -> red on ``cmp-windows`` at 320 px."""
    tall = {k: p["height"] for k, p in drawn["out"].items() if p["height"] > PHONE_BUDGET}
    assert tall == {}, tall


def test_a_level1_run_row_keeps_its_numbers_at_every_width(drawn: dict) -> None:
    """At 320 px a run row's Sharpe, Return and Max DD did not fit beside Open and Show result, and the fit dropped
    them: a strip with no numbers. A level 1 row puts its actions on a line of their own first. Seed:
    ``actsUnderNumbers``'s call in ``fitRow`` taken out -> red at 320 px."""
    rows = {k: p for k, p in drawn["out"].items() if k.startswith("bt-receipt/")}
    assert rows, "no run row was drawn"
    dropped = {
        k: p["dropped"]
        for k, p in rows.items()
        if "/on/" in k and any(d.startswith("rr-nums") for d in p["dropped"])
    }
    assert dropped == {}, dropped


def test_control_a_level1_off_run_row_drops_its_numbers_at_320px_as_before(drawn: dict) -> None:
    """QD-86, and not vacuous: today's row drops its numbers at 320 px."""
    off = [
        p
        for k, p in drawn["out"].items()
        if k.startswith("bt-receipt/") and "/off/" in k and k.endswith("/320")
    ]
    assert off and all(any(d.startswith("rr-nums") for d in p["dropped"]) for p in off), [
        p["dropped"] for p in off
    ]
