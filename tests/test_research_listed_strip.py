"""The LISTED profile's Research answers hide nothing and name another plan only where the rules already name one: a
limit, and the served study-count line (research spec 14 SC-5, SC-6 as amended; Q-8791. It amends value-and-pricing
spec 02 §C3.2 / §C5.8's "MCP listed profile: none", MC D-12, Q-2080).

keel-api serves an agent's plan and study read with the reader's locked rows, each naming the plans that include it
("Nearby settings: included on Trader, Quant and Pro.", ``locked[].more``), and the plan's ``words.runs_without``.
On the full profile (the CLI, ``keel mcp serve``) those reach the agent and the card as served (D-422). On the listed
profile (the Claude and ChatGPT directories) ``_research_commands.call`` passes the answer through
:func:`strip_other_plans` before any tool reads it. Until Q-8791 that removed every locked row, locked step and the
runs-without words, so a Free Check's answer did not say it runs without re-picking. It now KEEPS every row and
removes only what names another plan on an answer that is not a limit: ``more``, the "included on …" in a row's
words, and the sentences that name plans. A ready plan says what it runs without in one line, by step label. A
finding (a limit met before the run) still names the plans, in its served clause. The served study-count line
(``words.allowance``, D-14's one clause beside a count: "… Pro includes more. Plans are changed in the Keel web
app.") reaches the agent exactly as keel-api serves it, as it ships today.

Each arm drives the real server (``create_server().call_tool``: the handler, the envelope, the channel reducer, the
adapter) over a served body, and reads everything the result carries: the text, ``structuredContent`` and ``_meta``
(the card's).

SEEDS (each applied and reversed by exact edit, md5 checked, 2026-12-03):
  * ``_row_without_plan_names`` returning the row as served (the plan name restored on a ready answer) -> the two
    listed arms and the finding control red on "included on Trader, Quant and Pro" (3 red); the full-profile control
    and the other five stay green. The same seed runs in this file:
    ``test_seeded_a_restored_plan_name_reds_the_ready_arm``.
  * ``_strip`` emptying ``locked[]`` again (the tree before) -> the two nothing-is-hidden arms red (2 red, 7 green).
  * ``strip_other_plans`` reading ``words.card_allowance`` into ``words.allowance`` again (what lane S shipped and
    the coordinator ruled out, 2026-12-03) -> ``test_the_count_line_reaches_the_agent_as_served`` red on the missing
    "Pro includes more"; the other eight stay green.
Non-vacuity: the served bodies carry three locked plan steps, two locked check rows, their plans and the
runs-without line, and the full profile shows them.
"""

from __future__ import annotations

import asyncio
import copy
import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest


SHAPES = json.loads(
    (Path(__file__).parent / "fixtures" / "research_server_shapes.json").read_text(encoding="utf-8")
)
NAMES = "Trader, Quant and Pro"
RUNS_WITHOUT = (
    f"Nearby settings and re-pick are included on {NAMES}. The rest of the Check runs on Free. "
    "Plans are changed in the Keel web app."
)
LOCKS = (
    ("grid", "SettingsGrid", "Every setting"),
    ("repick", "RepickSettings", "Re-picking the settings as you go"),
    ("nearby", "Neighbours", "Nearby settings"),
)


def _locked_rows() -> list[dict]:
    return [
        {
            "step": sid,
            "unit": "feature:research_repick",
            "moment": "repick_gate",
            "words": f"{label}: included on {NAMES}.",
            "example": {
                "share_id": "AchkV3oct19eightOfTen01",
                "title": "Keel's Check",
                "view": 5,
                "step": name,
            },
            "name": name,
            "question": "Is your setting a lone peak?",
            "more": NAMES,
        }
        for sid, name, label in LOCKS
    ]


def _plan_body() -> dict:
    """keel-api's plan answer for a Free Check that runs without re-picking (D-198), on an agent surface."""
    body = copy.deepcopy(SHAPES["plan"])
    for sid, name, label in LOCKS:
        body["steps"].append(
            {
                "after": 0, "id": sid, "kind": "analysis", "label": label, "not_valid": 0, "ranges": None,
                "refused": None, "reused": 0, "runnable": False, "step": name, "to_run": 0, "words": None,
                "locked": {"unit": "feature:research_repick", "words": f"{label}: included on {NAMES}.",
                           "more": NAMES},
            }
        )  # fmt: skip
    body["locked"] = _locked_rows()
    body["issues"] = [
        *(body.get("issues") or []),
        {
            "code": "STUDY_PLAN_STEP_NOT_INCLUDED",
            "path": "/steps/repick",
            "severity": "warning",
            "message": "Re-picking the settings as you go: not included in this account's plan.",
        },
    ]
    body["words"] = {**body["words"], "runs_without": RUNS_WITHOUT}
    return body


def _study_body() -> dict:
    """keel-api's study read of that Check, run on Free: its re-picking and Nearby rows are locked for the reader."""
    body = copy.deepcopy(SHAPES["study_done"])
    for row in body["checks"]["rows"]:
        if str(row.get("ref", "")).split(".", 1)[0] in ("repick", "nearby"):
            row["locked"] = True
            row["met"] = None
    body["locked"] = [r for r in _locked_rows() if r["step"] in ("repick", "nearby")]
    return body


def _call(profile: str, tool: str, args: dict, body: dict):
    from keel.tools.outcomes._toolsets import research_served_context

    def post(self, path, *, json=None, headers=None, **params):
        return copy.deepcopy(body)

    def get(self, path, *, headers=None, **params):
        return copy.deepcopy(body)

    async def go():
        from keel.mcp.server import create_server

        return await create_server().call_tool(tool, args)

    saved = os.environ.get("KEEL_SERVER_PROFILE")
    os.environ["KEEL_SERVER_PROFILE"] = profile
    try:
        with (
            research_served_context(True),
            patch("keel.client.KeelClient.post", post),
            patch("keel.client.KeelClient.get", get),
        ):
            return asyncio.run(go())
    finally:
        if saved is None:
            os.environ.pop("KEEL_SERVER_PROFILE", None)
        else:
            os.environ["KEEL_SERVER_PROFILE"] = saved


def _everything(result) -> str:
    """All a result carries, as one string: its text blocks, structuredContent and _meta (the card's data)."""
    text = "\n".join(getattr(block, "text", "") or "" for block in result.content or [])
    meta = getattr(result, "meta", None) or getattr(result, "_meta", None) or {}
    return "\n".join(
        [text, json.dumps(result.structured_content or {}), json.dumps(meta, default=str)]
    )


def _plan(profile: str):
    return _call(profile, "keel_research_plan", {"template": "check"}, _plan_body())


def _study(profile: str):
    return _call(
        profile, "keel_research_get", {"study_id": "stu_chkv3000000000000000000000"}, _study_body()
    )


#: What names another plan in the served bodies (the rows' plans, and the runs-without sentence's two halves).
OTHER_PLAN_MARKS = (
    f"included on {NAMES}",
    NAMES,
    "runs on Free",
)
#: The one line a ready plan gains: what it runs without, by the served step labels, no plan named.
RUNS_WITHOUT_LINE = "This account's plan runs this Check without: Every setting, Re-picking the settings as you go, Nearby settings."
SCOPE = {
    "study_types": {"included": ["check"], "not_included": ["map", "entries", "signal", "compare"]},
    "check_runs_without": ["repick", "nearby"],
    "map_max_settings": None,
    "studies": {"used": 1, "limit": 2, "resets_at": "2026-12-30"},
    "days": {"first": "2023-05-12", "last": "2026-12-02"},
}


def _text(result) -> list[str]:
    """The answer's lines as the model reads them, after the card preface every card-backed result opens with."""
    from keel.tools.outcomes._mcp_adapter import CARD_SHOWN_LINE

    text = "\n".join(getattr(b, "text", "") or "" for b in result.content or [])
    return text.removeprefix(CARD_SHOWN_LINE).lstrip("\n").splitlines()


def _paid_names(said: str) -> list[str]:
    """Every place ``said`` names a paid plan (the policy scan's own reader, ``PAID_PLAN_NAME_RE``)."""
    from ._surface_fixtures import PAID_PLAN_NAME_RE

    return sorted({m.group(0) for m in PAID_PLAN_NAME_RE.finditer(said)})


def test_listed_plan_keeps_every_row_and_names_no_other_plan() -> None:
    body = {**_plan_body(), "scope": SCOPE, "ready": True}
    result = _call("listed", "keel_research_plan", {"template": "check"}, body)
    said = _everything(result)
    for mark in OTHER_PLAN_MARKS:
        assert mark not in said, mark
    # SC-6: this fixture's count line names no plan ("Counts as 1 of your 400 studies …"), so nothing the answer
    # carries names a paid plan; the count line that does name them is the arm below
    assert not _paid_names(said)
    # SC-5: nothing is hidden. The three steps the plan runs without are in the data, each with its plain words ...
    structured = result.structured_content
    # `scope` passes through (the channel leaves out a null: `map_max_settings` on a plan with no Settings map)
    assert structured["ready"] is True
    assert structured["scope"] == {k: v for k, v in SCOPE.items() if v is not None}
    locked = {s["id"]: s["locked"] for s in structured["steps"] if s.get("locked")}
    assert set(locked) == {"grid", "repick", "nearby"}
    assert locked["nearby"] == {
        "unit": "feature:research_repick",
        "words": "Nearby settings: not included in this account's plan.",
    }
    assert [row["step"] for row in structured["locked"]] == ["grid", "repick", "nearby"]
    assert all("more" not in row for row in structured["locked"])
    # ... and in the text: the Steps line names them once, and exactly one line says what the plan runs without
    lines = _text(result)
    assert lines.count(RUNS_WITHOUT_LINE) == 1
    steps = next(line for line in lines if line.startswith("Steps ("))
    assert (
        "Every setting, Re-picking the settings as you go, Nearby settings: not included in this account's plan"
        in steps
    )
    assert lines.index(RUNS_WITHOUT_LINE) == lines.index(steps) + 1
    assert lines[-2].endswith("runs this plan.")


def test_listed_study_read_keeps_its_locked_check_rows_and_names_no_plan() -> None:
    result = _study("listed")
    said = _everything(result)
    assert f"included on {NAMES}" not in said and NAMES not in said
    assert not _paid_names(said)
    # the locked check row is there (it was removed), and its locked row says the plain fact
    assert "Sharpe re-picking the settings every 30 days" in said
    assert "Sharpe a day late" in said  # not vacuous: the rows the reader's plan runs stay
    rows = result.structured_content.get("locked") or []
    assert [row["words"] for row in rows] == [
        "Re-picking the settings as you go: not included in this account's plan.",
        "Nearby settings: not included in this account's plan.",
    ]
    assert all("more" not in row for row in rows)


def test_control_full_profile_keeps_them() -> None:
    """Control (green through the seeds): the full profile is the D-422 surface, so the rows and their plans reach
    the agent and the card as served; the arms above test what the listed profile changes, not an absence in the
    served bodies."""
    plan = _everything(_plan("full"))
    assert RUNS_WITHOUT in plan and "Every setting" in plan and RUNS_WITHOUT_LINE not in plan
    study = _everything(_study("full"))
    assert (
        f"included on {NAMES}" in study and "Sharpe re-picking the settings every 30 days" in study
    )


def _finding_body() -> tuple[dict, str]:
    body = _plan_body()
    wall = (
        "Signal studies are included on Quant and Pro. Free runs the Check, which covers costs, delay and chance. "
        "Plans are changed in the Keel web app."
    )
    body["run_allowed"] = False
    body["words"] = {**body["words"], "limit": wall}
    body["limits"] = [
        {"unit": "feature:research_template_signal", "moment": "template_gate", "steps": [],
         "remedy": {"kind": "other_template", "included": ["check"],
                    "actions": [{"label": "Start a Check", "template": "check"}]}}
    ]  # fmt: skip
    body["plan_fit"] = {
        "fits": False,
        "findings": [
            {"code": "STUDY_PLAN_TEMPLATE_NOT_INCLUDED", "unit": "feature:research_template_signal",
             "what": wall, "more_plans": ["Quant", "Pro"], "way": None}
        ],
    }  # fmt: skip
    return body, wall


def test_control_a_finding_still_names_the_plans_in_the_served_clause() -> None:
    """MC D-14, R6: a limit the person reaches names the plans on every client, the listed one included: the served
    wall leads the text, and ``plan_fit`` rides as served with its ``more_plans``. The rows' own plans still leave:
    a finding names plans in the served clause and nowhere else."""
    body, wall = _finding_body()
    result = _call("listed", "keel_research_plan", {"template": "signal"}, body)
    said = _everything(result)
    assert _text(result)[0] == wall  # the finding leads
    assert "Start a Check" in said  # the remedy rides beside it
    structured = result.structured_content
    assert structured["plan_fit"]["findings"][0]["more_plans"] == ["Quant", "Pro"]
    assert structured["ready"] is False
    assert f"included on {NAMES}" not in said and NAMES not in said  # the locked rows name none
    # outside the served clause, the one place a plan is named is the finding's own `more_plans`
    rest = said.replace(wall, "").replace(json.dumps(wall)[1:-1], "")
    assert _paid_names(rest) == []


def test_more_plans_outside_a_finding_is_not_served() -> None:
    """A ready answer names no other plan even if a ``plan_fit`` rode it: ``more_plans`` leaves with the rest."""
    from keel.tools.outcomes._research_commands import strip_other_plans

    body = {**_plan_body(), "plan_fit": {"fits": True, "findings": [{"more_plans": ["Pro"]}]}}
    assert strip_other_plans(body)["plan_fit"] == {"fits": True, "findings": [{}]}


def test_the_count_line_reaches_the_agent_as_served() -> None:
    """Spec 14 SC-6 as amended (D-14, D-321): keel-api's count line names the plans that include more ("Used 0 of 40
    studies; resets Dec 18. Pro includes more. Plans are changed in the Keel web app.") and the listed profile
    serves it byte for byte, as it ships today. The no-plan form beside it (``words.card_allowance``, D-381) is the
    card's and is never read in its place. On a ready answer that line is the ONE place a paid plan is named."""
    from keel.tools.outcomes._research_commands import strip_other_plans

    named = "Used 0 of 40 studies; resets Dec 18. Pro includes more. Plans are changed in the Keel web app."
    plain = "Used 0 of 40 studies; resets Dec 18."
    body = _plan_body()
    body["words"] = {**body["words"], "allowance": named, "card_allowance": plain}
    result = _call("listed", "keel_research_plan", {"template": "check"}, body)
    assert _text(result).count(named) == 1  # the text's count line, as served
    assert result.structured_content["words"]["allowance"] == named
    said = _everything(result)
    assert _paid_names(named)  # not vacuous: the reader finds the clause's plan
    assert (
        _paid_names(said.replace(named, "")) == []
    )  # and it is named nowhere else on a ready answer
    # a finding too: the count line beside its wall is the served one
    found, _ = _finding_body()
    found["words"] = {**found["words"], "allowance": named, "card_allowance": plain}
    assert strip_other_plans(found)["words"]["allowance"] == named
    assert strip_other_plans(found)["words"]["card_allowance"] == plain
    # control: with no card form served the line is the same
    del body["words"]["card_allowance"]
    assert strip_other_plans(body)["words"]["allowance"] == named


def test_seeded_a_restored_plan_name_reds_the_ready_arm(monkeypatch) -> None:
    """Proof the ready arm can fail: with the rows left as served (their plans restored), the same reading finds
    the plan names the arm above asserts absent."""
    from keel.tools.outcomes import _research_commands as rc

    monkeypatch.setattr(rc, "_row_without_plan_names", lambda row: row)
    said = _everything(_plan("listed"))
    assert f"included on {NAMES}" in said and _paid_names(said)


@pytest.mark.parametrize("profile", ("full", "listed"))
def test_the_strip_never_changes_the_served_body(profile: str) -> None:
    from keel.tools.outcomes._research_commands import strip_other_plans

    body = _plan_body()
    before = json.dumps(body, sort_keys=True)
    strip_other_plans(body)
    assert json.dumps(body, sort_keys=True) == before
