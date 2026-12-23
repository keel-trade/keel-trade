"""Gates for the always-on MCP operating core (`operating_core.md`).

The operating core is the corpus-distilled behavioral guide the MCP server
embeds in its `instructions=` string on BOTH profiles. It must therefore be:

* policy-clean ON THE LISTED PROFILE — no forbidden verb family (the same
  FORBIDDEN_TEXT_RE the directory-policy gate in tests/test_policy_scan.py
  runs over server instructions). Since the 2026-09-22 restructure the FILE
  also carries the full-profile-only sections (auth / state / live /
  hosted SURFACE), which legitimately name `keel_auth_login` and the CLI
  package, so the scan runs over `assemble.instructions("listed")` — the
  string the directory actually sees — not over the whole file;
* listed-tools-only — the listed assembly never routes to a `keel_*` tool
  absent from the listed surface;
* small — every profile's assembly fits the 4,096-CHARACTER cut Claude
  Code applies (measured 2026-12-15, round L2's L2-59; the 2,048-byte
  figure before it was never that cut), so it can't silently bloat back
  into a second always-on corpus. (The old est-token ratchet measured the
  FILE, which now also holds the pull-tier long forms; the host limit is
  the real bound and the only one decision #38 admits as a guard.) Every
  flag combination and both claims texts: tests/test_instructions_cut.py.
* in sync — the bundled copy the SDK server reads must be byte-identical to
  the libs source (a missed `build_data.py` rebuild fails here, not in prod);
* a live pointer — every `keel://knowledge/{section}` it names must resolve
  to a bundled section (no dead pointers);
* front-loaded — the six head facts begin within the first 512 characters
  (OpenAI/Codex keep the first 512 chars self-contained). The head-fact
  guard itself lives in tests/test_guidance_guards.py, which runs it over
  BOTH profiles; the arm kept here proves the head is where the file
  starts.

`load_system_knowledge()` (chat-api's always-on prompt) deliberately does
NOT include the core — that non-disruption invariant is covered here too.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from keel.data.knowledge import load_operating_core, load_section
from keel.errors import NotFoundError
from keel.tools.outcomes import OUTCOMES, _bootstrap
from keel.tools.outcomes._toolsets import LISTED_PROFILE_TOOLS

from pipeline_engine.reference.system import assemble


_bootstrap()

# Must stay identical to tests/test_policy_scan.py::FORBIDDEN_TEXT_RE — the
# directory-policy gate that scans server.instructions (which embed this
# core). Re-declared so a corpus edit fails HERE, at the core, not three
# layers up in the policy scan.
# ASQ-8 (2026-12-21): "funding", "trading" and "leverage" are native words, allowed in hosted copy.
FORBIDDEN_TEXT_RE = re.compile(
    r"\b("
    r"deploy(?:s|ed|ing|ment|ments)?"
    r"|fund(?:s|ed)?"
    r"|funding (?:your |an |a |the )?accounts?"
    r"|trade[sd]?"
    r"|buy(?:s|ing)?|bought"
    r"|sell(?:s|ing)?|sold"
    r"|wallets?"
    r"|amounts?"
    r"|upgrade[sd]?"
    r"|go live|going live|start trading"
    r")\b",
    re.IGNORECASE,
)

# Money-semantics tokens (FORBIDDEN_PARAM_DESC_TOKENS in test_policy_scan) — the
# core carries no financial numbers (defaults live in tool descriptions).
FORBIDDEN_MONEY_RE = re.compile(
    r"\b(amount|wallet|notional|margin|collateral|qty|quantity|usd)\b",
    re.IGNORECASE,
)

# The knowledge sections the core's pull-deeper pointer routes to. Each must
# resolve to a bundled `keel://knowledge/{section}` file (no dead pointer).
# Only SERVED topics (mcp-conversion 05 §3.3): strategy_phases, editor_ui,
# component_versioning and costs_and_fees are Keel's in-app corpus now, and
# the cost pointer names the shared `backtest_costs`.
POINTER_SECTIONS = (
    "strategy_patterns",
    "composition_mechanics",
    "strategy_paths",
    "universe_selection",
    "trading_domain",
    "mistakes",
    "tool_usage",
    "backtest_costs",
)

#: Topics the core must NOT point at: in-app only, never vendored or served.
IN_APP_ONLY_TOPICS = ("strategy_phases", "editor_ui", "component_versioning", "costs_and_fees")

#: The no-trading boundary the listed line states (mcp-conversion 04 §5.3,
#: founder-approved D-12). It is a NEGATION of the forbidden families, so the
#: verb scan reads the listed string with this one clause removed — and the
#: clause is asserted present, so the carve-out can never exempt nothing.
BOUNDARY_CLAUSE = "It cannot place orders, move funds or connect wallets"


#: The listed instructions' sections (agent-surface-cleanup spec 01 §2.2):
#: the head and three body sentences — nothing else is always-on there.
LISTED_SECTIONS = ("head", "sequence", "quota", "surface-listed")


def _libs_source() -> Path:
    # tests/ -> keel-sdk -> keel-trade -> packages -> <repo root>
    repo_root = Path(__file__).resolve().parents[4]
    return repo_root / "libs" / "pipeline_engine" / "reference" / "system" / "operating_core.md"


def test_listed_assembly_is_policy_clean() -> None:
    """No forbidden verb family — so the core rides the listed profile."""
    listed = assemble.instructions("listed")
    assert listed.count(BOUNDARY_CLAUSE) == 1, "the listed line lost its boundary clause"
    scanned = listed.replace(BOUNDARY_CLAUSE, "")
    verb_hits = sorted({m.group(0).lower() for m in FORBIDDEN_TEXT_RE.finditer(scanned)})
    money_hits = sorted({m.group(0).lower() for m in FORBIDDEN_MONEY_RE.finditer(scanned)})
    assert not verb_hits, f"listed instructions have forbidden verbs: {verb_hits}"
    assert not money_hits, f"listed instructions have money-semantics tokens: {money_hits}"
    # Non-vacuity, on quantities no wording change can move: the subject is
    # the real four-section assembly, and it names the first call.
    assert assemble.instruction_section_ids("listed") == LISTED_SECTIONS
    assert "keel_account_status" in listed


def test_listed_assembly_references_only_listed_tools() -> None:
    """Every `keel_*` name the listed string routes to is on that surface."""
    listed = assemble.instructions("listed")
    refs = sorted(set(re.findall(r"\bkeel_[a-z0-9_]+\b", listed)))
    known = set(OUTCOMES)
    non_listed = [r for r in refs if r in known and r not in LISTED_PROFILE_TOOLS]
    assert not non_listed, f"listed instructions route to non-listed tools: {non_listed}"
    # And every reference is a real tool (no typo'd tool name).
    unknown = [r for r in refs if r not in known]
    assert not unknown, f"listed instructions reference unknown `keel_*` names: {unknown}"
    # Non-vacuity: it does route somewhere.
    assert len(refs) >= 5, f"only {len(refs)} tool references — the scan found nothing"


def test_every_core_tool_reference_is_a_real_tool() -> None:
    """Across the WHOLE file (every profile, every pull-tier section).

    A `when: paper_loaded` section (paper-trading-v2 S06 §3.9 row 3) is
    served only where keel_paper_deploy is loaded, which the held paper SDK
    never registers (§3.11 item 1, PT2-28). So its names are judged against
    the released registry, and every OTHER section's against the held one:
    a paper tool named outside a paper section still reds.
    """
    from tests._paper_sdk import paper_sdk_release

    tool_re = re.compile(r"\bkeel_[a-z0-9_]+\b")
    refs = set(tool_re.findall(load_operating_core()))
    # The operating core's own sections (the screens core's are judged below).
    sections = assemble.load_sections(str(assemble.core_path()))
    # The listed flag's paper row (`when: paper_listed`, S06 §3.4.2) is held
    # the same way: the flag is refused while the paper SDK is held.
    held_whens = ("paper_loaded", "paper_listed")
    paper_refs = {r for s in sections if s.when in held_whens for r in tool_re.findall(s.body)}
    held_refs = {r for s in sections if s.when not in held_whens for r in tool_re.findall(s.body)}
    assert held_refs | paper_refs == refs, "a tool reference sits outside every section body"
    unknown = sorted(r for r in held_refs if r not in set(OUTCOMES))
    assert not unknown, f"operating core references unknown `keel_*` names: {unknown}"
    with paper_sdk_release():
        released = set(OUTCOMES)
    unknown_paper = sorted(r for r in paper_refs if r not in released)
    assert not unknown_paper, f"paper sections reference unknown `keel_*` names: {unknown_paper}"
    assert len(refs) >= 10, f"only {len(refs)} tool references found in the core"
    assert paper_refs, "no paper section names a tool; the released arm judges nothing"
    # The screens core (screeners L13): every name is a registered tool.
    screens_refs = {
        r
        for s in assemble.load_sections(str(assemble.screens_core_path()))
        for r in tool_re.findall(s.body)
    }
    assert screens_refs >= {"keel_screener_run", "keel_screener_view_set"}
    assert not sorted(r for r in screens_refs if r not in set(OUTCOMES))
    # The research core (Research 07 §5.3): every name is a registered tool.
    research_refs = {
        r
        for s in assemble.load_sections(str(assemble.research_core_path()))
        for r in tool_re.findall(s.body)
    }
    assert research_refs >= {"keel_research_plan", "keel_research_run", "keel_backtest_run"}
    assert not sorted(r for r in research_refs if r not in set(OUTCOMES))


# The est-token ratchet that stood here from 2026-09-19 measured the FILE.
# Since the 2026-09-22 restructure (guidance spec §4) the file is the whole
# corpus source — head + body + the pull-tier long forms + the front matter
# — so its length stopped being a statement about what any host receives.
# The bound that IS a statement about a host is the one decision #38 admits:
# Claude Code cuts server instructions at 4,096 CHARACTERS (UTF-16 code
# units). Measured 2026-12-15 (L2-59): a session received the local
# server's 2,694-byte string whole, so the 2,048-byte figure that stood
# here was never that cut. Every profile's ASSEMBLED string must fit.


def test_every_profile_fits_the_host_limit() -> None:
    """Every profile's instructions fit Claude Code's 4,096-character cut."""
    strings = {p: assemble.instructions(p) for p in assemble.PROFILE_TAGS}
    assert not assemble.instructions_cut_violations(strings)
    for profile, text in strings.items():
        print(f"{profile}: {assemble.host_chars(text)} characters, {len(text.encode())} bytes")
    # Non-vacuity: a quantity the size seed cannot move — three profiles,
    # and the listed assembly is built from the sections the corpus
    # declares for it.
    assert len(strings) == 3
    ids = assemble.instruction_section_ids("listed")
    assert ids == LISTED_SECTIONS, f"listed assembly sections: {ids}"


def test_core_names_the_metered_units_rule() -> None:
    """mcp-conversion M1.4: the core is where an agent learns quotas exist.

    Asserted by CONTENT, not by length — the three load-bearing facts are
    that a metered unit refills on a period, that `keel_plan_usage`
    reports it without spending anything, and that a plan-limit refusal is
    not retryable. An agent that does not know the third one burns the
    user's remaining allowance retrying a wall.
    """
    core = load_operating_core()
    assert "keel_plan_usage" in core
    assert re.search(r"\bspends nothing\b", core), "the core must say the check is free"
    assert re.search(r"\bnot retryable\b", core), "the core must say a plan-limit refusal is final"


def test_bundled_copy_is_byte_identical_to_libs_source() -> None:
    """A missed `build_data.py` rebuild must fail here, not in production."""
    libs_src = _libs_source()
    assert libs_src.exists(), f"libs source missing: {libs_src}"
    # The SDK server reads the bundled copy via load_section/load_operating_core.
    bundled_text = load_operating_core()
    assert bundled_text == libs_src.read_text(), (
        "bundled operating_core.md drifted from the libs source — re-run "
        "`PYTHONPATH=libs python packages/keel-trade/keel-sdk/scripts/build_data.py`"
    )


def test_pointer_sections_all_resolve() -> None:
    """Every knowledge section the pointer names is a live, loadable file,
    and the served core points at no in-app-only topic (R-L3)."""
    core = load_operating_core()
    for section in POINTER_SECTIONS:
        assert re.search(rf"\b{re.escape(section)}\b", core), (
            f"expected pointer section '{section}' not named in the core"
        )
        text = load_section(section)  # raises NotFoundError if it's a dead pointer
        assert len(text) > 100, f"pointer section '{section}' is suspiciously short"
    served = assemble.base_document()
    for topic in IN_APP_ONLY_TOPICS:
        assert not re.search(rf"\b{topic}\b", served), f"the served core points at {topic}"
        with pytest.raises(NotFoundError):
            load_section(topic)
    # Non-vacuity: the base document is the real one and names the pointers.
    assert "backtest_costs" in served and len(served) > 1000


def test_the_head_is_what_every_profile_opens_with() -> None:
    """OpenAI/Codex read the first 512 characters as the essentials.

    The six-fact head guard runs over BOTH assembled profiles in
    tests/test_guidance_guards.py. The arm kept here is the structural
    half: the head section is `layer: head`, it is the FIRST block of
    every assembly, and it fits 512 characters on its own.
    """
    head = assemble.head()
    assert len(head) <= assemble.HEAD_MAX_CHARS, f"head is {len(head)} chars"
    assert assemble.section("head").layer == "head"
    for profile in assemble.PROFILE_TAGS:
        text = assemble.instructions(profile)
        assert text.startswith(head), f"{profile} does not open with the head"
    # Non-vacuity: three profiles were actually assembled.
    assert len(assemble.PROFILE_TAGS) == 3


def test_core_is_excluded_from_chat_api_always_on_prompt() -> None:
    """The chat-api non-disruption invariant: the core is the thin-context
    MCP projection, never one of the knowledge slots the chat injects. The
    chat's prompt is assembled from the monorepo (both corpus layers), not
    from this wheel, so the invariant is checked on the DECLARATION both
    sides read (`assemble.declared_always_on()` / `declared_pull()`)."""
    declared = assemble.declared_always_on() + assemble.declared_pull()
    assert "operating_core" not in declared
    # Non-vacuity: the declaration is the real eleven + six.
    assert len(declared) == 17


def test_served_operating_core_is_base_register_only() -> None:
    """agent-surface-cleanup spec 01 §4 #6b (R-5): `keel_help
    topic=operating_core` serves the BASE document — every `register:
    base` section in full — and no sentence of the chat's opinion layer,
    which lives in the same file.

    # SEED: make `help.py`'s `_operating_core_result` return
    # `load_operating_core()` (the raw file) as `body` — the opinion arm
    # reds. Revert by reversing that edit.
    """
    from keel.data.knowledge import active_profile
    from keel.tools.outcomes._base import ToolContext

    handler = OUTCOMES["keel_help"].handler
    served = handler({"topic": "operating_core"}, ToolContext()).to_envelope()["body"]
    # The paper SDK is released (PT2-91), so the served core carries the
    # `paper` section (`when: paper_loaded`, S06 §3.9 row 3).
    assert served == assemble.base_document(profile=active_profile(), paper_loaded=True)
    assert "PAPER — keel_paper_deploy creates a simulated paper-trading run" in served
    assert "quantitative crypto research platform" in served  # the identity anchor
    opinion = [s for s in assemble.load_sections() if s.register == "opinion"]
    for sec in opinion:
        for para in sec.paragraphs:
            assert para not in served, f"opinion section {sec.id} is served over MCP"
    # Non-vacuity, on quantities the seed cannot move: there IS opinion in
    # the file to keep out (the raw file carries it), the chat layer is
    # real, and the served document spans every base section.
    assert opinion and all(p in load_operating_core() for s in opinion for p in s.paragraphs)
    assert len(assemble.chat_layer()) >= 500
    assert len(assemble.base_sections()) >= 8
    # Case and separators fold like every other topic.
    again = handler({"topic": "Operating-Core"}, ToolContext()).to_envelope()["body"]
    assert again == served


def test_operating_core_resource_serves_the_base_document() -> None:
    """The `keel://knowledge/operating_core` MCP resource served the RAW
    file — chat opinion layer included — while `keel_help` served the base
    document (L6a finding, 2026-09-23). Both now read
    `keel.data.knowledge.served_section`.

    # SEED: make `server.py`'s `knowledge_resource` return
    # `load_section(section)` again — `served == base_document()` reds first
    # (the raw file opens with the corpus comment and carries the opinion
    # sections); the control section below stays green. Revert by
    # reversing that edit.
    """
    import asyncio

    from keel.mcp.server import create_server

    async def read(uri: str) -> str:
        result = await create_server().read_resource(uri)
        return result.contents[0].content

    from keel.data.knowledge import active_profile

    served = asyncio.run(read("keel://knowledge/operating_core"))
    # The paper SDK is released (PT2-91), so the served core carries the
    # `paper` section (`when: paper_loaded`, S06 §3.9 row 3).
    assert served == assemble.base_document(profile=active_profile(), paper_loaded=True)
    assert "PAPER — keel_paper_deploy creates a simulated paper-trading run" in served
    opinion = [s for s in assemble.load_sections() if s.register == "opinion"]
    for sec in opinion:
        for para in sec.paragraphs:
            assert para not in served, f"opinion section {sec.id} is served as a resource"
    # Non-vacuity the seed cannot move: the raw file DOES carry opinion.
    assert opinion and all(p in load_operating_core() for s in opinion for p in s.paragraphs)
    # Control: every other section is still its file verbatim.
    assert asyncio.run(read("keel://knowledge/dsl_syntax")) == load_section("dsl_syntax")


def test_the_listed_base_document_carries_no_full_only_section(monkeypatch) -> None:
    """mcp-conversion 05 §3.3: the served `operating_core` is filtered by
    each section's `profiles:` for THIS server's profile, so the listed
    profile never receives AUTH, the write-through STATE model, LIVE or the
    `KEEL_TOOLSETS` notice — the full profiles still do.

    # SEED: drop the `profile=` argument from `served_section`'s
    # `base_document` call in keel/data/knowledge.py — the listed arm reds.
    # Revert by reversing that edit.
    """
    from keel.data.knowledge import served_section

    full_only = [s for s in assemble.base_sections() if s.profiles and "listed" not in s.profiles]
    monkeypatch.setenv("KEEL_SERVER_PROFILE", "listed")
    listed = served_section("operating_core")
    for sec in full_only:
        assert sec.body.strip() not in listed, f"{sec.id} is served on the listed profile"
    assert assemble.section("surface-listed").body.strip() in listed
    monkeypatch.setenv("KEEL_SERVER_PROFILE", "full")
    full = served_section("operating_core")
    assert assemble.section("auth").body.strip() in full
    assert assemble.section("surface-listed").body.strip() not in full
    # Non-vacuity: there ARE full-only sections to keep out (auth, state,
    # live, the toolsets notice, the hosted/local surfaces).
    assert {"auth", "state-model", "live", "live-write-notice"} <= {s.id for s in full_only}


def test_every_base_emission_is_in_the_base_register() -> None:
    """agent-surface-cleanup spec 01 §4 #7, over the VENDORED builder the
    SDK server runs: the three profiles' instructions and the served base
    document match no directive, imperative or opinion word.

    # SEED: add "keep moving" to the `sequence` section's body in
    # `keel/data/knowledge/operating_core.md` — this reds. Revert by
    # reversing that edit.
    """
    emissions = {f"instructions:{p}": assemble.instructions(p) for p in assemble.PROFILE_TAGS}
    emissions["base_document"] = assemble.base_document()
    violations, scanned = assemble.register_violations(emissions)
    assert violations == [], "\n".join(violations)
    # Non-vacuity: every emission was scanned, and the lint's word list
    # fires on its positive control.
    assert scanned == len(assemble.PROFILE_TAGS) + 1
    assert assemble.REGISTER_WORD_RE.search("keep moving")


# ── SG9's SDK twin (hip3-markets S06 §5.3, §5.14; S06-AC2) ──────────────
#
# The vendored head opens with the wheel's own claims reader's `identity` in
# the caller's live text, whatever that text says; the live category fact is
# in every phase's identity. The live documents are S07a's vector sets (the
# monorepo lane's data), so the twin skips in the wheel's own tree.

_CLAIM_VECTORS = Path(__file__).resolve().parents[4] / "libs" / "db" / "market_claims_vectors.json"


def _vector_docs() -> list[dict]:
    import json

    if not _CLAIM_VECTORS.is_file():
        pytest.skip("monorepo lane: the claims vectors live in libs/db")
    return [s["doc"] for s in json.loads(_CLAIM_VECTORS.read_text())["sets"]]


def test_sg9_the_vendored_head_opens_with_the_wheels_identity_claim(monkeypatch) -> None:
    import keel.data.claims as sdk_claims
    from keel.tools.outcomes._toolsets import served_live_claims, xyz_active_context

    docs = [*_vector_docs(), sdk_claims.load_doc()]
    assert len(docs) >= 2
    for doc in docs:
        monkeypatch.setattr(sdk_claims, "load_doc", lambda doc=doc: doc)
        assemble._live_sections.cache_clear()
        live = sdk_claims.live_claims()
        assert assemble.head(live).startswith(sdk_claims.claim("identity", phase="live"))
        for phase in sdk_claims.PHASES:
            text = sdk_claims.claim("identity", phase=phase)
            assert text, phase
            assert assemble.LIVE_HEAD_FACTS[0].anchor in text, (phase, text)
        with xyz_active_context(True):
            served = served_live_claims()
        if doc["supported_builder_dexes"]:
            assert served == live
            assert assemble.head(served).startswith(sdk_claims.claim("identity", phase="live"))
        else:
            assert served is None  # a document naming no dex serves HEAD's head
    assemble._live_sections.cache_clear()


def test_sg9_seed_a_retyped_head_sentence_reds_in_the_wheel(monkeypatch) -> None:
    """SEED (S06 §5.14 SG9): re-type a live identity sentence into the head and
    read a document whose live identity is the crypto one: the head no longer
    opens with the claim. Control: the real edit does."""
    import keel.data.claims as sdk_claims

    classes_doc = _vector_docs()[0]
    retyped = sdk_claims.claim_from(classes_doc, "identity", phase="live")
    first = assemble.LIVE_SECTION_EDITS["head"][0][0]
    # The JSON switched to crypto_only: its live identity is the crypto sentence.
    crypto_live = {
        **sdk_claims.live_claims(classes_doc),
        "identity": sdk_claims.claim_from(classes_doc, "identity", phase="crypto_only"),
    }
    assert crypto_live["identity"] != retyped  # not vacuous
    monkeypatch.setitem(assemble.LIVE_SECTION_EDITS, "head", ((first, retyped),))
    assemble._live_sections.cache_clear()
    try:
        assert not assemble.head(crypto_live).startswith(crypto_live["identity"])
    finally:
        monkeypatch.undo()
        assemble._live_sections.cache_clear()
    assert assemble.head(crypto_live).startswith(crypto_live["identity"])  # control
