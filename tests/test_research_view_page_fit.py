"""Q-9705 (J13-w2, W25-w2, W19-w2): a study view's page is sized by what structured content carries.

``rows_that_fit`` (L2-31) sizes a no-card client's data page under 8,000 bytes and the handler re-reads at that size.
It counted the page's ``card_data`` (the chart at card size, which rides the card, never structured content): a
Check's checks view carries ~19 KB of it, so no second row ever fit and an 8-row view answered one row a page
(J13 `27`; `limit=25` returned all 8 in 6,140 B, `28`).

SEED (reversed by reversing the edit): drop ``and k not in off_model`` in ``rows_that_fit`` ->
``test_card_data_does_not_count_against_the_rows`` red (fit 1). Control: rows that genuinely do not fit still page
(the bound holds), and a page with no card data is sized as before.
"""

from __future__ import annotations

from keel.tools.outcomes._research_view import DATA_PAGE_MAX_BYTES, rows_that_fit


def _row(i: int) -> dict:
    return {
        "label": f"Bar {i}: Sharpe without its best {i} coins",
        "value": 0.5 + i / 10,
        "met": i % 2 == 0,
        "value_words": f"{0.5 + i / 10:.2f}",
        "bar_words": "at least 0.50",
        "sample_words": "365 days · 100 coins",
        "status": "computed",
        "pad": "x" * 300,
    }


def _page(n: int, *, card_bytes: int) -> dict:
    page = {
        "study": {"study_id": "stu_x", "version": 1},
        "data": [_row(i) for i in range(n)],
        "pagination": {"cursor": None, "has_more": False},
        "facts": {"rows_total": n},
    }
    if card_bytes:
        page["card_data"] = {"charts": [{"family": "checks", "blob": "c" * card_bytes}]}
    return page


def test_card_data_does_not_count_against_the_rows():
    page = _page(8, card_bytes=19_000)
    assert len(str(page["card_data"])) > DATA_PAGE_MAX_BYTES  # not vacuous: the card alone is past the bound
    assert rows_that_fit(page) == 8


def test_control_rows_past_the_bound_still_page():
    page = _page(40, card_bytes=0)  # no card data, so this control holds through the seed
    fit = rows_that_fit(page)
    assert 1 < fit < 40


def test_control_a_page_without_card_data():
    assert rows_that_fit(_page(8, card_bytes=0)) == 8
