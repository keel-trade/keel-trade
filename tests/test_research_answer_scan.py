"""The policy scan over every study answer shape, for each plan, as ChatGPT reads it and as claude.ai reads it
(research spec 14 §4 items 4 and 12, §3.3; Q-8790, Q-8791; the per-host line of ASQ-9, ASQ-18 and O-2,
agent-surface-quality review C M1 and C4, 2026-12-21).

Spec 14 held the whole listed profile to "a ready answer names no other plan" (SC-5, SC-6). ASQ-9 and O-2 replaced
that reading: plans are named on every host except ChatGPT (and Codex), where no answer names a plan but the
account's own. The boundary is ``_research_commands.answer_for_host`` (``keel.plans_link.plans_shown``). This renders
each answer shape of §3.3 through the real server (``create_server().call_tool`` on the listed profile) for a Free,
a Trader, a Quant and a Pro caller, each fixture's plan names read from ``libs/platform_auth/plans.yaml`` (never a
literal), once bound as ChatGPT and once as Claude.

On ChatGPT every answer is held to:

  (a) ``FORBIDDEN_TEXT_RE`` (07 §8.4's word table) finds nothing in the lines spec 14 adds or moves: the not-ready
      lead and its ``Noted:`` framing, the runs-without line, the finding's lead, its way line and the ``Planned, not
      run here`` line's own words;
  (b) ``plan_name_violations`` with NO served names finds nothing: no clause names a plan, and the account's own plan
      appears only in a sentence about itself;
  (c) a READY answer names no paid plan anywhere: its count line is the served count and reset, then "Other plans
      include more. Plans are managed in the Keel web app." where keel-api named plans (``plans_link``'s owned
      words), and ``scope`` names none; a plan without re-picking says what it runs without, once;
  (d) a finding leads with its wall, which says every allowed fact in order ("… not included in this account's plan.
      Other plans include it.", or the size the plan runs and "Other plans include more.", what the plan runs, where
      plans are managed) and names no plan; ``more_plans`` is empty; the top plan's wall says nothing of other plans;
  (e) the top plan's answers name no plan;
  (f) no rendered study rule names a CLI command (``keel research …``).

On Claude (the replacement arm for what spec 14 held the listed profile to): (g) the same shapes name the plans as
served: the count line byte for byte, a finding's wall and ``more_plans``, a locked row's plans; and they name only
the account's own plan and plans the server served for that shape.

SEEDS (in this file, each a control beside the arm it proves; and by edit, reversed, 2026-12-21):
  * (c): ``test_seeded_c_a_row_left_as_served_…`` leaves the locked rows as served (``_row_without_plan_names``
    patched to identity) and ``test_seeded_c_the_text_rule_off_…`` returns every string as served
    (``keel.errors.text_without_plans`` patched to identity): each time the same reader finds a plan name on the
    ready answer.
  * By edit (md5 checked): ``answer_for_host`` returning its input on every host -> (b) red for all four plans, (c)
    for Free, Trader and Quant, (d) for all four, and the three seeded controls (14 red); (e) and (g) green.
    ``refusal_for_host`` returning the error untouched -> (b) red for Free alone, on the not-ready shape (its served
    ``plan_fit``): 1 red. ``answer_for_host`` keyed on the listed profile again -> (g) red for Free, Trader and
    Quant (claude.ai's plans gone) and the (d) seed's Claude half.
  * (d): ``test_seeded_d_…`` adds a plan name to a ChatGPT finding and ``plan_name_violations`` reports it.
Non-vacuity: ``test_every_shape_was_rendered`` counts the answers per shape and per plan; (g) proves the served
bodies name plans in every shape the ChatGPT arms read.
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


def _shapes(plan: str, client: str = "ChatGPT") -> dict[str, tuple[object, list[str]]]:
    """Every answer shape for ``plan`` as ``client`` reads it: name -> (the MCP result, the plan names keel-api served
    for the shape's own limit)."""
    with plans_link.client_context(client):
        return _shapes_bound(plan)


def _shapes_bound(plan: str) -> dict[str, tuple[object, list[str]]]:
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
        # the runs-without line: keel-api's sentence with its plans withheld (ChatGPT), or the SDK's own by step label
        return [
            x
            for x in lines
            if x.startswith("This account's plan runs this")
            or x.startswith("Nearby settings and re-pick are ")
        ]
    if shape == "not_ready":
        return [lines[0], *("Noted:" for x in lines if x.startswith("Noted: "))]
    planned = next(i for i, x in enumerate(lines) if x.startswith("Planned, not run here: "))
    return [*lines[:planned], "Planned, not run here"]


def _count_line(plan: str) -> str:
    """The study-count line keel-api serves ``plan`` on these fixtures (``words.allowance``), clause and all."""
    return _ready(plan)[0]["words"]["allowance"]


#: The same line where plans are not shown: the count and the reset.
PLAIN_COUNT = "Used 1 of 2 studies; resets Dec 30."
#: What the served more clause and "Plans are changed …" read where plans are not shown (``plans_link``'s owned
#: words, founder 2026-12-21: every fact OpenAI's rule allows, no plan named).
OTHER_MORE, OTHER_IT = "Other plans include more.", "Other plans include it."
MANAGED = "Plans are managed in the Keel web app."


def _chatgpt_count(plan: str) -> str:
    """``plan``'s count line as ChatGPT reads it: the count and the reset, and where keel-api named the plans that
    include more studies, that other plans do and where plans are managed. The top plan's is the count alone."""
    return (
        f"{PLAIN_COUNT} {OTHER_MORE} {MANAGED}" if _more(plan, "research_studies") else PLAIN_COUNT
    )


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
    """Every shape for every plan, as ChatGPT reads it."""
    return {plan: _shapes(plan, "ChatGPT") for plan, _ in PLANS}


@pytest.fixture(scope="module")
def shown() -> dict[str, dict[str, tuple[object, list[str]]]]:
    """The same shapes as claude.ai reads them."""
    return {plan: _shapes(plan, "Claude") for plan, _ in PLANS}


@pytest.mark.parametrize("plan", [p for p, _ in PLANS])
def test_every_answer_passes_the_word_table_and_the_plan_name_rule(plan: str, answers) -> None:
    """(a) and (b), over every shape, on ChatGPT."""
    for shape, (result, _) in answers[plan].items():
        said = _said(result)
        RENDERED[(plan, shape)] = RENDERED.get((plan, shape), 0) + 1
        batch = _batch_lines(shape, result)
        assert batch or (shape == "ready" and _has(plan, "feature:research_repick")), (plan, shape)
        assert not FORBIDDEN_TEXT_RE.findall("\n".join(batch)), (plan, shape, batch)
        # no served names are allowed for: any clause naming a plan, and a plan name anywhere but the account's own
        # in a sentence about itself, is a violation
        assert plan_name_violations(said, own=_own(plan), more=[]) == [], (plan, shape)
        assert CHANGED not in said and "which plans" not in said and "included on" not in said, (
            plan,
            shape,
        )
        assert not CLI_RE.search(said), (plan, shape)


@pytest.mark.parametrize("plan", [p for p, _ in PLANS])
def test_c_a_ready_answer_on_chatgpt_names_no_paid_plan(plan: str, answers) -> None:
    result, _ = answers[plan]["ready"]
    assert result.structured_content["ready"] is True
    # the count line keeps the count and the reset, once in the text and in the data; its more clause is off
    assert _lines(result).count(_chatgpt_count(plan)) == 1, plan
    assert result.structured_content["words"]["allowance"] == _chatgpt_count(plan)
    # a ready answer names no paid plan: not in the count line, the runs-without line or a locked row
    assert _paid(_said(result)) == [], (plan, _paid(_said(result)))
    for shape, (res, _) in answers[plan].items():
        scope = res.structured_content.get("scope")
        assert isinstance(scope, dict) and scope["study_types"]["included"], (plan, shape)
        assert _paid(json.dumps(scope)) == [] and _own(plan) not in json.dumps(scope), (plan, shape)
    if not _has(plan, "feature:research_repick"):
        # SC-5: and it says what the plan runs without, once, in keel-api's sentence with its plans withheld
        without = (
            f"Nearby settings and re-pick are not included in this account's plan. {OTHER_IT} The rest of the "
            f"Check runs on {_own(plan)}. {MANAGED}"
        )
        assert _lines(result).count(without) == 1, plan
        locked = [s for s in result.structured_content["steps"] if s.get("locked")]
        assert len(locked) == 3  # nothing is hidden: the rows stay


@pytest.mark.parametrize("plan", [p for p, _ in PLANS])
def test_d_a_finding_on_chatgpt_says_the_fact_and_names_no_plan(plan: str, answers) -> None:
    for shape, (result, more) in answers[plan].items():
        if shape in ("ready", "not_ready"):
            continue
        structured = result.structured_content
        assert structured["ready"] is False, (plan, shape)
        finding = structured["plan_fit"]["findings"][0]
        wall = finding["what"]
        assert _lines(result)[0] == wall, (plan, shape)  # the finding leads
        assert finding["more_plans"] == [], (plan, shape)
        assert structured["words"]["limit"] == wall, (plan, shape)
        assert structured["words"].get("allowance") == _chatgpt_count(plan), (plan, shape)
        # the fact the emptied names stood for stays as data, and is absent where the server named none
        assert finding.get("other_plans_include_more") is (True if more else None), (plan, shape)
        # no plan but the account's own, which a wall names in a sentence about itself ("Trader runs the Check")
        others = [n for n in cat.all_plan_names() if n != _own(plan)]
        named = re.findall(r"\b(?:" + "|".join(others) + r")\b", _said(result))
        assert named == [], (plan, shape, named)
        # every allowed fact, in order: what is not in the plan (or the numbers), that other plans include it or
        # more (only where the server said so), what this plan runs, where plans are managed
        if shape.startswith("finding_"):
            kind = shape.removeprefix("finding_")
            assert more, (plan, shape)  # a study type the plan lacks is one another plan has
            assert wall == (
                f"{TEMPLATES[kind]} are not included in this account's plan. {OTHER_IT} {_own(plan)} runs the "
                f"Check, which covers costs, delay and chance. {MANAGED}"
            )
        elif shape == "map_size":
            said = "This map has 500 settings; the most this account's plan can run is 25. Narrow an axis."
            assert wall == " ".join([said, *([OTHER_MORE] if more else []), MANAGED])
        else:
            said = "This study was not run and nothing was charged. You have used 2 of 2 studies; they reset Dec 30."
            assert wall == " ".join([said, *([OTHER_MORE] if more else []), MANAGED])
        assert (OTHER_MORE in wall or OTHER_IT in wall) is bool(more), (plan, shape)


def test_e_the_top_plans_answers_name_no_plan(answers, shown) -> None:
    for got in (answers, shown):
        assert set(got[TOP]) == {
            "ready",
            "not_ready",
            "map_size",
            "studies_used_up",
        }  # it lacks no study type
        for shape, (result, more) in got[TOP].items():
            assert more == [] and _paid(_said(result)) == [], shape
            assert "Other plans include" not in _said(result), (
                shape
            )  # true of no plan above the top one
            assert "plan_fit" not in result.structured_content or not any(
                f["more_plans"] for f in result.structured_content["plan_fit"]["findings"]
            )
    assert _paid(_count_line(TOP)) == []  # its count line has no clause


@pytest.mark.parametrize("plan", [p for p, _ in PLANS])
def test_g_claude_reads_the_plans_as_served(plan: str, shown) -> None:
    """(g), the replacement for what spec 14 held the listed profile to: claude.ai's answers are keel-api's, plans
    named; and each names only the account's own plan and plans keel-api served for it."""
    studies = _more(plan, "research_studies")
    repick = _more(plan, "feature:research_repick")
    count = _count_line(plan)
    named_somewhere = False
    for shape, (result, more) in shown[plan].items():
        said = _said(result)
        structured = result.structured_content
        if shape == "ready":
            assert _lines(result).count(count) == 1 and structured["words"]["allowance"] == count
            if repick:
                assert f"included on {join_plan_names(repick)}" in said
        elif shape != "not_ready":
            finding = structured["plan_fit"]["findings"][0]
            assert _lines(result)[0] == finding["what"] and finding["more_plans"] == more
            if more:
                assert (
                    f"included on {join_plan_names(more)}." in finding["what"]
                    or " more." in finding["what"]
                )
        allowed = {_own(plan), *more, *studies, *repick}
        if shape == "not_ready":
            allowed |= set(_more(plan, "feature:research_template_map"))
        found = set(re.findall(r"\b(?:" + "|".join(cat.all_plan_names()) + r")\b", said))
        assert found <= allowed, (plan, shape, found - allowed)
        named_somewhere |= bool(found - {_own(plan)})
        assert not CLI_RE.search(said), (plan, shape)
    assert named_somewhere is (plan != TOP), plan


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


def _ready_on_chatgpt(plan: str) -> str:
    """(c)'s own reading of a ready answer: everything it says, as ChatGPT reads it."""
    body, _ = _ready(plan)
    with plans_link.client_context("ChatGPT"):
        result = _call("listed", "keel_research_plan", {"template": "check"}, body)
    return _said(result)


def test_seeded_c_a_row_left_as_served_puts_the_plan_names_back(monkeypatch) -> None:
    """Seed: a locked row left as served (``more``: "Trader, Quant and Pro") on a ready answer. Control first:
    unseeded, the same reading finds none."""
    from keel.tools.outcomes import _research_commands as rc

    assert _paid(_ready_on_chatgpt("free")) == []
    monkeypatch.setattr(rc, "_row_without_plan_names", lambda row: row)
    said = _ready_on_chatgpt("free")
    assert _paid(said) and '"more": "' in said


def test_seeded_c_the_text_rule_off_puts_the_plan_names_back(monkeypatch) -> None:
    """Seed: every served string returned as served (the text rule off), which is what names a plan in the count
    line of a ready answer ("… Trader, Quant and Pro include more. Plans are changed in the Keel web app.").
    Unseeded, the count line is the count and the reset."""
    import keel.errors

    plain = _ready_on_chatgpt("free")
    assert PLAIN_COUNT in plain and _paid(plain) == [] and CHANGED not in plain
    monkeypatch.setattr(keel.errors, "text_without_plans", lambda text: text)
    said = _ready_on_chatgpt("free")
    assert _paid(said) and " include more. " in said and CHANGED in said


def test_seeded_d_a_plan_named_on_a_chatgpt_finding_is_a_violation(answers, shown) -> None:
    result, more = answers["free"]["finding_map"]
    said = _said(result)
    assert more and plan_name_violations(said, own="Free", more=[]) == []  # control: as rendered
    assert plan_name_violations(said + "\nQuant runs larger maps.", own="Free", more=[])
    # and the answer claude.ai reads for the same body is a violation of ChatGPT's rule: the rule can fail on a
    # rendered answer, not only on a typed sentence
    assert plan_name_violations(_said(shown["free"]["finding_map"][0]), own="Free", more=[])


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
