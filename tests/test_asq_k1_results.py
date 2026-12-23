"""Agent-surface-quality, lane K1 (spec 01 §3 and §4 K): the next step a result carries, at the moment it applies.

The usage review of 2026-12-21 found that the answers at the points where people stop named no next step (reports H
§3.3, I §2, J §3). Each line here is a fact with a ready call, near the top of the text the model reads, present only
when it applies (ASQ-15: offered, never required):

* **A record written** (``keel_record``): the answer leads with where it went and the read that returns it in a
  later conversation (``find_line``), with the reference filled in.
* **Status on an account with no paper strategy running** (``keel_account_status``): ``first_step``, the library
  read, as a line of the text block. Absent with a paper strategy running, with no paper block served, with level 1
  off, and on the CLI (whose status names commands).
* **A returning account's search** (``keel_strategy_search``): ``left_off`` leads the answer, ahead of the rows.

The descriptions' own shape is ``test_asq_k1_descriptions.py``.

SEEDS (run 2026-12-21, each reversed by reversing the exact edit; unseeded, every arm here and in
``test_left_off_on_return_visit.py`` is green):

* ``status.first_step_call`` returning the call whatever ``used`` is: the paper-strategy-runs arm, the nothing-known
  arm and the text-line arm (its absent half) red; the appears arm stays green.
* ``status.first_step_call`` returning None always: the appears arm, the nothing-known arm (its control line) and the
  text-line arm red; the two absent arms stay green.
* ``record._handler`` without ``find_line``: both record arms red; the status and search arms stay green.
* ``strategy_search._handler`` starting ``extra`` with ``results``: the position arm reds; the absent arm and the
  four ``test_left_off_on_return_visit`` arms stay green (they read the key, not its place).
"""

from __future__ import annotations

import json

import pytest
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._base import ToolContext

from tests.test_r3b_h_next_calls import Client, _me


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES)
OFF = _toolsets.LEVEL1_OFF


@pytest.fixture(autouse=True)
def local(monkeypatch, paper_sdk_released):
    """The default local server's surface: the paper tools load, so the status reads the paper slots."""
    import keel.surface as surface

    monkeypatch.setattr(surface, "_SURFACE", "local-mcp")
    monkeypatch.delenv("KEEL_TOOLSETS", raising=False)
    monkeypatch.delenv("KEEL_SERVER_PROFILE", raising=False)


# ── A record written ───────────────────────────────────────────────────────────────────────────────────────────


class Writes(Client):
    def post(self, path, **kwargs):
        body = kwargs.get("json") or {}
        self.calls.append(("POST", path, body))
        about = body.get("about")
        return {
            "record_id": "rec_01",
            "kind": body.get("kind"),
            "about": {"kind": "version", "ref": about["ref"]}
            if about
            else {"kind": "account", "ref": None},
            "choice": body.get("choice"),
            "prefers": body.get("prefers"),
        }


def _record(args: dict) -> dict:
    client = Writes({"/v1/records/preferences": {"preferences": []}})
    ctx = ToolContext(api_client=client, app_url="https://app.usekeel.io", is_tty=False)
    with _toolsets.level1_context(ON):
        return OUTCOMES["keel_record"].handler(args, ctx).to_envelope()


def test_a_record_says_the_read_that_returns_it_later_with_its_reference():
    out = _record({"kind": "decision", "about": "str_a@3", "choice": "keep"})
    assert out["find_line"] == (
        'In a later conversation keel_find returns this record: question="overview" lists the account\'s open '
        'records, newest decisions and findings, and question="near" with ref="str_a@3" lists the records about it.'
    )
    # Near the top: where it went and the later read lead the answer, ahead of the stored record.
    keys = list(out)
    assert keys.index("where") < keys.index("find_line") < keys.index("record")
    text = json.dumps(out)
    assert text.index("In a later conversation") < text.index('"record":')


def test_a_preference_says_the_overview_and_names_no_reference():
    out = _record({"kind": "preference", "prefers": {"name": "period", "value": "365d"}})
    assert out["find_line"] == (
        'In a later conversation keel_find with question="overview" returns it, with the account\'s open records '
        "and the preferences in force."
    )
    assert 'ref="' not in out["find_line"]


# ── Status on an account with no paper strategy running ────────────────────────────────────────────────────────


FIRST_STEP = {
    "tool": "keel_library_list",
    "args": {},
    "reason": (
        "No paper strategy is running on this account. Keel's library lists tested strategies, and "
        "keel_library_fork copies one in, ready to backtest; keel_strategy_search lists this account's own "
        "strategies with each one's newest backtest."
    ),
}


def _status(monkeypatch, me: dict, state) -> dict:
    from unittest.mock import patch

    monkeypatch.setenv("KEEL_API_KEY", "keel_test_key")
    with (
        patch("keel.auth.get_identity", return_value=me),
        patch("keel.client.KeelClient.get", return_value={"balances": []}),
        _toolsets.level1_context(state),
    ):
        return OUTCOMES["keel_account_status"].handler({}, ToolContext()).to_envelope()


def test_the_first_step_is_the_library_when_no_paper_strategy_runs(monkeypatch):
    out = _status(monkeypatch, _me(0, 1), ON)
    assert out["limits"]["paper"]["used"] == 0  # not vacuous: the fact the line rests on was read
    assert out["first_step"] == FIRST_STEP


def test_the_first_step_is_absent_when_a_paper_strategy_runs(monkeypatch):
    out = _status(monkeypatch, _me(1, 1), ON)
    assert out["limits"]["paper"]["used"] == 1
    assert "first_step" not in out


def test_the_first_step_is_absent_when_nothing_is_known_or_level_1_is_off(monkeypatch):
    from keel.tools.outcomes.status import first_step_call

    # No paper block served: nothing is known, so nothing is said.
    with _toolsets.level1_context(ON):
        assert first_step_call({}) is None
        assert first_step_call({"backtests": "Backtests: 1 of 40 used"}) is None
        assert first_step_call({"paper": {"used": None}}) is None
        assert (
            first_step_call({"paper": {"used": 0}}) == FIRST_STEP
        )  # the control: the same call with the fact
    assert "first_step" not in _status(monkeypatch, _me(0, 1), OFF)


def test_the_first_step_is_a_server_answer_never_the_clis(monkeypatch):
    import keel.surface as surface

    monkeypatch.setattr(surface, "_SURFACE", "cli")
    out = _status(monkeypatch, _me(0, 1), ON)
    assert out["limits"]["paper"]["used"] == 0
    assert "first_step" not in out


def test_the_first_step_is_a_line_of_the_text_the_model_reads(monkeypatch):
    """claude.ai reads the text block only: the key has a channel home, a schema row and a text line, ahead of the
    `left off` line."""
    from keel.tools.outcomes._channels import CHANNEL_MAP, LEVEL1_TEXT_LINES, level1_lines
    from keel.tools.outcomes._output_schemas import LEVEL1_KIND_SCHEMAS

    assert "first_step" in CHANNEL_MAP["status"].level1_structured
    assert "first_step" in LEVEL1_KIND_SCHEMAS["status"]["properties"]
    labels = [key for key, _label, _covered in LEVEL1_TEXT_LINES["status"]]
    assert labels.index("first_step") < labels.index("left_off")

    out = _status(monkeypatch, _me(0, 1), ON)
    with _toolsets.level1_context(ON):
        lines = level1_lines(out, "status")
    first = [line for line in lines if line.startswith("first step: ")]
    assert (
        len(first) == 1
        and "keel_library_list" in first[0]
        and "No paper strategy is running" in first[0]
    )
    # Absent when it does not apply: the same walk over an account with a paper strategy running.
    running = _status(monkeypatch, _me(1, 1), ON)
    with _toolsets.level1_context(ON):
        assert not [
            line for line in level1_lines(running, "status") if line.startswith("first step")
        ]


# ── A returning account's search ───────────────────────────────────────────────────────────────────────────────


def _search(state, rows: int = 3, **args) -> dict:
    from unittest.mock import MagicMock

    data = [{"strategy_id": f"str_{i}", "name": f"Strategy {i}"} for i in range(rows)]
    client = MagicMock()
    client.get.side_effect = lambda path, **params: (
        {"data": data, "pagination": {}} if path == "/v1/strategies" else {}
    )
    ctx = ToolContext(api_client=client, app_url="https://app.usekeel.io", is_tty=False)
    with _toolsets.level1_context(state):
        return OUTCOMES["keel_strategy_search"].handler({"limit": 20, **args}, ctx).to_envelope()


def test_left_off_leads_a_first_page_ahead_of_its_rows():
    """The search answer is one JSON text block (claude.ai reads nothing else), so the key's place is its place in
    the text: `left_off` comes before `results`, however many rows the page holds."""
    out = _search(ON, rows=20)
    assert len(out["results"]) == 20  # not vacuous: a full page of rows follows it
    keys = list(out)
    assert keys.index("left_off") < keys.index("results")
    text = json.dumps(out)
    assert text.index('"left_off"') < text.index('"results"')
    assert out["left_off"]["tool"] == "keel_find" and out["left_off"]["args"] == {
        "question": "overview"
    }


def test_left_off_is_absent_on_a_later_page_and_with_level_1_off():
    assert "left_off" not in _search(ON, cursor="c2")
    assert "left_off" not in _search(OFF)
    assert "left_off" in _search(ON)  # the control: the same call, first page, level 1 on
