"""Research answers per host: every host but ChatGPT reads the plans a row, a step or a count names, as keel-api
serves them; ChatGPT (and Codex) reads the same answer with no plan named but the account's own (ASQ-9, ASQ-18 and
O-2, agent-surface-quality review C M1 and C4, 2026-12-21; it replaces research spec 14 SC-6's "the listed profile
names no other plan outside a limit", Q-8791, which was the over-wide reading ASQ-7 and ASQ-9 replaced).

keel-api serves an agent's plan and study read with the reader's locked rows, each naming the plans that include it
("Nearby settings: included on Trader, Quant and Pro.", ``locked[].more``), the plan's ``words.runs_without``, the
count line's more clause at or near the limit, and a finding's wall. ``_research_commands.call`` passes every answer
through ONE boundary, :func:`answer_for_host`, keyed on ``keel.plans_link.plans_shown`` (never on the profile):

* claude.ai, Claude Code, the local server and the CLI: the answer as served, on the listed profile and the full one.
* ChatGPT and Codex: every row, step and finding stays (nothing is hidden, spec 14 SC-5), no field names another
  plan or carries the plans link, and every fact OpenAI's rule allows stays in ``plans_link``'s owned words (founder
  2026-12-21): ``more`` leaves a locked row and its words say "not included in this account's plan"; the count line
  keeps its count and reset and says "Other plans include more."; a finding's wall and ``what`` say "… not included
  in this account's plan. Other plans include it." and what the account's plan runs; "Plans are changed in the Keel
  web app." reads "Plans are managed in the Keel web app."; every ``more_plans`` is empty, with
  ``other_plans_include_more: true`` beside one the server had filled.

Each arm drives the real server (``create_server().call_tool``: the handler, the envelope, the channel reducer, the
adapter) over a served body, and reads everything the result carries: the text, ``structuredContent`` and ``_meta``
(the card's).

SEEDS (each applied and reversed by exact edit, md5 checked, 2026-12-21; ``PYTHONDONTWRITEBYTECODE=1``):
  * ``answer_for_host`` keyed on the listed profile again (``strip_other_plans(env) if is_listed_profile() else env``,
    the tree before) -> 18 red here: every listed arm of the hosts that read plans (their plans gone: the rows, the
    finding, the count line) and every ``full`` + ChatGPT arm (its plans back); the listed ChatGPT arms stay green.
  * ``_strip`` returning a string as served (the text rule off) -> 13 red here: every ChatGPT count-line and finding
    arm (the more clause, the wall's plans and "Plans are changed in the Keel web app." are back) and the document
    arm; the row arms, which the row rule covers, and every shown arm stay green.
  * ``answer_for_host`` returning its input on every host -> 21 red here: every ChatGPT arm; every shown arm green.
  * ``_row_without_plan_names`` returning the row as served: in this file,
    ``test_seeded_a_restored_plan_name_reds_the_chatgpt_arm``.
Non-vacuity: the served bodies carry three locked plan steps, two locked check rows, their plans, the runs-without
line and a count line with its clause, and every host but ChatGPT shows them (the control arms).
"""

from __future__ import annotations

import asyncio
import copy
import json
import os
import re
from pathlib import Path
from unittest.mock import patch

import pytest
from keel import plans_link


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


def _plan(profile: str, client: str | None = None):
    with plans_link.client_context(client):
        return _call(profile, "keel_research_plan", {"template": "check"}, _plan_body())


def _study(profile: str, client: str | None = None):
    with plans_link.client_context(client):
        return _call(
            profile,
            "keel_research_get",
            {"study_id": "stu_chkv3000000000000000000000"},
            _study_body(),
        )


#: What names another plan in the served bodies (the rows' plans, and the runs-without sentence).
OTHER_PLAN_MARKS = (
    f"included on {NAMES}",
    NAMES,
    "Plans are changed",
)
#: The one line a ready plan gains where the served runs-without sentence is not shown: what it runs without, by the
#: served step labels, no plan named.
RUNS_WITHOUT_LINE = "This account's plan runs this Check without: Every setting, Re-picking the settings as you go, Nearby settings."
SCOPE = {
    "study_types": {"included": ["check"], "not_included": ["map", "entries", "signal", "compare"]},
    "check_runs_without": ["repick", "nearby"],
    "map_max_settings": None,
    "studies": {"used": 1, "limit": 2, "resets_at": "2026-12-30"},
    "days": {"first": "2023-05-12", "last": "2026-12-02"},
}
#: keel-api's runs-without sentence (``RUNS_WITHOUT``) as ChatGPT reads it: the same facts in ``plans_link``'s owned
#: words, no plan named but the account's own.
RUNS_WITHOUT_PLAIN = (
    "Nearby settings and re-pick are not included in this account's plan. Other plans include it. The rest of the "
    "Check runs on Free. Plans are managed in the Keel web app."
)
#: The hosts that read plans (``plans_link.plans_shown``), each on the profile it is served: the CLI and the local
#: server (full, nothing bound), a hosted session with no claim, claude.ai and Claude Code (listed).
SHOWN = (("full", None), ("listed", None), ("listed", "Claude"), ("listed", "Claude Code"))
#: The hosts that read none (OpenAI's directory, O1 §5.1), on the listed profile and, were one ever bound there, the
#: full one: the boundary reads the host, never the profile.
WITHHELD = (
    ("listed", "ChatGPT"),
    ("listed", "Codex"),
    ("listed", " chatgpt "),
    ("full", "ChatGPT"),
)


def _text(result) -> list[str]:
    """The answer's lines as the model reads them, after the card preface every card-backed result opens with."""
    from keel.tools.outcomes._mcp_adapter import CARD_SHOWN_LINE

    text = "\n".join(getattr(b, "text", "") or "" for b in result.content or [])
    return text.removeprefix(CARD_SHOWN_LINE).lstrip("\n").splitlines()


def _plan_names(said: str, own: str = "Free") -> list[str]:
    """Every catalogue plan ``said`` names other than ``own`` (the names from plans.yaml, never a literal)."""
    from . import _plan_catalog as cat

    names = [n for n in cat.all_plan_names() if n != own]
    return sorted({m.group(0) for m in re.finditer(r"\b(?:" + "|".join(names) + r")\b", said)})


@pytest.mark.parametrize("profile,client", WITHHELD, ids=repr)
def test_chatgpt_plan_keeps_every_row_and_names_no_other_plan(profile, client) -> None:
    body = {**_plan_body(), "scope": SCOPE, "ready": True}
    with plans_link.client_context(client):
        result = _call(profile, "keel_research_plan", {"template": "check"}, body)
    said = _everything(result)
    for mark in OTHER_PLAN_MARKS:
        assert mark not in said, mark
    assert _plan_names(said) == []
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
    # the served runs-without sentence stays, its plans withheld: what is not in the plan, that other plans include
    # it, what the plan runs, and where plans are managed (founder 2026-12-21: every allowed fact)
    assert lines.count(RUNS_WITHOUT_PLAIN) == 1 and RUNS_WITHOUT_LINE not in lines
    steps = next(line for line in lines if line.startswith("Steps ("))
    assert (
        "Every setting, Re-picking the settings as you go, Nearby settings: not included in this account's plan"
        in steps
    )
    assert lines.index(RUNS_WITHOUT_PLAIN) == lines.index(steps) + 1
    assert structured["words"]["runs_without"] == RUNS_WITHOUT_PLAIN
    assert any(line.endswith("runs this plan.") for line in lines[-3:])
    # the issue that says a step is not included stays, in its own words
    assert "Re-picking the settings as you go: not included in this account's plan." in said


@pytest.mark.parametrize("profile,client", WITHHELD, ids=repr)
def test_chatgpt_study_read_keeps_its_locked_check_rows_and_names_no_plan(profile, client) -> None:
    result = _study(profile, client)
    said = _everything(result)
    assert f"included on {NAMES}" not in said and NAMES not in said
    assert _plan_names(said) == []
    # the locked check row is there, and its locked row says the plain fact
    assert "Sharpe re-picking the settings every 30 days" in said
    assert "Sharpe a day late" in said  # not vacuous: the rows the reader's plan runs stay
    rows = result.structured_content.get("locked") or []
    assert [row["words"] for row in rows] == [
        "Re-picking the settings as you go: not included in this account's plan.",
        "Nearby settings: not included in this account's plan.",
    ]
    assert all("more" not in row for row in rows)


@pytest.mark.parametrize("profile,client", SHOWN, ids=repr)
def test_every_other_host_keeps_the_rows_and_their_plans(profile, client) -> None:
    """ASQ-9 (review C4): claude.ai on the listed profile reads what the CLI reads: the rows and their plans as
    served (D-422). Until 2026-12-21 the strip keyed on the listed profile, so claude.ai lost "included on Trader,
    Quant and Pro" on a ready plan's steps and a study read's locked rows while the CLI kept them. Also the control
    of the ChatGPT arms above: they test what that host changes, not an absence in the served bodies."""
    plan = _everything(_plan(profile, client))
    assert RUNS_WITHOUT in plan and "Every setting" in plan and RUNS_WITHOUT_LINE not in plan
    assert f"Nearby settings: included on {NAMES}." in plan
    structured = _plan(profile, client).structured_content
    assert {row["more"] for row in structured["locked"]} == {NAMES}
    study = _everything(_study(profile, client))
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


#: The same wall where plans are not shown: the fact, and what the account's own plan runs.
FINDING_PLAIN = (
    "Signal studies are not included in this account's plan. Other plans include it. Free runs the Check, which "
    "covers costs, delay and chance. Plans are managed in the Keel web app."
)


@pytest.mark.parametrize("profile,client", SHOWN, ids=repr)
def test_a_finding_names_the_plans_in_the_served_clause(profile, client) -> None:
    """MC D-14, R6: a limit the person reaches names the plans on every host that reads plans: the served wall leads
    the text, and ``plan_fit`` rides as served with its ``more_plans``."""
    body, wall = _finding_body()
    with plans_link.client_context(client):
        result = _call(profile, "keel_research_plan", {"template": "signal"}, body)
    said = _everything(result)
    assert _text(result)[0] == wall  # the finding leads
    assert "Start a Check" in said  # the remedy rides beside it
    structured = result.structured_content
    assert structured["plan_fit"]["findings"][0]["what"] == wall
    assert structured["plan_fit"]["findings"][0]["more_plans"] == ["Quant", "Pro"]
    assert structured["ready"] is False


@pytest.mark.parametrize("profile,client", WITHHELD, ids=repr)
def test_a_finding_on_chatgpt_says_the_fact_and_names_no_plan(profile, client) -> None:
    """Review C M1 (a): the finding's ``what`` (and ``way``) reached ChatGPT as served, "Signal studies are included
    on Quant and Pro. … Plans are changed in the Keel web app.", because only ``words.*`` was cleaned. Now the wall,
    the finding and the card's copy say the fact, the account's own plan's alternative stays, and the remedy rides."""
    body, wall = _finding_body()
    body["plan_fit"]["findings"][0]["way"] = {
        "words": "A Check of the same strategy runs on your plan now. Quant and Pro include it.",
        "call": {"tool": "keel_research_plan", "args": {"template": "check"}},
    }
    with plans_link.client_context(client):
        result = _call(profile, "keel_research_plan", {"template": "signal"}, body)
    said = _everything(result)
    assert _text(result)[0] == FINDING_PLAIN  # the finding leads, the fact kept
    assert "Start a Check" in said
    structured = result.structured_content
    finding = structured["plan_fit"]["findings"][0]
    assert finding["what"] == FINDING_PLAIN and finding["more_plans"] == []
    assert finding["other_plans_include_more"] is True  # the fact its emptied names stood for
    assert finding["way"]["words"] == (
        "A Check of the same strategy runs on your plan now. Other plans include it."
    )
    assert structured["words"]["limit"] == FINDING_PLAIN
    assert structured["ready"] is False
    assert _plan_names(said) == [] and "Plans are changed" not in said and "included on" not in said
    assert _text(result)[0].count("Other plans include it.") == 1  # said once in the wall
    assert (
        "Free runs the Check" in said
    )  # the account's own plan, in a sentence about itself, stays


def test_more_plans_is_emptied_wherever_it_is_served() -> None:
    """The names list keeps its key and loses its names (as every other limit answer's ``more_plans`` on ChatGPT),
    on a ready answer and on a finding alike; ``higher_plans`` (names with their numbers) leaves whole."""
    from keel.tools.outcomes._research_commands import strip_other_plans

    body = {
        **_plan_body(),
        "plan_fit": {"fits": True, "findings": [{"more_plans": ["Pro"]}]},
        "limits": [{"unit": "research_studies", "more_plans": ["Pro"], "higher_plans": [{"plan": "pro"}]}],
    }  # fmt: skip
    out = strip_other_plans(body)
    kept = {"more_plans": [], "other_plans_include_more": True}
    assert out["plan_fit"] == {"fits": True, "findings": [kept]}
    assert out["limits"] == [{"unit": "research_studies", **kept}]
    # an empty served list is the top plan's: nothing is added
    assert strip_other_plans({"limits": [{"more_plans": []}]}) == {"limits": [{"more_plans": []}]}


#: keel-api's count line at or near the limit (``research.words.agent_study_status`` with its more clause, D-321),
#: and an older form of it; ``plain`` is each with the clause off.
COUNT_LINES = (
    (
        "1 of 2 studies left; resets Jan 14. Trader, Quant and Pro include more. Planning, reading, saving and runs "
        "that reuse every result do not count.",
        "1 of 2 studies left; resets Jan 14. Other plans include more. Planning, reading, saving and runs that "
        "reuse every result do not count.",
    ),
    (
        "Used 0 of 40 studies; resets Dec 18. Pro includes more. Plans are changed in the Keel web app.",
        "Used 0 of 40 studies; resets Dec 18. Other plans include more. Plans are managed in the Keel web app.",
    ),
)


@pytest.mark.parametrize("named,plain", COUNT_LINES)
@pytest.mark.parametrize("profile,client", SHOWN, ids=repr)
def test_the_count_line_reaches_every_other_host_as_served(profile, client, named, plain) -> None:
    """Spec 14 SC-6 as amended (D-14, D-321): keel-api's count line names the plans that include more at or near the
    limit, and every host that reads plans is served it byte for byte. The no-plan form beside it
    (``words.card_allowance``, D-381) is the card's and is never read in its place."""
    body = _plan_body()
    body["words"] = {**body["words"], "allowance": named, "card_allowance": plain}
    with plans_link.client_context(client):
        result = _call(profile, "keel_research_plan", {"template": "check"}, body)
    assert _text(result).count(named) == 1  # the text's count line, as served
    assert result.structured_content["words"]["allowance"] == named
    assert _plan_names(named)  # not vacuous: the reader finds the clause's plan


@pytest.mark.parametrize("named,plain", COUNT_LINES)
@pytest.mark.parametrize("profile,client", WITHHELD, ids=repr)
def test_the_count_line_on_chatgpt_keeps_the_count_and_the_reset(
    profile, client, named, plain
) -> None:
    """Review C M1 (b): a READY plan serves no finding and no ``limits[]`` entry, so the strip that waited for one to
    name plans never fired, and ChatGPT read "Pro includes more. Plans are changed in the Keel web app." on every
    plan near its limit. The clause now leaves by the catalogue's names; the count, the reset and what does not
    count are the served words."""
    body = _plan_body()
    body["words"] = {**body["words"], "allowance": named, "card_allowance": plain}
    with plans_link.client_context(client):
        result = _call(profile, "keel_research_plan", {"template": "check"}, body)
    assert _text(result).count(plain) == 1 and named not in "\n".join(_text(result))
    assert result.structured_content["words"]["allowance"] == plain
    said = _everything(result)
    assert _plan_names(said) == [] and "Plans are changed" not in said
    assert "Other plans include more." in said  # the fact the clause stood for, no plan named


def test_seeded_a_restored_plan_name_reds_the_chatgpt_arm(monkeypatch) -> None:
    """Proof the ChatGPT row arm can fail: with the rows left as served (``more`` restored), the same reading finds
    the plan names the arm above asserts absent."""
    from keel.tools.outcomes import _research_commands as rc

    monkeypatch.setattr(rc, "_row_without_plan_names", lambda row: row)
    said = _everything(_plan("listed", "ChatGPT"))
    assert NAMES in said and _plan_names(said)


@pytest.mark.parametrize("client", (None, "Claude", "ChatGPT"))
def test_the_boundary_never_changes_the_served_body(client) -> None:
    from keel.tools.outcomes._research_commands import answer_for_host

    body = _plan_body()
    before = json.dumps(body, sort_keys=True)
    with plans_link.client_context(client):
        out = answer_for_host(body)
    assert json.dumps(body, sort_keys=True) == before
    assert (out is body) is (
        client != "ChatGPT"
    )  # as served, the same object, wherever plans are shown


def test_the_document_a_plan_was_built_from_is_never_rewritten() -> None:
    """``source`` is sent back byte for byte as an edit's base, so the text rule never reads it."""
    from keel.tools.outcomes._research_commands import strip_other_plans

    source = "study/1\n# Plans are changed in the Keel web app. Trader and Pro include more.\n"
    out = strip_other_plans({"source": source, "words": {"limit": f"A wall. {source}"}})
    assert out["source"] == source
    assert out["words"]["limit"] == (
        "A wall. study/1\n# Plans are managed in the Keel web app. Other plans include more.\n"
    )
