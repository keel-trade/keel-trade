"""Q-9717 (J05-w2): a hosted study read is held to the schema the connector lists.

The hosted server serves only the listed profile, where ``output_schema_for`` lists today's study schema
(``checks.rows`` at most five) even for a caller level 1 is on for (QD-86). ``structured_study`` kept every check row
for any level 1 caller (L2-32), so J05's 8-row Check summary was refused by the client ("data/checks/rows must NOT
have more than 5 items", answers 73 and 74). On the listed profile the rows stop at five and ``rows_note`` says the
text block of the same answer lists all of them; the CLI and the local server (full profile, the level 1 variant
schema) keep every row.

SEED (reversed by reversing the edit): ``_every_check_row`` returns ``_level1_structured_rows()`` alone ->
``test_a_hosted_level1_check_read_fits_the_listed_schema`` red (8 rows, the schema refuses). Controls: the full
profile with level 1 keeps all 8 (L2-32 intact), and level 1 off on the listed profile is today's 5.
"""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest
from keel.tools.outcomes import _bootstrap, _channels, _toolsets
from keel.tools.outcomes._output_schemas import output_schema_for

_bootstrap()
ON = _toolsets.Level1State(on=True, capabilities=frozenset(_toolsets.LEVEL1_CAPABILITIES))
OFF = _toolsets.LEVEL1_OFF


def _eight_rows() -> dict:
    """W40's Check read (the L2-32 fixture) with its three missing rows put back: 8 check rows."""
    env = json.loads(
        (Path(__file__).parent / "fixtures" / "rl2_c2" / "check_five_rows_w40.json").read_text()
    )
    rows = env["checks"]["rows"]
    labels = (
        "Sharpe without its best 3 coins",
        "Beats shuffled dates",
        "Sharpe discounted for versions tried",
    )
    extra = [
        {**rows[2], "label": label, "ref": f"r{i}", "bar_index": 5 + i}
        for i, label in enumerate(labels)
    ]
    env["checks"]["rows"] = rows + extra
    return env


def _structured(state, profile: str, monkeypatch) -> tuple[dict, dict]:
    monkeypatch.setenv("KEEL_SERVER_PROFILE", profile)
    env = _eight_rows()
    assert len(env["checks"]["rows"]) == 8  # not vacuous
    with _toolsets.level1_context(state):
        structured, _card = _channels.partition(env, "study", move_card=True)
        schema = output_schema_for("keel_research_get")
    assert schema is not None
    return structured, schema


def test_a_hosted_level1_check_read_fits_the_listed_schema(monkeypatch):
    structured, schema = _structured(ON, "listed", monkeypatch)
    # the listed schema is today's: at most five rows (non-vacuity: the bound this test is about is the one listed)
    assert schema["properties"]["checks"]["properties"]["rows"].get("maxItems") == 5
    jsonschema.validate(structured, schema)
    assert len(structured["checks"]["rows"]) == 5
    assert structured["checks"]["rows_total"] == 8


@pytest.mark.parametrize("state", [OFF])
def test_control_level1_off_on_the_listed_profile_is_todays(state, monkeypatch):
    structured, schema = _structured(state, "listed", monkeypatch)
    jsonschema.validate(structured, schema)
    assert len(structured["checks"]["rows"]) == 5


def test_control_the_full_profile_keeps_every_row(monkeypatch):
    structured, schema = _structured(ON, "full", monkeypatch)
    assert len(structured["checks"]["rows"]) == 8
    jsonschema.validate(structured, schema)  # the level 1 variant declares no bound
