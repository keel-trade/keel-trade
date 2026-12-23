"""`keel_help` — fetch a knowledge doc by topic.

Per spec §13.6: hosts that don't browse MCP resources well can hit
this tool to retrieve the same content that backs registered knowledge
and DSL reference resources.

Lookups are bundled-only and offline (Q-0573 /
cli-help-topic-miss-no-normalization): the planned Phase 2C
`/v1/reference/{topic}` keel-api endpoint never shipped, so the old
network fallback was a guaranteed 404 round-trip on every miss.
Topic names are normalized (case, `-`/space → `_`) and a miss suggests
the closest bundled topics instead of calling the API.

Two reserved topics route into the bundled agent skills instead of
`keel.data` (spec 01 R2 — skills reachable through a TOOL, so a
tools-only client that never calls `prompts/list` can still load
them): `skills` lists them, `skill:<name>` returns
`compose_skill(name)`. The listed profile hides exactly the skills
`_register_skill_prompts` hides, reading the SAME
`LISTED_EXCLUDED_SKILLS` constant — never a second copy of the list.

Two more reach the VALIDATION CATALOG — the explain channel of
`GUIDANCE-ARCHITECTURE-SPEC.md` §3 L3, Rust's `--explain` for a
validation issue: `rules` indexes every code, `rule:<CODE>` serves one
code's message, suggestion and lesson. The source is
`pipeline_engine.dsl.catalog.RULES`, imported directly — the SDK
VENDORS `pipeline_engine` (`pyproject.toml` `packages = [...]`), so
there is ONE catalog, not a bundled JSON copy that could drift from the
validator whose errors it explains (decision #35 / review E1). The
freshness guard is a byte-identity test between the vendored
`pipeline_engine/dsl/catalog.py` and the monorepo's, not a regeneration
step someone has to remember. 49 KB of `explain` prose was unreachable
from every agent surface before this.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Callable
from importlib import resources

from keel import __version__ as _sdk_version
from keel.errors import KeelError
from keel.hosting import record_measured, record_outcome

# THE section splitter: a section read here and the search index (spec 08-search §5.1) split a doc one way, so every
# section the search names reads back (re-exported: tests and callers read them from this module)
from keel.search.build import doc_sections, section_slug  # noqa: F401

from . import _help_aliases, register
from ._base import OutcomeResult, OutcomeTool, ToolContext


_BUNDLED_KNOWLEDGE_DIRS = ("knowledge", "reference", "patterns")


def _normalize_topic(topic: str) -> str:
    """Canonical bundled-doc slug: lowercase snake_case.

    Users and agents reasonably guess `strategy-phases`, `Strategy Phases`,
    or `STRATEGY_PHASES` for `strategy_phases.md` — separators and case
    carry no meaning, so fold them instead of missing."""
    return topic.strip().lower().replace("-", "_").replace(" ", "_")


def _bundled_index() -> dict[str, tuple[str, str]]:
    from ._toolsets import research_topic_withheld, screen_topic_withheld

    """Normalized slug → (stem as the index lists it, subdir).

    Resolution goes through the same normalization as the request so the
    two sides cannot disagree: `_list_bundled_topics` advertises the RAW
    filename stem, the request is folded by `_normalize_topic`, and a raw
    stem that is not already canonical (`platform-operations.md`, the one
    hyphenated file in the corpus — Q-1456) used to be listed but never
    fetchable. Folding the filename too closes that gap for every file,
    present and future, without renaming anything in the shared corpus
    (`libs/pipeline_engine/reference/system`, which chat-api also loads).
    """
    index: dict[str, tuple[str, str]] = {}
    for subdir in _BUNDLED_KNOWLEDGE_DIRS:
        try:
            dir_ref = resources.files("keel.data").joinpath(subdir)
            if not dir_ref.is_dir():
                continue
            for entry in dir_ref.iterdir():
                if entry.name.endswith(".md"):
                    stem = entry.name[:-3]
                    if screen_topic_withheld(_normalize_topic(stem)):
                        continue  # the listed screens flag is off for this caller
                    if research_topic_withheld(_normalize_topic(stem)):
                        continue  # Research is not served to this caller (07 §4.10)
                    if level1_topic_withheld(_normalize_topic(stem)):
                        continue  # the level 1 tool it teaches does not exist for this caller (L2-63)
                    index.setdefault(_normalize_topic(stem), (stem, subdir))
        except (FileNotFoundError, ModuleNotFoundError):
            continue
    if _live_claims() is not None:
        # hip3-markets S06 §5.2.3: `markets` is a topic only in the caller's
        # live claims text; it is not a bundled file (assemble.MARKETS_TEXT).
        from pipeline_engine.reference.system.assemble import MARKETS_TOPIC

        index.setdefault(MARKETS_TOPIC, (MARKETS_TOPIC, "knowledge"))
    return index


#: L2-63: the topics that teach a level 1 tool, by the capability that tool is registered under. Such a topic is
#: served only where its tool exists: ``preferences`` (generated from ``libs/research/records.py``) where
#: ``keel_record`` is (``record.RECORDS_CAPABILITY``). R8W item 2 (host walk 2026-12-16b, claude.ai P7: a help search
#: for "how do I revoke or turn off a public share link" found nothing, and the agent sent the person to support):
#: ``shares`` (``libs/research/reference/shares.md``: the shares page, the shares tools, an expiry, the link's ref)
#: where the shares page and tools exist (``share_create.SHARES_CAPABILITY``; with level 1 off ``/share-links`` is the
#: 404, so the topic is not served and the help is today's).
LEVEL1_TOPICS: dict[str, str] = {"preferences": "records", "shares": "shares"}


def level1_topic_withheld(topic: str) -> bool:
    """Whether the (normalized) ``topic`` teaches a level 1 tool this caller is not served."""
    capability = LEVEL1_TOPICS.get(topic)
    if capability is None:
        return False
    from ._toolsets import level1_on

    return not level1_on(LEVEL1_TOPICS[topic])


def _live_claims() -> dict[str, str] | None:
    """The caller's live claims text, or ``None`` for ``crypto_only`` (HEAD's
    docs, byte for byte): hip3-markets S00 §3.8, bound per request."""
    from ._toolsets import served_live_claims

    return served_live_claims()


def _try_bundled(topic: str) -> tuple[str, str, str] | None:
    """Fetch a bundled doc by (already normalized) slug.

    Returns ``(body, subdir, listed_stem)`` — ``listed_stem`` is the
    spelling the index advertises and `keel://knowledge/{section}`
    resolves (``load_section`` opens ``{section}.md`` verbatim), so the
    result echoes THAT, never the folded request."""
    index = _bundled_index()
    hit = index.get(topic)
    if hit is None:
        # A doc's own declared name (Q-2504): a pattern doc says
        # `<!-- pattern: entry_exit -->`, a knowledge doc may say
        # `<!-- topic: universe -->`, and the name resolves to the file. A
        # file name always wins (the alias table never shadows an index key).
        alias = _declared_aliases(index).get(topic)
        hit = index.get(alias) if alias is not None else None
    if hit is None:
        return None
    stem, subdir = hit
    if subdir == "knowledge" and stem not in _RAW_KNOWLEDGE_SECTIONS and _live_claims() is not None:
        # The live text of a served section and the `markets` topic (S06
        # §5.2): the one owner of what a knowledge section serves, so
        # keel_help and keel://knowledge agree.
        from keel.data.knowledge import served_section

        return served_section(stem), subdir, stem
    try:
        ref = resources.files("keel.data").joinpath(subdir).joinpath(f"{stem}.md")
        return ref.read_text(encoding="utf-8"), subdir, stem
    except (FileNotFoundError, ModuleNotFoundError):
        return None


#: Knowledge sections a doc lookup reads as their FILE in every claims text:
#: `operating_core` is served through `_operating_core_result` (the base
#: document), so its listing summary stays the file's first heading.
_RAW_KNOWLEDGE_SECTIONS = frozenset({"operating_core"})


# A doc names itself in its first lines: a pattern doc with
# `<!-- pattern: x -->` (the name the pattern loaders key on), any doc with one
# or more `<!-- topic: x -->` (a name agents ask by that no file carries —
# `universe` for `universe_selection`). One syntax family, one reader.
_DECLARED_NAME = re.compile(r"<!--\s*(?:pattern|topic):\s*([A-Za-z0-9_\-]+)\s*-->")
_DECLARATION_HEAD_LINES = 5


def _read_bundled(stem: str, subdir: str) -> str:
    try:
        ref = resources.files("keel.data").joinpath(subdir).joinpath(f"{stem}.md")
        return ref.read_text(encoding="utf-8")
    except (FileNotFoundError, ModuleNotFoundError):
        return ""


def _declared_names(
    index: dict[str, tuple[str, str]],
    read: Callable[[str, str], str] = _read_bundled,
) -> list[tuple[str, str]]:
    """Every ``(declared slug, index key of the declaring doc)`` pair.

    Read off the docs themselves — the first lines' ``<!-- pattern: x -->``
    and ``<!-- topic: x -->`` headers — never a hand table, so the corpus
    describes itself (Q-2504; the founder's 2026-10-06 ruling). ``read`` is
    a seam for the duplicate-declaration guard's fixture, nothing else.
    """
    pairs: list[tuple[str, str]] = []
    for key, (stem, subdir) in index.items():
        head = "\n".join(read(stem, subdir).splitlines()[:_DECLARATION_HEAD_LINES])
        for match in _DECLARED_NAME.finditer(head):
            pairs.append((_normalize_topic(match.group(1)), key))
    return pairs


def declaration_conflicts(
    pairs: list[tuple[str, str]], index: dict[str, tuple[str, str]]
) -> list[str]:
    """Declarations that cannot resolve as written — the shadowing guard.

    Two docs declaring one name (only one could win, silently), or a
    declared name that is ANOTHER doc's file name (the file name wins, so
    the declaration is dead). Empty on a healthy corpus; asserted empty by
    ``tests/test_help_declared_names.py`` rather than raised at request time,
    so a corpus mistake reds CI and never a user's lookup.
    """
    owners: dict[str, set[str]] = {}
    for alias, key in pairs:
        owners.setdefault(alias, set()).add(key)
    problems = [
        f"{alias!r} declared by {sorted(keys)}"
        for alias, keys in sorted(owners.items())
        if len(keys) > 1
    ]
    problems += [
        f"{alias!r} declared by {key!r} is the file name of another doc"
        for alias, key in pairs
        if alias != key and alias in index
    ]
    return problems


def _declared_aliases(index: dict[str, tuple[str, str]]) -> dict[str, str]:
    """Declared-name slug → the index key of the doc that declares it.

    A declared name equal to some index key adds nothing — the file name
    wins. Collisions are a test failure (:func:`declaration_conflicts`).
    """
    aliases: dict[str, str] = {}
    for alias, key in _declared_names(index):
        if alias != key and alias not in index:
            aliases.setdefault(alias, key)
    return aliases


def _docs_mentioning(term: str, limit: int = 3) -> list[str]:
    """The bundled docs that mention ``term`` as a word, best first (Q-2504).

    A concept with no doc named after it (``Execution``, ``Globals``) is
    still documented somewhere; a miss names where. Separators fold like the
    topic itself (``top volume`` matches ``top_volume``). A doc whose own
    NAME contains the word comes first (``universe`` → ``universe_selection``
    ahead of ``data_loading``, which says it more often); then a hit in a
    heading or a bold definition, then by count. Empty when nothing mentions
    it — the caller still raises not_found; nothing is guessed.
    """
    words = [w for w in re.split(r"[\s_\-]+", term.strip()) if w]
    if not words:
        return []
    pattern = re.compile(
        r"(?<![A-Za-z0-9])" + r"[\s_\-]+".join(map(re.escape, words)) + r"(?![A-Za-z0-9])",
        re.IGNORECASE,
    )
    folded = [w.lower() for w in words]
    scored: list[tuple[int, int, int, str]] = []
    for stem, subdir in _bundled_index().values():
        name = [w for w in re.split(r"[_\-]+", stem.lower()) if w]
        named = any(name[i : i + len(folded)] == folded for i in range(len(name)))
        body = _read_bundled(stem, subdir)
        hits = pattern.findall(body)
        if not hits and not named:
            continue
        defined = any(
            pattern.search(line)
            for line in body.splitlines()
            if line.lstrip().startswith("#") or "**" in line
        )
        scored.append((0 if named else 1, 0 if defined else 1, -len(hits), stem))
    return [row[-1] for row in sorted(scored)[:limit]]


def _bundled_resource_uri(topic: str, subdir: str) -> str | None:
    if subdir == "reference":
        return f"keel://dsl/reference/{topic}"
    if subdir == "knowledge":
        return f"keel://knowledge/{topic}"
    return None


# Reserved topics that route into `keel.skills` rather than `keel.data`.
# `skills` is asserted NOT to be a bundled doc name by
# tests/test_outcomes_skills_topic.py, so this namespace shadows nothing.
_SKILLS_TOPIC = "skills"
_SKILL_PREFIX = "skill:"


def _normalize_skill_name(name: str) -> str:
    """Canonical bundled-skill slug: lowercase kebab-case.

    The mirror of :func:`_normalize_topic` for the skill namespace —
    skill slugs are kebab-case (`strategy-creation`), so separators
    fold the other way. Same reasoning: case and separator style carry
    no meaning, so `Strategy_Creation` must not miss."""
    return name.strip().lower().replace("_", "-").replace(" ", "-")


def _skill_names() -> tuple[str, ...]:
    """Bundled skill names this caller is served.

    The listed profile hides exactly what the prompts hide for the same
    caller, by reading the same ``caller_excluded_skills`` answer (spec 01
    R2; the caller's own level 1 state, so a level 1 reader is served
    ``deploy-and-monitor``'s level 1 text here as in ``prompts/list`` and
    ``skills/list``, agent-surface-quality F4) — there is deliberately no
    second list here. Imports are function-local: ``keel.mcp.server``
    pulls in fastmcp, and the CLI keeps that off its startup path.
    """
    from keel.mcp.server import caller_excluded_skills
    from keel.skills import BUNDLED_SKILLS

    excluded = caller_excluded_skills()
    return tuple(name for name in BUNDLED_SKILLS if name not in excluded)


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _skill_rows() -> list[dict]:
    """`name` + one-line `description` per visible skill.

    The §11 session-start shape: enough to pick one, not the body. The
    field set is deliberately IDENTICAL to what `_register_skill_prompts`
    publishes (name + one-line description), so the tool path and
    `prompts/list` agree on content as well as membership. `trigger` is
    excluded on purpose: some triggers cross-reference by name a skill
    the listed profile hides, and an index that rendered them would
    point a listed agent at a skill it cannot load. Triggers stay
    available through `keel skills list` and inside the composed body.
    """
    from keel.mcp.server import LISTED_LEVEL1_ADMITTED_SKILLS
    from keel.skills import load_skill

    from ._toolsets import is_listed_profile, level1_on

    rows = []
    for name in _skill_names():
        skill = load_skill(name)
        if is_listed_profile() and name in LISTED_LEVEL1_ADMITTED_SKILLS:
            # Only a level 1 reader is served this skill on listed: describe it by the caller's reader's text, as
            # `prompts/list` and the Skills extension do (the off description walks into a live deployment).
            skill = skill.for_reader(level1_on())
        rows.append({"name": skill.name, "description": _one_line(skill.description)})
    return rows


def _render_skill_rows(rows: list[dict]) -> str:
    """Markdown rendering of the skill list, for hosts that show text."""
    lines = [
        "# Keel agent skills",
        "",
        'Call `keel_help` again with `topic="skill:<name>"` to load one in full.',
        "",
    ]
    for row in rows:
        lines.append(f"- **{row['name']}** — {row['description']}")
    return "\n".join(lines) + "\n"


def _skills_index_result() -> OutcomeResult:
    rows = _skill_rows()
    return OutcomeResult(
        run_id=None,
        hero_url=None,
        share_url=None,
        extra={
            "topic": _SKILLS_TOPIC,
            "source": "skills",
            "skills": rows,
            "body": _render_skill_rows(rows),
            "info": (
                f"{len(rows)} bundled skills. Call again with "
                '`topic="skill:<name>"` to load one in full — the same '
                "content this server registers as MCP prompts, reachable "
                "as a tool call when a client cannot list prompts."
            ),
        },
    )


def _skill_result(requested: str) -> OutcomeResult:
    """Fetch one composed skill, or raise `not_found`.

    A skill hidden on this profile is indistinguishable from one that
    does not exist: it is absent from `available` and therefore from
    the did-you-mean suggestions too."""
    from keel.skills import compose_skill, served_level1

    from ._toolsets import level1_on

    name = _normalize_skill_name(requested)
    available = list(_skill_names())
    if name not in available:
        close = difflib.get_close_matches(name, available, n=3, cutoff=0.5)
        did_you_mean = f"Did you mean: {', '.join(close)}? " if close else ""
        raise KeelError(
            f"Skill not found: {requested!r}.",
            error_code="not_found",
            exit_code=3,
            suggestion=(
                f"{did_you_mean}Known skills: {', '.join(available)}. "
                'Call `keel_help` with `topic="skills"` for the full list.'
            ),
        )
    return OutcomeResult(
        run_id=None,
        hero_url=None,
        share_url=None,
        extra=_with_sections(
            {
                "topic": f"{_SKILL_PREFIX}{name}",
                "skill": name,
                "source": "skill",
                "body": compose_skill(name, level1=served_level1(name, level1_on())),
            }
        ),
    )


# ── The explain channel: `rules` and `rule:<CODE>` ──────────────────────
#
# Reserved like `skills` / `skill:` and asserted (in
# tests/test_help_rule_explain.py) not to collide with a bundled doc stem.
_RULES_TOPIC = "rules"
_RULE_PREFIX = "rule:"

# Related pull-tier topics by validator pass — a small static map beside the
# channel, never a hand-typed row per rule (94+ rules, one drift source each).
# Passes are the catalog's own `passes` field; the families follow the
# validator's pass semantics, checked against the live grouping. Every topic
# named here is a SERVED doc: `component_versioning` (chat-tool protocol)
# moved to Keel's in-app corpus (mcp-conversion 05 §3.1) and is no longer a
# topic this server can return, so the lock/version passes point at the DSL
# reference alone.
_RELATED_BY_PASS: dict[str, tuple[str, ...]] = {
    # Pass 0 is the PARSER (Q-1695, 2026-09-22): the tier migration lands in.
    # `dsl_syntax` is the grammar it enforces; `strategy_paths` is where the
    # four-declaration shape the legacy form migrates TO is taught.
    "0": ("dsl_syntax", "strategy_paths"),
    "pre": ("dsl_syntax",),
    "1": ("dsl_syntax",),
    "2": ("dsl_syntax",),
    "3": ("dsl_syntax",),
    "4": ("dsl_syntax",),
    # Pass 4u is the position-layer upgrade offer (POSITION_UPGRADE_AVAILABLE,
    # spec 04-R9): a deprecated position group and its TradeManager rewrite.
    # Spec 05 names `entry_exit_patterns` as its topic once lane L5 serves it;
    # until then the composition and mistakes references are the honest pair.
    "4u": ("composition_mechanics", "mistakes"),
    "5": ("dsl_syntax", "mistakes"),
    "6": ("types", "composition_mechanics"),
    "7": ("mistakes", "composition_mechanics"),
    "8": ("slots", "composition_mechanics"),
    "9": ("dsl_syntax", "universe_selection"),
    "9.resampler": ("composition_mechanics", "data_loading"),
    # Pass 2b is the size ceiling (PIPELINE_TOO_LARGE, Q-7058): how a strategy composes is what grows it.
    "2b": ("composition_mechanics", "mistakes"),
    # Pass "cap" is the issue list's own ceiling (ISSUES_TRUNCATED, Q-7067): the DSL reference and the
    # structural-mistake catalog, as for a rule with no pass.
    "cap": ("dsl_syntax", "mistakes"),
}
# Rules the catalog gives no pass (blob, lock, parse and runtime codes): the
# DSL reference plus the structural-mistake catalog is the honest pair.
_RELATED_DEFAULT: tuple[str, ...] = ("dsl_syntax", "mistakes")


def _normalize_rule_code(code: str) -> str:
    """Canonical catalog code: UPPER_SNAKE.

    The mirror of :func:`_normalize_topic` for the rule namespace. An
    agent pasting `rule:type-mismatch` out of prose must not miss a code
    the validator spells `TYPE_MISMATCH`.
    """
    return code.strip().upper().replace("-", "_").replace(" ", "_")


def _enum_value(value) -> str:
    """Render a catalog enum (or plain string) as its wire value."""
    return str(getattr(value, "value", value))


def _rule_stage(rule) -> str:
    """The staging stage of a rule's severity ramp: the catalog's own word.

    A DORMANT code is declared and never emitted (structural silence,
    catalog spec 05 §2.2), so `severity_for` REFUSES to resolve one — a
    dormant rule has no severity the validator would ever report. The
    channel still serves it, with `severity: null` and the stage said out
    loud, because an agent that reads a code in a spec or a draft should
    learn that it cannot fire yet rather than get a miss.

    Enumerated, not caught: only "no staging key" and the kind-(c)
    flow-shape entries (which carry no severity by design) are stages of
    their own. Any other resolution failure is a catalog defect and is
    allowed to raise.
    """
    from pipeline_engine.dsl.catalog import STAGED_CHANGES

    key = rule.staged_by
    if not key:
        return "promoted"
    change = STAGED_CHANGES.get(key)
    if change is None or change.kind == "flow-shape":
        return "promoted"
    return _enum_value(change.stage)


def _related_topics(rule) -> tuple[str, ...]:
    """Pull-tier topics to read beside this code, in pass order."""
    out: dict[str, None] = {}
    for pass_id in rule.passes:
        for topic in _RELATED_BY_PASS.get(str(pass_id), ()):
            out.setdefault(topic, None)
    if not out:
        for topic in _RELATED_DEFAULT:
            out.setdefault(topic, None)
    return tuple(out)


def explain_for(code: str) -> dict:
    """Return the catalog's full explanation of one validation issue code.

    The ONE owner of the explain channel's payload (W5 P6): `keel_help`
    renders it here and any other surface that explains a code reads the
    same function, so a code cannot mean two things on two surfaces.

    `severity` is the value the validator would actually report —
    `severity_for`, with the rule's override and ceiling applied — not
    the raw category, because the category is what an agent gets wrong.
    `suggestion_template` is returned with its placeholders UNRENDERED:
    the caller already holds the rendered one on the issue, and the
    template is what tells it which fields the suggestion depends on.

    Raises ``KeyError`` for an unknown code; the tool path turns that
    into a `not_found` envelope with close matches.
    """
    from pipeline_engine.dsl.catalog import RULES, severity_for

    rule = RULES[_normalize_rule_code(code)]
    stage = _rule_stage(rule)
    severity = None if stage == "dormant" else severity_for(rule)
    payload = {
        "topic": f"{_RULE_PREFIX}{rule.code}",
        "source": "rule",
        "code": rule.code,
        "category": _enum_value(rule.category),
        "severity": severity,
        "stage": stage,
        "status": _enum_value(rule.status),
        "summary": rule.summary,
        "message_template": rule.message_template,
        "suggestion_template": rule.suggestion_template,
        "template_params": list(rule.template_params),
        "explain": rule.explain,
        "applicability": _enum_value(rule.applicability),
        "passes": [str(p) for p in rule.passes],
        "surfaces": [_enum_value(sf) for sf in rule.surfaces],
        "promote_in_production": bool(rule.promote_in_production),
        "recoverable": bool(rule.recoverable),
        "related": list(_related_topics(rule)),
    }
    payload["body"] = _render_rule_body(payload)
    return payload


def _render_rule_body(rule: dict) -> str:
    """Markdown rendering for text-showing hosts (as `_render_skill_rows`)."""
    severity = rule["severity"] or "not emitted"
    lines = [f"# {rule['code']} — {severity} ({rule['category']})", ""]
    if rule["stage"] == "dormant":
        lines += [
            "This code's severity ramp is **dormant**: it is declared and the "
            "validator never emits it yet, so you will not meet it in a result.",
            "",
        ]
    if rule["status"] != "active":
        lines += [
            f"This code is **{rule['status']}**; it is served so an older error in a "
            "pasted trace still explains itself.",
            "",
        ]
    lines += [rule["summary"], ""]
    lines.append(f"**Message:** {rule['message_template']}")
    if rule["suggestion_template"]:
        lines.append(f"**Suggestion:** {rule['suggestion_template']}")
    if rule["promote_in_production"]:
        lines.append(
            "**Note:** a warning while you iterate; an error once the strategy runs in production."
        )
    lines += ["", "## Why", "", rule["explain"].strip(), "", "## Related", ""]
    lines += [f'- `keel_help(topic="{topic}")`' for topic in rule["related"]]
    return "\n".join(lines) + "\n"


# ── The study catalog: `rule:STUDY_<CODE>` (research spec 14 §3.6; Q-8792) ──
#
# A study plan's issues carry the study checker's codes (`libs/research/rules.py`,
# pinned to research spec 01 §7.2), a second registry beside the strategy
# validator's. Until Q-8792 `rule:<CODE>` read the strategy catalog only, so
# `rule:STUDY_PLAN_HISTORY` answered "Rule not found" while a not-ready plan's
# next step names exactly that topic. The SDK does not vendor `libs/research`,
# so the catalog rides as generated data (`build_data.py` copies
# `libs/research/fixtures/study_rule_catalog.json`, byte for byte; freshness in
# tests/test_research_data.py). Served where Research is served, as its help
# topics are.
_STUDY_CODE_PREFIX = "STUDY_"

# The study checker's passes (research spec 01 §7): what each one reads.
_STUDY_PASS_READS: dict[str, str] = {
    "1": "the document's form",
    "2": "its subjects",
    "3": "its run: days, coins and costs",
    "4": "its steps",
    "5": "its bars",
    "6": "its views",
    "7": "the plan, when one is formed",
}
_STUDY_RELATED: tuple[str, ...] = ("research", "research_steps")


def _study_rules() -> dict[str, dict]:
    """The study catalog's rules by code, or none where Research is not served for this request."""
    import json

    from ._toolsets import research_served

    if not research_served():
        return {}
    data = json.loads(
        resources.files("keel.data").joinpath("research_rule_catalog.json").read_text("utf-8")
    )
    return {
        code: rule
        for code, rule in data.items()
        if code.startswith(_STUDY_CODE_PREFIX) and isinstance(rule, dict)
    }


def study_explain_for(code: str) -> dict:
    """One study code's explanation, in the payload shape :func:`explain_for` gives a strategy code: its summary,
    its words (``message_template``), its fix (``suggestion_template``) and the pass it belongs to. ``severity`` is
    the catalog's resolved one. Raises ``KeyError`` for a code the study catalog does not hold."""
    rule = _study_rules()[_normalize_rule_code(code)]
    code = _normalize_rule_code(code)
    payload = {
        "topic": f"{_RULE_PREFIX}{code}",
        "source": "rule",
        "family": "study",
        "code": code,
        "category": str(rule.get("category") or ""),
        "severity": rule.get("severity"),
        "stage": "promoted" if not rule.get("staged_by") else "staged",
        "status": str(rule.get("status") or ""),
        "summary": str(rule.get("summary") or ""),
        "message_template": str(rule.get("message_template") or ""),
        "suggestion_template": str(rule.get("suggestion_template") or ""),
        "template_params": list(rule.get("template_params") or ()),
        "explain": str(rule.get("explain") or ""),
        "applicability": str(rule.get("applicability") or ""),
        "passes": [str(p) for p in rule.get("passes") or ()],
        "surfaces": [str(sf) for sf in rule.get("surfaces") or ()],
        "promote_in_production": bool(rule.get("promote_in_production")),
        "recoverable": bool(rule.get("recoverable")),
        "related": list(_STUDY_RELATED),
    }
    payload["body"] = _render_study_rule_body(payload)
    return payload


def _placeholder_only(template: str) -> bool:
    """A template that is one placeholder (``{message}``, ``{fix}``): the words are written per issue."""
    text = template.strip()
    return text.startswith("{") and text.endswith("}") and text.count("{") == 1


def _render_study_rule_body(rule: dict) -> str:
    """Markdown for text-showing hosts: the summary, the words, the fix and the pass, then the topics beside it."""
    lines = [f"# {rule['code']} — {rule['severity'] or 'not emitted'} ({rule['category']})", ""]
    lines += [rule["summary"], ""]
    message, fix = rule["message_template"], rule["suggestion_template"]
    if message and not _placeholder_only(message):
        lines.append(f"**Message:** {message}")
    if fix and not _placeholder_only(fix):
        lines.append(f"**Fix:** {fix}")
    if _placeholder_only(message) or _placeholder_only(fix):
        lines.append("The issue itself carries the words and the fix for the value it met.")
    reads = [
        f"pass {p} ({_STUDY_PASS_READS[p]})" if p in _STUDY_PASS_READS else f"pass {p}"
        for p in rule["passes"]
    ]
    if reads:
        lines.append(f"**Checked in:** {', '.join(reads)} of a study's check.")
    why = rule["explain"].strip()
    if why and why != rule["summary"].strip():
        lines += ["", "## Why", "", why]
    lines += ["", "## Related", ""]
    lines += [f'- `keel_help(topic="{topic}")`' for topic in rule["related"]]
    return "\n".join(lines) + "\n"


def _study_rule_rows() -> list[dict]:
    """The study catalog as the ``rules`` index lists it (empty where Research is not served)."""
    return [
        {
            "code": code,
            "severity": rule.get("severity"),
            "stage": "promoted" if not rule.get("staged_by") else "staged",
            "category": str(rule.get("category") or ""),
            "status": str(rule.get("status") or ""),
            "summary": str(rule.get("summary") or ""),
        }
        for code, rule in sorted(_study_rules().items())
    ]


def _rules_index_result() -> OutcomeResult:
    """Every code with its severity and one-line summary.

    The role `skills` plays for skills: an agent that has a SYMPTOM and
    no code can find the code, and one that has a code can see it exists
    before spending a call on it.
    """
    from pipeline_engine.dsl.catalog import RULES, severity_for

    rows = []
    for _code, rule in sorted(RULES.items()):
        stage = _rule_stage(rule)
        rows.append(
            {
                "code": rule.code,
                "severity": None if stage == "dormant" else severity_for(rule),
                "stage": stage,
                "category": _enum_value(rule.category),
                "status": _enum_value(rule.status),
                "summary": rule.summary,
            }
        )
    lines = [
        "# Keel validation issue codes",
        "",
        'Call `keel_help` again with `topic="rule:<CODE>"` for one code\'s message, '
        "suggestion and lesson.",
        "",
    ]
    lines += [
        f"- **{r['code']}** — {r['severity'] or 'not emitted'} · {r['summary']}" for r in rows
    ]
    # Q-8792: the study checker's codes, the second family (where Research is served). `rules` stays the strategy
    # validator's list, as every reader of it expects; the study rows ride beside it.
    study = _study_rule_rows()
    if study:
        lines += ["", "## Study issue codes", ""]
        lines += [
            f"- **{r['code']}** — {r['severity'] or 'not emitted'} · {r['summary']}" for r in study
        ]
    info = (
        f"{len(rows)} validation issue codes. Every issue a compose or push "
        'result carries names one; `topic="rule:<CODE>"` explains it.'
    )
    if study:
        info += (
            f" {len(study)} study issue codes (STUDY_*) follow them: every issue a study plan "
            "carries names one."
        )
    return OutcomeResult(
        run_id=None,
        hero_url=None,
        share_url=None,
        extra={
            "topic": _RULES_TOPIC,
            "source": "rules",
            "rules": rows,
            **({"study_rules": study} if study else {}),
            "body": "\n".join(lines) + "\n",
            "info": info,
        },
    )


def _rule_result(requested: str) -> OutcomeResult:
    """Explain one code, or raise `not_found` with close matches.

    A `deprecated` or `reserved` code is FOUND — its `status` says so and
    the body opens with it — so an old error in a pasted trace still
    explains itself instead of looking like a typo.
    """
    from pipeline_engine.dsl.catalog import RULES

    code = _normalize_rule_code(requested)
    try:
        payload = explain_for(code)
    except KeyError:
        # Q-8792: a study plan's issue carries the study checker's code, the second family.
        study = _study_rules()
        if code in study:
            return OutcomeResult(
                run_id=None, hero_url=None, share_url=None, extra=study_explain_for(code)
            )
        known = sorted(RULES)
        close = difflib.get_close_matches(code, [*known, *sorted(study)], n=3, cutoff=0.5)
        did_you_mean = f"Did you mean: {', '.join(close)}? " if close else ""
        study_known = f" Study codes include: {', '.join(sorted(study)[:10])}." if study else ""
        raise KeelError(
            f"Rule not found: {requested!r}.",
            error_code="not_found",
            exit_code=3,
            suggestion=(
                f"{did_you_mean}Known codes include: {', '.join(known[:20])}.{study_known} "
                f'Call `keel_help` with `topic="rules"` for the full index. '
                f"This is keel-trade {_sdk_version}; a code added after it was "
                f"published is not in its catalog."
            ),
        ) from None
    return OutcomeResult(run_id=None, hero_url=None, share_url=None, extra=payload)


# ── Research's steps: `step:<Name>` (07 §4.10, §4.12) ───────────────────

_STEP_PREFIX = "step:"


def _step_catalog() -> dict:
    """STEP-B's generated step catalog, bundled by build_data.py."""
    import json

    return json.loads(
        resources.files("keel.data").joinpath("research_step_catalog.json").read_text("utf-8")
    )


def _step_pages() -> dict:
    """Each step's ``step:<Name>`` page, rendered by libs/research's one renderer (``research.steps.catalog.
    render_step_md``, which chat-api's ``get_step`` also serves) and bundled by build_data.py."""
    import json

    return json.loads(
        resources.files("keel.data").joinpath("research_step_pages.json").read_text("utf-8")
    )


def _step_result(name: str) -> OutcomeResult:
    from ._toolsets import research_topic_withheld

    steps = (
        {}
        if research_topic_withheld(_STEP_PREFIX + name)
        else {s["name"]: s for s in _step_catalog().get("steps", [])}
    )
    step = steps.get(name)
    if step is None:
        close = difflib.get_close_matches(name, sorted(steps), n=3, cutoff=0.6)
        did_you_mean = f"Did you mean: {', '.join(close)}? " if close else ""
        raise KeelError(
            f"Help topic not found: {_STEP_PREFIX + name!r}.",
            error_code="not_found",
            exit_code=3,
            suggestion=f'{did_you_mean}`topic="research_steps"` lists every step.'
            if steps
            else None,
        )
    return OutcomeResult(
        run_id=None,
        hero_url=None,
        share_url=None,
        extra={"topic": _STEP_PREFIX + name, "body": _step_pages()[name], "source": "bundled"},
    )


# ── Help by section: `topic="research#study-types"` (L2-62; level 2 spec 02 §8.4) ─────────────────
#
# Whole topics were read to find one fact (W09 Opus at 313 KB, J04's six topics of 12 to 35 KB). A doc's `##` and
# `###` headings are its sections: `<topic>#<section>` returns one, from its heading to the next heading of the same
# or a higher level, and a whole-topic answer lists them as the strings that read them. The answer teaches the form,
# so no description text is added (QD-85). A heading inside a fenced code block is code, not a section.

_SECTION_MARK = "#"
_FENCE = re.compile(r"^\s*(```|~~~)")
#: A whole topic lists its sections when it has at least this many (one section is the topic itself).
_SECTIONS_LISTED_MIN = 2
#: The answers whose ``body`` has sections a read can address: a bundled doc or step page, a skill, a rule (F138).
_SECTIONED_SOURCES = frozenset({"bundled", "skill", "rule"})


def section_topics(listed: str, body: str) -> list[str]:
    """The strings that read each section of a doc served as ``listed``; none for a doc of fewer than two."""
    sections = doc_sections(body)
    if len(sections) < _SECTIONS_LISTED_MIN:
        return []
    return [f"{listed}{_SECTION_MARK}{slug}" for slug, _title, _text in sections]


def _with_sections(extra: dict) -> dict:
    """A whole doc's answer with its sections listed (``sections``), when it has two or more."""
    listed = section_topics(str(extra["topic"]), str(extra["body"]))
    return {**extra, "sections": listed} if listed else extra


def _section_result(topic: str) -> OutcomeResult:
    """One section of a doc, or ``not_found`` naming the doc's sections."""
    base, _mark, anchor = topic.partition(_SECTION_MARK)
    whole = _resolve({"topic": base}, whole=True) if base.strip() else None
    extra = whole.extra if whole is not None and isinstance(whole.extra, dict) else {}
    if extra.get("source") not in _SECTIONED_SOURCES or not isinstance(extra.get("body"), str):
        raise KeelError(
            f"Help topic not found: {topic!r}.",
            error_code="not_found",
            exit_code=3,
            suggestion=(
                f"`{_SECTION_MARK}` reads a section of a document topic, a skill or a rule: "
                "`research#study-types`, `skill:<name>#<section>`."
            ),
        )
    listed = str(extra["topic"])
    sections = doc_sections(extra["body"])
    want = section_slug(anchor)
    hit = next((s for s in sections if s[0] == want), None)
    if hit is None:
        known = [f"{listed}{_SECTION_MARK}{slug}" for slug, _title, _text in sections]
        raise KeelError(
            f"Help topic not found: {topic!r}.",
            error_code="not_found",
            exit_code=3,
            suggestion=(
                f"The sections of {listed}: {', '.join(known)}."
                if known
                else f"{listed} has no sections; `topic={listed!r}` reads it whole."
            ),
        )
    slug, _title, text = hit
    section = {"topic": f"{listed}{_SECTION_MARK}{slug}", "body": text, "source": extra["source"]}
    if _retrieval_served():
        reads = next_reads(text, exclude=section["topic"])
        if reads:
            section["next"] = reads
    if (
        "components" in extra
    ):  # L2-74: a pattern section's block names the components of that section's code
        section["components"] = pattern_contracts(text)
    return OutcomeResult(
        run_id=None,
        hero_url=None,
        share_url=None,
        resource_uri=whole.resource_uri if whole is not None else None,
        extra=section,
    )


#: L2-87 (A-25; J06, W05: three calls): a topic name that reads one section of another doc. ``refresh`` reads the
#: screen topic's section on auto-refresh: how often a saved screen refreshes and what a refresh spends.
SECTION_ALIASES: dict[str, str] = {
    "refresh": "screener#refreshing-a-screen",
    "auto_refresh": "screener#refreshing-a-screen",
}


#: F138: what the no-topic listing says about section reads, on every account.
SECTION_INFO = (
    ' `topic="<topic>#<section>"` reads one section of a topic, and of a skill or a rule '
    '(`topic="skill:<name>#<section>"`).'
)


def _refresh_info() -> str:
    """F138: the listing names the ``refresh`` topic where the screen topic it reads is served."""
    target = SECTION_ALIASES["refresh"].partition(_SECTION_MARK)[0]
    if _try_bundled(_normalize_topic(target)) is None:
        return ""
    return ' `topic="refresh"` reads how often a saved screen refreshes and what a refresh spends.'


def _alias_result(asked: str, target: str) -> OutcomeResult:
    """``target``'s section for the alias ``asked``; a miss names the topic that was asked for."""
    try:
        return _section_result(target)
    except KeelError as err:
        if err.error_code != "not_found":
            raise
        raise KeelError(
            f"Help topic not found: {asked!r}.",
            error_code="not_found",
            exit_code=3,
            suggestion=err.suggestion,
        ) from None


# ── Names agents ask by that no doc carries (Q-11068) ──────────────────────────────────────────────────────────────
#
# The 90-day keel_help misses (lane RC-A, recovered from the audit's argument hashes): agents asked `overview`, `docs`,
# `monitoring`, `wallet`, `graduation`, `metrics`, and a topic in a namespace (`skill:entry_exit` ×15,
# `rule:ON_CHANGE_TOLERANCE`). Each name is answered by what covers it, never by a guess at a doc: the listing, the
# first SERVED skill or topic of a short ordered list, or the topic a namespace miss names. A doc's file name or
# declared name always wins (these are read only after the bundled lookup misses).

#: Names that mean the no-topic listing.
LISTING_TOPICS: frozenset[str] = frozenset(
    {"overview", "docs", "doc", "documentation", "help", "index", "topics", "contents"}
)

#: A name no doc carries → the addresses that cover it, best first; the first one this caller is served answers.
#: The listed profile hides ``deploy-and-monitor`` (``LISTED_EXCLUDED_SKILLS``), so each name it leads has a
#: fallback served there: ``operating_core`` says what the connector does with wallets, and ``portfolio-review``
#: reads a paper book's standing. ``agent`` (Q-11191): agents helping a user go live ask for the Hyperliquid agent
#: wallet; no skill mentions it, and ``operating_core`` (every profile) says real capital is a web-app step (the
#: listed profile's also says this connector connects no wallet).
TOPIC_ALIASES: dict[str, tuple[str, ...]] = {
    "agent": ("operating_core",),
    "agents": ("operating_core",),
    "agent_wallet": ("operating_core",),
    "monitoring": ("skill:portfolio-review",),
    "monitor": ("skill:portfolio-review",),
    "live_monitoring": ("skill:portfolio-review",),
    "wallet": ("skill:deploy-and-monitor", "operating_core"),
    "wallets": ("skill:deploy-and-monitor", "operating_core"),
    "graduation": ("skill:deploy-and-monitor", "skill:portfolio-review"),
    "graduate": ("skill:deploy-and-monitor", "skill:portfolio-review"),
    "metrics": ("skill:backtest-and-analyze",),
}


def _served(address: str) -> bool:
    """Whether this caller is served ``address`` (a ``skill:<name>`` or a topic, either with a ``#section``), with no
    read of its body."""
    address = address.partition(_SECTION_MARK)[0]
    if address.startswith(_SKILL_PREFIX):
        return _normalize_skill_name(address[len(_SKILL_PREFIX) :]) in _skill_names()
    if (
        address == "operating_core"
    ):  # the base document, served on every profile (`_operating_core_result`)
        return True
    return _normalize_topic(address) in _bundled_index()


def _nearest_served(normalized: str) -> str | None:
    """The first address :data:`TOPIC_ALIASES` names for ``normalized`` that this caller is served, or None."""
    return next((a for a in TOPIC_ALIASES.get(normalized, ()) if _served(a)), None)


def _as_asked(result: OutcomeResult, asked: str, said: str) -> OutcomeResult:
    """``result`` answering a name it does not carry: ``asked`` echoes the name, and ``said`` leads the note."""
    extra = dict(result.extra) if isinstance(result.extra, dict) else {}
    kept = extra.get("note")
    extra["asked"] = asked
    extra["note"] = f"{said} {kept}" if isinstance(kept, str) and kept else said
    return OutcomeResult(
        run_id=result.run_id,
        hero_url=result.hero_url,
        share_url=result.share_url,
        resource_uri=result.resource_uri,
        extra=extra,
    )


def _namespace_close(prefix: str, name: str) -> list[str]:
    """The namespace's own near matches of ``name`` (its did-you-mean), for :func:`_namespace_or_topic`."""
    if prefix == _SKILL_PREFIX:
        return difflib.get_close_matches(
            _normalize_skill_name(name), list(_skill_names()), n=1, cutoff=0.5
        )
    from pipeline_engine.dsl.catalog import RULES

    known = [*RULES, *_study_rules()]
    return difflib.get_close_matches(_normalize_rule_code(name), known, n=1, cutoff=0.5)


def _namespace_or_topic(topic: str, prefix: str, *, whole: bool = False) -> OutcomeResult:
    """``skill:<name>`` or ``rule:<CODE>``; when the namespace has no such name, the topic it names (Q-11068:
    ``skill:entry_exit`` was asked 15 times and is the ``entry_exit_patterns`` topic). A topic answers with ``asked``
    and a note that it is a topic. Words that name no topic answer with the passages that match only when the
    namespace has no near match (a typo of a skill keeps the skill's did-you-mean). Anything else is the namespace's
    own ``not_found``, as before."""
    name = topic[len(prefix) :]
    read = _skill_result if prefix == _SKILL_PREFIX else _rule_result
    try:
        return read(name)
    except KeelError as err:
        if err.error_code != "not_found" or not name.strip():
            raise
        refused = err
    try:
        answered = _resolve({"topic": name.strip()}, whole=whole)
    except KeelError:
        raise refused from None
    extra = answered.extra if isinstance(answered.extra, dict) else {}
    kind = (
        'a skill (topic="skills" lists the skills)'
        if prefix == _SKILL_PREFIX
        else 'a rule code (topic="rules" lists the codes)'
    )
    if isinstance(extra.get("topic"), str):
        said = f"{name.strip()!r} is not {kind}; this is the {extra['topic']} topic."
        return _as_asked(answered, topic, said)
    if "matches" in extra and not _namespace_close(prefix, name):
        return _as_asked(answered, topic, f"{name.strip()!r} is not {kind}.")
    raise refused from None


def _listing_asked(result: OutcomeResult) -> bool:
    """Whether ``result`` is the listing answering one of :data:`LISTING_TOPICS` (the audit records ``(index)``)."""
    extra = result.extra if isinstance(result.extra, dict) else {}
    return "topics" in extra and "topic" not in extra and "asked" in extra


# ── Execution's settings (FR1 lane P; J08 answers 24, 25 and J07 10, 12) ─────────────────────────────
#
# ``keel_help(topic="execution")`` and its neighbours answered an outline of ``dsl_syntax`` (or a miss), and nothing
# served said what ``buffer_threshold``, ``buffer_mode``, ``rebalance_method`` or ``min_trade_size`` do. The answer
# is rendered from ``pipeline_engine.dsl.spec.EXECUTION_PARAM_META``, the one table the Python validator, the editor's
# validator and ``/components/metadata`` already read, so it cannot drift from what a save accepts. Every account.

EXECUTION_TOPIC = "execution"
EXECUTION_TOPICS: frozenset[str] = frozenset(
    {
        "execution",
        "execution.rebalance",
        "execution_settings",
        "rebalance",
        "buffered",
        "buffer",
        "buffer_threshold",
        "buffer_mode",
        "rebalance_method",
        "min_trade_size",
        "on_change_tolerance",
    }
)


def _number(value: object) -> str:
    return f"{value:g}" if isinstance(value, float) else str(value)


def _execution_line(name: str, meta: dict) -> str:
    """One setting as served: what it takes, its default, the modes it applies in, then the table's own words."""
    if meta.get("type") == "select":
        takes = "one of " + ", ".join(f"`{o}`" for o in meta.get("options") or [])
    else:
        low, high = meta.get("min"), meta.get("max")
        bound = (
            f"a number above {_number(low)}"
            if meta.get("min_exclusive")
            else f"a number from {_number(low)}"
            if low is not None
            else "a number"
        )
        takes = bound + (f" to {_number(high)}" if high is not None else "")
        typical = meta.get("typical")
        if isinstance(typical, list) and len(typical) == 2:
            takes += f" (typically {_number(typical[0])} to {_number(typical[1])})"
    default = meta.get("default")
    facts = [takes, "no default" if default is None else f"default `{_number(default)}`"]
    if meta.get("modes"):
        facts.append("applies with rebalance=" + " or ".join(f"`{m}`" for m in meta["modes"]))
    if meta.get("required_for"):
        facts.append("required with " + " or ".join(f"`{m}`" for m in meta["required_for"]))
    return f"- `{name}`: {'; '.join(facts)}. {meta.get('description', '').strip()}"


def _execution_result(asked: str) -> OutcomeResult:
    from pipeline_engine.dsl.spec import EXECUTION_PARAM_META

    lines = [_execution_line(name, dict(meta)) for name, meta in EXECUTION_PARAM_META.items()]
    body = (
        "`Execution(...)` declares how a strategy's target weights become trades; it sits beside `Globals` and "
        "`Universe`, above the `Pipeline`. Its settings:\n\n"
        + "\n".join(lines)
        + "\n\nWhich mode suits which "
        "weights is in the `dsl_syntax` topic's Execution line."
    )
    return OutcomeResult(
        run_id=None,
        hero_url=None,
        share_url=None,
        extra={"topic": EXECUTION_TOPIC, "asked": asked, "body": body, "source": "bundled"},
    )


# ── The plan topics (Q-10945) ─────────────────────────────────────────────────────────────────────
#
# Level 4 (nine sessions: L4-01, L4-02, L4-04, L4-07): agents asked keel_help for "plans", "plan" or
# "platform-operations" to learn the account's limits, and got the study-by-plan table or data coverage. No document is
# about the account's plan, because the plan is a live read, not reference text: the topic names that read.
PLAN_TOPIC = "plans"
PLAN_TOPICS: frozenset[str] = frozenset(
    {
        "plan",
        "plans",
        "plan_usage",
        "plan_limits",
        "limits",
        "quota",
        "quotas",
        "allowance",
        "usage",
    }
)


def _plan_result(asked: str) -> OutcomeResult:
    from keel.plans_link import plans_shown

    from ._handoff import answer_next_call
    from ._surface_hints import tool_ref

    # Review C M5: what a refusal names is what this host is served (ASQ-9, O-2: no plan comparison on ChatGPT).
    names = (
        "the numbers, the reset and which plans include more"
        if plans_shown()
        else "the numbers and the reset"
    )
    body = (
        f"{tool_ref('keel_plan_usage')} reads this account's plan: each limit, what is used and when it resets. It "
        "spends nothing, so the allowance is known before several runs. "
        f"{tool_ref('keel_account_status')} names the plan. A call refused for a plan limit names {names}, and the "
        "same call is refused the same way until then."
    )
    extra: dict = {"topic": PLAN_TOPIC, "asked": asked, "body": body, "source": "bundled"}
    nxt = answer_next_call(
        "keel_plan_usage", {}, "This account's limits, what is used and the reset."
    )
    if nxt is not None:
        extra["next_call"] = nxt
    return OutcomeResult(run_id=None, hero_url=None, share_url=None, extra=extra)


# ── A pattern topic's contracts (L2-74; 06-dsl-authoring K5, QD-92) ─────────────────────────────────
#
# A third of first-draft components had no contract read, most from a pattern's code (06 §2.4). With level 1 on, a
# pattern topic also carries `components`: one line per registered component its fenced code calls, in the order
# the code first calls it, read from the registry at serve time so it cannot drift from the contracts: what it takes
# in and gives out, what each branch of a composer must carry, the slots it reads, and its required settings. Off,
# the topic is today's.

_PATTERNS_SUBDIR = "patterns"
_CODE_CALL = re.compile(r"\b([A-Z][A-Za-z0-9_]*)\s*\(")


_INLINE_CODE = re.compile(r"`([^`\n]+)`")
_BARE_NAME = re.compile(r"[A-Z][A-Za-z0-9_]*")


def _fenced_code(body: str) -> str:
    """The text of every fenced block in ``body``, fences left out."""
    out: list[str] = []
    fenced = False
    for line in body.splitlines():
        if _FENCE.match(line):
            fenced = not fenced
            continue
        if fenced:
            out.append(line)
    return "\n".join(out)


def _code_names(body: str) -> list[str]:
    """Every name ``body``'s code calls, in document order: a call in a fenced block, and in the prose's inline code a
    call or a span that is one bare name (``RankSelect``) (F139: a pattern that names a component only in its prose
    left it out of ``components``)."""
    out: list[str] = []
    fenced = False
    for line in body.splitlines():
        if _FENCE.match(line):
            fenced = not fenced
            continue
        if fenced:
            out += _CODE_CALL.findall(line)
            continue
        for span in _INLINE_CODE.findall(line):
            span = span.strip()
            out += (
                _CODE_CALL.findall(span)
                if "(" in span
                else _BARE_NAME.fullmatch(span) and [span] or []
            )
    return out


def _registry_components() -> dict[str, dict]:
    """The bundled registry's components by name (``keel.data/registry.json``; no validator is loaded)."""
    from keel.data.registry import _load_json

    return {c["name"]: c for c in _load_json("registry.json")["components"] if c.get("name")}


def pattern_components(body: str) -> list[str]:
    """The registered components ``body``'s code names (:func:`_code_names`), in the order it first names each."""
    known = _registry_components()
    seen: dict[str, None] = {}
    for name in _code_names(body):
        if name in known:
            seen.setdefault(name, None)
    return list(seen)


def _either(types) -> str:
    return " or ".join(types) if isinstance(types, list) else str(types)


def component_line(comp: dict) -> str:
    """One component's contract in a line: ``in → out``, then each branch a composer reads, the slots it reads and
    its required settings, each only where it has one."""
    parts = [f"{comp['name']}: {comp.get('input_type')} → {comp.get('output_type')}"]
    if comp.get("status") == "deprecated":
        parts[0] += " (deprecated)"
    branches = comp.get("composer_inputs")
    if isinstance(branches, dict) and branches:
        parts.append("branches " + ", ".join(f"{k}: {_either(v)}" for k, v in branches.items()))
    elif branches:
        parts.append(f"each branch {_either(branches)}")
    if comp.get("implicit_slot_reads"):
        parts.append("reads slots " + ", ".join(comp["implicit_slot_reads"]))
    required = [p["name"] for p in comp.get("parameters") or () if p.get("required")]
    if required:
        parts.append("needs " + ", ".join(required))
    return " · ".join(parts)


def pattern_contracts(body: str) -> list[str]:
    """:func:`component_line` for each component :func:`pattern_components` finds in ``body``."""
    known = _registry_components()
    return [component_line(known[name]) for name in pattern_components(body)]


def _pattern_contracts_served() -> bool:
    from ._toolsets import level1_on

    return level1_on()


#: The doc reference a no-topic call records: it was served the listing.
_INDEX_DOC_REF = "(index)"


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    """Serve the topic, then record WHICH document was served (Q-2377).

    The audit row gets the resolved, canonical name the result already
    carries in ``extra["topic"]`` (``capability_boundaries``,
    ``skill:strategy-creation``, ``rule:TYPE_MISMATCH``), or ``(index)`` for
    the no-topic listing — never the ``topic`` argument the caller typed.

    Why this does not break the Directory rule "events never carry
    arguments" (agent-funnel-measurement spec 02 principle 7): the served
    name is Keel's own resource id, drawn from the bundled index, the skill
    list or the rule catalog, exactly as a ``strategy_id`` is Keel's id for
    the thing a call touched. It exists only because the lookup HIT, so it is
    Keel's vocabulary by construction; ``Capability Boundaries`` and
    ``capability-boundaries`` both record ``capability_boundaries``. A MISS
    records no name, because a miss's only "name" is the caller's free text:
    it records the one fact ``zero_result`` (agent-surface-quality M3) and
    raises. A section served in full (a section read, or a long topic's lead
    section) is recorded beside its document as ``doc_section``, the
    document's own heading slug. Founder ruling 2026-10-04: the audit row
    only — this value is deliberately not mirrored to PostHog
    (``mcp_tool_called``).
    """
    try:
        result = _resolve(args)
    except KeelError as err:
        if getattr(err, "error_code", None) == "not_found":
            # Agent-surface-quality M3 (wired by lane K1): a miss is recorded as a fact with no name (nothing was
            # served, and the only name it has is the caller's text, which is never recorded).
            record_measured(record_outcome, zero_result=True)
        raise
    record_measured(record_served, args, result)
    return result


def record_served(args: dict, result: OutcomeResult) -> None:
    """Record which document (and section) a help answer served; run by :func:`_handler` through
    ``keel.hosting.record_measured``, so a slip here never changes the answer."""
    if not args.get("topic", "").strip() or _listing_asked(result):
        record_outcome(doc_ref=_INDEX_DOC_REF)
        return
    extra = result.extra if isinstance(result.extra, dict) else {}
    served = extra.get("topic")
    if isinstance(served, str):
        # Agent-surface-quality M3 (wired by lane K1): with the document, the section served in full, if one.
        # A section read's served name is `<doc>#<section>`, which the outcome's shape gate refuses as a
        # `doc_ref` (so a section read recorded no document at all): the document and its section are
        # recorded apart.
        section = served_section(extra)
        if section is None:
            record_outcome(doc_ref=served)
        else:
            record_outcome(doc_ref=served.partition(_SECTION_MARK)[0], doc_section=section)


def served_section(extra: dict) -> str | None:
    """Agent-surface-quality M3 (wired by lane K1): the heading slug of the section an answer served in full: a
    section read (its ``topic`` is ``<doc>#<slug>``) or a long topic's lead section beside its outline
    (``section.address``, lane D item 4). The document's own slug (:func:`section_slug`), never the text asked;
    ``None`` when no single section was served."""
    lead = extra.get("section")
    address = lead.get("address") if isinstance(lead, dict) else extra.get("topic")
    if not isinstance(address, str) or _SECTION_MARK not in address:
        return None
    return address.rpartition(_SECTION_MARK)[2] or None


def _resolve(args: dict, *, whole: bool = False) -> OutcomeResult:
    """``whole``: a doc topic answers with its whole body even where level 1 serves an outline (a section read)."""
    topic = args.get("topic", "").strip()
    if not topic:
        return _listing_result()

    # Skill namespace first (spec 01 R2). `_normalize_topic` folds
    # `-` → `_`, which would mangle a kebab-case skill slug, so the
    # skill routes are matched on the raw topic and normalized by
    # `_normalize_skill_name` instead.
    if _SECTION_MARK in topic and topic.lower().startswith(
        (_SKILL_PREFIX, _RULE_PREFIX, _STEP_PREFIX)
    ):
        # F138: one section of a skill, a rule or a step, split before the namespace reads the name.
        return _section_result(topic)
    if topic.lower() == _SKILLS_TOPIC:
        return _skills_index_result()
    if topic.lower().startswith(_SKILL_PREFIX):
        return _namespace_or_topic(topic, _SKILL_PREFIX, whole=whole)

    # Rule namespace, matched on the raw topic for the same reason: a code
    # is UPPER_SNAKE and `_normalize_topic` would lowercase it.
    if topic.lower() == _RULES_TOPIC:
        return _rules_index_result()
    if topic.lower().startswith(_RULE_PREFIX):
        return _namespace_or_topic(topic, _RULE_PREFIX, whole=whole)

    # Research's one step in full (07 §4.10, §4.12): `step:<Name>`, from the
    # bundled step catalog, withheld where Research is not served.
    if topic.lower().startswith(_STEP_PREFIX):
        return _step_result(topic[len(_STEP_PREFIX) :].strip())

    # One section of a doc (L2-62): `<topic>#<section>`, split before the topic is folded.
    if _SECTION_MARK in topic:
        return _section_result(topic)

    # Bundled lookup on the normalized slug (works without auth; the only
    # storage — there is no API fallback, see module docstring).
    normalized = _normalize_topic(topic)
    if normalized == _OPERATING_CORE_TOPIC:
        return _operating_core_result()
    if normalized in SECTION_ALIASES:
        return _alias_result(topic, SECTION_ALIASES[normalized])
    if normalized in EXECUTION_TOPICS:
        return _execution_result(topic)
    if normalized in PLAN_TOPICS and _try_bundled(normalized) is None:
        return _plan_result(topic)
    bundled = _try_bundled(normalized)
    if bundled is not None:
        body, subdir, listed = bundled
        if (
            not whole
            and _retrieval_served()
            and len(body) >= OUTLINE_MIN_CHARS
            and len(doc_sections(body)) >= OUTLINE_MIN_SECTIONS
        ):
            # Level 1 (08-search §9.6, R37): a long topic answers with its outline, each section's address the read.
            # A topic of one section answers whole (Q-10941): its outline's one address was the whole body.
            extra = {"topic": listed, **topic_outline(listed, body), "source": "bundled"}
        else:
            extra = _with_sections({"topic": listed, "body": body, "source": "bundled"})
        if subdir == _PATTERNS_SUBDIR and _pattern_contracts_served():
            extra["components"] = pattern_contracts(body)
        return OutcomeResult(
            run_id=None,
            hero_url=None,
            share_url=None,
            resource_uri=_bundled_resource_uri(listed, subdir),
            extra=extra,
        )

    # Q7 (agent-surface-quality): a bare rule code is its rule, as `rule:<CODE>` reads it.
    if _help_aliases.RULE_CODE.fullmatch(topic):
        try:
            answered = _rule_result(topic)
        except KeelError as err:
            if err.error_code != "not_found":
                raise
        else:
            return _as_asked(
                answered, topic, f"{topic} is a rule code; this is {_RULE_PREFIX}{topic}."
            )

    # Q-11068: a name that means the listing, or a name no doc carries that a served skill or topic covers. After the
    # bundled lookup, so neither ever shadows a doc.
    if normalized in LISTING_TOPICS:
        return _listing_result(asked=topic)
    nearest = _nearest_served(normalized) or _help_aliases.question_address(topic, _served)
    if nearest is not None:
        return _as_asked(
            _resolve({"topic": nearest}, whole=whole),
            topic,
            f"No topic is named {topic!r}; this is the nearest, {nearest}.",
        )

    # Miss: instant + offline. Say where the word IS documented (Q-2504),
    # keep a did-you-mean for near-typos only, and list EVERY topic (the
    # old `[:20]` cut hid 13 of 33). Still not_found: nothing is guessed.
    # The sections the one search index ranks first for the words lead (spec
    # 08-search §5.2, R32: every account), each a topic this tool reads.
    available = sorted([*_list_bundled_topics(), _SKILLS_TOPIC, _RULES_TOPIC])
    close = difflib.get_close_matches(normalized, available, n=3, cutoff=0.75)
    if _retrieval_served():
        # Level 1 (08-search §9.6, R37): words are a search; the answer is the passages that match, each with the
        # address that reads its section, and still says no topic has that name
        found = section_matches(topic, passages=True)
        if found:
            return _retrieval_result(topic, found, close)
    did_you_mean = f"Did you mean: {', '.join(close)}? " if close else ""
    matches = section_matches(topic)
    matched = (
        "The sections that match it: "
        + ", ".join(f"{m['topic']} ({m['title']})" for m in matches)
        + f'; read one with keel_help(topic="{matches[0]["topic"]}"). '
        if matches
        else ""
    )
    mentioned = _docs_mentioning(topic)
    mentioned_in = f"Mentioned in: {', '.join(mentioned)}. " if mentioned else ""
    err = KeelError(
        f"Help topic not found: {topic!r}.",
        error_code="not_found",
        exit_code=3,
        suggestion=f"{did_you_mean}{matched}{mentioned_in}Known topics: {', '.join(available)}",
    )
    # F4 (staging: "gold and stocks" answered a bare not_found, next_call null): a miss carries the call that reads
    # the nearest thing it names, the first matching section, a near spelling or the doc that mentions the words, and
    # with none of them the listing of every topic, one line each.
    nearest = (
        matches[0]["topic"]
        if matches
        else close[0]
        if close
        else mentioned[0]
        if mentioned
        else None
    )
    err.next_call = {
        "tool": "keel_help",
        "args": {"topic": nearest} if nearest else {},
        "reason": (
            f"The nearest topic to {topic!r}, {nearest}."
            if nearest
            else f"No topic or section mentions {topic!r}; the listing names every topic, one line each."
        ),
    }
    raise err


def _listing_result(asked: str | None = None) -> OutcomeResult:
    """The no-topic listing: every topic this tool fetches, one line each. ``asked``: the name that reads it
    (:data:`LISTING_TOPICS`), echoed as ``asked`` and said in place of "No topic specified"."""
    # Return the list of bundled topics so the agent can pick the
    # next call without a round-trip. Previously raised
    # missing_topic, which forced agents to interrogate the user
    # for a topic name instead of just surfacing what's available.
    docs = sorted(_list_bundled_topics())
    skills = list(_skill_names())
    return OutcomeResult(
        run_id=None,
        hero_url=None,
        share_url=None,
        extra={
            # `skills` and `rules` are real topics, so they belong in
            # the one list an agent picks its next call from.
            "topics": sorted([*docs, _SKILLS_TOPIC, _RULES_TOPIC]),
            # One line per topic (review 06 M-5 #3): the listing used to
            # return bare names, so a description that said "lists every
            # topic with one line each" was false, and trimming the
            # description's per-topic index would lose it. Additive —
            # `topics` keeps its shape.
            "topic_index": _with_outline(topic_index(docs)),
            "skills": skills,
            **({"asked": asked} if asked else {}),
            "info": (
                (
                    f"{asked!r} reads this listing of what this tool can fetch. "
                    if asked
                    else "No topic specified — listing what this tool can fetch. "
                )
                + "Call again with `topic=<name>` to fetch one. The "
                f"{len(docs)} bundled docs cover the DSL reference, "
                "platform knowledge, and composition patterns; "
                f'`topic="skills"` lists the {len(skills)} bundled agent '
                'skills and `topic="skill:<name>"` loads one in full; '
                f'`topic="rules"` lists the {_rule_count()} validation '
                'issue codes and `topic="rule:<CODE>"` explains one.'
                + SECTION_INFO
                + _refresh_info()
                + (RETRIEVAL_INFO if _retrieval_served() else "")
            ),
        },
    )


#: How many sections a miss names.
MISS_MATCHES = 3


def section_matches(
    words: str, limit: int = MISS_MATCHES, *, passages: bool = False
) -> list[dict[str, str]]:
    """``[{topic, title}]``: the ``limit`` sections the one search index (``keel.search``) ranks first for ``words``,
    among the docs this caller is served, each ``topic`` a ``<doc>#<section>`` this tool reads. Empty when no section
    shares a word with them. ``passages``: each also carries ``passage``, the section's passage that matched best
    (at most :data:`keel.search.build.PASSAGE_MAX` characters)."""
    from keel.search import load_index, rank

    index = load_index()
    hits = rank(words, index=index, sections_only=True, topics=set(_bundled_index()))
    out = [{"topic": h.id, "title": index.document(h.id)["title"]} for h in hits[:limit]]
    if passages:
        standins = standin_sections()
        leads = {p["section"]: p["text"] for p in index.passages if p["id"].endswith("~0")}
        for match, hit in zip(out, hits):
            # FR6-S6 (BATCH-13): a stand-in section's preview is its lead, what it approximates and that a strategy
            # that compiles as written follows, whichever of its passages matched (the comparison was quoted alone)
            lead = leads.get(hit.id) if hit.id in standins else None
            match["passage"] = _quoted(lead or hit.passage or "")
    return out


def standin_sections() -> set[str]:
    """The sections a ``cannot:`` line's ``read`` names: each one's strategy builds that line's nearest."""
    from keel.search import load_index

    return {c["read"] for c in load_index().cannot if isinstance(c.get("read"), str)}


def _quoted(text: str) -> str:
    """``text`` cut at a word to :data:`keel.search.build.PASSAGE_MAX` characters."""
    from keel.search.build import PASSAGE_MAX

    if len(text) <= PASSAGE_MAX:
        return text
    cut = text[: PASSAGE_MAX - 1]
    return (cut[: cut.rfind(" ")] if " " in cut else cut).rstrip() + "…"


# ── keel_help as retrieval for models (level 1; 08-search §9.6, R37) ───────────────────────────────────────────────
#
# A whole topic was the smallest thing a read returned (12 to 35 KB; 10,388 characters read in the runs' median
# answer). With level 1 on: no topic lists every topic with its sections' addresses; a long topic answers with its
# outline (its lead, then each section's address and first line), a short one whole as today; a section adds its next
# reads; words that name no topic answer with the three passages that match. One input, ``topic``; no description
# text added (QD-85).

#: A topic this long or longer answers with its outline; a shorter one whole, as today.
OUTLINE_MIN_CHARS = 3000
#: ...and has at least this many sections: an outline of one section is the whole topic behind one more call
#: (Q-10941; L4-C3 read ``strategy_patterns`` twice in both models).
OUTLINE_MIN_SECTIONS = 2
#: The lead quoted above a topic's outline.
LEAD_MAX_CHARS = 600
#: What the no-topic listing adds with level 1 on.
RETRIEVAL_INFO = (
    " Each row's `sections` are addresses this tool reads (`topic#section`); a question in words returns the "
    "passages that answer it."
)
_ADDRESS = re.compile(r"\b([a-z][a-z0-9_]*#[a-z0-9][a-z0-9-]*)")


def _retrieval_served() -> bool:
    from ._toolsets import level1_on

    return level1_on()


def _with_outline(rows: list[dict]) -> list[dict]:
    """The no-topic listing's rows, each with its sections' addresses when level 1 is on (the corpus outline)."""
    if not _retrieval_served():
        return rows
    out = []
    for row in rows:
        hit = _try_bundled(_normalize_topic(str(row.get("topic"))))
        listed = section_topics(hit[2], hit[0]) if hit else []
        out.append({**row, "sections": listed} if listed else row)
    return out


def topic_outline(listed: str, body: str) -> dict:
    """``{lead, outline}``: the doc's lead (its first paragraph after the title) and each section's address, title and
    first line, in order; a ``###`` is marked by its ``level``."""
    from keel.search.build import _first_line, _levels

    clean = re.sub(r"<!--.*?-->\n?", "", body, flags=re.S)
    head = clean.split("\n## ", 1)[0]
    paragraphs = [
        p.strip()
        for p in re.split(r"\n\s*\n", head)
        if p.strip() and not p.lstrip().startswith("# ")
    ]
    lead = _quoted(paragraphs[0]) if paragraphs else ""
    if len(lead) > LEAD_MAX_CHARS:
        lead = lead[: LEAD_MAX_CHARS - 1].rsplit(" ", 1)[0] + "…"
    levels = _levels(body)
    sections = doc_sections(body)
    outline = []
    for slug, title, text in sections:
        row = {
            "address": f"{listed}{_SECTION_MARK}{slug}",
            "title": title,
            "first": _first_line(text),
        }
        if levels.get(slug, 2) == 3:
            row["level"] = 3
        outline.append(row)
    slug, title, text = sections[lead_section_index(sections, levels)]
    return {
        "lead": lead,
        "outline": outline,
        # Agent-surface-quality D4 (usage review report J §2(d)): help calls per session went from 2 to 4 when a long
        # topic began answering with its outline; 60% of section reads followed a read of the same topic. The lead
        # section rides the outline, so the common read is one call.
        "section": {"address": f"{listed}{_SECTION_MARK}{slug}", "title": title, "body": text},
        "note": 'The first section is in full below; each other address reads one section: keel_help(topic="<address>").',
    }


def lead_section_index(sections: list[tuple[str, str, str]], levels: dict[str, int]) -> int:
    """The index of a topic's lead section: its first section, or, where that section holds every one after it (a
    title written as ``##`` over ``###`` sections), the first section inside it, so the lead is never the whole
    topic again."""
    i = 0
    while i < len(sections) - 1 and all(
        levels.get(later, 2) > levels.get(sections[i][0], 2) for later, _t, _x in sections[i + 1 :]
    ):
        i += 1
    return i


#: A section's whole strategy: a fenced block whose info string is exactly ``python`` (a fragment says
#: ``python fragment``), which ``fenced_blocks_test.py`` holds to "parses and validates clean" (Q-9754).
_STRATEGY_BLOCK = re.compile(r"^```python[ \t]*\n", re.M)


def next_reads(text: str, exclude: str = "") -> list[dict]:
    """A section's next reads: the sections its text names (``topic#section`` addresses this caller is served), and
    the components its code calls, as one ``keel_components_get_many`` call. A section whose code is a whole strategy
    names its dry run instead (Q-9754): the section already carries those components' contracts (``components``),
    and the source compiles as written, so ``keel_strategy_compose`` with ``dry_run: true`` takes it (``fill``)."""
    from keel.search import load_index

    index = load_index()
    served = set(_bundled_index())
    named: list[str] = []
    for address in _ADDRESS.findall(text):
        doc = index.document(address)
        if doc and doc.get("topic") in served and address != exclude and address not in named:
            named.append(address)
    reads: list[dict] = [{"tool": "keel_help", "args": {"topic": a}} for a in named[:3]]
    if _STRATEGY_BLOCK.search(text):
        reads.append(
            {"tool": "keel_strategy_compose", "args": {"dry_run": True}, "fill": ["source"]}
        )
        return reads
    called = pattern_components(text)
    if called:
        reads.append({"tool": "keel_components_get_many", "args": {"names": called[:10]}})
    return reads


def _retrieval_result(asked: str, found: list[dict[str, str]], close: list[str]) -> OutcomeResult:
    """Words that name no topic, level 1 on: the three passages that match, each with the address that reads its
    whole section; no ``topic`` key, so nothing is recorded (a miss's only name is the caller's text)."""
    note = f"No topic is named {asked!r}; these passages match its words"
    if close:
        note += f" (did you mean {', '.join(close)}?)"
    note += '. keel_help(topic="<address>") reads a whole section.'
    return OutcomeResult(
        run_id=None,
        hero_url=None,
        share_url=None,
        extra={
            "note": note,
            "matches": [_match(m) for m in found],
        },
    )


def _match(m: dict[str, str]) -> dict:
    """One passage that matched. FR6-S6 (BATCH-13: a CLI agent read only these previews and stopped): on the CLI, a
    stand-in section's match carries what the components search's ``cannot[]`` carries, ``read.carries`` and the dry
    run (``components_search.standin_read``); an MCP answer is today's, as for ``cannot[]``."""
    from keel.surface import current_surface

    out: dict = {"address": m["topic"], "title": m["title"], "passage": m["passage"]}
    if current_surface() == "cli" and m["topic"] in standin_sections():
        from .components_search import standin_read

        out.update(standin_read(m["topic"]))
    return out


#: The corpus source. Its served form is the BASE document, never the raw
#: file: the file also carries Keel's chat opinion layer (`register:
#: opinion`), which no MCP surface serves (agent-surface-cleanup spec 01
#: §2.1.1, R-5). The byte-identity pin between the libs source and the
#: vendored copy stays on the FILE (`load_operating_core`).
_OPERATING_CORE_TOPIC = "operating_core"


def _operating_core_result() -> OutcomeResult:
    from keel.data.knowledge import served_section

    return OutcomeResult(
        run_id=None,
        hero_url=None,
        share_url=None,
        resource_uri=f"keel://knowledge/{_OPERATING_CORE_TOPIC}",
        extra=_with_sections(
            {
                "topic": _OPERATING_CORE_TOPIC,
                "body": served_section(_OPERATING_CORE_TOPIC),
                "source": "bundled",
            }
        ),
    )


def _rule_count() -> int:
    """How many validation issue codes the channel serves right now.

    Read off the live catalog, never a literal: a count that can go stale
    is the one number an agent would quote back at a user.
    """
    from pipeline_engine.dsl.catalog import RULES

    return len(RULES)


# The served docs are the SHARED layer of the corpus (mcp-conversion 05
# §3): Keel's in-app-only guidance lives under `chat/` and never reaches this
# wheel, and the shared text names none of the in-app assistant's tools
# (05 §2 rule 2).
# A doc result therefore carries no `info` note: the one it carried mapped the
# in-app assistant's tool names onto `keel_*` for text that named them, and
# listing those names is itself a pointer at tools this surface lacks.


def _doc_summary(stem: str) -> str | None:
    """A bundled doc's one line: its first markdown heading, text only."""
    hit = _try_bundled(_normalize_topic(stem))
    if hit is None:
        return None
    for raw in hit[0].splitlines():
        line = raw.strip()
        if line.startswith("#"):
            text = line.lstrip("#").strip()
            if text:
                return text
    return None


def topic_index(docs: list[str]) -> list[dict[str, str | None]]:
    """`[{topic, summary}]` for every topic the no-topic listing names —
    the bundled docs by their first heading, then the two index topics."""
    rows: list[dict[str, str | None]] = [
        {"topic": stem, "summary": _doc_summary(stem)} for stem in sorted(docs)
    ]
    rows.append(
        {
            "topic": _SKILLS_TOPIC,
            "summary": "the bundled agent skills, one line each; skill:<name> loads one",
        }
    )
    rows.append(
        {
            "topic": _RULES_TOPIC,
            "summary": "the validation issue codes; rule:<CODE> explains one",
        }
    )
    return rows


def _list_bundled_topics() -> list[str]:
    """Every bundled doc, by the stem the index advertises.

    Read off the same index the fetch path resolves through, so a topic
    this returns is fetchable by construction (Q-1456)."""
    return [stem for stem, _subdir in _bundled_index().values()]


#: agent-surface-quality (spec 01 §3, lane K1): the hosted copy says when the tool applies and what it is not for.
_LISTED_LEVEL1_HELP = (
    "Explains how Keel works: the strategy language, worked patterns for common strategies, what each measure "
    "and result field means, costs, studies, screens and plan limits. Use this when it is unclear how to "
    "express a rule, what a result means or how something is done in Keel; `topic` takes a topic name or a "
    'question in words, and with none the topic names are listed. `topic="skills"` lists the step-by-step '
    'methods (also MCP prompts) and `topic="skill:<name>"` returns one in full; `topic="rule:<CODE>"` '
    "explains a validation issue code and `rules` lists them. Not for finding building blocks "
    "(`keel_components_search`; one in full is `keel_components_get`)."
)

HELP = register(
    OutcomeTool(
        name="keel_help",
        listed_level1_description=_LISTED_LEVEL1_HELP,
        # The CLI and the local server, level 1 on: the same text (ASQ-18).
        level1_description=_LISTED_LEVEL1_HELP,
        required_action="audit.read",
        cli_path=("help",),
        toolset="always",
        # grounded-in: system/chat/tool_usage.md:21-25 ("Tool Usage Guide" —
        # reference docs are pulled on demand, not recalled) + :31-39 ("Don't
        # Falsely Claim a Tool is Missing" — orient from the real surface,
        # don't guess). Pull-on-demand pointer for the always-loaded description.
        description=(
            "Reads Keel help and strategy-language reference by topic or by a question in "
            "words; components are `keel_components_search`, one in full "
            "`keel_components_get`. With no `topic` it lists the topic names. "
            '`topic="skills"` lists the agent skills (also MCP prompts) and '
            '`topic="skill:<name>"` returns one in full; '
            '`topic="rule:<CODE>"` explains a validation issue code and `rules` lists '
            "them."
        ),
        input_schema={
            "type": "object",
            "required": [],
            "properties": {
                "topic": {
                    "type": "string",
                    "description": (
                        "Topic slug. Optional; when omitted, the tool returns the list of "
                        "available topics. Case and separators are normalized (`dsl-syntax` "
                        "== `dsl_syntax`). Examples: `dsl_syntax`, `strategy_patterns`, "
                        "`mistakes`, `types`, `slots`. Reserved namespaces: `skills` lists "
                        "the bundled agent skills and `skill:<name>` returns one in full; "
                        "`rules` lists every "
                        "validation issue code and `rule:<CODE>` explains one (for example "
                        "`rule:TYPE_MISMATCH`)."
                    ),
                    "x-cli-positional": True,
                },
            },
        },
        annotations={
            "title": "Read Keel Help",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        handler=_handler,
    )
)
