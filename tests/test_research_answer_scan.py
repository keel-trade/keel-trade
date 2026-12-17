"""The policy scan over every study answer shape, for each plan, on the listed profile (research spec 14 §4 items 4
and 12, §3.3; Q-8790, Q-8791).

Spec 14 changed what the directory connector says about plans: a ready answer says what the account's plan runs
without and names no other plan (SC-5, SC-6), and a plan the account's plan does not run leads with the served
clause that names them (SC-4, R6). This renders each answer shape of §3.3 through the real server
(``create_server().call_tool`` on the listed profile) for a Free, a Trader, a Quant and a Pro caller, each fixture's
plan names read from ``libs/platform_auth/plans.yaml`` (never a literal), and holds every one to:

  (a) ``FORBIDDEN_TEXT_RE`` (07 §8.4's word table) finds nothing in the lines this batch adds or moves: the
      not-ready lead and its ``Noted:`` framing, the runs-without line, the finding's lead, its way line and the
      ``Planned, not run here`` line's own words. A served validator message, a footing or a field name is not the
      scan's subject (07 §8.4 governs titles, descriptions, schema text and the help topic; rule words such as
      "trades" in ``STUDY_ADDRESS_INERT`` and the footing's "the coins … trades" ship today);
  (b) ``plan_name_violations`` finds nothing: a plan is named in the served clause, with exactly the served names;
  (c) on a READY answer a paid plan is named only in the served study-count line (``words.allowance``, D-14's
      clause beside a count, served byte for byte: spec 14 SC-6 as amended), and ``scope`` on every answer names
      none;
  (d) a finding names plans in the served clause (and its own ``more_plans``), in the served study-count line its
      data carries, and nowhere else;
  (e) the top plan's answers name no plan;
  (f) no rendered study rule names a CLI command (``keel research …``): every catalog code as a not-ready plan
      renders it, ``STUDY_STEP_UNKNOWN`` with its served fix among them.

SEEDS (in this file, each a control beside the arm it proves; and by edit, reversed, 2026-12-03):
  * (c): ``test_seeded_c_a_row_left_as_served_…`` leaves the locked rows as served (``_row_without_plan_names``
    patched to identity) and ``test_seeded_c_the_served_runs_without_sentence_…`` lets keel-api's runs-without
    sentence through (``_OTHER_PLAN_WORDS`` emptied): each time the same reader finds a plan name on the ready
    answer OUTSIDE the count line. The control is in (c) itself: the count line's clause names the plans and the
    arm is green. By edit (2026-12-03, reversed): ``strip_other_plans`` returning its input -> (b), (c) and (d) red
    for the plans whose rows name plans; ``strip_other_plans`` reading ``words.card_allowance`` into
    ``words.allowance`` (the swap this file once pinned) -> (c) and (d) red for Free, Trader and Quant on "the
    count line is served as is" (6 red, 12 green), green for Pro, the top plan, whose count line has no clause.
  * (d): ``test_seeded_d_…`` adds a plan name outside the served clause and ``plan_name_violations`` reports it.
Non-vacuity: ``test_every_shape_was_rendered`` counts the answers per shape and per plan.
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
from keel.errors import join_plan_names, translate_http_error

from . import _plan_catalog as cat
from ._surface_fixtures import PAID_PLAN_NAME_RE, plan_name_violations
from .test_policy_scan import FORBIDDEN_TEXT_RE
from .test_research_listed_strip import _call, _plan_body


PLANS = [("free", cat.catalog()["catalog"]["free"]), *cat.paid_rows()]
TOP = PLANS[-1][0]
REF = "str_momrot0000000000000000000@3"
SUBJECT = f'Strategy("{REF}")'
TEMPLATES = {
    "map": "Settings maps",
    "signal": "Signal studies",
    "entries": "Entries and exits studies",
    "compare": "Compare studies",
}
CHANGED = "Plans are changed in the Keel web app."
CLI_RE = re.compile(r"\bkeel (?:research|strategy|backtest|help|plan)\b")
RENDERED: dict[tuple[str, str], int] = {}


def _own(plan: str) -> str:
    return cat.display_name(plan, dict(PLANS)[plan])


def _more(plan: str, unit: str) -> list[str]:
    return cat.names(cat.higher_plans(plan, unit, dict(PLANS)[plan]))


def _has(plan: str, unit: str) -> bool:
    return cat._value(plan, dict(PLANS)[plan], unit) > 0


def _scope(plan: str) -> dict:
    kinds = ["check", *TEMPLATES]
    included = [k for k in kinds if _has(plan, f"feature:research_template_{k}")]
    return {
        "study_types": {
            "included": included,
            "not_included": [k for k in kinds if k not in included],
        },
        "check_runs_without": [] if _has(plan, "feature:research_repick") else ["repick", "nearby"],
        "map_max_settings": int(cat._value(plan, dict(PLANS)[plan], "research_backtests_max"))
        if _has(plan, "feature:research_template_map")
        else None,
        "studies": {"used": 1, "limit": 2, "resets_at": "2026-12-30"},
        "days": {"first": "2023-05-12", "last": "2026-12-02"},
    }


def _ready(plan: str) -> tuple[dict, list[str]]:
    """keel-api's Check plan for ``plan``: on a plan without re-picking, the three steps it runs without, each row
    naming the plans that include it, the runs-without sentence and the count line that names them (D-321, D-422)."""
    body = _plan_body()
    more = _more(plan, "feature:research_repick")
    if more:
        names = join_plan_names(more)
        for row in [*body["locked"], *(s["locked"] for s in body["steps"] if s.get("locked"))]:
            label = row["words"].split(":", 1)[0]
            row["words"], row["more"] = f"{label}: included on {names}.", names
        body["words"]["runs_without"] = (
            f"Nearby settings and re-pick are included on {names}. The rest of the Check runs on {_own(plan)}. "
            f"{CHANGED}"
        )
    else:
        body["steps"] = [s for s in body["steps"] if not s.get("locked")]
        body["locked"], body["issues"] = [], []
        body["words"].pop("runs_without", None)
    studies = _more(plan, "research_studies")
    plain = "Used 1 of 2 studies; resets Dec 30."
    if studies:
        clause = f"{join_plan_names(studies)} include{'s' if len(studies) == 1 else ''} more."
        body["words"].update(allowance=f"{plain} {clause} {CHANGED}", card_allowance=plain)
    else:
        body["words"]["allowance"] = plain
    return {**body, "scope": _scope(plan), "ready": True}, studies


def _wall(what: str, more: list[str], own: str, tail: str = "") -> str:
    head = f"{what} are included on {join_plan_names(more)}. " if more else ""
    return f"{head}{tail}{CHANGED}".strip()


def _finding(plan: str, kind: str) -> tuple[dict, list[str]]:
    unit = f"feature:research_template_{kind}"
    more = _more(plan, unit)
    wall = _wall(
        TEMPLATES[kind],
        more,
        _own(plan),
        f"{_own(plan)} runs the Check, which covers costs, delay and chance. ",
    )
    way = {
        "words": "A Check of the same strategy runs on your plan now.",
        "call": {
            "tool": "keel_research_plan",
            "args": {"template": "check", "subjects": [SUBJECT]},
        },
    }
    body, _ = _ready(plan)
    body.update(run_allowed=False, ready=False)
    body["words"]["limit"] = wall
    body["limits"] = [{"unit": unit, "code": "STUDY_PLAN_TEMPLATE_NOT_INCLUDED", "moment": "template_gate",
                       "steps": [], "remedy": {"kind": "other_template", "words": way["words"],
                                               "plan_form": way["call"]["args"]}}]  # fmt: skip
    body["plan_fit"] = {"fits": False, "findings": [
        {"code": "STUDY_PLAN_TEMPLATE_NOT_INCLUDED", "unit": unit, "what": wall, "more_plans": more, "way": way}
    ]}  # fmt: skip
    return body, more


def _sized(plan: str, unit: str, said: str) -> tuple[dict, list[str]]:
    """A map over the plan's size, or a study count that is used up: the served wall names the plans that include
    more (none at the top of the catalogue)."""
    more = _more(plan, unit)
    clause = (
        f"{join_plan_names(more)} include{'s' if len(more) == 1 else ''} more. " if more else ""
    )
    body, _ = _ready(plan)
    body.update(run_allowed=False, ready=False)
    body["words"]["limit"] = f"{said} {clause}{CHANGED}"
    body["limits"] = [{"unit": unit, "moment": "map_size", "steps": ["map"]}]
    body["plan_fit"] = {"fits": False, "findings": [
        {"code": "STUDY_PLAN_LIMIT", "unit": unit, "what": body["words"]["limit"], "more_plans": more, "way": None}
    ]}  # fmt: skip
    return body, more


def _refused(plan: str, issues: list[dict], args: dict):
    """A plan keel-api's checker refused (422), through the real server on the listed profile."""
    from keel.tools.outcomes._toolsets import research_served_context

    kind = "map"
    more = (
        []
        if _has(plan, f"feature:research_template_{kind}")
        else _more(plan, f"feature:research_template_{kind}")
    )
    detail = {
        "code": issues[0]["code"],
        "message": issues[0]["message"],  # as keel-api serves it (research_backend._plan_refusal_words)
        "issues": issues,
        "notes": [{"code": "STUDY_PLAN_END_MOVED", "path": "/run/days", "severity": "warning",
                   "message": "The days end on Dec 2, 2026, the last day Keel has data for."}],
        "scope": _scope(plan),
    }  # fmt: skip
    if more:
        detail["plan_fit"] = _finding(plan, kind)[0]["plan_fit"]
    raw = json.dumps({"detail": detail})

    def post(self, path, *, json=None, headers=None, **params):
        raise translate_http_error(422, raw)

    async def go():
        from keel.mcp.server import create_server

        return await create_server().call_tool("keel_research_plan", args)

    saved = os.environ.get("KEEL_SERVER_PROFILE")
    os.environ["KEEL_SERVER_PROFILE"] = "listed"
    try:
        with research_served_context(True), patch("keel.client.KeelClient.post", post):
            return asyncio.run(go()), more
    finally:
        if saved is None:
            os.environ.pop("KEEL_SERVER_PROFILE", None)
        else:
            os.environ["KEEL_SERVER_PROFILE"] = saved


ISSUES = [
    {"code": "STUDY_PLAN_HISTORY", "path": "/run/days", "severity": "error",
     "message": "Keel's 1h data starts on 2023-05-12; the days start on 2021-01-01.",
     "suggestion": "Start the days on 2023-05-12 or later."},
    {"code": "STUDY_COINS_UNKNOWN", "path": "/run/coins", "severity": "error",
     "message": "MOG is not a coin Keel has data for.", "valid": ["MOG-PERP", "MOGU"]},
]  # fmt: skip


def _shapes(plan: str) -> dict[str, tuple[object, list[str]]]:
    """Every answer shape for ``plan``: name -> (the MCP result, the plan names its served clause may carry)."""
    out: dict[str, tuple[object, list[str]]] = {}
    body, more = _ready(plan)
    out["ready"] = (_call("listed", "keel_research_plan", {"template": "check"}, body), more)
    out["not_ready"] = _refused(plan, ISSUES, {"template": "map", "subjects": [SUBJECT]})
    assert _lines(out["not_ready"][0])[0].startswith(
        "Not ready: 2 things to fix;"
    )  # the checker's refusal, not a form one
    for kind in TEMPLATES:
        if not _has(plan, f"feature:research_template_{kind}"):
            body, more = _finding(plan, kind)
            out[f"finding_{kind}"] = (
                _call("listed", "keel_research_plan", {"template": kind}, body),
                more,
            )
    body, more = _sized(plan, "research_backtests_max",
                        "This map has 500 settings; the most this account's plan can run is 25. Narrow an axis.")  # fmt: skip
    out["map_size"] = (_call("listed", "keel_research_plan", {"template": "map"}, body), more)
    body, more = _sized(plan, "research_studies",
                        "This study was not run and nothing was charged. You have used 2 of 2 studies; they reset "
                        "Dec 30.")  # fmt: skip
    out["studies_used_up"] = (
        _call("listed", "keel_research_plan", {"template": "check"}, body),
        more,
    )
    return out


def _said(result) -> str:
    """What the answer says to a model: the text block (without the appended error envelope) and structuredContent."""
    text = "\n".join(getattr(b, "text", "") or "" for b in result.content or []).partition("\n\n{")[
        0
    ]
    return text + "\n" + json.dumps(result.structured_content or {}, ensure_ascii=False)


def _lines(result) -> list[str]:
    from keel.tools.outcomes._mcp_adapter import CARD_SHOWN_LINE

    text = "\n".join(getattr(b, "text", "") or "" for b in result.content or []).partition("\n\n{")[
        0
    ]
    return text.removeprefix(CARD_SHOWN_LINE).lstrip("\n").splitlines()


def _batch_lines(shape: str, result) -> list[str]:
    """The lines of an answer that research spec 14 adds or moves (the subject of (a))."""
    lines = _lines(result)
    if shape == "ready":
        return [x for x in lines if x.startswith("This account's plan runs this")]
    if shape == "not_ready":
        return [lines[0], *("Noted:" for x in lines if x.startswith("Noted: "))]
    planned = next(i for i, x in enumerate(lines) if x.startswith("Planned, not run here: "))
    return [*lines[:planned], "Planned, not run here"]


def _count_line(plan: str) -> str:
    """The study-count line keel-api serves ``plan`` on these fixtures (``words.allowance``), clause and all."""
    return _ready(plan)[0]["words"]["allowance"]


def _without(said: str, line: str) -> str:
    """``said`` with every copy of the served ``line`` taken out: as text, and as a JSON string value."""
    return said.replace(line, " ").replace(json.dumps(line, ensure_ascii=False)[1:-1], " ")


def _paid(said: str) -> list[str]:
    names = [n for n in cat.all_plan_names() if n != "Free"]
    hits = {m.group(0) for m in PAID_PLAN_NAME_RE.finditer(said)}
    hits |= {n for n in names if re.search(rf'"{n}"', said)}  # a served name as a JSON value
    return sorted(hits)


@pytest.fixture(scope="module")
def answers() -> dict[str, dict[str, tuple[object, list[str]]]]:
    return {plan: _shapes(plan) for plan, _ in PLANS}


@pytest.mark.parametrize("plan", [p for p, _ in PLANS])
def test_every_answer_passes_the_word_table_and_the_plan_name_rule(plan: str, answers) -> None:
    """(a) and (b), over every shape."""
    for shape, (result, more) in answers[plan].items():
        said = _said(result)
        RENDERED[(plan, shape)] = RENDERED.get((plan, shape), 0) + 1
        batch = _batch_lines(shape, result)
        assert batch or (shape == "ready" and _has(plan, "feature:research_repick")), (plan, shape)
        assert not FORBIDDEN_TEXT_RE.findall("\n".join(batch)), (plan, shape, batch)
        # `more` is the served list of the shape's own limit; a not-ready plan's finding is the map's. The count
        # line names the plans that include more studies, a list of its own, so it is held to that list apart.
        count = _count_line(plan)
        studies = _more(plan, "research_studies")
        assert plan_name_violations(count, own=_own(plan), more=studies) == [], (plan, shape)
        rest = said if shape == "not_ready" else _without(said, count)
        assert (
            plan_name_violations(rest, own=_own(plan), more=[] if shape == "ready" else more) == []
        ), (plan, shape)
        assert not CLI_RE.search(said), (plan, shape)


@pytest.mark.parametrize("plan", [p for p, _ in PLANS])
def test_c_a_ready_answer_names_a_paid_plan_only_in_the_count_line(plan: str, answers) -> None:
    result, studies = answers[plan]["ready"]
    assert result.structured_content["ready"] is True
    # the count line is served as is: once in the text, and in the data
    count = _count_line(plan)
    assert _lines(result).count(count) == 1, (plan, count)
    assert result.structured_content["words"]["allowance"] == count
    # control: its clause names the plans that include more (none at the top), and that is not a finding here
    assert bool(_paid(count)) == bool(studies) and all(n in count for n in studies), (plan, count)
    # outside that line, a ready answer names no paid plan: not in the runs-without line, not in a locked row
    rest = _without(_said(result), count)
    assert _paid(rest) == [], (plan, _paid(rest))
    for shape, (res, _) in answers[plan].items():
        scope = res.structured_content.get("scope")
        assert isinstance(scope, dict) and scope["study_types"]["included"], (plan, shape)
        assert _paid(json.dumps(scope)) == [] and _own(plan) not in json.dumps(scope), (plan, shape)
    if not _has(plan, "feature:research_repick"):
        # SC-5: and it says what the plan runs without, once
        assert "This account's plan runs this Check without: " in _said(result)


@pytest.mark.parametrize("plan", [p for p, _ in PLANS])
def test_d_a_finding_names_plans_only_in_the_served_clause(plan: str, answers) -> None:
    for shape, (result, more) in answers[plan].items():
        if shape in ("ready", "not_ready"):
            continue
        structured = result.structured_content
        assert structured["ready"] is False, (plan, shape)
        wall = structured["plan_fit"]["findings"][0]["what"]
        assert _lines(result)[0] == wall, (plan, shape)  # the finding leads
        rest = _without(_said(result), wall)
        rest = rest.replace(json.dumps(more), "[]")
        # the count line the data carries is the served one (SC-6 as amended); the text of a finding prints none
        count = structured["words"].get("allowance")
        assert count == _count_line(plan), (plan, shape)
        assert count not in _lines(result), (plan, shape)
        rest = _without(rest, count)
        assert _paid(rest) == [], (plan, shape, _paid(rest))
        if more:
            assert f"included on {join_plan_names(more)}." in wall or " more." in wall


def test_e_the_top_plans_answers_name_no_plan(answers) -> None:
    assert set(answers[TOP]) == {
        "ready",
        "not_ready",
        "map_size",
        "studies_used_up",
    }  # it lacks no study type
    assert _paid(_count_line(TOP)) == []  # its count line has no clause
    for shape, (result, more) in answers[TOP].items():
        assert more == [] and _paid(_said(result)) == [], shape
        assert "plan_fit" not in result.structured_content or not any(
            f["more_plans"] for f in result.structured_content["plan_fit"]["findings"]
        )


def test_f_no_rendered_study_rule_names_a_cli_command() -> None:
    """Every catalog code as a not-ready plan, its words and fix the catalog's own templates; ``STUDY_STEP_UNKNOWN``
    with the fix it serves since Q-8796."""
    data = Path(__file__).resolve().parents[1] / "keel" / "data" / "research_rule_catalog.json"
    rules = {k: v for k, v in json.loads(data.read_text()).items() if k.startswith("STUDY_")}
    assert len(rules) >= 91 and "STUDY_STEP_UNKNOWN" in rules
    from keel.tools.outcomes._research_commands import (
        apply_research_refusal,
        plan_not_ready,
        refusal_text,
    )

    rendered = 0
    for code, rule in rules.items():
        issue = {"code": code, "path": "/x", "severity": "error", "message": rule["message_template"],
                 "suggestion": rule["suggestion_template"]}  # fmt: skip
        if code == "STUDY_STEP_UNKNOWN":
            issue["suggestion"] = (
                "Pick a step from the step catalog; the research steps help topic lists every step."
            )
            issue["valid"] = ["Backtest", "CostStress"]
        for args in ({"template": "check", "subjects": [SUBJECT]}, {"source": "study/1"}):
            err = translate_http_error(
                422,
                json.dumps(
                    {"detail": {"code": code, "message": issue["message"], "issues": [issue]}}
                ),
            )
            env = apply_research_refusal(err, args, app_url="https://app.usekeel.io/research",
                                         tool="keel_research_plan").to_envelope()  # fmt: skip
            text = refusal_text(plan_not_ready(env, "keel_research_plan", args))
            assert text.startswith("Not ready: 1 thing to fix;") and not CLI_RE.search(text), (
                code,
                text,
            )
            rendered += 1
    assert rendered == 2 * len(rules)
    assert CLI_RE.search("Run keel research steps to list them.")  # the scan can fail


def _ready_outside_the_count_line(plan: str) -> str:
    """(c)'s own reading of a ready answer: everything it says, less the served count line."""
    body, _ = _ready(plan)
    result = _call("listed", "keel_research_plan", {"template": "check"}, body)
    return _without(_said(result), _count_line(plan))


def test_seeded_c_a_row_left_as_served_puts_the_plan_names_back(monkeypatch) -> None:
    """Seed: a locked row left as served ("Nearby settings: included on Trader, Quant and Pro.") on a ready answer.
    Control first: unseeded, the same reading finds none (the count line's clause is not what this arm reads)."""
    from keel.tools.outcomes import _research_commands as rc

    assert _paid(_ready_outside_the_count_line("free")) == []
    monkeypatch.setattr(rc, "_row_without_plan_names", lambda row: row)
    said = _ready_outside_the_count_line("free")
    assert _paid(said) and "Nearby settings: included on " in said


def test_seeded_c_the_served_runs_without_sentence_puts_the_plan_names_back(monkeypatch) -> None:
    """Seed: keel-api's runs-without sentence let through ("Nearby settings and re-pick are included on Trader, Quant
    and Pro. The rest of the Check runs on Free. …"), which is what would name a plan in the runs-without line of a
    ready answer. Unseeded, that line is the SDK's own, by step label, and names none."""
    from keel.tools.outcomes import _research_commands as rc

    plain = _ready_outside_the_count_line("free")
    assert "This account's plan runs this Check without: " in plain and _paid(plain) == []
    monkeypatch.setattr(rc, "_OTHER_PLAN_WORDS", frozenset())
    said = _ready_outside_the_count_line("free")
    assert _paid(said) and "Nearby settings and re-pick are included on " in said


def test_seeded_d_a_plan_named_outside_the_clause_is_a_violation(answers) -> None:
    result, more = answers["free"]["finding_map"]
    said = _said(result)
    assert plan_name_violations(said, own="Free", more=more) == []  # control: as rendered
    assert plan_name_violations(said + "\nQuant runs larger maps.", own="Free", more=more)
    assert plan_name_violations(
        said, own="Free", more=["Pro"]
    )  # a clause naming other than the served list


def test_every_shape_was_rendered(answers) -> None:
    """Non-vacuity, on counts no wording can move: four plans; Free meets every finding shape; every plan the four
    shapes that do not depend on a study type."""
    assert [p for p, _ in PLANS] == ["free", "trader", "quant", "pro"]
    assert set(answers["free"]) == {
        "ready", "not_ready", "map_size", "studies_used_up", *(f"finding_{k}" for k in TEMPLATES)
    }  # fmt: skip
    for plan, _ in PLANS:
        assert {"ready", "not_ready", "map_size", "studies_used_up"} <= set(answers[plan])
        for shape, (result, _) in answers[plan].items():
            assert len(_said(result)) > 200, (plan, shape)
    assert sum(len(v) for v in answers.values()) >= 22
    assert copy.deepcopy(_plan_body())["steps"]  # the base fixture carries steps
