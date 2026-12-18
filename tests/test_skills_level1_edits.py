"""The skills with level 1 on: all nine carry level 1 text (quant-direction-and-plans L2-65, L2-67; lane E1, round L2b;
lane SKILLS, round 11, 2026-12-17: the five E1 withheld got level 1 text and skill test 3, Q-11030).

The skill test (batch 5, ``level-2-runs/SCORES-skills.md``) measured today's nine skills. Five measured Remove:
``overfit-check``, ``component-discovery``, ``portfolio-review``, ``strategy-fork-and-iterate`` and
``recover-from-error``. Four measured "Remove today's body; ship an edit" or "Needs repeats": ``strategy-creation``,
``screen-creation``, ``backtest-and-analyze`` and ``deploy-and-monitor``. Each SKILL.md keeps today's body inside a
``<!-- level1: off -->`` fence, so every rendering with level 1 off is today's bytes
(``test_skills_level1_fence.py`` holds the golden). With level 1 on:

* **A removed skill renders no text**: everything below its shared ``# Method`` heading is fenced off. The heading
  stays outside the fence because prettier puts a blank line between an HTML comment and a heading, which would add a
  line to the off rendering. Nothing serves it: skills over MCP serve only ``SERVED_OVER_MCP``, which names none of
  them, and the prompts, ``keel_help`` and ``keel skills`` pass no level 1 state, so they serve today's text.
* **An edited skill renders its level 1 text**: gotchas plus worked code, the DSL build steps kept (QD-92), each
  within spec 02 §7.3's budget, naming only registered tools and inputs, and method-only on the listed profile.
* **Its level 1 description and references** sit in the source's ``level1:`` frontmatter block. The mechanism does not
  read that block yet (handoffs/RL2b-E1.md has the integrator's lines); until then the store rendering carries
  today's description, and ``test_the_store_rendering_serves_the_level1_frontmatter`` is a strict expected failure
  that turns into a plain pass once the lines land.

Since lane SKILLS (Q-11030) no skill is withheld: the five E1 removed carry level 1 text of their own, written from
skill test 1's findings (``SCORES-skills.md`` §4), and skill test 3 measured it. Which skills are served over MCP is
``SERVED_OVER_MCP`` (``tests/test_skills_over_mcp.py``).

SEEDS (2026-12-15, each through a monkeypatched reader or a scratch copy, the file green after each reversal):
1. Before the SKILL.md edits this file reds on 33 of its 46 cases (no level 1 text, no ``level1:`` block, the removed skills'
   bodies render whole with level 1 on, AGENTS.md lists eight).
2. Appending "Run `keel_strategy_status` first." inside strategy-creation's level 1 block: the tool arm reds naming
   it; appending ``keel_backtest_summarize(window="1y")``: the input arm reds naming ``window``.
3. Appending "Report ROBUST, MIXED or OVERFIT." inside backtest-and-analyze's level 1 block: the stale-line arm reds;
   appending "go live" there: the method-only arm reds on the listed profile (the full profile is not scanned).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml
from keel import skills
from keel.skills import BUNDLED_SKILLS, compose_skill, load_skill, render_body_for_profile, render_store


SKILLS_DIR = Path(__file__).parent.parent / "keel" / "skills"
AGENTS_MD = Path(__file__).parent.parent / "AGENTS.md"
PROFILES = ("full", "listed")

EDITED = (
    "strategy-creation",
    "screen-creation",
    "backtest-and-analyze",
    "deploy-and-monitor",
    "strategy-fork-and-iterate",
    "overfit-check",
    "portfolio-review",
    "component-discovery",
    "recover-from-error",
)
#: Spec 02 §7.3: a DSL skill at most 1,200 words, a judgment skill at most 400, every rendering under 5,000 tokens.
WORD_BUDGET = {
    "strategy-creation": 1200,
    "screen-creation": 1200,
    "backtest-and-analyze": 400,
    "deploy-and-monitor": 400,
    "strategy-fork-and-iterate": 400,
    "overfit-check": 400,
    "portfolio-review": 400,
    "component-discovery": 400,
    "recover-from-error": 400,
}
TOKEN_BUDGET = 5_000
DESCRIPTION_CHAR_CAP = 1_024
_REAL_READ = skills._read_skill_file

#: Lines the skill test found stale or forced (SCORES-skills §1, §4); none may come back in a level 1 text.
STALE = {
    "ROBUST": "overfit-check's verdict words",
    "MIXED": "overfit-check's verdict words",
    "OVERFIT": "overfit-check's verdict words",
    "Sharpe > 3.0": "a fixed threshold",
    "500%": "a fixed threshold",
    "user agrees": "a consent gate",
    "baseline": "a baseline gate",
    "unsaved variants": "predates run-only variations",
    "keel_strategy_restore": "the restore step",
    "keel_strategy_notes_read": "the empty notes read",
    "keel_plan_usage": "the plan-usage read",
    "keep refreshing": "the stale refresh claim",
    "principled next iteration": "turned warnings into edits",
    "EqualWeightAllocator": "the 1/N trap on rank-and-select",
    "rebalance_method": "the skeleton sets nothing the person did not ask for",
    "keel_accounts_list": "refused on every key (no account scope)",
    "keel_strategy_status": "not served on the hosted connector",
    "keel_strategy_push": "not served on the hosted connector",
}
STALE_ANYWHERE = ("turnover", "smooth the signal")  # "use buffered for turnover" (fork-and-iterate, deploy)

#: Lines that bought quality in the skill test (SCORES-skills §1, §4), each kept in its skill's level 1 text.
#: Code lines a level 1 text keeps verbatim from today's body, on purpose: the viewer threshold control (kept, SCORES
#: §4) and the skeleton's normaliser call. Any other line of today's longer than 40 characters may not come back.
VERBATIM = {
    "strategy-creation": {"    ForecastWeightNormalizer(target_leverage=1.0),"},
    "screen-creation": {'  `Rule(Raw("x") < Control("below", 0.0, range=(-1, 0.5), label="Below"))`.'},
}

KEPT = {
    "strategy-creation": (
        "keel_components_get_many(names=[...])",
        "keel_strategy_compose(dry_run=True",
        "00:00 UTC",
        "Outputs(slots=",
        '"signal"',
        "keel_screener_run",
        "composition_patterns",
        # QD-103 (founder, 2026-12-15): "Backtest only when asked" was a gate; the fact that replaced it.
        "one run of the plan's",
        "said out loud",
    ),
    "screen-creation": (
        "`1h` for flow data",
        "Say the defaults taken",
        'Column("Label", unit=...)',
        "120 days",
        "8760",
        "snapshot",
        "keel_screener_view",
        "run_id",
    ),
    "backtest-and-analyze": (
        "month by month",
        'series="totals"',
        'periods="monthly"',
        "keel_backtest_positions",
        "The window, always",
        "The mechanism, not the outcome",
        "keel_backtest_compare",
        "research_recipes",
    ),
    "deploy-and-monitor": (
        "keel_strategy_readiness(strategy_id=...)",
        "first deposit on Hyperliquid (at least 5 USDC) before Keel can be authorized",
        "never talk them out of it twice",
        "keel_paper_deploy",
        "graduation.criteria",
        "capital_guide.line",
        "fee_share",
        'keel_record(kind="terms"',
    ),
    "strategy-fork-and-iterate": (
        "keel_strategy_compose(dry_run=True",
        "next version",
        "keel_library_fork",
        "settings_from",
        "on_change",
        "where the value came from",
    ),
    "overfit-check": (
        'keel_research_plan(template="check"',
        "keel_research_run",
        "CostStress",
        "Read every row",
        "The bar is the person's",
    ),
    "portfolio-review": (
        'keel_find(question="overview")',
        "keel_live_monitor(deployment_id=...)",
        "Broken, or a bad stretch",
        "What a book made",
    ),
    "component-discovery": (
        "Search the concept",
        "keel_components_get_many(names=[...])",
        "An empty search is a finding",
        "pick_day",
    ),
    "recover-from-error": (
        "A refusal carries its fix",
        'keel_record(kind="preference"',
        "keel_connection_check",
        "where it lives",
    ),
}

#: Inputs named in prose (not as a call), each checked against the tool's schema: (skill, tool, input, value or None).
PROSE_INPUTS = (
    ("screen-creation", "keel_screener_view", "run_id", None),
    ("screen-creation", "keel_screener_view", "ranked_by", None),
    ("screen-creation", "keel_screener_view", "order", None),
    ("backtest-and-analyze", "keel_backtest_summarize", "series", "totals"),
    ("backtest-and-analyze", "keel_backtest_summarize", "periods", "monthly"),
    ("deploy-and-monitor", "keel_paper_deploy", "terms", None),
    ("strategy-fork-and-iterate", "keel_backtest_run", "set", None),
    ("strategy-fork-and-iterate", "keel_strategy_compose", "settings_from", None),
    ("overfit-check", "keel_research_plan", "days", None),
    ("overfit-check", "keel_research_plan", "split", None),
    ("component-discovery", "keel_backtest_run", "pick_day", None),
)

_CALL = re.compile(r"(keel_[a-z_]+)\(([^()]*)\)")
_ARG = re.compile(r"\b([a-z_]+)=(\"[^\"]*\"|[^,)]*)")
_TOOL = re.compile(r"\bkeel_[a-z]+(?:_[a-z]+)+\b")


@pytest.fixture(autouse=True)
def _fresh_skill_cache():
    skills.load_skill.cache_clear()
    skills.list_skills.cache_clear()
    yield
    skills.load_skill.cache_clear()
    skills.list_skills.cache_clear()


def _raw(name: str) -> str:
    return (SKILLS_DIR / name / "SKILL.md").read_text(encoding="utf-8")


def _frontmatter(name: str) -> dict:
    return yaml.safe_load(_raw(name).split("---", 2)[1]) or {}


def _on(name: str, profile: str) -> str:
    return render_body_for_profile(load_skill(name).body, profile, name=name, level1=True)


def _off(name: str, profile: str) -> str:
    return render_body_for_profile(load_skill(name).body, profile, name=name, level1=False)


def _level1_description(name: str) -> str:
    return " ".join(str((_frontmatter(name).get("level1") or {}).get("description") or "").split())


def _served_on_listed(name: str) -> bool:
    """Whether the listed profile serves ``name``'s level 1 text (Q-11033: deploy-and-monitor's, on the Skills
    extension), so its listed rendering is held to the listed tools and the method-only scan."""
    from keel.mcp.server import LISTED_EXCLUDED_SKILLS, LISTED_LEVEL1_ADMITTED_SKILLS

    return name not in LISTED_EXCLUDED_SKILLS - LISTED_LEVEL1_ADMITTED_SKILLS


def _outcomes() -> dict:
    from keel.tools.outcomes import OUTCOMES, _bootstrap

    _bootstrap()
    return OUTCOMES


def _properties(tool: str, profile: str) -> dict:
    from keel.tools.outcomes._base import LISTED_SCHEMA_OMISSIONS

    props = dict(_outcomes()[tool].input_schema.get("properties") or {})
    if profile == "listed":
        for omitted in LISTED_SCHEMA_OMISSIONS.get(tool, ()):
            props.pop(omitted, None)
    return props


def _listed_tools() -> frozenset[str]:
    from keel.tools.outcomes._toolsets import (
        LISTED_LEVEL1_TOOLS,
        LISTED_PAPER_TOOLS,
        LISTED_PROFILE_TOOLS,
        LISTED_RESEARCH_TOOLS,
        LISTED_SCREEN_TOOLS,
    )

    return (
        LISTED_PROFILE_TOOLS
        | LISTED_PAPER_TOOLS
        | LISTED_SCREEN_TOOLS
        | LISTED_RESEARCH_TOOLS
        | LISTED_LEVEL1_TOOLS
    )


def _with_level1_line(monkeypatch, name: str, line: str) -> None:
    """Serve ``name`` with ``line`` added as the last line of its level 1 block (a seed; the file is untouched)."""

    def read(skill_name: str) -> str:
        raw = _REAL_READ(skill_name)
        if skill_name != name:
            return raw
        head, tail = raw.rsplit("<!-- /level1 -->", 1)
        assert tail == "\n", "the level 1 block is the file's last block"
        return head + line + "\n<!-- /level1 -->" + tail

    monkeypatch.setattr(skills, "_read_skill_file", read)
    skills.load_skill.cache_clear()
    skills.list_skills.cache_clear()


# ── none withheld (Q-11030) ────────────────────────────────────────────────


def test_every_bundled_skill_carries_level1_text():
    from keel.skills import level1_withheld

    assert set(EDITED) == set(BUNDLED_SKILLS) and len(BUNDLED_SKILLS) == 9
    assert not [n for n in BUNDLED_SKILLS if level1_withheld(n)]


# ── the four edited: their text ────────────────────────────────────────────


@pytest.mark.parametrize("name", EDITED)
def test_an_edited_skill_renders_its_level1_text(name):
    for profile in PROFILES:
        on, off = _on(name, profile), _off(name, profile)
        assert on.startswith("# Method\n\n## Gotchas\n"), f"{profile}/{name}: {on[:60]!r}"
        assert "## Step 1" in off and "## Step" not in on
        repeated = set(on.splitlines()) & {line for line in off.splitlines() if len(line) > 40}
        assert not repeated - VERBATIM.get(name, set()), f"{profile}/{name}: the level 1 text repeats a line of today's"
        assert VERBATIM.get(name, set()) <= repeated, f"{profile}/{name}: a VERBATIM line is no longer repeated"


@pytest.mark.parametrize("name", EDITED)
def test_an_edited_skill_keeps_what_bought_quality(name):
    flat = " ".join(_on(name, "full").split())
    missing = [line for line in KEPT[name] if line not in flat]
    assert not missing, f"{name} lost {missing}"


@pytest.mark.parametrize("name", EDITED)
def test_an_edited_skill_carries_no_stale_or_forced_line(name):
    text = _on(name, "full") + "\n" + _level1_description(name)
    hits = [f"{phrase!r} ({why})" for phrase, why in STALE.items() if phrase in text]
    hits += [phrase for phrase in STALE_ANYWHERE if phrase in text.lower()]
    assert not hits, f"{name}: " + "; ".join(hits)


@pytest.mark.parametrize("name", EDITED)
def test_an_edited_skill_fits_its_budget(name):
    words = len(_on(name, "full").split())
    assert 0 < words <= WORD_BUDGET[name], f"{name}: {words} words (budget {WORD_BUDGET[name]})"
    for profile in PROFILES:
        for text in (
            compose_skill(name, profile=profile, level1=True),
            render_store(name, profile=profile, level1=True),
        ):
            assert len(text) // 4 <= TOKEN_BUDGET, f"{profile}/{name}: {len(text) // 4} tokens"


def test_strategy_creation_teaches_a_signal_and_the_dsl_steps():
    """QD-92: the DSL build keeps its steps, in order; W07: a signal request makes a signal file, not a sized book."""
    on = _on("strategy-creation", "listed")
    steps = [
        "keel_components_search(query=<concept>)",
        "keel_components_get_many(names=[...])",
        "keel_strategy_compose(dry_run=True",
        "Save with a name",
    ]
    positions = [on.find(step) for step in steps]
    assert -1 not in positions and positions == sorted(positions), dict(zip(steps, positions))
    signal = on[on.find("**A signal is not a strategy.**") :].split("\n- ", 1)[0]
    assert 'roles={"momentum": "signal"}' in signal and "no sizer" in signal and "(step 7)" in signal
    # Skill test 2 §4 (Q-11031): the signal's screen run is a numbered step, not a clause in the gotcha.
    step7 = on[on.find("\n7. A signal file") :].split("\n\n", 1)[0]
    assert "keel_screener_run" in step7 and "range" in step7 and "unit" in step7
    shape = re.search(r"```python\n(.*?)```", on, re.S)
    assert shape, "the shape's code block is gone"
    assert 'Execution(rebalance="buffered", buffer_threshold=0.2)' in shape.group(1)


# ── the four edited: tools, inputs, conduct ───────────────────────────────


def _level1_texts(name: str):
    profiles = PROFILES if _served_on_listed(name) else ("full",)
    for profile in profiles:
        yield profile, _on(name, profile) + "\n" + _level1_description(name)


@pytest.mark.parametrize("name", EDITED)
def test_an_edited_skill_names_only_registered_tools(name):
    outcomes = _outcomes()
    listed = _listed_tools()
    seen = 0
    for profile, text in _level1_texts(name):
        for tool in set(_TOOL.findall(text)):
            seen += 1
            assert tool in outcomes, f"{profile}/{name} names {tool}, which is not registered"
            if profile == "listed":
                assert tool in listed, f"{name} names {tool}, which the hosted connector never lists"
    assert seen >= 3, f"{name}: only {seen} tool names read"


@pytest.mark.parametrize("name", EDITED)
def test_an_edited_skill_names_only_real_inputs(name):
    seen = 0
    for profile, text in _level1_texts(name):
        flat = " ".join(text.split())
        for tool, args in _CALL.findall(flat):
            props = _properties(tool, profile)
            for arg, value in _ARG.findall(args):
                seen += 1
                assert arg in props, f"{profile}/{name}: {tool} has no input {arg!r}"
                enum = props[arg].get("enum")
                literal = value.strip()
                if enum and literal.startswith('"'):
                    assert literal.strip('"') in enum, f"{profile}/{name}: {tool}({arg}={literal}) not in {enum}"
        for skill, tool, arg, value in PROSE_INPUTS:
            if skill != name:
                continue
            seen += 1
            assert f"`{arg}" in flat, f"{name}: the prose input {arg!r} is no longer named"
            props = _properties(tool, profile)
            assert arg in props, f"{profile}/{name}: {tool} has no input {arg!r}"
            if value is not None:
                assert value in (props[arg].get("enum") or ()), f"{tool}.{arg} has no value {value!r}"
    assert seen >= 2, f"{name}: only {seen} inputs read"


def test_the_listed_level1_texts_are_method_only():
    """mcp-conversion 05 §3.2, as tests/test_skills.py holds today's listed bodies: the level 1 text served on the
    listed profile, and its description, carry no commerce, live money, self-trigger or fetch pointer."""
    from tests.test_skills import _method_only_hits

    scanned = 0
    for name in EDITED:
        if not _served_on_listed(name):
            continue
        text = _on(name, "listed") + "\n" + _level1_description(name)
        hits = _method_only_hits(text)
        assert not hits, f"{name}: " + "; ".join(hits)
        scanned += 1
    assert scanned == 9, scanned  # deploy-and-monitor's level 1 text is listed since Q-11033


# ── the level 1 frontmatter ────────────────────────────────────────────────


@pytest.mark.parametrize("name", EDITED)
def test_the_level1_frontmatter_is_well_formed(name):
    from keel.tools.outcomes import help as help_tool

    block = _frontmatter(name).get("level1")
    assert isinstance(block, dict) and set(block) == {"description", "references"}, block
    description = _level1_description(name)
    assert 1 <= len(description) <= DESCRIPTION_CHAR_CAP, len(description)
    assert "Use when" in description and "Use after" not in description
    assert description != " ".join(load_skill(name).description.split()), "the level 1 description is today's"
    stems = {help_tool._normalize_topic(t) for t in help_tool._list_bundled_topics()}
    assert stems
    refs = block["references"]
    assert isinstance(refs, list) and refs
    for entry in refs:
        assert isinstance(entry, dict) and set(entry) == {"step", "topic", "why"} and entry["why"], entry
        topic = str(entry["topic"])
        if topic != "rule:<CODE>":
            assert help_tool._normalize_topic(topic) in stems, f"{name}: {topic!r} is not a bundled topic"


def _mechanism_reads_level1_frontmatter() -> bool:
    try:
        on = render_store("strategy-creation", profile="listed", level1=True)
    except Exception:  # noqa: BLE001 — a broken mechanism is the other tests' finding
        return False
    return _level1_description("strategy-creation")[:60] in on.split("\n---\n", 1)[0]


@pytest.mark.xfail(
    not _mechanism_reads_level1_frontmatter(),
    strict=True,
    reason="the integrator's lines: keel/skills/__init__.py reads the level1: frontmatter block (handoffs/RL2b-E1.md)",
)
@pytest.mark.parametrize("name", EDITED)
def test_the_store_rendering_serves_the_level1_frontmatter(name):
    for profile in PROFILES:
        on = render_store(name, profile=profile, level1=True)
        off = render_store(name, profile=profile, level1=False)
        assert f"description: {skills._yaml_scalar(_level1_description(name))}\n" in on
        assert f"description: {skills._yaml_scalar(' '.join(load_skill(name).description.split()))}\n" in off
        for entry in _frontmatter(name)["level1"]["references"]:
            assert f"`{entry['topic']}` — {entry['why']}" in on


# ── AGENTS.md (L2-67) ──────────────────────────────────────────────────────


def _prompts_section() -> str:
    text = AGENTS_MD.read_text(encoding="utf-8")
    start = text.index("## MCP Prompts")
    return text[start : text.index("\n## ", start + 1)]


def test_agents_md_lists_every_bundled_skill_and_points_only_to_the_kept_ones():
    section = _prompts_section()
    for name in BUNDLED_SKILLS:
        assert f"`{name}`" in section, f"AGENTS.md does not list {name}"
    for name in EDITED:
        assert re.search(rf"^- `{name}`: \S", section, re.M), f"AGENTS.md has no when-to-read line for {name}"
    assert "repeatedly fails" not in section
