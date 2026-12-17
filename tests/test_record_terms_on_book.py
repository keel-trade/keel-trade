"""Q-9735 (item 16): terms recorded about a running book do not bind it (a book is held to the terms named at its
start or replace; W22's card kept ``terms: []``). The record's answer says so and names the call that does bind."""

from keel.tools.outcomes.record import where_of

RID = "rec_" + "1" * 26


def _record(about_kind: str) -> dict:
    return {
        "record_id": RID,
        "kind": "terms",
        "about": {"kind": about_kind, "ref": "dep_x" if about_kind == "book" else "str_x"},
        "terms": {"bar_words": ["gap.book.test: between -100 bps and 100 bps."]},
    }


def test_terms_on_a_book_say_what_binds_them():
    """SEED (reversed by reversing the edit): the line not appended -> red."""
    words = where_of(_record("book"))
    assert words.startswith("Saved on dep_x (book).\ngap.book.test")
    assert "this record does not change them" in words and f'terms=["{RID}"]' in words


def test_terms_on_a_book_say_where_they_are_read_and_what_a_replace_costs():
    """Q-10633 (L4-03 ON: the start-only line pushed agents toward restarting a running book). The words name the read
    that lists the record with the book (`near`), say the book keeps running, and say a replace stops it and starts a
    new record. SEED (2026-12-17, reversed by reversing the edit): Q-9735's line restored -> this arm red, the
    strategy control green."""
    words = where_of(_record("book"))
    assert "keel_find with question='near' and ref='dep_x' lists it" in words
    assert "The running book keeps running on the terms it started with" in words
    assert "which stops this book and starts a new one with its own record" in words


def test_control_terms_on_a_strategy_are_todays_words():
    words = where_of(_record("strategy"))
    assert "bind" not in words
