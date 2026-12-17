"""One first prompt everywhere: the library path (QF4/QF5, CONNECT walk F4 and F5, 2026-12-16).

Six first prompts were in circulation: the guides' compose route ("Find carry and momentum components on Keel …
compose a strategy", "Connect to Keel (usekeel.io), then compose a carry strategy"), the consent page's library
route, the hero's "… then help me run my first backtest", and the listings' (frozen, QD-85). Given the hero prompt
with no idea of their own, both walked agents asked the person for entries, exits and stops before anything ran, and
then built from scratch (12 and 6 Keel calls) where a library fork is three.

Now ``ask_prompts.first_prompt`` (the consent page's words) is every client's first prompt and the consent page's
(keel-app imports it from the generated module), the paste-anywhere and directory prompts end with its request, and
AGENTS.md's First Workflow names the library path for a first result with no idea given. The own-idea prompt stays
as a starter.

Non-vacuity: eight clients. Proof the gate can fail: a mutated copy of the source with one client's old compose prompt,
and one with the old hero prompt, each red. SEED (reversed by reversing the edit, 2026-12-16): Claude's first prompt in
``shared/agent-surface.json`` set back to the compose prompt reds the source arm.

J26 (2026-12-17, the agent side of connect): the other arrival texts said the same. The briefing an agent gets for
/agents (``/agents.md``, which the setup prompt sends it to) had no first result at all, and the SDK's AGENTS.md (the
PyPI README and the local server's entry point) started at component search. The briefing now carries
``first_result`` (the library path, in order, before the compose route; ``first_prompt_errors`` holds the order) and the
SDK's First Contact names the library path before compose. SEEDS (2026-12-17, run together, each reversed by
reversing the edit): ``first_result`` rewritten with the compose route first reds the source arm
(``test_every_first_prompt_is_the_library_path``) and the briefing arm; ``keel_library_fork`` dropped from the SDK's
step 4 reds the SDK arm; the gate arm (mutated copies) and the consent-page arm stay green.
"""

from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path

import pytest


SDK_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = SDK_ROOT.parent.parent.parent
SOURCE = REPO_ROOT / "shared" / "agent-surface.json"

pytestmark = pytest.mark.skipif(
    not SOURCE.is_file(), reason="monorepo only (the surface source is not mirrored)"
)


def _checker():
    spec = importlib.util.spec_from_file_location(
        "check_surface_routing_fp", SDK_ROOT / "scripts" / "check_surface_routing.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _data() -> dict:
    return json.loads(SOURCE.read_text())


def test_every_first_prompt_is_the_library_path():
    data = _data()
    first = data["ask_prompts"]["first_prompt"]
    assert len(data["clients"]) >= 8
    assert "library" in first and "backtest" in first
    assert _checker().first_prompt_errors(data) == []
    for client in data["clients"]:
        assert client["first_prompt"] == first, client["id"]
        assert len(client["starter_prompts"]) == 3, client["id"]


def test_the_gate_reds_an_old_prompt():
    checker = _checker()
    compose = copy.deepcopy(_data())
    compose["clients"][0]["first_prompt"] = (
        "Find carry and momentum components on Keel (usekeel.io), compose a strategy, and backtest it."
    )
    assert checker.first_prompt_errors(compose), "a compose first prompt passed"
    hero = copy.deepcopy(_data())
    hero["ask_prompts"]["setup_prompt"] = (
        "Read https://usekeel.io/agents and walk me through connecting Keel (usekeel.io) here, "
        "then help me run my first backtest."
    )
    assert checker.first_prompt_errors(hero), "the old hero prompt passed"


def test_the_consent_page_reads_the_same_prompt():
    copy_ts = (REPO_ROOT / "services/keel-app/src/app/(auth)/_connect/copy.ts").read_text()
    assert (
        'import { FIRST_PROMPT as SURFACE_FIRST_PROMPT } from "@/lib/agent-surface.generated";'
        in copy_ts
    )
    assert "export const FIRST_PROMPT = SURFACE_FIRST_PROMPT;" in copy_ts
    generated = (REPO_ROOT / "services/keel-app/src/lib/agent-surface.generated.ts").read_text()
    assert (
        f"export const FIRST_PROMPT = {json.dumps(_data()['ask_prompts']['first_prompt'])};"
        in generated
    )


def test_agents_md_names_the_library_path_first():
    text = (REPO_ROOT / "services/keel-site/public/AGENTS.md").read_text()
    workflow = text.split("## First Workflow", 1)[1].split("\n## ", 1)[0]
    assert workflow.index("keel_library_fork") < workflow.index("keel_components_search")


def test_the_briefing_carries_the_first_result_in_order():
    data = _data()
    checker = _checker()
    result = data["first_result"]
    assert checker.first_prompt_errors(data) == []
    briefing = checker.render_briefing(data, tools=checker.listed_tools())
    section = briefing.split("## Your first result", 1)[1].split("\n## ", 1)[0]
    assert result in section
    # Non-vacuous: every call the order names is in the text, library first.
    positions = [section.index(name) for name in checker.FIRST_RESULT_ORDER]
    assert positions == sorted(positions) and len(positions) == 4
    # The committed briefing is the rendered one (the drift gate's job; asserted here so this arm reads the file).
    served = (REPO_ROOT / data["briefing"]["file"]).read_text()
    assert "## Your first result" in served and result in served


def test_the_gate_reds_a_compose_first_result():
    checker = _checker()
    compose = copy.deepcopy(_data())
    compose["first_result"] = (
        "Build it from components: keel_components_search, keel_components_get_many, keel_strategy_compose, then "
        "keel_backtest_run. A library entry is keel_library_list, then keel_library_fork."
    )
    assert checker.first_prompt_errors(compose), "a compose-first first_result passed"
    missing = copy.deepcopy(_data())
    missing["first_result"] = ""
    assert checker.first_prompt_errors(missing), "an empty first_result passed"


def test_sdk_agents_md_names_the_library_path_first():
    text = (SDK_ROOT / "AGENTS.md").read_text()
    first_contact = text.split("## First Contact", 1)[1].split("\n## ", 1)[0]
    assert first_contact.index("keel_library_fork") < first_contact.index("keel_components_search")
    assert _data()["ask_prompts"]["first_prompt"] in " ".join(first_contact.split())
