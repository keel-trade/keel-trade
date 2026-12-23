"""Keel's plans link and plan names, everywhere except ChatGPT (founder ruling ASQ-9, 2026-12-21, which widened QD-102's
Claude-only link of 2026-12-15; mcp-conversion D-16, doc 08 §5 steps 1-2; agent-surface-quality spec 01 §4 R item 5).

The ONE owner of the per-host plan copy: which session may read plans (:func:`plans_shown`, the one guard, false on
an OpenAI host), the tracked link (:func:`plans_url`), every sentence that carries it, the copy check those sentences
pass (:func:`assert_link_copy`), and which hand-over a returned result carries (:func:`handed_over`). On ChatGPT
(and Codex, the same directory rule) the builders below return ``None`` and nothing is added, and the plan names of
other plans leave the limit answers too (``keel.errors.more_plan_names`` reads this guard; O-2's default).

Which host gets what, and the platform rule each rests on:

* **Claude (claude.ai), Claude Code, any other named client, the local server and the CLI** (nothing bound): the
  plans link at a plan limit, near one and in the plan reads, and the plans that include more by name. Anthropic's
  directory policy says nothing against a link to the developer's own plan page (mcp-conversion doc 10), and a
  local or CLI caller is no directory's.
* **ChatGPT and Codex** (OpenAI's plugin directory, O1 §5.1: "must not display subscription plans, initiate new
  subscriptions, or promote upgrades"): neither the link nor another plan's name. The limit answer still says what
  the limit is, that it is the account's plan's, when it resets and that a retry will not help (O1 §5.1 allows
  "Explain that a certain feature is not available with the user's current plan"). The 2026-09-28 rejection (plan
  names in walls, a link that reached checkout) is where this was earned.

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
origin (never a price, never a pitch word), plain human-readable English inside the result, nothing fetched at run
time, nothing in any tool description, and never an instruction about other tools or web search. The link is the
person's plan page in the Keel app (QD-120, 2026-12-19), which supersedes doc 10's rule 6 (the public /pricing page,
chosen to stay defensible for ChatGPT): Anthropic's directory policy says nothing against it, verified connectors
link their own plan pages, and ChatGPT reads no link at all (D-12, :func:`plans_shown`).

The session's client is the OAuth token's ``client_name`` claim, which the hosted server binds per message
(services/mcp-server ``dispatch.on_message``) the way it binds level 1 and the research listing. claude.ai's
connector registers as ``Claude``, ChatGPT's as ``ChatGPT``. The local server and the CLI bind nothing, so they read
the link (ASQ-9: CLI and local MCP are named). The claim is caller-supplied (Q-9616), so it selects copy only: a
caller that names itself ChatGPT reads less, and one that names itself anything else reads a plans link, which grants
nothing.

The same per-session client is the seam for a ChatGPT-only tool description line, should ChatGPT's scanner ever need
one (agent-surface-quality spec 01 §4 R item 6): ``serving_openai_host`` is the predicate, and the hosted server's
per-caller listing (``services/mcp-server`` ``dispatch.on_list_tools``) runs inside the bound client, as the level 1
definitions do. No description carries such a line today (one text for every host, ASQ-18).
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

#: The token ``client_name`` of OpenAI's hosts (mcp-server ``metrics._KNOWN_CLIENTS``): ChatGPT, and Codex, which
#: OpenAI's plugin directory governs by the same rule (O1 §5.1, "the ChatGPT and Codex directory"). The founder's
#: ruling names ChatGPT (ASQ-9); Codex rides it because the rule it rests on is the directory's, not the app's. A
#: caller-supplied claim (Q-9616): a caller that names itself ChatGPT reads less, which grants nothing. Matched whole,
#: whatever its case and the whitespace around it (:func:`serving_openai_host`): a closed set of names, never a
#: substring, so ``chatgpt`` and `` ChatGPT `` are ChatGPT and ``ChatGPT Atlas`` is not.
OPENAI_CLIENT_NAMES: frozenset[str] = frozenset({"ChatGPT", "Codex"})
_OPENAI_CLIENT_KEYS: frozenset[str] = frozenset(name.casefold() for name in OPENAI_CLIENT_NAMES)

#: Every plan display name the catalogue can serve (``libs/platform_auth/plans.yaml``; the SDK's tests pin this to
#: it, ``tests/test_asq_plans_hosts.py``). Read ONLY to take plan names OUT of a served sentence where plans are not
#: shown (``keel.errors.text_without_plans``): a clause is recognised by these names, not by the names one answer
#: happened to serve beside it. Never read to NAME a plan: what an answer names is what the server served.
CATALOGUE_PLAN_NAMES: tuple[str, ...] = ("Free", "Starter", "Trader", "Quant", "Pro", "Wallet")

#: ``utm_source`` per session client: claude.ai's connector keeps QD-102's ``claude``; any other named client is
#: ``mcp``; nothing bound (the CLI and the local server) is ``local``.
_UTM_SOURCES: dict[str, str] = {CLAUDE_CLIENT_NAME: "claude", "Claude Code": "claude_code"}

#: Where the link goes: the person's own plan in the Keel web app, the Settings billing tab, at its plan comparison
#: (QD-120, founder 2026-12-19: "claude only should probably link to in app"). The person who reads the link already
#: has an account (they hit a limit or read their plan), so the public /pricing page, whose buttons lead to sign-up,
#: was one step further from the plan they would change. Its origin is the app this process links
#: (``keel.config.configured_app_origin``: ``KEEL_APP_URL`` on the hosted server), so staging links staging.
PLANS_PATH = "/settings?tab=billing"
PLANS_FRAGMENT = "#compare"

#: Where a link was handed over: the ``utm_content`` of the link and the ``plans_link`` the hosted outcome slot
#: records (``keel.hosting.record_outcome``; keel-api's ingest pins the same four, ``routers/audit.py``).
TRIGGERS: tuple[str, ...] = ("wall", "near", "plan_usage", "account_status")

#: The tool each plan read is (step 2).
READ_TRIGGERS: dict[str, str] = {
    "keel_plan_usage": "plan_usage",
    "keel_account_status": "account_status",
}

_UTM_REST = "&utm_campaign=plans_link&utm_content="

#: Any plans link this module writes, with its trigger: what :func:`handed_over` reads in a returned result.
PLANS_URL_RE = re.compile(
    r"https?://[^\s/?#]+"
    + re.escape(f"{PLANS_PATH}&")
    + r"utm_source=[a-z_]+&utm_medium=(?:connector|local)"
    + re.escape(_UTM_REST)
    + r"("
    + "|".join(TRIGGERS)
    + r")"
    + re.escape(PLANS_FRAGMENT)
)

# ── What a limit answer says of other plans where they are not named ───────
#
# Founder, 2026-12-21 (after review C): on ChatGPT and Codex the agent is informed as fully as OpenAI's rule allows.
# O1 §5.1 forbids displaying subscription plans, starting a subscription and promoting upgrades, and ALLOWS explaining
# "that a certain feature is not available with the user's current plan or entitlement". So a limit answer there
# carries, in this order where each applies: what was asked for and that it is not part of this account's plan (or
# the person's own numbers and the reset); that other plans include it or more, with no plan named (the sentences
# below), only where the server served plans that do; what this plan runs instead; that a retry meets the same
# limit; and where plans are managed, as a plain fact with no link. Never another plan's name, a price, "upgrade", a
# link to a plans or checkout page, or a sentence about changing plan addressed to the model.
#
# The ONE owner of those words: every place a sentence naming other plans is withheld substitutes these
# (``errors.limit_more_clause`` for a wall the SDK renders, ``errors.text_without_plans`` for a sentence the server
# rendered).

#: A numeric limit (a count, a cap, a size, a clock): the names of "Trader, Quant and Pro include more." withheld.
OTHER_PLANS_INCLUDE_MORE = "Other plans include more."
#: A feature the plan does not have: the names of "Quant and Pro include it." / "… included on Quant and Pro." withheld.
OTHER_PLANS_INCLUDE_IT = "Other plans include it."
#: Where plans are managed, in place of "Plans are changed in the Keel web app." (a fact about where, never an
#: invitation to change one).
PLANS_MANAGED = "Plans are managed in the Keel web app."


def other_plans_fact(*, feature: bool) -> str:
    """The generic fact for a limit some other plan lifts: :data:`OTHER_PLANS_INCLUDE_IT` for a feature the plan
    does not have, :data:`OTHER_PLANS_INCLUDE_MORE` for any numeric limit. The caller says it only where the server
    served plans that include it (never on the top plan)."""
    return OTHER_PLANS_INCLUDE_IT if feature else OTHER_PLANS_INCLUDE_MORE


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
    """The session's client is claude.ai's connector (``utm_source=claude``). No longer the guard (ASQ-9)."""
    return _SESSION_CLIENT.get() == CLAUDE_CLIENT_NAME


def serving_openai_host() -> bool:
    """The session's client is ChatGPT or Codex (:data:`OPENAI_CLIENT_NAMES`): the whole name, case and surrounding
    whitespace aside (review C, 2026-12-21: an exact match let ``chatgpt`` read plans)."""
    client = _SESSION_CLIENT.get()
    return isinstance(client, str) and client.strip().casefold() in _OPENAI_CLIENT_KEYS


def plans_shown() -> bool:
    """THE guard (ASQ-9): the plans link and other plans' names are shown everywhere except an OpenAI host. Unbound
    (the CLI, the local server), Claude, Claude Code and any other client: ``True``."""
    return not serving_openai_host()


def _utm() -> str:
    """The link's ``utm_source`` and ``utm_medium`` for the bound client (``local`` when nothing is bound)."""
    client = _SESSION_CLIENT.get()
    if client is None:
        return "utm_source=local&utm_medium=local"
    return f"utm_source={_UTM_SOURCES.get(client, 'mcp')}&utm_medium=connector"


def plans_page() -> str:
    """The plan page on the app this process links: ``https://app.usekeel.io/settings?tab=billing`` in prod."""
    from keel.config import configured_app_origin

    return f"{configured_app_origin()}{PLANS_PATH}"


def plans_url(trigger: str) -> str:
    """``https://app.usekeel.io/settings?tab=billing&utm_source=claude&…&utm_content=wall#compare``: the tracked
    link for ``trigger``, its ``utm_source`` the bound client's (:func:`_utm`)."""
    if trigger not in TRIGGERS:
        raise ValueError(f"unknown plans-link trigger {trigger!r}; expected one of {TRIGGERS}")
    return f"{plans_page()}&{_utm()}{_UTM_REST}{trigger}{PLANS_FRAGMENT}"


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
    """Step 1's line for a returned envelope, or ``None``: on an OpenAI host, on a result that is neither a plan-limit
    refusal, a study plan the account's plan does not run (:func:`planned_wall_facts`), an account overview with a
    meter at or near its limit (:func:`_overview_line`) nor a near notice, and where no plan includes more."""
    if not plans_shown() or not isinstance(envelope, dict):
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
    """Step 2's line for a plan read (``keel_plan_usage``, ``keel_account_status``), or ``None`` on an OpenAI host."""
    if not plans_shown():
        return None
    return assert_link_copy(_READ.format(url=plans_url(READ_TRIGGERS[tool_name])))


# ── The boundary ───────────────────────────────────────────────────────────


def with_talking_point(envelope_json: str) -> str:
    """``envelope_json`` with step 1's line as its last talking point where plans are shown; otherwise the same
    string.

    Q-10610. Each host's model reads ONE channel: claude.ai the text blocks, Claude Code (and Codex, ChatGPT) the
    ``structuredContent`` whenever a result has one (Q-9887, claude-code#55677). A line in a text block alone never
    reached a model that reads the structured result, so the level 4 rig's Claude (Claude Code bound as ``Claude``)
    met every wall with no plans link (0 of 1,510 recorded answers carried one). Called by the MCP boundary BEFORE
    the result is split into its channels, so the line rides the structured result too; no card draws
    ``talking_points``, so a card still shows none of it (QD-104). A ``talking_points`` that is not a list is left
    alone, never reshaped."""
    import json

    if not plans_shown():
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
    ``upgrade_link_emitted``) when the result that leaves carries a plans link, step 1's or step 2's. On an OpenAI
    host nothing carries one, so nothing is recorded and ``result`` is returned as it came."""
    out = with_instruction(result, envelope_json)
    trigger = handed_over(out)
    if trigger is not None:
        from keel.hosting import record_outcome

        record_outcome(plans_link=trigger)
    return out


def with_instruction(result: Any, envelope_json: str) -> Any:
    """``result`` with step 1's line as one more text block where plans are shown; any other result is returned as
    it came (the same object). A legacy tool's bare string becomes the result FastMCP would have made of it (one text
    block, ``{"result": <the string>}``) plus the line."""
    import json

    line = None
    if plans_shown():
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
    "CATALOGUE_PLAN_NAMES",
    "CLAUDE_CLIENT_NAME",
    "NEAR_TIERS",
    "OPENAI_CLIENT_NAMES",
    "OTHER_PLANS_INCLUDE_IT",
    "OTHER_PLANS_INCLUDE_MORE",
    "PLANS_MANAGED",
    "other_plans_fact",
    "PLANS_FRAGMENT",
    "PLANS_PATH",
    "PLANS_URL_RE",
    "READ_TRIGGERS",
    "TRIGGERS",
    "assert_link_copy",
    "at_boundary",
    "client_context",
    "handed_over",
    "instruction_for",
    "plans_page",
    "plan_read_line",
    "planned_wall_facts",
    "plans_shown",
    "plans_url",
    "serving_claude",
    "serving_openai_host",
    "with_instruction",
    "with_talking_point",
]
