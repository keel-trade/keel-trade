"""Research's refusal table and route adapters (spec 07 §3.4; the ``_screener_commands.py`` pattern).

keel-api renders every refusal's sentence (``libs/research/words.py``, RL-53);
this table adds only the next step, generated from the registry THIS caller is
served (07 §3.4, AT-14): a tool the surface does not serve becomes
``keel_app_link`` (``_research_view.next_call``'s rule), and a refusal with no
next step says so with an explicit ``None``.

Entitlement refusals keep ``recovery_tool = None``, overriding
``EntitlementError``'s ``keel_auth_login`` default (``errors.py``): the
neutral wall (RL-31) names no plan, price or upgrade, and re-authenticating
fixes no plan limit.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from keel.errors import RESEARCH_REFUSAL_EXPECTED, EntitlementError, KeelError, ValidationError


__all__ = [
    "NO_NEXT",
    "REFUSALS",
    "apply_research_refusal",
    "call",
    "invalid",
    "lead_line",
    "line_before_link",
    "plan_not_ready",
    "read_base",
    "read_source",
    "refusal_code",
    "refusal_link",
    "cli_call",
    "cli_refusal_text",
    "refusal_text",
    "register_research",
    "usage_refusal",
    "research_url",
    "answer_for_host",
    "strip_other_plans",
    "study_result",
]

Args = Mapping[str, Any]
Detail = Mapping[str, Any]
Builder = Callable[[Args, Detail], dict[str, Any]]

#: Codes whose refusal has no next action by design (07 §3.4's "none").
NO_NEXT = frozenset(
    {
        "RESEARCH_PAUSED",
        "RESEARCH_DETAIL_EXPIRED",
        # RI-520: a completed step's detail output its run never stored; nothing an agent can repeat brings it.
        "RESEARCH_DETAIL_NOT_KEPT",
        # RI-034: a stored result file is missing (05 §6's guard); nothing an agent can repeat brings it back.
        "RESEARCH_EVIDENCE_MISSING",
        "RESEARCH_SHARE_REMOVED",
        "RESEARCH_BLEND_NOT_A_STRATEGY",
        "RESEARCH_SIGN_IN_REQUIRED",
        "insufficient_entitlements",
        "quota_cap_reached",
        "quota_exhausted",
        "plan_feature_unavailable",
    }
)


def _study(args: Args, detail: Detail) -> dict[str, Any]:
    return {"study_id": args.get("study_id") or detail.get("study_id")}


def _from_plan(args: Args, detail: Detail) -> dict[str, Any]:
    return {"from_plan": args.get("plan_id") or detail.get("plan_id")}


def _stale_plan(args: Args, detail: Detail) -> dict[str, Any]:
    """RI-381 (04 §1.6, 07 §3.4): a data move refuses with the linked-study offer, and that offer's plan
    (``stale[].offer.plan`` of the ``newer_data`` fact: ``{study_id, source}``) is the way forward. A Draft's Run, its
    plain plan and ``from_plan`` all answer the same stale on moved data, so ``from_plan`` is the next call only when
    the refusal carries no such offer (the study or the engine moved)."""
    for fact in detail.get("stale") or []:
        if isinstance(fact, Mapping) and fact.get("kind") == "newer_data":
            offer = fact.get("offer")
            plan = offer.get("plan") if isinstance(offer, Mapping) else None
            if isinstance(plan, Mapping) and plan:
                return dict(plan)
    return _from_plan(args, detail)


def _held_report(args: Args, detail: Detail) -> dict[str, Any]:
    """RI-461: the held cell report's summary (``<held.step>.summary``, a Backtest's), on the study asked of."""
    held = detail.get("held")
    step = held.get("step") if isinstance(held, Mapping) else None
    out = _study(args, detail)
    if isinstance(step, str) and step:
        out["output"] = f"{step}.summary"
    return out


def _without_cursor(args: Args, detail: Detail) -> dict[str, Any]:
    return {k: v for k, v in args.items() if k != "cursor" and v is not None}


def _conflict_read(args: Args, detail: Detail) -> dict[str, Any]:
    """RI-483 (07 §3.4): a revision conflict's next call reads the study again; on a plan refused because a Draft is
    the head (``detail.draft.version``) it reads THAT Draft, whose read serves the source and the ``base`` to edit
    on. The unversioned read serves the version that ran (07 §4.4), so reading it again would refuse again."""
    out = _study(args, detail)
    draft = detail.get("draft")
    version = draft.get("version") if isinstance(draft, Mapping) else None
    if isinstance(version, int) and not isinstance(version, bool):
        out["version"] = version
    return out


def _library_kind(args: Args, detail: Detail) -> str:
    """The library list a refused ``keel/…`` reference belongs in (AUDIT S2-3): ``strategies`` when the call names it
    as a ``Strategy(…)``, else ``signals`` (an ``Output(…)``, the library's other subject call, 01 §2.4)."""
    ref = detail.get("ref")
    for subject in args.get("subjects") or [] if isinstance(args, Mapping) else []:
        text = str(subject)
        if text.lstrip().startswith("Strategy(") and (not ref or str(ref) in text):
            return "strategies"
    return "signals"


#: 07 §3.4's expected words for a revision conflict: a presentation revision moved (view_set), or (RI-482/RI-483) an
#: edit refused because the study's Draft holds changes it was not made on.
_CONFLICT_WORDS = "The study was edited elsewhere first: read it again and send the change on the current revision."
_DRAFT_AHEAD_WORDS = (
    "The study's Draft holds changes this edit was not made on: read the Draft, make the edit on its source and send"
    " the base that read serves."
)


def _conflict_words(detail: Detail) -> str:
    draft = detail.get("draft")
    return (
        _DRAFT_AHEAD_WORDS
        if isinstance(draft, Mapping) and draft.get("version")
        else _CONFLICT_WORDS
    )


def read_base(env: Mapping[str, Any]) -> dict[str, Any] | None:
    """RI-483 (D-301): the ``base`` a study read serves beside its source, ``{version, revision, evidence_hash}`` of
    the read, copied from ``study`` as keel-api served it; None on a share read or a read that does not carry all
    three. An edit of that read's source sends it with keel_research_plan's edit form."""
    study = env.get("study") if isinstance(env.get("study"), Mapping) else {}
    if study.get("share_id"):
        return None
    version, revision, evidence_hash = (
        study.get("version"),
        study.get("revision"),
        study.get("evidence_hash"),
    )
    if not isinstance(version, int) or not isinstance(revision, int) or revision < 1:
        return None
    if not isinstance(evidence_hash, str) or not evidence_hash:
        return None
    return {"version": version, "revision": revision, "evidence_hash": evidence_hash}


def _run_plan(args: Args, detail: Detail) -> dict[str, Any]:
    """Q-8754: the over-budget refusal's plan, run by its id (the ``plan_id`` form is sent alone, no ``max_runs``)."""
    return {"plan_id": detail.get("plan_id") or args.get("plan_id")}


def _over_budget_words(detail: Detail) -> str:
    """Q-8754: the runs the plan needs, from keel-api's ``max_runs_needed`` when served, and the call that runs
    them. Facts, never a direction to ask (QD-103): the call is named, not gated on a yes."""
    needed = detail.get("max_runs_needed")
    runs = (
        f"{needed} evaluations, more than max_runs allows"
        if isinstance(needed, int) and not isinstance(needed, bool)
        else "more evaluations than max_runs allows"
    )
    return (
        f"This plan needs {runs}. The same plan sent by its id alone, with no max_runs, runs them:"
    )


def _view_set(args: Args, detail: Detail) -> dict[str, Any]:
    return {
        "study_id": args.get("study_id") or detail.get("study_id"),
        "expected_revision": detail.get("current_revision", detail.get("revision")),
    }


#: 07 §3.4: code → (the tool that recovers, its arguments, what was expected).
REFUSALS: dict[str, tuple[str | None, Builder | None, str | Callable[[Detail], str]]] = {
    "RESEARCH_PRESENTATION_ONLY": (
        "keel_research_view_set",
        _view_set,
        "The change leaves what was measured as it is: save it as a presentation revision.",
    ),
    # 07 §4.6 / AT-9 (D-170): view_set refuses a changed evidence part with the validator's own code; the fix is
    # a new version, which a plan makes.
    "STUDY_EVIDENCE_CHANGED": (
        "keel_research_plan",
        _study,
        "The change alters what was measured, which a presentation revision cannot: plan it as a new version.",
    ),
    # Q-8754: 07 §3.4's "the agent asks its user; when the user agrees, keel_research_run(plan_id=…)", served as the
    # next call. Until 2026-12-02 the code was in NO_NEXT, so the envelope said "Valid input matching the tool's
    # schema." with no call, and ChatGPT guessed max_runs and re-sent the direct form.
    "RESEARCH_OVER_BUDGET": ("keel_research_run", _run_plan, _over_budget_words),
    "RESEARCH_PLAN_EXPIRED": (
        "keel_research_plan",
        _from_plan,
        "A plan lasts 24 hours; plan again from the stored record.",
    ),
    "RESEARCH_PLAN_STALE": (
        "keel_research_plan",
        _stale_plan,
        "The study, the engine or the data moved since the plan. When the data moved, plan the newer-data offer the"
        " refusal carries (a linked study on today's data); otherwise plan again from the stored record.",
    ),
    "RESEARCH_REVISION_CONFLICT": (
        "keel_research_get",
        _conflict_read,
        _conflict_words,
    ),
    "RESEARCH_NOT_RUN_YET": (
        "keel_research_get",
        _study,
        # AUDIT-WORDS M26: the step in the reader's words
        "Read the study to see which parts have run.",
    ),
    "RESEARCH_CURSOR_INVALID": (
        "keel_research_get",
        _without_cursor,
        "A cursor reads on only the query it came from; read again without it.",
    ),
    "RESEARCH_STUDY_NOT_FOUND": (
        "keel_research_get",
        lambda a, d: {},
        # AUDIT S3 #3: the reason names no tool; the call after it is written for this caller's surface (the CLI's
        # `keel research get`), so the CLI never reads an MCP tool name.
        "A study id you can read; this lists your studies:",
    ),
    "RESEARCH_NOTHING_TO_SHARE": (
        "keel_research_get",
        _study,
        "A version with a step output to share.",
    ),
    # RI-461 (07 §3.4): the cell form asked for a cell the study already holds; ``held.step`` names its report.
    "RESEARCH_CELL_REPORT_HELD": (
        "keel_research_get",
        _held_report,
        "The study already holds this setting's full report: read its summary instead of planning it again.",
    ),
    "RESEARCH_SHARE_TOO_LARGE": (
        "keel_share_create",
        lambda a, d: {k: v for k, v in a.items() if k != "views"},
        "Fewer views: the refusal names the largest.",
    ),
    # RI-040: a snapshot that lists no coins cannot be copied ("Make it yours") or planned on ("Run on yours");
    # nothing in the caller's input fixes it, so the 422's generic "change that input and retry" would mislead.
    # D-344 (2), CONFORM-MCP F3: the codes the three listed tools can hit that had no next step.
    "RESEARCH_PLAN_NOT_FOUND": (
        "keel_research_plan",
        lambda a, d: {},
        "A plan id you made; plan the study again to get one (a plan lasts 24 hours).",
    ),
    # AUDIT S2-3: the research 404s keel-api nests (errors._research_not_found keeps their codes); each says where a
    # readable id comes from, never the strategy advice the generic 404 carried.
    "RESEARCH_SHARE_NOT_FOUND": (
        None,
        None,
        "A share link that is still live: ask whoever shared it for the link again.",
    ),
    "RESEARCH_PROJECT_NOT_FOUND": (
        "keel_research_brief",
        lambda a, d: {},
        "A project id you can read; the brief lists your projects.",
    ),
    "RESEARCH_STEP_NOT_FOUND": (
        "keel_help",
        lambda a, d: {"topic": "research_steps"},
        # Q-9000: the topic in plain words, as keel-api's fix for an unknown step now says it; the call keeps the key.
        "A step the catalog names; the research steps help topic lists every step.",
    ),
    "RESEARCH_LIBRARY_ITEM_NOT_FOUND": (
        "keel_research_get",
        lambda a, d: {"library": _library_kind(a, d)},
        "An item Keel's library lists: the library read names each item and the call that uses it.",
    ),
    "RESEARCH_VIEW_NOT_FOUND": (
        "keel_research_get",
        _study,
        "A chart the study has: the study read lists its charts by index and title.",
    ),
    "RESEARCH_SUBMISSION_OPEN": (
        "keel_research_get",
        _study,
        "The study is still submitting its run; read it for its progress, then try again once it has started.",
    ),
    "RESEARCH_SHARE_NO_COINS": (
        None,
        None,
        "The share cannot be copied as it stands: ask its author to share it again, or plan the study from a "
        "template on your own subjects.",
    ),
    # STG-SURFACES #23: the next step is the delete itself with its shares revoked, for THIS study (the CLI writes
    # `keel research delete stu_… --revoke-shares`); the words once named the flag with no study id. The verb is
    # CLI-only, as the refusal is.
    "RESEARCH_DELETE_SHARED": (
        "keel_research_delete",
        lambda a, d: {
            "study_id": a.get("study_id") or d.get("study_id"),
            "revoke_shares": True,
        },
        "Revoke its shares with the delete:",
    ),
    # RI-504 / RI-516: a costed call (a run, run-draft, resume or retry) sent with no Idempotency-Key header. The
    # SDK's own verbs always send one; a caller of the raw API learns what to send, and that nothing ran.
    "idempotency_key_required": (
        None,
        None,
        "Send the same call again with an Idempotency-Key header (any value unique to this call; a retry with the "
        "same key is never charged twice). Nothing ran and nothing was charged.",
    ),
}


def refusal_code(err: KeelError) -> str:
    detail = err.detail if isinstance(getattr(err, "detail", None), dict) else {}
    code = detail.get("code")
    return code if isinstance(code, str) else err.error_code


#: The near misses one issue's text lists (07 §3.2 rule 4's 25 rows).
_VALID_SHOWN = 25

#: The tools whose refused document is a plan (07 §4.12's quick errors): "Plan refused: …".
PLAN_TOOLS = frozenset({"keel_research_plan"})


#: The issue families whose fix is "an address from the subject's list" (07 §4.12's pass, items 1-4).
_ADDRESS_CODES = ("STUDY_ADDRESS_", "STUDY_AXES_")

#: A pinned subject reference inside a subject call: `"str_…@3"`, `"keel/btc_hold@1"`.
_PINNED_REF = re.compile(r'"([^"\s]+@\d+)"')


def _address_reads(args: Args) -> list[str]:
    """J14 row 1 (09; 07 §4.12): the call that lists every address of each pinned subject the plan named, so an
    agent whose address was refused reads the real ones instead of guessing (``keel_research_get(subject=…)``,
    07 §4.12 "The read"). One per distinct reference, in the order the plan named them."""
    from ._research_view import next_call

    subjects = args.get("subjects") if isinstance(args, Mapping) else None
    refs: list[str] = []
    for subject in subjects if isinstance(subjects, list) else []:
        match = _PINNED_REF.search(str(subject))
        if match and match.group(1) not in refs:
            refs.append(match.group(1))
    return [
        f"The addresses of {ref}: "
        + next_call("keel_research_get", {"subject": f'Strategy("{ref}")'})
        for ref in refs
    ]


def _error_issues(detail: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """A refusal's error issues that carry words, in the order served."""
    issues = detail.get("issues")
    return [
        i
        for i in (issues if isinstance(issues, list) else [])
        if isinstance(i, Mapping) and i.get("severity", "error") == "error" and i.get("message")
    ]


def _issue_lines(errors: Sequence[Mapping[str, Any]]) -> list[str]:
    """One line per error issue (``path · message`` and its served fix), then its near misses on a ``valid (N): …``
    line (07 §4.12)."""
    lines: list[str] = []
    for i in errors:
        line = f"{i['path']} · {i['message']}" if i.get("path") else str(i["message"])
        # RI-237: the text no longer carries the envelope (07 §3.2 rule 11), so each issue's served fix and near
        # misses (07 §3.4: `suggestion`, `valid`) are written here, as served.
        # MCP-FINAL p2: an address issue serves its near miss in both (``research.addresses._not_found``), and
        # the line read "Did you mean X? Did you mean X?": a fix the message already says is not said again
        fix = i.get("suggestion").strip() if isinstance(i.get("suggestion"), str) else ""
        if fix and fix not in str(i["message"]):
            line += f" {fix}"
        lines.append(line)
        valid = i.get("valid")
        if isinstance(valid, list) and valid:
            shown = ", ".join(str(v) for v in valid[:_VALID_SHOWN])
            lines.append(
                f"valid ({len(valid)}): {shown}{', …' if len(valid) > _VALID_SHOWN else ''}"
            )
    return lines


#: Round L2b item 1: the slot a served signal file declares (the DSL emitter's canonical ``Outputs(slots=['x'], …)``).
_SIGNAL_FILE_SLOT = re.compile(r"""Outputs\(slots=\[['"]([^'"]+)['"]\]""")


def signal_file_save(
    detail: Mapping[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], str] | None:
    """Round L2b item 1 (J04, both tiers): the save of a strategy's own signal as a signal file, when a study refusal
    serves one. ``Output(...)`` of a strategy is ``STUDY_SUBJECT_KIND_MISMATCH`` (a strategy declares no outputs, by
    design), and where the slot can be cut out of the strategy's source the issue's data (``valid``) is the signal
    file's text, then the component versions to save it at, as JSON (libs/research ``signal_file``).

    Returns ``(detail, args, reason)``: ``detail`` without that data on the issue (it is said once, in the call),
    the ``keel_strategy_compose`` arguments that save it, and the reason. ``None`` when no issue carries a file."""
    issues = detail.get("issues")
    if not isinstance(issues, list):
        return None
    for n, issue in enumerate(issues):
        if not isinstance(issue, Mapping) or issue.get("code") != "STUDY_SUBJECT_KIND_MISMATCH":
            continue
        valid = issue.get("valid")
        if not (
            isinstance(valid, list) and len(valid) == 2 and all(isinstance(v, str) for v in valid)
        ):
            continue
        text, lock_json = valid
        try:
            lock = json.loads(lock_json)
        except ValueError:
            continue
        slot = _SIGNAL_FILE_SLOT.search(text)
        if not isinstance(lock, dict) or slot is None:
            continue
        output = slot.group(1)
        message = str(issue.get("message") or "")
        label = message.split(" is a strategy:", 1)[0] if " is a strategy:" in message else ""
        args = {
            "source": text,
            "name": f"{label}: {output}" if label else output,
            "component_lock": lock,
        }
        # Round 7 W2 (QD-103): a fact; it read "…; then study Output(\"<its id>@1\", output=…) in place of this
        # subject:", a direction carrying DSL
        reason = (
            f"{label or 'The strategy'}'s own steps that make {output}, saved as a signal file at the component"
            f" versions it was saved at; once saved, its {output} output is a study subject in place of this one:"
        )
        kept = [
            {k: v for k, v in i.items() if k != "valid"} if m == n else i
            for m, i in enumerate(issues)
        ]
        return {**detail, "issues": kept}, args, reason
    return None


def refused_text(detail: Mapping[str, Any], args: Args | None = None) -> str | None:
    """07 §4.12's refusal text for a document the validator refused, as the CLI prints it: the count, one line per
    error issue (``path · message``), and what to do. None when the refusal carries no error issue. The MCP wire
    reads :func:`not_ready_text` (research spec 14 §3.3)."""
    errors = _error_issues(detail)
    if not errors:
        return None
    n = len(errors)
    lines = [f"Plan refused: {n} issue{'' if n == 1 else 's'}; nothing was planned or spent."]
    lines.extend(_issue_lines(errors))
    if any(str(i.get("code") or "").startswith(_ADDRESS_CODES) for i in errors):
        lines.extend(_address_reads(args or {}))
    lines.append("Fix each, then plan again.")
    return "\n".join(lines)


def plan_notes(detail: Mapping[str, Any]) -> list[str]:
    """What Keel noted about a plan it did not accept (research spec 14 §3.2: a refused plan keeps its notes), as
    served, each once: the issues that are not errors (``severity: "warning"``) and ``detail.notes`` (a list of
    sentences, or of rows with a ``message``)."""
    said: list[str] = []
    issues = detail.get("issues")
    notes = detail.get("notes")
    rows = [
        i
        for i in (issues if isinstance(issues, list) else [])
        if isinstance(i, Mapping) and i.get("severity", "error") != "error"
    ]
    for row in [*rows, *(notes if isinstance(notes, list) else [])]:
        words = row.get("message") or row.get("words") if isinstance(row, Mapping) else row
        if isinstance(words, str) and words.strip() and words.strip() not in said:
            said.append(words.strip())
    return said


def not_ready_text(detail: Mapping[str, Any], args: Args | None = None) -> str | None:
    """Research spec 14 §3.3 "Not ready, issues": what an agent reads for a plan the checker or the planner did not
    accept. The count, one line per error issue with its fix and its valid values (as :func:`refused_text` writes
    them), one ``Noted: …`` line per served note, then the read that lists each pinned subject's addresses when an
    address was refused. The next call and ``View in Keel`` follow it (:func:`refusal_text`). It says no general
    "fix each" and names no help topic: each line carries its fix. None when the refusal carries no error issue."""
    errors = _error_issues(detail)
    if not errors:
        return None
    n = len(errors)
    lines = [f"Not ready: {n} thing{'' if n == 1 else 's'} to fix; nothing was planned or spent."]
    lines.extend(_issue_lines(errors))
    lines.extend(f"Noted: {note}" for note in plan_notes(detail))
    if any(str(i.get("code") or "").startswith(_ADDRESS_CODES) for i in errors):
        lines.extend(_address_reads(args or {}))
    return "\n".join(lines)


def apply_research_refusal(
    err: KeelError, args: Args, *, app_url: str | None = None, tool: str | None = None
) -> KeelError:
    """Set 07 §3.4's next step on a research refusal; other errors pass through.

    The next tool is the generated one for this caller: on the listed surface a
    tool it does not serve becomes ``keel_app_link`` (to ``app_url``). A plan the
    validator refused leads with 07 §4.12's "Plan refused: N issues; nothing was
    planned or spent." and one line per issue.
    """
    # ASQ-9 and O-2 (review C M1): a refusal is a research answer too, and passes the same per-host boundary before
    # anything below reads it (a refused plan serves ``plan_fit`` in its detail, whose finding names the plans).
    refusal_for_host(err)
    code = refusal_code(err)
    detail = err.detail if isinstance(getattr(err, "detail", None), dict) else {}
    caller = tool  # the tool that was called (``tool`` below becomes the next one)
    if app_url:
        # 07 §3.2 rule 9, §3.4 (RI-237): every research answer, refusals included, links into the app: the
        # study's page when the call names a study, else Research's home (keel-api's ``study_link`` rule for a
        # plan with no study). The MCP text ends with it (:func:`refusal_text`) and the card's
        # structured content carries it. CARD-RENDER refusal-notfound: a study that is not there has no page, so
        # its refusal links Research's home, never the id it could not find.
        missing = code in STUDY_MISSING
        err.detail = detail = {
            **detail,
            "links": {"app": app_url if missing else _study_link(app_url, args)},
        }
    saving = None
    if str(code).startswith("STUDY_"):
        from ._toolsets import level1_on

        # Round L2b item 1 (J04): level 1 on, a strategy's own signal served as a signal file is the next call
        # (its save), and the file is said there once, not again on the issue. Off, today's refusal, the file on its
        # issue's "valid" line.
        saving = signal_file_save(detail) if level1_on() else None
        if saving is not None:
            err.detail = detail = saving[0]
    if tool in PLAN_TOOLS:
        text = refused_text(detail, args)
        if text is not None:
            err.args = (text,)
    cause = detail.get("cause")
    if isinstance(cause, Mapping) and cause.get("cause"):
        # Q-9645 (X12): served only when the data read asked (include=cause, level 1); its own words and call
        return apply_cause(err, cause, args)
    from ._research_view import other_template_way_on

    way = other_template_way_on(detail.get("remedy"))
    if way is not None and isinstance(err, EntitlementError):
        # A run refused because the plan lacks the study type carries the call that works now (founder,
        # 2026-11-24): the study type the plan includes, of the same subject, as served (``remedy.plan_form``).
        # With no such study for the subject there is no call; the served sentence says what can run.
        said, form = way
        # Q-8990 item 5: with no study type for the subject, the read of Keel's published study of it when one is
        # served (``remedy.read``) is the call
        from ._research_view import READ_TOOL, way_read

        read = None if form else way_read(detail.get("remedy"))
        err.recovery_tool = "keel_research_plan" if form else (READ_TOOL if read else None)
        err.recovery_tool_args = form or read
        # after the wall's own instruction ("Plan limit; retrying doesn't change it. The message carries which plans ...")
        kept = str(getattr(err, "suggestion", "") or "").strip()
        err.suggestion = f"{kept} {said}" if kept and said not in kept else said
        err.retryable = False
        return err
    if isinstance(err, ValidationError) and code == ValidationError.error_code:
        # Q-8764: an uncoded 422 (FastAPI refused the request's shape) is answered by errors.py's fallback, which was
        # written for the strategy gate ("Re-validate locally via keel_strategy_compose …"): a research call is never
        # a strategy's source. The served words keep their field, without pydantic's "Value error, " prefix.
        words = str(err.args[0]) if err.args else ""
        if words.startswith("Value error, "):
            words = words[len("Value error, ") :]
            words = words[:1].upper() + words[1:]
        err.args = (words.replace("Value error, ", ""), *err.args[1:])
        err.recovery_tool, err.recovery_tool_args = None, None
        err.suggestion = RESEARCH_REFUSAL_EXPECTED
        return err
    if code in NO_NEXT or isinstance(err, EntitlementError):
        err.recovery_tool, err.recovery_tool_args = None, None
        return err
    row = (
        _plan_form_row(code, detail, args, caller)
        or (
            ("keel_strategy_compose", lambda a, d, s=saving[1]: dict(s), saving[2])
            if saving is not None
            else None
        )
        or REFUSALS.get(code)
        or _level1_refusal_row(code)
        or _study_issue_row(code, args, detail)
    )
    if row is None:
        return err
    tool, build, expected = row
    built = build(args, detail) if build else None
    fixed = served_fix(code, args, detail, caller)
    if fixed is not None:
        # Q-8741: the same call with the fix keel-api served as data (a pin, the whole coins call)
        tool, built, expected = fixed
    elif code == "STUDY_SUBJECT_NOT_FOUND" and detail.get("valid"):
        # MCP-FINAL batch 2 #5: a name the study does not hold (make_signal's mix) is refused with the names it does
        # hold (``detail.valid``, written as the "valid (N): …" line); the fix is one of them, not the help topic.
        # POLISH (MCP-FINAL S3): the next call is that same call on the first valid name, never ``{"tool": null}``.
        valid = [str(v) for v in detail["valid"]]
        tool = "keel_research_make_signal" if caller == "keel_research_make_signal" else None
        built = {**args, "subject": valid[0]} if tool else None
        expected = (
            "One of the names listed as valid, e.g.:"
            if tool
            else "One of the names listed as valid."
        )
    elif code == "STUDY_SUBJECT_NOT_FOUND" and caller == "keel_research_make_signal":
        # POLISH (MCP-FINAL S3): a study that holds no mix at all (a Map, a Check) cannot make a signal; the valid
        # action is a Compare of two or more signals, whose SignalMix step mixes them (research_steps "compare").
        tool, built = "keel_research_plan", {"template": "compare"}
        expected = (
            "A study with a mix: a Compare of two or more signals mixes them (its SignalMix step); plan one with"
            " your signals as subjects:"
        )
    elif code in STUDY_MISSING and isinstance(args, Mapping) and args.get("run_set_id"):
        # POLISH (MCP-FINAL S3): a run id that is not the caller's is answered as an absent study (08 §3.9); its next
        # step names a run, never "a study id": the study list, each study read naming its run.
        expected = (
            "A run of yours: each of your studies' reads names its run; this lists your studies:"
        )
    if tool is not None:
        from ._toolsets import is_listed_profile, listed_profile_tools

        if is_listed_profile() and tool not in listed_profile_tools():
            # keel_app_link takes the study's `id` (RI-238 links a stu_ id to its page); it has no `url`
            # argument, so the `{"url": …}` this once sent was refused as an unexpected argument (RI-237). With
            # no study to name there is no call to make: the text's "View in Keel" line is the way in.
            study_id = args.get("study_id") or detail.get("study_id")
            tool, built = ("keel_app_link", {"id": study_id}) if study_id else (None, None)
    err.recovery_tool = tool
    err.recovery_tool_args = built
    err.suggestion = expected(detail) if callable(expected) else expected
    err.retryable = False
    return err


#: L2-22 (round 3b item 30, the SDK words): a Retry or Resume with nothing left to run answered with no next call and
#: "Valid input matching the tool's schema.", and the agent tried the other one. The next call is the study read,
#: which says what ran and what it holds. Level 1 on only (:func:`_level1_refusal_row`): off, today's refusal.
LEVEL1_REFUSALS: dict[str, tuple[str | None, Builder | None, str | Callable[[Detail], str]]] = {
    "RESEARCH_NOTHING_TO_RETRY": (
        "keel_research_get",
        _study,
        "No run of this study failed, so there is nothing to retry; the study read says what ran and what it holds:",
    ),
    "RESEARCH_NOTHING_TO_RESUME": (
        "keel_research_get",
        _study,
        "No run of this study is left to run, so there is nothing to resume; the study read says what ran and what"
        " it holds:",
    ),
}


def _level1_refusal_row(code: str) -> Any:
    """The row of :data:`LEVEL1_REFUSALS` for ``code`` while level 1 is on, else ``None`` (today's refusal). The switch
    is read only for those two codes."""
    if code not in LEVEL1_REFUSALS:
        return None
    from ._toolsets import level1_on

    return LEVEL1_REFUSALS[code] if level1_on() else None


#: RW-52, L2-27 (round 3b items 22 and 30): the study states from which nothing more runs (00 §A.3; the run tool's
#: ``TERMINAL``, kept here so this module imports no tool module).
_STUDY_DONE = frozenset({"completed", "completed_partial", "cancelled", "failed"})


def study_next_call(env: Mapping[str, Any]) -> dict[str, Any] | None:
    """The next call a study answer carries with level 1 on (RW-52, L2-27): a study still running names the read that
    waits for it, and when (the served estimate of what is left, or its progress words); a finished one names the
    read of its first view, the rows behind its headline (the call its text already gave). ``None`` for an answer
    with no study, or no state, or one that already carries its ``next_call``."""
    study = env.get("study") if isinstance(env.get("study"), Mapping) else {}
    study_id, state = study.get("study_id"), study.get("state")
    if not isinstance(study_id, str) or not isinstance(state, str) or env.get("next_call"):
        return None
    args: dict[str, Any] = {"study_id": study_id}
    if isinstance(study.get("version"), int):
        args["version"] = study["version"]
    from keel.errors import tool_on_surface

    # L2-21 (open list L1-38, L1-39; Q-10361): what a finished Check already holds, by its measured views' titles, as
    # keel-api serves it beside the next call; it leads the reason, so a question one of them answers is read from
    # the study rather than planned again. Absent (an older keel-api, another kind): the reason is today's.
    held = env.get("holds_words")
    holds = f"{held} " if isinstance(held, str) and held else ""
    if state == "completed_partial":
        # L2-33 (A-22, W09): part of the study did not run; the next call plans the retry of what failed (planning
        # spends nothing), the again form keel-api takes for a version that ran
        return {
            "tool": "keel_research_plan",
            "args": {**args, "retry": True},
            "reason": holds
            + "Part of the study did not run; this plans a retry of what failed (planning spends nothing).",
        }
    if state in _STUDY_DONE:
        return {
            "tool": "keel_research_get",
            "args": {**args, "view": 0},
            "reason": holds
            + "The study is done; this reads its first view, the rows behind its headline."
            + views_line(env),
        }
    progress = env.get("progress") if isinstance(env.get("progress"), Mapping) else {}
    said = progress.get("receipt") or progress.get("words")
    call: dict[str, Any] = {
        # The CLI waits with `keel research watch`; every other surface reads the study again.
        "tool": "keel_research_watch"
        if tool_on_surface("keel_research_watch")
        else "keel_research_get",
        "args": args,
        "reason": "The study is still running"
        + (f" ({said})" if isinstance(said, str) and said else "")
        + "; this reads it again, as it fills in.",
    }
    left = progress.get("estimate_left_s")
    if isinstance(left, (int, float)) and not isinstance(left, bool) and left > 0:
        call["after_s"] = int(left)
    return call


#: L2-33: at most this many views are named in a finished study's next call (a study has at most 24).
MAX_VIEWS_NAMED = 24


def views_line(env: Mapping[str, Any]) -> str:
    """L2-33 (A-1): every view of a finished study by its index and title, so a read of view 0 is not taken for the
    whole study (W08 Opus followed the call to view 0 and never read view 5, "Against chance": a partial). Empty for a
    study with one view or none served."""
    views = [
        v
        for v in env.get("views") or []
        if isinstance(v, Mapping) and isinstance(v.get("index"), int) and v.get("title")
    ]
    if len(views) < 2:
        return ""
    listed = "; ".join(f"{v['index']} {v['title']}" for v in views[:MAX_VIEWS_NAMED])
    return f" Its views: {listed}. Read any with view=N."


#: Q-8741: the plan forms whose refused call can be sent again with a fix keel-api served (the direct run takes the
#: same form).
_FIXABLE_CALLERS = ("keel_research_plan", "keel_research_run")
#: Q-8741: what the next call fixed, by the refusal's code.
SERVED_FIX_REASONS = {
    "STUDY_SUBJECT_UNPINNED": "The same call, each strategy pinned to its current version:",
    "STUDY_COINS_HOW_MISSING": "The same call, its coins chosen by hand:",
    "STUDY_SUBJECT_VARIATION": "The same call, each variation written as a Setting of its version (nothing is"
    " saved):",
}
#: Research spec 14 §3.3: what the next call is when it fixes more than one kind of issue.
SAME_CALL_CORRECTED = "The same call, corrected:"


def _pin_subjects(sent: dict[str, Any], served: list[str]) -> dict[str, Any] | None:
    """STUDY_SUBJECT_UNPINNED: every strategy named without a version pinned to the version served (``str_…@7``)."""
    subjects = sent.get("subjects")
    if not isinstance(subjects, list):
        return None
    fixed = list(subjects)
    for pin in served:
        base, _, version = pin.rpartition("@")
        if base and version.isdigit():
            fixed = [s.replace(f'"{base}"', f'"{pin}"') if isinstance(s, str) else s for s in fixed]
    return None if fixed == list(subjects) else {**sent, "subjects": fixed}


def _coins_by_hand(sent: dict[str, Any], served: list[str]) -> dict[str, Any] | None:
    """STUDY_COINS_HOW_MISSING: coins named with no rule, as the whole call keel-api served (``chosen=ByHand()``)."""
    if not served or not isinstance(sent.get("coins"), str):
        return None
    return {**sent, "coins": served[0]}


#: L2-9: a template subject naming a strategy's variation (``Strategy("str_…@1{step[1].period=30}")``) and the
#: version it varies.
_VARIATION_SUBJECT = re.compile(
    r'\s*Strategy\(\s*"(str_[0-9a-z]{26}@[1-9][0-9]*)\{.*\}"\s*\)\s*', re.S
)
_SETTING_BASE = re.compile(r'Setting\("(str_[0-9a-z]{26}@[1-9][0-9]*)"')


def _variation_settings(sent: dict[str, Any], served: list[str]) -> dict[str, Any] | None:
    """L2-9 (W40 Opus), level 1 only: each variation subject written as the ``Setting`` keel-api served for it
    (STUDY_SUBJECT_VARIATION's data, in subject order), which studies those settings with nothing saved. ``None``
    (no same-call fix) off, or when the served Settings do not pair one to one with the variation subjects."""
    from ._toolsets import level1_on

    subjects = sent.get("subjects")
    if not level1_on() or not isinstance(subjects, list):
        return None
    at = [
        (n, m.group(1))
        for n, s in enumerate(subjects)
        if isinstance(s, str) and (m := _VARIATION_SUBJECT.fullmatch(s))
    ]
    if not at or len(at) != len(served):
        return None
    fixed = list(subjects)
    for (n, base), setting in zip(at, served):
        named = _SETTING_BASE.match(setting)
        if named is None or named.group(1) != base:
            return None
        fixed[n] = setting
    return {**sent, "subjects": fixed}


#: The fix of each code, applied to the call's own fields from the values the issue served (``valid``).
_SERVED_FIXERS: dict[str, Callable[[dict[str, Any], list[str]], dict[str, Any] | None]] = {
    "STUDY_SUBJECT_UNPINNED": _pin_subjects,
    "STUDY_COINS_HOW_MISSING": _coins_by_hand,
    "STUDY_SUBJECT_VARIATION": _variation_settings,
}


def served_fix(
    code: str, args: Args, detail: Detail, caller: str | None
) -> tuple[str, dict[str, Any], str] | None:
    """Q-8741, research spec 14 §3.6: a plan refused for things keel-api already knows the fix of is answered with
    the SAME call, corrected, from the fix each refused issue carries as data (``valid``): every strategy named
    without a version pinned to its current version (STUDY_SUBJECT_UNPINNED's pin, ``str_…@7``), and coins named with
    no rule as the whole call with ``chosen=ByHand()`` (STUDY_COINS_HOW_MISSING). ``(tool, args, reason)``.

    EVERY error must have such a fix (spec 14 §3.6's first row): a call corrected in one field and refused again for
    another is not the next call. ``None`` when one does not (another code, no served fix, a field written elsewhere,
    as in a whole document), or for another tool: the refusal then keeps its next step. Arguments sent empty are left
    out of the call."""
    if caller not in _FIXABLE_CALLERS or not isinstance(args, Mapping):
        return None
    served: dict[str, list[str]] = {}
    for issue in detail.get("issues") or []:
        if not isinstance(issue, Mapping) or issue.get("severity", "error") != "error":
            continue
        values = served.setdefault(str(issue.get("code") or ""), [])
        values.extend(v for v in issue.get("valid") or [] if isinstance(v, str) and v)
    if code not in served or any(c not in _SERVED_FIXERS for c in served):
        return None
    fixed: dict[str, Any] | None = {k: v for k, v in args.items() if v is not None}
    for issue_code, values in served.items():
        fixed = _SERVED_FIXERS[issue_code](fixed, values)
        if fixed is None:
            return None
    reason = SERVED_FIX_REASONS[code] if len(served) == 1 else SAME_CALL_CORRECTED
    return caller, fixed, reason


#: Research spec 14 SC-2: the tools whose call compiles a study plan (the plan tool, and the run tool's direct form,
#: which plans the same form before it runs). The same two whose refused call can be sent again fixed (Q-8741).
COMPILE_TOOLS = _FIXABLE_CALLERS
#: What a refused plan serves beside its issues that the plan answer carries at its top level (spec 14 §3.2).
_PLAN_ANSWER_FIELDS = ("scope", "plan_fit")


def plan_not_ready(envelope: Mapping[str, Any], tool: str | None, args: Any) -> dict[str, Any]:
    """Research spec 14 SC-2, SC-3 (Q-8790): a study plan the checker or the planner did not accept, as the MCP wire
    carries it. It is a compile that found issues in what the caller wrote, so it answers as a plan answer does:
    ``ready: false`` at the top level, and the served ``scope`` and ``plan_fit`` there too (spec 14 §3.2: they move
    up from ``detail``, said once). The envelope's code, next step, ``retryable`` and ``detail.issues`` are
    unchanged, so the refusal card and every reader of the envelope keep working; ``_channels.is_plan_issues_envelope``
    reads the stamp, which leaves MCP ``isError`` off and records a failed validation verdict. Its ``message`` is
    spec 14 §3.3's not-ready text (:func:`not_ready_text`).

    Only a compile is stamped: ``keel_research_plan``, or ``keel_research_run`` sent without a ``plan_id`` (its
    direct form), whose refusal carries at least one error issue of the study catalog. Any other envelope is returned
    unchanged: a malformed request, an uncoded 422, a plan limit, an outage, another tool's refusal. The CLI never
    calls this, so it raises, exits non-zero and prints the same envelope as before."""
    from ._channels import study_issue_codes

    out = dict(envelope)
    if tool not in COMPILE_TOOLS:
        return out
    if tool == "keel_research_run" and isinstance(args, Mapping) and args.get("plan_id"):
        return out
    detail = out.get("detail")
    if not isinstance(detail, Mapping) or not study_issue_codes(dict(detail)):
        return out
    rest = dict(detail)
    out["ready"] = False
    # Spec 14 §3.3: the words an agent reads, in the text and (the one channel ChatGPT keeps when a card draws) in
    # structuredContent's ``message``. The CLI keeps 07 §4.12's "Plan refused: …" (:func:`refused_text`).
    said = not_ready_text(rest, args if isinstance(args, Mapping) else None)
    if said is not None:
        out["message"] = said
    for key in _PLAN_ANSWER_FIELDS:
        if isinstance(rest.get(key), Mapping):
            out[key] = rest.pop(key)
    out["detail"] = rest
    return out


#: Q-8764: the template form's arguments as the plan tool takes them (``research_plan.PLAN_FIELDS``' template half).
_TEMPLATE_ARGS = (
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
)


def _plan_form_row(
    code: str, detail: Detail, args: Args, caller: str | None
) -> tuple[str | None, Builder | None, str] | None:
    """Q-8764: the next call for a plan whose form does not fit (keel-api's ``usage_error`` with ``field``, 07 §4.1;
    the addresses read's own ``usage_error`` names no field and is not this). No subjects: the worked Check call
    (:func:`usage_call`); a map with no axes: the read that lists the strategy's settings, each with the address an
    axis copies; axes on another template: the same plan as a map (a plan spends nothing); anything else: the research
    help topic, which has every form. ``None`` for any other refusal, and for a tool that sends no plan form."""
    if code != "usage_error" or "field" not in detail or caller not in _USAGE_CALL_TOOLS:
        return None
    field = detail.get("field")
    template = args.get("template") if isinstance(args, Mapping) else None
    if field == "subjects":
        tool = caller if caller and usage_call(caller) else "keel_research_plan"
        worked, reason = usage_call(tool) or (dict(START_ONE), START_ONE_REASON)
        return tool, lambda a, d: dict(worked), reason
    if field == "axes" and template == "map":
        subjects = args.get("subjects") if isinstance(args, Mapping) else None
        for subject in subjects if isinstance(subjects, list) else []:
            match = _PINNED_REF.search(str(subject))
            if match:
                ref = match.group(1)
                return (
                    "keel_research_get",
                    lambda a, d, ref=ref: {"subject": f'Strategy("{ref}")'},
                    "The settings this strategy has, each with the address an axis copies:",
                )
    if field == "axes" and template != "map":
        return (
            "keel_research_plan",
            lambda a, d: {
                **{k: a[k] for k in _TEMPLATE_ARGS if a.get(k) is not None},
                "template": "map",
            },
            "To vary these settings, plan the same call as a map:",
        )
    return (
        "keel_help",
        lambda a, d: {"topic": "research"},
        "The research help topic has every plan form:",
    )


#: Research spec 14 §3.6: what the next call is when it explains the first issue's rule.
RULE_HELP_REASON = "What this rule checks, and its fix:"


def _fit_way(detail: Detail) -> tuple[str, str, dict[str, Any]] | None:
    """The first plan-fit finding's way forward that carries a call (research spec 14 §3.2, SC-4: ``plan_fit.findings[]
    .way``, ``{"words", "call": {"tool", "args"}}``, served by keel-api): ``(words, tool, args)``. None when the
    refusal carries no finding, or none with a call."""
    fit = detail.get("plan_fit")
    findings = fit.get("findings") if isinstance(fit, Mapping) else None
    for finding in findings if isinstance(findings, list) else []:
        way = finding.get("way") if isinstance(finding, Mapping) else None
        made = way.get("call") if isinstance(way, Mapping) else None
        if not isinstance(made, Mapping):
            continue
        tool, args = made.get("tool"), made.get("args")
        if isinstance(tool, str) and tool and isinstance(args, Mapping) and args:
            return str(way.get("words") or "").strip(), tool, dict(args)
    return None


def _is_document(args: Args) -> bool:
    """The call sent a whole study document (``source``, or the CLI's ``source_file``): its issues point into the
    document, which only its writer can edit."""
    return isinstance(args, Mapping) and any(args.get(k) for k in ("source", "source_file"))


def _study_issue_row(
    code: str, args: Args, detail: Detail | None = None
) -> tuple[str | None, Builder | None, str] | None:
    """Research spec 14 §3.6 (SC-10; Q-8790): the next step of a study the validator refused (a ``STUDY_*`` issue with
    no REFUSALS row and no served same-call fix), in order: a refused address or axis reads the subject's addresses;
    a reference Keel's library does not hold reads the library; a step the catalog does not hold reads the step
    catalog; a study type the plan lacks, served with the call
    that runs on the plan (``plan_fit``), names that call; a whole document names no call (each line carries its fix)
    and names the first issue's rule topic once; anything else is the rule's own help,
    ``keel_help(topic="rule:<CODE>")``. Never the general research help topic: until Q-8790 that was the default,
    and its only complete examples are whole documents, the form refused twice as often. ``None`` for any other
    code."""
    if not code.startswith("STUDY_"):
        return None
    detail = detail or {}
    codes = [str(i.get("code") or "") for i in _error_issues(detail)] or [code]
    if any(c.startswith(_ADDRESS_CODES) for c in codes):
        subjects = args.get("subjects") if isinstance(args, Mapping) else None
        for subject in subjects if isinstance(subjects, list) else []:
            match = _PINNED_REF.search(str(subject))
            if match:
                ref = match.group(1)
                return (
                    "keel_research_get",
                    lambda a, d, ref=ref: {"subject": f'Strategy("{ref}")'},
                    "An address the subject has; this lists them:",
                )
    if "STUDY_LIBRARY_REF_UNKNOWN" in codes:
        return (
            "keel_research_get",
            lambda a, d: {"library": _library_kind(a, d)},
            "An item Keel's library holds; this lists each with its reference:",
        )
    if "STUDY_STEP_UNKNOWN" in codes:
        # the read that lists the valid values: the step catalog (the issue's own fix names it, Q-8796)
        return (
            "keel_help",
            lambda a, d: {"topic": "research_steps"},
            "A step the catalog names; the research steps help topic lists every step:",
        )
    way = _fit_way(detail)
    if way is not None:
        said, tool, form = way
        return tool, lambda a, d, form=form: dict(form), said
    topic = {"topic": f"rule:{code}"}
    if _is_document(args):
        from ._research_view import next_call

        said = f"Each line names its fix; {next_call('keel_help', topic)} explains the first."
        start = template_start_words(detail, args)
        return None, None, f"{said} {start}" if start else said
    return "keel_help", lambda a, d: dict(topic), RULE_HELP_REASON


def _document_subjects(source: str | None) -> list[str]:
    """The subject calls a study document writes (``Subjects(v3=Strategy("str_…@3"), …)`` gives
    ``['Strategy("str_…@3")', …]``), read without parsing the document (it was refused); none when it has none."""
    if not isinstance(source, str):
        return []
    at = source.find("Subjects(")
    if at < 0:
        return []
    depth, start = 0, at + len("Subjects(")
    for i in range(start - 1, len(source)):
        ch = source[i]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
            if depth == 0:
                inner = source[start:i]
                break
    else:
        return []
    subjects = []
    for item in _top_level_items(inner):
        _key, sep, value = item.partition("=")
        if sep and value.strip():
            subjects.append(value.strip())
    return subjects


def template_start_words(detail: Detail, args: Args) -> str | None:
    """K1 (L2-8), level 1 on only: a refused hand-written study names where a working document comes from, and what
    the plan runs, before another is written. W09 Opus planned 7 studies from a template's source and none was
    refused; every hand-written one in level 2 was refused one to three times, and W06 Sonnet wrote four versions of
    a signal study its plan did not run. The words name the template call with ``show_source`` over the document's
    own subjects, each study type the plan runs, and the ones it lacks (``detail.scope.study_types``, served beside
    every refused plan). Off, or with no study types served: ``None`` (today's words)."""
    from ._toolsets import level1_on

    scope = detail.get("scope") if isinstance(detail, Mapping) else None
    types = scope.get("study_types") if isinstance(scope, Mapping) else None
    included = (
        [str(t) for t in (types or {}).get("included") or []] if isinstance(types, Mapping) else []
    )
    if not included or not level1_on():
        return None
    lacking = [str(t) for t in types.get("not_included") or []]
    from ._research_view import next_call

    try:
        source = read_source(args) if isinstance(args, Mapping) else None
    except (OSError, KeelError):
        source = None
    subjects = _document_subjects(source)
    call = next_call(
        "keel_research_plan",
        {"template": included[0], "subjects": subjects or None, "show_source": True},
    )
    runs = ", ".join(included)
    words = (
        f"A working document to edit starts from a template, planned with show_source (planning spends nothing): "
        f"{call}; template is one of {runs}."
    )
    if lacking:
        words += f" This plan does not run {', '.join(lacking)} studies."
    return words


#: The refusals that say the named study is not there (none to read or none of the caller's): their link is
#: Research's home (CARD-RENDER refusal-notfound linked the missing id's page).
STUDY_MISSING = frozenset({"RESEARCH_STUDY_NOT_FOUND"})


def refusal_link(envelope: Mapping[str, Any]) -> str | None:
    """The app link a research refusal's envelope carries (``detail.links.app``,
    set by :func:`apply_research_refusal`), or ``None`` for any other error."""
    detail = envelope.get("detail")
    links = detail.get("links") if isinstance(detail, Mapping) else None
    app = links.get("app") if isinstance(links, Mapping) else None
    return app if isinstance(app, str) and app else None


def _study_link(app_url: str, args: Any) -> str:
    """The app link a research answer carries (07 §3.2 rule 9): the study's page when the call names a study, else
    Research's home (``app_url``), keel-api's ``study_link`` rule for a plan with no study."""
    from urllib.parse import urlsplit

    from .open_in_app import research_link

    study_id = args.get("study_id") if isinstance(args, Mapping) else None
    if not (isinstance(study_id, str) and study_id):
        return app_url
    parts = urlsplit(app_url)
    link = research_link("study", study_id, origin=f"{parts.scheme}://{parts.netloc}")
    # an app_url that already is this study's page (a caller that built it) stays as given
    return app_url if app_url.rstrip("/") == link else link


#: Q-8430: the plan call that starts a study (the study list's "Start one" form), and what it is; a run naming no
#: study names it (``research_run``). Q-8739: an argument refusal of a tool below names it too.
START_ONE = {"template": "check", "subjects": ['Strategy("str_…@3")']}
START_ONE_REASON = "A Check of one of your strategies, its id and version in place of str_…@3:"

#: Q-8739: the research tools whose bare call is refused (no form named), so an argument refusal names a worked call
#: instead of ``args: {}``. ``keel_research_get`` and ``keel_research_brief`` are not here: their bare call lists.
_USAGE_CALL_TOOLS = frozenset({"keel_research_plan", "keel_research_run"})


def usage_call(tool: str) -> tuple[dict[str, Any], str] | None:
    """Q-8739: the worked call an argument refusal of ``tool`` names (``_mcp_adapter._usage_example_and_action``):
    a Check, its subject a placeholder the reader fills in (no id of anyone's), and its reason; ``None`` for a tool
    whose bare call works. Until Q-8739 the refusal named ``{tool}()``, which is refused again."""
    if tool not in _USAGE_CALL_TOOLS:
        return None
    return {
        "template": START_ONE["template"],
        "subjects": list(START_ONE["subjects"]),
    }, START_ONE_REASON


def usage_refusal(
    envelope: Mapping[str, Any], tool: str | None, args: Any, *, app_url: str | None = None
) -> dict[str, Any]:
    """RI-286 (07 §3.2 rules 9 and 11, §3.4): a research tool's argument refusal (the adapter's missing-argument
    pre-flight, FastMCP's argument validation) carries the app link every research answer carries
    (``detail.links.app``: :func:`_study_link` over Research's page for this caller, ``app_url`` or
    ``keel.config.configured_app_origin``: ``KEEL_APP_URL``, else the configured API's app), so its MCP text is :func:`refusal_text`'s (its words, its next call,
    then "View in Keel: {url}", no envelope). Any other tool's envelope is returned unchanged, byte for byte."""
    if not (tool or "").startswith("keel_research_"):
        return dict(envelope)
    from types import SimpleNamespace

    from keel.config import configured_app_origin

    base = app_url or configured_app_origin()
    detail = envelope.get("detail") if isinstance(envelope.get("detail"), Mapping) else {}
    link = _study_link(research_url(SimpleNamespace(app_url=base)), args)
    return {**envelope, "detail": {**detail, "links": {"app": link}}}


def refusal_text(envelope: Mapping[str, Any], lines: Sequence[str] = ()) -> str | None:
    """A research refusal's MCP text block (RI-237; 07 §3.2 rules 9 and 11, §3.4), or ``None`` for an error
    envelope that is not one.

    The refusal's own words (``message``: keel-api's served sentence, or 07 §4.12's "Plan refused: …" lines), the
    adapter's operational ``lines``, the generated next call when the refusal has one (its reason, then the call,
    for THIS caller's surface), and last ``View in Keel: {url}``. The envelope is not appended to the text (rule 11:
    no internals); it stays whole in ``structuredContent``, where the card draws the words (07 §3.3)."""
    from ._research_view import _cap, next_call

    link = refusal_link(envelope)
    if link is None:
        return None
    # STG-SURFACES #32: a plan wall's instruction ("Plan limit; don't retry before the reset.") is the agent's, so the
    # MCP text keeps it (the CLI, read by a person, does not: :func:`cli_refusal_text`)
    body = [
        str(envelope.get("message") or "").strip(),
        *lines,
        *recovery_lines(envelope, agent=True),
    ]
    action = envelope.get("suggested_next_action")
    if isinstance(action, Mapping) and action.get("tool"):
        args = action.get("args") if isinstance(action.get("args"), Mapping) else {}
        call = next_call(str(action["tool"]), args, app_url=link)
        reason = str(action.get("reason") or "").strip()
        # a call the words already make (a refused plan's "The addresses of …: keel_research_get(…)") is not said
        # twice
        if not any(call in str(line) for line in body):
            body.append(f"{reason} {call}" if reason else call)
    # D-403 (AUDIT-WORDS E21/M25): no "error: <code>" line; the code stays in the structured content for the agent,
    # so a relayed text never shows a code to the user
    return _cap(body, f"View in Keel: {link}")


#: The start of every plan limit's what-was-expected (``errors.quota_suggestion``).
PLAN_LIMIT_EXPECTED = "Plan limit;"

#: The what-was-expected every refusal without a research row reads (``errors.py``'s generic default): never
#: repeated in the text, which already says what failed.
_GENERIC_EXPECTED = (
    "change that input and retry",
    "The message says what this call needs.",
    # STG-SURFACES #21: the envelope's default when an error names no expectation (``KeelError.to_envelope``); the
    # refusal's own words already say what is missing ("Send --ref-kind … for this ref.")
    "Valid input matching the tool's schema.",
    # STG-SURFACES #20: a removed share's 410 (``errors.GONE_EXPECTED``); its served words already say it was removed
    "It was removed;",
    # AUDIT S3 #2: the paused refusal's (``errors.RESEARCH_PAUSED_EXPECTED``); its text is the one plain message
    "Research isn't available on Keel yet.",
    # A plan limit's (errors.quota_suggestion, D-14 rule 5): the served wall already says which limit and when; the
    # instruction rides the envelope after the words (and, on MCP, the text: recovery_lines' ``agent``).
    PLAN_LIMIT_EXPECTED,
)


def recovery_lines(envelope: Mapping[str, Any], *, agent: bool = False) -> list[str]:
    """D-344 (2), CONFORM-MCP F3: what a recovery needs, in words, on the text channel: the refusal's near misses
    (``detail.valid``, as 07 §4.12's refused plan writes them) and, when it names no recovery tool, what was expected
    (a share with no coins: "ask its author to share it again, or …"). A probe of ``RESEARCH_MEASURE_UNKNOWN`` read
    "This output has no measure sharp." and nothing else."""
    out: list[str] = []
    detail = envelope.get("detail") if isinstance(envelope.get("detail"), Mapping) else {}
    valid = detail.get("valid")
    if isinstance(valid, list) and valid:
        shown = ", ".join(str(v) for v in valid[:_VALID_SHOWN])
        out.append(f"valid ({len(valid)}): {shown}{', …' if len(valid) > _VALID_SHOWN else ''}")
    action = envelope.get("suggested_next_action")
    expected = str(envelope.get("what_was_expected") or "").strip()
    no_tool = not (isinstance(action, Mapping) and action.get("tool"))
    # ``agent``: the MCP text keeps the plan wall's instruction (STG-SURFACES #32)
    generic = tuple(g for g in _GENERIC_EXPECTED if not (agent and g == PLAN_LIMIT_EXPECTED))
    # AUDIT S3 #1: never what the words already said: a research 429's message ends "Rate limit, not a plan limit."
    # and its expected is the same instruction with the wait, so the MCP text said it twice
    said = str(envelope.get("message") or "").lower()
    lead = expected.split(";", 1)[0].strip().rstrip(".").lower()
    # AUDIT-WORDS E12: a served sentence that already says when to try again ("Research can't plan right now; try
    # again in a few minutes.") is not followed by the generic 5xx wait (two different waits)
    waits = "try again" in said and "try again" in expected.lower()
    if (
        no_tool
        and expected
        and not any(g.lower() in expected.lower() for g in generic)
        and not (lead and lead in said)
        and not waits
    ):
        out.append(expected)
    return out


def cli_call(tool: str, args: Mapping[str, Any]) -> str | None:
    """RI-251 (07 §3.4 "the call for this caller's surface"): the generated next call as the ``keel`` command that
    makes it (``keel research plan --study-id stu_… --add '…'``), flags as the CLI adapter registers them; ``None``
    for a tool the CLI has no command for."""
    import json
    import shlex

    from . import OUTCOMES
    from ._cli_adapter import _flag_name, positional_arg_of

    if tool == "keel_research_get" and not any(v is not None for v in args.values()):
        # MCP-FINAL batch 3 #2: a get with nothing named lists the studies; the CLI's verb for that is `keel research
        # list` ("this lists your studies: keel research get" read as a read of nothing)
        tool = "keel_research_list" if "keel_research_list" in OUTCOMES else tool
    target = OUTCOMES.get(tool)
    if target is None or target.mcp_only or not target.cli_path:
        return None
    words = ["keel", *(p.replace("_", "-") for p in target.cli_path)]
    positional = positional_arg_of(target)
    # Round 3b item 14 (Q-9644's class): a positional that begins with "-" (a share id is url-safe base64) is read by
    # the CLI as an option, so it goes last, after "--", which ends the options. Any other value prints as before.
    after_dashes: list[str] = []
    if positional is not None and isinstance(args.get(positional), str):
        if args[positional].startswith("-"):
            after_dashes = ["--", shlex.quote(args[positional])]
        else:
            words.append(shlex.quote(args[positional]))
    properties = target.input_schema.get("properties", {}) if target.input_schema else {}
    for key, value in args.items():
        if value is None or value is False or key == positional:
            continue
        # RW-53 (round 3b item 23): the flag as the CLI registers it, so a property with its own flag name
        # (`simulated_capital` is `--capital`, S06 §3.2.6) is written as that flag, never as the input's name.
        shape = properties.get(key) if isinstance(properties.get(key), dict) else {}
        flag = shape.get("x-cli-flag") or _flag_name(key)
        if value is True:
            words.append(flag)
            continue
        for item in value if isinstance(value, list) else [value]:
            text = item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)
            words += [flag, shlex.quote(text)]
    return " ".join(words + after_dashes)


#: ``next_call`` writes JSON's literals (``resume=true``); Python's ``literal_eval`` knows only its own.
_JSON_NAMES = {"true": True, "false": False, "null": None}


def _call_literal(node):
    """One argument of a generated next call as its value: a Python literal, or one of JSON's ``true`` / ``false`` /
    ``null`` (STG-SURFACES #6: ``keel_research_plan(study_id="stu_…", resume=true)`` raised in ``literal_eval``, so
    the cancel's resume step stayed an MCP call on the CLI). Anything else raises ``ValueError`` (the call stays as
    written)."""
    import ast

    if isinstance(node, ast.Name) and node.id in _JSON_NAMES:
        return _JSON_NAMES[node.id]
    if isinstance(node, (ast.List, ast.Tuple)):
        return [_call_literal(e) for e in node.elts]
    if isinstance(node, ast.Dict):
        return {_call_literal(k): _call_literal(v) for k, v in zip(node.keys, node.values)}
    value = ast.literal_eval(node)
    if value is Ellipsis:
        # A placeholder (``source=...`` in a skill's text) is not a value: no command is written for it (Q-9722:
        # ``keel help skill:strategy-creation`` crashed in ``cli_call``'s ``json.dumps``).
        raise ValueError("a placeholder is not a value")
    return value


def cli_text(markdown: str) -> str:
    """WL-AG-14 (A3 #5): a research answer's text as the CLI prints it: every generated next call
    (``keel_research_get(study_id="stu_…", view=0)``) becomes the ``keel`` command that makes it (:func:`cli_call`);
    a call the CLI has no command for, or one that does not parse, stays as written. Nothing else changes."""
    import ast
    import re

    out: list[str] = []
    pos = 0
    for found in re.finditer(r"\bkeel_[a-z_]+\(", markdown):
        start = found.start()
        if start < pos:
            continue
        end, depth, quote = found.end(), 1, None
        while end < len(markdown) and depth:
            ch = markdown[end]
            if quote:
                if ch == "\\":
                    end += 1
                elif ch == quote:
                    quote = None
            elif ch in "\"'":
                quote = ch
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            end += 1
        call_text = markdown[start:end]
        command = None
        try:
            node = ast.parse(call_text, mode="eval").body
            if isinstance(node, ast.Call) and not node.args and isinstance(node.func, ast.Name):
                args = {kw.arg: _call_literal(kw.value) for kw in node.keywords if kw.arg}
                command = cli_call(node.func.id, args)
        except (SyntaxError, ValueError):
            command = None
        out.append(markdown[pos:start])
        out.append(command or call_text)
        pos = end
    out.append(markdown[pos:])
    # MCP-FINAL batch 3 #1: a share read's "Make it yours" names the app link with the CLI's own command beside it
    # (for an MCP reader, who has no copy verb); on the CLI the command alone is the step.
    # Q-9644: an id that begins with "-" is printed after "--", which the command keeps.
    # Round 3b item 14: the app link of such an id is itself written after "--" (`cli_call`).
    text = re.sub(
        r"keel app open (?:-- )?(\S+) \(the CLI: (keel research copy (?:-- )?\S+)\)",
        r"\2",
        "".join(out),
    )
    # AUDIT-WORDS M34: on the CLI a never-run Draft has its own verb, so its next step is that one command
    return re.sub(
        r"keel research plan (stu_\S+) --version (\d+) plans its run; keel research run runs that plan\.",
        r"keel research run-draft \1 --version \2 runs it.",
        _cli_names(text),
    )


def _cli_names(text: str) -> str:
    """SDK-FINAL (AUDIT S3 #3's class, seen on a TTY): a tool named bare in served or written words ("plans its run;
    keel_research_run runs that plan.") reads as the ``keel`` command on the CLI ("keel research run runs that plan.");
    an MCP-only tool, or a name the registry does not know, stays as written."""
    import re

    from . import OUTCOMES

    def command(found: re.Match) -> str:
        target = OUTCOMES.get(found.group(0))
        if target is None or target.mcp_only or not target.cli_path:
            return found.group(0)
        return " ".join(["keel", *(p.replace("_", "-") for p in target.cli_path)])

    return re.sub(r"\bkeel_[a-z_]+\b(?!\()", command, text)


def _cli_words(line: str) -> str:
    """AUDIT-WORDS E22: a refusal line as a person reads it on the CLI: the agent's half of a rate limit ("Rate
    limit, not a plan limit; retry in a few seconds.") is left out; the served wait before it stays."""
    import re

    line = re.sub(r"\s*Rate limit, not a plan limit(?:;[^.]*)?\.", "", line).strip()
    # AUDIT-WORDS E20: a refused plan's issue lines lead with the document path an agent edits
    # ("/steps/map/axes/0 · …"); on the CLI the person reads the issue itself
    return re.sub(r"(?m)^/[\w/.\[\]-]+ · ", "", line)


def cli_refusal_text(envelope: Mapping[str, Any]) -> str | None:
    """RI-251 (COST-SDK residual 5): a research refusal as the CLI prints it, as :func:`refusal_text` writes the MCP
    text: the served words, the next call (its reason, then the ``keel`` command, :func:`cli_call`; the MCP form
    when the CLI has no command for it), then ``View in Keel: {url}`` last. ``None`` for an error envelope that is
    not one (the CLI's ordinary error printing)."""
    from ._research_view import _cap, next_call

    link = refusal_link(envelope)
    if link is None:
        return None
    # AUDIT S3 #3: every line is the CLI's (:func:`cli_text`), so a call inside the served words or a recovery line
    # reads as the `keel` command that makes it, as the next call does
    body = [
        cli_text(_cli_words(line))
        for line in [str(envelope.get("message") or "").strip(), *recovery_lines(envelope)]
    ]
    action = envelope.get("suggested_next_action")
    if isinstance(action, Mapping) and action.get("tool"):
        args = action.get("args") if isinstance(action.get("args"), Mapping) else {}
        call = cli_call(str(action["tool"]), args) or next_call(
            str(action["tool"]), args, app_url=link
        )
        reason = cli_text(str(action.get("reason") or "").strip())
        if not any(call in str(line) for line in body):
            body.append(f"{reason} {call}" if reason else call)
    return _cap(body, f"View in Keel: {link}")


# ── Registration and the route call (07 §2.2, §5.1) ──────────────────────────


def invalid(message: str) -> None:
    """A call whose arguments cannot be sent (the CLI's exit 2, ``usage_error``)."""
    from keel.errors import UsageError

    raise UsageError(message)


#: 13 §3.3 (WL-AG-09): every study, share, list and poll read asks keel-api for the card's own data (`card_data`,
#: served only when asked; the app's study page never asks). It rides `_meta["keel/card"]` on MCP (`_channels`).
CARD_FULL: dict[str, str] = {"card": "full"}


def research_url(ctx: Any) -> str:
    """The app's Research page for this caller: ``open_in_app.app_base`` (``KEEL_APP_URL``, a context that names
    an app, else the configured API's app) plus the ``home`` route (07 §5.1, ``open_in_app.research_link``)."""
    from .open_in_app import app_base, research_link

    return research_link("home", origin=app_base(ctx))


def call(
    ctx: Any,
    method: str,
    path: str,
    *,
    body: Mapping[str, Any] | None = None,
    params: Mapping[str, Any] | None = None,
    headers: Mapping[str, str] | None = None,
    funding: str | None = None,
) -> dict[str, Any]:
    """One keel-api research route. ``None`` values are never sent. ``funding`` is what the caller chose to pay a run
    with (a POST of a run only)."""
    client = ctx.get_client()
    clean = {k: v for k, v in (body or params or {}).items() if v is not None}
    if method == "get":
        if headers:
            result = client.get(path, headers=dict(headers), **clean)
        else:
            result = client.get(path, **clean)
    elif method == "post":
        # A POST's body is JSON; its ``params`` ride the query (``?card=full`` on the run routes, WL-SV-21).
        if body is not None:
            clean = {k: v for k, v in body.items() if v is not None}
        query = (
            {k: v for k, v in (params or {}).items() if v is not None} if body is not None else {}
        )
        if funding is not None:
            query["funding"] = funding
        if headers:
            result = client.post(path, json=clean, headers=dict(headers), **query)
        else:
            result = client.post(path, json=clean, **query)
    elif method == "put":
        result = client.put(path, json=clean)
    elif method == "patch":
        result = client.patch(path, json=clean)
    elif method == "delete" and body is not None:
        # A route that takes its DELETE as a body (the project items, RI-178): KeelClient.delete sends params only,
        # so the body goes through the client's one request door (path checks, auth, retries) as JSON.
        result = client._request("DELETE", path, json=clean)
    elif method == "delete":
        result = client.delete(path, **clean)
    else:  # pragma: no cover - a programming error
        raise ValueError(method)
    out = result if isinstance(result, dict) else {"items": result}
    # ASQ-9 and O-2 (review C M1, C4): the one per-host boundary of every research answer (a plan, a run, a read, a
    # list), here, where every research tool reads keel-api, so the card's data and the text carry the same answer.
    return answer_for_host(out)


#: The served words that name another plan in the APP's voice (spec 02 §C3.2), which leave whole where plans are not
#: shown: ``adds``, the app's group line ("Trader adds 2 steps to this Check"), and ``runs_on``, the home's capability
#: badge. ``words.runs_without`` (the limit copy's sentence for the steps a plan runs without) is not one of them: it
#: stays, with its plans withheld by the text rule, so the answer still says other plans include those steps.
_OTHER_PLAN_WORDS = frozenset({"adds", "runs_on"})

#: The served lists of the plans that include more, by name: kept as a key, emptied (as ``errors.more_plan_names``
#: empties every other limit answer's on these hosts). ``higher_plans`` (names with their numbers) leaves whole.
_PLAN_NAME_LISTS = frozenset({"more_plans"})

#: A value the caller sends back byte for byte (the study document a plan was built from): never rewritten.
_VERBATIM = frozenset({"source", "document"})


def _row_without_plan_names(row: Any) -> Any:
    """A locked row where plans are not shown (research spec 14 SC-5, SC-6): the row stays, the plans do not.
    ``more`` (the plans that include it, "Trader, Quant and Pro") leaves; its served words keep the step and say the
    plain fact ("Nearby settings: included on Trader, Quant and Pro." reads "Nearby settings: not included in this
    account's plan."), the clause the plan text already writes for a row that names no plan; words that name the
    plans in any other form leave, and the reader falls back to the row's label. A row that names no plan (a study
    type's own words, a map's size) is returned as served."""
    from ._research_view import NOT_INCLUDED

    if not isinstance(row, Mapping):
        return row
    more = row.get("more")
    out = {k: v for k, v in row.items() if k != "more"}
    words = row.get("words")
    if not (isinstance(more, str) and more and isinstance(words, str)):
        return out
    body = words.rstrip()
    stop = "." if body.endswith(".") else ""
    body = body.rstrip(".")
    named = f": included on {more}"
    if body.endswith(named):
        out["words"] = f"{body[: -len(named)]}: {NOT_INCLUDED}{stop}"
    elif more in words:
        del out["words"]
    return out


def _strip(env: Any) -> Any:
    from keel.errors import OTHER_PLANS_KEY, text_without_plans

    if isinstance(env, Mapping):
        out: dict[str, Any] = {}
        for key, value in env.items():
            if key in _OTHER_PLAN_WORDS or key == "higher_plans":
                continue
            if key in _VERBATIM:
                out[key] = value
            elif key in _PLAN_NAME_LISTS:
                out[key] = []
                if value:
                    out[OTHER_PLANS_KEY] = True  # the fact stays, with no plan named
            elif key == "locked" and isinstance(value, Mapping):
                # a plan step's lock ({unit, words, more})
                out[key] = _strip(_row_without_plan_names(value))
            elif key == "locked" and isinstance(value, list):
                # the answer's locked rows ({step, unit, moment, words, example, name, question, more})
                out[key] = [_strip(_row_without_plan_names(row)) for row in value]
            else:
                out[key] = _strip(value)
        return out
    if isinstance(env, list):
        return [_strip(item) for item in env]
    if isinstance(env, str):
        return text_without_plans(env)
    return env


def strip_other_plans(env: Any) -> Any:
    """A research answer with no plan named but the account's own, whatever the host: what ChatGPT and Codex read
    (:func:`answer_for_host`; ASQ-9 and O-2, review C M1 of 2026-12-21, after the 2026-09-28 directory rejection for
    plan names). Nothing is hidden and every allowed fact stays (founder 2026-12-21, ``keel.plans_link``): every
    locked check row, every plan step and read step the reader's plan does not run, the ``locked[]`` rows, the
    finding, the count and its reset, what the plan runs instead, and that other plans include it or more. What
    changes, in EVERY field (the text reads these, and so does the card):

    * the plans inside a locked row leave (``more``, and its words' "included on …" reads "not included in this
      account's plan");
    * the app's sentences that only name plans leave (:data:`_OTHER_PLAN_WORDS`), and so does ``higher_plans``; each
      ``more_plans`` list is emptied;
    * in every other string (``words.limit``, ``words.allowance``, ``words.runs_without``, a finding's ``what`` and
      ``way``, an issue's message and fix, a step's words, the card's copy), each clause that names plans keeps its
      fact in the owned words with no plan named (``keel.errors.text_without_plans``): "Other plans include more.",
      "… not included in this account's plan. Other plans include it.", "Plans are managed in the Keel web app.".

    The document a plan was built from (``source``) is never rewritten. Until 2026-12-21 this ran for the listed
    profile (claude.ai too, which ASQ-9 gives the names) and kept a finding's and the count line's plans as served;
    the count line's clause and a finding's ``what`` then reached ChatGPT. Returns a new value; ``env`` is not
    changed."""
    return _strip(env)


def refusal_for_host(err: KeelError) -> KeelError:
    """:func:`answer_for_host` for a research refusal (every research tool's raised error passes
    :func:`apply_research_refusal`, which calls this first): where plans are not shown, its served ``detail`` (a
    refused plan's ``plan_fit`` and ``scope``, its issues and their fixes), its message and its suggestion name no
    plan but the account's own. On every other host the error is untouched."""
    from keel.errors import text_without_plans
    from keel.plans_link import plans_shown

    if plans_shown():
        return err
    if isinstance(getattr(err, "detail", None), dict):
        err.detail = strip_other_plans(err.detail)
    if err.args and isinstance(err.args[0], str):
        err.args = (text_without_plans(err.args[0]), *err.args[1:])
    if isinstance(getattr(err, "suggestion", None), str):
        err.suggestion = text_without_plans(err.suggestion) or None
    return err


def answer_for_host(env: Any) -> Any:
    """THE per-host boundary of a research answer (ASQ-9, ASQ-18, O-2): on a host where plans are not shown
    (``keel.plans_link.plans_shown``: ChatGPT and Codex) the answer names no plan but the account's own
    (:func:`strip_other_plans`); on every other host (claude.ai, Claude Code, the local server, the CLI) it is the
    answer as keel-api served it, the plans that include a row, a step or more of a count by name. Called once, in
    :func:`call`, so a plan, a run, a study read and a list all pass it, and nothing downstream asks the host
    again."""
    from keel.plans_link import plans_shown

    return env if plans_shown() else strip_other_plans(env)


# ── Level 1 (quant-direction-and-plans tool spec §3.1; lane D5) ──────────────
#
# Each new field on a plan, a study read or a data read is asked for only when /v1/me lists its capability (lane R2's
# ``study_configs``, lane C3's ``tried``); with level 1 off nothing below is sent and every answer is today's.

#: Lane R2: a set of configs with study roles; ``include=config_set`` on a plan and a study read; ``include=cause`` on
#: a data read.
STUDY_CONFIGS = "study_configs"
#: Lane C3: what was tried and who made each try, ``include=tried`` on a plan and a study read.
TRIED = "tried"
#: Lane R3b-G2: a study read's next call (``include=next_call``) and each map row's reference (``include=reference``).
STUDY_NEXT_CALLS = "study_next_calls"
#: Lane R2's three study roles (``research.study.config_set.STUDY_ROLES``).
STUDY_ROLES = ("subject", "baseline", "control")

#: The level 1 input every plan form takes: each subject's study role, by subject id (lane R2 §2).
STUDY_ROLES_INPUT: dict[str, Any] = {
    "type": "object",
    "additionalProperties": {"enum": list(STUDY_ROLES)},
    "maxProperties": 50,
    "description": (
        "Each subject's study role, by its id in the study: baseline (the one the others are read against, at most "
        'one), control (listed in the table, not counted as a try) or subject (the default). {"v3": "baseline", '
        '"hold": "control"}.'
    ),
    "x-level1": STUDY_CONFIGS,
}


def asked_fields(*names: str) -> list[str]:
    """The ``include`` names this caller's service supports, in the order given: each only when ``/v1/me`` lists its
    capability (``config_set`` and ``cause`` under ``study_configs``, ``tried`` under ``tried``, ``next_call`` and
    ``reference`` under ``study_next_calls``). Empty with level 1 off, so the request is today's."""
    from ._toolsets import level1_on

    capability = {
        "config_set": STUDY_CONFIGS,
        "cause": STUDY_CONFIGS,
        TRIED: TRIED,
        "next_call": STUDY_NEXT_CALLS,
        "reference": STUDY_NEXT_CALLS,
    }
    return [name for name in names if level1_on(capability[name])]


#: A variation written inline as a subject, in lane A3's reference grammar: a pinned version and its settings,
#: ``str_…@3{step[2].period=7,execution.rebalance_threshold=0.05}`` (the strategy and library id classes are
#: ``research.subject_refs.BARE_REF``'s, so the bare and the inline forms reach the same ids).
_INLINE_VARIATION = re.compile(
    r"(?P<ref>(?:str_[0-9A-Za-z_]+|keel/[a-z0-9][a-z0-9_-]{0,63})@[1-9][0-9]*)\{(?P<settings>.*)\}"
)
#: A settings-map address (``research.addresses``): ``step[2].period``, ``branch[fast].step[0].period``,
#: ``var[lookback]``, ``execution.<field>``, ``universe.<field>``. The alias form (``ROC#2.period``) is not one.
_ADDRESS = re.compile(
    r"[A-Za-z_][A-Za-z0-9_]*(?:\[[A-Za-z0-9_]+\])?(?:\.[A-Za-z_][A-Za-z0-9_]*(?:\[[A-Za-z0-9_]+\])?)*"
)


def _top_level_items(text: str) -> list[str]:
    """``text`` split at the commas that sit outside brackets, braces and JSON strings."""
    items, depth, start, quoted, escaped = [], 0, 0, False, False
    for i, ch in enumerate(text):
        if quoted:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                quoted = False
        elif ch == '"':
            quoted = True
        elif ch in "[{(":
            depth += 1
        elif ch in "]})":
            depth -= 1
        elif ch == "," and depth == 0:
            items.append(text[start:i])
            start = i + 1
    items.append(text[start:])
    return items


def inline_subject(text: str) -> str:
    """A subject written as a variation in the reference grammar, as the study call that names it: ``str_…@3{a=7}``
    is ``Setting("str_…@3", set={"a": 7})``, the spelling ``strategy_registry.refs.subject_call`` writes (settings in
    address order, values as JSON); ``str_…@3{}`` is the version itself, ``Strategy("str_…@3")``. Every other text is
    returned as written, for keel-api to read or refuse in its own words. A text of the variation's shape whose
    settings do not read is refused here, naming the part: nothing is sent."""
    stripped = text.strip()
    match = _INLINE_VARIATION.fullmatch(stripped)
    if match is None:
        return text
    ref, written = match.group("ref"), match.group("settings").strip()
    if not written:
        return f'Strategy("{ref}")'
    values: dict[str, Any] = {}
    for item in _top_level_items(written):
        address, sep, value = item.partition("=")
        address = address.strip()
        if not sep or not _ADDRESS.fullmatch(address):
            invalid(
                f"{stripped!r} is not a variation: {item.strip()!r} is not address=value "
                "(an address such as step[2].period, a value as JSON)."
            )
        if address in values:
            invalid(f"{stripped!r} is not a variation: {address} is set twice.")
        try:
            values[address] = json.loads(value)
        except json.JSONDecodeError:
            invalid(
                f"{stripped!r} is not a variation: the value of {address}, {value.strip()!r}, is not JSON "
                '(a number, true, false, null, "text" or a list).'
            )
    ordered = {k: values[k] for k in sorted(values)}
    return f'Setting("{ref}", set={json.dumps(ordered, ensure_ascii=False)})'


def roles_applied(tool: str, sent: Mapping[str, Any] | None, env: Mapping[str, Any]) -> None:
    """The echo check of ``study_roles`` (lane D1's :func:`_base.require_applied`): the answer's ``config_set`` is
    what keel-api applied (lane R2 §4.1), so every role sent must be its row's ``study_role``. An answer with no set
    block, or a row that disagrees, raises before the plan is read as if the roles had held."""
    from ._base import require_applied

    if not sent:
        return
    block = env.get("config_set")
    rows = block.get("rows") if isinstance(block, Mapping) else None
    got = {
        r.get("id"): r.get("study_role")
        for r in (rows if isinstance(rows, list) else [])
        if isinstance(r, Mapping)
    }
    held = bool(got) and all(got.get(k) == v for k, v in sent.items())
    require_applied(
        tool, {"study_roles": dict(sent)}, {"study_roles": dict(sent)} if held else None
    )


#: X12 (lane R2 §4.2): the causes whose fix is to read the study again (it is running, or it has not run yet).
_CAUSE_READS = frozenset({"running", "not_run"})


def apply_cause(err: KeelError, cause: Mapping[str, Any], args: Args) -> KeelError:
    """Q-9645 (X12): a data read with no rows, answered with its served ``cause`` (``include=cause``, level 1). The
    refusal's own message stays; the cause's words and what to do (``next``) replace the one fixed "Read the study to
    see which parts have run." The call is the one that can change it: the study read for a step that is running or
    has not run, the retry of a failure a retry can change (``retry`` true), else none, since reading again or
    running again changes nothing (a locked step, a cleared or never-kept detail, a step that does not apply)."""
    said = " ".join(
        str(cause[k]).strip()
        for k in ("words", "next")
        if isinstance(cause.get(k), str) and cause[k].strip()
    )
    study_id = args.get("study_id") if isinstance(args, Mapping) else None
    kind = cause.get("cause")
    tool: str | None = None
    built: dict[str, Any] | None = None
    if study_id and kind in _CAUSE_READS:
        tool = "keel_research_get"
        built = {
            "study_id": study_id,
            **({"version": args["version"]} if args.get("version") else {}),
        }
    elif study_id and kind == "failed" and cause.get("retry") is True:
        tool = "keel_research_plan"
        built = {
            "study_id": study_id,
            **({"version": args["version"]} if args.get("version") else {}),
            "retry": True,
        }
    err.recovery_tool, err.recovery_tool_args = tool, built
    err.suggestion = said or err.suggestion
    err.retryable = False
    return err


def read_source(args: Mapping[str, Any]) -> str | None:
    """``source``, or the CLI's ``--source-file`` twin (07 §2.2's CLI forms)."""
    from pathlib import Path

    if args.get("source") is not None and args.get("source_file") is not None:
        invalid("Send source or source_file, not both.")
    if args.get("source_file") is not None:
        return Path(str(args["source_file"])).expanduser().read_text()
    return args.get("source")


#: 13 §2.1 (WL-AG-10): the served discriminator the card picks its layout by, never a sniffed shape. Only a read of
#: one whole study (`study`) draws the study card; a plan is one row, a run the fixed-height run card, the list a list
#: card, one chart's data a chart card, and addresses and a project one receipt row (RI-603: these four drew an
#: empty "Untitled" study card).
VIEW_MODES = frozenset({"plan", "run", "study", "list", "chart", "addresses", "project", "library"})
#: 13 §2.1's sizes: `progress` is the run card's one fixed height.
VIEW_SIZES = frozenset({"receipt", "view", "progress"})


def study_result(
    env: Mapping[str, Any], text: str, *, size: str = "view", mode: str = "study"
) -> Any:
    """The envelope every research tool returns: the served JSON, and the text
    as ``view.markdown`` (``kind: "study"``, 07 §3.1), with ``view.mode`` and
    ``view.size`` set here for every tool and read (13 §2.1)."""
    if mode not in VIEW_MODES or size not in VIEW_SIZES:
        raise ValueError(f"research view mode/size {mode!r}/{size!r} is not one of 13 §2.1's")
    from ._base import OutcomeResult, election_key

    extra = {k: v for k, v in env.items() if k != "view"}
    study = env.get("study") if isinstance(env.get("study"), Mapping) else {}
    obj = study.get("study_id") or study.get("share_id")
    # `{object, at, seq}`: which card a newer one supersedes (the shared rule).
    extra["view"] = {
        "kind": "study",
        "mode": mode,
        "size": size,
        "markdown": text,
        **election_key(obj),
    }
    if isinstance(study.get("version"), int):
        # CARDUI (13 §4.4): the version a card reads joins its election key, so an older version's card reads
        # "shown below" rather than "superseded" when a newer card of the same study arrives.
        extra["view"]["version"] = study["version"]
    if mode in ("run", "study"):
        from ._toolsets import level1_on

        if level1_on():
            # RW-52, L2-27 (round 3b item 22): a run or a study read names its next call, running or done.
            nxt = study_next_call(env)
            if nxt is not None:
                extra["next_call"] = nxt
            # Agent-surface-quality (lane K3): the line a done study's text carries near its top (checks not met, where
            # a finding is kept) rides structuredContent too, as `next` (Q-8430's channel: ChatGPT drops the text when
            # a card draws). The adapter prints no `next` the markdown already holds.
            from ._study_next import with_after

            with_after(extra, env, text, level1=True)
    hero = (env.get("links") or {}).get("app") if isinstance(env.get("links"), Mapping) else None
    return OutcomeResult(hero_url=hero, extra=extra)


def _guarded(handler: Callable[..., Any], tool: str | None = None) -> Callable[..., Any]:
    def guarded(args: dict, ctx: Any) -> Any:
        try:
            return handler(args, ctx)
        except KeelError as err:
            apply_research_refusal(err, args, app_url=research_url(ctx), tool=tool)
            raise

    return guarded


def register_research(
    name: str,
    path: tuple[str, ...],
    description: str,
    properties: dict[str, Any],
    required: list[str],
    action: str,
    handler: Callable[..., Any],
    *,
    read: bool,
    title: str,
    rate_tier: str | None = None,
    cli_only: bool = False,
    listed_description: str | None = None,
    listed_omit: tuple[str, ...] = (),
    destructive: bool = False,
    idempotent: bool = False,
    toolset: str | None = None,
) -> Any:
    """Register one research OutcomeTool (07 §5.1).

    ``read`` tools resolve to the ``read`` rate tier; every other hostable
    tool states its tier (Q-6789). ``listed_omit`` names the arguments the
    listed schema leaves out (the local-file twin).
    """
    from . import register
    from ._base import LISTED_SCHEMA_OMISSIONS, OutcomeTool, listed_schema

    full_name = f"keel_{name}"
    schema = {"type": "object", "properties": properties, "required": required}
    listed = None
    if listed_description is not None:
        if listed_omit:
            LISTED_SCHEMA_OMISSIONS[full_name] = frozenset(listed_omit)
        listed = listed_schema(full_name, schema)
    return register(
        OutcomeTool(
            name=full_name,
            cli_path=path,
            toolset=toolset or ("read-only" if read else "backtest"),
            description=description,
            listed_description=listed_description,
            input_schema=schema,
            listed_input_schema=listed,
            annotations={
                "title": title,
                "readOnlyHint": read,
                "destructiveHint": destructive,
                # A read is idempotent; a write states it.
                "idempotentHint": idempotent or read,
                "openWorldHint": False,
            },
            handler=_guarded(handler, full_name),
            required_action=action,
            rate_tier=rate_tier,
            cli_only=cli_only,
            confirm_in_cli=destructive,
        )
    )


def line_before_link(text: str, line: str | None) -> str:
    """Add ``line`` above the text's last line ("View in Keel: …", 07 §3.2 rule 9)."""
    if not line:
        return text
    head, sep, last = text.rpartition("\n")
    return f"{head}\n{line}\n{last}" if sep else f"{line}\n{text}"


def lead_line(text: str, line: str | None) -> str:
    """Put ``line`` first (an edit answers with what it now shows, the Q-3639 lesson)."""
    return f"{line}\n{text}" if line else text
