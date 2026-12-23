"""Plan a study: what would run, what is reused and what it spends; nothing runs (07 §4.1)."""

# grounded-in: libs/research/reference/research.md (keel_help topic "research").
#
# One of 07 §4.1's eight forms, sent as is: keel-api refuses a mixture with
# `usage_error` and every study error with its STUDY_* code (07 §3.4). The
# text leads with the served words (04 §1.7); this module composes no sentence
# about runs or time (RV-E-24).

import json

from keel.api_path import seg

from ._base import level1_given
from ._output_schemas import RESEARCH_INPUT_SCHEMAS
from ._research_commands import (
    STUDY_ROLES_INPUT,
    asked_fields,
    call,
    inline_subject,
    invalid,
    lead_line,
    line_before_link,
    read_base,
    read_source,
    register_research,
    roles_applied,
    study_result,
)
from ._research_view import plan_next, plan_ready, plan_text


REQUIRED_ACTION = "backtest.research.read"
#: Agent-surface-quality (spec 01 §3, lane K3): the hosted copy says the person's question, when the tool applies
#: and what it is not for. Each line's source: orchestration/handoffs/K3.md.
LISTED_DESCRIPTION = (
    "Plans a study of a strategy or signal the user already has, to answer whether its result is real and "
    "which setting does best. It measures it under higher costs and delay, against chance, across its "
    "settings, or beside another. Use this when the person asks if a result is real or was luck, "
    "what would break it or which setting to use, or after several backtests of one strategy with small "
    "changes. Planning spends nothing and returns what would run, what is reused and a run's research time; "
    "`keel_research_run` runs the plan. Not for one backtest (`keel_backtest_run`) or for building or "
    'editing a strategy (`keel_strategy_compose`). keel_help(topic="research") has the forms.'
)
DESCRIPTION = LISTED_DESCRIPTION + " `source_file` reads a study document from a local file."

_SCHEMA = RESEARCH_INPUT_SCHEMAS["keel_research_plan"]
PROPERTIES = {
    **_SCHEMA["properties"],
    "source_file": {"type": "string", "description": "A local study/1 document path."},
    # Level 1 (T11, lane R2): each subject's study role; published and sent only when /v1/me lists study_configs.
    "study_roles": STUDY_ROLES_INPUT,
}

#: The plan form's fields (07 §4.1), as keel-api's PlanRequest takes them.
PLAN_FIELDS = (
    "template",
    "subjects",
    "days",
    "split",
    "coins",
    "costs",
    "delay",
    "exposure_multiple",
    "vol_cap",
    "axes",
    "source",
    "study_id",
    "base",
    "add",
    "to",
    "share_id",
    "from_plan",
    "version",
    "resume",
    "retry",
    "cell",
)


def plan_body(args: dict) -> dict:
    """The plan form as the route takes it (``source_file`` read here)."""
    body = {k: args.get(k) for k in PLAN_FIELDS if args.get(k) is not None}
    # D-344 (1): the listed name is exposure_multiple; keel-api's PlanRequest field is `leverage`.
    if "exposure_multiple" in body:
        body["leverage"] = body.pop("exposure_multiple")
    # The again form is resume=true or retry=true; a flag left off (the CLI's False) names no form (J14.6).
    for flag in ("resume", "retry"):
        if body.get(flag) is False:
            del body[flag]
    # The CLI's --costs is text: "none", or the {fee, slippage} object as JSON (MCP sends the object itself). Text
    # that is not a JSON object goes to the route as typed, which refuses it with the field named.
    # The CLI's --cell is the {grid, at, subject?} object as JSON text, the same way (RI-463), and --base the
    # {version, revision, evidence_hash} object an edit was made on (RI-483).
    for key in ("costs", "cell", "base"):
        value = body.get(key)
        if isinstance(value, str) and value.lstrip().startswith("{"):
            try:
                body[key] = json.loads(value)
            except json.JSONDecodeError:
                pass
    # Q-8741: coins as a list of names is those coins chosen by hand (keel-api writes the call and says so). The
    # CLI's --coins is text, so a JSON list written as text is sent as that list; any other text goes as typed.
    coins = body.get("coins")
    if isinstance(coins, str) and coins.lstrip().startswith("["):
        try:
            listed = json.loads(coins)
        except json.JSONDecodeError:
            listed = None
        if isinstance(listed, list) and listed and all(isinstance(n, str) for n in listed):
            body["coins"] = listed
    source = read_source(args)
    if source is not None:
        body["source"] = source
    return with_level1(body, args)


#: The level 1 input every plan form takes (lane D1's ``x-level1`` marker), as :func:`_base.level1_given` reads it.
ROLE_SCHEMA = {"type": "object", "properties": {"study_roles": STUDY_ROLES_INPUT}}


def with_level1(body: dict, args: dict) -> dict:
    """Level 1 on a plan form (tool spec §3.1, T11): a subject (or an added ref) written as a variation in the
    reference grammar, ``str_…@3{step[2].period=7}``, is sent as the study call that names it
    (:func:`_research_commands.inline_subject`), so a row's ``reference`` from a set's table is a subject as it is;
    and ``study_roles`` rides the form when given (the guard has already refused it on a service that does not list
    ``study_configs``). With level 1 off the body is today's, byte for byte."""
    from ._toolsets import level1_on

    if not level1_on():
        return body
    for key in ("subjects", "add"):
        written = body.get(key)
        if isinstance(written, list):
            body[key] = [inline_subject(v) if isinstance(v, str) else v for v in written]
    body.update(level1_given(ROLE_SCHEMA, args))
    return body


#: The add form's own fields (07 §4.2): a body of only these is an add, planned by the add-plan route.
ADD_FIELDS = frozenset({"study_id", "add", "to"})


def add_call(ctx, study_id: str, add: list, to: str | None = None) -> dict:
    """07 §4.2's add, planned by ``POST /v1/research/studies/{id}/add-plan`` (04 §1.7): the same recorded plan
    the plans route makes (a ``pln_`` that ``keel_research_run`` runs), plus the per-ref rows, so its served
    ``words.work`` carries what adding costs ("1 run on the same days and coins · Counts as 1 version tried").
    The CLI's ``keel research add`` and this tool's add form both take it, so the two agree (AT-2)."""
    body = {"add": list(add), "to": to}
    return call(ctx, "post", f"/v1/research/studies/{seg(study_id)}/add-plan", body=body)


#: D-341 (3): ``study_id`` with ``version`` and nothing else plans that study's never-run Draft as it is saved.
DRAFT_FIELDS = frozenset({"study_id", "version"})


def draft_body(ctx, study_id: str, version: int) -> dict:
    """D-341 (3): the edit form of a never-run Draft as it is saved, so its run is planned with no new tool and no
    source the caller cannot see (the study read keeps ``source`` out of structuredContent). Read at ``version``, the
    Draft's own ``source`` and ``base`` are sent unchanged, as keel-api's own tests plan a saved never-run study
    (``test_research_agent_contract_postgres._two_plans``: ``{"study_id", "source"}`` → 200); the base pins the
    head, so a Draft edited since is refused rather than planned over. A version that ran is refused here, in words:
    the again form (resume or retry) is what takes a version that ran."""
    read = call(ctx, "get", f"/v1/research/studies/{seg(study_id)}", params={"version": version})
    study = read.get("study") if isinstance(read.get("study"), dict) else {}
    draft = study.get("draft") if isinstance(study.get("draft"), dict) else {}
    source, base = read.get("source"), read_base(read)
    if draft.get("version") != version or study.get("version") != version:
        invalid(
            f"Version {version} of {study_id} is not a saved Draft that has not run. With a version that ran, "
            "send resume=true or retry=true."
        )
    if not isinstance(source, str) or base is None:
        invalid(f"The read of version {version} of {study_id} served no source to plan.")
    return {"study_id": study_id, "source": source, "base": base}


def plan_envelope(args, ctx, *, tool: str = "keel_research_plan") -> dict:
    """The served plan of ``args``' form (07 §4.1). One owner for this tool and for ``keel_research_run``'s direct
    form sent without ``max_runs``, which answers with the plan instead of refusing (Q-8430).

    Level 1 (lanes R2, C3): the plans route is also asked for the set's table (``config_set``) and what was tried
    (``tried``), each only when ``/v1/me`` lists its capability; ``study_roles`` sent is checked against the table's
    roles (:func:`_research_commands.roles_applied`), the echo of what the plan applied. ``tool`` names the call in
    that check's refusal."""
    body = plan_body(args)
    if set(body) - {"study_roles"} == DRAFT_FIELDS:
        roles = body.get("study_roles")
        body = draft_body(ctx, body["study_id"], int(body["version"]))
        if roles is not None:
            body["study_roles"] = roles
    paged = any(args.get(key) is not None for key in ("cursor", "limit"))
    if not paged and body.get("study_id") and body.get("add") and set(body) <= ADD_FIELDS:
        return add_call(ctx, body["study_id"], body["add"], body.get("to"))
    for key in ("cursor", "limit"):
        if args.get(key) is not None:
            body[key] = args[key]
    asked = asked_fields("config_set", "tried")
    if asked:
        body["include"] = asked
    # ASQ-9 / O-2: on ChatGPT and Codex the served plan names no other plan; `call` is where every research answer
    # passes that boundary (`_research_commands.answer_for_host`), this plan like a run and a read.
    env = call(ctx, "post", "/v1/research/plans", body=body)
    roles_applied(tool, body.get("study_roles"), env)
    return env


#: Research spec 14 SC-11 (Q-8792): the one line before the document a plan was built from.
BUILT_SOURCE_LINE = "The study document Keel built for this plan ({n:,} characters); an edit is sent back as source:"


def built_source_block(env: dict) -> str | None:
    """The plan answer's served ``source`` (the study/1 document keel-api built or planned), fenced, after one plain
    line; None when the answer serves none. Text only: ``_channels`` drops ``source`` from structuredContent and
    the card (D-353, up to 131,072 bytes)."""
    source = env.get("source")
    if not isinstance(source, str) or not source.strip():
        return None
    return f"{BUILT_SOURCE_LINE.format(n=len(source))}\n```\n{source.rstrip()}\n```"


#: keel-api's sentence about what a study allowance does not count (``research.words._FREE_ACTIONS``, the one owner;
#: ``tests/test_card_hosts_l3e.py`` pins this copy to it). Served at the end of the plan's ``words.card_allowance``.
FREE_ACTIONS_WORDS = "Planning, reading, saving and runs that reuse every result do not count."


def split_free_actions(env: dict) -> dict:
    """Card audit F3 (Q-9792): ``words.card_allowance`` without its closing :data:`FREE_ACTIONS_WORDS`, served
    beside it as ``words.card_free_actions``; any other allowance is returned unchanged."""
    words = env.get("words") if isinstance(env.get("words"), dict) else {}
    allowance = words.get("card_allowance")
    if not isinstance(allowance, str) or not allowance.endswith(" " + FREE_ACTIONS_WORDS):
        return env
    head = allowance[: -len(FREE_ACTIONS_WORDS) - 1].rstrip()
    return {
        **env,
        "words": {**words, "card_allowance": head, "card_free_actions": FREE_ACTIONS_WORDS},
    }


def plan_result(env: dict, *, lead: str | None = None, show_source: bool = False):
    """A plan's answer, with ``ready`` and ``next``. Q-8430: the call that runs the plan also rides ``structuredContent`` as ``next``. ChatGPT
    drops the text block whenever a card renders, so a ChatGPT agent never read "keel_research_run(plan_id=…) runs
    this plan" (prod 2026-11-23..26: 0 of 25 ChatGPT research calls planned). The text still says it once: the MCP
    adapter leaves out a ``next`` line the markdown already carries."""
    # Research spec 14 SC-3 (Q-8790): every plan answer says ``ready``, true when the next call is the run. ``next``
    # is that run call, or the in-plan call of a finding (spec 14 §3.6): the same string the text writes.
    env = {**env, "ready": plan_ready(env)}
    nxt = plan_next(env)
    if nxt:
        env = {**env, "next": nxt}
    text = lead_line(plan_text(env), lead)
    if show_source:
        # Research spec 14 SC-11: an agent that changes what a study measures starts from Keel's document, not from
        # the help page's examples (production: 7 of 14 document plans refused, against 21 of 92 study-type plans)
        text = line_before_link(text, built_source_block(env))
        # Round L2 (W11, the DSL lane's line): ``source`` is the text block's alone (the study kind drops it from the
        # structured answer, D-353), and Claude Code's model reads the structured answer, so with level 1 the
        # document asked for rides there as ``document`` (never counted against the study's bound).
        from ._toolsets import level1_on

        if level1_on() and isinstance(env.get("source"), str) and env["source"].strip():
            env = {**env, "document": env["source"]}
    # Level 3 (spec 03 §7.8 item 5, F-C9; level 1 only): the card's form of what this plan runs without, the text's own
    # no-plan-name sentence (``runs_without_line``), served so the card composes no words (D-381: no plan named).
    from ._research_view import runs_without_line
    from ._toolsets import level1_on as _level1_on

    without = runs_without_line(env) if _level1_on() else None
    if without:
        env = {**env, "words": {**(env.get("words") or {}), "card_runs_without": without}}
    # Card audit F3 (Q-9792; level 1 only): the count line keeps the count and the reset; what does not count moves to
    # the card's Show steps (``card_free_actions``), so a phone's row says the count and the runs-without in full.
    if _level1_on():
        env = split_free_actions(env)
    # D-328 D1 (13 §2.1): a plan is one row on the card, so it answers at receipt size.
    return study_result(env, text, size="receipt", mode="plan")


def _handler(args, ctx):
    return plan_result(plan_envelope(args, ctx), show_source=args.get("show_source") is True)


TOOL = register_research(
    "research_plan",
    ("research", "plan"),
    DESCRIPTION,
    PROPERTIES,
    list(_SCHEMA["required"]),
    REQUIRED_ACTION,
    _handler,
    read=True,
    title="Plan a Study (Spends Nothing)",
    listed_description=LISTED_DESCRIPTION,
    listed_omit=("source_file",),
)


# 3D-31 (round 3d integrator): a pasted share link is cut to its id before the declared length (23) is checked, as on
# ``keel_research_get``. The handler only: no schema or description changes.
from .research_get import _share_link_first  # noqa: E402


object.__setattr__(TOOL, "handler", _share_link_first(TOOL.handler))
