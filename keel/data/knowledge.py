"""System knowledge from bundled markdown files.

The wheel carries only the SHARED layer of the corpus (mcp-conversion 05
§3, R-L2): `scripts/build_data.py` vendors the files `LAYERS.yaml` declares
`reference` or `sectioned`, and never anything under a `chat/` directory.
Keel's in-app chat prompt (its always-on set and its in-app companions) is
assembled by chat-api from the monorepo, not from this package — which is
why there is no `load_system_knowledge()` here any more: the chat's
always-on slots include files this wheel deliberately does not ship.
"""

from __future__ import annotations

from keel.data._bundled import MARKDOWN_FILES, read_bundled


def load_section(name: str) -> str:
    """Load a single knowledge section by filename (without .md extension).

    ``name`` may come from a caller (the ``keel://knowledge/{section}``
    resource), so it is only ever a key into the bundled listing, never a
    path (Q-3352, `keel.data._bundled`). An unknown name raises
    ``NotFoundError`` naming the available sections and nothing else.
    """
    return read_bundled(
        "keel.data", "knowledge", name, layout=MARKDOWN_FILES, kind="knowledge section"
    )


#: Sections whose FILE is not what an MCP surface serves. `operating_core.md`
#: also carries Keel's chat opinion layer (`register: opinion`), which no MCP
#: surface serves (agent-surface-cleanup spec 01 §2.1.1, R-5): its served form
#: is the corpus builder's base document.
_BASE_DOCUMENT_SECTIONS = frozenset({"operating_core"})


def active_profile() -> str:
    """The corpus builder's profile name for THIS server (`PROFILE_TAGS` key).

    The same three-way split the instructions use (`keel.mcp.server`):
    listed, else hosted, else local. Both inputs raise on an invalid value
    rather than defaulting to the wider surface.
    """
    from keel.hosting import is_hosted
    from keel.tools.outcomes._toolsets import is_listed_profile

    if is_listed_profile():
        return "listed"
    return "full-hosted" if is_hosted() else "full-local"


def served_section(name: str) -> str:
    """A knowledge section as an MCP surface serves it — the ONE owner for
    both `keel_help topic=<name>` and the `keel://knowledge/{section}`
    resource, so the two cannot disagree about what leaves the process.

    Every section is its file verbatim except `operating_core`, which is
    `assemble.base_document()` (base register only), filtered to the
    sections whose `profiles:` admit this server's profile (mcp-conversion
    05 §3.3). The byte-identity pin between the libs source and the vendored
    FILE stays on `load_operating_core()`.

    In the caller's ``live`` claims text (hip3-markets S00 §3.8; bound per
    request, `_toolsets.served_live_claims`) each section is its file with
    `assemble.LIVE_EDITS` applied, `operating_core` the live base document,
    and `markets` (S06 §5.2.3) is served too. In ``crypto_only`` (every
    unbound caller) all of this is HEAD's, byte for byte.
    """
    from keel.tools.outcomes._toolsets import served_live_claims

    live = served_live_claims()
    if live is not None and name not in _BASE_DOCUMENT_SECTIONS:
        from pipeline_engine.reference.system import assemble

        if name == assemble.MARKETS_TOPIC:
            return assemble.markets_text(live)
        return assemble.phase_text(f"system/{name}.md", load_section(name), live)
    if name in _BASE_DOCUMENT_SECTIONS:
        from keel.tools.outcomes import paper_deploy_loaded
        from keel.tools.outcomes._toolsets import (
            is_listed_profile,
            listed_paper_enabled,
            listed_screens_enabled,
        )
        from pipeline_engine.reference.system import assemble

        # The `paper` section is served only where the tool is loaded (S06
        # §3.11 item 1): a process without keel_paper_deploy names no paper tool.
        # On listed the boundary sentence and the paper row follow the listed
        # flag (§3.4.2); with it off the served document is HEAD's.
        return assemble.base_document(
            profile=active_profile(),
            paper_loaded=paper_deploy_loaded(),
            paper_listed=is_listed_profile() and listed_paper_enabled(),
            screens_listed=is_listed_profile() and listed_screens_enabled(),
            live_claims=live,
        )
    return load_section(name)


def load_operating_core() -> str:
    """The lean, always-on MCP operating core (bundled copy).

    Reads the bundled ``operating_core.md`` — the byte-identical copy that
    ``scripts/build_data.py`` ships from
    ``libs/pipeline_engine/reference/system/operating_core.md``. This is the
    thin-context distillation the MCP server embeds in its ``instructions=``
    string.
    """
    return load_section("operating_core")
