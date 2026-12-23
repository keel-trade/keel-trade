"""What the all-books monitor says when nothing is running (agent-surface-quality spec 01 §4 K, lane K3).

``keel_live_monitor`` with no arguments is the most-called read on the hosted connector and how most return visits
open. On an account with no book it answered ``"deployments": []`` and nothing else: 97 of the 134 orgs that called
only this and the status read had no deployment, and 48% of those calls ended the session (report J §3 #1, 2026-12-21).

With level 1 on, an all-books read that found nothing running says so in a sentence (``nothing_running``) and names a
first step as the answer's ``next_call``: the account's newest strategy (``keel_strategy_get``; its reason names the
paper start that would run it), or, on an account with no strategy yet, Keel's library (``keel_library_list``). The
next call is always a read: a model that follows it starts nothing. The strategy comes from ONE list read
(``GET /v1/strategies``, ``limit=1``: the route's default order is newest first, strategies only), made only on this
empty path.

"Nothing is running" is said only when every read that was made answered with no book. A paper read that failed is
"could not tell", never "none" (``live_monitor._paper_portfolio`` then serves ``paper_unavailable``): nothing is
added. Off (level 1 off), nothing is added and nothing is read: today's answer.
"""

# grounded-in: keel/skills/deploy-and-monitor ("Paper is one call"); strategy_search.empty_search_next (Q-10943: an
# empty account's next call is the library); specs/01-spec.md §4 K ("a first step: the library, or the newest
# strategy").

from __future__ import annotations

from typing import Any


#: Both classes were read and neither has a book.
NOTHING_RUNNING = "Nothing is running on this account: no paper run and no real-money strategy."
#: This surface reads real-money strategies only (the hosted list without paper), so only they are spoken for.
NOTHING_RUNNING_REAL = "No real-money strategy is running on this account."

NEWEST_STRATEGY_WORDS = (
    "The account's newest strategy is {name}. This shows it with its recent backtests; {paper} with the same "
    "strategy_id starts a simulated paper run of it."
)
NEWEST_STRATEGY_NO_PAPER_WORDS = (
    "The account's newest strategy is {name}. This shows it with its recent backtests."
)
NO_STRATEGY_WORDS = "The account has no strategy yet. This lists Keel's tested strategies; {fork} copies one into the account."
NO_STRATEGY_PAPER_WORDS = " A copy runs on paper with {paper}."


def _empty(summary: Any) -> bool:
    """A portfolio summary that answered with no book: a ``deployments`` list that is empty, or the performance
    contract's ``empty_scope`` answer. Any other shape is not known to be empty."""
    from keel.account_performance import is_performance

    if not isinstance(summary, dict):
        return False
    if is_performance(summary):
        return "empty_scope" in (summary.get("reason_codes") or [])
    deployments = summary.get("deployments")
    return isinstance(deployments, list) and not deployments


def nothing_running_words(
    data: Any, paper_section: dict[str, Any], *, paper_read: bool
) -> str | None:
    """The sentence for an all-books read that found no book, or ``None`` when a book runs or a read could not tell.

    ``data`` is the real summary as keel-api sent it; ``paper_section`` what ``_paper_portfolio`` returned
    (``{}``: the paper read answered with no rows; ``paper``: rows or a performance block; ``paper_unavailable``:
    the read failed); ``paper_read`` says whether this surface reads paper at all."""
    if not _empty(data):
        return None
    if not paper_read:
        return NOTHING_RUNNING_REAL
    if "paper_unavailable" in paper_section:
        return None
    if "paper" in paper_section and not _empty(paper_section["paper"]):
        return None
    return NOTHING_RUNNING


def first_step_call(client: Any) -> dict[str, Any] | None:
    """The first step on an account with nothing running, as a next call (``_handoff.answer_next_call``: level 1 on
    and a tool this surface lists): the newest strategy's read, or the library when the account has none. ``None``
    when the list read fails or answers in a shape that is not a list (could not tell: no step is guessed)."""
    from keel.errors import KeelError, tool_on_surface

    from ._handoff import answer_next_call
    from ._pagination import extract_paginated
    from ._paper_guard import AGENT_TELEMETRY_HEADERS
    from ._surface_hints import tool_ref

    try:
        listed = client.get("/v1/strategies", headers=AGENT_TELEMETRY_HEADERS, limit=1)
    except KeelError:
        return None
    if not isinstance(listed, (dict, list)):
        return None
    rows, _more = extract_paginated(listed)
    paper = tool_on_surface("keel_paper_deploy")
    newest = next(
        (
            r
            for r in rows or []
            if isinstance(r, dict) and isinstance(r.get("strategy_id") or r.get("id"), str)
        ),
        None,
    )
    if newest is not None:
        strategy_id = newest.get("strategy_id") or newest.get("id")
        name = newest.get("name")
        named = str(name) if isinstance(name, str) and name.strip() else strategy_id
        if paper:
            reason = NEWEST_STRATEGY_WORDS.format(
                name=named, paper=tool_ref("keel_paper_deploy").strip("`")
            )
        else:
            reason = NEWEST_STRATEGY_NO_PAPER_WORDS.format(name=named)
        return answer_next_call("keel_strategy_get", {"strategy_id": strategy_id}, reason)
    reason = NO_STRATEGY_WORDS.format(fork=tool_ref("keel_library_fork").strip("`"))
    if paper:
        reason += NO_STRATEGY_PAPER_WORDS.format(paper=tool_ref("keel_paper_deploy").strip("`"))
    return answer_next_call("keel_library_list", {}, reason)


def nothing_running_blocks(
    client: Any, data: Any, paper_section: dict[str, Any], *, paper_read: bool
) -> dict[str, Any]:
    """``{"nothing_running": …, "next_call": …}`` for an all-books read that found no book; ``{}`` otherwise, and
    while level 1 is off (nothing is read)."""
    from ._toolsets import level1_on

    if not level1_on():
        return {}
    words = nothing_running_words(data, paper_section, paper_read=paper_read)
    if words is None:
        return {}
    blocks: dict[str, Any] = {"nothing_running": words}
    step = first_step_call(client)
    if step is not None:
        blocks["next_call"] = step
    return blocks
