"""The plans link and plan names per host (ASQ-9 and O-2, agent-surface-quality spec 01 §4 R item 5, 2026-12-21).

Claude, Claude Code, the CLI and the local server read Keel's plans link at a plan limit and the plans that include
more by name; ChatGPT (and Codex, the same directory rule, OpenAI O1 §5.1) reads neither. The MCP boundary's arms are
``test_plans_link_claude`` and ``test_no_plans_url_off_claude``; this file holds the CLI, which renders a refusal
itself (``keel.output.emit_error``, ``_cli_adapter._emit_cli_error``) and binds no client.

SEED (2026-12-21, reversed by reversing the edit): drop ``envelope, plans_line = with_plans_line(envelope)`` from
``keel.output.emit_error`` → the two CLI arms red; the ChatGPT-bound control stays green.
"""

from __future__ import annotations

import json

import pytest
from keel import plans_link
from keel.errors import translate_http_error
from keel.output import emit_error, with_plans_line

from tests._plans_link_scenarios import APP, BACKTEST_WALL


@pytest.fixture
def wall(monkeypatch):
    monkeypatch.setenv("KEEL_APP_URL", APP)
    return translate_http_error(403, json.dumps(BACKTEST_WALL))


def test_the_cli_wall_carries_the_plans_link_in_human_mode(wall, capsys):
    emit_error(wall, "human")
    err = capsys.readouterr().err
    assert err.count("utm_campaign=plans_link") == 1, err
    assert "utm_source=local&utm_medium=local" in err
    assert "Trader and Pro include more" in err  # the names, as everywhere but ChatGPT
    assert err.rstrip().splitlines()[-1].strip().startswith("Plan limit reached")


def test_the_cli_wall_carries_the_plans_link_as_its_last_talking_point_in_json(wall, capsys):
    emit_error(wall, "json")
    envelope = json.loads(capsys.readouterr().err)
    assert envelope["talking_points"][-1].startswith("Plan limit reached"), envelope
    assert plans_link.handed_over(envelope["talking_points"][-1]) == "wall"


def test_control_an_openai_session_reads_no_link_and_no_other_plan(wall, capsys):
    with plans_link.client_context("ChatGPT"):
        emit_error(translate_http_error(403, json.dumps(BACKTEST_WALL)), "json")
    said = capsys.readouterr().err
    assert "utm_campaign=plans_link" not in said
    assert "Trader" not in said and "Pro include" not in said, said


def test_with_plans_line_leaves_any_other_envelope_alone():
    for envelope in ({"code": "not_found", "message": "No such strategy."}, "text", None):
        assert with_plans_line(envelope) == (envelope, None)


def test_the_g4_scans_skip_only_the_vetted_plans_line():
    """``_surface_fixtures.without_plans_link`` takes out Keel's plans link sentence whole and nothing else: a billing
    or pricing URL, a price, or a plans line pointing elsewhere is still read by the G4 scans."""
    from tests._surface_fixtures import family_hits, without_plans_link

    with plans_link.client_context("Claude"):
        url = plans_link.plans_url("wall")
    line = "Plan limit reached: the limit is above. Keel's plans: " + url
    kept = "Backtests: 50 of 50 used on Free. "
    assert without_plans_link(kept + line).strip() == kept.strip()
    assert family_hits(kept + line, scope="strict"), (
        "control: the raw line reads as commerce (tab=billing)"
    )
    assert family_hits(without_plans_link(kept + line), scope="strict") == []
    for other in (
        "See pricing at https://usekeel.io/pricing.",
        "Keel's plans: https://app.usekeel.io/checkout?plan=trader",
        "Trader is $49 a month.",
    ):
        assert family_hits(without_plans_link(other), scope="strict"), other


#: A study count at or near its limit, as keel-api serves it to an agent (``research.words.agent_study_status`` with
#: its more clause, D-321), on a ready plan, a run answer and a study read alike.
NEAR_COUNT = "1 of 2 studies left; resets Jan 14. Trader, Quant and Pro include more. Plans are changed in the Keel web app."
#: What no answer carries where plans are not shown, whatever plans it names: where plans are CHANGED, a promise of
#: which plans do, an inclusion on named plans, the plans page. ("Other plans include more." and "Plans are managed in
#: the Keel web app." are the allowed facts, ``plans_link``'s owned words.)
PLAN_COPY_MARKS = ("Plans are changed", "which plans", "included on", "tab=billing")


def _research_payloads(client: str | None) -> dict[str, tuple[str, str]]:
    """Every research answer exit as ``client`` reads it, through the real listed server over keel-api's served
    shapes (``test_research_listed_strip``'s and ``test_r8w_research_walls_plans_link``'s fixtures): name -> (all the
    result carries: text, structuredContent and the card's ``_meta``; the account's own plan).

    A ready plan near its count, a plan with a finding, the map-size wall, a study type's wall and a spent count as
    plan answers, a run answer, a study read, a plan the checker refused (its ``plan_fit`` rides the refusal), and
    the run-time refusals of the type, the map and the count."""
    import copy

    from tests import _plans_link_scenarios as scenarios
    from tests import test_r8w_research_walls_plans_link as walls
    from tests import test_research_answer_scan as scan
    from tests import test_research_listed_strip as shapes
    from tests.test_studies_wall_plans_link import ARGS, STUDIES_WALL

    ready = shapes._plan_body()
    ready["words"] = {**ready["words"], "allowance": NEAR_COUNT}
    finding, _ = shapes._finding_body()
    finding["words"] = {**finding["words"], "allowance": NEAR_COUNT}
    finding["issues"] = [
        *finding["issues"],
        {"code": "STUDY_PLAN_TEMPLATE_NOT_INCLUDED", "path": "/template", "severity": "error",
         "message": "Signal study: not included in this account's plan.",
         "suggestion": "Plans are changed in the Keel web app."},
    ]  # fmt: skip
    study = shapes._study_body()
    study["words"] = {**(study.get("words") or {}), "allowance": NEAR_COUNT}
    study["card_data"] = {
        **(study.get("card_data") or {}),
        "copy": {**((study.get("card_data") or {}).get("copy") or {}),
                 "locked": f"included on {shapes.NAMES}"},
    }  # fmt: skip
    plan_calls = {
        "research_ready_plan": ({"template": "check"}, ready, "Free"),
        "research_finding": ({"template": "signal"}, finding, "Free"),
        "research_map_wall": ({"template": "map"}, walls._map_over_plan(), "Trader"),
        "research_type_wall": ({"template": "entries"}, walls._type_not_on_plan(), "Free"),
        "research_count_spent": ({"template": "check"}, walls._studies_used_up(), "Free"),
    }
    out: dict[str, tuple[str, str]] = {}
    with plans_link.client_context(client):
        for name, (args, body, own) in plan_calls.items():
            out[name] = (
                shapes._everything(shapes._call("listed", "keel_research_plan", args, body)),
                own,
            )
        # a plan_id is sent alone; the run route answers with the study, as a read does
        run = shapes._call(
            "listed", "keel_research_run", {"plan_id": "pln_homecheck"}, copy.deepcopy(study)
        )
        assert run.structured_content.get("study"), "the run answered with a study, not a refusal"
        out["research_run_answer"] = (shapes._everything(run), "Free")
        read = shapes._call(
            "listed", "keel_research_get", {"study_id": "stu_chkv3000000000000000000000"}, study
        )
        out["research_study_read"] = (shapes._everything(read), "Free")
        refused, _ = scan._refused(
            "free", scan.ISSUES, {"template": "map", "subjects": [scan.SUBJECT]}
        )
        out["research_not_ready"] = (shapes._everything(refused), "Free")
    mp = pytest.MonkeyPatch()
    try:
        mp.setitem(
            scenarios.WALLS, "type_run", ("keel_research_run", walls.RUN_ARGS, walls.TYPE_WALL)
        )
        mp.setitem(
            scenarios.WALLS, "map_run", ("keel_research_run", walls.RUN_ARGS, walls.MAP_WALL)
        )
        mp.setitem(scenarios.WALLS, "studies_now", ("keel_research_run", ARGS, STUDIES_WALL))
        for name, own in (("type_run", "Trader"), ("map_run", "Trader"), ("studies_now", "Free")):
            envelope_json, result = scenarios.render(name, client)
            out[f"research_refused_{name}"] = (
                envelope_json + "\n" + json.dumps(scenarios.wire(result)),
                own,
            )
    finally:
        mp.undo()
    return out


def test_no_runtime_payload_names_another_plan_on_chatgpt():
    """O-2 across every G4 runtime payload (walls free, paid and top, plan usage, the near notices, paper's walls and
    floors, the screens wall) AND every research answer exit (review C M1: a ready plan near its count, a finding, the
    map-size wall, a run answer, a study read, a refused plan, the run-time refusals), built through the real listed
    server: on ChatGPT none names a plan but the account's own, says which plans include more, or carries the
    plans page. Control, on quantities the guard cannot move: the same payloads unbound name other plans in most of
    them, and every research payload does, unbound and on claude.ai alike.

    Built uncached (``__wrapped__``): ``runtime_payloads`` is cached for the G4 arms, which read the unbound build.

    SEEDS (2026-12-21, each reversed by reversing the exact edit, md5 checked):
    ``_research_commands.answer_for_host`` returning its input -> red on the seven research answers that are not
    refusals; ``refusal_for_host`` returning the error untouched -> red on ``research_not_ready`` alone (a run-time
    refusal's message is cleaned twice, there and by ``errors.without_other_plans`` in ``_research_refusal``); both
    of those off -> red on the refused plan and the run-time refusals; ``errors.suggestion_without_plans`` without
    its study-type line -> red on ``research_refused_type_run``. The G4 half and the controls stay green
    throughout."""
    import re

    from tests import _plan_catalog as cat
    from tests import _surface_fixtures as sf

    other = re.compile(r"\b(?:Starter|Trader|Quant|Pro)\b")

    def build():
        unwrap = lambda f: getattr(f, "__wrapped__", f)  # noqa: E731
        return {**unwrap(sf.runtime_payloads)(), **unwrap(sf.paper_runtime_payloads)()}

    def naming(payloads):
        return sorted(
            name
            for name, p in payloads.items()
            if any(m.group(0) != (p.own_plan or "") for t in p.strings() for m in other.finditer(t))
        )

    def research_naming(payloads):
        every = cat.all_plan_names()
        return sorted(
            name
            for name, (said, own) in payloads.items()
            if re.search(r"\b(?:" + "|".join(n for n in every if n != own) + r")\b", said)
            or any(mark in said for mark in PLAN_COPY_MARKS)
        )

    def marked(payloads):
        """The payloads that say which plans include more, where plans are changed, or carry the plans page."""
        marks = PLAN_COPY_MARKS
        return sorted(
            name for name, p in payloads.items() if any(m in t for t in p.strings() for m in marks)
        )

    with plans_link.client_context("ChatGPT"):
        on_chatgpt = build()
    assert naming(on_chatgpt) == []
    # review C M2: nor does any say the message carries "which plans include more" (a refusal's suggestion did)
    assert marked(on_chatgpt) == []
    unbound = build()
    assert len(unbound) == len(on_chatgpt) >= 20
    assert len(naming(unbound)) >= 10, naming(unbound)
    assert len(marked(unbound)) >= 5, marked(unbound)

    research = _research_payloads("ChatGPT")
    assert research_naming(research) == []
    for said, own in research.values():
        assert len(said) > 300  # an answer was rendered, not an empty result
    # the facts stay: the count and its reset, what is not in the plan, the account's own plan about itself
    assert "1 of 2 studies left; resets Jan 14." in research["research_ready_plan"][0]
    assert (
        "Signal studies are not included in this account's plan." in research["research_finding"][0]
    )
    assert "Free runs the Check" in research["research_finding"][0]
    assert (
        "this plan runs maps of up to 25. Other plans include more."
        in research["research_refused_map_run"][0]
    )
    assert "You have used 2 of 2 studies" in research["research_refused_studies_now"][0]
    # Codex, and ChatGPT re-spelled, read the same
    for client in ("Codex", " chatgpt "):
        assert research_naming(_research_payloads(client)) == [], client
    # non-vacuity: every one of those answers names other plans where plans are shown
    assert len(research) == 11
    for client in (None, "Claude"):
        shown = _research_payloads(client)
        assert research_naming(shown) == sorted(research), (client, research_naming(shown))


# ── Review C (2026-12-21): the OpenAI host match ───────────────────────────


@pytest.mark.parametrize(
    "client", ["ChatGPT", "chatgpt", " ChatGPT ", "CHATGPT", "Codex", "codex\n"]
)
def test_an_openai_host_is_matched_whatever_its_case_and_whitespace(client: str) -> None:
    """The token's ``client_name`` is caller-supplied text: ``chatgpt`` and `` ChatGPT `` are ChatGPT, so neither
    reads the plans link or another plan's name. SEED (2026-12-21, reversed by reversing the edit):
    ``serving_openai_host`` back to ``_SESSION_CLIENT.get() in OPENAI_CLIENT_NAMES`` → the four re-spelled arms red;
    ``ChatGPT`` and ``Codex`` (the exact names) and the control below stay green."""
    with plans_link.client_context(client):
        assert plans_link.serving_openai_host() is True
        assert plans_link.plans_shown() is False
        assert plans_link.plan_read_line("keel_plan_usage") is None


@pytest.mark.parametrize(
    "client", ["Claude", "claude", "Claude Code", "ChatGPT Atlas", "Chat GPT", "", None]
)
def test_control_a_name_that_is_not_an_openai_host_reads_plans(client) -> None:
    """A closed set of whole names, never a substring: Claude, a client whose name only contains "ChatGPT", and
    nothing bound all read plans."""
    with plans_link.client_context(client):
        assert plans_link.serving_openai_host() is False
        assert plans_link.plans_shown() is True


def test_the_catalogue_names_the_strip_reads_are_the_catalogues() -> None:
    """``plans_link.CATALOGUE_PLAN_NAMES`` is every display name ``libs/platform_auth/plans.yaml`` can serve, so a
    plan added or renamed there reds here before a clause naming it reaches ChatGPT unrecognised."""
    from tests import _plan_catalog as cat

    assert sorted(plans_link.CATALOGUE_PLAN_NAMES) == sorted(cat.all_plan_names())
    assert len(plans_link.CATALOGUE_PLAN_NAMES) >= 4


# ── Review C M2 (2026-12-21): a refusal's suggestion says nothing of plans its message does not carry ──────────


def _suggestions(client: str | None) -> dict[str, str]:
    """Every plan-limit suggestion a refusal can carry, as ``client`` reads it: each limit row's
    (``errors.quota_suggestion`` over every unit of ``limit_copy.LIMIT_ROWS``), and the three a 422 carries (the coin
    cap's rendered here, the same one as keel-api serves it, and the timeframe floor's). Each refusal serves the
    plans that include more, as keel-api does."""
    from keel import errors
    from keel import limit_copy as lc

    higher = [{"plan": "trader", "name": "Trader"}, {"plan": "pro", "name": "Pro"}]
    facts = {"limit": 30, "used": 30, "remaining": 0, "plan": "free", "plan_name": "Free"}
    coins, floor = sorted(errors.SCREEN_COINS_CODES)[0], sorted(errors.PLAN_FLOOR_CODES)[0]
    out: dict[str, str] = {}
    with plans_link.client_context(client):
        for unit in lc.LIMIT_ROWS:
            if unit == lc.COINS_UNIT:
                continue  # its wall is the 422 below
            out[unit] = errors.quota_suggestion({**facts, "unit": unit, "higher_plans": higher})
        out["422 coins"] = errors._expectation_for_422(
            {"code": coins, "limit": 30, "higher_plans": higher}
        )
        out["422 coins, served"] = errors._expectation_for_422(
            {
                "code": coins,
                "limit": 30,
                "higher_plans": higher,
                "suggestion": lc.render_suggestion(lc.COINS_UNIT, limit=30),
            }
        )
        out["422 floor"] = errors._expectation_for_422({"code": floor, "higher_plans": higher})
        out["floor"] = errors.floor_suggestion(
            {"unit": lc.CLOCK_FLOOR_UNIT, "higher_plans": higher}
        )
    return out


def test_no_suggestion_on_chatgpt_says_the_message_carries_plans():
    """Review C M2: the coin-limit wall's suggestion read "The message carries the coin limit and which plans include
    more; …" on ChatGPT, where the message carries no plan; so did the timeframe floor's ("which plans run faster")
    and a study type's ("The message carries which plans include this study type; …"). Each row's suggestion now
    drops its plans half wherever the message names none, and keeps the rest of its sentence.

    SEEDS (2026-12-21, each reversed by reversing the exact edit, md5 checked): ``suggestion_for_host`` returning
    ``said`` -> red on the three 422 arms and ``floor``; ``suggestion_without_plans`` without its study-type line ->
    red on the study type rows. Control: unbound and on claude.ai the same suggestions say it (the message there
    does carry them)."""
    withheld = _suggestions("ChatGPT")
    assert len(withheld) >= 20
    saying = {name: said for name, said in withheld.items() if "plans" in said}
    assert saying == {}
    # the rest of each sentence stays
    assert (
        withheld["422 coins"]
        == withheld["422 coins, served"]
        == (
            "Plan limit. The message carries the coin limit; the top 30 or a 30-coin pick runs on this plan. A screen "
            "split into several runs to get past the limit goes around the plan."
        )
    )
    assert withheld["422 floor"].startswith(
        "Plan limit. The message carries the timeframe the plan runs; the admitted timeframe runs on this plan."
    )
    assert withheld["feature:research_template_signal"] == (
        "Plan limit; on this plan the same call is refused the same way. A Check runs on this plan, and so does "
        "reading Keel's example study of this type."
    )
    for client in (None, "Claude"):
        shown = _suggestions(client)
        said = [name for name, text in shown.items() if "which plans" in text]
        # non-vacuity: where plans are shown, most suggestions say the message carries them, the four 422 and floor
        # arms and the study types among them
        assert len(said) >= 15, (client, said)
        assert {"422 coins", "422 coins, served", "422 floor", "floor"} <= set(said)
        assert "feature:research_template_signal" in said


# ── Founder, 2026-12-21: on ChatGPT every allowed fact stays, with no plan named ────────────────────────────────────

#: Each wall kind: (how it is rendered, the generic fact ChatGPT reads, the named clause claude.ai reads).
WALL_KINDS = {
    "backtest quota": (
        "wall_backtest",
        plans_link.OTHER_PLANS_INCLUDE_MORE,
        "Trader and Pro include more.",
    ),
    "paper slots": (
        "wall_paper_cap",
        plans_link.OTHER_PLANS_INCLUDE_MORE,
        "Trader and Pro include more.",
    ),
    "study count": (
        "studies_now",
        plans_link.OTHER_PLANS_INCLUDE_MORE,
        "Trader, Quant and Pro include more.",
    ),
    "study type": ("type_run", plans_link.OTHER_PLANS_INCLUDE_IT, "included on Quant and Pro."),
    "settings map size": (
        "map_run",
        plans_link.OTHER_PLANS_INCLUDE_MORE,
        "Quant and Pro include more.",
    ),
}


def _render_wall(name: str, client: str | None):
    from tests import _plans_link_scenarios as scenarios
    from tests import test_r8w_research_walls_plans_link as walls
    from tests.test_studies_wall_plans_link import ARGS, STUDIES_WALL

    mp = pytest.MonkeyPatch()
    try:
        mp.setitem(
            scenarios.WALLS, "type_run", ("keel_research_run", walls.RUN_ARGS, walls.TYPE_WALL)
        )
        mp.setitem(
            scenarios.WALLS, "map_run", ("keel_research_run", walls.RUN_ARGS, walls.MAP_WALL)
        )
        mp.setitem(scenarios.WALLS, "studies_now", ("keel_research_run", ARGS, STUDIES_WALL))
        envelope_json, result = scenarios.render(name, client)
    finally:
        mp.undo()
    return json.loads(envelope_json), result


@pytest.mark.parametrize("kind", list(WALL_KINDS))
def test_each_wall_kind_keeps_every_allowed_fact_on_chatgpt_and_names_plans_on_claude(
    kind: str,
) -> None:
    """OpenAI O1 §5.1 forbids displaying plans and promoting upgrades and allows explaining that something "is not
    available with the user's current plan". So where plans are not shown a wall still says, in order: the
    person's own numbers (or what is not in the plan), that other plans include it or more (``plans_link``'s owned
    sentence, once), what this plan runs, and where plans are managed; its suggestion says a retry meets the same
    limit. It names no other plan and carries no link. claude.ai reads the plans by name and the plans link.

    SEEDS (2026-12-21, each reversed by reversing the exact edit, digest checked): ``errors.limit_more_clause``
    returning None where plans are not shown (the tree before) -> the backtest and paper arms red;
    ``text_without_plans`` dropping the more clause -> the study count and map size arms red (and the count-line and
    finding arms of ``test_research_listed_strip``); its inclusion rule without "Other plans include it." -> the
    study type arm red; ``other_plans_served`` always true -> the top-plan test red on ChatGPT."""
    import re

    from tests import _plan_catalog as cat
    from tests import _plans_link_scenarios as scenarios

    name, generic, named = WALL_KINDS[kind]
    for client in ("ChatGPT", "Codex"):
        envelope, result = _render_wall(name, client)
        message = envelope["message"]
        assert message.count(generic) == 1, (client, message)
        assert (
            message.endswith(plans_link.PLANS_MANAGED)
            and message.count(plans_link.PLANS_MANAGED) == 1
        )
        assert message.index(generic) < message.index(plans_link.PLANS_MANAGED)
        wire = json.dumps(envelope) + json.dumps(scenarios.wire(result))
        own = (envelope.get("detail") or envelope.get("example") or {}).get("plan_name") or "Free"
        others = [n for n in cat.all_plan_names() if n != own]
        assert re.findall(r"\b(?:" + "|".join(others) + r")\b", wire) == [], (client, kind)
        assert not any(mark in wire for mark in PLAN_COPY_MARKS), (client, kind)
        assert "upgrade" not in wire.lower() and plans_link.handed_over(result) is None
        assert (
            envelope["retryable"] is False
            and "refused the same way" in envelope["what_was_expected"]
            or ("larger than the plan allows" in envelope["what_was_expected"])
        )
    envelope, result = _render_wall(name, "Claude")
    assert (
        named in envelope["message"]
        and "Plans are changed in the Keel web app." in envelope["message"]
    )
    assert "Other plans include" not in envelope["message"]
    assert plans_link.handed_over(result) == "wall"


@pytest.mark.parametrize("client", ["ChatGPT", "Claude", None])
def test_the_top_plan_is_told_nothing_of_other_plans(client) -> None:
    """Only when it is true: a wall whose server named no plan that includes more (the top plan) says nothing of
    other plans on any host, in a wall the SDK renders and in a sentence the server rendered."""
    from keel.errors import text_without_plans

    from tests import _surface_fixtures as sf
    from tests.test_studies_wall_plans_link import ARGS, _top_plan_wall

    with plans_link.client_context(client):
        top = getattr(sf.runtime_payloads, "__wrapped__", sf.runtime_payloads)()["top_wall"]
    said = "\n".join(top.strings())
    assert "Other plans include" not in said and "include more." not in said
    assert "50" in said or "used" in said  # not vacuous: the wall's own numbers are there
    from tests import _plans_link_scenarios as scenarios

    mp = pytest.MonkeyPatch()
    try:
        mp.setitem(scenarios.WALLS, "top_studies", ("keel_research_run", ARGS, _top_plan_wall()))
        envelope = json.loads(scenarios.render("top_studies", client)[0])
    finally:
        mp.undo()
    assert "Other plans include" not in json.dumps(envelope)
    assert "You have used 400 of 400 studies" in envelope["message"]
    # the text rule adds nothing to a sentence that named no plan
    plain = "This study was not run. You have used 400 of 400 studies; they reset Dec 1."
    assert text_without_plans(plain) == plain
