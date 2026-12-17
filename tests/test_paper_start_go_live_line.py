"""Q-9730 (item 36): a paper start's notes say when the go-live check can read the book, from keel-api's
``go_live_check``; an older keel-api that serves none leaves today's notes."""

from keel.tools.outcomes._paper_book import go_live_check_line, start_notes

CHECK = {
    "min_days": 21,
    "min_evaluations": 20,
    "parity_band_bps": 50,
    "earliest": "2027-01-06T00:30:00+00:00",
}


def test_the_start_notes_carry_the_date():
    """SEED (reversed by reversing the edit): ``start_notes`` without the line -> red."""
    notes = start_notes({"promised": None, "go_live_check": CHECK})
    assert any("21 days and 20 evaluations: 2027-01-06 at the earliest" in n for n in notes), notes
    assert any("50 bps" in n for n in notes)


def test_control_no_check_served_no_line():
    assert start_notes({"promised": None}) == []
    assert go_live_check_line({"min_days": "21"}) is None
