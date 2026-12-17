"""Add a note to a study or project; set aside or bring back a study (07 §4.8, 08 §1.3, §1.4)."""

# grounded-in: libs/research/reference/research.md (keel_help topic "research").
#
# The request has no role: the server derives the author's role and source
# from the credential (08 R07-1). A set_aside note goes through the set-aside
# route and a restored note through restore, so the study's pointer moves in
# the same transaction. A note never feeds a measurement.

from keel.api_path import seg
from keel.errors import KeelError

from ._output_schemas import RESEARCH_INPUT_SCHEMAS
from ._research_commands import call, invalid, register_research, study_result


REQUIRED_ACTION = "backtest.research.update"
DESCRIPTION = (
    "Use when the user wants a hypothesis, a decision or a note kept on a study or project; "
    "not for changing what a study shows (keel_research_view_set). Appends one note; "
    "kind set_aside sets the study aside and restored brings it back."
)

_SCHEMA = RESEARCH_INPUT_SCHEMAS["keel_research_note"]
PROPERTIES = dict(_SCHEMA["properties"])
# Level 1 (T1, lane C1): the note is on any reference and is kept in the account's one list of records.
PROPERTIES["about"] = {
    "type": "string",
    "minLength": 1,
    "maxLength": 500,
    "description": (
        "The thing the note is on, as any reference (str_…@3, str_…@3{step[2].period=7}, btr_…, "
        "stu_…@1/out:check). It is kept in the account's records, resting on anchor; kind hypothesis is kept as "
        "a hypothesis and kind note as a finding. Up to 500 characters of body."
    ),
    "x-level1": "records",
}

#: The note kinds a note on a reference is kept as (lane C1's record kinds). ``decision`` takes a choice and
#: ``set_aside`` and ``restored`` act on a study, which a note's input cannot say: each is refused before any request.
ABOUT_KINDS = {"hypothesis": "hypothesis", "note": "finding", "agent_session": "finding"}


def _record(args, ctx):
    """Level 1 (T1): ``POST /v1/records`` with the note on ``about``, resting on ``anchor`` (the study or project it
    was written from). The stored record is the echo: its ``about.ref`` must be there (in the reference's canonical
    text, which may differ from the text sent)."""
    from ._base import require_applied
    from ._research_commands import research_url

    kind = args["kind"]
    if kind not in ABOUT_KINDS:
        invalid(
            f"A note of kind {kind} is not kept on a reference: send it on its study or project without about"
            + (
                ", or record the decision with its choice in keel_record."
                if kind == "decision"
                else "."
            )
        )
    sent = {
        "kind": ABOUT_KINDS[kind],
        "about": {"ref": args["about"]},
        "fact": args["body"],
        "rests_on": [args["anchor"]],
    }
    # One Idempotency-Key per call (L2-13, Q-9913): a note resent after a lost answer is one record.
    from ._idempotent import UNCODED, failure_code, write_key

    key = write_key("record")
    try:
        env = call(ctx, "post", "/v1/records", body=sent, headers=key)
    except KeelError as err:
        if failure_code(err) not in UNCODED:
            raise
        env = call(ctx, "post", "/v1/records", body=sent, headers=key)
    about = env.get("about") if isinstance(env.get("about"), dict) else {}
    require_applied(
        "keel_research_note",
        {"about": args["about"]},
        {"about": about.get("ref")} if about.get("ref") else None,
    )
    link = research_url(ctx)
    text = (
        f"Kept as a {env.get('kind') or ABOUT_KINDS[kind]} on {about.get('ref')} ({env.get('record_id')}), "
        f"resting on {args['anchor']}.\nView in Keel: {link}"
    )
    return study_result({**env, "links": {"app": link}}, text, size="receipt")


def _handler(args, ctx):
    if args.get("about"):
        return _record(args, ctx)
    anchor, kind, body = args["anchor"], args["kind"], args["body"]
    if kind in ("set_aside", "restored"):
        if not anchor.startswith("stu_"):
            invalid("Only a study is set aside or brought back.")
        path = f"/v1/research/studies/{seg(anchor)}"
        env = (
            call(ctx, "post", f"{path}/set-aside", body={"reason": body})
            if kind == "set_aside"
            else call(ctx, "post", f"{path}/restore", body={})
        )
    else:
        env = call(
            ctx, "post", "/v1/research/notes", body={"anchor": anchor, "kind": kind, "body": body}
        )
    words = str(env.get("words") or env.get("said") or "")
    # 07 §3.2 rule 9 (A3 #12): a note's receipt ends "View in Keel", the study's page for a study's note, else
    # the Research home (a project's; the note answer serves no link).
    from ._research_commands import research_url
    from .open_in_app import app_base, research_link

    link = (
        research_link("study", anchor, origin=app_base(ctx))
        if anchor.startswith("stu_")
        else research_url(ctx)
    )
    return study_result(
        {**env, "links": env.get("links") or {"app": link}},
        f"{words}\nView in Keel: {link}",
        size="receipt",
    )


TOOL = register_research(
    "research_note",
    ("research", "note"),
    DESCRIPTION,
    PROPERTIES,
    list(_SCHEMA["required"]),
    REQUIRED_ACTION,
    _handler,
    read=False,
    rate_tier="mutation",
    title="Add Study Note",
    # D-344 (3): not destructive. A note is appended; kind set_aside moves a study to Set aside, which is
    # reversible: kind restored brings it back, and nothing is deleted.
)
