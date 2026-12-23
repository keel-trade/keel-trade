"""MCP server — binds the outcome-tool surface to FastMCP.

The CLI and MCP share one outcome-tool inventory (`keel.tools.outcomes`).
This module wires that inventory to FastMCP and adds the `keel://`
resources that agents use for lazy context fetches.

`KEEL_TOOLSETS` env filters which tools register at startup — default
`read-only,backtest,share,live-read` includes live monitoring and excludes
live-trading mutations.
"""

from __future__ import annotations

import json
from typing import Any

from fastmcp import FastMCP
from mcp.types import Icon

from keel.api_path import seg
from keel.mcp._branding import (
    KEEL_ICON_256_SIZES,
    KEEL_ICON_256_URL,
    KEEL_ICON_MIME,
    KEEL_ICON_SIZES,
    KEEL_ICON_URL,
    KEEL_WEBSITE_URL,
)
from pipeline_engine.reference.system import assemble as _assemble


def _plain_errors(fn):
    """A ``keel://`` resource's failure as ONE plain sentence (Q-3352).

    fastmcp sends any exception that is not its own as
    ``Error reading resource '<uri>': {e}`` — for an ``OSError`` that ``{e}``
    is an absolute server path. Tools already convert every failure to an
    envelope (`_mcp_adapter`, Q-2273 L3); resources had no such layer. Here a
    ``KeelError`` keeps its user-facing message, and anything else is logged
    for the operator and reaches the client as one sentence with no
    internals.
    """
    import functools
    import logging

    from fastmcp.exceptions import ResourceError

    from keel.errors import KeelError

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except KeelError as e:
            raise ResourceError(str(e)) from None
        except Exception:
            logging.getLogger(__name__).exception("Resource %s failed", fn.__name__)
            raise ResourceError("Keel could not read this resource.") from None

    return wrapper


class KeelMCP(FastMCP):
    """FastMCP plus the deprecated-name layer (`_toolsets.TOOL_ALIASES`).

    `tools/call` with a renamed tool's OLD name runs the renamed tool: the
    name is canonicalised here, before FastMCP resolves it and before the
    middleware chain runs, so the hosted server's scope gate, audit row and
    metrics see the registered name. `tools/list` is untouched — it is the
    local provider's catalog, which carries only the new names — so a host
    that refreshes its catalog never learns an old spelling. Both the wire
    handler (`_call_tool_mcp`) and in-process callers go through
    `call_tool`, which is why the override lives on this one method.
    """

    async def call_tool(self, name: str, arguments: Any = None, **kwargs: Any) -> Any:
        from keel.tools.outcomes._toolsets import canonical_tool_name

        return await super().call_tool(canonical_tool_name(name), arguments, **kwargs)


def without_extensions_on_handshake(result: Any) -> Any:
    """An ``initialize`` result as Keel has always sent it: no ``capabilities.extensions`` on a handshake-era
    protocol (2025-11-25 and older).

    Until mcp 2.4.0 the SDK's 2025-11-25 wire model had no ``extensions`` field, so the result sieve dropped the map
    fastmcp builds (MCP Apps UI and, for a server serving skills, Skills) and a handshake-era client never saw it.
    mcp 2.4.0 (python-sdk #3776) added the field, so the same server began advertising both to every legacy client,
    Skills included for a caller who is off. Extensions are a 2026-07-28 capability: a 2026-07-28 client reads them
    from ``server/discover``, which this leaves alone. Returns ``result`` itself when there is nothing to drop.
    """
    from mcp_types.version import HANDSHAKE_PROTOCOL_VERSIONS

    capabilities = getattr(result, "capabilities", None)
    if (
        capabilities is None
        or getattr(capabilities, "extensions", None) is None
        or getattr(result, "protocol_version", None) not in HANDSHAKE_PROTOCOL_VERSIONS
    ):
        return result
    return result.model_copy(
        update={"capabilities": capabilities.model_copy(update={"extensions": None})}
    )


def _handshake_fence() -> Any:
    from fastmcp.server.middleware import Middleware

    class HandshakeExtensionsFence(Middleware):
        """``initialize`` on a handshake-era protocol answers without ``capabilities.extensions``
        (:func:`without_extensions_on_handshake`)."""

        async def on_initialize(self, context: Any, call_next: Any) -> Any:
            return without_extensions_on_handshake(await call_next(context))

    return HandshakeExtensionsFence()


def create_server() -> FastMCP:
    """Create and configure the MCP server.

    Tools come from `keel.tools.outcomes`. Resources are registered
    inline below.
    """

    from keel.hosting import is_hosted
    from keel.tools.outcomes import OUTCOMES
    from keel.tools.outcomes import _bootstrap as _outcomes_bootstrap
    from keel.tools.outcomes._mcp_adapter import register_all as _outcomes_mcp_register
    from keel.tools.outcomes._toolsets import load_toolsets, research_served, xyz_active

    load_toolsets()  # an invalid KEEL_TOOLSETS raises here, at server creation, on every profile
    # Research 07 §5.3: a local server has one caller, so its /v1/me decides. The hosted server is built once for
    # every caller, so its built string is the Research-off one; services/mcp-server swaps in the caller's at
    # initialize (instructions_for). The claims text follows the same rule (hip3-markets S00 §3.8, Q-9551): a local
    # server's caller's /v1/me, the hosted build's crypto_only.
    instructions = instructions_for(
        research_served=not is_hosted() and research_served(),
        xyz_active=not is_hosted() and xyz_active(),
    )

    # serverInfo.version = the published keel-trade wheel version (not the
    # FastMCP framework version FastMCP would otherwise report) — this is the
    # product version connectors/directories show.
    try:
        from importlib.metadata import PackageNotFoundError
        from importlib.metadata import version as _pkg_version

        _keel_version = _pkg_version("keel-trade")
    except PackageNotFoundError:
        # Not pip-installed (the .mcpb bundle runs from an unpacked tree):
        # fall back to the package's own version constant so directories
        # never display 0.0.0.
        from keel import __version__ as _keel_version

    mcp = KeelMCP(
        name="keel",
        version=_keel_version,
        instructions=instructions,
        website_url=KEEL_WEBSITE_URL,
        # serverInfo.icons: the Keel mark as https URLs only, never a data: URI. The SDK stamps serverInfo on
        # every result's _meta, so an embedded PNG rode every tool call (STG-SURFACES #5, ~22.4 KB a result).
        icons=[
            Icon(src=KEEL_ICON_256_URL, mimeType=KEEL_ICON_MIME, sizes=KEEL_ICON_256_SIZES),
            Icon(src=KEEL_ICON_URL, mimeType=KEEL_ICON_MIME, sizes=KEEL_ICON_SIZES),
        ],
    )
    # A 2025-11-25 (or older) client keeps today's handshake under mcp 2.4+ (without_extensions_on_handshake).
    mcp.add_middleware(_handshake_fence())

    _outcomes_bootstrap()
    _outcomes_mcp_register(mcp, OUTCOMES)

    # ── Widget cards (spec 06 R2) ───────────────────────────────────
    # One bundle, four cards (backtest / strategy glass-box / live /
    # deploy-preflight), registered as `ui://keel/cards/*` resources in
    # both MCP Apps and ChatGPT Apps SDK dialects. Gated by the same
    # profile/toolset machinery as the owning tools — the preflight
    # card exists only where keel_live_deploy does (never listed).
    from keel.widgets import register_card_resources

    register_card_resources(mcp)

    # ── Resources (spec §4 — lazy on demand, no startup token cost) ─────
    # All resources prefer live API fetches; the components catalog +
    # DSL reference fall back to bundled data when the API isn't
    # reachable (offline / unauth).

    @mcp.resource("keel://components/catalog")
    @_plain_errors
    def components_catalog() -> str:
        """Live component catalog — fetched from /v1/components, with
        bundled fallback when the API isn't reachable."""
        try:
            from keel.client import KeelClient

            client = KeelClient()
            try:
                live = client.get_public("/v1/components")
                return json.dumps(live, default=str)
            finally:
                client.close()
        except Exception:  # noqa: BLE001 — API unavailable → fall back to bundled local components dump
            from keel.tools.local import strategy_components_dump

            return json.dumps(strategy_components_dump(), default=str)

    @mcp.resource("keel://components/{name}/schema")
    @_plain_errors
    def component_schema(name: str) -> str:
        """One component's full param schema + type graph + examples.

        Fetched live from /v1/components/{name}. Bundled fallback below
        when the API isn't reachable. A name that is not one path segment
        is refused before either (Q-3352)."""
        path = f"/v1/components/{seg(name)}"
        try:
            from keel.client import KeelClient

            client = KeelClient()
            try:
                return json.dumps(client.get_public(path), default=str)
            finally:
                client.close()
        except Exception:  # noqa: BLE001 — API unavailable → fall back to bundled local component detail
            from keel.tools.local import strategy_component_detail

            return json.dumps(strategy_component_detail(name), default=str)

    @mcp.resource("keel://strategy/{strategy_id}/source")
    @_plain_errors
    def strategy_source(strategy_id: str) -> str:
        """DSL source at a strategy's HEAD version."""
        from keel.client import KeelClient

        client = KeelClient()
        try:
            return json.dumps(
                client.get(f"/v1/strategies/{seg(strategy_id)}/versions/HEAD/source"),
                default=str,
            )
        finally:
            client.close()

    @mcp.resource("keel://strategy/{strategy_id}/lockfile")
    @_plain_errors
    def strategy_lockfile(strategy_id: str) -> str:
        """Compiled lockfile (versioned components + params) for a strategy."""
        from keel.client import KeelClient

        client = KeelClient()
        try:
            return json.dumps(client.get(f"/v1/strategies/{seg(strategy_id)}/lock"), default=str)
        finally:
            client.close()

    @mcp.resource("keel://backtest/{backtest_id}/results")
    @_plain_errors
    def backtest_results(backtest_id: str) -> str:
        """Backtest results envelope (metrics + time series + attribution)."""
        from keel.client import KeelClient

        client = KeelClient()
        try:
            return json.dumps(client.get(f"/v1/backtests/{seg(backtest_id)}/results"), default=str)
        finally:
            client.close()

    def _latest_backtest_payload(strategy_id: str | None = None) -> dict:
        """Return the latest backtest plus exact artifact pointers.

        This is a resource helper, not a tool: agents use it when they
        need context about the last run without starting work or building
        their own polling/list loop.
        """
        from keel.client import KeelClient
        from keel.errors import KeelError
        from keel.tools.outcomes._pagination import extract_paginated

        client = KeelClient()
        try:
            params: dict[str, object] = {"limit": 1}
            if strategy_id:
                params["strategy_id"] = strategy_id
            payload = client.get("/v1/backtests", **params)
            items, _next_cursor = extract_paginated(payload)
            if not items:
                return {
                    "found": False,
                    "strategy_id": strategy_id,
                    "latest": None,
                    "results": None,
                    # A fact, not a call to spend quota (spec 05 R-L4).
                    "suggested_next_action": {
                        "tool": None,
                        "args": {},
                        "reason": "No backtests have been run for this scope.",
                    },
                }

            latest = items[0]
            backtest_id = latest.get("id") or latest.get("backtest_id")
            status = str(latest.get("status") or "").lower()
            result_resource_uri = f"keel://backtest/{backtest_id}/results" if backtest_id else None
            # 3C-34: the one link builder, on the configured API's app (this literal linked production from staging).
            from keel.tools.outcomes._base import ToolContext
            from keel.tools.outcomes.open_in_app import app_url_for

            out = {
                "found": True,
                "strategy_id": strategy_id or latest.get("strategy_id"),
                "backtest_id": backtest_id,
                "status": status or None,
                "hero_url": (
                    app_url_for("backtest", backtest_id, ToolContext(api_client=client))
                    if backtest_id
                    else None
                ),
                "result_resource_uri": result_resource_uri,
                "latest": latest,
                "results": None,
                "results_available": False,
            }

            if backtest_id and status == "completed":
                try:
                    out["results"] = client.get(f"/v1/backtests/{seg(backtest_id)}/results")
                    out["results_available"] = True
                except KeelError as e:
                    out["results_error"] = e.to_dict()

            if not out["results_available"]:
                out["suggested_next_action"] = {
                    "tool": "keel_backtest_watch",
                    "args": {"backtest_id": backtest_id} if backtest_id else {},
                    "reason": (
                        "Latest backtest results are not available yet. Watch "
                        "the run until terminal, then read result_resource_uri."
                    ),
                }
            return out
        finally:
            client.close()

    @mcp.resource("keel://backtest/latest")
    @_plain_errors
    def latest_backtest() -> str:
        """Latest backtest in the current org, with exact result URI if available."""
        return json.dumps(_latest_backtest_payload(), default=str)

    @mcp.resource("keel://strategy/{strategy_id}/backtest/latest")
    @_plain_errors
    def latest_strategy_backtest(strategy_id: str) -> str:
        """Latest backtest for one strategy, with exact result URI if available."""
        return json.dumps(_latest_backtest_payload(strategy_id), default=str)

    @mcp.resource("keel://ownership/strategy/{strategy_id}")
    @_plain_errors
    def strategy_ownership(strategy_id: str) -> str:
        """First-session ownership projection for one strategy."""
        return ownership_resource_payload(strategy_id)

    @mcp.resource("keel://dsl/reference/{topic}")
    @_plain_errors
    def dsl_reference_resource(topic: str) -> str:
        """DSL reference doc by topic (phases, types, slots, composition,
        normalization, best_practices). Served from the bundled data: the
        planned `/v1/reference/{topic}` endpoint never shipped, and the
        bundle is the path (same note as `help.py`)."""
        from keel.tools.local import dsl_reference

        return json.dumps(dsl_reference(topic=topic), default=str)

    @mcp.resource("keel://knowledge/{section}")
    @_plain_errors
    def knowledge_resource(section: str) -> str:
        """Bundled system-knowledge section — a direct fetch of one
        section without invoking a full skill. Raises FileNotFoundError
        if the section doesn't exist; ``resources/list`` enumerates
        them."""
        # Served form, not the raw file: `operating_core` is the base
        # document (no chat opinion layer), exactly as `keel_help` serves it.
        from keel.data.knowledge import served_section

        return served_section(section)

    # The section list is GENERATED from the bundled directory, never
    # hand-typed (W2 §5 S4): a list in prose is a list that goes stale
    # the first time a file is added. `Section name matches the filename
    # stem under keel/data/knowledge/.`
    knowledge_resource.__doc__ = (knowledge_resource.__doc__ or "") + (
        " Sections: " + ", ".join(f"``{name}``" for name in _bundled_knowledge_sections()) + "."
    )

    if serves_local_filesystem_context():
        _register_local_context_resources(mcp)

    @mcp.resource("keel://context/strategy/{strategy_id}")
    @_plain_errors
    def strategy_context_resource(strategy_id: str) -> str:
        """Per-strategy context — wraps `keel_strategy_notes_read` so
        agents can browse memory as a resource. Returns the most recent
        notes."""
        from keel.client import KeelClient
        from keel.errors import KeelError

        # A value that is not an id is refused, not answered as "no notes"
        # (Q-3352); a Keel error keeps its soft shape; anything else is
        # `_plain_errors`' one sentence, never the exception's text.
        path = f"/v1/strategies/{seg(strategy_id)}/memory"
        client = KeelClient()
        try:
            payload = client.get(path, limit=10)
            return json.dumps(payload, default=str)
        except KeelError as e:
            return json.dumps(
                {"strategy_id": strategy_id, "notes": [], "error": str(e)},
                default=str,
            )
        finally:
            client.close()

    # ── Skills (spec §11) — registered as MCP prompts ──────────────────
    # Hosts that support prompt-pickers render these natively as
    # `/skill <name>`-style commands. Hosts that don't can still
    # discover them via `prompts/list` and pull the body via
    # `prompts/get`. The body composes lazily from frontmatter +
    # bundled knowledge sections + per-skill workflow body.

    _register_skill_prompts(mcp)
    # The prompts this caller is not served leave prompts/list and prompts/get per request (caller_excluded_skills).
    mcp.add_middleware(_skill_prompts_fence())

    # ── Skills over MCP (QD-95; keel/mcp/skills_over_mcp.py) ──────────
    from keel.mcp.skills_over_mcp import register_skills_over_mcp

    register_skills_over_mcp(mcp)

    return mcp


# ── Server instructions, per profile (spec 01 R3; guidance spec §3 L2) ─
#
# NOTHING is hand-written here any more. Every sentence of every profile
# comes from the corpus source (`operating_core.md`) through the builder
# (`pipeline_engine.reference.system.assemble`, vendored into this wheel
# by scripts/build_data.py exactly as `dsl/catalog.py` is). The builder
# emits, per profile, the 482-character head plus the `layer: body`
# sections whose `profiles:` admit that profile — so a copy change is a
# corpus edit, never a Python edit, and the three profiles cannot drift
# from one another or from the chat's static prompt.
#
# Host facts the assembly is written against (guidance spec §2):
#
# * claude.ai DROPS server instructions entirely (claude-ai-mcp#93) — so
#   nothing lives only here; every sentence has an L1/L3 twin, checked by
#   the sole-carrier guard in tests/test_guidance_guards.py.
# * ChatGPT and Codex read the FIRST 512 CHARACTERS as the essentials —
#   the head is self-contained inside them (six facts, guard-pinned).
# * Claude Code cuts at 4,096 CHARACTERS (UTF-16 code units; measured
#   2026-12-15 on 2.1.319, `assemble.INSTRUCTIONS_MAX_CHARS`), so every
#   profile arrives whole, and it uses the string as its tool-search
#   discovery signal — hence fact 1's task category.
#
# LISTED (directory registration): policy-vetted copy — no deploy/fund/
# trade verbs, no routing to tools absent from the listed surface
# (research/08 string rules; gate: tests/test_policy_scan.py). The
# full-only blocks (auth, write-through state, live) carry
# `profiles: [full]` in the corpus and never reach the listed string.


def _listed_instructions(
    paper_listed: bool,
    screens_listed: bool = False,
    research_served: bool = False,
    live_claims: dict[str, str] | None = None,
) -> str:
    """The listed profile's instructions, assembled from the corpus."""
    return _assemble.instructions(
        "listed",
        paper_listed=paper_listed,
        screens_listed=screens_listed,
        research_served=research_served,
        live_claims=live_claims,
    )


def instructions_for(*, research_served: bool, xyz_active: bool = False) -> str:
    """This server's instructions for a caller who is (or is not) served Research (Research 07 §5.3).

    The profile, toolsets and listed flags are this process's (read at call time, so a hosted request's bound
    listed host answers for its caller); only the research line varies. Research off is the string
    ``create_server`` builds for the hosted server, byte for byte.

    ``xyz_active`` is whether xyz is on (hip3-markets S00 §3.8, the caller's ``/v1/me``; one global switch): in the
    ``live`` claims text the head opens with the identity claim alone (S06 §5.3). False, the default, is the
    ``crypto_only`` text, the string above byte for byte.

    A LOCAL server also reads its one caller's level 1 (``level1_on``, the cached ``/v1/me`` read the tools already
    make): on, its build line names a screen or a signal and a study (L2-79). A hosted or listed string never
    moves with level 1, so it is not read there."""
    from keel.hosting import is_hosted
    from keel.tools.outcomes import paper_deploy_loaded
    from keel.tools.outcomes._toolsets import (
        is_listed_profile,
        level1_on,
        listed_paper_enabled,
        listed_screens_enabled,
        load_toolsets,
        served_live_claims,
    )

    live = served_live_claims(xyz_active)
    if is_listed_profile():
        return _listed_instructions(
            listed_paper_enabled(),
            listed_screens_enabled(),
            research_served=research_served,
            live_claims=live,
        )
    active = load_toolsets()
    hosted = is_hosted()
    # The operating core's `paper` section rides the tool (S06 §3.9 row 3):
    # false while the paper SDK is held, so the instructions are HEAD's.
    return _full_instructions(
        "live-write" in active,
        hosted=hosted,
        paper_loaded=paper_deploy_loaded(active),
        research_served=research_served,
        level1=not hosted and level1_on(),
        live_claims=live,
    )


def listed_instructions() -> str:
    """The listed instructions for the listed flag's current value (S06
    §3.4.2): read at call time, never frozen at import, so one process can
    build both states. With the flag off they are the base commit's; on, the
    amended boundary sentence and the paper row replace their flag-off forms.
    An invalid ``KEEL_LISTED_PAPER`` raises here, at server creation."""
    from keel.tools.outcomes._toolsets import listed_paper_enabled, listed_screens_enabled

    return _listed_instructions(listed_paper_enabled(), listed_screens_enabled())


def _full_instructions(
    live_write_loaded: bool,
    *,
    hosted: bool = False,
    paper_loaded: bool = False,
    research_served: bool = False,
    level1: bool = False,
    live_claims: dict[str, str] | None = None,
) -> str:
    """Instructions for the full (local MCP / CLI) profile.

    ``hosted`` selects the hosted-server SURFACE section (spec 07 R7):
    the hosted endpoint is file-free, so file/workspace asks route to the
    CLI; local servers get the charts → web-app hint. The live-write
    notice is emitted only when that toolset is absent, exactly as
    before — the condition is the corpus section's
    ``when: live_write_absent`` key. The ``paper`` section is emitted only
    when ``keel_paper_deploy`` is loaded (``when: paper_loaded``, S06 §3.9
    row 3). The ``research`` section is emitted only when ``research_served``
    (a local server whose caller is served Research, ``when: research_served``).
    ``level1`` is the local caller's level 1: on, the build line names a screen
    or a signal and a study (``when: level1_local*``, L2-79); it moves no
    hosted string. ``live_claims`` is the caller's live claims text
    (``None``: HEAD's).
    """
    profile = "full-hosted" if hosted else "full-local"
    return _assemble.instructions(
        profile,
        live_write_loaded=live_write_loaded,
        paper_loaded=paper_loaded,
        research_served=research_served,
        level1=level1,
        live_claims=live_claims,
    )


def _bundled_knowledge_sections() -> tuple[str, ...]:
    """Every bundled knowledge section stem, read from the directory.

    W2 §5 S4: the resource docstring used to carry a hand-typed list of
    13 names while 18 files shipped. Reading the directory is the fix —
    the enumeration cannot disagree with what is served.
    """
    from importlib import resources

    return tuple(
        sorted(
            f.name.removesuffix(".md")
            for f in resources.files("keel.data").joinpath("knowledge").iterdir()
            if f.name.endswith(".md")
        )
    )


# URIs of the resources that read the SERVER MACHINE's filesystem. They
# exist only where the server machine is the user's machine.
LOCAL_FILESYSTEM_CONTEXT_URIS: tuple[str, ...] = (
    "keel://context/user",
    "keel://context/project",
)


def serves_local_filesystem_context() -> bool:
    """Whether this server registers the local-filesystem context resources.

    ``keel://context/user`` reads ``context.md`` in the Keel config dir
    (``$KEEL_CONFIG_DIR``, else ``~/.keel``; L2-45) and
    ``keel://context/project`` reads ``keel.md`` / ``CLAUDE.md`` from the
    process cwd. On the user's own machine (CLI, stdio MCP, the .mcpb
    bundle) that is the user's context. On a hosted server
    (``KEEL_EXECUTION_MODE=hosted`` — services/mcp-server always sets it)
    or the directory-listed profile (``KEEL_SERVER_PROFILE=listed``) it
    would be the POD's home directory and working directory: always absent
    today, but a server-filesystem read on a shared connector serves
    whatever file an image ever ships there to every caller, and reads as a
    data-exposure path to a directory reviewer. So neither is registered
    there (S-5). Per-strategy context (``keel://context/strategy/{id}``)
    reads through the Keel API as the caller and stays on every profile.
    """
    from keel.hosting import is_hosted
    from keel.tools.outcomes._toolsets import is_listed_profile

    return not (is_hosted() or is_listed_profile())


def _local_context_payload(entry) -> str:
    return json.dumps(
        {
            "layer": entry.layer,
            "source": str(entry.source) if entry.source else None,
            "exists": entry.exists,
            "body": entry.body,
        },
        default=str,
    )


def _register_local_context_resources(mcp: "FastMCP") -> None:
    """Register the two local-filesystem context layers (local mode only —
    see :func:`serves_local_filesystem_context`)."""

    @mcp.resource("keel://context/user")
    @_plain_errors
    def user_context_resource() -> str:
        """Global user context (`context.md` in the Keel config dir:
        `$KEEL_CONFIG_DIR`, else `~/.keel`) — preferences, default
        universe, custom prompt fragments. Read on session start by the
        agent (per spec §9.2)."""
        from keel.context import read_user_context

        return _local_context_payload(read_user_context())

    @mcp.resource("keel://context/project")
    @_plain_errors
    def project_context_resource() -> str:
        """Project-level context (`<cwd>/keel.md` or the `## Keel` block
        in `CLAUDE.md`) — repo-specific preferences (per spec §9.1)."""
        from keel.context import read_project_context

        return _local_context_payload(read_project_context())


def ownership_resource_payload(strategy_id: str) -> str:
    """Body of the ``keel://ownership/strategy/{id}`` resource.

    Module-level (not a closure inside ``create_server``) so it can be driven
    directly by tests — the resource's registration is trivial, its behaviour
    is not.
    """
    import os

    from keel.tools.outcomes import _ownership
    from keel.tools.outcomes._base import ToolContext

    # Honor KEEL_APP_URL like _cli_adapter and _mcp_adapter do; a bare
    # ToolContext() would point every staging reader at prod URLs.
    app_url = os.environ.get("KEEL_APP_URL")
    ctx = ToolContext(app_url=app_url) if app_url else ToolContext()

    fetch = _ownership.fetch_projection(ctx, strategy_id)
    out: dict = {"strategy_id": strategy_id}
    if fetch.projection is not None:
        out["projection"] = fetch.projection
        out.update(_ownership.ownership_envelope_fields(fetch.projection))
        return json.dumps(out, default=str)
    # Honest unavailability with its reason — never a fabricated
    # 'not_started' projection (Q-0500). A strategy with no ownership work at
    # all is NOT this branch: keel-api answers that with a real projection
    # whose session_id is null (spec 20 §2.4 N1).
    out.update(_ownership.projection_unavailable_fields(fetch))
    return json.dumps(out, default=str)


# Skills excluded from the listed-profile prompt surface — their bodies
# guide workflows whose tools are not registered on that profile.
#
# A rule, not a rollout switch: ``deploy-and-monitor``'s level 1 off text
# walks into a live deployment (``keel_live_deploy``, the wallet, going live),
# and live trading is app-only on listed hosts, so a listed caller whose level 1
# is off is never served it, through any door. A level 1 caller is served its
# level 1 text (:data:`LISTED_LEVEL1_ADMITTED_SKILLS`) through all three:
# ``keel_help`` (``skill:<name>`` and ``skills``), the MCP prompts and the Skills
# extension. Prompts are registered once for every caller, so the listed
# server registers the admitted skill and :func:`_skill_prompts_fence` drops it
# per request for an off caller (agent-surface-quality F4: until then prompts
# and ``keel_help`` withheld it from every caller while the public index and
# ``skills/list`` served it, so the doors disagreed).
LISTED_EXCLUDED_SKILLS: frozenset[str] = frozenset({"deploy-and-monitor"})

#: Excluded skills whose LEVEL 1 text the listed profile serves (Q-11033):
#: the text is paper and monitoring, and hands real money to the Keel web app
#: through ``keel_app_link`` with no live tool named
#: (``tests/test_skills_level1_edits.py`` holds it to the listed tools and the
#: method-only scan). Only a reader served the level 1 text is admitted: every
#: door reads :func:`listed_excluded_skills` with the caller's own level 1 state
#: (``keel_help``, the prompts' per-request fence, the Skills extension).
LISTED_LEVEL1_ADMITTED_SKILLS: frozenset[str] = frozenset({"deploy-and-monitor"})

#: Skills the listed screens flag admits (screeners L13): served on listed
#: only while ``listed_screens_enabled()``; always on the full profile.
LISTED_SCREEN_SKILLS: frozenset[str] = frozenset({"screen-creation"})


def listed_excluded_skills(*, level1: bool = False) -> frozenset[str]:
    """The skills the listed profile withholds from the CURRENT caller:
    :data:`LISTED_EXCLUDED_SKILLS` (less :data:`LISTED_LEVEL1_ADMITTED_SKILLS`
    for a reader served the level 1 text), plus :data:`LISTED_SCREEN_SKILLS`
    while the screens flag is off for them (read at call time)."""
    from keel.tools.outcomes._toolsets import listed_screens_enabled

    excluded = (
        LISTED_EXCLUDED_SKILLS - LISTED_LEVEL1_ADMITTED_SKILLS if level1 else LISTED_EXCLUDED_SKILLS
    )
    if listed_screens_enabled():
        return excluded
    return excluded | LISTED_SCREEN_SKILLS


def caller_excluded_skills() -> frozenset[str]:
    """The bundled skills withheld from the CURRENT caller on this server: on the listed profile
    :func:`listed_excluded_skills` read with the caller's own level 1 state (bound per request on the hosted
    server; off for an unbound listed read), nothing on the full profile. The one answer ``keel_help`` and the
    prompts' fence share, so ``skills``, ``skill:<name>``, ``prompts/list`` and ``prompts/get`` always agree."""
    from keel.tools.outcomes._toolsets import is_listed_profile, level1_on

    if not is_listed_profile():
        return frozenset()
    return listed_excluded_skills(level1=level1_on())


def _skill_prompts_fence() -> Any:
    from fastmcp.exceptions import NotFoundError
    from fastmcp.server.middleware import Middleware

    class SkillPromptsFence(Middleware):
        """``prompts/list`` without, and ``prompts/get`` refusing, the skills this caller is not served
        (:func:`caller_excluded_skills`). The refusal is fastmcp's own unknown-prompt answer, so a withheld
        skill reads exactly like one that does not exist."""

        async def on_list_prompts(self, context: Any, call_next: Any) -> Any:
            prompts = await call_next(context)
            withheld = caller_excluded_skills()
            if not withheld:
                return prompts
            return [p for p in prompts if getattr(p, "name", None) not in withheld]

        async def on_get_prompt(self, context: Any, call_next: Any) -> Any:
            name = getattr(context.message, "name", None)
            if name in caller_excluded_skills():
                raise NotFoundError(f"Unknown prompt: {name!r}")
            return await call_next(context)

    return SkillPromptsFence()


def _register_skill_prompts(mcp: "FastMCP") -> None:
    """Register each bundled skill as an MCP prompt.

    Per spec §11 (last paragraph): "Hosts that support prompt-pickers
    render it free; everyone else gets NL matching". We use FastMCP's
    `add_prompt` to register one prompt per skill. The prompt name is
    the skill's canonical name; the description is the skill's
    short description; the body lazy-loads via `compose_skill()`.

    A skill that fails to parse fails server startup, loudly, naming the
    skill (`keel.skills._parse` raises ``ValueError``). It used to be caught
    here and the server came up serving NO prompts — a silent fallback
    (`.claude/rules/lessons.md`) that hid a packaging defect behind a
    healthy-looking server whose method layer had vanished (05 R-L2). Every
    bundled skill ships in the wheel and is parsed by the test suite, so a
    parse failure is a build error, never a runtime condition.
    """
    from keel.skills import BUNDLED_SKILLS, compose_skill, list_skills
    from keel.tools.outcomes._toolsets import is_listed_profile

    skills_map = list_skills()

    for name in BUNDLED_SKILLS:
        sk = skills_map[name]
        if is_listed_profile() and name in listed_excluded_skills(level1=True):
            # The listed registration exposes no skill that no caller is served: its guidance would route to tools
            # absent from the surface (spec 01 R3, research/08). A skill only a level 1 caller is served is registered,
            # and _skill_prompts_fence withholds it per request from every other caller.
            continue

        # Closure capture: bind `name` per iteration so each prompt
        # composes its own body.
        def _make_handler(skill_name: str):
            def _handler() -> str:
                # F171 (open list L4-22): the caller's level 1 text, read per prompt call (bound per request on the
                # hosted server), with keel_help skill:<name>'s one rule (keel.skills.served_level1)
                from keel.skills import served_level1
                from keel.tools.outcomes._toolsets import level1_state

                return compose_skill(
                    skill_name, level1=served_level1(skill_name, level1_state().on)
                )

            _handler.__name__ = f"skill_{skill_name.replace('-', '_')}"
            _handler.__doc__ = (
                f"Keel agent skill: {skill_name}. "
                f"Composes frontmatter + reference index + workflow body. "
                f"Trigger: {' '.join(sk.trigger.split())[:200]}"
            )
            return _handler

        # A listed skill served only to a level 1 reader (the fence withholds it from every other caller) is described
        # by its level 1 text: the off description walks into a live deployment the listed surface does not serve, and
        # the Skills extension already describes it that way (render_store -> for_reader).
        described = (
            sk.for_reader(True)
            if is_listed_profile() and name in LISTED_LEVEL1_ADMITTED_SKILLS
            else sk
        )
        mcp.prompt(
            name=name,
            description=_one_line(described.description),
            tags={"keel-skill"},
        )(_make_handler(name))


def _one_line(text: str) -> str:
    return " ".join(text.split())
