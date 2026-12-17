"""Q-10683 (level 4 final build): reads of 10 and 11 books together were 104,887 and 128,528 characters, cut whole by
the host and never read (``L4-11p-sonnet-j1`` and ``L4-11q-opus-j1`` ``06-``). ``fit_together`` brings a read past
``ANSWER_BOUND_CHARS`` under it, step by step, keeping the set's figures, every member and every pair's line; a read
under the bound is unchanged. On the two real answers it gave 51,927 and 45,077 characters.

Seeded red (2026-12-17, reverted by reversing the edit): ``fit_together`` returning at once reds the 12-book arm; the
3-book control stays green. Dropping the ``repeated_lines`` step's check of the pair's own words (every verdict line
counted a repeat) reds the comparable-verdict arm.
"""

from __future__ import annotations

import copy

from keel.tools.outcomes import _bootstrap


_bootstrap()

CLOSES = "These run on different daily closes (00:00 and 12:00 UTC), so their days cover different hours. Pair them on one close."


def _ref(i: int) -> str:
    return f"btr_01ma1{i:02d}6348wwndqc23xjf1nsw8"


def _answer(n: int) -> dict:
    """A service answer of ``n`` results, the shapes of ``L4-11q-opus-j1`` ``06-``: a run on 00:00 for even members
    and 12:00 for odd ones, so a mixed pair is declined and a same-close pair is measured and comparable."""
    members = [_ref(i) for i in range(n)]
    pairs, verdicts = [], []
    for a in range(n):
        for b in range(a + 1, n):
            ma, mb = members[a], members[b]
            if (a + b) % 2:
                pairs.append({"member": ma, "member_b": mb, "declined": "TOGETHER_DIFFERENT_DAILY_CLOSES",
                              "message": CLOSES, "closes": ["00:00", "12:00"]})  # fmt: skip
                verdicts.append({"baseline": ma, "other": mb, "verdict": "not_comparable", "row": None,
                                 "code": "TOGETHER_DIFFERENT_DAILY_CLOSES", "answer": CLOSES,
                                 "closes": ["00:00", "12:00"]})  # fmt: skip
            else:
                pairs.append({"member": ma, "member_b": mb, "return_correlation": -0.21796618624281688,
                              "days": 380, "first_day": "2025-12-01", "last_day": "2026-12-15",
                              "holdings": "available", "holdings_days": 379, "holdings_first_day": "2025-12-02",
                              "holdings_last_day": "2026-12-15", "holdings_overlap": 0.012606970471987285,
                              "holdings_opposed": 0.03152186581160083, "holdings_overlap_last": None,
                              "holdings_opposed_last": None, "shared_coins": [], "shared_coins_count": 0,
                              "held_set_overlap": 0.03065790243693505, "weight_correlation": -0.08159727565701873,
                              "forecasts": "not available", "forecast_alike": None, "forecast_days": 0,
                              "forecast_min_coins": 10})  # fmt: skip
                verdicts.append({"baseline": ma, "other": mb, "verdict": "comparable", "row": 11,
                                 "answer": "Comparable after lining up on the days both traded.",
                                 "days": {"shared": {"count": 380}}})  # fmt: skip
    return {
        "version": 1,
        "kind": None,
        "members": [{"ref": m, "kind": "result", "days": 380, "daily_close": "00:00"} for m in members],
        "applied": {"members": members, "min_shared_days": 30},
        "set": None,
        "declined": {"code": "TOGETHER_DIFFERENT_DAILY_CLOSES", "message": CLOSES},
        "tables": {"pairs": pairs, "measures": [{"name": "return_correlation"}]},
        "verdicts": verdicts,
    }


def _extra(answer: dict) -> dict:
    from keel.tools.outcomes.backtest_compare import together_lines

    lines = together_lines(answer)
    return {"mode": "together", "together": answer, "summary_text": " ".join(lines), "lines": lines}


def test_twelve_books_together_fit_under_the_bound_and_keep_every_pair():
    from keel.tools.outcomes._backtest_view import ANSWER_BOUND_CHARS, _chars
    from keel.tools.outcomes.backtest_compare import fit_together

    extra = _extra(_answer(12))
    before = _chars(extra)
    assert before > ANSWER_BOUND_CHARS  # not vacuous: today's answer is over the host's cut
    first = extra["lines"][0]
    members = copy.deepcopy(extra["together"]["members"])
    fit_together(extra)
    assert _chars(extra) <= ANSWER_BOUND_CHARS, (before, _chars(extra))
    assert extra["lines"][0] == first and extra["together"]["members"] == members
    pairs = extra["together"]["tables"]["pairs"]
    assert len(pairs) == 66
    for pair in pairs:
        assert any(pair["member"] in line and pair["member_b"] in line for line in extra["lines"])
    assert extra["left_out"] and all(isinstance(v, str) and v for v in extra["left_out"].values())
    assert "Every member and pair is a line of `lines`." in extra["summary_text"]


def test_a_comparable_verdict_keeps_its_line():
    """A verdict line that says something its pair's line does not (comparable, row 11) is never cut."""
    from keel.tools.outcomes.backtest_compare import fit_together

    extra = _extra(_answer(12))
    fit_together(extra)
    assert sum("comparable (row 11)" in line for line in extra["lines"]) == 30
    assert not any("not comparable" in line for line in extra["lines"])


def test_control_a_small_read_is_unchanged():
    from keel.tools.outcomes.backtest_compare import fit_together

    extra = _extra(_answer(3))
    same = copy.deepcopy(extra)
    fit_together(extra)
    assert extra == same and "left_out" not in extra
