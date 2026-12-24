"""MCP-FINAL S2 (13 §3.5, §7.2): a study read's structuredContent stays within 8,000 B at the largest legal shape, at
RUNTIME, and the call never fails on its size.

Measured on staging: a Trader 7-bar Check with a v2 Draft and a linked study read 7,996 B, and a legal 200-character
title (repeated on the study, the card, the footer, the linked note, the versions-tried family and each check row's
``result``) put it near 9.8 KB. Nothing bounded structuredContent at runtime; the budget test read fixtures only.

The base is the real chk_v3 read (``fixtures/cards/study/study-chk_v3.json``: structuredContent and its card merged
back, as the host's adapter does). It is grown to the largest legal shape: a 200-character title everywhere the
title is served, every check row naming that one subject, the most check rows structured_study keeps, a linked
study, a Draft and three stale notes, every footing name list long.

1. ``partition`` serves it within 8,000 B; the model keeps the study, counts, links, can_run and the bars' count and
   met; everything that left structuredContent is in the card (merging the two gives back every member).
2. Seeded overflow (the runtime fit off: ``structured_max`` 0): the same read is over 8,000 B, so the fit is what
   keeps it (non-vacuity), and it warns with what moved.
3. The real chk_v3 read (9 checks, level 1 on, a full profile) keeps every check row and its reason (Q-10581).
4. A uniform ``result`` (every row the study's own subject) leaves the rows; a Compare's two results stay.

SEED (reverse the edit): ``_fit`` returning at once -> arm 1 reds (over 8,000 B), arms 3 and 4 stay green.

Level 1 (Q-10581): the fixtures are built level 1 on (Q-9964), every account's state since QD-115/QD-117, so every arm
partitions with level 1 bound on, as the fixture was served. On a full profile (Claude Code's local server) every check
row stays (L2-32); the arms about the five-row cut, its note and the fit's order run on the listed profile, where the
rows stop at five (Q-9717). The real 9-check read is over 8,000 B there too, since Q-10361's next call; those arms
test the ORDER of what leaves, so they take the bound from the read they pad.
"""

from __future__ import annotations

import copy
import dataclasses
import json
import logging
from pathlib import Path

import pytest
from keel.tools.outcomes import _channels, _toolsets


#: Level 1 on with what keel-api serves, as the study card fixtures were built (Q-9964).
LEVEL1_ON = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES)


@pytest.fixture(autouse=True)
def _level1_on():
    with _toolsets.level1_context(LEVEL1_ON):
        yield


def _bounded(monkeypatch, bound: int) -> None:
    monkeypatch.setitem(
        _channels.CHANNEL_MAP,
        "study",
        dataclasses.replace(_channels.CHANNEL_MAP["study"], structured_max=bound),
    )


FIXTURES = Path(__file__).resolve().parent / "fixtures" / "cards" / "study"
STRUCTURED_MAX = 8_000
TITLE = (
    "Momentum rotation with a volatility cap and a trend filter on the top coins by volume " * 3
)[:200]


def _b(value) -> int:
    return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode())


def _envelope(name: str = "study-chk_v3") -> dict:
    """A fixture's envelope as keel-api served it: structuredContent with its card merged back."""
    fx = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    env = copy.deepcopy(fx["structuredContent"])
    _channels._merge(env, copy.deepcopy((fx.get("_meta") or {}).get("keel/card") or {}))
    env.pop(
        "level1", None
    )  # the card's own level 1 marker, which the adapter writes, never keel-api
    return env


def _largest(env: dict) -> dict:
    env = copy.deepcopy(env)
    old = env["study"]["title"]
    env = json.loads(json.dumps(env, ensure_ascii=False).replace(old, TITLE))
    env["study"]["title"] = TITLE
    env["card_summary"]["title"] = TITLE
    env["card_summary"]["footer"]["subject"] = TITLE
    rows = env["checks"]["rows"]
    for r in rows:
        r["result"] = TITLE
        r["withheld_reason"] = (
            "Not measured: Random books need at least twice as many active coins as the book holds: it holds as "
            "many as 8 at once, so it needs 16, and only 8 are active."
        )
    env["study"]["linked_from"] = {
        "study_id": "stu_" + "l" * 26,
        "title": TITLE,
        "words": f"From {TITLE} (new days)",
    }
    env["study"]["draft"] = {
        "version": 2,
        "words": f"v2 of {TITLE} is a Draft: the costs and the window changed.",
    }
    env["stale"] = [
        {"words": f"A newer version of {TITLE} (v4) exists. This study stays on v3."}
    ] * 3
    return env


def test_the_largest_legal_read_is_served_within_the_bound(caplog) -> None:
    env = _largest(_envelope())
    with caplog.at_level(logging.WARNING, logger=_channels.__name__):
        structured, card = _channels.partition(env, "study")
    assert _b(structured) <= STRUCTURED_MAX, _b(structured)
    for key in ("study", "counts", "links", "can_run"):
        assert key in structured, key
    assert structured["checks"]["count"] and "met" in structured["checks"]
    assert structured["study"]["title"] == TITLE
    # nothing is lost: the card holds every member that left
    back = copy.deepcopy(structured)
    _channels._merge(back, card)
    for key in ("footing", "card_summary", "checks"):
        assert key in back, key
    assert [r["label"] for r in back["checks"]["rows"]] == [
        r["label"] for r in env["checks"]["rows"]
    ][: len(back["checks"]["rows"])]
    assert [r for r in caplog.records if "moved" in r.getMessage()]


def test_seeded_without_the_runtime_fit_the_same_read_is_over(monkeypatch) -> None:
    spec = dataclasses.replace(_channels.CHANNEL_MAP["study"], structured_max=0)
    monkeypatch.setitem(_channels.CHANNEL_MAP, "study", spec)
    structured, _ = _channels.partition(_largest(_envelope()), "study")
    assert _b(structured) > STRUCTURED_MAX, _b(structured)  # non-vacuity: the fit is what keeps it


def test_a_real_read_keeps_every_check_row_and_its_reason(caplog) -> None:
    """Q-10581 (L2-32): the real 9-check read, level 1 on, on a full profile (Claude Code reads structuredContent) is
    over 8,000 B, and its fit keeps every check row and the reason a row has no number. Level 1's view rows leave
    instead, each still said in the text block (by title, with keel_research_get(view=) to read one), and the card
    holds them. SEED (2026-12-17, reversed by the same edit): ``("views.rows",)`` taken out of
    ``_STUDY.level1_fit_steps`` -> red, the rows leave (structuredContent holds count, met and rows_total only).
    Control: the read is over the bound (non-vacuity), and a row's bar and op still leave first."""
    fx = json.loads((FIXTURES / "study-chk_v3.json").read_text(encoding="utf-8"))
    env = _envelope()
    assert len(env["checks"]["rows"]) == env["checks"]["count"] == 9
    with caplog.at_level(logging.WARNING, logger=_channels.__name__):
        structured, card = _channels.partition(copy.deepcopy(env), "study")
    assert _b(structured) <= STRUCTURED_MAX
    rows = structured["checks"]["rows"]
    assert [r["label"] for r in rows] == [r["label"] for r in env["checks"]["rows"]]
    why = [r.get("withheld_reason") for r in env["checks"]["rows"]]
    assert any(why) and [r.get("withheld_reason") for r in rows] == why
    assert not any("bar" in r or "op" in r for r in rows)  # control: the raw bar and op left first
    assert (
        structured["next"] and "page" not in structured and card["page"]
    )  # AF F8: the app's grouping, not the line
    # the view rows rode the card, and every view is still said in the text this answer carries
    assert "rows" not in structured["views"] and structured["views"]["total"] == len(
        card["views"]["rows"]
    )
    text = fx["content"][0]["text"]
    assert all(v["title"] in text for v in card["views"]["rows"])
    assert "keel_research_get(" in text and "view=" in text
    [moved] = [r.getMessage() for r in caplog.records if "moved" in r.getMessage()]
    assert "'views.rows'" in moved and "'checks.rows'" not in moved
    assert (
        int(moved.split(" B over ")[0].rsplit(" ", 1)[1]) > STRUCTURED_MAX
    )  # non-vacuity: the read was over


def _nine_rows() -> dict:
    """The real chk_v3 read as keel-api served it to the handler: its nine check rows and the text the handler wrote,
    which lists all nine (``view.markdown``, the fixture's own text block)."""
    fx = json.loads((FIXTURES / "study-chk_v3.json").read_text(encoding="utf-8"))
    env = _envelope()
    rows = env["checks"]["rows"]
    # Level 1 serves every row (Q-9964's fixture holds all nine); before, it held the five structuredContent kept.
    assert env["checks"]["count"] == 9 and len(rows) == 9
    text = fx["content"][0]["text"]
    assert text.count("\n- ") >= 9 and "Your checks (9; " in text
    env["view"] = {**env["view"], "markdown": text}
    return env


def test_the_rows_note_is_the_first_member_the_fit_gives_up(monkeypatch, caplog) -> None:
    """Q-8999 item 4: ``checks.rows_note`` ("The text lists all 9.") is new bytes in a bounded answer. When the note
    alone puts a read over 8,000 B, the note leaves and nothing else moves; ``rows_total`` stays.

    The read is padded (``saved``, a served string) until it is over the bound by less than the note's own bytes.
    Seed (2026-12-03, reversed by the same edit, md5 equal): the ``("checks.rows_note",)`` step taken out of
    ``_STUDY.fit_steps`` -> this test red, alone (1 failed, 6 passed): the note stays and each row's ``bar`` and
    ``op`` leave in its place."""
    monkeypatch.setenv("KEEL_SERVER_PROFILE", "listed")  # the five-row cut (Q-9717)
    _bounded(monkeypatch, 0)
    base, _ = _channels.partition(_nine_rows(), "study")
    # the bound this arm pads against: 8,000 B, or the read itself when the read is over (Q-10361's next call)
    bound = max(STRUCTURED_MAX, _b(base) + 256)
    note = base["checks"]["rows_note"]
    assert note == "The text lists all 9." and base["checks"]["rows_total"] == 9
    assert len(base["checks"]["rows"]) == 5 and _b(base) < bound  # not vacuous: room to pad
    env = _nine_rows()
    env["saved"] = "x" * (bound + 4 - _b(base) - len(',"saved":""'))
    whole, _ = _channels.partition(copy.deepcopy(env), "study")
    assert bound < _b(whole) <= bound + len(note)  # over by less than the note
    _bounded(monkeypatch, bound)
    with caplog.at_level(logging.WARNING, logger=_channels.__name__):
        fitted, card = _channels.partition(copy.deepcopy(env), "study")
    assert _b(fitted) <= bound
    assert "rows_note" not in fitted["checks"] and card["checks"]["rows_note"] == note
    assert fitted["checks"]["rows_total"] == 9
    # nothing else moved: the fitted answer is the unbounded one less the note
    expected = copy.deepcopy(whole)
    del expected["checks"]["rows_note"]
    assert fitted == expected
    assert [r for r in caplog.records if "['checks.rows_note']" in r.getMessage()]


def test_a_row_keeps_why_it_has_no_number_when_the_fit_starts(monkeypatch, caplog) -> None:
    """Q-8999 item 5 (Q-8990 B, staging 2026-12-03): a Free Check's structured rows read ``value_words: "not
    measured"`` with no reason, because ``checks.rows[].withheld_reason`` left in the fit's first step and that
    answer was over 8,000 B. The raw ``bar`` and ``op`` (``bar_words`` says both) leave first; the reason stays.

    The read is padded until the note and the rows' ``bar`` and ``op`` must leave and nothing more.
    Seed (2026-12-03, reversed by the same edit, md5 equal): ``checks.rows[].withheld_reason`` put back into the
    ``bar``/``op`` step -> red: the reason is gone from every row. Control: the card's top rows stay, as before."""
    monkeypatch.setenv("KEEL_SERVER_PROFILE", "listed")  # the five-row cut (Q-9717)
    _bounded(monkeypatch, 0)
    base, _ = _channels.partition(_nine_rows(), "study")
    # the bound this arm pads against: 8,000 B, or the read itself when the read is over (Q-10361's next call)
    bound = max(STRUCTURED_MAX, _b(base) + 256)
    why = [r.get("withheld_reason") for r in base["checks"]["rows"]]
    assert any(why) and all("bar_words" in r and "op" in r for r in base["checks"]["rows"])
    note = len(',"rows_note":""') + len(base["checks"]["rows_note"].encode())
    env = _nine_rows()
    env["saved"] = "x" * (bound + note + 10 - _b(base) - len(',"saved":""'))
    whole, _ = _channels.partition(copy.deepcopy(env), "study")
    assert bound + note < _b(whole) <= bound + note + 40  # over by a little more than the note
    _bounded(monkeypatch, bound)
    with caplog.at_level(logging.WARNING, logger=_channels.__name__):
        fitted, card = _channels.partition(copy.deepcopy(env), "study")
    assert _b(fitted) <= bound
    rows = fitted["checks"]["rows"]
    assert [r.get("withheld_reason") for r in rows] == why  # every reason is still on its row
    assert not any("bar" in r or "op" in r for r in rows) and all("bar_words" in r for r in rows)
    assert "top5" in fitted["card_summary"]  # control: the next step was not needed
    assert all("bar" in r and "op" in r for r in card["checks"]["rows"])  # the card has what left


def test_a_real_read_with_more_rows_than_it_keeps_carries_the_total_and_the_note(
    monkeypatch, caplog
) -> None:
    """Control: on the listed profile's five-row cut (Q-9717), under the bound nothing is fitted and the note is
    served. The bound is the read's own when the read is over 8,000 B (Q-10361's next call)."""
    monkeypatch.setenv("KEEL_SERVER_PROFILE", "listed")
    _bounded(monkeypatch, 0)
    whole, _ = _channels.partition(_nine_rows(), "study")
    bound = max(STRUCTURED_MAX, _b(whole))
    _bounded(monkeypatch, bound)
    with caplog.at_level(logging.WARNING, logger=_channels.__name__):
        structured, _ = _channels.partition(_nine_rows(), "study")
    assert _b(structured) <= bound and structured == whole
    assert structured["checks"]["rows_total"] == 9 and len(structured["checks"]["rows"]) == 5
    assert structured["checks"]["rows_note"] == "The text lists all 9."
    assert not [r for r in caplog.records if "moved" in r.getMessage()]


def test_a_uniform_result_leaves_the_rows_and_a_compares_stay() -> None:
    env = _envelope()
    subject = env["card_summary"]["footer"]["subject"]
    for r in env["checks"]["rows"]:
        r["result"] = subject
    env["checks"]["rows"][0]["result"] = (
        None  # a summary row (luck.summary) names no result, as on staging
    )
    structured, _ = _channels.partition(env, "study")
    assert all("result" not in r for r in structured["checks"]["rows"])
    two = _envelope()
    for i, r in enumerate(two["checks"]["rows"]):
        r["result"] = "Momentum rotation v3" if i % 2 else "Momentum rotation v4"
    structured, _ = _channels.partition(two, "study")
    assert {r.get("result") for r in structured["checks"]["rows"]} == {
        "Momentum rotation v3",
        "Momentum rotation v4",
    }


def test_a_top_rows_spark_rides_the_card_and_its_interval_stays(monkeypatch) -> None:
    """R4 (06 §3.5): a Compare's top row carries its own sparkline (the key thumb's series), card data the model
    never reads, and its interval ``{lo, hi}``, which it may. SEED: take the spark path out of the study's card set
    -> red. Control: the row's label and value stay in structuredContent."""
    env = _envelope()
    env["card_summary"]["top5"] = {
        "kind": "results",
        "rows": [
            {"label": "v4", "value": 1.2, "interval": {"lo": 0.4, "hi": 2.0},
             "spark": {"family": "Lines", "view_index": 0, "facts": {"series": [{"c": 2, "y": "zz"}]}}},
        ],
        "total": 1,
    }  # fmt: skip
    # The split under test is the card set's, not the fit's: the real read is over 8,000 B (Q-10361), so the bound
    # is lifted here and the fit never moves top5 itself.
    monkeypatch.setitem(
        _channels.CHANNEL_MAP,
        "study",
        dataclasses.replace(_channels.CHANNEL_MAP["study"], structured_max=1_000_000),
    )
    structured, card = _channels.partition(env, "study")
    row = structured["card_summary"]["top5"]["rows"][0]
    assert "spark" not in row and row["interval"] == {"lo": 0.4, "hi": 2.0} and row["label"] == "v4"
    assert card["card_summary"]["top5"]["rows"][0]["spark"]["family"] == "Lines"
