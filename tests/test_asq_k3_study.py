"""A finished study says which checks were not met with the next read, and where a finding is kept (report I §2.3).

A Check whose bars were not met ended on a list of charts ("no sentence says what to do with a failed check, and no
record is named"), and no study answer named ``keel_record``: zero records exist in production. Agent-surface-quality spec 01 §4 K (lane K3). One or two lines on the answer: a fact about this result with a ready
call, near the top of what the model reads, only when its condition holds, offered and never required (spec §3,
ASQ-15). Level 1 on (every account); off, the answer is today's. Each arm has a condition arm (the line appears), a
control arm (the condition does not hold: no line) and a position assertion.

SEEDS (each run on 2026-12-21 and reversed by reversing the edit):

* ``_study_next.study_after`` returning ``None`` -> the five arms that read the line red; the five control arms
  stay green (their non-vacuity reads the fixture, which a seed in the builder cannot move).
* ``_not_met_rows`` counting no row -> the not-met arm and the hosted-text arm red; the record arm stays green.
* the ``share_id`` test dropped from ``study_after`` -> only the share control reds.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest
from keel.tools.outcomes import _bootstrap, _toolsets, get
from keel.tools.outcomes._base import ToolContext


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset(_toolsets.LEVEL1_CAPABILITIES))
#: The hosted connector's caller (every account in production): level 1 on with the new hosted definitions, which is
#: where the hosted list carries ``keel_find`` and ``keel_record``.
HOSTED = _toolsets.Level1State(
    on=True, capabilities=frozenset(_toolsets.LEVEL1_CAPABILITIES), hosted_definitions="new"
)
OFF = _toolsets.LEVEL1_OFF


def _ctx(client) -> ToolContext:
    return ToolContext(api_client=client, app_url="https://app.usekeel.io", is_tty=False)


def _keys_before(env: dict, key: str, later: str) -> bool:
    """``key`` comes before ``later`` in the answer: the text a hosted model reads is the answer in key order."""
    keys = list(env)
    return key in keys and later in keys and keys.index(key) < keys.index(later)


# ── A study that is done: checks not met, every check met, and where a finding is kept ─────────────────────────────

_SHAPES = json.loads(
    (
        __import__("pathlib").Path(__file__).parent / "fixtures" / "research_server_shapes.json"
    ).read_text()
)
_STUDY = "stu_chkv3000000000000000000000"
_STRATEGY = "str_momrot00000000000000000000"


def _done(**changes) -> dict:
    """keel-api's finished Check of one strategy (9 counted checks, 2 not met), with ``changes`` applied."""
    import copy

    env = copy.deepcopy(_SHAPES["study_done"])
    env.pop("_provenance", None)
    if changes.get("all_met"):
        for row in env["checks"]["rows"]:
            row["met"] = True
        env["checks"]["met"] = env["checks"]["count"]
    if changes.get("state"):
        env["study"]["state"] = changes["state"]
    if changes.get("kind"):
        env["study"]["kind_label"] = {**env["study"]["kind_label"], "key": changes["kind"]}
    if changes.get("share"):
        env["study"]["share_id"] = "s" * 23
    return env


def _read(state, served: dict, monkeypatch) -> dict:
    """``keel_research_get(study_id=…)`` on the hosted list (paper and Research served) over a faked keel-api."""
    monkeypatch.setenv("KEEL_SERVER_PROFILE", "listed")
    monkeypatch.setenv("KEEL_LISTED_PAPER_HOSTS", "all")
    client = MagicMock()
    client.get.side_effect = lambda path, *a, **kw: served if path.endswith(_STUDY) else {}
    with _toolsets.level1_context(state), _toolsets.research_served_context(True):
        return get("keel_research_get").handler({"study_id": _STUDY}, _ctx(client)).to_envelope()


def _lines(env: dict) -> list[str]:
    return env["view"]["markdown"].splitlines()


def test_a_study_with_checks_not_met_says_which_and_the_next_read(paper_sdk_released, monkeypatch):
    env = _read(HOSTED, _done(), monkeypatch)
    line = next(x for x in _lines(env) if "checks not met" in x)
    assert line.startswith(
        "2 of 9 checks not met: Share of Sharpe after the split; Nearby settings as a share of yours."
    )
    assert (
        "did not reach its bar on this study's days and coins (Mar 23, 2025 to Oct 28, 2026)"
        in line
    )
    assert "a backtest over other days is a different sample" in line
    assert f'keel_research_get(study_id="{_STUDY}", view=2) reads the chart for the first' in line
    assert "(Before and after the split)" in line
    # Near the top: after the footing, before the checks' rows and the charts.
    lines = _lines(env)
    at = lines.index(line)
    assert at <= 3 and at < lines.index("Your checks (9; 7 met):")


def test_a_done_study_names_where_a_finding_is_kept(paper_sdk_released, monkeypatch):
    env = _read(HOSTED, _done(), monkeypatch)
    record = (
        f'What this study showed is kept in Keel as a record: keel_record(kind="finding", about="{_STUDY}", '
        "fact=<what it showed, one sentence>). `keel_find` returns it in a later session."
    )
    assert env["next"].endswith(record)
    assert env["next"] in env["view"]["markdown"]  # the structured copy is the text's own line


def test_the_hosted_text_says_the_line_once(paper_sdk_released, monkeypatch):
    """ChatGPT reads ``structuredContent`` (``next``); claude.ai reads the text, which holds the line once."""
    from keel.tools.outcomes._mcp_adapter import view_tool_result

    env = _read(HOSTED, _done(), monkeypatch)
    with _toolsets.level1_context(HOSTED), _toolsets.research_served_context(True):
        result = view_tool_result(json.dumps(env, default=str), "keel_research_get")
    text = result.content[0].text
    assert text.count("2 of 9 checks not met") == 1
    assert result.structured_content["next"] == env["next"]


def test_a_check_with_every_check_met_names_the_paper_start(paper_sdk_released, monkeypatch):
    env = _read(HOSTED, _done(all_met=True), monkeypatch)
    line = next(x for x in _lines(env) if x.startswith("All 9 checks met"))
    assert f'keel_paper_deploy(strategy_id="{_STRATEGY}") starts a simulated paper run' in line
    assert "no real orders are placed" in line
    assert "checks not met" not in env["view"]["markdown"]


def test_control_another_kind_of_study_names_no_paper_start(paper_sdk_released, monkeypatch):
    env = _read(HOSTED, _done(all_met=True, kind="compare"), monkeypatch)
    assert "keel_paper_deploy" not in env["view"]["markdown"]
    assert (
        "Your checks (9; 9 met):" in env["view"]["markdown"]
    )  # not vacuous: every check met, as in the paper arm


@pytest.mark.parametrize(
    "changes",
    [{"share": True}, {"state": "completed_partial"}, {"state": "running"}],
    ids=["a share's snapshot", "a partial run", "still running"],
)
def test_control_a_study_that_is_not_the_readers_or_not_done_says_nothing_more(
    paper_sdk_released, monkeypatch, changes
):
    from keel.tools.outcomes._study_next import study_after

    changed = _done(**changes)
    with _toolsets.level1_context(HOSTED), _toolsets.research_served_context(True):
        assert study_after(changed, level1=True) is None
    # Not vacuous, and read off the fixture (a seed in the builder cannot move it): the study differs from the done,
    # owned one only by the member this arm changed; `test_a_done_study_names_where_a_finding_is_kept` is its twin.
    done = _done()
    assert done["study"]["state"] == "completed" and not done["study"].get("share_id")
    assert changed["study"] != done["study"] and changed["checks"] == done["checks"]


def test_control_a_study_read_with_level_1_off_is_todays_text(paper_sdk_released, monkeypatch):
    env = _read(OFF, _done(), monkeypatch)
    text = env["view"]["markdown"]
    assert "checks not met" not in text and "keel_record" not in text and not env.get("next")
    assert "Your checks (9; 7 met):" in text  # not vacuous: the read answered


def test_the_lines_grade_nothing(paper_sdk_released, monkeypatch):
    """07 §3.2 rule 7: no verdict word in what this lane adds (the scan ``_research_view`` holds its own copy to)."""
    import re

    from keel.tools.outcomes import _research_view as rv
    from keel.tools.outcomes import _study_next as sn

    pattern = re.compile(r"\b(" + "|".join(re.escape(w) for w in rv.VERDICT_WORDS) + r")\b", re.I)
    said = [
        _read(HOSTED, _done(), monkeypatch)["next"],
        _read(HOSTED, _done(all_met=True), monkeypatch)["next"],
        sn.NOT_MET_WORDS,
        sn.ALL_MET_WORDS,
        sn.RECORD_WORDS,
    ]
    assert all(said) and not [s for s in said if pattern.search(s)]
