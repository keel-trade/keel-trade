"""Keel's plans link, in Claude only (founder ruling QD-102, 2026-12-15; mcp-conversion D-16, doc 08 §5 steps 1-2).

The ONE owner of the Claude-only plan copy: which session is Claude (:func:`serving_claude`, the one guard), the
tracked link (:func:`plans_url`), every sentence that carries it, the copy check those sentences pass
(:func:`assert_link_copy`), and which hand-over a returned result carries (:func:`handed_over`). Every other
client, and any client this module does not recognise, reads Keel's neutral copy byte for byte (D-12, D-14, D-15):
the builders below return ``None`` there and nothing is added.

* **Step 1, at a plan limit and at the near notice** (:func:`with_instruction`, called once at the MCP boundary,
  ``_mcp_adapter.result_for_mode``): the result gains ONE text block, after the result's own text, stating for the
  person in plain words where the count and the reset are, that the work can continue after the reset, and Keel's
  plans page (a fact, never an instruction to the agent: QD-103). The same line is the envelope's last talking
  point (:func:`with_talking_point`, Q-10610), because Claude Code's model reads only ``structuredContent``; no
  card draws talking points, so no card shows it. Q-10666: the line is the LAST thing the answer says in both
  channels: ``talking_points`` becomes the envelope's last key, and a text that does not already end with the line
  gains it as its last block.
* **Step 2, the plan reads** (:func:`plan_read_line`): ``keel_plan_usage``'s talking points and
  ``keel_account_status``'s status view carry one line naming the plans page, so it is in the text block and in
  the structured result alike.

What the copy may say is the policy re-check of 2026-12-15 (mcp-conversion doc 10): facts and a link on Keel's own
origin to its informational plans page (never checkout, never a price, never a pitch word), plain human-readable
English inside the result, nothing fetched at run time, nothing in any tool description, and never an instruction
about other tools or web search.

The session's client is the OAuth token's ``client_name`` claim, which the hosted server binds per message
(services/mcp-server ``dispatch.on_message``) the way it binds level 1 and the research listing. claude.ai's
connector registers as ``Claude``; ``Claude Code`` (a different client name), ChatGPT, every other client and a
session with no claim are not Claude. The local server binds nothing, so it is neutral too. The claim is
caller-supplied (Q-9616), so it selects copy only: a caller that names itself Claude reads a plans link, which
grants nothing.
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Iterator
from contextvars import ContextVar
from typing import Any


#: The token ``client_name`` of claude.ai's connector (web, desktop and mobile), the published agent registry's
#: name (``shared/agent-surface.json``, mcp-server ``metrics._KNOWN_CLIENTS``). Matched exactly.
CLAUDE_CLIENT_NAME = "Claude"

#: Keel's informational plans page, on Keel's own origin: the plans and what each includes. Its buttons lead to
#: sign-up, never straight to checkout (mcp-conversion D-9 names it the public informational page).
PLANS_PAGE = "https://usekeel.io/pricing"

#: Where a link was handed over: the ``utm_content`` of the link and the ``plans_link`` the hosted outcome slot
#: records (``keel.hosting.record_outcome``; keel-api's ingest pins the same four, ``routers/audit.py``).
TRIGGERS: tuple[str, ...] = ("wall", "near", "plan_usage", "account_status")

#: The tool each plan read is (step 2).
READ_TRIGGERS: dict[str, str] = {
    "keel_plan_usage": "plan_usage",
    "keel_account_status": "account_status",
}

_UTM = "utm_source=claude&utm_medium=connector&utm_campaign=plans_link&utm_content="

#: Any plans link this module writes, with its trigger: what :func:`handed_over` reads in a returned result.
PLANS_URL_RE = re.compile(re.escape(f"{PLANS_PAGE}?{_UTM}") + r"(" + "|".join(TRIGGERS) + r")\b")

_SESSION_CLIENT: ContextVar[str | None] = ContextVar("keel_session_client", default=None)


@contextlib.contextmanager
def client_context(client_name: str | None) -> Iterator[None]:
    """Bind the session's client (the token's ``client_name``) for everything the block runs."""
    token = _SESSION_CLIENT.set(client_name if isinstance(client_name, str) else None)
    try:
        yield
    finally:
        _SESSION_CLIENT.reset(token)


def serving_claude() -> bool:
    """THE guard: the session's client is claude.ai's connector. Unbound, unknown or any other name: ``False``."""
    return _SESSION_CLIENT.get() == CLAUDE_CLIENT_NAME


def plans_url(trigger: str) -> str:
    """``https://usekeel.io/pricing?utm_source=claude&…&utm_content=wall``: the tracked link for ``trigger``."""
    if trigger not in TRIGGERS:
        raise ValueError(f"unknown plans-link trigger {trigger!r}; expected one of {TRIGGERS}")
    return f"{PLANS_PAGE}?{_UTM}{trigger}"


# ── The copy check ─────────────────────────────────────────────────────────

#: Words that would steer Claude's use of other tools (Anthropic Software Directory Policy §2(D)/(E); the policy
#: re-check's wording rule 5): never in this copy.
_TOOL_STEERING_RE = re.compile(
    r"\bweb\s+search\b|\bsearch\s+the\s+web\b|\bother\s+tools?\b|\bany\s+tool\b|\binstead\s+of\b"
    r"|\bstop\s+using\b|\bdon[’']?t\s+use\b|\bdo\s+not\s+use\b|\bfall\s+back\b",
    re.IGNORECASE,
)
_ANY_URL_RE = re.compile(r"https?://\S+")


def assert_link_copy(text: str) -> str:
    """Raise ``ValueError`` unless ``text`` is legal Claude plans-link copy; returns it unchanged.

    Exactly one link, and it is :func:`plans_url` of a known trigger, whole. Without the link, the
    words pass the plan-copy scan every limit text passes (``keel.errors.assert_plan_copy``: no price, cadence,
    checkout or pitch word) and name no other tool and no web search."""
    from keel.errors import assert_plan_copy

    if not isinstance(text, str) or not text.strip():
        raise ValueError("plans-link copy must be a non-empty string")
    urls = _ANY_URL_RE.findall(text)
    links = PLANS_URL_RE.findall(text)
    if len(urls) != 1 or len(links) != 1 or urls[0] != plans_url(links[0]):
        raise ValueError(
            f"plans-link copy carries exactly one plans link and no other URL: {text!r}"
        )
    words = _ANY_URL_RE.sub("", text)
    hit = _TOOL_STEERING_RE.search(words)
    if hit:
        raise ValueError(f"plans-link copy steers other tools ({hit.group(0)!r}): {text!r}")
    try:
        assert_plan_copy(words)
    except ValueError as e:
        raise ValueError(f"plans-link copy: {e}") from None
    return text


# ── The sentences ──────────────────────────────────────────────────────────

#: Each sentence ends with its link, so nothing (a comma, a full stop) is read as part of the URL.
#: Each is a fact addressed to the person (QD-103: shipped text describes, it never directs the agent).
_WALL_RESETS = (
    "Plan limit reached: the count and the reset date are above. This can continue after the reset. "
    "Keel's plans: {url}"
)
_WALL_HELD = "Plan limit reached: the limit is above. Keel's plans: {url}"
_NEAR = (
    "Near the plan limit: the count and the reset date are on the quota line. Work past the limit can continue "
    "after the reset. Keel's plans: {url}"
)
_READ = "Keel's plans page: {url}"
#: The account overview (``keel_find`` question ``overview``) with a meter at or near its limit (Q-10660): the overview
#: is where a level 1 agent reads a full cap, so it carries the same fact the refusal would have.
_OVERVIEW_AT_RESETS = (
    "Plan limit reached: the count and the reset date are in this overview's meters. This can continue after the "
    "reset. Keel's plans: {url}"
)
_OVERVIEW_AT_HELD = (
    "Plan limit reached: the count is in this overview's meters. Keel's plans: {url}"
)
_OVERVIEW_NEAR = (
    "Near the plan limit: the count and the reset date are in this overview's meters. Work past the limit can "
    "continue after the reset. Keel's plans: {url}"
)

#: The near tiers that carry the line: the ones whose notice names the plans that include more (75% and 90%;
#: ``keel.errors.MORE_CLAUSE_TIERS`` less ``exhausted``, which is the wall's).
NEAR_TIERS: frozenset[str] = frozenset({"warn", "critical"})


def _wall_line(envelope: dict) -> str | None:
    """A plan-limit refusal's instruction, or ``None`` when no plan includes more (the top plan, or a server that
    named none: never guessed, as for the more clause)."""
    from keel.errors import _plan_info

    return _wall_line_for(_plan_info(envelope) or {})


def _wall_line_for(info: dict) -> str | None:
    """The wall sentence for one wall's served facts (``more_plans`` / ``higher_plans``, a reset), or ``None`` when
    they name no plan that includes more."""
    from keel.errors import more_plan_names, quota_reset_instant

    if not more_plan_names(info):
        return None
    template = _WALL_RESETS if quota_reset_instant(info) is not None else _WALL_HELD
    return assert_link_copy(template.format(url=plans_url("wall")))


def planned_wall_facts(envelope: dict) -> dict | None:
    """A study plan the account's plan does not run, as a wall's facts; ``None`` for any other answer.

    R8W item 5 (QD-102 and the coordinator's default under QD-110): ``keel_research_plan`` (and
    ``keel_research_run``'s plan form) answers a plan it may not run as a SUCCESS, ``run_allowed: false``, with the
    served wall in ``words.limit``: the studies count, a study type the plan lacks, a map over the plan's size. It is
    no refusal, so step 1's wall arm never read it (round 7 W2's open item). keel-api serves the plans that include
    more as data on that answer: ``plan_fit.findings[].more_plans``, by served name, exactly the plans each finding's
    wall names (``research_backend.fit_finding``; a map over the catalogue's largest names none). The studies count's
    reset rides its ``limits[]`` entry (``resets_at``), so the sentence says the count resets only when it does."""
    if envelope.get("run_allowed") is not False or not envelope.get("plan_id"):
        return None
    fit = envelope.get("plan_fit")
    findings = fit.get("findings") if isinstance(fit, dict) else None
    names: list[str] = []
    for finding in findings if isinstance(findings, list) else []:
        served = finding.get("more_plans") if isinstance(finding, dict) else None
        for name in served if isinstance(served, list) else []:
            if isinstance(name, str) and name.strip() and name not in names:
                names.append(name)
    facts: dict[str, Any] = {"more_plans": names}
    for limit in envelope.get("limits") or []:
        if (
            isinstance(limit, dict)
            and limit.get("moment") == "studies_out"
            and limit.get("resets_at")
        ):
            facts["resets_at"] = limit["resets_at"]
            break
    return facts


def _near_line(envelope: dict) -> str | None:
    """A successful call's near-limit instruction: only when the result says a near notice (``quota_notice``) and
    one of its blocks is at :data:`NEAR_TIERS`, with a reset and a plan that includes more."""
    from keel.errors import block_tier, more_plan_names, quota_reset_instant

    notice = envelope.get("quota_notice")
    blocks = envelope.get("quota")
    if not isinstance(notice, str) or not notice.strip() or not isinstance(blocks, list):
        return None
    for block in blocks:
        if (
            isinstance(block, dict)
            and block_tier(block) in NEAR_TIERS
            and quota_reset_instant(block) is not None
            and more_plan_names(block)
        ):
            return assert_link_copy(_NEAR.format(url=plans_url("near")))
    return None


def _overview_line(envelope: dict) -> str | None:
    """The account overview's line (Q-10660), or ``None``: only an overview (``keel.overview/1``) one of whose
    ``meters`` names the plans that include more (keel-api's overview serves ``more_plans`` on a meter only at or
    near its limit, ``platform_auth.quota.more_clause_due``). A meter with none left is the limit reached; one at a
    near tier with a reset is the near line, as a near notice's."""
    from keel.errors import block_tier, more_plan_names, quota_reset_instant

    if envelope.get("schema") != "keel.overview/1" or not isinstance(envelope.get("meters"), list):
        return None
    near = None
    for meter in envelope["meters"]:
        if not isinstance(meter, dict) or not more_plan_names(meter):
            continue
        tier = block_tier({**meter, "remaining": meter.get("left")})
        resets = quota_reset_instant(meter) is not None
        if tier == "exhausted":
            template = _OVERVIEW_AT_RESETS if resets else _OVERVIEW_AT_HELD
            return assert_link_copy(template.format(url=plans_url("wall")))
        if tier in NEAR_TIERS and resets and near is None:
            near = assert_link_copy(_OVERVIEW_NEAR.format(url=plans_url("near")))
    return near


def instruction_for(envelope: Any) -> str | None:
    """Step 1's line for a returned envelope, or ``None``: off Claude, on a result that is neither a plan-limit
    refusal, a study plan the account's plan does not run (:func:`planned_wall_facts`), an account overview with a
    meter at or near its limit (:func:`_overview_line`) nor a near notice, and where no plan includes more."""
    if not serving_claude() or not isinstance(envelope, dict):
        return None
    from keel.tools.outcomes._channels import is_error_envelope, is_plan_limit_envelope

    if is_plan_limit_envelope(envelope):
        return _wall_line(envelope)
    if is_error_envelope(envelope):
        return None
    planned = planned_wall_facts(envelope)
    if planned is not None:
        return _wall_line_for(planned)
    overview = _overview_line(envelope)
    if overview is not None:
        return overview
    return _near_line(envelope)


def plan_read_line(tool_name: str) -> str | None:
    """Step 2's line for a plan read (``keel_plan_usage``, ``keel_account_status``), or ``None`` off Claude."""
    if not serving_claude():
        return None
    return assert_link_copy(_READ.format(url=plans_url(READ_TRIGGERS[tool_name])))


# ── The boundary ───────────────────────────────────────────────────────────


def with_talking_point(envelope_json: str) -> str:
    """``envelope_json`` with step 1's line as its last talking point, on Claude only; otherwise the same string.

    Q-10610. Each host's model reads ONE channel: claude.ai the text blocks, Claude Code (and Codex, ChatGPT) the
    ``structuredContent`` whenever a result has one (Q-9887, claude-code#55677). A line in a text block alone never
    reached a model that reads the structured result, so the level 4 rig's Claude (Claude Code bound as ``Claude``)
    met every wall with no plans link (0 of 1,510 recorded answers carried one). Called by the MCP boundary BEFORE
    the result is split into its channels, so the line rides the structured result too; no card draws
    ``talking_points``, so a card still shows none of it (QD-104). A ``talking_points`` that is not a list is left
    alone, never reshaped."""
    import json

    if not serving_claude():
        return envelope_json
    try:
        envelope = json.loads(envelope_json)
    except (TypeError, ValueError):
        return envelope_json
    line = instruction_for(envelope)
    points = envelope.get("talking_points") if isinstance(envelope, dict) else None
    if line is None or not isinstance(points, (list, type(None))) or line in (points or ()):
        return envelope_json
    # Q-10666: the key moves to the end, so the line is the last thing the envelope says (a host that shows the
    # envelope's JSON as the text reads it last, not between other keys).
    envelope.pop("talking_points", None)
    envelope["talking_points"] = [*(points or ()), line]
    return json.dumps(envelope, default=str)


def at_boundary(result: Any, envelope_json: str) -> Any:
    """The MCP boundary's one call (``_mcp_adapter.result_for_mode``): :func:`with_instruction`, then the hand-over
    recorded on the hosted outcome slot (``plans_link=<trigger>``, keel-api's ingest turns it into one
    ``upgrade_link_emitted``) when the result that leaves carries a plans link, step 1's or step 2's. Off Claude
    nothing carries one, so nothing is recorded and ``result`` is returned as it came."""
    out = with_instruction(result, envelope_json)
    trigger = handed_over(out)
    if trigger is not None:
        from keel.hosting import record_outcome

        record_outcome(plans_link=trigger)
    return out


def with_instruction(result: Any, envelope_json: str) -> Any:
    """``result`` with step 1's line as one more text block, on Claude only; any other result is returned as it
    came (the same object). A legacy tool's bare string becomes the result FastMCP would have made of it (one text
    block, ``{"result": <the string>}``) plus the line."""
    import json

    line = None
    if serving_claude():
        try:
            line = instruction_for(json.loads(envelope_json))
        except (TypeError, ValueError):
            line = None
    # Q-10666: the line is the LAST thing the text says. A text whose last block already ends with it (the envelope's
    # JSON, whose last key :func:`with_talking_point` made the talking points) gains no second copy; any other text,
    # one that carries the link earlier or not at all, gains the line as its last block.
    if line is None or _ends_with(result, line):
        return result
    from fastmcp.tools import ToolResult
    from mcp.types import TextContent

    block = TextContent(type="text", text=line)
    if isinstance(result, ToolResult):
        return result.model_copy(update={"content": [*result.content, block]})
    text = str(result)
    return ToolResult(
        content=[TextContent(type="text", text=text), block],
        structured_content={"result": text},
        meta={"fastmcp": {"wrap_result": True}},
    )


def _ends_with(result: Any, line: str) -> bool:
    """Whether the text ``result`` leaves ends with ``line``: its last text block (or a legacy bare string), read
    past the JSON closers an envelope's text ends with (``"]}``)."""
    if isinstance(result, str):
        text = result
    else:
        blocks = [getattr(block, "text", None) for block in getattr(result, "content", None) or ()]
        texts = [t for t in blocks if isinstance(t, str)]
        text = texts[-1] if texts else ""
    return text.rstrip().rstrip('"]} \n').endswith(line)


def handed_over(result: Any) -> str | None:
    """The trigger of the plans link ``result`` hands over (its text blocks, or a legacy bare string), or ``None``.
    Read off what LEAVES, so a link computed and then dropped is never counted."""
    texts = (
        [result]
        if isinstance(result, str)
        else [getattr(block, "text", "") for block in getattr(result, "content", None) or ()]
    )
    for text in texts:
        found = PLANS_URL_RE.search(text or "")
        if found:
            return found.group(1)
    return None


__all__ = [
    "CLAUDE_CLIENT_NAME",
    "NEAR_TIERS",
    "PLANS_PAGE",
    "PLANS_URL_RE",
    "READ_TRIGGERS",
    "TRIGGERS",
    "assert_link_copy",
    "at_boundary",
    "client_context",
    "handed_over",
    "instruction_for",
    "plan_read_line",
    "planned_wall_facts",
    "plans_url",
    "serving_claude",
    "with_instruction",
    "with_talking_point",
]
