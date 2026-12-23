#!/usr/bin/env python3
"""Surface-routing table consistency gate (spec 07 R7, agent-first-build M6.4).

The canonical routing table lives in ``shared/surface-routing.json``.
Every rendered copy must match it exactly:

* Markdown surfaces carry a generated block between
  ``<!-- surface-routing:begin -->`` / ``<!-- surface-routing:end -->``
  markers — the block must byte-match the canonical render.
* The keel-site TSX surfaces (``/agents`` page + the keel-mcp page)
  must import the canonical JSON (``@shared/surface-routing.json``)
  instead of hand-copying rows — asserted by import grep.

Also enforced here (spec 07 R1/R2 — same one-source rule):

* ``public/.well-known/agents.md`` is byte-identical to
  ``public/AGENTS.md`` (single source, alternate discovery path).
* The generated raw-markdown docs variants (``public/docs/**.md`` +
  ``public/docs.md``) match the deterministic transform of
  ``content/docs/**.mdx`` (see ``generate-docs-md.mjs`` in keel-site).

The AGENT-SURFACE source (agent-surface spec 02 R1/R2) — how an agent
connects to Keel — lives in ``shared/agent-surface.json`` beside the
routing table. The hosted tool COUNT and tool LIST are never stored: they
are read from ``LISTED_PROFILE_TOOLS`` + the outcome registry at
generation time. Its consumers, all rendered by ``--write``:

* ``<!-- tool-inventory:begin -->`` / ``<!-- tool-inventory:end -->`` in
  ``services/keel-site/public/AGENTS.md`` (and its ``.well-known`` byte copy)
  — the WHOLE outcome registry by toolset, hand-maintained until Q-1703;
* ``<!-- agent-surface:begin -->`` / ``<!-- agent-surface:end -->`` marker
  blocks in the two ``AGENTS.md`` files (+ ``.well-known/agents.md``),
  ``public/llms.txt`` and the public-overlay README — byte-matched;
* ``public/.well-known/agent-card.json`` — the WHOLE file;
* ``shared/agent-surface.generated.ts`` and its byte-identical keel-app
  copy ``services/keel-app/src/lib/agent-surface.generated.ts`` — the
  typed module the site pages, the in-app Agents area and (M4) the
  connect box import, so no snippet is ever hand-typed in TSX again.

* ``services/keel-site/public/.well-known/skills/index.json`` — rendered by
  ``build_skills_manifest.render_manifest`` (keel.skills + this source) and
  held whole here: a ``hosted`` block (tool path, served / excluded names)
  and hosted-first install pointers (Q-1467, task 2.8); with it, each
  published site-only skill's served ``.well-known/skills/<name>/SKILL.md``
  (a byte copy of ``services/keel-site/skills/<name>/SKILL.md``), and each
  public-kit skill's (a byte copy of the kit's generated
  ``packages/keel-trade/public-overlay/skills/<name>/SKILL.md``);
* the two generated tool references (``packages/keel-trade/docs/
  tool-reference.md`` + ``content/docs/sdk/tool-reference.mdx``) — rendered
  by ``generate_agent_reference_docs.render_reference`` with a Hosted column
  from ``LISTED_PROFILE_TOOLS``, held whole here (task 2.8);
* ``services/keel-site/content/docs/agents/setup.mdx`` — the WHOLE docs
  setup page (the page ``MCP_DOCS_URL`` points at), rendered from the
  same source; its raw ``public/docs/agents/setup.md`` variant is held
  by the docs-md arm below.

* the agent briefing (``public/agent-briefing.md``, the file keel-site's
  middleware serves byte-identically as ``/agents.md`` and to
  ``Accept: text/markdown`` / pure-fetcher requests on ``/``, ``/agents``
  and ``/agents/*`` — spec 02 R4 as amended, task 2.4): second person,
  Railway's order (what Keel is → how to connect → what you can do, by
  tool group → the handoff → docs).

Run from the repo root:

    python packages/keel-trade/keel-sdk/scripts/check_surface_routing.py
    python packages/keel-trade/keel-sdk/scripts/check_surface_routing.py --write

``--write`` regenerates every marker block, the agent card and the TS
module in place (it never touches the TSX pages — they import the
generated module / the JSON directly).

CI: tests/test_surface_routing.py wraps this checker, so it runs in the
SDK test lane (sdk-test.yml + graph-selected test.yml targets). This is a
monorepo-only build/test utility — REPO_ROOT walks up from scripts/ into
the larger checkout, so its hardcoded paths only resolve inside the
monorepo. It is bundled into the public mirror as an inert file (matched
by the scripts/*.py allowlist entry, like its build-utility peers); it is
NOT on the sync rm list, so unlike check_agent_surface_docs.py it is not
stripped. Missing paths are reported as errors, not skipped — a renamed
render target must fail loudly.
"""

from __future__ import annotations

import ast
import base64
import importlib.util
import json
import re
import sys
import urllib.parse
from datetime import date, datetime
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent
SDK_ROOT = SCRIPT_DIR.parent
REPO_ROOT = SDK_ROOT.parent.parent.parent

CANONICAL_PATH = REPO_ROOT / "shared" / "surface-routing.json"

BEGIN_MARKER = "<!-- surface-routing:begin -->"
END_MARKER = "<!-- surface-routing:end -->"

# Markdown render targets — each must contain exactly one marker block.
MARKDOWN_TARGETS = [
    "services/keel-site/public/AGENTS.md",
    "services/keel-site/public/.well-known/agents.md",
    "packages/keel-trade/public-overlay/README.md",
    "packages/keel-trade/keel-sdk/AGENTS.md",
]

# TSX consumers of the surface source (numbers, tool names, copy law).
TSX_TARGETS = [
    "services/keel-site/src/app/agents/page.tsx",
    "services/keel-site/src/app/keel-mcp/page.tsx",
]
# No page renders the canonical routing table (AS-22 as amended 2026-09-17,
# Q-1487): the ConnectBox is every page's answer to spec 07 R7's "one
# recommended path", and the table stays in the agent-facing markdown targets
# above, where an agent reads it. TSX_TARGETS remain number consumers.

# keel-app cannot import @shared (shared/README.md), so its Agents area keeps
# a hand-copied ROUTING_TABLE; it is held to the canonical rows by value.
KEEL_APP_ROUTING_TABLE = "services/keel-app/src/lib/agent-surface.ts"
_KEEL_APP_ROW_RE = re.compile(
    r'audience:\s*"(?P<audience>[^"]*)",\s*defaultPath:\s*"(?P<default_path>[^"]*)",'
    r'\s*alsoWorks:\s*"(?P<also_works>[^"]*)",'
)

# Single-source rule for the agents instruction files (spec 07 R1).
AGENTS_MD = "services/keel-site/public/AGENTS.md"
WELL_KNOWN_AGENTS_MD = "services/keel-site/public/.well-known/agents.md"

# Raw-markdown docs variants (spec 07 R2). public/docs/**.md is emitted
# by services/keel-site/scripts/generate-docs-md.mjs; the transform is
# re-implemented here (deterministically) so drift fails CI.
DOCS_CONTENT_DIR = "services/keel-site/content/docs"
DOCS_MD_PUBLIC_DIR = "services/keel-site/public/docs"
DOCS_MD_ROOT_FILE = "services/keel-site/public/docs.md"
# Docs sections whose Markdown is served by a route, not a static variant: the
# Indicators API docs are thin MDX shells over prose that the site renders from
# its catalog, and their Markdown is /indicators/llms-full.txt (spec 01 §8).
# KEEP IN SYNC with NO_STATIC_VARIANT in generate-docs-md.mjs.
DOCS_MD_NO_STATIC_VARIANT = ("indicators-api",)


AGENT_SURFACE_PATH = REPO_ROOT / "shared" / "agent-surface.json"

AS_BEGIN_MARKER = "<!-- agent-surface:begin -->"
AS_END_MARKER = "<!-- agent-surface:end -->"

# Agent-surface marker-block targets: (repo-relative path, block flavour).
# ``full`` carries the per-client rows AND the hosted tool list; ``short``
# is the one-paragraph form for a README bullet; ``llms`` is one llms.txt
# resource line. .well-known/agents.md is a byte copy of AGENTS.md, so it
# is rendered ``full`` and additionally held identical below.
AGENT_SURFACE_MARKDOWN_TARGETS: list[tuple[str, str]] = [
    ("services/keel-site/public/AGENTS.md", "full"),
    ("services/keel-site/public/.well-known/agents.md", "full"),
    ("packages/keel-trade/keel-sdk/AGENTS.md", "short"),
    # The public front door carries the per-client quick starts: it is where
    # an AI assistant sends a reader who has no Keel account yet (Q-1649).
    ("packages/keel-trade/public-overlay/README.md", "clients"),
    ("services/keel-site/public/llms.txt", "llms"),
]

# The other agent hosts (J7, 2026-12-17; level-4-connect/OTHER-HOSTS-2026-12-17.md):
# every client the AS-11 hero rows do not already name in a target's own
# block — Devin Desktop, VS Code and the hosts the founder asked to prepare
# for (Hermes, OpenClaw "and anything like that") — grouped by how each
# reaches Keel. Its own marker pair, because each target already carries (or,
# for the hand-written agent-setup.md, could carry) one agent-surface block.
AH_BEGIN_MARKER = "<!-- agent-hosts:begin -->"
AH_END_MARKER = "<!-- agent-hosts:end -->"
AGENT_HOSTS_TARGETS: list[str] = [
    "packages/keel-trade/keel-sdk/AGENTS.md",
    "packages/keel-trade/docs/agent-setup.md",
]
#: The hero rows a reader of those files already has from the surrounding text.
AGENT_HOSTS_EXCLUDED = frozenset({"claude", "chatgpt", "claude-code", "cursor", "codex", "other"})

# ── The FULL local tool inventory (Q-1703) ─────────────────────────────
#
# `agent-surface` renders the HOSTED profile (LISTED_PROFILE_TOOLS). The
# public AGENTS.md also publishes the WHOLE registry — every tool the local
# package registers, by toolset, with the local-only ones marked — and until
# 2026-09-22 that section was typed by hand. It drifted: five tools
# (`keel_accounts_safety`, `keel_deployments_list`, `keel_live_quality`,
# `keel_live_receipt`, `keel_live_update`) had been registered for months and
# were named nowhere in it, and two write tools were filed under "read-only".
# The omission arm below could not see any of it — it only asks whether the
# HOSTED names are present. So the section is generated from the registry
# like every other published tool list.
TOOL_INVENTORY_BEGIN_MARKER = "<!-- tool-inventory:begin -->"
TOOL_INVENTORY_END_MARKER = "<!-- tool-inventory:end -->"

# Only the public AGENTS.md carries it. `.well-known/agents.md` is a byte
# copy of that file and is synced from it (check_agent_surface below), so it
# must not be patched independently.
TOOL_INVENTORY_TARGETS: list[str] = ["services/keel-site/public/AGENTS.md"]

# Registry order for the inventory: the load order an operator reasons about
# (`always` first, the opt-in `live-write` last). Every toolset a tool can
# carry must appear here — `registry_tools()` refuses to render one it does
# not know rather than dropping it silently.
_INVENTORY_TOOLSET_ORDER: tuple[str, ...] = (
    "always",
    "read-only",
    "backtest",
    "share",
    "live-read",
    # paper-trading-v2 S06 §3.3: the paper toolset rides the default set
    # (released by PT2-91).
    "paper",
    "live-write",
    "live",
)

#: Heading + gate sentence per toolset, in `_INVENTORY_TOOLSET_ORDER`.
_INVENTORY_TOOLSET_HEADINGS: dict[str, str] = {
    "always": "Always loaded",
    "read-only": "Read-only and research (`read-only`)",
    "backtest": "Compose, backtest and iterate (`backtest`)",
    "share": "Share (`share`)",
    "live-read": "Live read (`live-read`, loaded by default)",
    "paper": "Paper trading, simulated (`paper`, loaded by default)",
    "live-write": (
        "Live write (`live-write`, opt-in with "
        "`KEEL_TOOLSETS=always,read-only,backtest,share,live-read,paper,live-write`)"
    ),
    "live": "Live (`live`)",
}

TOOL_INVENTORY_NOTE = (
    "GENERATED from the outcome registry (keel.tools.outcomes.OUTCOMES) — add a tool there,\n"
    "     then run python packages/keel-trade/keel-sdk/scripts/check_surface_routing.py --write"
)

# Whole-file targets.
AGENT_CARD_TARGET = "services/keel-site/public/.well-known/agent-card.json"
DOCS_SETUP_PAGE_TARGET = "services/keel-site/content/docs/agents/setup.mdx"
DOCS_SETUP_PAGE_MD = "services/keel-site/public/docs/agents/setup.md"
SKILLS_INDEX_TARGET = "services/keel-site/public/.well-known/skills/index.json"
# The briefing file is named by the source (briefing.file) so the middleware,
# the generator and the checker agree on one path.
BRIEFING_TARGET_KEY = "file"
TOOL_REFERENCE_TARGETS: list[tuple[str, bool]] = [
    ("packages/keel-trade/docs/tool-reference.md", False),
    ("services/keel-site/content/docs/sdk/tool-reference.mdx", True),
]
# Site pages that state counts in prose; the numbers arm reads them so a
# typed integer cannot survive there either (Q-1468).
# /mcp-hyperliquid and /claude-hyperliquid were deleted and 301'd
# (seo-growth-engine D-6, 2026-10-14).
NUMBER_PAGE_CONSUMERS: list[str] = [
    "services/keel-site/src/app/chatgpt-hyperliquid/page.tsx",
    # /how-it-works renders COMPONENT_COUNT; its static twin states it (Q-3122).
    "services/keel-site/src/app/how-it-works/page.tsx",
    "services/keel-site/public/how-it-works.md",
]
# Every keel-site page source and public text file, read for the COMPONENT
# noun only (Q-3122). The list above names pages that adopted the generated
# module; a page that TYPES a count is exactly the page no such list names
# (/how-it-works said 218, two quant pages 199, the getting-started doc 182,
# against 251), so the component count is checked by walking the site.
SITE_COMPONENT_SCAN_ROOTS: tuple[str, ...] = (
    "services/keel-site/src/app",
    "services/keel-site/src/components",
    "services/keel-site/src/content",
    "services/keel-site/content",
    "services/keel-site/public",
)
SITE_COMPONENT_SCAN_SUFFIXES: tuple[str, ...] = (".tsx", ".ts", ".md", ".mdx", ".txt")
TS_MODULE_TARGETS = [
    "shared/agent-surface.generated.ts",
    # keel-app has no @shared alias (shared/README.md: different design
    # language, kept insulated), so it gets a byte-identical copy — the
    # same pattern as the pipeline_engine validator tables.
    "services/keel-app/src/lib/agent-surface.generated.ts",
]

# The copy law, exported for the two TS rendered-text scans (agent-surface
# task 2.6): keel-app's consent-route test and keel-site's agent-pages test
# import this JSON instead of re-typing FORBIDDEN_TEXT_RE. Rendered by
# ``--write`` from the regex lifted out of scan_listing_copy.py (never a
# second copy of the rule) and byte-checked like every other consumer, so a
# scanner change that is not regenerated reds CI here.
COPY_LAW_JSON_TARGET = "shared/copy-law.json"

# Order in which hosted tools are listed everywhere: toolset, then name.
_TOOLSET_ORDER = ("always", "read-only", "backtest", "share", "live-read", "paper")

# Client ids in the fixed AS-11 order — the source must list exactly these,
# in this order, so every consumer shows the same strip.
CLIENT_ORDER = (
    "claude",
    "chatgpt",
    "claude-code",
    "cursor",
    "codex",
    "windsurf",
    "vscode",
    # J7 (2026-12-17): the other agent hosts, hosted sign-in first, then the
    # ones that run the local server with an API key; `other` stays last.
    "hermes",
    "goose",
    "zed",
    "antigravity",
    "openclaw",
    "gemini-cli",
    "cline",
    "librechat",
    "other",
)
# Optional clients (AS-20 #13): rendered on the guide and in the briefing, not
# the hero strip, until research/client-matrix.md has a verified row.
OPTIONAL_CLIENT_IDS = frozenset(
    {
        "vscode",
        "hermes",
        "goose",
        "zed",
        "antigravity",
        "openclaw",
        "gemini-cli",
        "cline",
        "librechat",
    }
)
# How a row reaches Keel (J7): the hosted URL and its browser sign-in, or the
# local server (`keel mcp serve`) with KEEL_API_KEY in the host's environment.
CLIENT_AUTHS = ("oauth", "api_key")
#: What an `api_key` row's snippet must carry: the local server, and a place for the key.
_LOCAL_SERVER_RE = re.compile(r"\bkeel\b.*\bmcp\b.*\bserve\b", re.DOTALL)
_KEY_PLACE_RE = re.compile(r"<your-api-key>|\$\{KEEL_API_KEY\}")

# Every hosted tool belongs to exactly one group (spec 02 R1 delta): the
# briefing and the /agents table render by group. A listed tool without a
# group is an error at generation — a new tool must be placed, never guessed.
TOOL_GROUP_ORDER = ("start", "discover", "build", "test", "read", "share", "help")
TOOL_GROUPS: dict[str, str] = {
    "keel_account_status": "start",
    "keel_connection_check": "start",
    "keel_components_search": "discover",
    "keel_components_get_many": "discover",
    "keel_components_get": "discover",
    "keel_library_list": "discover",
    "keel_library_get": "discover",
    "keel_strategy_compose": "build",
    "keel_strategy_fork": "build",
    # joined the listed profile 2026-09-23 (agent-surface-cleanup spec 03
    # §2.4): a forward commit that deletes nothing.
    "keel_strategy_restore": "build",
    "keel_library_fork": "build",
    "keel_strategy_notes_add": "build",
    "keel_backtest_run": "test",
    "keel_backtest_watch": "test",
    "keel_backtest_summarize": "test",
    # joined the listed profile 2026-09-22 (decision #19): several runs
    # render together through one comparison instead of N summaries.
    "keel_backtest_compare": "test",
    # joined the listed profile 2026-09-23 (Q-1893): one run's positions,
    # a summary by default and one page per asset/window scope.
    "keel_backtest_positions": "test",
    "keel_strategy_search": "read",
    "keel_strategy_get": "read",
    "keel_strategy_history": "read",
    "keel_strategy_diff": "read",
    "keel_strategy_notes_read": "read",
    "keel_strategy_readiness": "read",
    "keel_plan_usage": "read",
    "keel_live_monitor": "read",
    "keel_share_create": "share",
    "keel_app_link": "share",
    "keel_help": "help",
    "keel_feedback": "help",
    # The screen tools (LISTED_SCREEN_TOOLS): hosted only while prod's
    # KEEL_LISTED_SCREENS_HOSTS serves screens to every host (screeners L13).
    "keel_screener_list": "discover",
    "keel_screener_view_set": "build",
    "keel_screener_run": "test",
    "keel_screener_view": "read",
    # The paper tools (LISTED_PAPER_TOOLS): hosted only while prod's
    # KEEL_LISTED_PAPER_HOSTS serves paper to every host (Q-9838). A paper
    # run is the forward test of a saved strategy, beside its backtests.
    "keel_paper_deploy": "test",
    "keel_paper_control": "test",
    # The research tools (LISTED_RESEARCH_TOOLS) and the level 1 tools (LISTED_LEVEL1_TOOLS): hosted to every caller
    # while keel-api's registry defaults serve Research and level 1 to every org (QD-117; agent-surface-quality D6).
    "keel_research_plan": "test",
    "keel_research_run": "test",
    "keel_research_get": "read",
    "keel_backtest_cancel": "test",
    "keel_find": "read",
    "keel_record": "build",
    "keel_shares_list": "share",
    # One catalog indicator across markets (agentic-finance spec 04 A), beside the other reads.
    "keel_indicator_screen": "read",
}

# vendor_doc.checked older than this is a checker WARNING naming the URL —
# the vendor menu paths moved twice in 2026 (Q-1466).
VENDOR_DOC_MAX_AGE_DAYS = 90

# Library entries whose headline metrics are computed into NUMBERS.
LIBRARY_NUMBER_SLUGS = ("funding-carry",)
STRATEGY_LIBRARY_MANIFEST = "libs/strategy_library/data/manifest.json"
COMPONENT_REGISTRY = "packages/keel-trade/keel-sdk/keel/data/registry.json"

GENERATED_NOTE = (
    "GENERATED from shared/agent-surface.json + LISTED_PROFILE_TOOLS — edit there, then run\n"
    "     python packages/keel-trade/keel-sdk/scripts/check_surface_routing.py --write"
)

# ── The drift gate (spec 02 R3; fixes Q-0997, closes Q-1451) ─────────────
#
# Three arms, all assertions (never written by --write):
#
# 1. COUNT — every consumer's hosted-count statements (generated OR
#    hand-typed) equal len(LISTED_PROFILE_TOOLS), and every consumer carries
#    at least one, so a file the patterns cannot see cannot pass by silence.
# 2. OMISSION — the consumers that ALSO keep a hand-maintained tool list
#    must name every hosted tool OUTSIDE the generated block: Q-0997's
#    defect was AGENTS.md losing five tools while the docs checker flagged
#    only unknown names. Byte-matching the block cannot see that.
# 3. COPY LAW — every published string in the source and every rendered
#    consumer passes the listing copy scan (research/08 rules, imported from
#    scan_listing_copy.py so listing copy, tool copy and agent-surface copy
#    are ONE law). The spec-07 routing TABLE (surface-routing.json) is under
#    the same arm: its rows render into the same files (Q-1463), so a row
#    saying "go live" would ship in AGENTS.md and the PyPI readme however
#    clean agent-surface.json is.
#
# Every phrasing the repo uses for the hosted count, normalised over
# collapsed whitespace with markdown emphasis stripped (Q-1451: a line wrap
# or **bold** hid a wrong number from a correct pattern).
HOSTED_COUNT_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\b(?P<count>\d+)-tool(?: listed)? research/backtest/read surface"),
    re.compile(r"research/backtest/read surface \((?P<count>\d+) tools\)"),
    re.compile(r"\b(?P<count>\d+) research/backtest/read tools\b"),
    re.compile(r"\bHosted tools \((?P<count>\d+)\)"),
    re.compile(r'"hosted_tool_count": (?P<count>\d+)\b'),
    re.compile(r"\bTOOL_COUNT = (?P<count>\d+)\b"),
    re.compile(r"\((?P<count>\d+) tools, fail-closed\)"),
]

# mcp-server's per-environment values: MCP_DOCS_URL must be the source's
# setup page (the URL the 401's resource_documentation points a client at)
# and MCP_RESOURCE_URL + the endpoint path must be the source's endpoint for
# that environment (settings.py appends MCP_ENDPOINT_PATH to it).
HELM_VALUES: list[str] = [
    "infrastructure/helm/mcp-server/values-dev.yaml",
    "infrastructure/helm/mcp-server/values-prod.yaml",
]
HELM_ENV_OF: dict[str, str] = {
    "infrastructure/helm/mcp-server/values-dev.yaml": "staging",
    "infrastructure/helm/mcp-server/values-prod.yaml": "hosted",
}
MCP_ENDPOINT_PATH = "/mcp"

# Consumers whose hosted-count statements the gate reads. Every agent-surface
# render target is here; a target with ZERO statements is an error (the gate
# refuses to be vacuous for it).
COUNT_CONSUMERS: list[str] = [
    "services/keel-site/public/AGENTS.md",
    "services/keel-site/public/.well-known/agents.md",
    "packages/keel-trade/keel-sdk/AGENTS.md",
    "packages/keel-trade/public-overlay/README.md",
    "services/keel-site/public/llms.txt",
    AGENT_CARD_TARGET,
    *TS_MODULE_TARGETS,
    DOCS_SETUP_PAGE_TARGET,
    # the briefing states the hosted count once (task 2.4)
    "services/keel-site/public/agent-briefing.md",
    # Q-1451's four: the consumers check_agent_surface_docs.py cannot scan
    # (its DOC_SUFFIXES and validators are for prose files). They state the
    # hosted count in a `$comment`, a docstring and two helm comments; the
    # count arm reads them here, so they are hand-maintained but no longer
    # ungated.
    "shared/surface-routing.json",
    "services/keel-app/src/lib/agent-surface.ts",
    *HELM_VALUES,
]

# Consumers that keep a HAND-MAINTAINED tool list beside the generated block
# (the "Current MCP Tool Names" sections). The omission arm reads them with
# the generated blocks removed.
#
# The two public AGENTS.md files left this list on 2026-09-22 (Q-1703): their
# inventory is now the generated `tool-inventory` block, held byte-exact by
# `_check_markdown_target`, which is a strictly stronger guard than "every
# hosted name appears somewhere" — it catches an EXTRA or MISPLACED tool too,
# and it covers the 19 non-hosted tools the omission arm never looked at. They
# are kept in COUNT_CONSUMERS: the count statements there are still prose.
HAND_TOOL_LIST_CONSUMERS: list[str] = [
    "packages/keel-trade/keel-sdk/AGENTS.md",
]

COPY_SCANNER_PATH = REPO_ROOT / "projects/fable/agent-first-build/submission/scan_listing_copy.py"

#: The agent-surface block kinds the copy law reads (arm 3). Not `full` or `short`: those render only into AGENTS.md
#: files, which carry no hosted-copy ban (agent-surface-quality spec 01 §4 R item 3, 2026-12-21). AS-14 (the live
#: boundary stated once, as the handoff) still reads them: it is a rule about saying the boundary once, not a word ban.
COPY_LAW_BLOCK_KINDS: tuple[str, ...] = ("clients", "llms")
#: The block kinds rendered only into AGENTS.md files.
AGENTS_MD_BLOCK_KINDS: tuple[str, ...] = ("full", "short")


# ── The numbers arm (spec 02 R1 delta; Q-1468) ──────────────────────────
#
# Any integer printed before "tool", "skill", "component" or "topic" in a
# consumer must be one of the computed NUMBERS for that noun. A number the
# generator did not compute is a typed number, and typed numbers drift.
NUMBER_NOUNS: dict[str, tuple[str, ...]] = {
    "tool": ("tool_count", "tools_registry", "tools_local_default", "tools_live_write"),
    "skill": ("skills_hosted", "skills_bundled"),
    "component": ("component_count",),
    "topic": ("knowledge_topics", "help_topics"),
}
_NUMBER_BEFORE_NOUN_RE = re.compile(
    r"\b(?P<n>\d+)(?:-| )(?:[A-Za-z/-]+ ){0,3}?(?P<noun>tools?|skills?|components?|topics?)\b",
    re.IGNORECASE,
)


def number_errors(
    rel: str, text: str, numbers: dict, nouns: dict[str, tuple[str, ...]] = NUMBER_NOUNS
) -> list[str]:
    """Integers before tool/skill/component/topic that are not computed numbers.

    ``nouns`` narrows the arm (the site-wide component arm passes only
    ``component``); a noun outside it is not judged."""
    errors: list[str] = []
    normalized = _normalize_for_count_scan(text)
    for m in _NUMBER_BEFORE_NOUN_RE.finditer(normalized):
        noun = m.group("noun").lower().rstrip("s")
        if noun not in nouns:
            continue
        allowed = {numbers[k] for k in nouns[noun]}
        value = int(m.group("n"))
        if value not in allowed:
            errors.append(
                f"{rel}: typed number {value!r} before {noun!r} ({m.group(0)!r}) is not a computed "
                f"NUMBERS value ({sorted(allowed)}); read it from NUMBERS / the generated module"
            )
    return errors


def site_component_consumers() -> list[str]:
    """Every keel-site page source and public text file (tests excluded) that
    the component arm reads. A missing root raises: an arm that walked
    nothing would pass vacuously."""
    out: list[str] = []
    for root in SITE_COMPONENT_SCAN_ROOTS:
        base = REPO_ROOT / root
        if not base.is_dir():
            raise RuntimeError(f"site component scan root missing: {root}")
        for path in sorted(base.rglob("*")):
            if not path.is_file() or path.suffix not in SITE_COMPONENT_SCAN_SUFFIXES:
                continue
            rel = path.relative_to(REPO_ROOT).as_posix()
            if "/__tests__/" in rel or "/node_modules/" in rel or ".test." in path.name:
                continue
            out.append(rel)
    return out


def site_component_errors(numbers: dict) -> list[str]:
    """The component arm over the whole site (Q-3122)."""
    only = {"component": NUMBER_NOUNS["component"]}
    errors: list[str] = []
    for rel in site_component_consumers():
        text = (REPO_ROOT / rel).read_text(encoding="utf-8", errors="replace")
        errors.extend(number_errors(rel, text, numbers, only))
    return errors


def number_consumers() -> list[str]:
    return [
        *COUNT_CONSUMERS,
        SKILLS_INDEX_TARGET,
        *(rel for rel, _ in TOOL_REFERENCE_TARGETS),
        *TSX_TARGETS,
        *NUMBER_PAGE_CONSUMERS,
    ]


#: The hosted connector's prod values: the one place the listed flag is set
#: (paper-trading-v2 S06 §3.4.2, §3.11 item 4).
MCP_PROD_VALUES = "infrastructure/helm/mcp-server/values-prod.yaml"


def _prod_env_entry(values: dict, name: str) -> str | None:
    """The one ``env`` entry ``name`` sets in the prod values, or ``None``.

    Set twice raises: the chart would render one of the two, and a count must
    not guess which.
    """
    env = values.get("env") or []
    entries = [e for e in env if isinstance(e, dict) and e.get("name") == name]
    if not entries:
        return None
    if len(entries) > 1:
        raise RuntimeError(f"{MCP_PROD_VALUES} sets {name} {len(entries)} times")
    return str(entries[0].get("value", ""))


def prod_listed_paper_all_hosts() -> bool:
    """Whether prod's hosted connector serves the paper tools to EVERY host (Q-9838).

    Read from the mcp-server prod values, never from the shell, and parsed
    exactly as the server parses its own environment
    (``_toolsets.listed_paper_hosts()``): ``KEEL_LISTED_PAPER_HOSTS`` is a
    comma list of host keys (``LISTED_HOSTS``) or ``all``; unset or empty is
    off for every host; any other entry raises. The deprecated
    ``KEEL_LISTED_PAPER`` alias means ``all`` when ``1``/``true``, nothing
    when unset/``0``/``false``, and raises on anything else. A non-empty value
    while the paper SDK is held raises, as the server refuses it. Only ``all``
    changes a published count: a per-host value serves paper to some callers
    and not others, and the public numbers describe what every caller is
    served (the same rule as :func:`prod_listed_screens_all_hosts`).
    """
    import yaml

    if str(SDK_ROOT) not in sys.path:
        sys.path.insert(0, str(SDK_ROOT))
    from keel.tools.outcomes._toolsets import (
        LISTED_HOSTS,
        LISTED_PAPER_ENV,
        LISTED_PAPER_HOSTS_ENV,
        PAPER_SDK_RELEASED,
    )

    values = yaml.safe_load((REPO_ROOT / MCP_PROD_VALUES).read_text(encoding="utf-8")) or {}
    raw = _prod_env_entry(values, LISTED_PAPER_HOSTS_ENV) or ""
    parts = {p.strip().lower() for p in raw.split(",") if p.strip()}
    if parts - {*LISTED_HOSTS, "all"}:
        raise ValueError(f"{MCP_PROD_VALUES}: invalid {LISTED_PAPER_HOSTS_ENV}={raw!r}")
    legacy = (_prod_env_entry(values, LISTED_PAPER_ENV) or "").strip().lower()
    if legacy in ("1", "true"):
        parts.add("all")
    elif legacy not in ("", "0", "false"):
        raise ValueError(f"{MCP_PROD_VALUES}: invalid {LISTED_PAPER_ENV}={legacy!r}")
    if parts and not PAPER_SDK_RELEASED:
        raise ValueError(
            f"{MCP_PROD_VALUES} lists paper ({sorted(parts)!r}) while PAPER_SDK_RELEASED is False"
        )
    return "all" in parts


def prod_listed_paper_enabled() -> bool:
    """R9's name (Q-9815) for :func:`prod_listed_paper_all_hosts` (Q-9838): the two lanes fixed the same count, and
    the one reader is origin/main's; R9's callers and tests read it by this name (merged at INT9)."""
    return prod_listed_paper_all_hosts()


def prod_listed_screens_all_hosts() -> bool:
    """Whether prod's hosted connector serves screens to EVERY host (L13).

    Read from the ``KEEL_LISTED_SCREENS_HOSTS`` entry of the mcp-server prod
    values, never from the shell. Only ``all`` changes a published count: a
    per-host value serves screens to some callers and not others, and the
    public numbers describe what every caller is served. Unknown host keys
    raise, the same rule as ``listed_screens_hosts()``.
    """
    import yaml
    from keel.tools.outcomes._toolsets import LISTED_HOSTS

    values = yaml.safe_load((REPO_ROOT / MCP_PROD_VALUES).read_text(encoding="utf-8")) or {}
    raw = _prod_env_entry(values, "KEEL_LISTED_SCREENS_HOSTS")
    if raw is None:
        return False
    parts = {p.strip().lower() for p in raw.split(",") if p.strip()}
    if parts - {*LISTED_HOSTS, "all"}:
        raise ValueError(f"{MCP_PROD_VALUES}: invalid KEEL_LISTED_SCREENS_HOSTS={parts!r}")
    return "all" in parts


def today_outcomes() -> dict:
    """The outcome registry as production serves it: every registered tool while level 1 is served to every org
    (:func:`level1_every_org`), else every tool except those that declare level 1
    (``_toolsets.level1_declaration``).

    Level 1 (quant-direction-and-plans, handoffs/D1.md §9): a level 1 tool exists only while its caller's ``/v1/me``
    block lists it. While production served it dark no public page, count or inventory named one. It has been on for
    every org since 2026-12-17 (release-v1.220, QD-117), so the public pages describe what production serves
    (agent-surface-quality, coordinator ruling on lane D6: Option A). Every generator that reads the tool surface reads
    it here (this script, ``generate_agent_reference_docs.py``, ``check_agent_surface_docs.py``), and every one that
    prints a schema reads it through :func:`served_input_schema`.
    """
    if str(SDK_ROOT) not in sys.path:
        sys.path.insert(0, str(SDK_ROOT))
    from keel.tools.outcomes import OUTCOMES, _bootstrap
    from keel.tools.outcomes._toolsets import level1_declaration

    _bootstrap()
    if level1_every_org():
        today = dict(OUTCOMES)
    else:
        today = {name: tool for name, tool in OUTCOMES.items() if level1_declaration(name) is None}
    if not today:
        raise RuntimeError("the outcome registry is empty — _bootstrap() registered nothing")
    return today


def served_input_schema(schema: dict) -> dict:
    """``schema`` as production serves it: whole while level 1 is served to every org, else without its level 1
    inputs (``_base.without_level1_inputs``). The one rule the generators that print a schema share."""
    if level1_every_org():
        return schema
    from keel.tools.outcomes._base import without_level1_inputs

    return without_level1_inputs(schema)


def help_topic_count() -> int:
    """How many topics ``keel_help`` lists, for the caller every number here describes, bound here and never read
    from the shell (F151, open list L4-28; Q-9839): level 1 off, xyz off, Research served and the full profile.
    Unbound it counted the local caller's cached ``/v1/me`` (38, 39 and 40 were all committed) and, on a listed
    shell, the listed profile's index."""
    import os

    from keel.tools.outcomes import help as help_tool
    from keel.tools.outcomes._toolsets import (
        LEVEL1_OFF,
        level1_context,
        research_served_context,
        xyz_active_context,
    )

    profile = os.environ.pop("KEEL_SERVER_PROFILE", None)
    try:
        with level1_context(LEVEL1_OFF), research_served_context(True), xyz_active_context(False):
            return len(help_tool._list_bundled_topics())
    finally:
        if profile is not None:
            os.environ["KEEL_SERVER_PROFILE"] = profile


def compute_numbers() -> dict:
    """Every number a consumer may print, computed from the live sources."""
    if str(SDK_ROOT) not in sys.path:
        sys.path.insert(0, str(SDK_ROOT))
    from keel.skills import BUNDLED_SKILLS
    from keel.tools.outcomes import _bootstrap
    from keel.tools.outcomes._toolsets import (
        is_tool_loaded,
    )

    _bootstrap()
    # The local default set, read from its one owner (S06 §3.3): a hand copy
    # here moved nothing when `paper` joined the default set. Read at call
    # time, so a held SDK counts HEAD's tools and a released one the paper
    # tools too.
    from keel.tools.outcomes._toolsets import _DEFAULT_TOOLSETS as local_default

    components = json.loads((REPO_ROOT / COMPONENT_REGISTRY).read_text())["components"]
    if isinstance(components, dict):
        components = list(components.values())
    manifest = json.loads((REPO_ROOT / STRATEGY_LIBRARY_MANIFEST).read_text())
    library: dict[str, dict] = {}
    for entry in manifest["entries"]:
        if entry["slug"] in LIBRARY_NUMBER_SLUGS:
            h = entry["headline"]
            library[entry["slug"]] = {
                "sharpe": round(float(h["sharpe"]), 2),
                "return_pct": round(float(h["total_return_pct"]), 1),
                "max_dd_pct": round(float(h["max_drawdown_pct"]), 1),
                "trade_count": int(h["trades"]),
            }
    missing = sorted(set(LIBRARY_NUMBER_SLUGS) - set(library))
    if missing:
        raise RuntimeError(f"strategy-library manifest has no entry for {missing}")
    knowledge = sorted(p.stem for p in (SDK_ROOT / "keel" / "data" / "knowledge").glob("*.md"))
    if not knowledge:
        raise RuntimeError("keel/data/knowledge is empty — run build_data.py")
    # Agent-surface-quality D6: the skills every hosted caller is served, from the index's one owner (it said 7, prod
    # served 9).
    hosted_skills, _withheld = _load_sibling("build_skills_manifest").hosted_skill_split()
    # Level 1: every number is the surface production serves (today_outcomes).
    today = today_outcomes()
    # The help index filters per caller (level 1's `preferences`, Research's
    # topics, xyz's `markets`), and unbound each asks the local caller's own
    # /v1/me: whoever ran --write. Bound here to the published surface, so the
    # count never depends on who generated it (Q-9839).
    help_topics = help_topic_count()
    return {
        # The hosted connector's served count, from the one owner of the
        # hosted set (hosted_tool_names): the listed profile, plus the paper
        # and screen tools while prod serves each to every host (Q-9838).
        "tool_count": len(hosted_tool_names()),
        "tools_registry": len(today),
        "tools_local_default": sum(
            1
            for t in today.values()
            if is_tool_loaded(t.toolset, local_default, cli_only=t.cli_only)
        ),
        "tools_live_write": sum(1 for t in today.values() if t.toolset == "live-write"),
        "skills_hosted": len(hosted_skills),
        "skills_bundled": len(BUNDLED_SKILLS),
        "knowledge_topics": len(knowledge),
        "help_topics": help_topics,
        "component_count": sum(1 for c in components if c.get("status") == "active"),
        "library": library,
    }


def tool_group(name: str) -> str:
    try:
        return TOOL_GROUPS[name]
    except KeyError:
        raise RuntimeError(
            f"hosted tool {name!r} has no entry in TOOL_GROUPS — place it in one of "
            f"{TOOL_GROUP_ORDER} (check_surface_routing.py)"
        ) from None


def vendor_doc_errors(data: dict) -> list[str]:
    """Every client but `other` must say where its instructions were verified."""
    errors: list[str] = []
    for client in data["clients"]:
        doc = client.get("vendor_doc")
        if client["id"] == "other":
            continue
        if not doc or not doc.get("url") or not doc.get("checked"):
            errors.append(f"shared/agent-surface.json: clients[{client['id']}] has no vendor_doc")
            continue
        try:
            datetime.strptime(doc["checked"], "%Y-%m-%d")
        except ValueError:
            errors.append(
                f"shared/agent-surface.json: clients[{client['id']}] vendor_doc.checked "
                f"{doc['checked']!r} is not YYYY-MM-DD"
            )
    return errors


def vendor_doc_warnings(data: dict, today: date | None = None) -> list[str]:
    """Clients whose vendor_doc.checked is older than VENDOR_DOC_MAX_AGE_DAYS."""
    today = today or date.today()
    warnings: list[str] = []
    for client in data["clients"]:
        for doc in (
            client.get("vendor_doc"),
            (client.get("deep_link") or {}).get("vendor_doc"),
            client.get("directory_doc"),
        ):
            if not doc or not doc.get("checked"):
                continue
            try:
                checked = datetime.strptime(doc["checked"], "%Y-%m-%d").date()
            except ValueError:
                continue
            age = (today - checked).days
            if age > VENDOR_DOC_MAX_AGE_DAYS:
                warnings.append(
                    f"shared/agent-surface.json: clients[{client['id']}] instructions were last "
                    f"checked {age} days ago ({doc['checked']}) against {doc['url']} — re-verify "
                    f"and bump vendor_doc.checked"
                )
    return warnings


def render_text(template: str, data: dict, endpoint: str) -> str:
    """`{{endpoint}}` and `{{handoff}}` substitution (mirror of TS renderSnippet)."""
    return template.replace("{{endpoint}}", endpoint).replace("{{handoff}}", data["handoff"])


def render_deep_link(client: dict, endpoint: str) -> dict | None:
    """The vendor-documented install link for one client, or None.

    Config JSON is compact (no spaces) — `JSON.stringify` on the TS side
    produces the same bytes, so the base64 / URL-encoded forms agree.
    """
    dl = client.get("deep_link")
    if not dl:
        return None
    config = json.loads(json.dumps(dl["config"]).replace("{{endpoint}}", endpoint))
    compact = json.dumps(config, separators=(",", ":"))
    fills = {
        "{{config_b64}}": base64.b64encode(compact.encode()).decode(),
        "{{config_urlencoded}}": urllib.parse.quote(compact, safe=""),
    }

    def fill(template: str) -> str:
        for key, value in fills.items():
            template = template.replace(key, value)
        return template

    return {"url": fill(dl["template"]), "web": fill(dl["web"]) if dl.get("web") else None}


def _load_sibling(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPT_DIR / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def render_skills_index() -> str:
    """The whole skills manifest — keel.skills + this source (one renderer)."""
    return _load_sibling("build_skills_manifest").render_manifest()


def render_tool_reference(*, mdx: bool) -> str:
    return _load_sibling("generate_agent_reference_docs").render_reference(mdx=mdx)


def _normalize_for_count_scan(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("*", ""))


def count_statements(text: str) -> list[int]:
    """Every hosted-count number stated in ``text`` (any phrasing)."""
    normalized = _normalize_for_count_scan(text)
    found: list[int] = []
    for pattern in HOSTED_COUNT_PATTERNS:
        found.extend(int(m.group("count")) for m in pattern.finditer(normalized))
    return found


def count_errors(rel: str, text: str, expected: int) -> list[str]:
    counts = count_statements(text)
    if not counts:
        return [
            f"{rel}: no hosted tool-count statement found — the count gate cannot see this "
            "consumer (add the phrasing to HOSTED_COUNT_PATTERNS or the count to the file)"
        ]
    return [
        f"{rel}: stale hosted tool count {actual}; expected {expected}"
        for actual in counts
        if actual != expected
    ]


def omission_errors(rel: str, text: str, tool_names: list[str]) -> list[str]:
    """Hosted tools a hand-maintained list has lost (generated blocks excluded)."""
    hand_text = _TOOL_INVENTORY_BLOCK_RE.sub("", _AS_BLOCK_RE.sub("", text))
    present = set(re.findall(r"\bkeel_[a-z0-9_]+\b", hand_text))
    missing = sorted(set(tool_names) - present)
    if not missing:
        return []
    return [
        f"{rel}: hand-maintained tool list omits hosted tool(s) outside the generated block: "
        + ", ".join(missing)
    ]


def load_forbidden_text_re() -> re.Pattern[str]:
    """The listing copy law, read from scan_listing_copy.py itself.

    The scanner imports PyYAML at module import (it scans YAML packets),
    which the SDK test environment does not carry, so the ONE regex is
    lifted from its source by AST rather than by import — no second copy of
    the rule, and a renamed or missing scanner fails loudly.
    """
    if not COPY_SCANNER_PATH.exists():
        raise FileNotFoundError(
            f"listing copy scanner missing at {COPY_SCANNER_PATH.relative_to(REPO_ROOT)}"
        )
    tree = ast.parse(COPY_SCANNER_PATH.read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "FORBIDDEN_TEXT_RE" for t in node.targets
        ):
            compiled = eval(  # noqa: S307 — a re.compile(...) literal from a repo file
                compile(ast.Expression(node.value), str(COPY_SCANNER_PATH), "eval"),
                {"re": re},
            )
            if not isinstance(compiled, re.Pattern):
                raise TypeError("FORBIDDEN_TEXT_RE in scan_listing_copy.py is not a compiled regex")
            return compiled
    raise LookupError("FORBIDDEN_TEXT_RE not found in scan_listing_copy.py")


def _iter_published_strings(node, path=""):
    """Every string leaf of the source except ``$``-prefixed comment keys."""
    if isinstance(node, str):
        yield path, node
    elif isinstance(node, dict):
        for k, v in node.items():
            if str(k).startswith("$"):
                continue
            yield from _iter_published_strings(v, f"{path}.{k}" if path else str(k))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _iter_published_strings(v, f"{path}[{i}]")


# Product identifiers the copy law must not read as prose. `keel-trade` is
# the PyPI/GitHub/MCP-registry name and appears in every install command;
# its hyphen is a word boundary, so `\btrade\b` matches it. The policy scan's
# own scope note exempts identifiers because underscores are word
# characters — the hyphenated name gets the same treatment, explicitly and
# only for these exact tokens. Prose "trade" still reds.
# `funding-carry` is a library slug (NUMBERS.library key) and `deploy-and-monitor`
# a bundled skill NAME (skills/index.json hosted.excluded) — identifiers, not prose,
# and the exemption is exactly these tokens.
COPY_IDENTIFIER_TOKENS: tuple[str, ...] = ("keel-trade", "funding-carry", "deploy-and-monitor")


def _mask_identifiers(text: str) -> str:
    for token in COPY_IDENTIFIER_TOKENS:
        text = text.replace(token, token.replace("-", "_"))
    return text


# Python-only regex syntax that would compile to something else (or not at
# all) as a JS RegExp. The rule is written in the ASCII subset both engines
# share; the renderer refuses rather than exporting a pattern that means a
# different thing in the browser test.
_PY_ONLY_REGEX_SYNTAX = ("(?P<", "(?P=", "(?i)", "(?#", "\\A", "\\Z", "(?x)", "(?s)", "(?m)")


def render_copy_law_json(forbidden: re.Pattern[str] | None = None) -> str:
    """``shared/copy-law.json`` — the one copy-law regex, in a form a JS
    ``new RegExp(pattern, js_flags)`` reads identically to Python's ``re``."""
    forbidden = load_forbidden_text_re() if forbidden is None else forbidden
    if forbidden.flags & ~re.UNICODE != re.IGNORECASE:
        raise ValueError(
            f"FORBIDDEN_TEXT_RE flags {forbidden.flags!r} are not exactly IGNORECASE; "
            "the JS flag mapping below only knows IGNORECASE -> 'i'"
        )
    bad = [tok for tok in _PY_ONLY_REGEX_SYNTAX if tok in forbidden.pattern]
    if bad:
        raise ValueError(f"FORBIDDEN_TEXT_RE uses Python-only regex syntax {bad}; not exportable")
    doc = {
        "$comment": (
            "GENERATED by packages/keel-trade/keel-sdk/scripts/check_surface_routing.py --write "
            "from FORBIDDEN_TEXT_RE in projects/fable/agent-first-build/submission/"
            "scan_listing_copy.py (the listing copy law, research/08). DO NOT EDIT - edit the "
            "scanner and regenerate; tests/test_surface_routing.py fails CI when this drifts. "
            "Consumers: keel-app consent-copy-law.unit.test.tsx, keel-site "
            "agent-pages-copy-law.unit.test.tsx."
        ),
        "source": str(COPY_SCANNER_PATH.relative_to(REPO_ROOT)),
        "name": "FORBIDDEN_TEXT_RE",
        "pattern": forbidden.pattern,
        "python_flags": ["IGNORECASE"],
        "js_flags": "i",
        "identifier_tokens": list(COPY_IDENTIFIER_TOKENS),
    }
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


def copy_errors(label: str, texts: list[tuple[str, str]], forbidden: re.Pattern[str]) -> list[str]:
    errors: list[str] = []
    for field, text in texts:
        hits = sorted({m.group(0).lower() for m in forbidden.finditer(_mask_identifiers(text))})
        if hits:
            errors.append(f"{label}: {field}: forbidden term(s) {hits} (listing copy law)")
    return errors


def routing_table_copy_errors(routing: dict, forbidden: re.Pattern[str]) -> list[str]:
    """The copy law over the spec-07 routing table: its published strings
    (the rows; ``$``-comments excluded) and the markdown block they render to.
    Q-1463: the rows were written before the copy law existed and carried
    "Going live" / "go live" into every agent file while the gate scanned
    only agent-surface.json."""
    errors = copy_errors(
        "shared/surface-routing.json", list(_iter_published_strings(routing)), forbidden
    )
    errors.extend(copy_errors("rendered", [("block:routing", render_block(routing))], forbidden))
    return errors


# ── The AS-14 arm: the live boundary once, as the handoff (Q-1491, Q-1469) ─
#
# agent-surface spec 03 §10 (AS-14): an agent surface states the live boundary
# ONCE, positively, as the handoff; never a list of prohibitions, never "live"
# as a feature. The one sentence is the source's `handoff`, which each file's
# agent-surface block renders. Arm 3 above reads only the source and the
# rendered blocks, so the hand prose AROUND the blocks was never read: the
# public AGENTS.md said the handoff three times, "no live-write" twice and
# carried a "Live Safety" procedure, and the package readme a "Do not deploy"
# list, from before AS-14 until this arm. It reads the WHOLE file, hand prose
# included, less code (fences and inline code: tool and toolset names are
# identifiers), HTML comments, the generated tool inventory (the registry's
# toolset labels) and the agent-surface block's hosted tool lines (each tool's
# own description, held to the stores' rules where it is written; a paper
# tool's "no real capital is at risk" is a fact about paper, not the boundary).
# `.well-known/agents.md` is held byte-identical to the public AGENTS.md
# (`_check_agents_md_single_source`), so it is covered through it.
AS14_TARGETS: tuple[str, ...] = (
    "services/keel-site/public/AGENTS.md",
    "packages/keel-trade/keel-sdk/AGENTS.md",
)

# Another statement of the boundary, beside the one handoff sentence.
_AS14_MENTION_RE = re.compile(
    r"\bgo(?:es|ing)? live\b"
    r"|\bhand(?:s|ed|ing)?\b[^.;:]{0,60}?\bKeel (?:web )?app\b"
    r"|\bhand-?offs? (?:in)?to the Keel\b"
    r"|\bwith real capital\b"
    r"|\blive (?:execution|trading|deploys?|capital)\b",
    re.IGNORECASE,
)
# The boundary as a prohibition (a negation of what the agent does).
_AS14_PROHIBITION_RE = re.compile(
    r"\bno live-write\b"
    r"|\blive-write tools at all\b"
    r"|\b(?:cannot|can't|can’t|does not|doesn't|do not|never) (?:place|submit) (?:orders|trades)\b"
    r"|\b(?:cannot|can't|can’t) (?:move (?:money|funds)|trade|deploy)\b"
    r"|\bplaces no orders\b"
    r"|\bdo not (?:try to )?(?:deploy|go live|live deploy)\b"
    r"|\bnot the way to go live\b"
    r"|\?\s*No\.(?=\s|$)",
    re.IGNORECASE,
)
# A section of its own for it ("## Live Safety", "## Live Trading Safety").
_AS14_SAFETY_HEADING_RE = re.compile(r"^#{1,6} [^\n]*\bsafety\b", re.IGNORECASE | re.MULTILINE)


def _as14_prose(text: str) -> str:
    """``text`` less code, comments and the generated tool inventory; line
    breaks kept (the heading check reads them), emphasis stripped."""
    text = _TOOL_INVENTORY_BLOCK_RE.sub(" ", text)
    text = _AS_BLOCK_RE.sub(
        lambda m: re.sub(r"(?m)^- `keel_[a-z0-9_]+` — .*$", " ", m.group(0)), text
    )
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.DOTALL)
    text = re.sub(r"^(```|~~~).*?^\1[^\n]*$", " ", text, flags=re.DOTALL | re.MULTILINE)
    text = re.sub(r"`[^`\n]*`", " ", text)
    return text.replace("*", "")


def as14_errors(rel: str, text: str, handoff: str) -> list[str]:
    """AS-14 over one whole agent file; empty list = the boundary is stated
    once, as ``handoff``, with no other mention and no prohibition."""
    prose = _as14_prose(text)
    flat = re.sub(r"\s+", " ", prose)
    sentence = re.sub(r"\s+", " ", handoff.replace("*", "")).strip()
    errors: list[str] = []
    times = flat.count(sentence)
    if times != 1:
        errors.append(
            f"{rel}: the handoff sentence (shared/agent-surface.json `handoff`) appears {times} "
            "times; AS-14 states the boundary exactly once (spec 03 §10)"
        )
    rest = flat.replace(sentence, " ")
    for m in _AS14_MENTION_RE.finditer(rest):
        errors.append(
            f"{rel}: {m.group(0)!r} states the live boundary a second time; the handoff sentence "
            "is its one statement (AS-14, spec 03 §10)"
        )
    for m in _AS14_PROHIBITION_RE.finditer(flat):
        errors.append(
            f"{rel}: {m.group(0)!r} states the boundary as a prohibition; AS-14 states it once, "
            "as the handoff (spec 03 §10)"
        )
    for m in _AS14_SAFETY_HEADING_RE.finditer(prose):
        errors.append(
            f"{rel}: {m.group(0).strip()!r} gives the boundary a section of its own; AS-14 "
            "states it once, as the handoff (spec 03 §10)"
        )
    return errors


def gated_paths() -> list[str]:
    """Every repo-relative path this checker reads — the set a CI trigger
    must cover for the gate to run when a consumer changes (Q-1457)."""
    paths = [
        str(CANONICAL_PATH.relative_to(REPO_ROOT)),
        str(AGENT_SURFACE_PATH.relative_to(REPO_ROOT)),
        str(COPY_SCANNER_PATH.relative_to(REPO_ROOT)),
        *MARKDOWN_TARGETS,
        *TSX_TARGETS,
        KEEL_APP_ROUTING_TABLE,
        *(rel for rel, _ in AGENT_SURFACE_MARKDOWN_TARGETS),
        AGENT_CARD_TARGET,
        *TS_MODULE_TARGETS,
        COPY_LAW_JSON_TARGET,
        *COUNT_CONSUMERS,
        *HAND_TOOL_LIST_CONSUMERS,
        *AS14_TARGETS,
        # the docs .md variants are derived from content/docs/**.mdx
        DOCS_SETUP_PAGE_TARGET,
        DOCS_SETUP_PAGE_MD,
        SKILLS_INDEX_TARGET,
        *(rel for rel, _ in TOOL_REFERENCE_TARGETS),
        *NUMBER_PAGE_CONSUMERS,
        briefing_target(load_agent_surface()),
        STRATEGY_LIBRARY_MANIFEST,
        COMPONENT_REGISTRY,
        DOCS_MD_ROOT_FILE,
    ]
    return sorted(set(paths))


def workflow_glob_matches(pattern: str, path: str) -> bool:
    """GitHub Actions path-filter semantics: ``**`` spans segments, ``*`` and
    ``?`` stay inside one segment; a pattern with no ``/`` matches any depth."""
    regex = ""
    i = 0
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**", i):
            regex += ".*"
            i += 2
            continue
        if c == "*":
            regex += "[^/]*"
        elif c == "?":
            regex += "[^/]"
        else:
            regex += re.escape(c)
        i += 1
    return re.fullmatch(regex, path) is not None


def paths_uncovered(patterns: list[str], paths: list[str]) -> list[str]:
    return [p for p in paths if not any(workflow_glob_matches(pat, p) for pat in patterns)]


_HELM_ENV_RE = re.compile(
    r"-\s*name:\s*(?P<name>MCP_DOCS_URL|MCP_RESOURCE_URL)\n(?:[ \t]*#[^\n]*\n)*[ \t]*value:\s*\"(?P<value>[^\"]+)\""
)


def helm_values_env(text: str) -> dict[str, str]:
    """``{MCP_DOCS_URL: …, MCP_RESOURCE_URL: …}`` read from a values file (no YAML dep)."""
    return {m.group("name"): m.group("value") for m in _HELM_ENV_RE.finditer(text)}


def helm_errors(rel: str, text: str, data: dict) -> list[str]:
    env = helm_values_env(text)
    errors: list[str] = []
    for key in ("MCP_DOCS_URL", "MCP_RESOURCE_URL"):
        if key not in env:
            errors.append(f"{rel}: {key} not found — the helm gate cannot see this file")
    if errors:
        return errors
    if env["MCP_DOCS_URL"] != data["setup_page_url"]:
        errors.append(
            f"{rel}: MCP_DOCS_URL is {env['MCP_DOCS_URL']!r}; "
            f"shared/agent-surface.json setup_page_url is {data['setup_page_url']!r}"
        )
    which = HELM_ENV_OF[rel]
    want = data["endpoint"][which]
    if env["MCP_RESOURCE_URL"] + MCP_ENDPOINT_PATH != want:
        errors.append(
            f"{rel}: MCP_RESOURCE_URL {env['MCP_RESOURCE_URL']!r} + {MCP_ENDPOINT_PATH!r} != "
            f"shared/agent-surface.json endpoint.{which} {want!r}"
        )
    return errors


def check_agent_surface_gate() -> list[str]:
    """The three assertion arms over every consumer; empty list = clean."""
    errors: list[str] = []
    data = load_agent_surface()
    tools = listed_tools()
    expected = len(tools)
    names = [t["name"] for t in tools]
    numbers = compute_numbers()

    for rel in number_consumers():
        path = REPO_ROOT / rel
        if not path.exists():
            errors.append(f"{rel}: missing numbers consumer")
            continue
        errors.extend(number_errors(rel, path.read_text(), numbers))
    errors.extend(site_component_errors(numbers))

    errors.extend(vendor_doc_errors(data))
    errors.extend(verified_errors(data))
    errors.extend(first_prompt_errors(data))
    errors.extend(auth_errors(data))
    for client in data["clients"]:
        if bool(client.get("optional")) != (client["id"] in OPTIONAL_CLIENT_IDS):
            errors.append(
                f"shared/agent-surface.json: clients[{client['id']}].optional must be "
                f"{client['id'] in OPTIONAL_CLIENT_IDS} (OPTIONAL_CLIENT_IDS)"
            )

    for rel in COUNT_CONSUMERS:
        path = REPO_ROOT / rel
        if not path.exists():
            errors.append(f"{rel}: missing count consumer")
            continue
        errors.extend(count_errors(rel, path.read_text(), expected))

    for rel in HAND_TOOL_LIST_CONSUMERS:
        path = REPO_ROOT / rel
        if not path.exists():
            continue  # already reported above
        errors.extend(omission_errors(rel, path.read_text(), names))

    for rel in HELM_VALUES:
        path = REPO_ROOT / rel
        if not path.exists():
            continue  # already reported above
        errors.extend(helm_errors(rel, path.read_text(), data))

    forbidden = load_forbidden_text_re()
    errors.extend(
        copy_errors("shared/agent-surface.json", list(_iter_published_strings(data)), forbidden)
    )
    errors.extend(routing_table_copy_errors(load_canonical(), forbidden))
    for rel in AS14_TARGETS:
        path = REPO_ROOT / rel
        if not path.exists():
            errors.append(f"{rel}: missing AS-14 target")
            continue
        errors.extend(as14_errors(rel, path.read_text(), data["handoff"]))
    # The copy law reads every rendered consumer but the AGENTS.md blocks (`full`: the public AGENTS.md and its
    # .well-known copy; `short`: the SDK's AGENTS.md). agent-surface-quality spec 01 §4 R item 3 (2026-12-21) lifted
    # the hosted-copy bans from AGENTS.md: it is read by an agent the person installed, not by a directory. Every
    # string those blocks print still reaches a scanned consumer (the source above, the README's `clients` block,
    # llms.txt, the TS module, the setup page, the briefing), so the law still binds what the SITE publishes.
    rendered: list[tuple[str, str]] = [
        (f"block:{kind}", render_agent_surface_block(data, kind, tools))
        for kind in COPY_LAW_BLOCK_KINDS
    ]
    rendered.append(("agent-card.json", render_agent_card(data, tools)))
    rendered.append(("block:agent-hosts", render_agent_hosts_block(data)))
    rendered.append(("agent-surface.generated.ts", render_ts_module(data, tools)))
    rendered.append(("docs/agents/setup.mdx", render_docs_setup_page(data, tools)))
    rendered.append(("agent-briefing.md", render_briefing(data, tools)))
    skills_index = json.loads(render_skills_index())
    rendered.extend(
        (f"skills/index.json:{field}", text)
        for field, text in _iter_published_strings(
            {k: skills_index[k] for k in ("description", "install", "hosted")}
        )
    )
    errors.extend(copy_errors("rendered", rendered, forbidden))
    return errors


def load_canonical() -> dict:
    return json.loads(CANONICAL_PATH.read_text())


def _approvals_line(data: dict, tools: list[dict]) -> str:
    """The approvals sentence (Q-1506): the source's host how-to with the
    write-tool list COMPUTED from the registry's readOnlyHint, so the
    sentence names exactly the tools a host prompts for and cannot drift
    from the annotations the hosts read."""
    writes = ", ".join(f"`{t['name']}`" for t in tools if not t["read_only"])
    template = data.get("approvals")
    if not template:
        raise ValueError("shared/agent-surface.json has no `approvals` sentence (Q-1506)")
    return _mdx_text(template.replace("{{write_tools}}", writes))


def load_agent_surface() -> dict:
    data = json.loads(AGENT_SURFACE_PATH.read_text())
    if "briefing" not in data:
        raise ValueError("shared/agent-surface.json has no `briefing` block (spec 02 R4)")
    ids = tuple(c["id"] for c in data["clients"])
    if ids != CLIENT_ORDER:
        raise ValueError(
            f"shared/agent-surface.json clients must be exactly {CLIENT_ORDER} in that "
            f"order (AS-11); found {ids}"
        )
    return data


def _one_line(text: str) -> str:
    """First sentence of a tool description (mirror of generate_agent_reference_docs)."""
    compact = " ".join(text.split())
    first = compact.split(". Do NOT use", 1)[0]
    first = first.split(". ", 1)[0]
    return first.rstrip(".")


# The paper tools' registry copy says "paper-trading run" (the listed policy
# scan's paper carve-out allows that compound on the served surface,
# tests/test_policy_scan.py PAPER_COMPOUND_RE). The renders the listing copy law
# scans here (the agent-surface blocks, the TS module, the setup page, the
# briefing) carry no such carve-out, so the hosted list prints the compound's
# plain form, "paper run": exactly this compound and nothing else, and the copy
# law still runs unchanged over the result (Q-9838).
_PAPER_COMPOUND_PROSE_RE = re.compile(r"\b(p)aper[ -]trading\b", re.IGNORECASE)


def _surface_words(text: str) -> str:
    """R9's name (QF13) for the one rewrite :func:`_hosted_line` applies: "paper-trading run" reads "paper run"."""
    return _PAPER_COMPOUND_PROSE_RE.sub(lambda m: f"{m.group(1)}aper", text)


def _hosted_line(text: str) -> str:
    """A hosted tool's one-line description as the copy-law-scanned renders print it."""
    return _PAPER_COMPOUND_PROSE_RE.sub(lambda m: f"{m.group(1)}aper", _one_line(text))


def research_every_org() -> bool:
    """Whether keel-api serves Research to every org: the registry default of ``research.enabled`` (on since QD-117; a
    stored row can override it and no checked-in file records one, so the default is what the repo says prod runs).
    Read through the kit builder's one loader of the registry (``build_public_kit.settings_registry``)."""
    kit = _load_sibling("build_skills_manifest")._load_kit_builder()
    return kit.settings_registry().setting("research.enabled").default is True


def level1_every_org() -> bool:
    """Whether keel-api serves level 1, with the new hosted definitions, to every org: the kit builder's one reader
    (``build_public_kit.level1_every_org``, QD-117)."""
    return _load_sibling("build_skills_manifest").level1_every_org()


def hosted_tool_names() -> frozenset[str]:
    """What prod's hosted connector serves every caller: ``LISTED_PROFILE_TOOLS``,
    plus ``LISTED_PAPER_TOOLS`` while prod serves paper to every host (Q-9838)
    and ``LISTED_SCREEN_TOOLS`` while it serves screens to every host, plus
    ``LISTED_RESEARCH_TOOLS`` while keel-api serves Research to every org and
    ``LISTED_LEVEL1_TOOLS`` while it serves level 1 with the new hosted
    definitions to every org (agent-surface-quality D6: both are registry
    defaults since QD-117, and the published count said 35 while prod served
    42). The same set ``compute_numbers()['tool_count']`` counts, so
    TOOL_COUNT, the rendered tool list and the count gate cannot disagree with
    NUMBERS.
    """
    if str(SDK_ROOT) not in sys.path:
        sys.path.insert(0, str(SDK_ROOT))
    from keel.tools.outcomes._toolsets import (
        LISTED_LEVEL1_TOOLS,
        LISTED_PAPER_TOOLS,
        LISTED_PROFILE_TOOLS,
        LISTED_RESEARCH_TOOLS,
        LISTED_SCREEN_TOOLS,
    )

    tools = frozenset(LISTED_PROFILE_TOOLS)
    if prod_listed_paper_all_hosts():
        tools |= LISTED_PAPER_TOOLS
    if prod_listed_screens_all_hosts():
        tools |= LISTED_SCREEN_TOOLS
    if research_every_org():
        tools |= LISTED_RESEARCH_TOOLS
    if level1_every_org():
        tools |= LISTED_LEVEL1_TOOLS
    return tools


def listed_tools() -> list[dict]:
    """The hosted surface, read from the registry — never typed.

    Returns ``[{name, toolset, description}]`` in toolset-then-name order.
    The description is the listed-profile copy when a tool carries one
    (the policy-scanned text a directory reviewer sees), else the shared
    description; first sentence only.
    """
    if str(SDK_ROOT) not in sys.path:
        sys.path.insert(0, str(SDK_ROOT))
    from keel.tools.outcomes import OUTCOMES
    from keel.tools.outcomes._toolsets import LISTED_LEVEL1_TOOLS

    # A level 1 tool is on the hosted list only while level 1 is served to every org (hosted_tool_names); any other
    # name absent from the level-1-off registry is refused here.
    today = today_outcomes()
    hosted = hosted_tool_names()
    missing = sorted(hosted - set(today) - (set(LISTED_LEVEL1_TOOLS) & set(OUTCOMES)))
    if missing:
        raise RuntimeError(
            f"the hosted surface names tools absent from the registry or declared level 1: {missing}"
        )
    tools = []
    for name in hosted:
        tool = today.get(name) or OUTCOMES[name]
        title = tool.listed_title or tool.annotations.get("title")
        if not title:
            raise RuntimeError(f"hosted tool {name!r} carries no title annotation")
        tools.append(
            {
                "name": name,
                "title": title,
                "toolset": tool.toolset,
                "group": tool_group(name),
                "read_only": bool(tool.annotations.get("readOnlyHint", False)),
                "description": _hosted_line(tool.listed_description or tool.description),
            }
        )
    tools.sort(key=lambda t: (_TOOLSET_ORDER.index(t["toolset"]), t["name"]))
    return tools


def research_tools() -> list[dict]:
    """RI-168: the listed research tools (``LISTED_RESEARCH_TOOLS``) as the app's "Use with your agent" dialog shows
    them, read from the registry with Research served (the app shows the dialog only while ``me.research`` is
    served): ``[{name, title, description, cli, api: {method, path}}]`` in name order. ``cli`` is the tool's own CLI
    path; ``api`` its route (``RESEARCH_TOOL_ROUTES``)."""
    if str(SDK_ROOT) not in sys.path:
        sys.path.insert(0, str(SDK_ROOT))
    from keel.tools.outcomes import OUTCOMES, _bootstrap
    from keel.tools.outcomes._toolsets import (
        LISTED_RESEARCH_TOOLS,
        RESEARCH_TOOL_ROUTES,
        research_served_context,
    )

    _bootstrap()
    if set(RESEARCH_TOOL_ROUTES) != set(LISTED_RESEARCH_TOOLS):
        raise RuntimeError("RESEARCH_TOOL_ROUTES must name exactly the listed research tools")
    rows = []
    with research_served_context(True):
        for name in sorted(LISTED_RESEARCH_TOOLS):
            tool = OUTCOMES[name]
            method, path = RESEARCH_TOOL_ROUTES[name]
            rows.append(
                {
                    "name": name,
                    "title": tool.listed_title or tool.annotations.get("title"),
                    "description": _one_line(tool.listed_description or tool.description),
                    "cli": "keel " + " ".join(tool.cli_path),
                    "api": {"method": method, "path": path},
                }
            )
    return rows


def registry_tools() -> list[dict]:
    """EVERY registered outcome tool, read from the registry — never typed.

    Returns ``[{name, toolset, local_only, hosted}]`` in
    ``_INVENTORY_TOOLSET_ORDER`` then name order. ``hosted`` is membership of
    ``LISTED_PROFILE_TOOLS`` (the hosted endpoint's profile IS that set), and
    ``local_only`` is the tool's own flag — the one `is_tool_loaded` consults
    to keep filesystem/browser-bound tools off every hosted endpoint.
    """
    if str(SDK_ROOT) not in sys.path:
        sys.path.insert(0, str(SDK_ROOT))
    # The inventory is the registry production serves (today_outcomes: level 1 too while it is on for every org).
    today = today_outcomes()
    hosted = hosted_tool_names()
    unknown = sorted({t.toolset for t in today.values()} - set(_INVENTORY_TOOLSET_ORDER))
    if unknown:
        raise RuntimeError(
            f"toolset(s) {unknown} have no place in _INVENTORY_TOOLSET_ORDER — "
            "a new toolset must be placed in check_surface_routing.py, never dropped"
        )
    tools = [
        {
            "name": name,
            "toolset": tool.toolset,
            "local_only": bool(tool.local_only),
            "hosted": name in hosted,
        }
        for name, tool in today.items()
    ]
    tools.sort(key=lambda t: (_INVENTORY_TOOLSET_ORDER.index(t["toolset"]), t["name"]))
    return tools


def render_tool_inventory_block(tools: list[dict] | None = None) -> str:
    """The generated full-registry inventory block, markers included.

    Non-vacuity, asserted at render: the block emits exactly one bullet per
    registered tool. A renderer that silently dropped a toolset would still
    produce well-formed markdown, and the byte-check downstream would happily
    pin the short version — which is the failure this block exists to end.
    """
    tools = registry_tools() if tools is None else tools
    lines = [
        "Every `keel_*` MCP tool the `keel-trade` package registers, by toolset. "
        "`hosted` marks the tools the hosted endpoint also exposes; `local only` "
        "marks the ones bound to the user's filesystem or browser, which no hosted "
        "endpoint registers. `KEEL_TOOLSETS` selects which toolsets load locally.",
    ]
    emitted = 0
    for toolset in _INVENTORY_TOOLSET_ORDER:
        group = [t for t in tools if t["toolset"] == toolset]
        if not group:
            continue
        lines += ["", f"{_INVENTORY_TOOLSET_HEADINGS[toolset]}:", ""]
        for tool in group:
            if tool["local_only"]:
                mark = " (local only)"
            elif tool["hosted"]:
                mark = " (hosted)"
            else:
                mark = ""
            lines.append(f"- `{tool['name']}`{mark}")
            emitted += 1
    if emitted != len(tools):
        raise RuntimeError(
            f"tool inventory rendered {emitted} of {len(tools)} registered tools — "
            "a toolset was dropped between registry_tools() and the render"
        )
    lines += [
        "",
        # QD-103 (Q-10942): a fact, not a prohibition.
        "The `keel_*` tools are called by the names the active `tools/list` returns; "
        "there is no wrapper or meta-tool.",
    ]
    head = f"{TOOL_INVENTORY_BEGIN_MARKER}\n<!-- {TOOL_INVENTORY_NOTE} -->\n"
    return f"{head}{chr(10).join(lines)}\n{TOOL_INVENTORY_END_MARKER}"


def render_snippet(template: str, endpoint: str) -> str:
    return template.replace("{{endpoint}}", endpoint)


def _compact_json(text: str) -> str:
    return json.dumps(json.loads(text), separators=(", ", ": "))


_YAML_PLAIN_RE = re.compile(r"^[A-Za-z0-9_./~-]+$")


def _yaml_flow(node) -> str:
    """One YAML node in flow style, on one line: the same mapping a block snippet
    states, pasteable as it is (a JSON string is a valid YAML scalar)."""
    if isinstance(node, dict):
        return "{" + ", ".join(f"{k}: {_yaml_flow(v)}" for k, v in node.items()) + "}"
    if isinstance(node, list):
        return "[" + ", ".join(_yaml_flow(v) for v in node) + "]"
    if isinstance(node, bool):
        return "true" if node else "false"
    if isinstance(node, (int, float)):
        return str(node)
    text = str(node)
    if _YAML_PLAIN_RE.match(text) and text not in {
        "true",
        "false",
        "null",
        "yes",
        "no",
        "on",
        "off",
    }:
        return text
    return json.dumps(text)


def _inline_config(client: dict, snippet: str) -> str:
    """A config snippet inside a bullet, on one line: JSON compacted, YAML in
    flow style. A fenced block inside a list item would make the whole list
    loose, and the prettier-formatted briefing would no longer equal the render."""
    if client["snippet_language"] == "json":
        return f": `{_compact_json(snippet)}`"
    import yaml  # the SDK's own dependency (pyproject: pyyaml)

    return f": `{_yaml_flow(yaml.safe_load(snippet))}`"


def _client_one_liner(client: dict, endpoint: str, other: dict | None = None) -> str:
    """One markdown bullet per client: the exact thing to do."""
    snippet = render_snippet(client["snippet"], endpoint)
    steps = [render_snippet(step, endpoint) for step in client["steps"]]
    kind = client["kind"]
    if client.get("auth") == "api_key":
        # J7: the local server with a key. Install, key, then the host's own
        # block; never "sign in", which a gateway host cannot show.
        key_url = (other or {}).get("api_key", {}).get("create_url")
        key = f"create a key at {key_url}" if key_url else "create an API key in Keel"
        if "${KEEL_API_KEY}" in snippet:
            # The host reads the key from its own environment (LibreChat's .env).
            key += " and set KEEL_API_KEY to it where the host reads its environment"
        lead = f"- **{client['name']}** (local server, API key): `pipx install keel-trade`, {key}, then "
        if kind == "command":
            return f"{lead}`{snippet}`."
        return f"{lead}add Keel to {client['config_path']}{_inline_config(client, snippet)}."
    if kind == "command":
        cmds = " then ".join(f"`{line}`" for line in snippet.splitlines())
        return f"- **{client['name']}**: {cmds}. {steps[1]}."
    if kind == "config_file":
        return f"- **{client['name']}**: {steps[0]}{_inline_config(client, snippet)}. {steps[1]}."
    if kind == "directory":
        paste = [render_snippet(step, endpoint) for step in client["paste_steps"]]
        return (
            f"- **{client['name']}**: Add Keel from its {client['name']} listing: "
            f"{client['directory_url']} ({client['directory_path']}), then {steps[1][0].lower()}{steps[1][1:]}. "
            f"Or add it by URL: {paste[0]}. {paste[1]}."
        )
    # paste_url
    return f"- **{client['name']}**: {steps[0]}. {steps[1]}."


def _listed_clients(data: dict) -> list[dict]:
    """Clients with an official directory listing, in AS-11 order (task 6.4)."""
    return [c for c in data["clients"] if c["kind"] == "directory" and c.get("directory_url")]


def _listing_phrase(data: dict, *, link) -> str:
    """'add Keel from its listing in Claude (<url>) or ChatGPT (<url>)': the one
    sentence every lead line opens with once a client is listed. ``link`` renders
    one URL (bare for markdown, a host link for MDX)."""
    listed = _listed_clients(data)
    parts = [f"{c['name']} ({link(c['directory_url'])})" for c in listed]
    return "add Keel from its official listing in " + " or ".join(parts)


def _url_clients(data: dict) -> str:
    """The clients that take the URL by hand: the oauth paste-URL and config-file rows, in AS-11 order.

    Derived since J7 (2026-12-17): the typed tail "Cursor, Windsurf" kept naming Windsurf as a URL client after
    the product became Devin Desktop, which cannot finish Keel's sign-in (Q-10501)."""
    names = [
        c["name"]
        for c in data["clients"]
        if c["kind"] in ("paste_url", "config_file")
        and c.get("auth") == "oauth"
        and c["id"] != "other"
    ]
    return ", ".join(names)


def _local_clients(data: dict) -> str:
    """The rows that run the local server with an API key, in AS-11 order (J7)."""
    names = [c["name"] for c in data["clients"] if c.get("auth") == "api_key"]
    return ", ".join(names[:-1]) + " and " + names[-1] if len(names) > 1 else "".join(names)


#: The hosted URL's sign-in, said once wherever a block says "any remote-MCP client" (Q-10500): only a client
#: with Client ID Metadata Document support finds it by itself; Keel offers no dynamic registration.
_CIMD_CLAUSE = "any remote-MCP client that supports Client ID Metadata Documents"


def render_agent_surface_block(data: dict, kind: str, tools: list[dict] | None = None) -> str:
    """The generated agent-surface block for one markdown flavour, markers included."""
    tools = listed_tools() if tools is None else tools
    endpoint = data["endpoint"]["hosted"]
    count = len(tools)
    claude_code = next(c for c in data["clients"] if c["id"] == "claude-code")
    codex = next(c for c in data["clients"] if c["id"] == "codex")
    cc_cmd = render_snippet(claude_code["snippet"], endpoint)
    codex_cmd = render_snippet(codex["snippet"], endpoint).splitlines()[0]
    handoff = data["handoff"]
    head = f"{AS_BEGIN_MARKER}\n<!-- {GENERATED_NOTE} -->\n"
    if kind == "full":
        lines = [
            f"Hosted endpoint URL: `{endpoint}` — one endpoint, a {count}-tool "
            "research/backtest/read surface with simulated paper runs, nothing to install. Sign in or sign up "
            "on the Keel page that opens (no account needed beforehand); "
            "authentication is your MCP client's OAuth flow, never a tool call.",
            "",
        ]
        lines.extend(_client_one_liner(c, endpoint, data["other_ways"]) for c in data["clients"])
        lines += [
            "",
            handoff,
            "",
            f"Hosted tools ({count}):",
            "",
        ]
        lines.extend(f"- `{t['name']}` — {t['description']}." for t in tools)
        lines += [
            "",
            f"Setup guide: {data['setup_page_url']} · Per-client runbook: {data['agents_page_url']}",
        ]
        body = "\n".join(lines)
    elif kind == "clients":
        # `full` minus the tool dump: the per-client quick starts belong on a
        # front door, a 26-line tool list does not (the README links the tool
        # reference instead). Q-1649: 7 of 35 signups in the 30 days to
        # 2026-09-20 arrived from an AI assistant or this repo's README, and
        # the one measured arrival never saw a connect surface.
        lines = [
            f"Hosted endpoint URL: `{endpoint}` — one endpoint, a {count}-tool "
            "research/backtest/read surface with simulated paper runs, nothing to install. Sign in or sign up "
            "on the Keel page that opens (no account needed beforehand); "
            "authentication is your MCP client's OAuth flow, never a tool call.",
            "",
        ]
        lines.extend(_client_one_liner(c, endpoint, data["other_ways"]) for c in data["clients"])
        lines += [
            "",
            handoff,
            "",
            f"Setup guide: {data['setup_page_url']} · Per-client runbook: {data['agents_page_url']}",
        ]
        body = "\n".join(lines)
    elif kind == "short":
        listing = _listing_phrase(data, link=lambda u: u)
        body = (
            f"- **Hosted endpoint (default)** — `{endpoint}`: one endpoint, a {count}-tool "
            f"research/backtest/read surface with simulated paper runs, nothing to install. {listing[0].upper()}{listing[1:]}; "
            f"in {_url_clients(data)} or {_CIMD_CLAUSE}, paste the URL and sign in or sign up "
            f"when prompted; Claude Code: `{cc_cmd}`; Codex: `{codex_cmd}`. {_local_clients(data)} run "
            f"the local server with an API key instead (below). {handoff} "
            f"Per-client steps: {data['agents_page_url']}"
        )
    elif kind == "llms":
        body = (
            f"- [Hosted MCP endpoint]({endpoint}): The one hosted Keel MCP endpoint and the "
            f"default way to connect an agent — {_listing_phrase(data, link=lambda u: u)}; in "
            f"{_url_clients(data)} or {_CIMD_CLAUSE}, paste the URL and sign in or "
            f"sign up when prompted (Claude Code: `{cc_cmd}`; Codex: `{codex_cmd}`). "
            f"{count} research/backtest/read tools with simulated paper runs, nothing to install. {handoff}"
        )
    else:
        raise ValueError(f"unknown agent-surface block kind {kind!r}")
    return f"{head}{body}\n{AS_END_MARKER}"


def render_agent_hosts_block(data: dict) -> str:
    """The generated other-hosts block (J7), markers included: every row the
    surrounding text does not already name, by how it reaches Keel, each as its
    one-liner. Hosted sign-in first, then the local server with a key."""
    endpoint = data["endpoint"]["hosted"]
    other = data["other_ways"]
    rows = [c for c in data["clients"] if c["id"] not in AGENT_HOSTS_EXCLUDED]
    hosted = [c for c in rows if c.get("auth") == "oauth"]
    local = [c for c in rows if c.get("auth") == "api_key"]
    agents = data["agents_page_url"]
    example = next((c["id"] for c in hosted if c["id"] == "hermes"), hosted[0]["id"])
    lines = [
        f"Other agent hosts. Each has a guide of its own on {agents} (for example {agents}/{example}).",
        "",
        "Hosted URL with a browser sign-in: these hosts publish a Client ID Metadata Document of the kind "
        "Keel's sign-in accepts. None has been walked end to end against Keel yet.",
        "",
        *(_client_one_liner(c, endpoint, other) for c in hosted),
        "",
        "Local server with an API key: these hosts cannot finish the hosted sign-in, or run where no browser "
        f"opens, so they launch `{other['local_mcp']['command']}` on their own machine with `KEEL_API_KEY` "
        "in its environment. The package needs Python 3.11 or newer. No browser is needed, so a server or a "
        "chat gateway works.",
        "",
        *(_client_one_liner(c, endpoint, other) for c in local),
    ]
    # Blank lines around the body: the block sits in a hand-written, prettier-formatted file
    # (agent-setup.md), and prettier separates an HTML comment from a paragraph.
    return (
        f"{AH_BEGIN_MARKER}\n<!-- {GENERATED_NOTE} -->\n\n"
        + "\n".join(lines)
        + f"\n\n{AH_END_MARKER}"
    )


def render_agent_card(data: dict, tools: list[dict] | None = None) -> str:
    """The whole ``.well-known/agent-card.json``, from the source + registry."""
    tools = listed_tools() if tools is None else tools
    card = data["agent_card"]
    other = data["other_ways"]
    doc = {
        "name": card["name"],
        "product": card["product"],
        "url": card["url"],
        "description": card["description"],
        "envelope": card["envelope"],
        "endpoints": {
            "website": card["endpoints"]["website"],
            "docs": data["docs_url"],
            "agent_instructions": data["briefing_url"],
            "agents_page": data["agents_page_url"],
            "llms_txt": card["endpoints"]["llms_txt"],
            "pricing": card["endpoints"]["pricing"],
            "skills": card["endpoints"]["skills"],
            "mcp": {
                "hosted_url": data["endpoint"]["hosted"],
                "hosted_transport": "streamable-http",
                "hosted_auth": "oauth2",
                "hosted_setup": data["setup_page_url"],
                "directories": {c["id"]: c["directory_url"] for c in _listed_clients(data)},
                "hosted_tool_count": len(tools),
                "hosted_tools": [t["name"] for t in tools],
                "handoff": data["handoff"],
                "transport": "stdio",
                "install": other["cli"]["install"],
                "command": other["local_mcp"]["command"],
                "registry": card["provenance"]["mcp_registry"],
                "claude_desktop_bundle": other["mcpb"]["url"],
            },
        },
        "provenance": card["provenance"],
    }
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


def _published(node):
    """A copy of a source node with `$`-prefixed comment keys removed."""
    if isinstance(node, dict):
        return {k: _published(v) for k, v in node.items() if not str(k).startswith("$")}
    if isinstance(node, list):
        return [_published(v) for v in node]
    return node


def _ts(value) -> str:
    """A JSON literal is a valid TypeScript literal."""
    return json.dumps(value, indent=2, ensure_ascii=False)


def render_ts_module(data: dict, tools: list[dict] | None = None) -> str:
    """``shared/agent-surface.generated.ts`` — typed, importable, never hand-edited."""
    tools = listed_tools() if tools is None else tools
    ask = data["ask_prompts"]
    numbers = compute_numbers()
    hosted_deep_links = {
        c["id"]: render_deep_link(c, data["endpoint"]["hosted"])
        for c in data["clients"]
        if c.get("deep_link")
    }
    lines = [
        "// GENERATED by packages/keel-trade/keel-sdk/scripts/check_surface_routing.py --write",
        "// from shared/agent-surface.json + LISTED_PROFILE_TOOLS (the outcome registry).",
        "// DO NOT EDIT — edit the source and regenerate. Byte-identical copies:",
        "//   shared/agent-surface.generated.ts",
        "//   services/keel-app/src/lib/agent-surface.generated.ts",
        "// The drift gate (tests/test_surface_routing.py) fails CI when either drifts.",
        "",
        'export type AgentClientKind = "directory" | "paste_url" | "command" | "config_file";',
        "/** How a client reaches Keel: the hosted URL and its browser sign-in, or the local server with an API key. */",
        'export type AgentClientAuth = "oauth" | "api_key";',
        'export type SnippetLanguage = "text" | "bash" | "json" | "yaml";',
        "",
        "export interface AgentClientSupports {",
        "  /** null = not yet verified against the client (research/client-matrix.md). */",
        "  readonly tools: boolean | null;",
        "  readonly resources: boolean | null;",
        "  readonly prompts: boolean | null;",
        "  readonly instructions: boolean | null;",
        "}",
        "",
        "/** What is true of a client today (QF3): walked end to end on `date`, against `version` where the",
        " *  client has one (null for a web app); `badge` is its directory's own verification label, verbatim;",
        " *  `listed` the month Keel joined that directory. */",
        "export interface AgentClientVerified {",
        "  readonly version: string | null;",
        "  readonly date: string;",
        "  readonly badge: string | null;",
        "  readonly listed: string | null;",
        "}",
        "",
        "/** Where the client's menu path / command form was verified, and when (Q-1466). */",
        "export interface AgentClientVendorDoc {",
        "  readonly url: string;",
        "  readonly checked: string;",
        "}",
        "",
        "export interface AgentClient {",
        "  readonly id: string;",
        "  readonly name: string;",
        "  readonly vendor: string | null;",
        "  readonly kind: AgentClientKind;",
        "  /** `api_key`: the host launches `keel mcp serve` with KEEL_API_KEY; no browser sign-in (J7). */",
        "  readonly auth: AgentClientAuth;",
        "  /** Template: substitute `{{endpoint}}` with renderSnippet()/connectSnippet(). */",
        "  readonly snippet: string;",
        "  readonly snippet_language: SnippetLanguage;",
        "  /** Short ordered steps; may also carry `{{endpoint}}`. */",
        "  readonly steps: readonly string[];",
        "  readonly deep_link: AgentClientDeepLink | null;",
        "  /** The client's official listing, opened by the primary Connect button (task 6.4). */",
        "  readonly directory_url: string | null;",
        "  /** A public page about the listing that needs no sign-in (Claude's marketplace page). */",
        "  readonly directory_page?: string | null;",
        "  /** Where to find the listing inside the client, verbatim from its docs. */",
        "  readonly directory_path?: string;",
        "  readonly directory_doc?: AgentClientVendorDoc;",
        "  /** `directory` clients: the paste-the-URL fallback, shown under the Connect button. */",
        "  readonly paste_steps?: readonly string[];",
        "  readonly supports: AgentClientSupports;",
        "  readonly verified: AgentClientVerified | null;",
        "  readonly vendor_doc: AgentClientVendorDoc | null;",
        "  /** Where the client runs: web | desktop | mobile | terminal | ide. */",
        "  readonly surfaces: readonly string[];",
        "  /** The vendor's menu path, verbatim; null for config-file clients. */",
        "  readonly ui_path: string | null;",
        "  /** What the client shows when it wants a sign-in. */",
        "  readonly login: string;",
        "  readonly config_path: string | null;",
        "  readonly config_alt: string | null;",
        "  /** The client's documented check where its CLI has no `mcp list`; null = none (absent = derived). */",
        "  readonly verify_command?: string | null;",
        "  readonly first_prompt: string;",
        "  readonly starter_prompts: readonly string[];",
        "  /** The third pair is the AS-14 handoff (`{{handoff}}`, filled by renderSnippet). */",
        "  readonly troubleshooting: readonly AgentClientTroubleshooting[];",
        "  /** Guide + briefing only, not the hero strip (AS-20 #13). */",
        "  readonly optional: boolean;",
        "}",
        "",
        "export interface AgentBriefing {",
        "  /** The public markdown twin every agent route links as rel=alternate. */",
        "  readonly path: string;",
        "  readonly file: string;",
        "  readonly routes: readonly string[];",
        "  /** Matched FIRST (Accept: text/markdown). */",
        "  readonly accept: readonly string[];",
        "  /** Secondary match: pure fetchers only, never Claude-User / ChatGPT-User. */",
        "  readonly user_agents: readonly string[];",
        "}",
        "",
        "export interface LibraryNumbers {",
        "  readonly sharpe: number;",
        "  readonly return_pct: number;",
        "  readonly max_dd_pct: number;",
        "  readonly trade_count: number;",
        "}",
        "",
        "/** The ONLY integers a consumer may print before tool / skill / component / topic (Q-1468). */",
        "export interface AgentSurfaceNumbers {",
        "  readonly tool_count: number;",
        "  readonly tools_registry: number;",
        "  readonly tools_local_default: number;",
        "  readonly tools_live_write: number;",
        "  readonly skills_hosted: number;",
        "  readonly skills_bundled: number;",
        "  readonly knowledge_topics: number;",
        "  readonly help_topics: number;",
        "  readonly component_count: number;",
        "  readonly library: Readonly<Record<string, LibraryNumbers>>;",
        "}",
        "",
        "export type ToolGroup = " + " | ".join(_ts(g) for g in TOOL_GROUP_ORDER) + ";",
        "",
        "export interface AgentSurfaceTool {",
        "  readonly name: string;",
        "  readonly title: string;",
        "  readonly toolset: string;",
        "  readonly group: ToolGroup;",
        "  readonly read_only: boolean;",
        "  readonly description: string;",
        "}",
        "",
        '/** RI-168: a listed research tool as the app\'s "Use with your agent" dialog shows it. */',
        "export interface AgentResearchTool {",
        "  readonly name: string;",
        "  readonly title: string;",
        "  readonly description: string;",
        "  readonly cli: string;",
        "  readonly api: { readonly method: string; readonly path: string };",
        "}",
        "",
        "export interface AgentClientDeepLink {",
        "  /** Vendor-documented install link; `{{config_b64}}` / `{{config_urlencoded}}` are filled by deepLink(). */",
        "  readonly template: string;",
        "  readonly web: string | null;",
        "  readonly config: Readonly<Record<string, string>>;",
        "  readonly vendor_doc: AgentClientVendorDoc;",
        "}",
        "",
        "export interface AgentClientTroubleshooting {",
        "  readonly issue: string;",
        "  readonly solution: string;",
        "}",
        "",
        f"export const HOSTED_ENDPOINT = {_ts(data['endpoint']['hosted'])};",
        f"export const STAGING_ENDPOINT = {_ts(data['endpoint']['staging'])};",
        f"export const DOCS_URL = {_ts(data['docs_url'])};",
        f"export const SETUP_PAGE_URL = {_ts(data['setup_page_url'])};",
        f"export const AGENTS_PAGE_URL = {_ts(data['agents_page_url'])};",
        f"export const BRIEFING_URL = {_ts(data['briefing_url'])};",
        "",
        "/** The one sentence about live, stated positively (AS-14). */",
        f"export const HANDOFF = {_ts(data['handoff'])};",
        "",
        "/** len(LISTED_PROFILE_TOOLS) at generation time — never type this number. */",
        f"export const TOOL_COUNT = {len(tools)};",
        "",
        "/** Computed at generation from the registry, the skills, the knowledge dir and the library manifest. */",
        f"export const NUMBERS: AgentSurfaceNumbers = {_ts(numbers)};",
        f"export const COMPONENT_COUNT = {numbers['component_count']};",
        "",
        "/** Render order of the tool groups everywhere a consumer groups tools. */",
        f"export const TOOL_GROUP_ORDER: readonly ToolGroup[] = {_ts(list(TOOL_GROUP_ORDER))};",
        "",
        "/** Spec 02 R4 (amended): what the site's middleware keys the markdown briefing on. */",
        f"export const BRIEFING: AgentBriefing = {_ts(_published(data['briefing']))};",
        "",
        f"export const TOOLS: readonly AgentSurfaceTool[] = {_ts(tools)};",
        "",
        "/** RI-168: the listed research tools, rendered as if Research were served (the app shows them only while",
        " * me.research is served). Not counted in TOOL_COUNT: the hosted listing binds them per caller. */",
        f"export const RESEARCH_TOOLS: readonly AgentResearchTool[] = {_ts(research_tools())};",
        "",
        "/** Fixed client order (AS-11), then the other hosts (J7); Other last. */",
        f"export const CLIENTS: readonly AgentClient[] = {_ts(_published(data['clients']))};",
        "",
        f"export const OTHER_WAYS = {_ts(data['other_ways'])} as const;",
        "",
        f"export const ASK_PROMPT = {_ts(ask['prompt'])};",
        "",
        "/**",
        " * The one first prompt (QF4/QF5, CONNECT walk F4/F5): the library path, the fastest first result. Every",
        " * client's `first_prompt`, the consent screen's prompt and the end of SETUP_PROMPT / CONNECT_PROMPT are it.",
        " */",
        f"export const FIRST_PROMPT = {_ts(ask['first_prompt'])};",
        "",
        "/**",
        " * The prompt the paste-anywhere boxes carry (AS-24): connect here, then a first",
        " * backtest. It names no directory, so it is true in every assistant.",
        " */",
        f"export const SETUP_PROMPT = {_ts(ask['setup_prompt'])};",
        "",
        "/**",
        " * The prompt the Claude / ChatGPT ask circles open with on connect surfaces",
        " * (task 6.4): both list Keel in their own directory, so it says so.",
        " * Use SETUP_PROMPT anywhere the reader may be in another assistant.",
        " */",
        f"export const CONNECT_PROMPT = {_ts(ask['connect_prompt'])};",
        "",
        # Every `<target>_url` key of ask_prompts becomes a template, in the
        # source's order (AS-23: Claude, ChatGPT, Perplexity, Google AI Mode
        # today); the TS union below is derived, never typed.
        "const ASK_URL_TEMPLATES = {",
        *(
            f"  {key[: -len('_url')]}: {_ts(value)},"
            for key, value in ask.items()
            if key.endswith("_url")
        ),
        "} as const;",
        "",
        "/** The ask targets, in the source's order (AS-23). */",
        "export type AskTarget = keyof typeof ASK_URL_TEMPLATES;",
        "export const ASK_TARGETS = Object.keys(ASK_URL_TEMPLATES) as readonly AskTarget[];",
        "",
        "/** Substitute `{{endpoint}}` and `{{handoff}}` in a snippet, step or troubleshooting line. */",
        "export function renderSnippet(template: string, endpoint: string = HOSTED_ENDPOINT): string {",
        '  return template.split("{{endpoint}}").join(endpoint).split("{{handoff}}").join(HANDOFF);',
        "}",
        "",
        "/** Pre-rendered install links for the hosted endpoint (byte-identical to the Python render). */",
        f"export const HOSTED_DEEP_LINKS: Readonly<Record<string, {{ readonly url: string; readonly web: string | null }}>> = {_ts(hosted_deep_links)};",
        "",
        "/** The vendor-documented install link for one client against one endpoint, or null. */",
        "export function deepLink(id: string, endpoint: string = HOSTED_ENDPOINT): { url: string; web: string | null } | null {",
        "  const dl = clientById(id).deep_link;",
        "  if (!dl) return null;",
        '  const compact = JSON.stringify(JSON.parse(JSON.stringify(dl.config).split("{{endpoint}}").join(endpoint)));',
        "  const b64 = btoa(compact);",
        "  const enc = encodeURIComponent(compact);",
        '  const fill = (t: string) => t.split("{{config_b64}}").join(b64).split("{{config_urlencoded}}").join(enc);',
        "  return { url: fill(dl.template), web: dl.web ? fill(dl.web) : null };",
        "}",
        "",
        "/** Clients shown in the hero strip: every non-optional client in AS-11 order. */",
        "export const PRIMARY_CLIENTS: readonly AgentClient[] = CLIENTS.filter((c) => !c.optional);",
        "",
        "/** Clients with an official listing, in AS-11 order: the Add to <client> buttons. */",
        "export const DIRECTORY_CLIENTS: readonly AgentClient[] = CLIENTS.filter((c) => c.directory_url !== null);",
        "",
        "export function clientById(id: string): AgentClient {",
        "  const client = CLIENTS.find((c) => c.id === id);",
        "  if (!client) throw new Error(`unknown agent client: ${id}`);",
        "  return client;",
        "}",
        "",
        "/** The rendered connect snippet for one client against one endpoint. */",
        "export function connectSnippet(id: string, endpoint: string = HOSTED_ENDPOINT): string {",
        "  return renderSnippet(clientById(id).snippet, endpoint);",
        "}",
        "",
        '/** "Ask Claude / ChatGPT about Keel" link (spec 03 §5). */',
        "/** Open an assistant with any prompt (the /agents prompt box passes CONNECT_PROMPT). */",
        "export function askUrlWith(which: AskTarget, prompt: string): string {",
        '  return ASK_URL_TEMPLATES[which].split("{{prompt}}").join(encodeURIComponent(prompt));',
        "}",
        "",
        "export function askUrl(which: AskTarget): string {",
        "  return askUrlWith(which, ASK_PROMPT);",
        "}",
        "",
    ]
    return "\n".join(lines)


def _fence(language: str, body: str) -> str:
    return f"```{language}\n{body}\n```"


def _host_link(url: str) -> str:
    """A long URL as a short markdown link labelled by host + first path segment:
    a bare 60-character URL is one unbreakable run of text and widens a 390px
    page (AS-21); the raw .md twin keeps the full URL in the link target."""
    parts = urllib.parse.urlsplit(url)
    first = parts.path.strip("/").split("/")[0]
    label = f"{parts.netloc}/{first}" if first else parts.netloc
    return f"[{label}]({url})"


def _mdx_text(text: str) -> str:
    """Prose-safe for MDX: `<id>` reads as a JSX tag and `{x}` as an expression
    (a registry description carries `usekeel.io/share/<id>`), so both are
    entity-escaped outside code spans. Backtick spans are left alone — MDX
    treats their contents as code."""
    out: list[str] = []
    for i, part in enumerate(text.split("`")):
        if i % 2 == 0:
            part = (
                part.replace("<", "&lt;")
                .replace(">", "&gt;")
                .replace("{", "&#123;")
                .replace("}", "&#125;")
            )
        out.append(part)
    return "`".join(out)


# The verify half, shared in WORDING with keel-site/src/lib/agent-verify.ts
# so a user reading the docs page and a user reading the site are told the
# same thing (Q-1570, Q-1574).
VERIFY_TITLE = "Check it worked"
STATUS_TOOL = "keel_account_status"
VERIFY_PROMPT = f"Use {STATUS_TOOL} and tell me which Keel account this session is signed in as."


def _verify_lines(client: dict) -> list[str]:
    """The "did it work?" half of a client's setup block (Q-1570, Q-1574).

    Ported verbatim in behaviour from ``keel-site/src/lib/agent-verify.ts``
    so the docs page and the site cannot disagree about how a connection is
    checked. Both derive from this same source file; neither types a
    per-client string.

    Honesty rules, identical to the site's:

    * the CLI check is DERIVED from the connect snippet and guarded on its
      SHAPE — a `command` client whose snippet manages MCP through an ``mcp``
      subcommand is checked with that CLI's ``mcp list``; any other shape
      yields no command, because inventing one sends a connected user to
      debug something that was never going to work;
    * a listed client is pointed at where its listing is found
      (``directory_path``), and any other client that lists connectors in a
      menu at the menu the source already names (``ui_path``), never a
      guessed path;
    * a client with neither says so rather than being handed a command;
    * every client gets the agent check, which is the one that proves the
      connection end to end.
    """
    # The vendorless row is named "Other", which is a label rather than
    # something you can put in a sentence. keel-site's guides call it "your
    # MCP client"; say the same thing here so the two surfaces read alike.
    name = "your MCP client" if client["id"] == "other" else client["name"]
    subject = name[0].upper() + name[1:]
    local = client.get("auth") == "api_key"
    out: list[str] = ["", f"**{VERIFY_TITLE}**", ""]

    snippet = (client.get("snippet") or "").strip().split()
    if "verify_command" in client:
        # J7: the client's documented check where its CLI has no `mcp list`
        # (Hermes's `mcp test`, OpenClaw's `mcp doctor --probe`); null = none.
        command = client["verify_command"]
    elif client["kind"] == "command" and len(snippet) >= 2 and snippet[1] == "mcp":
        command = f"{snippet[0]} mcp list"
    else:
        command = None
    if command:
        out.append(f"- In {name}:")
        out.append("")
        out.append(_fence("bash", command))
        out.append("")
        out.append(
            "  Keel should be listed there and answering. If it is, the local server is "
            "running with your key."
            if local
            else "  Keel should be listed there with its sign-in recorded. If it is, you are "
            "connected — signing in again changes nothing."
        )
    elif client.get("directory_url") and client.get("directory_path"):
        # A listed client is added from its listing, so the check points at
        # where the listing is found, not at the paste dialog (task 6.4).
        out.append(
            f"- In {name}: Keel shows as connected once the sign-in has finished "
            f"({_mdx_text(client['directory_path'])})."
        )
    elif client.get("ui_path"):
        out.append(
            f"- In {name}: Keel is listed where you added it "
            f"({_mdx_text(client['ui_path'])}) once the sign-in has finished."
        )
    else:
        out.append(
            f"- {subject} does not report the connection separately, so the agent's own "
            "answer is the check."
        )

    out.append(f"- Ask the agent: {_mdx_text(VERIFY_PROMPT)}")
    out.append("")
    absent = (
        "the host did not start the server: check that keel runs in a terminal on that "
        "machine and that the key is set."
        if local
        else "the sign-in did not finish."
    )
    out.append(
        f"  `{STATUS_TOOL}` answers with the Keel account the session is signed in as, "
        f"which nothing but a live connection can return. If the agent says it has no "
        f"Keel tools, {absent}"
    )
    return out


def _verified_line(client: dict) -> str:
    """Stated BOTH ways (Q-1570), and true both ways (QF3).

    Every client shipped ``verified: null`` and the page rendered nothing for
    it, so "checked against 0.155.1" and "nobody has ever run this" looked
    identical — which is how an unverified snippet reads as verified. Then
    every client but Codex read "Not verified yet", Claude and ChatGPT
    included, while Keel was listed in both directories and walked through
    both (CONNECT walk F3, 2026-12-16): a client with no stamp now says what
    its steps follow, and a stamped one what was walked, when, and its listing.
    Mirrors keel-site's ``verifiedNote`` (``src/lib/agent-verify.ts``).
    """
    v = client.get("verified")
    label = "your MCP client" if client["id"] == "other" else client["name"]
    if v:
        parts = []
        if v.get("listed"):
            badge = f" as {v['badge']}" if v.get("badge") else ""
            parts.append(f"Keel is in {label}'s directory{badge}, listed {v['listed']}.")
        if v.get("version"):
            parts.append(
                f"Verified against {label} {v['version']} on {v['date']}. "
                "An older version may not complete the sign-in."
            )
        else:
            parts.append(f"Connecting Keel was walked end to end in {label} on {v['date']}.")
        return " ".join(parts)
    if client["id"] == "other":
        return (
            "Any client that speaks remote MCP over HTTP and signs in with OAuth using a Client ID "
            "Metadata Document should connect; one that only registers dynamically cannot, and runs the "
            "local server with an API key instead. Keel has not yet stamped these steps against a "
            "particular client. If the sign-in does not finish, tell us."
        )
    failure = (
        "the server does not start"
        if client.get("auth") == "api_key"
        else "the sign-in does not finish"
    )
    return (
        f"These steps follow {label}'s own documentation; Keel has not yet stamped them against a "
        f"particular {label} version. If {failure}, tell us."
    )


def first_prompt_errors(data: dict) -> list[str]:
    """One first prompt everywhere (QF4/QF5): every client's ``first_prompt`` is ``ask_prompts.first_prompt``, and
    the paste-anywhere and directory prompts end with its request, so no first prompt starts by asking the person
    to design a strategy (the walk's agents asked for entries, exits and stops before anything ran)."""
    errors: list[str] = []
    ask = data["ask_prompts"]
    first = ask.get("first_prompt")
    if not first:
        return ["shared/agent-surface.json: ask_prompts.first_prompt is missing"]
    for client in data["clients"]:
        if client["first_prompt"] != first:
            errors.append(
                f"shared/agent-surface.json: clients[{client['id']}].first_prompt is not ask_prompts.first_prompt"
            )
    request = first.split(" to ", 1)[1] if " to " in first else first
    for key in ("setup_prompt", "connect_prompt"):
        if not ask[key].endswith(request):
            errors.append(
                f"shared/agent-surface.json: ask_prompts.{key} does not end with the first prompt's request"
            )
    # J26: the briefing's first result names the library path (list, fork, backtest) in order, before the compose
    # route, so the agent the first prompt sends to /agents.md reads the three calls the prompt asks for.
    result = data.get("first_result") or ""
    order = [result.find(name) for name in FIRST_RESULT_ORDER]
    if -1 in order or order != sorted(order):
        errors.append(
            "shared/agent-surface.json: first_result does not name "
            + ", ".join(FIRST_RESULT_ORDER)
            + " in that order"
        )
    return errors


#: The first result's calls in the order the briefing names them: the library path, then the compose route's first call.
FIRST_RESULT_ORDER = (
    "keel_library_list",
    "keel_library_fork",
    "keel_backtest_run",
    "keel_components_search",
)


def auth_errors(data: dict) -> list[str]:
    """Every row says how it reaches Keel, and its snippet agrees (J7).

    An ``oauth`` row's snippet carries the hosted URL (``{{endpoint}}``); an
    ``api_key`` row's launches the local server (``keel … mcp serve``), never
    the hosted URL, and has a place for the key (``<your-api-key>`` or the
    host's own ``${KEEL_API_KEY}``), and its steps start with the install. A
    row that said "sign in" over a snippet that cannot sign in is exactly the
    stale Windsurf row this replaces (Q-10501)."""
    errors: list[str] = []
    for client in data["clients"]:
        where = f"shared/agent-surface.json: clients[{client['id']}]"
        auth = client.get("auth")
        if auth not in CLIENT_AUTHS:
            errors.append(f"{where}.auth must be one of {CLIENT_AUTHS}, not {auth!r}")
            continue
        snippet = client["snippet"]
        if auth == "oauth":
            if "{{endpoint}}" not in snippet:
                errors.append(f"{where}: an oauth row's snippet must carry {{{{endpoint}}}}")
            continue
        if "{{endpoint}}" in snippet:
            errors.append(f"{where}: an api_key row's snippet must not carry the hosted URL")
        if not _LOCAL_SERVER_RE.search(snippet):
            errors.append(f"{where}: an api_key row's snippet must launch keel mcp serve")
        if not _KEY_PLACE_RE.search(snippet):
            errors.append(
                f"{where}: an api_key row's snippet must carry <your-api-key> or ${{KEEL_API_KEY}}"
            )
        if "pipx install keel-trade" not in client["steps"][0]:
            errors.append(
                f"{where}: an api_key row's first step must be the install (pipx install keel-trade)"
            )
    return errors


def verified_errors(data: dict) -> list[str]:
    """A ``verified`` stamp carries a YYYY-MM-DD date, and a badge only beside a listing (QF3)."""
    errors: list[str] = []
    for client in data["clients"]:
        v = client.get("verified")
        if v is None:
            continue
        where = f"shared/agent-surface.json: clients[{client['id']}].verified"
        if set(v) != {"version", "date", "badge", "listed"}:
            errors.append(f"{where} must carry exactly version, date, badge and listed")
            continue
        try:
            datetime.strptime(v["date"], "%Y-%m-%d")
        except (TypeError, ValueError):
            errors.append(f"{where}.date {v['date']!r} is not YYYY-MM-DD")
        if v["badge"] and not v["listed"]:
            errors.append(f"{where}.badge names a directory label with no listing")
    return errors


def _connector_key_section(key: dict) -> list[str]:
    """The setup page's section for the hosted connector with no browser (agent-first-reach spec 03 §7).

    Every sentence, the request and the anchor are ``other_ways.connector_key``'s ``setup_*`` in the source, so
    the app's API keys page and this page cannot say different things. The heading carries the anchor the
    directory listing's Claude API text links (``setup_url``)."""
    lines = [
        f"## {key['setup_title']} [#{key['setup_anchor']}]",
        "",
        key["setup_intro"],
        "",
    ]
    lines.extend(f"{n}. {step}" for n, step in enumerate(key["setup_steps"], start=1))
    lines += [
        "",
        _fence("bash", key["setup_request"]),
        "",
        key["setup_reuse"],
        "",
        key["setup_limits"],
        "",
        key["setup_local"],
        "",
    ]
    return lines


def render_docs_setup_page(data: dict, tools: list[dict] | None = None) -> str:
    """The WHOLE docs setup page (``content/docs/agents/setup.mdx``).

    What an agent gets, the endpoint, the per-client steps in AS-11 order,
    the hosted tool list, the app handoff sentence once (AS-14), the other
    ways in. MDX: no bare ``{``/``<`` outside code — every snippet is fenced.
    """
    tools = listed_tools() if tools is None else tools
    endpoint = data["endpoint"]["hosted"]
    count = len(tools)
    other = data["other_ways"]
    listing = _listing_phrase(data, link=_host_link)
    lines = [
        "---",
        "title: Agent Setup",
        "description: Connect an AI agent to Keel. Add it from the Claude or ChatGPT listing, give another MCP client the endpoint URL, or run the local server with an API key.",
        f'updated: "{_load_sibling("release_date").keel_trade_release_date()}"',
        "---",
        "",
        f"{{/* {GENERATED_NOTE.replace(chr(10) + '     ', ' ')} */}}",
        "",
        "Keel runs **one hosted MCP endpoint**:",
        "",
        _fence("text", endpoint),
        "",
        f"{listing[0].upper()}{listing[1:]}: one click, then sign in. "
        f"In {_url_clients(data)} or {_CIMD_CLAUSE}, paste the URL. "
        "Sign in or sign up on the Keel page that opens (no "
        "account needed beforehand), and "
        f"the agent has Keel: a {count}-tool research/backtest/read surface with simulated paper runs, nothing to install, "
        "no API key to create. Authentication is your MCP client's OAuth flow, never a tool call. "
        f"{_local_clients(data)} cannot finish that sign-in, so they run the local server with an API key "
        "instead; their steps are below.",
        "",
        data["handoff"],
        "",
        "## Connect your client",
        "",
    ]
    for client in data["clients"]:
        lines.append(f"### {client['name']}")
        lines.append("")
        snippet = render_snippet(client["snippet"], endpoint)
        if client["kind"] in ("command", "config_file"):
            lines.append(_fence(client["snippet_language"], snippet))
            lines.append("")
        if client.get("directory_url"):
            lines.append(f"Keel's {client['name']} listing: {_host_link(client['directory_url'])}")
            lines.append("")
        for i, step in enumerate(client["steps"], 1):
            lines.append(f"{i}. {_mdx_text(render_snippet(step, endpoint))}")
        if client.get("auth") == "api_key":
            lines.append("")
            lines.append(f"Create the key: {_host_link(other['api_key']['create_url'])}")
        if client.get("paste_steps"):
            lines.append("")
            lines.append("Or add it by URL:")
            lines.append("")
            for i, step in enumerate(client["paste_steps"], 1):
                lines.append(f"{i}. {_mdx_text(render_snippet(step, endpoint))}")
        link = render_deep_link(client, endpoint)
        if link:
            # fenced, not inline: a base64 / URL-encoded link is one unbreakable
            # token, and a <pre> scrolls inside its own box at 390px (AS-21)
            # while an inline code span widens the page
            lines.append("")
            lines.append("Install link (opens the client and registers Keel):")
            lines.append("")
            lines.append(_fence("text", link["url"]))
            if link["web"]:
                lines.append("")
                lines.append("Or in the browser:")
                lines.append("")
                lines.append(_fence("text", link["web"]))
        lines.extend(_verify_lines(client))
        lines.append("")
        lines.append(f"First prompt: {_mdx_text(client['first_prompt'])}")
        lines.append("")
        lines.append(_verified_line(client))
        doc = client.get("vendor_doc")
        if doc:
            lines.append("")
            lines.append(f"Vendor docs: {_host_link(doc['url'])} (checked {doc['checked']})")
        lines.append("")
    lines += [
        "## What the agent gets",
        "",
        f"Hosted tools ({count}):",
        "",
    ]
    # a bullet list, not a table: prettier pads table columns, and this file
    # must stay byte-identical to the render without a .prettierignore entry
    lines.extend(f"- `{t['name']}` — {_mdx_text(t['description'])}." for t in tools)
    lines += [
        "",
        # QF13 (R9) and Q-9838: the paper tools are in the list above while prod serves them to every host (the
        # Claude-only sentence that stood here dated from FDR-10's first switch). Research's tools are served per
        # caller while keel-api's research.enabled is on, a setting no file here can read, so they are named, never
        # counted. No link: this page is held to the listing copy law, which refuses the paper page's URL.
        "The paper tools start and change simulated runs, with no real orders and no real capital. "
        "While Research is on, the connector also serves `keel_research_plan`, `keel_research_run` "
        "and `keel_research_get` (a study's plan, its run and its read).",
        "",
        "`tools/list` is authoritative; use the live schemas for exact argument names. "
        "The file-based workspace tools and `keel_auth_login` / `keel_auth_logout` are not "
        "registered on the hosted endpoint — they belong to the package below.",
        "",
        # 07 §8.3 (WL-AG-19, the connector half of agent-setup.md's "New tools in your host"): a host keeps the
        # tool list it read when the connector was added.
        "New tools in your host: to see new Keel tools in ChatGPT, remove the Keel connector and add it again. "
        "Claude picks them up in a new chat.",
        "",
        _approvals_line(data, tools),
        "",
        *_connector_key_section(other["connector_key"]),
        "## Other ways to connect",
        "",
        "### The keel CLI",
        "",
        _fence("bash", f"{other['cli']['install']}\n{other['cli']['login']}"),
        "",
        other["cli"]["note"],
        "",
        "### Local MCP over stdio",
        "",
        other["local_mcp"]["note"],
        "",
        f"{_local_clients(data)} run this server with `KEEL_API_KEY` in its environment, since they cannot "
        "finish the hosted sign-in; each one's block is under Connect your client above.",
        "",
        _fence("bash", f"{other['local_mcp']['claude_code']}\n{other['local_mcp']['codex']}"),
        "",
        "Any client that launches MCP servers from a config file:",
        "",
        _fence("json", other["local_mcp"]["config"]),
        "",
        "### Claude Desktop bundle",
        "",
        f"{other['mcpb']['note']} Download: [{other['mcpb']['url'].rsplit('/', 1)[-1]}]({other['mcpb']['url']})",
        "",
        "### API key",
        "",
        f"{other['api_key']['note']} Create a key at {_host_link(other['api_key']['create_url'])}; "
        f"reference: [API reference]({other['api_key']['docs_url']})",
        "",
        "## More",
        "",
        f"- Per-client runbook with expected outputs: {data['agents_page_url']}",
        f"- Machine-readable instructions for agents: {data['briefing_url']}",
        "- [CLI reference](/docs/sdk/cli-reference) · [MCP tool reference](/docs/sdk/tool-reference)",
        "",
    ]
    return "\n".join(lines)


def briefing_target(data: dict) -> str:
    """Repo-relative path of the generated briefing, from the source."""
    rel = data["briefing"][BRIEFING_TARGET_KEY]
    if not rel.startswith("services/keel-site/public/"):
        raise ValueError(f"briefing.file must live under services/keel-site/public/: {rel!r}")
    return rel


def render_briefing(data: dict, tools: list[dict] | None = None) -> str:
    """The markdown briefing an agent gets instead of the HTML (spec 02 R4).

    Second person, Railway's order: what Keel is → how to connect (every
    client, optional ones included — an agent reading this may be running
    in any of them) → what you can do, by tool group → the AS-14 handoff
    sentence once → where the docs are. Plain markdown, no MDX escaping:
    this file is served raw.
    """
    tools = listed_tools() if tools is None else tools
    endpoint = data["endpoint"]["hosted"]
    count = len(tools)
    card = data["agent_card"]
    other = data["other_ways"]
    lines = [
        "# Keel for agents",
        "",
        f"<!-- {GENERATED_NOTE.replace(chr(10) + '     ', ' ')} -->",
        "",
        f"You are an AI agent reading usekeel.io. {card['description']}",
        "",
        "## How to connect",
        "",
        f"The hosted MCP endpoint is `{endpoint}` — one endpoint, a {count}-tool "
        "research/backtest/read surface with simulated paper runs, nothing to install. Sign in or sign up on the Keel "
        "page that opens (no account needed beforehand); authentication is your MCP client's "
        "OAuth flow, never a tool call.",
        "",
    ]
    lines.extend(_client_one_liner(c, endpoint, data["other_ways"]) for c in data["clients"])
    lines += [
        "",
        f"Other ways in: the `keel` CLI (`{other['cli']['install']}`, then "
        f"`{other['cli']['login']}`), the same package as a local stdio MCP server "
        f"(`{other['local_mcp']['command']}`), the Claude Desktop bundle "
        f"({other['mcpb']['url']}), or the REST API with an API key "
        f"({other['api_key']['docs_url']}).",
        "",
        # J26 (CONNECT F4, L4-C2): the agent the first prompt sends here reads the fastest first result as a fact.
        "## Your first result",
        "",
        data["first_result"],
        "",
        "## What you can do",
        "",
    ]
    by_group: dict[str, list[dict]] = {g: [] for g in TOOL_GROUP_ORDER}
    for tool in tools:
        by_group[tool["group"]].append(tool)
    for group in TOOL_GROUP_ORDER:
        members = by_group[group]
        if not members:
            continue
        lines.append(f"### {group.capitalize()}")
        lines.append("")
        lines.extend(
            f"- `{t['name']}` — {t['title']}: {t['description']}."
            + (" Read-only." if t["read_only"] else "")
            for t in members
        )
        lines.append("")
    lines += [
        data["handoff"],
        "",
        "## Docs",
        "",
        f"- Setup guide: {data['setup_page_url']}",
        f"- Per-client runbook: {data['agents_page_url']}",
        f"- Agent instructions: {data['briefing_url']}",
        f"- Docs index for agents: {card['endpoints']['llms_txt']}",
        f"- Skills manifest: {card['endpoints']['skills']}",
        f"- Product docs: {data['docs_url']}",
        "",
    ]
    return "\n".join(lines)


def render_markdown_table(data: dict) -> str:
    """Deterministic markdown render of the canonical table."""
    cols = data["columns"]
    lines = [
        "| " + " | ".join(cols) + " |",
        "| " + " | ".join("---" for _ in cols) + " |",
    ]
    for row in data["rows"]:
        lines.append(f"| {row['audience']} | {row['default_path']} | {row['also_works']} |")
    return "\n".join(lines)


def render_block(data: dict) -> str:
    """The full generated block, markers included."""
    return (
        f"{BEGIN_MARKER}\n"
        "<!-- GENERATED from shared/surface-routing.json — edit there, then run\n"
        "     python packages/keel-trade/keel-sdk/scripts/check_surface_routing.py --write -->\n"
        f"{render_markdown_table(data)}\n"
        f"{END_MARKER}"
    )


_BLOCK_RE = re.compile(
    re.escape(BEGIN_MARKER) + r".*?" + re.escape(END_MARKER),
    flags=re.DOTALL,
)


_AS_BLOCK_RE = re.compile(
    re.escape(AS_BEGIN_MARKER) + r".*?" + re.escape(AS_END_MARKER),
    flags=re.DOTALL,
)


_TOOL_INVENTORY_BLOCK_RE = re.compile(
    re.escape(TOOL_INVENTORY_BEGIN_MARKER) + r".*?" + re.escape(TOOL_INVENTORY_END_MARKER),
    flags=re.DOTALL,
)


_AH_BLOCK_RE = re.compile(
    re.escape(AH_BEGIN_MARKER) + r".*?" + re.escape(AH_END_MARKER),
    flags=re.DOTALL,
)


def _check_markdown_target(
    rel: str,
    expected_block: str,
    write: bool,
    *,
    block_re: re.Pattern[str] = _BLOCK_RE,
    markers: tuple[str, str] = (BEGIN_MARKER, END_MARKER),
    label: str = "surface-routing",
    source: str = "shared/surface-routing.json",
) -> list[str]:
    path = REPO_ROOT / rel
    if not path.exists():
        return [f"{rel}: missing render target ({label} must render here)"]
    text = path.read_text()
    blocks = block_re.findall(text)
    if len(blocks) != 1:
        return [
            f"{rel}: expected exactly one {label} marker block "
            f"({markers[0]} … {markers[1]}), found {len(blocks)}"
        ]
    if blocks[0] == expected_block:
        return []
    if write:
        path.write_text(block_re.sub(lambda _: expected_block, text, count=1))
        return []
    return [
        f"{rel}: {label} block drifted from {source} (run the checker with --write to regenerate)"
    ]


def _check_whole_file_target(rel: str, expected: str, write: bool, *, source: str) -> list[str]:
    path = REPO_ROOT / rel
    if not path.exists():
        if write:
            path.write_text(expected)
            return []
        return [f"{rel}: missing generated file (run the checker with --write)"]
    if path.read_text() == expected:
        return []
    if write:
        path.write_text(expected)
        return []
    return [f"{rel}: drifted from {source} (run the checker with --write to regenerate)"]


def keel_app_routing_table_errors(text: str, routing: dict) -> list[str]:
    """keel-app's hand-copied ROUTING_TABLE must equal the canonical rows.

    Markdown backticks are stripped on the canonical side (the TS rows are
    plain text). Zero parsed rows is an error: a file the regex cannot read
    must never pass by silence."""
    rows = [m.groupdict() for m in _KEEL_APP_ROW_RE.finditer(text)]
    if not rows:
        return [f"{KEEL_APP_ROUTING_TABLE}: no ROUTING_TABLE rows parsed — the gate cannot see it"]
    want = [
        {k: r[k].replace("`", "") for k in ("audience", "default_path", "also_works")}
        for r in routing["rows"]
    ]
    if rows == want:
        return []
    return [
        f"{KEEL_APP_ROUTING_TABLE}: ROUTING_TABLE drifted from shared/surface-routing.json "
        f"(rows {rows} != {want}); copy the canonical rows over it"
    ]


def _check_agents_md_single_source() -> list[str]:
    a = REPO_ROOT / AGENTS_MD
    b = REPO_ROOT / WELL_KNOWN_AGENTS_MD
    missing = [str(p.relative_to(REPO_ROOT)) for p in (a, b) if not p.exists()]
    if missing:
        return [f"{m}: missing agents instruction file" for m in missing]
    if a.read_bytes() != b.read_bytes():
        return [
            f"{WELL_KNOWN_AGENTS_MD}: must be byte-identical to {AGENTS_MD} "
            "(single source; copy AGENTS.md over it)"
        ]
    return []


def transform_mdx_to_md(text: str) -> str:
    """Deterministic .mdx → raw .md transform.

    Mirror of services/keel-site/scripts/generate-docs-md.mjs: strip the
    frontmatter fence and emit ``# title`` + ``> description`` when the
    body doesn't already start with an H1. Any change here must be made
    in both implementations.
    """
    title = ""
    description = ""
    body = text
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            frontmatter = text[4:end]
            body = text[end + 5 :]
            for line in frontmatter.splitlines():
                m = re.match(r"^(title|description):\s*(.*)$", line)
                if m:
                    value = m.group(2).strip()
                    if (value.startswith('"') and value.endswith('"')) or (
                        value.startswith("'") and value.endswith("'")
                    ):
                        value = value[1:-1]
                    if m.group(1) == "title":
                        title = value
                    else:
                        description = value
    body = body.lstrip("\n")
    header = ""
    if title and not body.startswith("# "):
        header = f"# {title}\n\n"
        if description:
            header += f"> {description}\n\n"
    return header + body


def _docs_md_expected() -> dict[str, str]:
    """Map of repo-relative output path → expected raw markdown."""
    content_dir = REPO_ROOT / DOCS_CONTENT_DIR
    out: dict[str, str] = {}
    for mdx in sorted(content_dir.rglob("*.mdx")):
        rel = mdx.relative_to(content_dir)
        if rel.parts[0] in DOCS_MD_NO_STATIC_VARIANT:
            continue
        if rel.name == "index.mdx":
            if rel.parent == Path("."):
                target = Path(DOCS_MD_ROOT_FILE)
            else:
                target = Path(DOCS_MD_PUBLIC_DIR) / rel.parent.with_suffix(".md")
        else:
            target = Path(DOCS_MD_PUBLIC_DIR) / rel.with_suffix(".md")
        out[str(target)] = transform_mdx_to_md(mdx.read_text())
    return out


def _check_docs_md() -> list[str]:
    errors: list[str] = []
    expected = _docs_md_expected()
    for rel, want in expected.items():
        path = REPO_ROOT / rel
        if not path.exists():
            errors.append(
                f"{rel}: missing raw-markdown docs variant "
                "(run `node services/keel-site/scripts/generate-docs-md.mjs`)"
            )
            continue
        if path.read_text() != want:
            errors.append(
                f"{rel}: stale raw-markdown docs variant "
                "(run `node services/keel-site/scripts/generate-docs-md.mjs`)"
            )
    # No orphans: every published .md must correspond to a docs page.
    public_docs = REPO_ROOT / DOCS_MD_PUBLIC_DIR
    if public_docs.exists():
        for md in sorted(public_docs.rglob("*.md")):
            rel = str(md.relative_to(REPO_ROOT))
            if rel not in expected:
                errors.append(f"{rel}: orphan docs .md variant (no matching content/docs page)")
    return errors


def check_agent_surface(*, write: bool = False) -> list[str]:
    """Agent-surface source → every consumer (spec 02 R2). Empty list = consistent."""
    errors: list[str] = []
    data = load_agent_surface()
    tools = listed_tools()
    # Rendered FIRST: WELL_KNOWN_AGENTS_MD is byte-copied from AGENTS.md in
    # the loop below, so the inventory has to be current in the source file
    # before that copy is taken. One --write run must settle both.
    inventory = render_tool_inventory_block()
    for rel in TOOL_INVENTORY_TARGETS:
        errors.extend(
            _check_markdown_target(
                rel,
                inventory,
                write,
                block_re=_TOOL_INVENTORY_BLOCK_RE,
                markers=(TOOL_INVENTORY_BEGIN_MARKER, TOOL_INVENTORY_END_MARKER),
                label="tool-inventory",
                source="the outcome registry (keel.tools.outcomes.OUTCOMES)",
            )
        )
    for rel, kind in AGENT_SURFACE_MARKDOWN_TARGETS:
        if write and rel == WELL_KNOWN_AGENTS_MD:
            # The byte copy of AGENTS.md (rendered just above): sync it
            # rather than patch its block, so one --write run is enough.
            (REPO_ROOT / rel).write_bytes((REPO_ROOT / AGENTS_MD).read_bytes())
            continue
        errors.extend(
            _check_markdown_target(
                rel,
                render_agent_surface_block(data, kind, tools),
                write,
                block_re=_AS_BLOCK_RE,
                markers=(AS_BEGIN_MARKER, AS_END_MARKER),
                label="agent-surface",
                source="shared/agent-surface.json",
            )
        )
    hosts = render_agent_hosts_block(data)
    for rel in AGENT_HOSTS_TARGETS:
        errors.extend(
            _check_markdown_target(
                rel,
                hosts,
                write,
                block_re=_AH_BLOCK_RE,
                markers=(AH_BEGIN_MARKER, AH_END_MARKER),
                label="agent-hosts",
                source="shared/agent-surface.json",
            )
        )
    errors.extend(
        _check_whole_file_target(
            AGENT_CARD_TARGET,
            render_agent_card(data, tools),
            write,
            source="shared/agent-surface.json",
        )
    )
    module = render_ts_module(data, tools)
    for rel in TS_MODULE_TARGETS:
        errors.extend(
            _check_whole_file_target(rel, module, write, source="shared/agent-surface.json")
        )
    errors.extend(
        _check_whole_file_target(
            COPY_LAW_JSON_TARGET,
            render_copy_law_json(),
            write,
            source="scan_listing_copy.py FORBIDDEN_TEXT_RE",
        )
    )
    errors.extend(
        _check_whole_file_target(
            SKILLS_INDEX_TARGET,
            render_skills_index(),
            write,
            source="keel.skills + shared/agent-surface.json (build_skills_manifest.py)",
        )
    )
    # Served skills (build_skills_manifest): each skill the public kit publishes
    # is served as a byte copy of the kit's generated SKILL.md
    # (public-overlay/skills/); a published site-only skill (SITE_SKILLS) as a
    # byte copy of its source; a file nothing accounts for (a site skill whose
    # service is not in prod, a skill the kit dropped) is not served at all.
    skills_builder = _load_sibling("build_skills_manifest")
    kit_served = skills_builder.render_kit_skill_files()
    for rel, text in skills_builder.render_served_skill_files().items():
        if write:
            (REPO_ROOT / rel).parent.mkdir(parents=True, exist_ok=True)
        source = (
            "packages/keel-trade/public-overlay/skills (build_skills_manifest.py)"
            if rel in kit_served
            else "services/keel-site/skills (build_skills_manifest.py)"
        )
        errors.extend(_check_whole_file_target(rel, text, write, source=source))
    for path in skills_builder.orphan_served_skill_files():
        if write:
            path.unlink()
            if not any(path.parent.iterdir()):
                path.parent.rmdir()
            continue
        errors.append(
            f"{path.relative_to(REPO_ROOT)}: served but no served skill accounts for it "
            "(run the checker with --write to remove it)"
        )
    for rel, mdx in TOOL_REFERENCE_TARGETS:
        errors.extend(
            _check_whole_file_target(
                rel,
                render_tool_reference(mdx=mdx),
                write,
                source="the outcome registry (generate_agent_reference_docs.py)",
            )
        )
    errors.extend(
        _check_whole_file_target(
            briefing_target(data),
            render_briefing(data, tools),
            write,
            source="shared/agent-surface.json",
        )
    )
    (REPO_ROOT / DOCS_SETUP_PAGE_TARGET).parent.mkdir(parents=True, exist_ok=True)
    errors.extend(
        _check_whole_file_target(
            DOCS_SETUP_PAGE_TARGET,
            render_docs_setup_page(data, tools),
            write,
            source="shared/agent-surface.json",
        )
    )
    return errors


def check_surface_routing(*, write: bool = False) -> list[str]:
    """Return human-readable drift errors (empty list = consistent)."""
    errors: list[str] = []
    data = load_canonical()
    expected_block = render_block(data)
    for rel in MARKDOWN_TARGETS:
        errors.extend(_check_markdown_target(rel, expected_block, write))
    app_table = REPO_ROOT / KEEL_APP_ROUTING_TABLE
    if not app_table.exists():
        errors.append(
            f"{KEEL_APP_ROUTING_TABLE}: missing render target (routing table must render here)"
        )
    else:
        errors.extend(keel_app_routing_table_errors(app_table.read_text(), data))
    errors.extend(check_agent_surface(write=write))
    errors.extend(check_agent_surface_gate())
    errors.extend(_check_agents_md_single_source())
    errors.extend(_check_docs_md())
    return errors


def main() -> int:
    write = "--write" in sys.argv[1:]
    errors = check_surface_routing(write=write)
    for warning in vendor_doc_warnings(load_agent_surface()):
        print(f"warning: {warning}", file=sys.stderr)
    if not errors:
        print("Surface-routing + agent-surface renders match shared/*.json.")
        return 0
    print("Surface-routing drift detected:", file=sys.stderr)
    for error in errors:
        print(f"  - {error}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
