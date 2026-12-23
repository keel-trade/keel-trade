"""What a finished study's answer says next (agent-surface-quality spec 01 §4 K, lane K3).

The review of 2026-12-21 (report I §2.3) read the answers an agent got at the point most study sessions stop. A
Check whose bars were not met ended on a list of charts: "no sentence says what to do with a failed check, and no
record is named"; of 85 sessions with a study, 34 went back to backtests and none wrote a record. This module writes
the one line a finished study's text carries near its top (:func:`study_after`), and the same line rides
``structuredContent`` as ``next`` (ChatGPT drops the text when a card draws; Q-8430's channel):

* **Checks not met**: how many, which, that each is a number that did not reach its bar on the study's own days and
  coins (a backtest of other days is a different sample: the Check that read 0 of 6 after a +55.7% backtest measured
  the last 365 days), and the read of the chart behind the first.
* **Every check met** (a Check of one strategy): the paper start, one call.
* **Where what was found is kept**: the record, as the ready call (a compare says the same of a decision,
  ``_backtest_steps.record_line``, the sentence Q-9758 proved), with ``keel_find`` as the read that returns it.

Facts and ready calls, offered and never required (ASQ-15); no grade (07 §3.2 rule 7: ``_research_view.VERDICT_WORDS``;
"Keel does not grade a result: each of the user's bars is reported as met or not met", the research help page). Only
the reader's own study that is done, with level 1 on; otherwise ``None`` and the answer is today's.
"""

# grounded-in: libs/research/reference/research.md ("Reading the answer"); keel/skills/overfit-check ("Read every
# row", "The bar is the person's"); keel/skills/deploy-and-monitor ("Paper is one call").

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any


#: The state a study's conclusion is read in: it ran in full (a partial run's next call plans its retry).
DONE_STATE = "completed"
#: How many checks not met are named before "and N more".
NAMED_MAX = 2

NOT_MET_WORDS = (
    "{n} of {count} checks not met: {named}. A check not met is a number that did not reach its bar on this study's "
    "days and coins{days}; a backtest over other days is a different sample. {call} reads the chart for the first "
    "({title})."
)
#: Review C M4: the paper call takes the strategy and starts its newest version, so the line is said only when the
#: version the Check measured IS the newest (:func:`checked_is_newest`), and says which version that is.
ALL_MET_WORDS = (
    "All {count} checks met on this study's days and coins{days}. {call} starts a simulated paper run of version "
    "{version}, the one this Check measured and the strategy's newest; no real orders are placed."
)
#: The record's home, in the form a compare says it (``_backtest_steps.record_line``: the opening Q-9758 proved, then
#: the ready call with the one argument the caller writes left open).
RECORD_WORDS = "What this study showed is kept in Keel as a record: {call}."
RECORD_FOUND = " {find} returns it in a later session."
#: The argument a record's writer fills in, as ``_backtest_steps.record_line`` writes it.
RECORD_FACT = "fact=<what it showed, one sentence>"

_STRATEGY_REF = re.compile(r'^Strategy\("(str_[0-9a-z]+)@(\d+)"\)$')
#: The stale fact keel-api's study read serves when a subject has a newer version, or was deleted
#: (``research.lifecycle``: both carry this kind).
NEWER_SUBJECT = "newer_subject"


def _not_met_rows(env: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The counted check rows whose bar was not met: a row with a bar, over a step the version ran, with ``met``
    false. A row with no number is neither met nor missed (``_research_view.check_counts``)."""
    from ._research_view import _locked_steps, _row_locked

    checks = env.get("checks")
    rows = checks.get("rows") if isinstance(checks, Mapping) else None
    locked = _locked_steps(env)
    return [
        r
        for r in rows or []
        if isinstance(r, Mapping)
        and not _row_locked(r, locked)
        and (r.get("op") or r.get("bar_words"))
        and r.get("met") is False
    ]


def _days_words(env: Mapping[str, Any]) -> str:
    """`` (Mar 23, 2025 to Oct 28, 2026)``: the days the study measured, its last day covered (the footing's end is
    exclusive, 3D-1); empty when the footing serves no readable days."""
    from ._research_view import _day, _last_covered

    footing = env.get("footing")
    days = footing.get("days") if isinstance(footing, Mapping) else None
    if not isinstance(days, Mapping) or not days.get("start") or not days.get("end"):
        return ""
    last = _last_covered(days) or str(days["end"])
    try:
        return f" ({_day(str(days['start']))} to {_day(last)})"
    except ValueError:
        return ""


def chart_of(env: Mapping[str, Any], row: Mapping[str, Any]) -> tuple[int, str]:
    """The view that draws the step a check row reads: ``(index, title)``. A view of exactly the row's output, else
    the last view of the same step (a step's breakdown follows its overview in Keel's templates), else view 0, the
    checks' own table."""
    ref = str(row.get("ref") or "")
    step = ref.split(".", 1)[0]
    views = [
        v
        for v in env.get("views") or []
        if isinstance(v, Mapping)
        and isinstance(v.get("index"), int)
        and not isinstance(v.get("index"), bool)
        and v.get("title")
    ]
    exact = [v for v in views if v["index"] != 0 and str(v.get("of") or "") == ref]
    same = [v for v in views if v["index"] != 0 and str(v.get("of") or "").split(".", 1)[0] == step]
    picked = exact[-1] if exact else same[-1] if step and same else None
    if picked is not None:
        return picked["index"], str(picked["title"])
    first = next((v for v in views if v["index"] == 0), None)
    return 0, str(first["title"]) if first else "the checks"


def checked_strategy(env: Mapping[str, Any]) -> tuple[str, int] | None:
    """The strategy and the version a Check of one strategy measured (its one subject, ``Strategy("str_…@n")``):
    ``(strategy id, n)``, else ``None``."""
    study = env.get("study") if isinstance(env.get("study"), Mapping) else {}
    kind = study.get("kind_label") if isinstance(study.get("kind_label"), Mapping) else {}
    subjects = [s for s in env.get("subjects") or [] if isinstance(s, Mapping)]
    if kind.get("key") != "check" or len(subjects) != 1:
        return None
    match = _STRATEGY_REF.match(str(subjects[0].get("ref") or ""))
    return (match.group(1), int(match.group(2))) if match else None


def checked_is_newest(env: Mapping[str, Any]) -> bool:
    """Whether the version this study measured is KNOWN to be its strategy's newest: keel-api's study read serves
    ``stale``, a list that carries a :data:`NEWER_SUBJECT` fact when a subject has a newer version (or is gone). An
    answer that serves no ``stale`` list says nothing either way, so it is not known."""
    stale = env.get("stale")
    return isinstance(stale, list) and not any(
        isinstance(fact, Mapping) and fact.get("kind") == NEWER_SUBJECT for fact in stale
    )


def checks_line(env: Mapping[str, Any]) -> str | None:
    """The checks' sentence: what was not met and the chart behind the first; or, for a Check of one strategy whose
    counted checks were all met, the paper start. ``None`` with no counted check, or with none not met where no
    paper start applies."""
    from keel.errors import tool_on_surface

    from ._research_view import _target, check_counts, next_call

    counts = check_counts(env)
    if not counts or counts["count"] <= 0:
        return None
    missed = _not_met_rows(env)
    days = _days_words(env)
    if missed:
        named = "; ".join(str(r.get("label")) for r in missed[:NAMED_MAX])
        if len(missed) > NAMED_MAX:
            named += f" and {len(missed) - NAMED_MAX} more"
        index, title = chart_of(env, missed[0])
        return NOT_MET_WORDS.format(
            n=len(missed),
            count=counts["count"],
            named=named,
            days=days,
            call=next_call("keel_research_get", {**_target(env), "view": index}),
            title=title,
        )
    checked = checked_strategy(env)
    every_met = counts["met"] == counts["count"] and not counts.get("not_measured")
    # Review C M4: `keel_paper_deploy(strategy_id=…)` starts the strategy's NEWEST version. A Check pins the version
    # it measured (`str_…@3`) and its answer holds no version id the call could name, so the paper start is said only
    # when that version is known to be the newest; a Check of an older version names no paper start.
    if every_met and checked and checked_is_newest(env) and tool_on_surface("keel_paper_deploy"):
        strategy, version = checked
        return ALL_MET_WORDS.format(
            count=counts["count"],
            days=days,
            call=next_call("keel_paper_deploy", {"strategy_id": strategy}),
            version=version,
        )
    return None


def record_line(env: Mapping[str, Any]) -> str | None:
    """Where what the study showed is kept: ``keel_record``, said only where this surface lists it for the caller
    (level 1 and the service's ``records``), with ``keel_find`` where it is listed too. A fact about where a finding
    lives, never a request to write one."""
    from keel.errors import tool_on_surface

    from ._research_view import next_call

    study = env.get("study") if isinstance(env.get("study"), Mapping) else {}
    study_id = study.get("study_id")
    if not isinstance(study_id, str) or not tool_on_surface("keel_record"):
        return None
    call = next_call("keel_record", {"kind": "finding", "about": study_id})
    line = RECORD_WORDS.format(call=f"{call[:-1]}, {RECORD_FACT})")
    if tool_on_surface("keel_find"):
        from ._surface_hints import tool_ref

        line += RECORD_FOUND.format(find=tool_ref("keel_find"))
    return line


def study_after(env: Mapping[str, Any], *, level1: bool) -> str | None:
    """The one line a finished study's answer carries near its top, or ``None``: level 1 off, a share's snapshot (not
    the reader's study), or a study that is not done."""
    if not level1:
        return None
    study = env.get("study") if isinstance(env.get("study"), Mapping) else {}
    if study.get("share_id") or study.get("state") != DONE_STATE:
        return None
    said = [line for line in (checks_line(env), record_line(env)) if line]
    return " ".join(said) or None


def with_after(extra: dict[str, Any], env: Mapping[str, Any], text: str, *, level1: bool) -> None:
    """Put :func:`study_after`'s line on the answer as ``next``, ``structuredContent``'s copy of a line ``text``
    already holds. Nothing is added to an answer that serves a ``next`` of its own, or whose text is not the study's
    (a chart's rows, a part that did not run: ``study_text`` did not write it, so the line is not there)."""
    if extra.get("next"):
        return
    line = study_after(env, level1=level1)
    if line and line in text:
        extra["next"] = line
