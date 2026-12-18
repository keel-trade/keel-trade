"""Every Claude Code command Keel documents adds Keel for every folder (Q-9810, CONNECT walk F1, 2026-12-16).

``claude mcp add`` defaults to ``--scope local``: the server belongs to the folder the command ran in, so a person who
ran the documented command in their home folder or one project opened Claude Code anywhere else and had no Keel, and
the troubleshooting told them "the sign-in did not finish". ``claude mcp get keel`` read "Scope: Local config (private
to you in this project)". Every command Keel prints now carries ``--scope user`` ("User config (available in all your
projects)", Claude Code 2.1.319, 2026-12-16).

Read here: the surface source (the hosted command and the local-MCP command, rendered into the site, the docs, the
app and both AGENTS.md files by ``check_surface_routing.py --write``) and the hand-written pages that print the
command. Non-vacuity: each file carries at least one command. SEED (reversed by reversing the edit, 2026-12-16):
``--scope user`` dropped from the surface source's hosted snippet reds the source arm (and the surface drift
gate); the rendered copies, not regenerated, stay green, and a page that drops it reds its own arm.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[4]
SOURCE = REPO_ROOT / "shared" / "agent-surface.json"

#: Pages that print the command by hand (not rendered from the source).
HAND_WRITTEN = (
    "services/keel-site/content/docs/index.mdx",
    "services/keel-site/content/docs/getting-started/index.mdx",
    "services/keel-site/content/blog/tradestation-mcp-alternative.mdx",
    "packages/keel-trade/docs/agent-setup.md",
    "packages/keel-trade/docs/getting-started.md",
    # the connector-key command (`keel connector token`'s help and the two CLI reference pages): printed without the
    # scope from 2026-12-17 to release-v1.221's SDK Test, and read by no arm here until then
    "packages/keel-trade/docs/cli-reference.md",
    "packages/keel-trade/keel-sdk/keel/cli/commands/connector.py",
    "services/keel-site/content/docs/sdk/cli-reference.mdx",
    "packages/keel-trade/keel-sdk/AGENTS.md",
    "packages/keel-trade/public-overlay/README.md",
    "services/momentum-lab-app/src/app/learn/agentic-trading/page.tsx",
    "services/momentum-lab-app/src/app/learn/llm-strategy-generation/page.tsx",
    "services/momentum-lab-app/src/app/learn/what-is-mcp/page.tsx",
)

#: Copies the checker renders from the source (byte-held by test_surface_routing).
RENDERED = (
    "shared/agent-surface.generated.ts",
    "services/keel-app/src/lib/agent-surface.generated.ts",
    "services/keel-site/content/docs/agents/setup.mdx",
    "services/keel-site/public/AGENTS.md",
    "services/keel-site/public/agent-briefing.md",
    "packages/keel-trade/public-overlay/README.md",
)

#: A Claude Code command that adds the Keel server (not the generic `claude mcp add <name> -- <command>` form).
_ADD = re.compile(r"claude mcp add\b[^\n`\"]*?\bkeel\b(?: --|\s+https?://|\s+\{\{endpoint\}\})")

pytestmark = pytest.mark.skipif(
    not SOURCE.is_file(), reason="monorepo only (the surface source is not mirrored)"
)


def _commands(text: str) -> list[str]:
    return [m.group(0) for m in _ADD.finditer(text)]


def test_the_source_adds_keel_for_every_folder():
    data = json.loads(SOURCE.read_text())
    hosted = next(c for c in data["clients"] if c["id"] == "claude-code")["snippet"]
    local = data["other_ways"]["local_mcp"]["claude_code"]
    for command in (hosted, local):
        assert command.startswith("claude mcp add"), command  # non-vacuous: the commands this reads
        assert "--scope user" in command, command


@pytest.mark.parametrize("rel", RENDERED + HAND_WRITTEN)
def test_every_printed_command_adds_keel_for_every_folder(rel: str):
    text = (REPO_ROOT / rel).read_text()
    commands = _commands(text)
    assert commands, (
        f"{rel}: no Claude Code command found (the file moved, or the pattern went blind)"
    )
    missing = [c for c in commands if "--scope user" not in c]
    assert not missing, f"{rel}: {missing}"


def test_the_pattern_sees_both_command_forms():
    """Proof the reader can fail: both documented forms, with and without the scope."""
    hosted = _commands("`claude mcp add --transport http keel https://mcp.usekeel.io/mcp`")
    local = _commands("x\nclaude mcp add keel -- keel mcp serve\n")
    assert len(hosted) == 1 and "--scope user" not in hosted[0]
    assert len(local) == 1 and "--scope user" not in local[0]
    assert _commands("claude mcp add --transport http --scope user keel {{endpoint}}")
    assert not _commands("claude mcp add my-server -- my-command")
