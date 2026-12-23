"""A connector key's token names its client ``Connector key``, which selects no client-specific copy.

agent-first-reach spec 03 §4. Every token a connector key mints carries one fixed ``client_name`` (keel-api,
``services/keel-api/src/auth/connector_key.py`` ``CONNECTOR_CLIENT_NAME``), never the name the person gave the key.
Two things read a session's client name to choose what to serve:

* :mod:`keel.plans_link`: the plans link, for claude.ai's connector only (``Claude``);
* the hosted server's resource list: the Apps SDK templates, for ``ChatGPT`` only
  (``services/mcp-server/src/dispatch.py`` ``CHATGPT_CLIENT_NAME``).

A key's token must match neither. The names are read from their sources, so a rename on either side reds here.
The control arms prove the guards do select copy for the name they are for (not vacuous).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from keel import plans_link


REPO = Path(__file__).resolve().parents[4]


def _literal(path: str, name: str) -> str:
    source = (REPO / path).read_text()
    found = re.findall(rf'^{name} = "([^"]+)"$', source, re.M)
    assert len(found) == 1, (path, name, found)
    return found[0]


CONNECTOR_NAME = _literal("services/keel-api/src/auth/connector_key.py", "CONNECTOR_CLIENT_NAME")
CHATGPT_NAME = _literal("services/mcp-server/src/dispatch.py", "CHATGPT_CLIENT_NAME")


def test_the_name_is_fixed_and_is_no_assistants_name():
    assert CONNECTOR_NAME == "Connector key"
    assert CONNECTOR_NAME != plans_link.CLAUDE_CLIENT_NAME
    assert CONNECTOR_NAME != CHATGPT_NAME
    assert CONNECTOR_NAME.lower() not in {"claude", "chatgpt", "claude code", "cursor", "codex"}


@pytest.mark.parametrize("tool", sorted(plans_link.READ_TRIGGERS))
def test_a_keys_session_reads_no_plans_link(tool):
    """Since ASQ-9 (2026-12-21) a keys session reads the plans link like every client but ChatGPT and Codex (the name
    is kept for history): it is not claude.ai's connector, and it is not an OpenAI host."""
    with plans_link.client_context(CONNECTOR_NAME):
        assert plans_link.serving_claude() is False
        assert plans_link.plans_shown() is True
        assert plans_link.plan_read_line(tool) is not None
    with plans_link.client_context("ChatGPT"):
        assert plans_link.plan_read_line(tool) is None
    # Control: the same read on claude.ai's connector carries the line.
    with plans_link.client_context(plans_link.CLAUDE_CLIENT_NAME):
        assert plans_link.serving_claude() is True
        line = plans_link.plan_read_line(tool)
    assert line is not None and plans_link.plans_page() in line


def test_a_keys_result_gains_nothing_at_the_boundary():
    """Step 1 (a plan limit) goes through the same guard: off Claude the result and the envelope are returned
    exactly as they came."""
    envelope_json = '{"ok": false, "error": {"code": "plan_limit"}}'
    sentinel = object()
    with plans_link.client_context(CONNECTOR_NAME):
        assert plans_link.with_talking_point(envelope_json) is envelope_json
        assert plans_link.at_boundary(sentinel, envelope_json) is sentinel
        assert plans_link.instruction_for({"ok": False, "error": {"code": "plan_limit"}}) is None


def test_the_hosted_servers_metric_label_folds_it_to_other():
    """mcp-server is not changed by spec 03 (founder ruling AR-17), so its known-client list does not name a
    connector key: its calls count under ``other`` in that one label (spec 03 §8 row 1). Pinned so that changing
    it is a decision."""
    source = (REPO / "services/mcp-server/src/metrics.py").read_text()
    block = source[source.index("_KNOWN_CLIENTS = frozenset(") :]
    block = block[: block.index(")\n")]
    assert '"Claude"' in block and '"ChatGPT"' in block  # non-vacuous: the list was read
    assert f'"{CONNECTOR_NAME}"' not in block
