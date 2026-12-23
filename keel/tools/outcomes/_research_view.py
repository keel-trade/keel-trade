"""The one text and envelope builder for Research's agent surfaces (spec 07 §3.2, §3.3, §3.5).

Every research tool's text block is built here from keel-api's served JSON
(the route contract, ``services/keel-api/src/schemas/research.py``): the CLI
prints it, MCP hosts read it as ``content``. Nothing here measures, rounds a
measurement into a claim, or writes a sentence keel-api serves: plan, queue,
limit and refusal words are ``words.py``'s (RL-53) and arrive in the payload;
state words and the footing come from ``card_summary`` (07 §3.7).

The rules (07 §3.2, each tested):

1. the first line is ``{kind label} · {title} · version {n} · {state words}``;
2. the footing line names the days, the split, the coins and how they were
   chosen, the costs and the data;
3. every measurement line carries value, unit, interval (or its withheld
   reason) and sample; the method versions are said once;
4. lists name their population, write at most 25 rows, and name the call that
   reads the rest;
5. what was not measured is said;
6. a platform failure reads "didn't finish on our side", never a failed check;
7. no verdict words (``VERDICT_WORDS``; AT-7 scans this module's copy);
8. numbers are formatted by the one formatter, the vendored
   ``pipeline_engine.units.format_unit_value`` (an unknown unit raises);
9. the last line is ``View in Keel: {url}``;
10. the text is at most 8,000 characters at the largest legal shape.

Every ``next`` call is generated from the registry the caller is served
(:func:`next_call`): a tool the surface does not serve becomes
``keel_app_link`` to the page that does it (07 §3.4, AT-14).
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from typing import Any


__all__ = [
    "Keep",
    "LIST_ROWS_MAX",
    "TEXT_MAX_CHARS",
    "VERDICT_WORDS",
    "bar_row",
    "data_text",
    "next_call",
    "plan_next",
    "plan_text",
    "project_text",
    "structured_study",
    "study_text",
]

TEXT_MAX_CHARS = 8_000
LIST_ROWS_MAX = 25
STRUCTURED_CHECK_ROWS = 5
#: 07 §4.4: a step the reader's plan does not include, on its own line (a plan's step, a bar over a step the version
#: ran without), with no number. The full sentence, ``words.agent_locked_step``'s, is served in ``locked[].words``.
NOT_INCLUDED = "not included in this account's plan"

#: 07 §3.2 rule 7: copy never judges. AT-7 scans this module's literals for them.
VERDICT_WORDS = (
    "robust",
    "overfit",
    "holds up",
    "fragile",
    "mixed",
    "strong",
    "weak",
    "good",
    "bad",
)

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


# ── Small formatters ──────────────────────────────────────────────────────────


def _day(value: str | None) -> str:
    """``2025-03-23`` → ``Mar 23, 2025``: 06 §12.7's served day words, month first (keel-api's ``words.served_day``,
    7794649523), so the text never mixes "23 Mar 2025" with a served "picked Mar 23, 2025". The year is always
    written: an agent's text is read without the reader's calendar."""
    if not value:
        return "?"
    d = date.fromisoformat(str(value)[:10])
    return f"{_MONTHS[d.month - 1]} {d.day}, {d.year}"


def _value(value: Any, unit: str | None) -> str:
    """A served measurement in its unit, through the one formatter (rule 8)."""
    if value is None:
        return "not measured"
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return str(value)
    if not unit:
        return format(value, ".12g")
    from pipeline_engine.units import RESEARCH_UNIT_KEYS, format_unit_value

    return format_unit_value(value, unit, keys=RESEARCH_UNIT_KEYS)


def _sample(item: Mapping[str, Any]) -> str:
    """A number's sample as served (D9, STG-SURFACES #2): keel-api's ``sample_words`` (``research.words``: a bar's
    sample line, a measure's counts or span), the string the card and the app show, never rebuilt from ``sample`` here.
    AUDIT-WORDS M7: empty when none is served (the footing line states the study's days), never "sample not stated"."""
    said = item.get("sample_words")
    return str(said) if isinstance(said, str) and said else ""


#: AUDIT-WORDS M6: a served reason's own lead word, dropped where the line already says it ("no interval (…)",
#: "not measured: …"), so a line never reads "interval withheld: Withheld: …".
_REASON_LEADS = ("withheld:", "no interval:", "not measured:")


def _why(reason: Any) -> str:
    """A served reason as a clause (:func:`_clause`) without its lead word (:data:`_REASON_LEADS`)."""
    said = _clause(reason)
    for lead in _REASON_LEADS:
        if said.lower().startswith(lead):
            said = said[len(lead) :].strip()
            break
    return said


def _no_interval(reason: Any) -> str:
    """M6: a number without an interval, and why when a reason is served: "no interval (the values share their
    data)"."""
    why = _why(reason)
    return f"no interval ({why})" if why else "no interval"


def _clause(reason: Any) -> str:
    """A served sentence used as a clause inside a line: its closing full stop dropped, so the line never reads
    ".;" (MCP-FINAL #8). The words are otherwise as served."""
    return str(reason).strip().rstrip(".").strip() if isinstance(reason, str) else ""


def _interval(item: Mapping[str, Any]) -> str:
    iv = item.get("interval")
    if iv:
        unit = item.get("unit")
        return f"interval {_value(iv.get('lo'), unit)} to {_value(iv.get('hi'), unit)}"
    return _no_interval(item.get("withheld_reason"))


def _met(row: Mapping[str, Any]) -> str:
    """A bar's verdict; empty with no verdict (AUDIT-WORDS M5: a measured number with no bar set read "No bar set; not
    measured"). A bar with no number says why in its own line (:func:`bar_row`)."""
    met = row.get("met")
    if met is None:
        return ""
    return "met" if met else "not met"


def _join(*parts: str) -> str:
    """A measurement line's clauses, the empty ones left out (M5, M7)."""
    return "; ".join(p for p in parts if p)


def _quote(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


#: RI-253: what a listed caller is pointed to when an unserved call names no study (07 §3.2 rule 9: every research
#: answer's last line is "View in Keel: {url}").
VIEW_IN_KEEL = "the View in Keel link below"


def next_call(tool: str, args: Mapping[str, Any], *, app_url: str | None = None) -> str:
    """A generated next call for THIS caller's surface (07 §3.4, AT-14).

    On the listed profile a tool the listing does not serve is replaced by ``keel_app_link`` to the study's page:
    ``keel_app_link(id="stu_…")`` (RI-238 links a study id to ``/research/{id}``). The tool takes an ``id`` and has no
    ``url`` argument, so the ``keel_app_link(url=…)`` this once rendered was refused as an unexpected argument
    (RI-253; ``_research_commands`` took the same fix for refusals, RI-237). A call that names no study has no link
    call to make: it points to the answer's own "View in Keel" line (``app_url`` is that link; it never becomes an
    argument).
    """
    from ._toolsets import is_listed_profile, listed_profile_tools

    if is_listed_profile() and tool not in listed_profile_tools():
        study_id = args.get("study_id")
        if isinstance(study_id, str) and study_id.startswith("stu_"):
            return f"keel_app_link(id={_quote(study_id)})"
        return VIEW_IN_KEEL
    rendered = ", ".join(f"{k}={_quote(v)}" for k, v in args.items() if v is not None)
    return f"{tool}({rendered})"


class Keep(str):
    """A line the cap never drops (WL-AG-04, A3 #8): one that acts (``Run it: …``, a next call, the call that reads
    the rest of a list) or that a reader cannot do without. The first line and the ``View in Keel`` line are kept
    too, by position."""


MORE_IN_THE_APP = "(more in the app)"


def _cap(lines: Sequence[str], last: str) -> str:
    """Join, keeping the first line, every :class:`Keep` line and the last line, and hold rule 10 by construction:
    body detail is dropped from the end first, whole lines only (never a cut sentence), and "(more in the app)"
    stands where the first dropped line stood. Until A3 #8 the cap popped from the end, and a plan's last body line
    is its "Run it" line: a 40-step plan lost the one line that acts."""
    body = [line for line in lines if line]
    dropped: set[int] = set()

    def render() -> str:
        out: list[str] = []
        for i, line in enumerate(body):
            if i not in dropped:
                out.append(line)
            elif i == min(dropped):
                out.append(MORE_IN_THE_APP)
        return "\n".join([*out, last])

    text = render()
    for i in range(len(body) - 1, 0, -1):
        if len(text) <= TEXT_MAX_CHARS:
            break
        if not isinstance(body[i], Keep):
            dropped.add(i)
            text = render()
    return text


def _once(messages: Sequence[str], paths: Sequence[str | None]) -> list[str]:
    """WL-AG-04: a served warning repeated across steps prints once with its count, in first-seen order ("…
    (on 40 steps)"); a plan of 40 steps served ``STUDY_PLAN_STORED_EXPIRING`` 40 times, line by line."""
    seen: dict[str, list[str | None]] = {}
    for message, path in zip(messages, paths, strict=True):
        if message:
            seen.setdefault(message, []).append(path)
    out = []
    for message, where in seen.items():
        if len(where) == 1:
            out.append(message)
        elif all(str(p or "").startswith("/steps/") for p in where):
            out.append(f"{message} (on {len(where)} steps)")
        else:
            out.append(f"{message} ({len(where)} times)")
    return out


# ── The footing (rule 2) ──────────────────────────────────────────────────────


def count_words(n: int, one: str, many: str | None = None) -> str:
    """``research.words.count_words``' rule: "1 coin", "30 coins" (STG-SURFACES #1: the footing read "1 coins")."""
    return f"{n:,} {one if n == 1 else (many or one + 's')}"


def _last_covered(days: Mapping[str, Any]) -> str | None:
    """3D-1: a footing's ``days.end`` is the study's declared end, EXCLUSIVE (``Days(start, end)`` covers ``start <= D
    < end``, ``research.execute``; ``research.words.days_words`` says ``end`` − 1). The last day covered as an ISO
    day, or None when the window is not two readable days with ``end`` after ``start`` (then the footing prints the
    served end, as before)."""
    try:
        start = date.fromisoformat(str(days.get("start"))[:10])
        end = date.fromisoformat(str(days.get("end"))[:10])
    except ValueError:
        return None
    return (end - timedelta(days=1)).isoformat() if end > start else None


def footing_words(footing: Mapping[str, Any] | None) -> str | None:
    if not footing:
        return None
    days = footing.get("days") or {}
    # 3D-1 (RW-8): the footing printed the exclusive end as if it were the last day, so a study on
    # ``Days("2025-01-01", "2026-06-30")`` read "to Jun 30, 2026 · data as of Jun 30" and ended on Jun 29, a day short
    # of a backtest whose last day was Jun 30. It now names the last day covered and says the end is not included,
    # as a run's conditions sentence does (3C-5) and as keel-api's own window words do.
    last = _last_covered(days)
    line = f"Days {_day(days.get('start'))} to {_day(last or days.get('end'))}"
    if days.get("start_moved_from"):
        line += f" (moved from {_day(days['start_moved_from'])})"
    if footing.get("split"):
        line += f", split {_day(footing['split'])}"
    if last is not None:
        line += f"; the end, {_day(days.get('end'))}, is not included"
    coins = footing.get("coins") or {}
    chosen = str(coins.get("chosen") or "")
    chosen = chosen[:1].lower() + chosen[1:]
    with_data = coins.get("with_data")
    if (
        isinstance(coins.get("count"), int)
        and isinstance(with_data, int)
        and with_data < coins["count"]
    ):
        # L2-37 (T37, level 1): "20 coins named, 19 with data" (keel-api serves with_data only at level 1, once the
        # run set finished); all of them with data reads as before
        line += f" · {count_words(coins['count'], 'coin')} named, {with_data:,} with data: {chosen}"
    else:
        line += (
            f" · {count_words(coins['count'], 'coin')}: {chosen}"
            if isinstance(coins.get("count"), int)
            else ""
        )
    costs = footing.get("costs")
    served = footing.get("costs_words")
    if isinstance(served, str) and served.strip():
        # Q-8999 item 3: keel-api words the same costs with the split an agent needs to send them back, "9 bp a
        # fill (fee 4.5 bp, slippage 4.5 bp)" or "No costs" (``research.words.costs_words``, served on the plan's
        # and the study's footing). Those are the words; the line below is kept for a footing that serves none.
        served = served.strip()
        line += f" · {served[:1].lower()}{served[1:]}" if costs == "none" else f" · costs {served}"
    elif costs == "none" or not costs:
        line += " · no costs"
    else:
        # RI-507: fee PLUS slippage a fill, as the card's served footing line says it (research.card_summary
        # .cost_bp_a_fill, D-113); the fee alone read 4.5 where the card reads 9
        fill = float(costs.get("fee", 0)) + float(costs.get("slippage", 0))
        line += f" · costs {format(fill * 10_000, '.4g')} bp a fill"
    if footing.get("delay"):
        line += f" · trading {footing['delay']} bar{'s' if footing['delay'] != 1 else ''} late"
    if footing.get("leverage") not in (None, 1, 1.0):
        line += f" · exposure multiple {format(footing['leverage'], 'g')}"
    line += f" · data as of {_day(last or days.get('end'))}"
    return line


# ── A study (07 §4.4) ─────────────────────────────────────────────────────────


#: AUDIT-WORDS M1: a state in the card's words (``research.card_summary.state_words``) for a read that serves no
#: card; the raw state ("planned") is never printed.
STATE_WORDS = {
    "planned": "Planned",
    "queued": "Queued",
    "running": "Running",
    "cancel_requested": "Stopping",
    "cancelled": "Stopped",
    "failed": "Didn't finish",
    "completed": "Done",
    "completed_partial": "Done",
}


def _state_words(env: Mapping[str, Any]) -> str:
    card = env.get("card_summary") or {}
    said = card.get("state_words")
    if isinstance(said, str) and said:
        return said
    return STATE_WORDS.get(str((env.get("study") or {}).get("state") or ""), "")


def _first_line(env: Mapping[str, Any]) -> str:
    study = env.get("study") or {}
    kind = (study.get("kind_label") or {}).get("name", "Study")
    state = _state_words(env)
    if study.get("share_id"):
        # AUDIT-WORDS M64: the app's noun for a share, "Shared study"
        line = f"Shared study · {kind} · {study.get('title', '')} · as run {_day(study.get('as_run_on'))}"
        by = _shared_by(env)
        return f"{line} · shared by {by}" if by else line
    line = f"{kind} · {study.get('title', '')} · version {study.get('version')}"
    line += f" · {state}" if state else ""
    linked = study.get("linked_from")
    if linked:
        # D-176 (RI-178): the served words ("Linked from a study that was deleted" once the source is gone, when
        # study_id is null); the id and version stay for an agent's next call while the source exists.
        said = linked.get("words")
        if linked.get("study_id"):
            line += f" · from {linked['study_id']} v{linked.get('version')}"
            if said:
                line += f" ({said})"
        elif said:
            line += f" · {said}"
    return line


def _shared_by(env: Mapping[str, Any]) -> str | None:
    """07 §4.4: a share's maker, "Keel" exactly when the share is Keel's own (``by_keel``, RI-235: no display name
    makes a share Keel's), else the sharer's name while the share shows it (``card_summary.maker``, D-199); null when
    the share shows no name."""
    if env.get("by_keel") is True:
        return "Keel"
    card = env.get("card_summary") or {}
    # AUDIT-WORDS M22: the served maker words ("by your agent"), never the raw maker ("your_agent")
    said = card.get("maker_words")
    if isinstance(said, str) and said.startswith("by "):
        return said[3:] or None
    maker = card.get("maker")
    if not maker or maker == "keel":
        return None
    return _MAKER.get(str(maker), str(maker))


_MAKER = {"you": "you", "your_agent": "your agent"}


#: ``research.words._KEEP_CAPITAL``: the words a label keeps capitalised inside a sentence.
_KEEP_CAPITAL = frozenset({"Sharpe", "CAGR", "BTC", "IC", "Keel"})


def _method_line(env: Mapping[str, Any]) -> str | None:
    """D-401 (STG-SURFACES #8): the served plain-words sentence (``words.method``, ``research.words.method_line``: "Measured
    with the backtest, costs from none to six times and …"), so the text and the app say one thing; a server before it
    serves none, and the text names every step by its served label. Never a class name or a version."""
    said = (env.get("words") or {}).get("method")
    if isinstance(said, str) and said.strip():
        return said.strip()
    steps = env.get("steps")
    if not isinstance(steps, list) or not steps:
        return None
    # D-401: steps by their served labels in words, never "Backtest v1"
    seen: list[str] = []
    for s in steps:
        label = str(s.get("label") or "").strip()
        first = label.split(" ", 1)[0]
        # research.words' sentence rule: a name or an acronym keeps its capital ("Sharpe discounted for …")
        said = label if first in _KEEP_CAPITAL or first.isupper() else label[:1].lower() + label[1:]
        if said and said not in seen:
            seen.append(said)
    return ("Measured with " + ", ".join(seen) + ".") if seen else None


def _locked_steps(env: Mapping[str, Any]) -> set[str]:
    """The step ids whose served run state is ``locked`` for this reader (04 §2.4, D-198): a step the reader's plan
    cannot run and the read version holds no evidence of (``research.run_state.step_run_states``).

    RI-267: a read that serves no run state for a step (a share read serves no steps) reads each bar row's own
    ``locked`` (RI-249: the version ran without that step, the snapshot's frozen flag), so a shared Free Check's
    re-picking bar reads as the study read's does. Where the step's run state is served it wins: a Pro reader of a
    version that ran without re-picking reads ``needs_run`` (RI-223), never locked, though the row says ``locked``."""
    out: set[str] = set()
    stated: set[str] = set()
    for step in env.get("steps") or []:
        state = step.get("run_state") if isinstance(step, Mapping) else None
        if isinstance(state, Mapping):
            stated.add(str(step.get("id")))
            if state.get("state") == "locked":
                out.add(str(step.get("id")))
    checks = env.get("checks")
    for row in (checks.get("rows") or []) if isinstance(checks, Mapping) else []:
        step = str(row.get("ref") or "").split(".", 1)[0] if isinstance(row, Mapping) else ""
        if step and row.get("locked") is True and step not in stated:
            out.add(step)
    return out


def _target(env: Mapping[str, Any]) -> dict[str, str]:
    """The id a next call reads this answer by: ``study_id``, or a share read's ``share_id`` (A3 #4: the "more
    bars" call of a share once named no id at all)."""
    study = env.get("study") or {}
    if study.get("study_id"):
        return {"study_id": str(study["study_id"])}
    if study.get("share_id"):
        return {"share_id": str(study["share_id"])}
    return {}


#: A check row with no bar (a seed's or Keel's Checks) on a snapshot frozen before D-407 still says this; the text
#: never prints it (D-407 (2): no "No bar set" on a row).
NO_BAR_SET = "No bar set"

#: research.words.NO_BARS_WORDS (D-407 (2)): the one line a Check with no bars set says under its measured checks, the
#: same words the app, the card and chat say: the owner's, and a share's or showcase's reader's.
NO_BARS_WORDS = {
    "owner": "Set a bar on any check to see whether it meets it",
    "copy": "Make it yours to set your own bars",
}


def _lock_more(env: Mapping[str, Any]) -> dict[str, str]:
    """Research D-422 (value-and-pricing spec 02 §C3.1, §C3.2): the plans that include each locked step, as served
    (``locked[].more``, "Trader, Quant and Pro"), by step id; empty where none is served (the app, the top plan, the
    listed profile, which strips the rows)."""
    return {
        str(lk.get("step")): str(lk["more"])
        for lk in env.get("locked") or []
        if isinstance(lk, Mapping) and lk.get("step") and lk.get("more")
    }


def _row_locked(r: Mapping[str, Any], locked: set[str]) -> bool:
    """A bar over a step the version ran without, on a plan without it (RI-243): no number, and out of the served
    count. The one test :func:`bar_row` and :func:`check_counts` share, so the rows that read "not included" are the
    rows the head line counts as such."""
    return r.get("met") is None and str(r.get("ref") or "").split(".", 1)[0] in locked


def check_counts(env: Mapping[str, Any]) -> dict[str, int] | None:
    """Q-8999 item 4: how a study's listed check rows add up to its served count. keel-api counts only the bars that
    apply (``checks.count``: a row that is not locked and has a bar set, ``research.lifecycle``) and serves every
    row, so a Free Check reads ``count: 6`` over 8 rows. ``{rows_total, count, met, not_included, no_bar}``:
    ``not_included`` the rows over a step the account's plan does not include (:func:`_row_locked`), ``no_bar`` the
    others with no bar set. None when the read serves no checks. Read by the text's head line and by
    ``structuredContent`` (:func:`structured_study`), so the two say the same numbers."""
    checks = env.get("checks")
    if not isinstance(checks, Mapping):
        return None
    rows = [r for r in checks.get("rows") or [] if isinstance(r, Mapping)]
    locked = _locked_steps(env)
    not_included = sum(1 for r in rows if _row_locked(r, locked))
    no_bar = sum(
        1 for r in rows if not _row_locked(r, locked) and not r.get("op") and not r.get("bar_words")
    )
    # R3b-int:249 (open list L1-37): a counted row with no number is neither met nor missed; "(8; 0 met)" over five
    # unmeasured rows read as five misses. Counted here so the head says them apart.
    not_measured = sum(
        1
        for r in rows
        if not _row_locked(r, locked)
        and (r.get("op") or r.get("bar_words"))
        and r.get("met") is None
        and r.get("value") is None
    )
    return {
        "rows_total": len(rows),
        "count": int(checks.get("count", len(rows))),
        "met": int(checks.get("met") or 0),
        "not_included": not_included,
        "no_bar": no_bar,
        "not_measured": not_measured,
    }


def _checks_head(counts: Mapping[str, int]) -> str:
    """The checks list's head line. "Your checks (6; 1 met):" when every listed row is counted. When rows are
    listed that the served count leaves out (Q-8999 item 4: a Free Check read "(6; 1 met)" over eight rows), it
    says how many are listed and why the rest are not counted, "Your checks (8; 2 not included in this account's
    plan; 1 of the other 6 met):", in the words the rows themselves use. No plan is named."""
    total, count, met = counts["rows_total"], counts["count"], counts["met"]
    # L1-37: the rows with no number said apart from the met and the missed ("0 met, 5 not measured").
    unmeasured = counts.get("not_measured") or 0
    met_words = f"{met} met" + (f", {unmeasured} not measured" if unmeasured else "")
    if total <= count:
        return f"Your checks ({count}; {met_words}):"
    parts = [str(total)]
    if counts["not_included"]:
        parts.append(f"{counts['not_included']} {NOT_INCLUDED}")
    if counts["no_bar"]:
        parts.append(f"{counts['no_bar']} with no bar set")
    adds_up = counts["not_included"] + counts["no_bar"] == total - count
    parts.append(f"{met} of the other {count} met" if adds_up else f"{met} of {count} met")
    if unmeasured:
        parts[-1] += f", {unmeasured} not measured"
    return f"Your checks ({'; '.join(parts)}):"


def _check_rows_listed(text: Any) -> int:
    """How many check rows a study's text lists: the "- " lines under its checks head (:func:`_bars_lines`). Counted
    from the text itself, so what ``structuredContent`` says the text holds (``checks.rows_note``) is true of the
    text that was written: at most :data:`LIST_ROWS_MAX`, and fewer when rule 10's cap dropped lines."""
    lines = str(text or "").splitlines()
    at = next(
        (i for i, line in enumerate(lines) if line.startswith(("Your checks (", "Checks ("))), None
    )
    if at is None:
        return 0
    listed = 0
    for line in lines[at + 1 :]:
        if not line.startswith("- "):
            break
        listed += 1
    return listed


def bar_row(
    r: Mapping[str, Any],
    locked: set[str],
    *,
    no_bars: bool = False,
    more: Mapping[str, str] | None = None,
) -> str:
    """One bar as its measurement line (rule 3). ``no_bars``: the list says no bar is set (:func:`_bars_lines`), so
    each row is its number alone, never "No bar set" eight times. ``more``: :func:`_lock_more`'s plans by step id, so
    a locked row reads "included on Trader, Quant and Pro" (D-422)."""
    step = str(r.get("ref") or "").split(".", 1)[0]
    if _row_locked(r, locked):
        # RI-243 (07 §4.4, D-201): a bar over a step the version ran without, on a plan without it, has no
        # number and is out of the served count: it says so, never "not measured". D-422: and the plans that
        # include it, as served.
        names = (more or {}).get(step)
        return f"- {r.get('label')}: " + (f"included on {names}" if names else NOT_INCLUDED)
    if isinstance(r.get("value_words"), str) and r["value_words"]:
        # D-328 D9 (13 §3.2, WL-AG-12): the row's numbers in keel-api's served words (research.words), the same
        # strings the card and the app show, so a reply never shows a second rendering of a number the user sees.
        bar = r.get("bar_words") or (
            f"your bar {r.get('op')} {r.get('bar')}" if r.get("op") else NO_BAR_SET
        )
        if no_bars and bar == NO_BAR_SET:
            bar = ""
        if r.get("met") is None and r.get("value") is None:
            # MCP-FINAL #8: a bar with no number says why once, in its served reason, and names a sample only when
            # one is served: it read "not measured, interval withheld: Not measured: … only 18 are active.; sample
            # not stated; your bar ≥ 75th; not measured"
            why = _why(r.get("withheld_reason"))
            return f"- {r.get('label')}: " + _join(
                f"not measured: {why}" if why else "not measured", _sample(r), bar
            )
        interval = r.get("interval_words") or _no_interval(r.get("withheld_reason"))
        return f"- {r.get('label')}: {r['value_words']}, " + _join(
            interval, _sample(r), bar, _met(r)
        )
    # A row served without words (a snapshot frozen before WL-SV-04) reads through the one formatter, as before.
    bar = (
        f"your bar {r.get('op')} {_value(r.get('bar'), r.get('unit'))}"
        if r.get("op")
        else ("" if no_bars else NO_BAR_SET)
    )
    return f"- {r.get('label')}: {_value(r.get('value'), r.get('unit'))}, " + _join(
        _interval(r), _sample(r), bar, _met(r)
    )


def _as_drawn(env: Mapping[str, Any], item: Mapping[str, Any]) -> Mapping[str, Any]:
    """MCP-FINAL batch 4 (D9, one served string per number): a check row or headline measure with the strings its
    tile draws. keel-api serves a number's words twice, on its row and on the card's tile (``card_summary.numbers``),
    and they disagreed (the tile "0.45 chance the edge is real with one version known" · "365 days", the row "0.45
    chance the edge is real" · "Nov 17, 2025 to Nov 17, 2026"). The text says what the card draws.

    A tile is the item's own only when it is unambiguously the SAME number (SDK-FIX, MCP-FINAL p2 S1): the same
    ``ref`` and ``measure`` and the same served ``value``, and, where several tiles still qualify, the same ``label``.
    ``(ref, measure)`` alone names a measure, not a number: a Compare serves one ``("base.summary", "sharpe")`` tile
    per result, and keying on it gave every result the first tile's words (stu_01m7xm5081: "0.76" three times for
    0.76, −0.16, −0.089). An item with no value, or no single matching tile, keeps its own served words, never
    another number's."""
    card = env.get("card_summary") if isinstance(env.get("card_summary"), Mapping) else {}
    value = item.get("value")
    if item.get("ref") is None or not isinstance(value, (int, float)) or isinstance(value, bool):
        return item
    same = [
        tile
        for tile in card.get("numbers") or []
        if isinstance(tile, Mapping)
        and (tile.get("ref"), tile.get("measure")) == (item.get("ref"), item.get("measure"))
        and isinstance(tile.get("value"), (int, float))
        and not isinstance(tile.get("value"), bool)
        and math.isclose(float(tile["value"]), float(value), rel_tol=1e-12, abs_tol=0.0)
    ]
    if len(same) > 1:
        same = [tile for tile in same if tile.get("label") == item.get("label")]
    if len(same) != 1:
        return item
    drawn = {
        k: same[0][k]
        for k in ("value_words", "sample_words")
        if isinstance(same[0].get(k), str) and same[0][k]
    }
    return {**item, **drawn} if "value_words" in item or "value_words" in drawn else item


def _bars_lines(env: Mapping[str, Any], study_id: str | None) -> list[str]:
    checks = env.get("checks")
    if not checks:
        return []
    rows = list(checks.get("rows") or [])
    count, met = int(checks.get("count", len(rows))), int(checks.get("met") or 0)
    locked = _locked_steps(env)
    more = _lock_more(env)
    if count == 0 and rows and all(r.get("op") is None for r in rows):
        # AUDIT-WORDS M5, D-407 (2): a Check with no bar set (a seed's, Keel's showcase) says its numbers and the one
        # line the app says, never "Your bars (0; met: 0)" over rows that each read "No bar set; not measured"
        shared = bool((env.get("study") or {}).get("share_id"))
        lines = [f"{'Checks' if shared else 'Your checks'} ({len(rows)}; no bars set yet):"]
        lines.extend(
            bar_row(_as_drawn(env, r), locked, no_bars=True, more=more)
            for r in rows[:LIST_ROWS_MAX]
        )
        if len(rows) > LIST_ROWS_MAX:
            call = next_call("keel_research_get", {**_target(env), "output": "bars"})
            lines.append(Keep(f"and {len(rows) - LIST_ROWS_MAX} more: {call}"))
        if shared:
            lines.append(Keep(NO_BARS_WORDS["copy"]))
        else:
            call = next_call("keel_research_view_set", _target(env))
            lines.append(Keep(f"{NO_BARS_WORDS['owner']}: {call}"))
        return lines
    # AUDIT-WORDS M63: one noun for the list, "checks"; "bar" is only the threshold
    lines = [
        _checks_head(check_counts(env))
    ]  # `checks` is a mapping here, so the counts are served
    shown = rows[:LIST_ROWS_MAX]
    lines.extend(bar_row(_as_drawn(env, r), locked, more=more) for r in shown)
    # the rows the list leaves out are counted from the rows served (the count leaves out locked and bar-less rows)
    rest = max(count, len(rows)) - len(shown)
    if rest > 0:
        rest_met = met - sum(1 for r in shown if r.get("met") is True)
        call = next_call("keel_research_get", {**_target(env), "output": "bars"})
        lines.append(
            Keep(f"and {rest} more check{'s' if rest != 1 else ''}, {rest_met} met: {call}")
        )
    return lines


def _headline_lines(env: Mapping[str, Any]) -> list[str]:
    """A study with no bars writes its served headline measures (01 §3.3, at most four), each a measurement line
    (rule 3: value, unit, interval or its withheld reason, sample).

    SDK-FIX (JOURNEYS J5/J6 S2): a study with bars first says the strategy as it stands, its served
    ``headline.stands`` (return, Sharpe, max drawdown over the window), so the bars read against it; a server that
    serves no ``stands`` gives the headline measures no bar row already states. The bar lines carry the rest."""
    headline = env.get("headline") or {}
    if env.get("checks"):
        barred = {
            (r.get("ref"), r.get("measure"))
            for r in (env["checks"].get("rows") or [])
            if isinstance(r, Mapping)
        }
        measures = list(headline.get("stands") or []) or [
            m
            for m in (headline.get("measures") or [])[:4]
            if isinstance(m, Mapping) and (m.get("ref"), m.get("measure")) not in barred
        ]
    else:
        measures = list((headline.get("measures") or [])[:4])
    if not measures:
        return []
    out = ["In short:"]
    for m in (_as_drawn(env, x) for x in measures):
        if isinstance(m.get("value_words"), str) and m["value_words"]:
            # D9 (SERVE 63cc77014e): a headline measure's served words, as bar_row reads a check row's.
            interval = m.get("interval_words") or _no_interval(m.get("withheld_reason"))
            # MCP-FINAL p2 (a Map share): a measure frozen with no sample says none, never "sample not stated" (the
            # footing line above states the study's days)
            said = m.get("sample_words")
            tail = f"; {said}" if isinstance(said, str) and said else ""
            out.append(f"- {m.get('label')}: {m['value_words']}, {interval}{tail}")
            continue
        out.append(
            f"- {m.get('label')}: {_value(m.get('value'), m.get('unit'))}, "
            + _join(_interval(m), _sample(m))
        )
    return out


def _best_settings_line(env: Mapping[str, Any]) -> str | None:
    """SDK-FIX (JOURNEYS J5/J6 S2): a done Map says which settings came out best, in the card's served top rows
    (``card_summary.top5`` of kind ``best_settings``: each setting's label and value words), so its read answers
    "which settings hold up" beside its nearby numbers: "Best settings (of 25): hold 3 · lookback 28 at 1.37; hold 7
    · lookback 10 at 1.22; …", by the measure the map colours. None for any other kind, or before any setting ran."""
    card = env.get("card_summary") if isinstance(env.get("card_summary"), Mapping) else {}
    top = card.get("top5") if isinstance(card.get("top5"), Mapping) else {}
    if top.get("kind") != "best_settings":
        return None
    rows = [
        r
        for r in top.get("rows") or []
        if isinstance(r, Mapping) and r.get("label") and isinstance(r.get("value_words"), str)
    ]
    if not rows:
        return None
    total = top.get("total")
    of = f" (of {total:,})" if isinstance(total, int) and not isinstance(total, bool) else ""
    # AUDIT-WORDS M21: the measure by its served name when the card serves one ("…: Sharpe 1.38")
    named = top.get("measure_label")
    said = "; ".join(
        f"{r['label']}: {named} {r['value_words']}"
        if named
        else f"{r['label']} at {r['value_words']}"
        for r in rows
    )
    return f"Best settings{of}: {said}"


def _runs_line(env: Mapping[str, Any]) -> str | None:
    """``Runs: {counts.runs.words} · versions tried …``. The counts' words are
    keel-api's (``research.words.runs_words``, the one owner of count words:
    "9 runs, 0 reused, none failed"; a platform failure reads "couldn't run on
    Keel's side", rule 6), printed as served."""
    counts = env.get("counts") or {}
    runs = counts.get("runs") or {}
    said = runs.get("words") if isinstance(runs, Mapping) else None
    if not said:
        return None
    line = f"Runs: {said}"
    vt = counts.get("versions_tried") or {}
    if vt and vt.get("count") is not None:
        # AUDIT-WORDS M61: a count not known yet is left out, never "versions tried: unknown"
        said = f"{vt['count']:,}"
        # A version that counted no family serves ``family`` empty and ``count`` null: "versions tried: unknown",
        # never "versions tried for : unknown".
        # AGENT F1 (SERVE 63cc77014e): the family by its served name, never the ledger id ("fam:str_…").
        name = vt.get("family_name")
        family = f" for {name}" if name else ""
        line += f" · versions tried{family}: {said}"
        # EN-13 / D-382: Keel's share of the count and the family's later tries, each in keel-api's own words
        # (research.words.keel_tries_words / tried_more_since_words), printed as served; never folded into the count.
        # Q-9633 (X3): with level 1 on and C3's block served (``include=tried``), "including N tried by Keel" counted
        # the person's own backtests as Keel's; the served sentence (:func:`tried_line`) says who made each try instead
        keel_words = None if tried_sentence(env) else vt.get("keel_words")
        # L2-36 (level 1): a frozen count that differs from today's says "as counted when it ran", as served
        extra = [
            w
            for w in (vt.get("counted_words"), keel_words, vt.get("more_since_words"))
            if isinstance(w, str) and w
        ]
        if extra:
            line += f" ({', '.join(extra)})"
    return line


def view_holds(env: Mapping[str, Any], view: Mapping[str, Any]) -> str | None:
    """L2-91 (A-20): what one view holds, in the served words of the check rows read from the same step (its
    ``of``'s step id against each row's ``ref``): "Beats shuffled dates: 277 of 323". None when no check row reads that
    step (a chart of the whole step, a map's grid): its title and the step it draws say what it is."""
    of = str(view.get("of") or "").split(".", 1)[0]
    if not of:
        return None
    rows = (env.get("checks") or {}).get("rows") if isinstance(env.get("checks"), Mapping) else None
    said = []
    for row in rows or []:
        if not isinstance(row, Mapping) or str(row.get("ref") or "").split(".", 1)[0] != of:
            continue
        value = row.get("value_words")
        label = row.get("label")
        if isinstance(label, str) and label and isinstance(value, str) and value:
            said.append(f"{label}: {value}")
    return "; ".join(said[:2]) or None


def view_rows(env: Mapping[str, Any]) -> list[dict[str, Any]]:
    """L2-91 (A-20), level 1: each view by its index, its title and what it holds (:func:`view_holds`), so no view is
    read to find another (W39 read nine views, 250,000 characters, to find exits by reason)."""
    rows = []
    for view in (env.get("views") or [])[:LIST_ROWS_MAX]:
        if not isinstance(view, Mapping):
            continue
        row = {"index": view.get("index"), "title": view.get("title")}
        holds = view_holds(env, view)
        if holds:
            row["holds"] = holds
        rows.append(row)
    return rows


def _views_line(
    env: Mapping[str, Any], study_id: str | None, *, level1: bool = False
) -> str | None:
    views = env.get("views")
    if not isinstance(views, list) or not views:
        return None
    if level1:
        # L2-91 (A-20): one line a view, by what it holds
        more = (
            f" ({len(views) - LIST_ROWS_MAX} more in the app)" if len(views) > LIST_ROWS_MAX else ""
        )
        call = next_call("keel_research_get", {**_target(env), "view": 0})
        lines = [
            f"Charts ({len(views)}){more}; {call} reads the numbers behind one (its index as view):"
        ]
        for row in view_rows(env):
            holds = f": {row['holds']}" if row.get("holds") else ""
            lines.append(f"- {row['index']} {row['title']}{holds}")
        return Keep("\n".join(lines))
    titles = [str(v.get("title")) for v in views[:LIST_ROWS_MAX]]
    more = f" and {len(views) - LIST_ROWS_MAX} more" if len(views) > LIST_ROWS_MAX else ""
    call = next_call("keel_research_get", {**_target(env), "view": 0})
    # AUDIT-WORDS M23: no em dash in prose
    return Keep(
        f"Charts ({len(views)}): "
        + " · ".join(titles)
        + more
        + f". {call} reads the numbers behind any of them."
    )


#: 07 §4.4: a stale fact's offer is written as its call only while the call is short enough to read; the edit form's
#: ``source`` is the whole document (up to 131,072 bytes), so a longer offer points to the app's Update instead.
OFFER_CALL_MAX = 4_000


def _stale_line(fact: Mapping[str, Any]) -> str:
    """07 §3.1 (A3 #12): a stale fact's served words, then its offer's call ("an offer names the next call"):
    ``keel_research_plan`` with the offer's ``plan`` (the edit-form request keel-api built, its ``base`` included).
    An offer with no plan (a deleted subject), or one too long to write, says where the update is made."""
    words = str(fact.get("words", "") if isinstance(fact, Mapping) else "")
    offer = fact.get("offer") if isinstance(fact, Mapping) else None
    plan = offer.get("plan") if isinstance(offer, Mapping) else None
    if not isinstance(plan, Mapping):
        return words
    call = next_call("keel_research_plan", plan)
    if len(call) <= OFFER_CALL_MAX:
        return Keep(f"{words} Plan it: {call}")
    study_id = plan.get("study_id")
    where = next_call("keel_app_link", {"id": study_id}) if study_id else VIEW_IN_KEEL
    return Keep(f"{words} Plan it in the app: {where}")


_ROLE = {"agent": "your agent", "user": "you"}
#: AUDIT-WORDS M12: a note's kind as the app names it (``NoteKind``: keel-api schemas/research.py), never its key.
NOTE_KIND_WORDS = {
    "hypothesis": "Hypothesis",
    "note": "Note",
    "decision": "Decision",
    "set_aside": "Set aside",
    "restored": "Brought back",
    "agent_session": "Agent session",
}


def note_kind_words(kind: Any) -> str:
    """M12: a note kind in words. A kind added after this table reads as a sentence ("New kind"), never its key;
    ``test_research_view`` holds the table to keel-api's ``NoteKind``."""
    said = NOTE_KIND_WORDS.get(str(kind))
    if said:
        return said
    text = str(kind or "").replace("_", " ").strip()
    return text[:1].upper() + text[1:]


def _notes_lines(env: Mapping[str, Any]) -> list[str]:
    """07 §4.4 (A3 #12): the latest notes the read serves (at most 5, newest first, each body at most 200
    characters as served), with the whole count."""
    notes = [n for n in env.get("notes") or [] if isinstance(n, Mapping)]
    if not notes:
        return []
    total = int(env.get("notes_total") or len(notes))
    out = [f"Notes ({len(notes)} shown of {total}, newest first):"]
    for n in notes:
        who = _ROLE.get(str(n.get("author_role")), str(n.get("author_role") or ""))
        line = f"- {note_kind_words(n.get('kind'))} ({who}, {_day(n.get('date'))}): {_quote(n.get('body'))}"
        length, body = n.get("length"), str(n.get("body") or "")
        if n.get("truncated") and isinstance(length, int):
            # SERVE 3fbd0571b9: a cut body says so with its whole length, as the brief's does (a cut is never read as
            # the whole note).
            line += f" (the first {len(body.rstrip('…')):,} of {length:,} characters)"
        out.append(line)
    return out


def _linked_to_lines(study: Mapping[str, Any]) -> list[str]:
    """D-176 (A3 #12): the newer studies linked from this one, in their served words, each with its id for the next
    read; the served "And N more linked studies" when the list is not whole."""
    out = []
    for row in study.get("linked_to") or []:
        if isinstance(row, Mapping) and row.get("study_id"):
            out.append(f"{row.get('words')} ({row['study_id']} v{row.get('version')})")
    if study.get("linked_to_more"):
        out.append(str(study["linked_to_more"]))
    return out


def _draft_run_call(env: Mapping[str, Any], study_id: str) -> str:
    """D-341 (3): a never-run Draft's next call, with no new tool: plan the Draft, then run that plan. With the
    Draft's live plan served (``draft.plan_id``, REQUEST to SERVE), re-plan it by ``from_plan``; else the plan tool's
    draft form, ``study_id`` with ``version`` alone (``research_plan.draft_body`` sends the Draft's own source and
    base), so the call is short whatever the Draft's size and needs no source the caller cannot see."""
    draft = (env.get("study") or {}).get("draft") or {}
    # D-344 (5), R-L4: stated in the indicative, never as an instruction to spend.
    then = "plans its run; keel_research_run runs that plan."
    if isinstance(draft.get("plan_id"), str) and draft["plan_id"]:
        return f"{next_call('keel_research_plan', {'from_plan': draft['plan_id']})} {then}"
    return f"{next_call('keel_research_plan', {'study_id': study_id, 'version': draft.get('version')})} {then}"


#: A strategy version in the form a plan's ``subjects`` take, for a call the reader fills in.
SUBJECT_PLACEHOLDER = 'Strategy("str_…@3")'
#: AUDIT S3 #6: a signal (a pipeline output) in the same form, for a Signal or signal Compare share's "Run on yours".
SIGNAL_PLACEHOLDER = 'Output("str_…@1", output="…")'


def _share_run_subjects(env: Mapping[str, Any]) -> tuple[list[str], str]:
    """AUDIT S3 #6: the subjects "Run on yours" fills in, by the share's own subjects and kind, and what they are: a
    Signal share's subject is a signal, so its call names an ``Output(…)``, never a strategy; a Compare runs two to
    eight, so its call names two (the share's own subject kind) and says so. A derived row (a mix the share made) is
    the study's own and never a subject to fill."""
    kinds = [
        str(s.get("kind"))
        for s in env.get("subjects") or []
        if isinstance(s, Mapping) and s.get("kind") in ("strategy", "output")
    ]
    signal = (kinds[0] if kinds else None) == "output" or (
        not kinds and ((env.get("study") or {}).get("kind_label") or {}).get("key") == "signal"
    )
    one, noun, many = (
        (SIGNAL_PLACEHOLDER, "signal", "signals")
        if signal
        else (SUBJECT_PLACEHOLDER, "strategy", "strategies")
    )
    if ((env.get("study") or {}).get("kind_label") or {}).get("key") == "compare":
        return [one, one], f"your own {many} (two to eight)"
    return [one], f"your own {noun}"


def _share_next_lines(env: Mapping[str, Any]) -> list[str]:
    """07 §4.4 (A3 #4, AT-29): a share read offers both of 08 §3.8.1's actions. "Run on yours" is the plan's From
    share form (listed); "Make it yours", a copy with nothing run, is the CLI's ``keel research copy`` and the app's,
    so the generated call is ``keel_app_link`` to the snapshot, with the CLI's command beside it."""
    share_id = (env.get("study") or {}).get("share_id")
    if not share_id:
        return []
    # STG-SURFACES #6 (S3): the subjects ride in the call itself, so the CLI writes one command
    # (``keel research plan --share-id … --subjects '…'``), never a CLI command beside an MCP argument
    subjects, yours = _share_run_subjects(env)
    run = next_call("keel_research_plan", {"share_id": share_id, "subjects": subjects})
    if env.get("by_keel"):
        # Founder, 2026-11-24 ("copy would be equivalent for study or screen"): Keel's study keeps Keel's own
        # subjects, so the from-share form with the id alone is the user's own copy, in one call on every client;
        # keel-api fits it to the plan (a type the plan lacks is planned as the Check of the same strategy) and says
        # so in the plan's one line.
        own = next_call("keel_research_plan", {"share_id": share_id})
        return [
            Keep(
                f"Make it yours: {own} plans Keel's study as your own, fitted to your plan; "
                "keel_research_run runs that plan"
            ),
            Keep(f"Run on yours: {run} runs it on {yours}"),
        ]
    make = next_call("keel_app_link", {"id": share_id})
    # Q-9644 (X11): a share id can begin with "-" (url-safe base64), which the CLI's parser reads as an option; "--"
    # ends the options, so the printed command runs. An id that does not begin with "-" prints as before.
    copy_id = f"-- {share_id}" if str(share_id).startswith("-") else share_id
    return [
        Keep(f"Run on yours: {run} runs it on {yours}"),
        Keep(
            f"Make it yours, a copy with nothing run: {make} (the CLI: keel research copy {copy_id})"
        ),
    ]


def study_text(env: Mapping[str, Any], *, level1: bool = False) -> str:
    """A study read's text block (07 §3.2, §4.4). ``level1``: the caller's ``/v1/me`` says level 1 is on, so the read
    also says which steps the version ran without (:func:`ran_without_line`); the set's table and the tried sentence
    are printed whenever served, which is only when level 1 asked for them."""
    study = env.get("study") or {}
    study_id = study.get("study_id")
    headline = env.get("headline") or {}
    lines: list[str] = [_first_line(env)]
    # D-125: the served study count leads, as on a plan (words.py's agent_study_status; null on the app).
    allowance = (env.get("words") or {}).get("allowance")
    if allowance:
        lines.append(str(allowance))
    if headline.get("sentence"):
        lines.append(str(headline["sentence"]))
    lines.append(footing_words(env.get("footing")) or "")
    # Agent-surface-quality (spec 01 §4 K, lane K3): a done study's checks not met with the read behind the first,
    # and where a finding is kept, near the top (`_study_next`); None with level 1 off, so the text is today's.
    from ._study_next import study_after

    after = study_after(env, level1=level1)
    if after:
        lines.append(Keep(after))
    lines.extend(_headline_lines(env))
    lines.append(_best_settings_line(env) or "")
    # 06 §4.10, RL-10: a what-if step (a strategy blend) says so, in its served words.
    for step in env.get("steps") or []:
        if isinstance(step, Mapping) and step.get("what_if"):
            lines.append(f"{step.get('label')}: {step['what_if']}")
    lines.extend(_bars_lines(env, study_id))
    # 07 §3.2 rule 6 (D-130): a step that ended on its content gives its served reason, word for word.
    for step in env.get("steps") or []:
        outcome = step.get("outcome") if isinstance(step, Mapping) else None
        if (
            isinstance(outcome, Mapping)
            and outcome.get("kind") == "content"
            and outcome.get("reason")
        ):
            lines.append(f"{step.get('label')}: {outcome['reason']}")
    not_measured = env.get("not_measured") or []
    if not_measured:
        lines.append("Not measured: " + "; ".join(str(x) for x in not_measured) + ".")
    progress = env.get("progress")
    said = _progress_said(progress) if isinstance(progress, Mapping) else ""
    if progress and study.get("state") in ("running", "cancel_requested", "queued"):
        # 07 §3.3 (in flight): the served progress line leads, then the call that reads it as it fills in.
        # AUDIT-WORDS M2: the first line already says the tally ("Running · 9 of 26 runs"), so only the time and
        # queue words follow, never "Running · 9 of 26 runs · Running · 9 of 26 runs done"
        if _state_words(env) and _state_words(env) != STATE_WORDS.get(str(study.get("state"))):
            said = " · ".join(str(progress[k]) for k in ("time_words", "queue") if progress.get(k))
        lines[0] = f"{lines[0]} · {said}" if said else lines[0]
        if study_id:
            lines.append(
                Keep(
                    next_call("keel_research_get", {"study_id": study_id})
                    + " reads it as it fills in."
                )
            )
    elif progress:
        lines.append(_settled_said(env, lines[0], said))
    if not study.get("share_id"):
        # A share read serves the snapshot, not this reader's runs: its counts read "0 runs" for a study that ran
        # 24 (the card's footer carries the snapshot's own runs words).
        lines.append(_runs_line(env) or "")
        lines.append(tried_line(env) or "")
    lines.extend(config_set_lines(env.get("config_set")))
    if level1:
        lines.append(ran_without_line(env) or "")
        # Level 3 (spec 03 §7.8 item 5, F-C6): the numbers the card prints in its key chart's cells.
        lines.append(key_chart_line(env) or "")
    lines.append(_views_line(env, study_id, level1=level1) or "")
    # JOURNEYS J5/J6 S3: the step versions are a details line, after the numbers and charts, never between the
    # footing and the result ("Measured with Backtest v1, CostStress v1, …" led every read)
    lines.append(_method_line(env) or "")
    lines.extend(_notes_lines(env))
    lines.extend(_linked_to_lines(study))
    for fact in env.get("stale") or []:
        lines.append(_stale_line(fact))
    draft = study.get("draft")
    if draft:
        line = f"Version {draft.get('version')} is a saved Draft that has not run yet."
        # AUDIT S3 #4 (D-329, one served string per fact): the Draft's served run words ("24 runs; the rest reused")
        # and, when it cannot run as it stands, its served reason (research.words' newer_data_draft), with no
        # run call (its Run would refuse stale; the stale line carries the offer)
        if isinstance(draft.get("words"), str) and draft["words"].strip():
            line = f"{line[:-1]}: {draft['words'].strip().rstrip('.')}."
        cannot = draft.get("can_run") is False
        if cannot and isinstance(draft.get("reason"), str) and draft["reason"].strip():
            line = f"{line} {draft['reason'].strip()}"
        if (
            study_id
            and draft.get("version") is not None
            and draft.get("version") != study.get("version")
        ):
            # RI-483: this read is an older version than the Draft head; an edit is made on the Draft's own read.
            line += " Edit it on its own read: " + next_call(
                "keel_research_get", {"study_id": study_id, "version": draft.get("version")}
            )
            line = Keep(line)
        elif study_id and draft.get("version") == study.get("version") and not cannot:
            line = Keep(f"{line} {_draft_run_call(env, study_id)}")
        lines.append(line)
    lines.extend(_share_next_lines(env))
    return _cap(lines, f"View in Keel: {(env.get('links') or {}).get('app', '')}")


# ── Level 1: a set of runs, what was tried, what a version ran without (lane D5) ─


#: Lane R2 §4.1: each row's figures, as served on the ``whole`` row of the set step's ``summary``, with the unit each is
#: declared in (``research.steps.declarations``: ``sharpe`` a ratio, the rest fractions; turnover is a day's).
SET_FIGURES: tuple[tuple[str, str, str], ...] = (
    ("total_return", "return", "fraction"),
    ("sharpe", "Sharpe", "ratio"),
    ("max_drawdown", "max drawdown", "fraction"),
    # Q-9954 (routed from R11-ENGINE): the catalog's label, "Target turnover a day": the weights the strategy asks for,
    # which a buffer cannot move, said apart from the traded turnover beside it.
    ("turnover", "target turnover a day", "fraction"),
    ("turnover_traded", "traded turnover a day", "fraction"),
    ("cost", "cost", "fraction"),
)
#: Each row's role, in words: a control that the plan left out of the count says so.
ROLE_WORDS = {"subject": "subject", "baseline": "baseline", "control": "control"}
NOT_A_TRY = "not counted as a try"
NOT_RECORDED = "not recorded"


def _set_row(row: Mapping[str, Any]) -> str:
    """One config of a set: its id, its study role, its reference, then its figures in the table's order. A plan's row
    carries no figure key (nothing has run); a study's row reads each figure as served, "not recorded" where it is null
    (its run has not finished, or the row was made before the figure was kept)."""
    role = str(row.get("study_role") or "subject")
    said = ROLE_WORDS.get(role, role)
    if row.get("counts_as_try") is False:
        said = f"{said}, {NOT_A_TRY}"
    parts = [str(row.get("id") or "?"), said, str(row.get("reference") or "no reference")]
    keys = [k for k, _label, _unit in SET_FIGURES if k in row]
    if keys and all(row.get(k) is None for k in keys):
        parts.append("no figures yet")
    elif keys:
        parts.extend(
            f"{label} {_value(row[k], unit) if row[k] is not None else NOT_RECORDED}"
            for k, label, unit in SET_FIGURES
            if k in row
        )
    return "- " + " · ".join(parts)


def config_set_lines(block: Any) -> list[str]:
    """T11 (lane R2's ``config_set``): a set of runs as one table, a row a config in the order written. Nothing when
    the answer serves no block (level 1 off, an older keel-api, a study that is not a set). The head says the set's
    size against the account's bound (a set is bounded as a settings map is); the cost rule is said once, under the
    rows that carry figures; a service that still counts a control as a try says so."""
    if not isinstance(block, Mapping):
        return []
    rows = [r for r in block.get("rows") or [] if isinstance(r, Mapping)]
    size = block.get("size") if isinstance(block.get("size"), int) else len(rows)
    head = f"{block.get('name') or 'A set of runs'}: {count_words(size, 'config')}, in the order written"
    bound = block.get("bound")
    if isinstance(bound, int) and not isinstance(bound, bool):
        within = block.get("within_bound") is not False
        head += f", {'within' if within else 'over'} this account's bound of {bound:,}"
    lines: list[str] = [head]
    lines.extend(_set_row(r) for r in rows[:LIST_ROWS_MAX])
    if len(rows) > LIST_ROWS_MAX:
        lines.append(f"{len(rows) - LIST_ROWS_MAX:,} more rows {MORE_IN_THE_APP}")
    rule = block.get("cost_rule")
    if isinstance(rule, str) and rule.strip() and any("cost" in r for r in rows):
        lines.append(f"Cost: {rule.strip()}")
    if block.get("controls_counted") is True and any(
        r.get("study_role") == "control" for r in rows
    ):
        lines.append("This Keel service still counts each control as a try.")
    lines.extend(_two_paths_lines(rows))
    return lines


def _two_paths_lines(rows: list[Mapping[str, Any]]) -> list[str]:
    """RW-8 (spec 01 §14, keel-api's Q-10274): each row's served ``two_paths_words``, said once under the table, so a
    row's figures are never read as a backtest's of the same days. One sentence for every row that serves the same
    words; rows whose words differ are named ("fast: Unlike …"). Nothing where no row serves them (null where no run
    or record is found, level 1 off, an older keel-api). The words are keel-api's, copied as served."""
    said: dict[str, list[str]] = {}
    for row in rows:
        text = row.get("two_paths_words")
        if isinstance(text, str) and text.strip():
            said.setdefault(text.strip(), []).append(str(row.get("id") or "?"))
    if len(said) == 1:
        ((text, ids),) = said.items()
        return [text if len(ids) == len(rows) else f"{', '.join(ids)}: {text}"]
    return [f"{', '.join(ids)}: {text}" for text, ids in said.items()]


def tried_sentence(env: Mapping[str, Any]) -> str | None:
    """Lane C3's one sentence on what was tried, by who made each try (``tried.sentence``), when served."""
    block = env.get("tried")
    said = block.get("sentence") if isinstance(block, Mapping) else None
    return said.strip() if isinstance(said, str) and said.strip() else None


def tried_line(env: Mapping[str, Any]) -> str | None:
    """T7 / Q-9633: the served sentence on its own line ("27 configs tried: 3 by you or your agent, 24 by a Keel
    study's own grid. …"); None when not served, so a caller with level 1 off reads today's words."""
    said = tried_sentence(env)
    return f"Tried: {said}" if said else None


def key_chart_line(env: Mapping[str, Any]) -> str | None:
    """Level 3 (spec 03 §7.8 item 5, F-C6): the key chart's cell values, as the card prints them, for a chart that
    prints a value in each cell (``card_data.key.values_in_cells``, a map). The card drew 18 to 25 values the model
    never read (W39, J06): its ``read`` block (``x``, ``y``, ``cells``, each a ``|``-joined list, row by row from
    the first ``y`` value) is the card's own words for them, served by keel-api, so the line copies them and adds
    nothing. "Stop × target (mean result before fees and funding), by Stop (fraction) down and Target (fraction)
    across 2%, 4%, 6%, 10%, 15%: 1%: 0.40% 0.35% 0.36% 0.29% 0.39%; 2%: …". None for any other chart, a chart
    without the read, or a grid whose sizes do not agree."""
    card = env.get("card_data")
    key = card.get("key") if isinstance(card, Mapping) else None
    if not isinstance(key, Mapping) or not key.get("values_in_cells"):
        return None
    read = key.get("read")
    if not isinstance(read, Mapping) or not isinstance(read.get("cells"), str):
        return None
    xs = str(read.get("x") or "").split("|")
    ys_read = read.get("y")
    ys = str(ys_read[0] if isinstance(ys_read, list) and ys_read else ys_read or "").split("|")
    cells = read["cells"].split("|")
    if not xs or not ys or len(cells) != len(xs) * len(ys):
        return None

    def label(part: Any) -> str:
        return str(part.get("label") or "").strip() if isinstance(part, Mapping) else ""

    measure = label(key.get("legend"))
    title = str(key.get("title") or "Key chart").strip()
    head = f"{title} ({measure[:1].lower() + measure[1:]})" if measure else title
    width = len(xs)
    rows = "; ".join(
        f"{y}: " + " ".join(c or "—" for c in cells[i * width : (i + 1) * width])
        for i, y in enumerate(ys)
    )
    return f"{head}, by {label(key.get('y'))} down and {label(key.get('x'))} across {', '.join(xs)}: {rows}."


def ran_without_line(env: Mapping[str, Any]) -> str | None:
    """Tool spec §3.1 (``keel_research_get``): the steps this version ran without, by their served labels, because the
    reader's plan does not include them (the served run state ``locked``, :func:`_locked_steps`). None when it ran
    every step."""
    locked = _locked_steps(env)
    labels: list[str] = []
    for step in env.get("steps") or []:
        if isinstance(step, Mapping) and str(step.get("id")) in locked:
            label = str(step.get("label") or step.get("id") or "").strip()
            if label and label not in labels:
                labels.append(label)
    if not labels:
        return None
    return f"This version ran without: {', '.join(labels)} ({NOT_INCLUDED})."


# ── A plan (07 §4.1) ──────────────────────────────────────────────────────────


def _subject_name(env: Mapping[str, Any], key: str) -> str:
    for subject in env.get("subjects") or []:
        if isinstance(subject, Mapping) and subject.get("key") == key:
            return str(subject.get("name") or subject.get("label") or subject.get("ref") or key)
    return key


def _added_lead(env: Mapping[str, Any]) -> str | None:
    """07 §4.2 (A3 #12): the add form's answer leads with what is added and at which version: "Adds Momentum
    rotation v4 to Momentum rotation v3 · version 2". ``added[].ref`` is the subject id each ref was added as, named
    by the plan's own ``subjects`` (06 §12 rule 2: the name, never the typed ref). Each added subject's cost and each
    ref the study could not take are already in the served work line, so they are not said again."""
    added = [a for a in env.get("added") or [] if isinstance(a, Mapping)]
    if not added:
        return None
    names = ", ".join(_subject_name(env, str(a.get("ref"))) for a in added)
    title = (env.get("study") or {}).get("title", "")
    return f"Adds {names} to {title} · {env.get('writes', '')}"


#: L2-81 (A-18): the study block's members a still-running answer keeps: what the study is and its state.
RUNNING_STUDY_KEYS = ("study_id", "version", "revision", "title", "kind_label", "state")
#: L2-81: the answer's other members a still-running answer keeps. ``progress`` is its state, progress and estimate;
#: ``next_call`` the read and when; ``quota`` and ``quota_notice`` what a run call spent; ``card_data`` the run card's
#: own data, which rides ``_meta["keel/card"]`` and no model reads (``_channels._STUDY``'s card row).
RUNNING_KEYS = ("progress", "next_call", "links", "quota", "quota_notice", "card_data")
#: Study states a run is still in (00 §A.3's run-set states before an end).
RUNNING_STATES = frozenset({"planned", "queued", "running", "cancel_requested"})


def still_running(env: Mapping[str, Any]) -> bool:
    """Whether a study answer is a run still in flight (its state is not an end, and it serves progress)."""
    state = str((env.get("study") or {}).get("state") or "")
    return state in RUNNING_STATES and isinstance(env.get("progress"), Mapping)


def running_answer(
    env: Mapping[str, Any], *, waited_s: float | None = None
) -> tuple[dict[str, Any], str]:
    """L2-81 (A-18, T19), level 1: a study still running answers its state, its progress and its estimate, and the
    read that waits for it, in about 1 KB, ``(envelope, text)``. The whole study read (its footing, counts, steps,
    what was tried, the locked steps; 5 to 46 KB a read) was served on every poll while nothing in it had moved: J05
    read it 20 times and W39 5 (1,136,592 characters in 51 poll reads). Nothing is lost: each of those facts is
    served unchanged by the first read once the study is done, and the plan and run answers carried them before it
    ran. ``waited_s``: how long this call waited for it, said in the text when given."""
    study = env.get("study") if isinstance(env.get("study"), Mapping) else {}
    small: dict[str, Any] = {
        "study": {k: study[k] for k in RUNNING_STUDY_KEYS if k in study},
        **{k: env[k] for k in RUNNING_KEYS if k in env},
    }
    if isinstance(env.get("view"), Mapping):
        small["view"] = dict(env["view"])
    progress = env.get("progress") if isinstance(env.get("progress"), Mapping) else {}
    lines = [_first_line(small)]
    said = _progress_said(progress)
    if said:
        lines.append(said)
    left = progress.get("left_words")
    if isinstance(left, str) and left and left not in said:
        lines.append(left)
    if waited_s is not None and waited_s >= 1:
        lines.append(f"Waited {int(waited_s)} s in this call; it is still running.")
    nxt = env.get("next_call") if isinstance(env.get("next_call"), Mapping) else None
    if not (nxt and nxt.get("tool")):
        # the served read and when (keel-api's, level 1), else the SDK's own (the CLI's is `keel research watch`)
        from ._research_commands import study_next_call

        nxt = study_next_call(small)
        if nxt is not None:
            small["next_call"] = nxt
    if nxt and nxt.get("tool"):
        call = next_call(str(nxt["tool"]), nxt.get("args") or {})
        reason = str(nxt.get("reason") or "").strip()
        lines.append(f"{reason} {call}" if reason else call)
    link = (env.get("links") or {}).get("app") if isinstance(env.get("links"), Mapping) else None
    if link:
        lines.append(f"View in Keel: {link}")
    if env.get("quota_notice"):
        lines.insert(1, str(env["quota_notice"]))
    return small, "\n".join(lines)


def _progress_said(progress: Mapping[str, Any]) -> str:
    """D-359 (5) (b), D-349: the run's progress in its served strings, never recomposed. The receipt (``progress.receipt``,
    the one line the app's receipt and chip print) when served, plus the progress words when the receipt does not
    already carry them ("Stopped at 12 of 24 runs" beside "Stopped. 12 runs done; nothing is charged for the rest.");
    with no receipt, the words, then the time words or the queue words."""
    receipt = str(progress.get("receipt") or "")
    words = str(progress.get("words") or "")
    if receipt:
        return receipt if not words or words in receipt else f"{words} · {receipt}"
    rest = [str(progress[k]) for k in ("time_words", "queue") if progress.get(k)]
    return " · ".join(x for x in [words, *rest] if x)


def _settled_said(env: Mapping[str, Any], first: str, said: str) -> str:
    """MCP-FINAL S3 / SERVER-5 (POLISH): a read whose run ended short says the stop once. The first line already
    carries the tally ("Stopped at 15 of 48 settings"); below it the served reason, ``words.stopped`` ("Keel's engine
    was updated during this run, so the rest of it didn't run. Resume sets it up again on the updated engine."),
    which the text never printed, else the progress line only when the first line does not carry it already."""
    progress = env.get("progress") or {}
    reason = (env.get("words") or {}).get("stopped")
    if isinstance(reason, str) and reason.strip():
        return reason.strip()
    tally = str(progress.get("words") or "")
    # AUDIT-WORDS M3 is declined: the surface parity tree holds every served progress string to the agent byte for
    # byte ("Done · 22 of 24 runs finished", "Replaced by a newer run"), so the receipt stays below the first line
    return "" if tally and tally in first else said


def other_template_way_on(remedy: Any) -> tuple[str, dict[str, Any] | None] | None:
    """A study type the plan lacks, as served beside its wall (keel-api's ``other_template`` remedy): the one
    sentence that says what runs now and the ready plan form, ``(words, {template, subjects} | None)``; None for
    any other remedy. The form is ``keel_research_plan``'s own arguments, never composed here."""
    if not isinstance(remedy, Mapping) or remedy.get("kind") != "other_template":
        return None
    said = str(remedy.get("words") or "").strip()
    if not said:
        return None
    form = remedy.get("plan_form")
    ready = (
        {"template": form["template"], "subjects": list(form["subjects"])}
        if isinstance(form, Mapping)
        and isinstance(form.get("template"), str)
        and isinstance(form.get("subjects"), list)
        and form["subjects"]
        else None
    )
    return said, ready


def plan_ready(env: Mapping[str, Any]) -> bool:
    """Research spec 14 SC-3: whether a served plan's next call is the run. The served ``ready`` when keel-api says
    it; else ``run_allowed`` with no issue that is an error (a served plan's limits and notes are warnings)."""
    served = env.get("ready")
    if isinstance(served, bool):
        return served
    errors = any(
        isinstance(i, Mapping) and i.get("severity") == "error" for i in env.get("issues") or []
    )
    return bool(env.get("run_allowed")) and not errors


def plan_way(env: Mapping[str, Any]) -> tuple[str, str, dict[str, Any] | None] | None:
    """What runs on the account's plan when this plan does not (research spec 14 SC-4, SC-7): the served sentence
    and the call, ``(words, tool, args | None)``. From the first plan-fit finding that serves a way
    (``plan_fit.findings[].way``: ``{"words", "call": {"tool", "args"}}``); else, from an answer without
    ``plan_fit``, a study type the plan lacks as its limit's remedy serves it (:func:`other_template_way_on`,
    Q-8761). None when nothing is served: Keel offers the in-plan version and never narrows by itself."""
    fit = env.get("plan_fit")
    findings = fit.get("findings") if isinstance(fit, Mapping) else None
    for finding in findings if isinstance(findings, list) else []:
        way = finding.get("way") if isinstance(finding, Mapping) else None
        if not isinstance(way, Mapping):
            continue
        said = str(way.get("words") or "").strip()
        made = way.get("call")
        tool = made.get("tool") if isinstance(made, Mapping) else None
        args = made.get("args") if isinstance(made, Mapping) else None
        if isinstance(tool, str) and tool and isinstance(args, Mapping) and args:
            return said, tool, dict(args)
        if said:
            return said, "keel_research_plan", None
    for lim in env.get("limits") or []:
        remedy = lim.get("remedy") if isinstance(lim, Mapping) else None
        found = other_template_way_on(remedy)
        if found is not None:
            read = way_read(remedy)
            if found[1] is None and read is not None:
                return found[0], READ_TOOL, read
            return found[0], "keel_research_plan", found[1]
    return None


def grid_wall_line(env: Mapping[str, Any]) -> str | None:
    """The grid wall's agent sentences (``keel.limit_copy.grid_wall_words``) for the first of the plan's served limits
    whose unit is a grid the account's plan lacks (a settings map, nearby settings and re-pick); None otherwise
    (agent-surface-quality D5)."""
    from keel.limit_copy import grid_wall_words

    for lim in env.get("limits") or []:
        unit = lim.get("unit") if isinstance(lim, Mapping) else None
        words = grid_wall_words(unit) if isinstance(unit, str) else None
        if words is not None:
            return words
    return None


#: The tool that reads a study: a way forward whose call is Keel's published study of the subject (Q-8990 item 5;
#: keel-api's ``research_backend.READ_TOOL``).
READ_TOOL = "keel_research_get"


def way_read(remedy: Any) -> dict[str, Any] | None:
    """The read an ``other_template`` remedy serves when no study type on the plan can study the subject and Keel
    has published its own study of it (``remedy.read``, ``{"share_id": …}``): ``keel_research_get``'s own arguments,
    as served. None when the remedy serves none."""
    read = remedy.get("read") if isinstance(remedy, Mapping) else None
    return dict(read) if isinstance(read, Mapping) and read else None


def way_line(way: tuple[str, str, dict[str, Any] | None]) -> str:
    """The way forward as one line: the served sentence, then the call as a fact (D-344 (5)): "… plans it." for a
    plan call, "… reads it." for the read of a study (Keel's published study of the subject, Q-8990 item 5)."""
    said, tool, args = way
    if not args:
        return said
    made = next_call(tool, args)
    does = {"keel_research_plan": " plans it.", READ_TOOL: " reads it."}.get(tool, "")
    return f"{said} {made}{does}".strip()


def plan_next(env: Mapping[str, Any]) -> str | None:
    """A plan's next call, as a fact (D-344 (5); research spec 14 §3.6): the call that runs a ready plan, or, for a
    plan the account's plan does not run, the in-plan call a finding serves (the Check of the same strategy). ``None``
    when neither exists. One owner for the plan text's line and the plan answer's ``next`` field (Q-8430), so the
    two are the same string."""
    if plan_ready(env) and env.get("run_allowed"):
        return f"{next_call('keel_research_run', {'plan_id': env.get('plan_id')})} runs this plan."
    way = plan_way(env)
    return way_line(way) if way is not None and way[2] else None


#: Research spec 14 §3.3 "Not on this plan": the one line for the plan Keel worked out, after the finding.
PLANNED_NOT_RUN_HERE = "Planned, not run here"


def runs_without_line(env: Mapping[str, Any]) -> str | None:
    """Research spec 14 SC-5 (Q-8791): what a ready plan runs without, by the served step labels and with no plan
    named ("This account's plan runs this Check without: Re-picking the settings as you go, Nearby settings."). For an
    answer that serves no ``words.runs_without`` (the listed profile: that served sentence names the plans that
    include the steps, which a ready answer does not, SC-6). None when the plan runs every step, or cannot run."""
    if not env.get("run_allowed"):
        return None
    labels: list[str] = []
    for step in env.get("steps") or []:
        if not isinstance(step, Mapping) or step.get("runnable", True):
            continue
        label = str(step.get("label") or "").strip()
        if isinstance(step.get("locked"), Mapping) and label and label not in labels:
            labels.append(label)
    if not labels:
        return None
    short = str(((env.get("study") or {}).get("kind_label") or {}).get("short") or "").strip()
    return f"This account's plan runs this {short or 'study'} without: {', '.join(labels)}."


def _step_runs_words(s: Mapping[str, Any]) -> str:
    """One runnable plan step's runs on the Steps line. keel-api's own words for the step where it serves them
    (``steps[].words``, ``research.words.draft_runs`` or the step's refusal: "5 runs; the rest reused", "No new runs;
    everything is reused", "This study's coins weren't picked by trading volume, …"), the one owner the plan card
    draws too (Q-8999, second pass). Where none is served (a plan recorded before them), the same facts composed as
    before: the runs the step starts, at once or after another (``to_run + after``, keel-api's own per-step count
    since Q-8990; ``to_run`` alone read "1 run" for a step that runs two); a step the plan knows is refused, by its
    served refusal words (Q-8761); else "reused"."""
    served = _clause(s.get("words"))
    if served:
        return served
    runs = sum(
        n
        for n in (s.get("to_run"), s.get("after"))
        if isinstance(n, int) and not isinstance(n, bool)
    )
    if runs:
        # AUDIT-WORDS M9: "The backtest: 1 run", never "The backtest 1"
        return count_words(runs, "run")
    if s.get("to_run"):
        return str(s["to_run"])
    refused = _clause((s.get("refused") or {}).get("words"))
    return refused or "reused"


#: Q-9736 (FR2 item 18; J04 in the DSL after-set, both tiers): a signal or compare plan of Keel's library signals says,
#: as a fact, how the person's own strategy's signal is studied (round L2b item 1's route, until now only in the
#: STUDY_SUBJECT_KIND_MISMATCH refusal, which a plan of library signals never meets). Level 1 only.
OWN_SIGNAL_LINE = (
    'Your own strategy\'s signal is a subject too: Output("str_…@n", output="<its Store slot>") of a strategy answers '
    "with that slot's signal file, which keel_strategy_compose saves as a signal of its own to study."
)


def own_signal_line(env: Mapping[str, Any]) -> str | None:
    """:data:`OWN_SIGNAL_LINE` for a signal or compare plan whose subjects include one of Keel's library signals
    (``Output("keel/…")``), at level 1; None otherwise."""
    from ._toolsets import level1_on

    kind = ((env.get("study") or {}).get("kind_label") or {}).get("key")
    if kind not in ("signal", "compare") or not level1_on():
        return None
    refs = [str(s.get("ref") or "") for s in env.get("subjects") or [] if isinstance(s, Mapping)]
    return OWN_SIGNAL_LINE if any(r.startswith('Output("keel/') for r in refs) else None


def versions_tried_why(env: Mapping[str, Any]) -> str:
    """Q-10946: a plan's served ``versions_tried.why`` (keel-api's ``research.words.versions_tried_why``), or ""."""
    vt = env.get("versions_tried")
    return str(vt.get("why") or "") if isinstance(vt, Mapping) else ""


def plan_text(env: Mapping[str, Any]) -> str:
    """A plan's text block: the served words lead; nothing about runs or time is composed."""
    study = env.get("study") or {}
    kind = (study.get("kind_label") or {}).get("name", "Study")
    words = env.get("words") or {}
    lines = [
        _added_lead(env) or f"Plan · {kind} · {study.get('title', '')} · {env.get('writes', '')}",
        # L1-42 (W40, Q-10381): a map's size in settings, as served, before its runs ("A 3 × 2 map, lookback by
        # hold: 6 settings."), so the grid is said before it runs; absent from an older keel-api and level 1 off
        *([str(words["cells"])] if words.get("cells") else []),
        str(words.get("work", "")),
        # Q-10946: what the work line's "adds N versions tried" counts and does to later reads, as served
        # (``versions_tried.why``; empty when the plan adds none, from an older keel-api, and level 1 off)
        *([str(why)] if (why := versions_tried_why(env)) else []),
    ]
    # D-359 (5) (b), D-329: every served plan string is printed as served, once: the estimate's honesty note and an
    # edit's "Also changes …" (the surface parity tree's plan_ready and refine rows).
    # SERVER-2: and the served engine note ("Keel's engine changed since version 1: 15 runs"), which said why runs
    # were not reused and was never printed.
    # AUDIT-WORDS M11: and an edit's served "linked" words (changing the dates starts a new linked study)
    for key in ("engine", "estimate", "also_changes", "linked"):
        if words.get(key):
            lines.append(str(words[key]))
    # SDK-FIX (JOURNEYS J6 w14): a plan Run refuses prints its served wall once; a map over the bound read its size
    # five times (each locked step's words on the Steps line, the issue, then the wall).
    if not env.get("run_allowed") and words.get("limit"):
        # Research spec 14 SC-4, §3.3 "Not on this plan" (Q-8790): a plan the account's plan does not run leads with
        # the finding: the served wall (it names the limit and the plans that include more, D-14), the way forward
        # with its call (Q-8761), then ONE line for the plan Keel worked out. Until Q-8790 the plan's own lines came
        # first (its runs, its count, its steps) and the wall and the Check call came last: the answer read as a
        # plan, and 2 of 4 Free orgs at this wall stopped there.
        found = [Keep(str(words["limit"]))]
        way = plan_way(env)
        if way is not None:
            found.append(Keep(way_line(way)))
        planned = " · ".join(
            x for x in (kind, str(study.get("title") or ""), str(words.get("work") or "")) if x
        )
        found.append(f"{PLANNED_NOT_RUN_HERE}: {planned}")
        # Agent-surface-quality D5 (ASQ-14): at the wall of a grid the plan lacks, that grids exist and are not on
        # this plan, that asking again is refused the same way, and that one setting per backtest runs instead.
        grid = grid_wall_line(env)
        if grid is not None:
            found.append(Keep(grid))
        return _cap(found, f"View in Keel: {(env.get('links') or {}).get('app', '')}")
    if words.get("allowance"):
        lines.append(str(words["allowance"]))
    if words.get("queue"):
        lines.append(str(words["queue"]))
    lines.append(footing_words(env.get("footing")) or "")
    steps = env.get("steps") or []
    # RI-263: a step the Steps line names as not included is said there once, never again as its issue line.
    said_locked = {
        f"/steps/{s.get('id')}" for s in steps[:40] if not s.get("runnable", True) and s.get("id")
    }
    if steps:
        parts = []
        # SDK-FIX (J5): each lock clause once for every step it locks, at the first one's place, by clause
        groups: dict[str, tuple[int, list[str]]] = {}
        for s in steps[:40]:
            if not s.get("runnable", True):
                # SERVER-2: a locked step reads its served words (``steps[].locked.words``: they carry the size, "the
                # map it reads has 36 settings; the most this account's plan can run is 25"); with none served, the
                # bare reason.
                lock = s.get("locked") if isinstance(s.get("locked"), Mapping) else {}
                said = _clause(lock.get("words"))
                # D-422 (value-and-pricing spec 02 §C3.1): an agent row names the plans that include it ("…: included
                # on Trader, Quant and Pro", ``locked.more`` the names). When the plan serves its runs-without line
                # (below), that line names them once, so the Steps line keeps the plain clause.
                names = str(lock.get("more") or "")
                named = f": included on {names}" if names else ""
                if named and said.endswith(named) and words.get("runs_without"):
                    said = said[: -len(named)] + f": {NOT_INCLUDED}"
                    named = ""
                tail = named or f": {NOT_INCLUDED}"
                # AUDIT-WORDS M10: a lock on the plan's backtest bound is sized whether or not its counts are served
                sized = (
                    lock.get("used") is not None
                    or lock.get("reads") is not None
                    or lock.get("unit") == "research_backtests_max"
                )
                label = str(s.get("label") or "")
                # Q-8761: keel-api words a study type the plan lacks by the type, with no step named
                type_said = str(lock.get("unit") or "").startswith("feature:research_template_")
                if not sized and type_said and said and label and ": " not in said:
                    # Q-8761: a study type the plan lacks is worded by the type, not the step ("Settings maps aren't
                    # included in this account's plan"): the steps it locks are named once before it, as the card
                    # draws each row's label beside the words ("Every setting, Nearby settings: Settings maps …")
                    if f": {said}" not in groups:
                        parts.append("")
                        groups[f": {said}"] = (len(parts) - 1, [])
                    groups[f": {said}"][1].append(label)
                elif sized or (said and not said.endswith(tail)):
                    parts.append(said or f"{s.get('label')}{tail}")
                else:
                    # "Every setting, Nearby settings: not included in this account's plan"
                    if tail not in groups:
                        parts.append("")
                        groups[tail] = (len(parts) - 1, [])
                    # SERVER-2: the label its served words name ("Re-picking settings: not included …")
                    groups[tail][1].append(
                        said[: -len(tail)] if said.endswith(tail) else str(s.get("label"))
                    )
            else:
                parts.append(f"{s.get('label')}: {_step_runs_words(s)}")
                # Q-8999 (Q-8990's served ``steps[].note``): what the step will run, where its parameter alone
                # does not say it ("Leaves out up to 5 of the 8 coins: …"), after that step's own part
                note = _clause(s.get("note"))
                if note:
                    parts[-1] += f" ({note})"
        for tail, (at, labels) in groups.items():
            parts[at] = ", ".join(labels) + tail
        lines.append(f"Steps ({len(steps)}): " + " · ".join(parts))
    if words.get("runs_without"):
        # Value-and-pricing spec 02 §C4.8 / §D (RB D-198, D-422): what this plan runs without and the plans that
        # include it, as served, once
        lines.append(str(words["runs_without"]))
    else:
        # Research spec 14 SC-5, SC-6: where that sentence is not served (the listed profile), the same fact by the
        # step labels, with no plan named
        lines.append(runs_without_line(env) or "")
    # Level 1 (T11, T7): served only when asked, so a plan made with level 1 off prints neither
    lines.extend(config_set_lines(env.get("config_set")))
    lines.append(tried_line(env) or "")
    lines.append(own_signal_line(env) or "")
    issues = [
        i
        for i in env.get("issues") or []
        if not (i.get("code") == "STUDY_PLAN_STEP_NOT_INCLUDED" and i.get("path") in said_locked)
    ]
    lines.extend(
        _once([str(i.get("message", "")) for i in issues], [i.get("path") for i in issues])
    )
    if env.get("run_allowed"):
        # D-344 (5), R-L4 (CONFORM-MCP F7): a result never instructs a quota-spending call; it states the call as a
        # fact. The count is the served allowance line above, byte for byte (D-329, the surface parity tree: a
        # re-cased "Running it used 1 of 3 …" was a second rendering of the one served string).
        lines.append(Keep(plan_next(env) or ""))
    else:
        # A plan that cannot run and serves no wall (a served wall leads the answer, above).
        # RI-278: with no served wall, a locked step's own words are said only when the Steps line has not already
        # named it as not included (RI-263's rule: said there once); a locked step past the line's 40 keeps them.
        for item in steps:
            locked = item.get("locked")
            if locked and locked.get("words") and f"/steps/{item.get('id')}" not in said_locked:
                lines.append(str(locked["words"]))
    return _cap(lines, f"View in Keel: {(env.get('links') or {}).get('app', '')}")


# ── A project (08 §1.2, D-177) ────────────────────────────────────────────────


def project_text(env: Mapping[str, Any], *, app_url: str = "") -> str:
    """D-177's project read: its name, its question, and each item by kind, name and id (served words for an item
    that is no longer available), then the call that opens a study and "View in Keel". ``keel_research_get`` with
    ``project_id`` (D-189: a read is read-scoped). A3 #3: RI-593 cut structuredContent ``items`` to a count because
    the text names each one, and the text dropped the ids, so on MCP no item could be opened."""
    lines = [f"Project · {env.get('name') or ''} · {env.get('project_id') or ''}"]
    if env.get("question"):
        lines.append(str(env["question"]))
    items = [i for i in env.get("items") or [] if isinstance(i, Mapping)]
    total = int(env.get("items_total", len(items)))
    shown_items = items[:LIST_ROWS_MAX]
    lines.append(f"Items: {len(shown_items)} shown of {total}")
    for item in shown_items:
        shown = item.get("name") if item.get("available", True) else item.get("words")
        lines.append(f"- {item.get('ref_kind')} · {shown or item.get('ref')} · {item.get('ref')}")
    if total > len(shown_items):
        lines.append(Keep(f"and {total - len(shown_items)} more items: {VIEW_IN_KEEL} lists them"))
    study = next(
        (
            i.get("ref")
            for i in items
            if i.get("ref_kind") == "study" and i.get("available", True) and i.get("ref")
        ),
        None,
    )
    if study:
        lines.append(Keep("Open a study: " + next_call("keel_research_get", {"study_id": study})))
    return _cap(lines, f"View in Keel: {app_url}")


# ── One chart's rows (07 §3.5, §4.5) ──────────────────────────────────────────


def data_text(
    page: Mapping[str, Any], *, title: str, version: int | None, call_args: Mapping[str, Any]
) -> str:
    """Every row the page returns, the served facts, and the call that reads on. A SameFooting table's rows read in
    its served words (:func:`_served_cell`, D-252) and its difference sentences follow them (RI-354); an axis column's
    header reads its served label beside the key a ``where`` takes (:func:`_header`, RI-361)."""
    rows = list(page.get("data") or [])
    facts = page.get("facts") or {}
    total = int(facts.get("rows_total", len(rows)))
    # A share read serves no version (the snapshot's own): its chart is named alone.
    lines = [f"{title} (version {version})" if version is not None else title]
    cells = dict(facts.get("cells") or {})
    filling = page.get("filling") or {}
    if filling.get("words"):
        # D-158 (05 §6): a map filling in says how many settings are in; the rest are the not-run (hatched) rows.
        lines.append(str(filling["words"]))
        if filling.get("state") == "filling":
            cells.pop("not_run", None)
    cell_words = ""
    if cells:
        # AUDIT-WORDS M17: each count in words ("384 measured, 2 not run"), never the state key
        cell_words = (
            " (" + ", ".join(f"{n:,} {cell_state_words(k)}" for k, n in cells.items() if n) + ")"
        )
    lines.append(
        f"Rows 1–{len(rows)} of {total:,}{cell_words}"
        if rows
        # M18: "No rows yet (775 in all)", never "No rows yet of 775"
        else f"No rows yet ({total:,} in all){cell_words}"
    )
    worded = facts.get("footing_cells") or {}
    labels = {
        str(m.get("name")): str(m["label"])
        for m in facts.get("measures") or []
        if isinstance(m, Mapping) and m.get("label")
    }
    if rows and _is_checks_page(rows, facts):
        # STG-SURFACES #3 (WL-AG-12, D9): a Checks view's rows are the study read's check rows; each reads as the
        # study read's bar line (:func:`bar_row`, every number in its served words), never the row's internal
        # columns (bar_index, withheld_reason, stricter, looser), as the app's checks table draws them.
        locked = {str(r.get("ref") or "").split(".", 1)[0] for r in rows if r.get("locked")}
        lines.extend(bar_row(r, locked) for r in rows)
        rows = []
    if rows:
        lines.extend(_table_lines(rows, facts, worded))
    for name, rng in (facts.get("ranges") or {}).items():
        low, high = rng.get("low") or {}, rng.get("high") or {}
        # STG-SURFACES #3: each end in its served words (page_facts._ranges), the measure by its served label.
        # MCP-FINAL batch 3 #4: the label only ("Sharpe", never "Sharpe (sharpe)"); the table's header row above names
        # the key a `where` takes, once.
        label = labels.get(str(name)) or column_words(str(name), {}, labels)
        ends = (f"{_end_words(end)}{_end_at(end, facts)}" for end in (low, high))
        line = f"Across all {total:,} rows: {label} " + " to ".join(ends)
        if rng.get("below_zero") is not None:
            line += f"; {rng['below_zero']} below zero"
        lines.append(line)
    lines.extend(_view_fact_lines(facts))
    pagination = page.get("pagination") or {}
    if pagination.get("has_more") and pagination.get("cursor"):
        lines.append(
            "More: " + next_call("keel_research_get", {**call_args, "cursor": pagination["cursor"]})
        )
    return "\n".join(line for line in lines if line)


#: AUDIT-WORDS M14/M17: a row's or a map cell's run state in words, the one set of four every surface says
#: (``research.words.CELL_WORDS``, keel-app ``lib/research/evidence-words.ts``): measured, not run, didn't finish on
#: our side, couldn't be measured; never "computed" or "not_run".
CELL_STATE_WORDS = {
    "computed": "measured",
    "not_run": "not run",
    "cancelled": "not run",
    "running": "running",
    "failed_platform": "didn't finish on our side",
    "failed_content": "couldn't be measured",
    # Q-8990 (D-409): a step that does not apply to this subject, in the runs line's own words ("1 doesn't apply",
    # ``research.words.not_applicable_words``; keel-app ``evidence-words.ts``), never "not applicable"
    "not_applicable": "doesn't apply",
    "not_valid": "not a valid setting",
}


def cell_state_words(state: Any) -> str:
    """A cell state in words (:data:`CELL_STATE_WORDS`); a state added after the table reads as a phrase."""
    return CELL_STATE_WORDS.get(str(state)) or str(state or "").replace("_", " ")


#: AUDIT-WORDS M13: the columns a data row carries for the engine or a link, never a reader's column: ``cell`` (the
#: setting phrase the axis columns already say), ``b`` (the bootstrap's draw count), ``grain`` (the time axis's
#: step, already in its day or month words), ``bar_index``. ``status`` reads as a "State" column only when a row is
#: not done (:func:`_table_lines`); the ``*_lo`` / ``*_hi`` ends fold into their measure and ``*_withheld`` tokens
#: are left out (the interval lines below the table say why an interval is missing).
ROW_BOOKKEEPING = frozenset({"cell", "b", "grain", "bar_index", "is_selected_cell"})

#: M13: a column keel-api serves no label for, by what it holds (the bookkeeping columns every step's rows share).
#: A served axis or measure label always wins (:func:`column_words`).
COLUMN_WORDS = {
    "result": "Result",
    "status": "State",
    "days": "Days",
    "effective_days": "Effective days",
    "shared_days": "Shared days",
    "skill_days": "Days with both skills",
    "flat_days": "Flat days",
    "too_few_coins": "Days with too few coins",
    "coins": "Coins",
    "coins_min": "Fewest coins",
    "coins_max": "Most coins",
    "coins_median": "Median coins",
    "coverage": "Coverage",
    "first_day": "First day",
    "last_day": "Last day",
    "trades": "Trades",
    "price": "Price",
    "fees": "Fees",
    "slippage": "Slippage",
    "funding": "Funding",
    "wiped_out_on": "Wiped out on",
    "window": "Window",
}

#: M13 (AUDIT-NUMBERS extras): a split table's window values, as the split's own words say them.
WINDOW_WORDS = {"whole": "Whole window", "before": "Before the split", "after": "After the split"}
_SPLIT_SIDES = (("_before", "before the split"), ("_after", "after the split"))


def column_words(
    column: str,
    axes: Mapping[str, Mapping[str, Any]],
    labels: Mapping[str, str],
) -> str:
    """M13: a column's name for the reader: the served axis or measure label; a measure's side of the split by its
    measure's label ("Rank IC before the split" for ``ic_before``); else :data:`COLUMN_WORDS`; else the key as a
    phrase ("Days before" for ``days_before``), never snake case."""
    label = str((axes.get(column) or {}).get("label") or labels.get(column) or "").strip()
    if label:
        return label
    for suffix, words in _SPLIT_SIDES:
        if column.endswith(suffix):
            base = column[: -len(suffix)]
            named = str(
                (axes.get(base) or {}).get("label")
                or labels.get(base)
                or COLUMN_WORDS.get(base)
                or ""
            )
            if named:
                return f"{named} {words}"
    if column in COLUMN_WORDS:
        return COLUMN_WORDS[column]
    text = column.replace("_", " ").strip()
    return text[:1].upper() + text[1:]


def _interval_base(column: str, present: set[str]) -> str | None:
    """The measure a ``<measure>_lo`` / ``<measure>_hi`` column is an end of, when that measure is on the page."""
    for suffix in ("_lo", "_hi"):
        if column.endswith(suffix) and column[: -len(suffix)] in present:
            return column[: -len(suffix)]
    return None


def _number_words(row: Mapping[str, Any], column: str) -> str | None:
    """A number cell's served words (``row.words``; the SDK asks every page worded), else the value rounded for
    reading (:func:`_plain_text`); None for a value nothing measured."""
    said = row.get("words")
    if isinstance(said, Mapping) and isinstance(said.get(column), str) and said[column]:
        return None if said[column] == NOT_MEASURED_CELL else str(said[column])
    value = row.get(column)
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return _plain_text(value)


def _table_lines(
    rows: Sequence[Mapping[str, Any]], facts: Mapping[str, Any], worded: Mapping[str, Any]
) -> list[str]:
    """AUDIT-WORDS M13/M14 (one formatter for every data table, MCP and CLI): the reader's columns only, each named
    in words (:func:`column_words`) and each cell in its served words. A measure's interval ends fold into its cell
    ("1.36 (−0.048 to 2.62)"); ``*_withheld`` tokens, bookkeeping columns and a single-valued Result are left out;
    a row's run state is a "State" column in words only when some row is not done; a column every row leaves
    unmeasured is named once below the table, and a "Wiped out on" no row reached reads "No row was wiped out."."""
    # A row's served words and link are read with its cells, never columns of their own. STG-SURFACES #3: a
    # column no row serves a plain value in (a nested record) is internal, never drawn, as the app's table.
    cols = [
        c
        for c in rows[0].keys()
        if c not in ("words", "link")
        and any(not isinstance(r.get(c), (Mapping, list, tuple)) for r in rows)
    ]
    axes = {str(a.get("name")): a for a in facts.get("axes") or [] if isinstance(a, Mapping)}
    measures = [m for m in facts.get("measures") or [] if isinstance(m, Mapping)]
    labels = {str(m.get("name")): str(m["label"]) for m in measures if m.get("label")}
    bases = {str(m.get("name")): str(m["basis"]) for m in measures if m.get("basis")}
    present = set(cols)
    folded = {c: b for c in cols if (b := _interval_base(c, present))}
    hidden = (
        set(folded) | {c for c in cols if c.endswith("_withheld")} | (ROW_BOOKKEEPING & present)
    )
    if "status" in present and all(r.get("status") in (None, "computed") for r in rows):
        hidden.add("status")
    if (
        "result" in present
        and "result" not in axes
        and len({str(r.get("result")) for r in rows}) == 1
    ):
        # one result on the page: the chart's title names it
        hidden.add("result")
    cols = [c for c in cols if c not in hidden]
    ends = {b: (f"{b}_lo", f"{b}_hi") for b in set(folded.values())}

    def cell(r: Mapping[str, Any], c: str) -> str:
        if c == "status":
            return cell_state_words(r.get("status"))
        if c == "window" and str(r.get(c)) in WINDOW_WORDS:
            return WINDOW_WORDS[str(r.get(c))]
        if c == "wiped_out_on" and r.get(c) is None:
            return "never"
        said = _served_cell(r, c, worded)
        if c in ends and said != NOT_MEASURED_CELL:
            lo, hi = (_number_words(r, e) for e in ends[c])
            if lo is not None and hi is not None:
                said = f"{said} ({lo} to {hi})"
        return said

    out: list[str] = []
    # MCP-FINAL S3 (POLISH): a column no row on the page measured ("not measured" in every cell, a done map's
    # Turnover) is left out of the table and named once below it
    unmeasured = [
        c
        for c in cols
        if c != "wiped_out_on"
        and all(_served_cell(r, c, worded) == NOT_MEASURED_CELL for r in rows)
    ]
    never_wiped = "wiped_out_on" in cols and all(r.get("wiped_out_on") is None for r in rows)
    cols = [c for c in cols if c not in unmeasured and not (never_wiped and c == "wiped_out_on")]
    heads = [_header(c, axes, bases, labels) for c in cols]
    # AUDIT-NUMBERS S2-k: a Distribution's bin ends read as the binned measure's range ("Rank IC from",
    # "Rank IC to"), never the keys bin_lo / bin_hi; their cells are worded by keel-api in that measure's unit
    binned = str((facts.get("bins") or {}).get("label") or "").strip()
    if binned:
        bin_ends = {"bin_lo": f"{binned} from", "bin_hi": f"{binned} to"}
        heads = [bin_ends.get(c, h) for c, h in zip(cols, heads, strict=True)]
    out.append("| " + " | ".join(heads) + " |")
    out.append("|" + "---|" * len(cols))
    for r in rows:
        out.append("| " + " | ".join(cell(r, c) for c in cols) + " |")
    if unmeasured:
        out.append(
            "Not measured on these rows: "
            + ", ".join(_header(c, axes, bases, labels) for c in unmeasured)
            + "."
        )
    if never_wiped:
        out.append("No row was wiped out.")
    keyed = [f"{h} = {c}" for h, c in zip(heads, cols, strict=True) if h != c]
    if keyed:
        # MCP-FINAL S3 (POLISH): the headers read as words; the keys `where`, `sort` and `measures` take are
        # said once, under the table ("Return (ret)" in every header read as noise)
        out.append("Keys for where, sort and measures: " + ", ".join(keyed) + ".")
    return out


def _is_checks_page(rows: Sequence[Mapping[str, Any]], facts: Mapping[str, Any]) -> bool:
    """A Checks view's page (``research.page_facts.checks_read``): its one axis is ``check`` and its rows are the study
    read's check rows (each serves ``bar_index`` and its ``value_words``)."""
    axes = [a.get("name") for a in facts.get("axes") or [] if isinstance(a, Mapping)]
    return axes == ["check"] and all("bar_index" in r and "value_words" in r for r in rows)


def _end_at(end: Mapping[str, Any], facts: Mapping[str, Any]) -> str:
    """AUDIT S3 #11 (07 §3.5, §4.5): where a range end is, from its served ``at`` (``page_facts._ranges``: each
    axis's value at that row), each axis by its served label: " (Day 2025-03-28)", " (Hold 28, Lookback 12)". Empty
    for an end served with no ``at``."""
    at = end.get("at")
    if not isinstance(at, Mapping) or not at:
        return ""
    axes = {str(a.get("name")): a for a in facts.get("axes") or [] if isinstance(a, Mapping)}
    # AUDIT-NUMBERS S2-k / M16: a bin end by the binned measure, as the table's header says it ("Sharpe from −0.37")
    binned = str((facts.get("bins") or {}).get("label") or "").strip()
    named = {"bin_lo": f"{binned} from", "bin_hi": f"{binned} to"} if binned else {}
    return (
        " ("
        + ", ".join(
            f"{named.get(str(k)) or column_words(str(k), axes, {})} {_axis_value_words(axes.get(str(k)), v)}"
            for k, v in at.items()
        )
        + ")"
    )


def _axis_value_words(axis: Mapping[str, Any] | None, value: Any) -> str:
    """AUDIT-WORDS M15/M16: one axis value as the reader sees it: the axis's served value words (a variant arm, a
    month: ``facts.axes[].value_words``), a day in words, a fractional number at 3 significant figures ("Bin −0.0244",
    never "Bin -0.024359925788497216")."""
    said = (axis or {}).get("value_words")
    if isinstance(said, Mapping) and isinstance(said.get(_x_text(value)), str):
        return str(said[_x_text(value)])
    if isinstance(value, float) and not value.is_integer() and math.isfinite(value):
        return format(value, ".3g").replace("-", "\u2212")
    return _plain_text(value)


def _end_words(end: Mapping[str, Any]) -> str:
    """A range end as served: its ``words`` (``page_facts._ranges``); a share frozen before them reads its value."""
    said = end.get("words")
    return str(said) if isinstance(said, str) and said else _plain_text(end.get("value"))


def _plain_text(value: Any) -> str:
    """A cell no words are served for, as text, never Python's repr: "—" for null, a whole float as its whole number
    (an axis's 10.0 is "10"), a record as compact JSON. MCP-FINAL S3 (POLISH): a day in words ("Nov 19, 2025", as the
    marks say it), never ISO ("2025-11-19T00:00:00"); a time of day that is not midnight keeps it ("14:00 UTC")."""
    if value is None:
        return "\u2014"
    if isinstance(value, str):
        said = _day_words(value)
        if said is not None:
            return said
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, float) and math.isfinite(value):
        return _float_words(value)
    if isinstance(value, (Mapping, list, tuple)):
        return json.dumps(value, ensure_ascii=False, separators=(", ", ": "))
    return str(value)


def _float_words(value: float) -> str:
    """PRODUCT-READY-RUBRIC §1 (no unrounded floats): a number served with no words and no unit, rounded for reading
    ("0.0244", "1.17", "63,422"), with a true minus sign; a measure in its unit reads through :func:`_value`."""
    a = abs(value)
    text = f"{value:,.0f}" if a >= 1000 else format(value, ".3g")
    return text.replace("-", "\u2212")


#: The served words of a cell nothing measured (research.words ``NOT_MEASURED_WORDS``).
NOT_MEASURED_CELL = "not measured"


def _header(
    column: str,
    axes: Mapping[str, Mapping[str, Any]],
    bases: Mapping[str, str] | None = None,
    labels: Mapping[str, str] | None = None,
) -> str:
    """RI-361: a column's header as the agent reads it. An axis or measure column reads its served label
    (``facts.axes[].label``, research.words.axis_words: "Result", "Days late"; ``facts.measures[].label``), the words
    the app draws. MCP-FINAL S3 (POLISH): the label alone ("Return", never "Return (ret)"); :func:`data_text` says
    each key a ``where`` takes once, under the table. D-315 (RI-568): a money measure reads its served basis
    ("Return before fees and funding", or "gross_return (before fees and funding)" with no label), as the app's CSV
    header does. A column with no served label reads its key as served."""
    label = column_words(column, axes, labels or {})
    basis = (bases or {}).get(column)
    if basis:
        return label if basis in label else f"{label} ({basis})"
    return label


_ISO_DAY = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?)?(?:Z|[+-]00:?00)?$"
)
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _day_words(text: str) -> str | None:
    """An ISO day or a UTC midnight as "Nov 19, 2025"; a UTC time of day as "Nov 19, 2025 14:00 UTC"; None for any
    other string (an id, a name), which reads as served."""
    m = _ISO_DAY.match(text)
    if m is None:
        return None
    year, month, day, hour, minute, second = m.groups()
    if not 1 <= int(month) <= 12:
        return None
    said = f"{_MONTHS[int(month) - 1]} {int(day)}, {year}"
    if hour is not None and (int(hour), int(minute), int(second or 0)) != (0, 0, 0):
        said += f" {hour}:{minute} UTC"
    return said


def _served_cell(row: Mapping[str, Any], column: str, worded: Mapping[str, Any]) -> str:
    """D-252 (RI-354): one cell as the agent reads it. A SameFooting table's rows keep its stored field keys and raw
    values (``fee``, ``0.00045``); ``facts.footing_cells`` serves what they read as, the words the app draws ("Fee",
    "0.045%", "not recorded"), "—" for a value it does not word, never the key. Any other cell as served; a null one
    (a withheld value, ``ret`` on a trades page) reads "—", never Python's "None"."""
    axis, measure = worded.get("axis"), worded.get("measure")
    if worded and column == axis:
        return str((worded.get("labels") or {}).get(str(row.get(axis)), "—"))
    if worded and column == measure:
        by_field = (worded.get("values") or {}).get(str(row.get(axis))) or {}
        return str(by_field.get(str(row.get(measure)), "—"))
    said = row.get("words")
    if isinstance(said, Mapping) and isinstance(said.get(column), str) and said[column]:
        # D9 (SERVE 63cc77014e, ``?words=true``): the measure as every surface quotes it ("1.95", "−0.9%").
        return str(said[column])
    return _plain_text(row.get(column, ""))


def _view_fact_lines(facts: Mapping[str, Any]) -> list[str]:
    """RI-135: what the view draws beyond its rows, in the served words (keel-api ``page_facts.view_page``):
    the Distribution's marker, the marks (05 §4, V18), where the interval is withheld with its reason (05 V14;
    07 §3.2 rule 3: a value without its interval says why), and a SameFooting table's difference sentences
    (``facts.footing_words``, RI-354). Nothing is worded here but the joins."""
    from ._toolsets import served_fee_words

    # The builder-fee sentence (Q-10985) by the listed name on the listed connector (lane FIXCI3).
    out: list[str] = [served_fee_words(str(w)) for w in facts.get("footing_words") or []]
    marker = (facts.get("bins") or {}).get("marker")
    if isinstance(marker, Mapping) and marker.get("value") is not None:
        label = str(marker.get("label") or "").strip()
        said = marker.get("words")
        at = said if isinstance(said, str) and said else _plain_text(marker["value"])
        out.append(f"Marker: {label} at {at}" if label else f"Marker at {at}")
    marks = []
    for mark in facts.get("marks") or []:
        if not isinstance(mark, Mapping):
            continue
        label = str(mark.get("label") or "").strip()
        at = mark.get("at")
        line = "a line across" if mark.get("kind") == "hline" else "a line up"
        # STG-SURFACES #3: where the mark sits in its served words (page_facts.worded_marks)
        said = mark.get("at_words")
        at = said if isinstance(said, str) and said else _plain_text(at)
        marks.append(f"{label} at {at}" if label else f"{line} at {at}")
    if marks:
        out.append("Marks: " + "; ".join(marks))
    reasons = facts.get("withheld_reason") or {}
    by_reason: dict[str, list[str]] = {}
    # AUDIT-WORDS M15: where in words ("Nov 2026", "20 days ahead"), never the raw x ("2026-11-01T00:00:00", "20")
    x_axis = _x_axis(facts)
    for x in facts.get("withheld") or []:
        reason = _why(reasons.get(_x_text(x)))
        by_reason.setdefault(reason, []).append(_x_words(x_axis, x))
    for reason, xs in by_reason.items():
        where = ", ".join(xs)
        out.append(f"No interval at {where}: {reason}." if reason else f"No interval at {where}.")
    # 3C-32: the view's served notes, each a sentence the app draws under the chart ("The real skill beat 277 of
    # 323", W08), were in ``facts.notes`` only; the text an agent reads now carries each, once.
    out.extend(str(n) for n in facts.get("notes") or [] if isinstance(n, str) and n.strip())
    return out


def _x_axis(facts: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """The axis a view's ``withheld`` x values are on: its time axis, else its one ordered axis; None when that is
    not plain (the words then read the value alone)."""
    axes = [
        a for a in facts.get("axes") or [] if isinstance(a, Mapping) and a.get("name") != "result"
    ]
    timed = [a for a in axes if a.get("kind") == "time" or a.get("name") == "time"]
    if timed:
        return timed[0]
    ordered = [a for a in axes if a.get("role") == "ordered"]
    return ordered[0] if len(ordered) == 1 else (axes[0] if len(axes) == 1 else None)


def _x_words(axis: Mapping[str, Any] | None, x: Any) -> str:
    """One withheld x in words: a day or month as :func:`_axis_value_words` says it; a number with its axis
    ("days ahead 20")."""
    said = _axis_value_words(axis, x)
    if axis is None or not isinstance(x, (int, float)) or isinstance(x, bool):
        return said
    name = str(axis.get("label") or "").strip()
    return f"{name[:1].lower() + name[1:]} {said}" if name else said


def _x_text(value: Any) -> str:
    """An x as the server keys ``withheld_reason`` (research.page_facts ``_js_text``)."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return "" if value is None else str(value)


# ── The structured home (07 §3.3's channel table) ────────────────────────────


def _card_fact(fact: Any) -> Any:
    """A stale fact for the card: its offer without ``plan.source``."""
    if not isinstance(fact, Mapping) or not isinstance(fact.get("offer"), Mapping):
        return fact
    offer = dict(fact["offer"])
    if isinstance(offer.get("plan"), Mapping):
        offer["plan"] = {k: v for k, v in offer["plan"].items() if k != "source"}
    return {**fact, "offer": offer}


#: L2-31 (A-15): the structured content bound a data page's rows are fitted under (13 §3.5's, the study kind's).
DATA_PAGE_MAX_BYTES = 8_000
#: L2-31: what the rest of a structured data page holds beside its rows (the base links, the study block, the
#: election key), kept free when the handler fits the rows; measured on W18's map read at 1,000 to 1,100 bytes.
DATA_PAGE_MARGIN_BYTES = 1_200


def model_row(row: Mapping[str, Any], *, all_done: bool) -> dict[str, Any]:
    """L2-31 (A-15, T13): one data row as a model reads it: its axes, its measure values (each interval's ends kept),
    its reference and every other plain column the text's table writes (``days``, a not-done row's ``status``). Left
    out, each said elsewhere in the same row or the page: ``words`` (each value again as a string), ``link``,
    ``cell`` and the other bookkeeping columns (:data:`ROW_BOOKKEEPING`; ``cell`` is the axes again), ``*_withheld``
    tokens, ``status`` when every row on the page was measured (``facts.cells`` counts them) and nested records."""
    out: dict[str, Any] = {}
    for key, value in row.items():
        if key in ("words", "link") or key in ROW_BOOKKEEPING or key.endswith("_withheld"):
            continue
        if key == "status" and all_done:
            continue
        if isinstance(value, (Mapping, list, tuple)):
            continue
        out[key] = value
    return out


def model_facts(facts: Mapping[str, Any]) -> dict[str, Any]:
    """L2-31: a data page's facts without what its rows restate once the rows are in structured content: an axis with
    one value in each range end's ``at`` (the one result's name, on every end of every measure; each row carries it)
    and each ``around_yours`` entry's ``words`` (its own numbers again in a sentence)."""
    out = dict(facts)
    single = {
        str(a.get("name"))
        for a in facts.get("axes") or []
        if isinstance(a, Mapping) and a.get("values") == 1
    }
    ranges = facts.get("ranges")
    if single and isinstance(ranges, Mapping):
        trimmed: dict[str, Any] = {}
        for name, rng in ranges.items():
            if not isinstance(rng, Mapping):
                trimmed[name] = rng
                continue
            rng = dict(rng)
            for end in ("low", "high"):
                at = rng.get(end, {}).get("at") if isinstance(rng.get(end), Mapping) else None
                if isinstance(at, Mapping):
                    rng[end] = {**rng[end], "at": {k: v for k, v in at.items() if k not in single}}
            trimmed[name] = rng
        out["ranges"] = trimmed
    around = facts.get("around_yours")
    if isinstance(around, list):
        out["around_yours"] = [
            {k: v for k, v in a.items() if k != "words"} if isinstance(a, Mapping) else a
            for a in around
        ]
    return out


def no_card_data(page: Mapping[str, Any]) -> dict[str, Any]:
    """L2-31 (A-15), level 1, for a client that draws no card (the integrator's I-13 decides who): a data page's
    structured content with its rows kept, each as :func:`model_row` writes it, and its facts without what the rows
    restate (:func:`model_facts`). A card client is unchanged: its rows ride the card and its text writes them."""
    rows = [r for r in page.get("data") or [] if isinstance(r, Mapping)]
    all_done = all(r.get("status") in (None, "computed") for r in rows)
    out = dict(page)
    if "data" in page:
        out["data"] = [model_row(r, all_done=all_done) for r in rows]
    if isinstance(page.get("facts"), Mapping):
        out["facts"] = model_facts(page["facts"])
    return out


def rows_that_fit(page: Mapping[str, Any], *, max_bytes: int = DATA_PAGE_MAX_BYTES) -> int:
    """L2-31: how many of a data page's rows its no-card structured content holds under ``max_bytes`` (less
    :data:`DATA_PAGE_MARGIN_BYTES` for the members the adapter adds), at least one; the page's own count when every
    row fits. The handler then reads that many, so keel-api's own cursor names the rest."""
    import json

    from ._channels import CHANNEL_MAP

    # Q-9705 (J13-w2, W25-w2, W19-w2): only what structured content carries is sized. The page's ``card_data`` (the
    # chart at card size, ~19 KB on a Check's checks view) rides the card (``_channels._STUDY.card``), so counting it
    # left no room for a second row: an 8-row view read one row a page, while all 8 were 6,140 B.
    spec = CHANNEL_MAP["study"]
    off_model = {k for k in (*spec.card, *spec.drop) if "." not in k and k != "data"}
    model = no_card_data({k: v for k, v in page.items() if k != "view" and k not in off_model})
    rows = list(model.get("data") or [])
    base = {k: v for k, v in model.items() if k != "data"}

    def size(n: int) -> int:
        return len(
            json.dumps(
                {**base, "data": rows[:n]}, separators=(",", ":"), ensure_ascii=False, default=str
            ).encode()
        )

    room = max_bytes - DATA_PAGE_MARGIN_BYTES
    n = len(rows)
    while n > 1 and size(n) > room:
        n -= 1
    return n


def _level1_structured_rows() -> bool:
    """L2-32: whether this caller is served every check row in structured content (level 1 on)."""
    from ._toolsets import level1_on

    return level1_on()


def _every_check_row() -> bool:
    """Whether ``checks.rows`` may carry more than :data:`STRUCTURED_CHECK_ROWS`: level 1 on AND a surface whose
    output schema says so. Q-9717 (J05-w2): the hosted connector always lists today's study schema
    (``_output_schemas.output_schema_for`` never serves the level 1 variant on the listed profile, QD-86), whose
    ``checks.rows`` holds at most five, so an 8-row Check served whole was refused by the client's own validation
    ("data/checks/rows must NOT have more than 5 items"). There the rows stop at five and ``rows_note`` says the
    text in the same answer lists every one."""
    from ._toolsets import is_listed_profile

    return _level1_structured_rows() and not is_listed_profile()


def structured_study(env: Mapping[str, Any]) -> dict[str, Any]:
    """``structuredContent`` for a study read on MCP: bounded by construction (RL-58).

    ``headline`` and ``view.markdown`` are dropped (card_summary and the text
    carry them); ``checks.rows`` keeps at most 5 (the user's bars first, as
    served) and says how many there are (``rows_total``, ``rows_note``); steps,
    views and notes become counts.
    """
    out = {k: v for k, v in env.items() if k not in ("headline",)}
    every_row = _level1_structured_rows()
    every_check_row = _every_check_row()
    checks = env.get("checks")
    if isinstance(checks, Mapping):
        rows = list(checks.get("rows") or [])
        # L2-32 (T11), level 1: every check row stays (a Check has few; W40's read served 5 of 8 and its model, which
        # never reads the text in Claude Code, guessed the rest); the runtime fit moves the rows last
        # (``_channels._STUDY.fit_steps``, the integrator's I-1), so ``rows_note`` has nothing to say
        out["checks"] = {
            "count": checks.get("count"),
            "met": checks.get("met"),
            "rows": rows if every_check_row else rows[:STRUCTURED_CHECK_ROWS],
        }
        # Q-8999 item 4: the rows above are the first five by the 8,000-byte bound, and nothing said so (a Free
        # Check read `count: 6` over five rows while its text listed eight). How many rows there are, how many of
        # them the count leaves out and why (the text head's own numbers, :func:`check_counts`), and where the
        # rest are, counted from the text this answer carries (`view.markdown`). Additive; `rows_note` is the first
        # member the runtime fit gives up (`_channels._STUDY.fit_steps`).
        counts = check_counts(env)
        if counts and rows:
            out["checks"]["rows_total"] = counts["rows_total"]
            for key in ("not_included", "no_bar"):
                if counts[key]:
                    out["checks"][key] = counts[key]
            listed = _check_rows_listed((env.get("view") or {}).get("markdown"))
            if (
                not every_check_row
                and len(rows) > STRUCTURED_CHECK_ROWS
                and listed > STRUCTURED_CHECK_ROWS
            ):
                out["checks"]["rows_note"] = (
                    f"The text lists all {listed}."
                    if listed == len(rows)
                    else f"The text lists the first {listed}."
                )
    steps = env.get("steps")
    if isinstance(steps, list):
        by_status: dict[str, int] = {}
        for s in steps:
            by_status[str(s.get("status"))] = by_status.get(str(s.get("status")), 0) + 1
        out["steps"] = {"total": len(steps), "by_status": by_status}
    views = env.get("views")
    if isinstance(views, list):
        # L2-91 (A-20), level 1: each view by its index, title and what it holds, so none is read to find another
        out["views"] = (
            {"total": len(views), "rows": view_rows(env)} if every_row else {"total": len(views)}
        )
    subjects = env.get("subjects")
    if isinstance(subjects, list):
        # 06 §5's pinned subjects: the app's; MCP carries the count (the text
        # names them), so 50 subjects stay inside the budget.
        out["subjects"] = {"total": len(subjects)}
    items = env.get("items")
    if isinstance(items, list):
        # RI-593: a project read's items (up to 100) are counts too; the text
        # names each one (project_text), and the API keeps the list.
        out["items"] = {"total": len(items)}
    # The stored form is the editor's (06 §4.9), up to 131,072 bytes: never in
    # structuredContent. A plan keeps its own `source` (it is not reduced).
    out.pop("source", None)
    stale = env.get("stale")
    if isinstance(stale, list):
        # A stale fact's offer names the newer ref and the plan's other fields;
        # its `plan.source` is the whole document re-pinned (06 §4.8), which the
        # study read serves and the card does not carry (RL-58; FIX-7's J1.6
        # card was 8,617 bytes, 3.4 KB of it this source).
        out["stale"] = [_card_fact(f) for f in stale]
    if "notes" in env or "notes_total" in env:
        out["notes"] = {"notes_total": int(env.get("notes_total") or 0)}
        out.pop("notes_total", None)
    view = dict(env.get("view") or {})
    view.pop("markdown", None)
    if view:
        out["view"] = view
    return out
