"""The published hosted tool count and list are what prod's connector serves every caller, paper included (QF13).

CONNECT walk F13 (2026-12-16): the site, docs, AGENTS.md and the briefing said "33 tools" and a
"research/backtest/read surface", while production's hosted connector served paper to every host
(``KEEL_LISTED_PAPER_HOSTS=all`` in the mcp-server prod values since 2026-10-27), so an agent reading them could
tell a person paper runs were not available there. ``prod_listed_paper_enabled`` read only the deprecated
``KEEL_LISTED_PAPER`` entry, which prod no longer sets, and counted one paper tool where there are two.

- prod's values read as paper on for every host; the hosted set holds both paper tools; the count is the set's size;
- proof it can fail: a host list, an absent switch and an invalid value read off / off / raise; the deprecated
  switch still reads as before;
- the rendered surfaces say the paper runs are there, in words the copy law admits ("paper run", not the
  refused word): the paper tools' own "paper-trading run" is shown as "paper run" (``_SURFACE_WORDS``).
SEED (reversed by reversing the edit, 2026-12-16): the ``KEEL_LISTED_PAPER_HOSTS`` read dropped from
``prod_listed_paper_enabled`` reds the prod arm (False, 33), the hosts-all and invalid-list arms and the rendered
arm (no paper tools listed); the host-list, absent and deprecated-switch arms stay green.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


SDK_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = SDK_ROOT.parent.parent.parent
PROD_VALUES = REPO_ROOT / "infrastructure/helm/mcp-server/values-prod.yaml"

pytestmark = pytest.mark.skipif(
    not PROD_VALUES.is_file(), reason="monorepo only (the helm values are not mirrored)"
)

PAPER = {"keel_paper_deploy", "keel_paper_control"}


def _checker():
    spec = importlib.util.spec_from_file_location(
        "check_surface_routing_paper", SDK_ROOT / "scripts" / "check_surface_routing.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_prod_serves_paper_to_every_host_and_the_count_says_so():
    checker = _checker()
    assert checker.prod_listed_paper_enabled() is True
    hosted = checker.hosted_tool_names()
    assert PAPER <= hosted
    assert checker.compute_numbers()["tool_count"] == len(hosted) == len(checker.listed_tools())


def _with_values(tmp_path: Path, monkeypatch, env_block: str):
    checker = _checker()
    root = tmp_path / "repo"
    values = root / checker.MCP_PROD_VALUES
    values.parent.mkdir(parents=True)
    values.write_text(env_block)
    monkeypatch.setattr(checker, "REPO_ROOT", root)
    return checker


@pytest.mark.parametrize(
    ("env_block", "expected"),
    [
        ('env:\n  - name: KEEL_LISTED_PAPER_HOSTS\n    value: "all"\n', True),
        ('env:\n  - name: KEEL_LISTED_PAPER_HOSTS\n    value: "claude"\n', False),
        ('env:\n  - name: KEEL_LISTED_PAPER_HOSTS\n    value: "claude,chatgpt"\n', False),
        ("env: []\n", False),
        ('env:\n  - name: KEEL_LISTED_PAPER\n    value: "1"\n', True),
        ('env:\n  - name: KEEL_LISTED_PAPER\n    value: "0"\n', False),
    ],
    ids=[
        "hosts-all",
        "hosts-claude",
        "hosts-both-named",
        "absent",
        "deprecated-on",
        "deprecated-off",
    ],
)
def test_the_reader_counts_paper_only_when_every_host_is_served(
    tmp_path, monkeypatch, env_block, expected
):
    assert _with_values(tmp_path, monkeypatch, env_block).prod_listed_paper_enabled() is expected


def test_an_invalid_host_list_raises(tmp_path, monkeypatch):
    checker = _with_values(
        tmp_path, monkeypatch, 'env:\n  - name: KEEL_LISTED_PAPER_HOSTS\n    value: "cursor"\n'
    )
    with pytest.raises(ValueError):
        checker.prod_listed_paper_enabled()


def test_the_rendered_surfaces_say_paper_runs_are_there():
    checker = _checker()
    assert checker._surface_words("Starts a paper-trading run of a saved strategy") == (
        "Starts a paper run of a saved strategy"
    )
    listed = {t["name"]: t["description"] for t in checker.listed_tools()}
    for name in PAPER:
        assert "paper run" in listed[name] and "trading" not in listed[name], name
    for rel in (
        "services/keel-site/public/agent-briefing.md",
        "services/keel-site/public/AGENTS.md",
    ):
        assert "simulated paper runs" in (REPO_ROOT / rel).read_text(), rel
