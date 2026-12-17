"""Lane L1B, L1-57 (F123; Q-10237): a client that draws no card keeps each study list row's facts in its answer.

A study list's row facts (state, version, finished, set aside, archived, stale, maker, headline) ride the card block
(RI-610, ``_LIST_ROW_CARD``), and for a client that declared it draws no card (I-13: Claude Code, level 1 on) the
local server sends no card block (``card_meta_unread``): those facts reached no model, which reads structuredContent
only. For such a client they now stay in the row; the row cards (``card_summary``) still leave. A card client's
answer is unchanged.

Seed: ``_LIST_ROW_NO_CARD_KEPT`` emptied (the subtraction a no-op) -> the no-card arm red; the card-client control
stays green.
"""

from __future__ import annotations

from keel.tools.outcomes import _channels, _toolsets

ON = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES)

ROW = {
    "study_id": "stu_01aaaaaaaaaaaaaaaaaaaaaaaa",
    "kind": "check",
    "title": "Check of momentum",
    "state": "completed",
    "version": 2,
    "finished_at": "2026-12-15T10:00:00Z",
    "set_aside": False,
    "archived": False,
    "stale": False,
    "maker": "person",
    "headline": {"words": "Meets 3 of 5 bars"},
    "card_summary": {"lead": "Meets 3 of 5 bars", "thumb": {"points": list(range(40))}},
}
LIST = {"studies": [dict(ROW), {**ROW, "study_id": "stu_01bbbbbbbbbbbbbbbbbbbbbbbb", "version": 1}],
        "view": {"kind": "study", "size": "view", "mode": "list", "markdown": "m"}}


def _partition(draws: bool) -> tuple[dict, dict]:
    with _toolsets.level1_context(ON), _toolsets.client_cards_context(draws):
        return _channels.partition(LIST, "study")


def test_a_no_card_client_keeps_each_rows_facts():
    structured, card = _partition(False)
    for row in structured["studies"]:
        for key in ("state", "version", "finished_at", "maker", "headline"):
            assert key in row, (key, row)
        assert "card_summary" not in row
    assert [r["version"] for r in structured["studies"]] == [2, 1]


def test_control_a_card_client_answer_is_todays():
    structured, card = _partition(True)
    assert all("state" not in row and "version" not in row for row in structured["studies"])
    assert [r["state"] for r in card["studies"]] == ["completed", "completed"]
