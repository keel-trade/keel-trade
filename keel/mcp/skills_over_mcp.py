"""Keel's bundled skills served over MCP: the Skills extension, rendered per caller.

QD-95 (quant-direction-and-plans, 2026-12-15): Keel's MCP servers serve the shipped skills through the MCP Skills
extension (SEP-2640, ``io.modelcontextprotocol/skills``: ``skills/list``, ``skills/get``, each file a
``skill://<name>/SKILL.md`` resource), per caller, behind the level 1 capability ``skills_over_mcp``. The design is
the spike's (``orchestration/buildplan/handoffs/RL2-E2-spike.md`` §5); fastmcp 4.2.9 serves the extension and calls
a :class:`~fastmcp.skills.provider.SkillCatalogProvider`'s ``load_skills()`` once per MCP request, so each request
renders the skills for its own caller.

**Two fences.**

* *The surface fence.* Skills exist only for a caller whose level 1 block lists :data:`SKILLS_CAPABILITY` and only
  while :data:`SERVED_OVER_MCP` names a skill. For every other caller the catalog is empty (no ``skill://`` resource;
  ``resources/list`` and ``resources/templates/list`` are today's), ``server/discover`` does not advertise the
  extension (:func:`without_unserved_skills_extension`) and ``skills/list`` and ``skills/get`` answer today's
  ``Method not found`` (:func:`refuse_unserved_skills_method`), so off is today's surface, byte for byte. A
  handshake-era connection (2025-11-25 and older) never lists a skill: fastmcp binds the methods to the modern
  protocol versions only. Prompts are untouched for everyone.
* *The content fence.* Inside a served skill, the ``<!-- level1: on|off -->`` fences are resolved for the caller by
  :func:`keel.skills.render_store`, with the caller's profile (``full`` or ``listed``) and the listed screens flag
  (:func:`keel.mcp.server.listed_excluded_skills`, read at call time).

**Real digests.** Each rendering is a pure function of the bundled file, the profile and the level 1 state, so the
manifest a host approves (``sha256`` and size per file) holds until one of them changes. fastmcp's results carry
``cacheScope: "private"`` and ``ttlMs: 0``, which is right for content that depends on the caller.

**The binding point.** fastmcp 4.2.9 resolves a ``resources/read`` target, which calls ``load_skills()``, BEFORE
middleware ``on_message`` runs, and keeps that rendering for the request. The hosted server therefore binds the
caller's level 1 state in its HTTP shell (``services/mcp-server/src/main.py``, where ``set_auth`` runs), not only in
``on_message``; otherwise a level 1 caller's listing would promise one rendering and its read would serve another,
and every host would refuse the skill as tampered. A local ``keel mcp serve`` has one caller, so an unbound
``level1_state()`` reads that caller's cached ``/v1/me`` and the two agree.

**Requests.** With :data:`SERVED_OVER_MCP` empty nothing here reads ``level1_state()``, so no surface makes a new
request. Otherwise (since fix round 2) the only read is ``level1_state()``'s own: bound per request on the hosted server, and the cached
local read (``_l1_local``) on a local one. fastmcp also calls ``load_skills()`` once at startup with no request
context; that call is answered like any other, never raises and makes no request of its own.

Owner: lane E2 (round L2). ``SERVED_OVER_MCP`` moves only with a skill test result (spec 02 §11.3).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from keel.skills import BUNDLED_SKILLS, level1_withheld, render_store
from keel.tools.outcomes._toolsets import (
    Level1State,
    is_listed_profile,
    level1_state,
    server_profile,
)


if TYPE_CHECKING:
    from fastmcp import FastMCP


#: The level 1 capability that turns skills over MCP on for a caller. keel-api lists it per org
#: (``services/keel-api/src/utils/level1_flag.py``); the SDK knows it through ``_toolsets.LEVEL1_CAPABILITIES``.
SKILLS_CAPABILITY = "skills_over_mcp"

#: The Skills extension's identifier (SEP-2640), as fastmcp registers it.
SKILLS_EXTENSION_ID = "io.modelcontextprotocol/skills"

#: The bundled skills served over MCP, by name: those that passed the skill test (spec 02 §11.3, QD-95 point 2).
#: A name outside ``BUNDLED_SKILLS`` raises at the first request. Order does not matter; skills are served in
#: ``BUNDLED_SKILLS`` order.
#:
#: Fix round 2 (2026-12-15, the coordinator's call under QD-90): skill test 2 (``level-2-runs/SCORES-skills2.md`` §7)
#: served three. Skill test 3 (lane SKILLS, 2026-12-17, ``level-2-runs/SCORES-skills3-<skill>.md``) adds each skill
#: it passes: strategy-creation (its two Sonnet lines work on both models; Opus no worse on 3 of 3); overfit-check
#: (after fix round 2, Opus no worse on 3 of 3 against the same-day Withouts; beats the old body on all three);
#: strategy-fork-and-iterate (beats the old body, Opus no worse on 3 of 3, settings_from and the map named);
#: portfolio-review (after two fix rounds, W37 Opus equal to the same-day Without); recover-from-error (after fix round 1,
#: J12 passes on both models where the same-day Withouts are partial); component-discovery (after fix round 1, W29
#: fail to pass on Sonnet, Opus at half its first calls). Every bundled skill is served. Each is served
#: only to a caller whose level 1 block lists :data:`SKILLS_CAPABILITY`, rendered with its level 1 text; the listed
#: profile withholds only what :func:`keel.mcp.server.listed_excluded_skills` names.
SERVED_OVER_MCP: tuple[str, ...] = (
    "strategy-creation",
    "screen-creation",
    "strategy-fork-and-iterate",
    "backtest-and-analyze",
    "overfit-check",
    "deploy-and-monitor",
    "portfolio-review",
    "component-discovery",
    "recover-from-error",
)

#: Every bundled skill that is NOT served over MCP, with what holds it back (Q-11032). Until 2026-12-17 the served
#: list was an allow-list and nothing said why a bundled skill was off it: six sat unserved, five of them with no
#: level 1 text at all, and the reason lived only in a comment. ``SERVED_OVER_MCP`` and this map together name every
#: bundled skill exactly once (``tests/test_skills_over_mcp.py``), so a skill is served, or its reason is written here.
HELD_FROM_MCP: dict[str, str] = {}


def served_skill_names(state: Level1State | None = None) -> tuple[str, ...]:
    """The skills this caller is served, in ``BUNDLED_SKILLS`` order; empty for a caller who is off.

    ``state`` defaults to this request's ``level1_state()``, which is read only when :data:`SERVED_OVER_MCP`
    names a skill. On the listed profile the skills :func:`keel.mcp.server.listed_excluded_skills` withholds from
    this caller (its prompts' rule) are left out too.
    """
    names = tuple(SERVED_OVER_MCP)
    if not names:
        return ()
    unknown = sorted(set(names) - set(BUNDLED_SKILLS))
    if unknown:
        raise ValueError(
            f"SERVED_OVER_MCP names {unknown}, which are not bundled skills. "
            f"Bundled: {', '.join(BUNDLED_SKILLS)}."
        )
    withheld = [n for n in names if level1_withheld(n)]
    if withheld:
        # F167: a skill whose level 1 text is withheld (its body only its heading) would be served as that heading.
        raise ValueError(
            f"SERVED_OVER_MCP names {sorted(withheld)}, whose level 1 text is withheld (the body is its heading "
            "only); a skill is served over MCP only with its level 1 text."
        )
    if state is None:
        state = level1_state()
    if not state.supports(SKILLS_CAPABILITY):
        return ()
    excluded: frozenset[str] = frozenset()
    if is_listed_profile():
        from keel.mcp.server import listed_excluded_skills

        # Every reader here is served the level 1 text (the capability needs level 1 on), so the level 1 admissions
        # apply (Q-11033: deploy-and-monitor's level 1 text on listed hosts).
        excluded = listed_excluded_skills(level1=True)
    return tuple(n for n in BUNDLED_SKILLS if n in names and n not in excluded)


def skill_files_for(state: Level1State | None = None) -> dict[str, bytes]:
    """Each served skill's ``SKILL.md`` for this caller, by skill name: the exact bytes the server serves.

    The one rendering (:func:`keel.skills.render_store`) for this server's profile and the caller's level 1 state.
    Pure apart from ``level1_state()`` (see :func:`served_skill_names`).
    """
    if state is None:
        if not SERVED_OVER_MCP:
            return {}
        state = level1_state()
    profile = server_profile()
    return {
        name: render_store(name, profile=profile, level1=state.on).encode("utf-8")
        for name in served_skill_names(state)
    }


def skills_served(state: Level1State | None = None) -> bool:
    """Whether this caller is served any skill over MCP (the surface fence)."""
    return bool(served_skill_names(state))


def without_unserved_skills_extension(result: Any, *, served: bool) -> Any:
    """``result`` (a ``server/discover`` result, model or dict) without the Skills extension unless ``served``.

    Returns ``result`` itself when there is nothing to drop, and a copy otherwise (a result may be shared across
    requests). When the Skills extension was the only one, ``extensions`` goes back to what a server without it
    sends: absent.
    """
    if served or result is None:
        return result
    if isinstance(result, Mapping):
        capabilities = result.get("capabilities")
        extensions = capabilities.get("extensions") if isinstance(capabilities, Mapping) else None
        if not isinstance(extensions, Mapping) or SKILLS_EXTENSION_ID not in extensions:
            return result
        kept = {k: v for k, v in extensions.items() if k != SKILLS_EXTENSION_ID}
        caps = {k: v for k, v in capabilities.items() if k != "extensions"}
        if kept:
            caps["extensions"] = kept
        return {**result, "capabilities": caps}
    capabilities = getattr(result, "capabilities", None)
    extensions = getattr(capabilities, "extensions", None)
    if not extensions or SKILLS_EXTENSION_ID not in extensions:
        return result
    kept = {k: v for k, v in extensions.items() if k != SKILLS_EXTENSION_ID} or None
    return result.model_copy(
        update={"capabilities": capabilities.model_copy(update={"extensions": kept})}
    )


#: The Skills extension's own methods. fastmcp registers them on the server whatever the caller; for a caller who is
#: served no skill they answer what today's server answers for a method it does not have.
SKILLS_METHODS = frozenset({"skills/list", "skills/get"})


def refuse_unserved_skills_method(method: str, *, served: bool) -> None:
    """Raise today's ``Method not found`` for a Skills method sent by a caller who is served no skill.

    The same error, code and data the MCP runner raises for a method a server does not have (``mcp.server.runner``),
    so an off caller that sends ``skills/list`` or ``skills/get`` without discovery reads today's answer, on every
    protocol revision. Does nothing for any other method or for a served caller.
    """
    if served or method not in SKILLS_METHODS:
        return
    from mcp.shared.exceptions import MCPError
    from mcp_types import METHOD_NOT_FOUND

    raise MCPError(code=METHOD_NOT_FOUND, message="Method not found", data=method)


def catalog_provider() -> Any:
    """A new :class:`KeelSkillCatalog` provider (fastmcp's skills package is imported here, not at module import)."""
    from fastmcp.skills.provider import SkillCatalogProvider
    from fastmcp.skills.skill import Skill

    class KeelSkillCatalog(SkillCatalogProvider):
        """Keel's skills for the current caller; fastmcp calls :meth:`load_skills` once per MCP request."""

        keel_skills_over_mcp = True

        async def load_skills(self) -> list[Skill]:
            return [Skill.from_files({"SKILL.md": raw}) for raw in skill_files_for().values()]

    return KeelSkillCatalog()


def _discover_fence() -> Any:
    from fastmcp.server.middleware import Middleware

    class SkillsDiscoverFence(Middleware):
        """For a caller served no skill: ``server/discover`` without the Skills extension, and the Skills methods
        answering today's ``Method not found``."""

        keel_skills_over_mcp = True

        async def on_request(self, context: Any, call_next: Any) -> Any:
            if context.method in SKILLS_METHODS:
                refuse_unserved_skills_method(context.method, served=skills_served())
            return await call_next(context)

        async def on_discover(self, context: Any, call_next: Any) -> Any:
            result = await call_next(context)
            return without_unserved_skills_extension(result, served=skills_served())

    return SkillsDiscoverFence()


def is_registered(mcp: FastMCP) -> bool:
    """Whether :func:`register_skills_over_mcp` already ran on ``mcp``."""
    return any(getattr(p, "keel_skills_over_mcp", False) for p in mcp.providers)


def register_skills_over_mcp(mcp: FastMCP) -> None:
    """Serve Keel's skills over MCP on ``mcp``: the per-caller catalog and, on a local server, the discover fence.

    The hosted server's discover fence is its own ``KeelToolMiddleware.on_discover``
    (``services/mcp-server/src/dispatch.py``), which reads the caller from the request's ``AuthContext`` like every
    other hosted filter, so this adds the middleware only where ``keel.hosting.is_hosted()`` is false. Idempotent.
    The capability name must be one the SDK knows (``_toolsets.LEVEL1_CAPABILITIES``); otherwise this raises at
    server build, so a typo can never read as off.
    """
    from keel.hosting import is_hosted
    from keel.tools.outcomes._toolsets import known_level1_capability

    known_level1_capability(SKILLS_CAPABILITY, where="register_skills_over_mcp")
    if is_registered(mcp):
        return
    mcp.add_provider(catalog_provider())
    if not is_hosted():
        mcp.add_middleware(_discover_fence())


__all__ = [
    "SERVED_OVER_MCP",
    "SKILLS_CAPABILITY",
    "SKILLS_EXTENSION_ID",
    "SKILLS_METHODS",
    "catalog_provider",
    "is_registered",
    "refuse_unserved_skills_method",
    "register_skills_over_mcp",
    "served_skill_names",
    "skill_files_for",
    "skills_served",
    "without_unserved_skills_extension",
]
