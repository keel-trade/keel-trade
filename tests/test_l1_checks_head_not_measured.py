"""The checks head says unmeasured checks apart from met and missed ones (open list L1-37, R3b-int:249).

"Your checks (8; 0 met):" was the head over eight bars of which five had no number: a reader counts eight misses.
keel-api's `checks.met` counts the met; a row with a bar and no value is neither. The head now reads
"Your checks (8; 0 met, 5 not measured):".

Seed (reversed by reversing the edit): `not_measured` counted as 0 → the two arms red; the all-measured control green.
"""

from __future__ import annotations

from keel.tools.outcomes._research_view import _checks_head, check_counts


def _row(label: str, *, value=None, met=None) -> dict:
    return {"ref": "s1.m", "label": label, "op": ">=", "bar": 1.0, "value": value, "met": met}


def _env(rows: list[dict], met: int) -> dict:
    return {"checks": {"rows": rows, "count": len(rows), "met": met}}


def test_unmeasured_checks_are_said_apart():
    rows = [_row(f"c{i}") for i in range(5)] + [
        _row(f"m{i}", value=0.5, met=False) for i in range(3)
    ]
    assert _checks_head(check_counts(_env(rows, 0))) == "Your checks (8; 0 met, 5 not measured):"


def test_unmeasured_beside_rows_the_count_leaves_out():
    rows = [
        _row("c0"),
        _row("c1", value=2.0, met=True),
        {"ref": "s1.x", "label": "no bar", "value": 1.0},
    ]
    env = {"checks": {"rows": rows, "count": 2, "met": 1}}
    assert (
        _checks_head(check_counts(env))
        == "Your checks (3; 1 with no bar set; 1 of the other 2 met, 1 not measured):"
    )


def test_CONTROL_every_check_measured_is_todays_head():
    rows = [_row("a", value=2.0, met=True), _row("b", value=0.1, met=False)]
    assert _checks_head(check_counts(_env(rows, 1))) == "Your checks (2; 1 met):"
