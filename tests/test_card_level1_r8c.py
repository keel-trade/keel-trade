"""Round 8 lane R8C: the cards' level 1 changes, read off cards drawn in real Chromium.

Each item's answers are drawn at a phone width (390) and a desktop width (720), both server profiles, level 1 on and
off, through ``fixtures/cards/c_card_phone_check.mjs``. A level 1 answer carries ``_meta["keel/card"]["level1"]``, as
the SDK serves it to a caller with level 1 on (item 7); a level 1 off answer must draw as before (QD-86), which each
item's control arm asserts. Every arm names its seed.
"""

from __future__ import annotations

import pytest

from tests import test_card_hosts_l3e as l3e
from tests._card_draw_r8c import (
    PROFILES,
    build_cards,
    require_browser,
    run_check,
    with_level1,
    without_level1,
)


ITEM_WIDTHS = (390, 720)
#: name -> (card, answer[, selector tapped first]); each section adds its own. Every answer is drawn with level 1 on
#: and off.
ITEM_ANSWERS: dict[str, tuple] = {}


@pytest.fixture(scope="module")
def items(tmp_path_factory) -> dict:
    require_browser()
    root = tmp_path_factory.mktemp("card-level1")
    cards = build_cards(root)
    cases: dict = {}
    for name, (card, answer, *tap) in ITEM_ANSWERS.items():
        for profile in PROFILES:
            for level in ("on", "off"):
                result = with_level1(answer) if level == "on" else without_level1(answer)
                for width in ITEM_WIDTHS:
                    cases[f"{name}/{profile}/{level}/{width}"] = {
                        "card": str(cards[f"{card}-{profile}"]),
                        "width": width,
                        "theme": "light",
                        "host": "claude",
                        "result": result,
                        **({"click": tap[0]} if tap else {}),
                    }
    return run_check(cases, root)


def _each(items: dict, name: str, level: str):
    for profile in PROFILES:
        for width in ITEM_WIDTHS:
            yield (profile, width), items[f"{name}/{profile}/{level}/{width}"]


def test_the_draw_is_not_vacuous(items: dict) -> None:
    assert len(items) == len(ITEM_ANSWERS) * 2 * 2 * len(ITEM_WIDTHS)
    for key, probe in items.items():
        assert probe["text"], key
        assert not probe["errors"], (key, probe["errors"])


# ── Item 7 (Q-9797, Q-9796): the level 1 flag, F10 to F12, and F8's two leftovers ───────────────────────────────────


def _strategy_row() -> dict:
    env = l3e._fixture("strategy_receipt.envelope.json")
    env["view"]["url"] = env["hero_url"]
    return env


ITEM_ANSWERS.update(
    {
        "bt-summary": ("backtest", l3e._result(l3e._bt_worst())),
        "bt-receipt": ("backtest", l3e._result(l3e._bt_receipt())),
        "strategy-row": ("strategy", l3e._result(_strategy_row())),
        # Three live tiles whose labels are long ("Main perps profit"), for F10's wrap.
        "live-measured": (
            "live-paper",
            l3e._result(
                l3e._book(
                    perps={
                        "pnl": 12.5,
                        "quality": "estimated",
                        "return_pct": 0.42,
                        "return_quality": "estimated",
                    },
                    nav=0.4,
                )
            ),
        ),
        # A map whose values are written in its cells (`values_in_cells`), for F11.
        "study-cells": ("study", l3e._study("study-ent_hi.json")),
        # A tapped cell draws its selection link (`.st-link-small`, 28 px today).
        "study-map-tap": ("study", l3e._study("study-map_v3.json"), ".st-plot-box"),
    }
)


def test_item7_the_level1_flag_reaches_the_card(items: dict) -> None:
    """``_meta["keel/card"].level1`` sets ``body[data-level1]``; a level 1 off answer sets nothing. Seed: the
    adapters' ``data-level1`` lines taken out -> every level 1 arm red, the off arms green."""
    for key, probe in items.items():
        assert probe["level1"] is ("/on/" in key), key


def test_item7_f8_the_compose_row_and_the_link_band_name_their_destination(items: dict) -> None:
    """Q-9796's two leftovers, level 1 only. Seed: ``card-strategy.js``'s openLabel lines and the band's
    ``if (!level1())`` guard taken out -> the level 1 arms red; the off control green."""
    for where, probe in _each(items, "strategy-row", "on"):
        link = [a for a in probe["links"] if a["aria"] == "Open strategy in Keel"]
        assert link and link[0]["title"] is None, (where, probe["links"])
        if where[1] >= 480:
            assert link[0]["text"] == "Open strategy in Keel ↗", (where, link)
    for where, probe in _each(items, "bt-summary", "on"):
        band = [a for a in probe["links"] if a["text"] == "Open tearsheet in Keel ↗"]
        assert band and band[0]["title"] is None, (where, probe["links"])


def test_control_item7_f8_level1_off_links_are_as_before(items: dict) -> None:
    for where, probe in _each(items, "strategy-row", "off"):
        assert any(a["text"] == "Open ↗" and a["title"] for a in probe["links"]), (
            where,
            probe["links"],
        )
    for where, probe in _each(items, "bt-summary", "off"):
        band = [a for a in probe["links"] if a["text"] == "Open tearsheet in Keel ↗"]
        assert band and band[0]["title"], (where, band)


def test_item7_f10_no_level1_text_under_12px(items: dict) -> None:
    """Seed: the ``body[data-level1]`` size floor taken out of ``card.css`` -> red on the backtest and study arms."""
    small = {k: p["tinyText"] for k, p in items.items() if "/on/" in k and p["tinyText"]}
    assert small == {}, small


def test_item7_f10_a_level1_tile_label_is_whole_never_cut(items: dict) -> None:
    """At 12 px a tile's label wraps rather than ending in "…". Seed: the ``.stat .label`` wrap rule taken out ->
    red (the labels ellipsised)."""
    for name in ("bt-summary", "live-measured"):
        for where, probe in _each(items, name, "on"):
            cut = [e for e in probe["ellipsis"] if e["el"].endswith("span.label")]
            assert cut == [], (name, where, cut)


def test_control_item7_f10_level1_off_type_is_as_before(items: dict) -> None:
    """Not vacuous: today's cards draw 10 and 11 px labels, so the floor is what the level 1 arm measures."""
    for where, probe in _each(items, "bt-summary", "off"):
        assert probe["tinyText"], where


def test_item7_f11_map_values_carry_aa_contrast_on_their_cells(items: dict) -> None:
    """Seed: the ``data-ink`` rule taken out of ``card.css`` -> red (white on the pale cells)."""
    seen = 0
    for where, probe in _each(items, "study-cells", "on"):
        for cell in probe["cellInk"]:
            assert cell["ratio"] is not None and cell["ratio"] >= 4.5, (where, cell)
            seen += 1
    assert seen, "no map value was drawn in a cell: the arm measured nothing"


def test_control_item7_f11_level1_off_cells_are_as_before(items: dict) -> None:
    """Today's white ink: some pale cell is under AA (what the level 1 arm fixes)."""
    low = [
        c
        for _w, p in _each(items, "study-cells", "off")
        for c in p["cellInk"]
        if (c["ratio"] or 0) < 4.5
    ]
    assert low


def test_item7_f12_every_level1_study_control_is_44px_on_a_phone(items: dict) -> None:
    """The study card's small link (a tapped cell's selection link) at 44 px on a phone. (``.st-tab``, the audit's
    other F12 control, belongs to the v1 study card: the v2 face draws no tab.) Seed: the ``.st-link-small`` rule
    taken out of ``card.css`` -> red."""
    for profile in PROFILES:
        probe = items[f"study-map-tap/{profile}/on/390"]
        assert probe["smallTaps"] == [], probe["smallTaps"]


def test_control_item7_f12_level1_off_controls_are_as_before(items: dict) -> None:
    """Not vacuous: the tap drew the selection link, and with level 1 off it is today's 28 px."""
    for profile in PROFILES:
        taps = items[f"study-map-tap/{profile}/off/390"]["smallTaps"]
        assert any(t["el"].endswith("st-link") or "st-link" in t["el"] for t in taps), taps


# ── Item 3 (Q-9861): two books of one name carry their version and start ─────────────────────────────────────────────

TWIN = "Momentum + Funding Strategy on Hyperliquid"


def _paper_twins() -> dict:
    """The claude.ai walk's account (2026-12-16): two paper books of one name, v1 and v2, a day apart; plus a third
    book of another name."""
    import copy

    env = l3e._all_books()
    rows = env["paper"]["deployments"]
    first = copy.deepcopy(rows[0])
    first.update({"deployment_id": "dep_a", "name": TWIN, "deployed_version_string": "v1",
                  "deployed_at": "2026-12-15 16:20:34.1+00:00"})  # fmt: skip
    second = copy.deepcopy(rows[0])
    second.update({"deployment_id": "dep_b", "name": TWIN, "deployed_version_string": "v2",
                   "deployed_at": "2026-12-16 09:02:11.5+00:00"})  # fmt: skip
    other = copy.deepcopy(rows[0])
    other.update(
        {"deployment_id": "dep_c", "name": "Funding carry", "deployed_version_string": "v3"}
    )
    env["paper"]["deployments"] = [first, second, other]
    env["paper"]["active_count"] = env["paper"]["total_count"] = 3
    return env


def _live_twins() -> dict:
    """The real-money portfolio fixture with two books of one name and one version, started the same day."""
    env = l3e._fixture("c_live_portfolio.envelope.json")
    for i, row in enumerate(env["data"]["deployments"][:2]):
        row.update({"name": TWIN, "deployed_version_string": "v4",
                    "deployed_at": f"2026-12-15 0{8 + i}:30:00+00:00"})  # fmt: skip
    return env


ITEM_ANSWERS.update(
    {
        "paper-twins": ("live-paper", l3e._result(_paper_twins())),
        "live-twins": ("live", l3e._result(_live_twins())),
    }
)


def test_item3_two_books_of_one_name_carry_version_and_start(items: dict) -> None:
    """Seed: ``bookNameColumn`` drawing no level 1 names (``named`` always null) -> red on every arm; the level 1 off
    control green."""
    for where, probe in _each(items, "paper-twins", "on"):
        text = probe["text"]
        assert f"{TWIN} · v1 · since Dec 15" in text and f"{TWIN} · v2 · since Dec 16" in text, (
            where,
            text,
        )
        assert "Funding carry · " not in text, where  # a name no other row shares is drawn alone
    for where, probe in _each(items, "live-twins", "on"):
        text = probe["text"]
        # Same name, version and day: the start's time tells them apart.
        assert f"{TWIN} · v4 · since Dec 15, 08:30 UTC" in text, (where, text)
        assert f"{TWIN} · v4 · since Dec 15, 09:30 UTC" in text, (where, text)


def test_control_item3_level1_off_names_are_as_before(items: dict) -> None:
    for name in ("paper-twins", "live-twins"):
        for where, probe in _each(items, name, "off"):
            assert f"{TWIN} · v" not in probe["text"] and TWIN in probe["text"], (name, where)


# ── Item 4 (Q-9862): the live card's link names the page it opens ───────────────────────────────────────────────────


def _live_real() -> dict:
    env = l3e._book(paper=False)
    env["hero_url"] = f"{l3e.APP}/live/dep_x?tab=overview"
    return env


ITEM_ANSWERS.update(
    {
        "all-paper": ("live-paper", l3e._result(l3e._all_books())),
        "all-paper-nostamp": ("live", l3e._result(l3e._all_books())),
        "paper-book": ("live-paper", l3e._result(l3e._book())),
        "live-book": ("live", l3e._result(_live_real())),
    }
)


def test_item4_the_live_card_s_link_names_the_page_it_opens(items: dict) -> None:
    """Every account (the label was wrong where it changes), with or without the paper fragment. Seed:
    ``liveLinkLabel`` returning its fallback -> the all-paper arms red ("Open live view in Keel ↗"); the paper book
    stays green through the paper fragment's own relabel, and the real-money control stays green."""
    for level in ("on", "off"):
        for name in ("all-paper", "all-paper-nostamp"):
            for where, probe in _each(items, name, level):
                texts = [a["text"] for a in probe["links"]]
                assert (
                    "Open paper runs in Keel ↗" in texts and "Open live view in Keel ↗" not in texts
                ), (where, texts)
        for where, probe in _each(items, "paper-book", level):
            assert "Open paper run in Keel ↗" in [a["text"] for a in probe["links"]], where
        for where, probe in _each(items, "live-book", level):
            assert "Open live view in Keel ↗" in [a["text"] for a in probe["links"]], where


# ── Item 5 (Q-9863): the wordmark reads apart from the strategy's name ──────────────────────────────────────────────


def test_item5_the_wordmark_reads_apart_from_the_name(items: dict) -> None:
    """Level 1: the wordmark in the host's muted ink with a rule after it, in the head and in a receipt row. Seed: the
    ``body[data-level1] .brand`` rules taken out of ``card.css`` -> every level 1 arm red; the off control green."""
    for name in ("bt-summary", "bt-receipt"):
        for where, probe in _each(items, name, "on"):
            brand = probe["brand"]
            assert brand and brand["after"] == '""' and brand["afterWidth"] == "1px", (
                name,
                where,
                brand,
            )
            assert brand["color"] != brand["nameColor"], (name, where, brand)


def test_control_item5_level1_off_wordmark_is_as_before(items: dict) -> None:
    for name in ("bt-summary", "bt-receipt"):
        for where, probe in _each(items, name, "off"):
            assert (
                probe["brand"]["after"] == "none"
                and probe["brand"]["color"] == probe["brand"]["nameColor"]
            ), where
