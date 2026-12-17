"""Bundled Anthropic Agent Skills for the Keel MCP / CLI surface.

Each `keel/skills/<name>/SKILL.md` is a markdown file with YAML frontmatter
(`name`, `description`, `references`, `tools`) and a body with five
required sections (Method / Decision points / Output shape / When NOT to
use / Test prompts).

**A skill is METHOD, not a library** (guidance-architecture spec §3 L3).
At session start only `name + description` is exposed; activation loads
the method and a plain REFERENCE INDEX — one line per Reference topic the
method cites, naming the step it belongs to and what the topic carries.
Nothing is appended: `dsl_syntax` and `composition_mechanics` alone are
~3.3k tokens, so any skill that inlined its references could not meet
the 5,000-token activation budget.

**Method layer, user-picked** (mcp-conversion 05 §3.2, D-13 L2/L3). Third
parties reach a skill only as an MCP prompt the user picks, or through
the `keel_help` skills catalogue. A body is procedural: no persuasion, no
commerce, no live money, no self-triggering, no unrequested writes; the
index is a list of Reference topics, never an instruction to fetch them,
and every topic it names must be one the MCP serves.

Frontmatter carries ONE always-on field. `description` says what the
skill does, when to use it, and when not to; :attr:`Skill.trigger` is
DERIVED from its "Use when / Use after" sentence onward, so the index
paths (`keel skills list`, the published skills manifest, the MCP
prompt docstring) keep a populated trigger with one owner for the text
and no second string to drift. Likewise :attr:`Skill.knowledge` is
derived from `references` — the ordered, de-duplicated topics — so every
existing reader keeps working. A legacy `trigger:` or `knowledge:` key
is a loud parse error naming its replacement, never a silent
second source of truth (`.claude/rules/lessons.md`, "Never Add Silent
Fallbacks in Parsers").

See spec §11 in `projects/agent-v2/03-ideal-experience-spec.md` for the
original design, and `projects/fable/mcp-strategy-view/
GUIDANCE-ARCHITECTURE-SPEC.md` §3 L3 for the method-plus-index shape.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from functools import lru_cache

import yaml


@dataclass(frozen=True)
class Reference:
    """One entry of a skill's reference index.

    Attributes:
        step: The method step this reference belongs to (0 = whole skill).
        topic: A `keel_help` topic — a bundled doc stem, or `rule:<CODE>`.
        why: What the topic carries, in one clause.
    """

    step: int
    topic: str
    why: str


# The sentence that opens a description's "when" half. `trigger` is the
# description from here on, so the two can never disagree.
_TRIGGER_RE = re.compile(r"\bUse (?:when|after)\b")


@dataclass(frozen=True)
class Skill:
    """A parsed bundled skill.

    Attributes:
        name: Canonical skill name (matches the filename stem).
        description: The one always-on field — what the skill does, when
            to use it, and when not to.
        references: The reference index: the Reference topics the method
            cites, each a topic `keel_help` serves.
        tools: List of MCP tool names this skill orchestrates.
        body: The markdown body (Method / Decision points / etc.).
    """

    name: str
    description: str
    references: tuple[Reference, ...]
    tools: tuple[str, ...]
    body: str
    level1_description: str | None = None
    level1_references: tuple[Reference, ...] | None = None

    def for_reader(self, level1: bool) -> Skill:
        """The skill as a reader with this level 1 state sees its frontmatter: with level 1 on, the source's
        ``level1:`` block (when it has one) stands in for ``description`` and ``references``; off, itself.

        The body is not touched here: its ``<!-- level1 -->`` fences are resolved by
        :func:`render_body_for_profile`. Lane E1 (round L2b) put the four edited skills' level 1 descriptions in
        that block; with level 1 off every rendering stays today's (``tests/test_skills_level1_fence.py``)."""
        if not level1:
            return self
        return replace(
            self,
            description=self.level1_description or self.description,
            references=self.level1_references or self.references,
            level1_description=None,
            level1_references=None,
        )

    @property
    def trigger(self) -> str:
        """The "when to use / when not" half of `description`.

        Derived, never stored: one owner for the text (the index paths
        and the manifest render this, the activation path renders the
        whole description). Empty only if a description omits the
        "Use when / Use after" sentence, which the skill-frontmatter
        test forbids.
        """
        match = _TRIGGER_RE.search(self.description)
        return self.description[match.start() :].strip() if match else ""

    @property
    def knowledge(self) -> tuple[str, ...]:
        """Reference topics, in order, de-duplicated.

        The shape every pre-`references` reader expects (`keel_help`'s
        skill index, the surface-routing checker).
        """
        seen: dict[str, None] = {}
        for ref in self.references:
            seen.setdefault(ref.topic, None)
        return tuple(seen)


# Public list of bundled skill names — also used by `keel skills list`
# and the MCP prompts registration. Order is the §11.2 canonical order.
BUNDLED_SKILLS = (
    "strategy-creation",
    "screen-creation",
    "strategy-fork-and-iterate",
    "backtest-and-analyze",
    "overfit-check",
    "deploy-and-monitor",
    "portfolio-review",
    "component-discovery",
    "recover-from-error",
)


def _read_skill_file(name: str) -> str:
    """Read a bundled skill by name (`<name>/SKILL.md` — the portable
    Agent Skills layout, agent-distribution spec 02 R1)."""
    from keel.data._bundled import SKILL_DIRS, read_bundled

    # A key into the bundled listing, never a path (Q-3352): a skill name
    # reaches here from `keel_help topic="skill:<name>"` and prompt names.
    return read_bundled("keel.skills", "", name, layout=SKILL_DIRS, kind="skill")


def _parse(raw: str, name: str) -> Skill:
    """Split frontmatter from body and build a Skill."""
    if not raw.startswith("---"):
        raise ValueError(f"Skill '{name}' missing YAML frontmatter (no leading ---)")
    parts = raw.split("---", 2)
    if len(parts) < 3:
        raise ValueError(f"Skill '{name}' has malformed frontmatter (need two --- fences)")
    fm = yaml.safe_load(parts[1]) or {}
    body = parts[2].lstrip("\n")
    for retired, replacement in (
        ("trigger", "`description` (its 'Use when ...' sentence onward is the trigger)"),
        ("references", None),
        ("knowledge", "`references:` — a list of {step, topic, why}"),
    ):
        if replacement is None:
            continue
        if retired in fm:
            raise ValueError(
                f"Skill '{name}' frontmatter carries retired key '{retired}:'. "
                f"It folded into {replacement}. Two sources for one string is how "
                f"they drift — remove the key."
            )
    raw_refs = fm.get("references")
    if not raw_refs:
        raise ValueError(
            f"Skill '{name}' frontmatter has no 'references:' index. A skill is "
            f"method plus an index of what it left out; an empty index means the "
            f"dropped sections are unreachable."
        )
    level1 = fm.get("level1")
    level1_description: str | None = None
    level1_references: tuple[Reference, ...] | None = None
    if level1 is not None:
        if (
            not isinstance(level1, dict)
            or not level1
            or set(level1) - {"description", "references"}
        ):
            raise ValueError(
                f"Skill '{name}': 'level1:' is a mapping of 'description' and/or 'references', got {level1!r}"
            )
        if "description" in level1:
            level1_description = str(level1["description"] or "").strip()
            if not level1_description:
                raise ValueError(f"Skill '{name}': 'level1: description:' is empty")
        if "references" in level1:
            if not level1["references"]:
                raise ValueError(f"Skill '{name}': 'level1: references:' is empty")
            level1_references = _references(level1["references"], name)
    return Skill(
        name=fm.get("name", name),
        description=(fm.get("description") or "").strip(),
        references=_references(raw_refs, name),
        tools=tuple(fm.get("tools") or ()),
        body=body,
        level1_description=level1_description,
        level1_references=level1_references,
    )


def _references(raw_refs, name: str) -> tuple[Reference, ...]:
    """A reference index from its frontmatter list: each entry a ``{step, topic, why}`` mapping."""
    references = []
    for entry in raw_refs:
        if not isinstance(entry, dict) or "topic" not in entry:
            raise ValueError(
                f"Skill '{name}': reference entry {entry!r} is not a {{step, topic, why}} mapping"
            )
        references.append(
            Reference(
                step=int(entry.get("step", 0)),
                topic=str(entry["topic"]).strip(),
                why=str(entry.get("why", "")).strip(),
            )
        )
    return tuple(references)


@lru_cache(maxsize=None)
def load_skill(name: str) -> Skill:
    """Parse and return a single skill by name."""
    return _parse(_read_skill_file(name), name)


@lru_cache(maxsize=1)
def list_skills() -> dict[str, Skill]:
    """Return all bundled skills, name → Skill. Cached."""
    out: dict[str, Skill] = {}
    for name in BUNDLED_SKILLS:
        out[name] = load_skill(name)
    return out


# ── Profile-scoped fences (agent-surface AS-19 / Q-1452) ─────────────────
#
# One SKILL.md is served on two profiles whose tool surfaces differ
# (`full` = CLI / local MCP; `listed` = the hosted endpoint — see
# `keel.tools.outcomes._toolsets`). Every listed tool also exists on
# full, so a body written against the listed tools is true everywhere;
# guidance that only makes sense where a local workspace or the
# live-write tools exist is fenced:
#
#     <!-- profile: full -->
#     On the CLI / local MCP, `keel_strategy_checkout` ...
#     <!-- /profile -->
#
# `compose_skill` drops a fenced block whose tag is not the active
# profile and always drops the fence lines themselves, so a raw reader
# of the file (the public mirror, an Agent Skills registry) still sees
# one coherent document. Fences do not nest, a tag must be a real
# profile name, and an unclosed fence is a parse error — never a silent
# fallback (`.claude/rules/lessons.md`, "Never Add Silent Fallbacks").
#
# ── Level 1 fences (quant-direction-and-plans L2-64, QD-77) ─────────────
#
# The same file also carries the level 1 text beside today's:
#
#     <!-- level1: on -->
#     Served only while level 1 is on for the reader.
#     <!-- /level1 -->
#     <!-- level1: off -->
#     Today's line, served while level 1 is off.
#     <!-- /level1 -->
#
# Level 1 off renders exactly today's text, byte for byte
# (`tests/test_skills_level1_fence.py` holds every off rendering of the
# bundled skills to a golden of today's). A fence of one kind may sit
# inside a fence of the other kind (a line then needs both to match); a
# fence never opens inside one of its own kind, a close must close the
# innermost open fence, and every malformed fence raises.
_PROFILE_OPEN_RE = re.compile(r"^\s*<!--\s*profile:\s*([a-z]+)\s*-->\s*$")
_PROFILE_CLOSE_RE = re.compile(r"^\s*<!--\s*/profile\s*-->\s*$")
_LEVEL1_OPEN_RE = re.compile(r"^\s*<!--\s*level1:\s*([a-z]+)\s*-->\s*$")
_LEVEL1_CLOSE_RE = re.compile(r"^\s*<!--\s*/level1\s*-->\s*$")
_LEVEL1_TAGS = ("on", "off")


def _fence_open(line: str) -> tuple[str, str] | None:
    """``(kind, tag)`` when ``line`` opens a profile or level 1 fence."""
    for kind, pattern in (("profile", _PROFILE_OPEN_RE), ("level1", _LEVEL1_OPEN_RE)):
        opened = pattern.match(line)
        if opened:
            return kind, opened.group(1)
    return None


def _fence_close(line: str) -> str | None:
    """The kind ``line`` closes, when it is a fence close."""
    for kind, pattern in (("profile", _PROFILE_CLOSE_RE), ("level1", _LEVEL1_CLOSE_RE)):
        if pattern.match(line):
            return kind
    return None


def render_body_for_profile(
    body: str, profile: str, *, name: str = "<skill>", level1: bool = False
) -> str:
    """Return `body` with every fence resolved for `profile` and `level1`.

    Lines inside a fence tagged with another profile, or with the other
    level 1 state, are dropped; the fence lines themselves are always
    dropped; everything else is kept verbatim. Runs of three or more
    newlines left by a dropped block collapse to one blank line. Raises
    ``ValueError`` on an unknown profile or tag, a fence opened inside one
    of its own kind, a stray or crossed close, or an unclosed open.

    ``level1`` defaults to off, which is today's text: a caller that names
    no level 1 state renders what it rendered before level 1 fences existed.
    """
    from keel.tools.outcomes._toolsets import _VALID_PROFILES

    if profile not in _VALID_PROFILES:
        raise ValueError(
            f"Unknown server profile {profile!r} for skill '{name}'. "
            f"Valid: {', '.join(_VALID_PROFILES)}."
        )
    if not isinstance(level1, bool):
        raise TypeError(f"level1 must be a bool for skill '{name}', got {level1!r}")
    wanted = {"profile": profile, "level1": "on" if level1 else "off"}
    valid = {"profile": _VALID_PROFILES, "level1": _LEVEL1_TAGS}
    kept: list[str] = []
    stack: list[tuple[str, str]] = []
    for line_no, line in enumerate(body.splitlines(), 1):
        opened = _fence_open(line)
        if opened:
            kind, tag = opened
            for open_kind, open_tag in stack:
                if open_kind == kind:
                    raise ValueError(
                        f"Skill '{name}' line {line_no}: {kind} fence opened inside "
                        f"an open '{open_tag}' fence (fences do not nest)"
                    )
            if tag not in valid[kind]:
                raise ValueError(
                    f"Skill '{name}' line {line_no}: unknown {kind} tag {tag!r}. "
                    f"Valid: {', '.join(valid[kind])}."
                )
            stack.append(opened)
            continue
        closed = _fence_close(line)
        if closed:
            if not stack or all(open_kind != closed for open_kind, _ in stack):
                raise ValueError(
                    f"Skill '{name}' line {line_no}: {closed} fence closed without an open"
                )
            if stack[-1][0] != closed:
                raise ValueError(
                    f"Skill '{name}' line {line_no}: {closed} fence closed while the "
                    f"'{stack[-1][1]}' {stack[-1][0]} fence inside it is still open"
                )
            stack.pop()
            continue
        if all(wanted[open_kind] == open_tag for open_kind, open_tag in stack):
            kept.append(line)
    if stack:
        kind, tag = stack[-1]
        raise ValueError(f"Skill '{name}': '{tag}' {kind} fence opened and never closed")
    text = "\n".join(kept)
    if body.endswith("\n"):
        text += "\n"
    return re.sub(r"\n{3,}", "\n\n", text)


def render_reference_index(skill: Skill) -> str:
    """Render a skill's reference index as markdown.

    A plain list: one line per entry — the step it belongs to, the topic
    name, and what the topic carries. It states which Reference topics the
    workflow cites and says nothing about fetching them (mcp-conversion
    05 R-L3: nothing served tells the model to fetch guidance). The
    topics are `keel_help` topic names, which the heading says once.
    """
    lines = [
        "# References",
        "",
        "Reference topics this workflow cites (keel_help topics):",
        "",
    ]
    for ref in sorted(skill.references, key=lambda r: (r.step,)):
        step = f"Step {ref.step}" if ref.step else "Any step"
        why = f" — {ref.why}" if ref.why else ""
        lines.append(f"- {step} — `{ref.topic}`{why}")
    return "\n".join(lines) + "\n"


def compose_skill(name: str, *, profile: str | None = None, level1: bool = False) -> str:
    """Return the fully-composed skill content for activation.

    Format:
        <frontmatter block>
        <reference index>
        <skill body>

    **Method plus index, never an appended library** (guidance spec §3
    L3). Reference topics are NOT inlined: the index lists each one and
    the step it belongs to; `keel_help` serves a topic when an agent asks
    for it. That is what keeps activation inside the 5,000-token budget
    that inlining `dsl_syntax` + `composition_mechanics` alone would
    blow, and it is why the old "Tool Surface Note" is gone — the note
    existed to disclaim chat tool names inside the appended corpus, and the
    served corpus names none of them since mcp-conversion 05 §2.

    The body is rendered for ``profile`` (default: the active
    ``KEEL_SERVER_PROFILE``, see :func:`render_body_for_profile`), and on
    the listed profile the re-emitted frontmatter ``tools:`` list is
    restricted to ``LISTED_PROFILE_TOOLS`` — the same allow-list that
    decides registration, so the served text and the served tool
    surface cannot disagree (AS-19 / Q-1452).

    ``level1`` resolves the ``<!-- level1: on|off -->`` fences. It defaults
    to off, today's text; no caller passes it yet (L2-64 builds the
    mechanism; which surface serves the "on" text is decided with the
    skill test, spec 02 §11.3).
    """
    from keel.tools.outcomes._toolsets import LISTED_PROFILE_TOOLS, server_profile

    skill = load_skill(name).for_reader(level1)
    active_profile = profile if profile is not None else server_profile()
    tools = skill.tools
    if active_profile == "listed":
        tools = tuple(t for t in tools if t in LISTED_PROFILE_TOOLS)
    fm_lines = [
        "---",
        f"name: {skill.name}",
        f"description: |\n  {_indent(skill.description, '  ')}",
        "references:",
    ]
    for r in skill.references:
        fm_lines.append(f"  - step: {r.step}")
        fm_lines.append(f"    topic: {_yaml_scalar(r.topic)}")
        fm_lines.append(f"    why: {_yaml_scalar(r.why)}")
    fm_lines.append("tools:")
    fm_lines.extend(f"  - {t}" for t in tools)
    fm_lines.append("---")
    frontmatter = "\n".join(fm_lines)

    body = render_body_for_profile(skill.body, active_profile, name=name, level1=level1)
    return frontmatter + "\n\n" + render_reference_index(skill) + "\n" + body


def level1_withheld(name: str) -> bool:
    """Whether ``name``'s level 1 text is withheld: its level 1 body carries headings only (F167).

    Lane E1 (round L2b) removed five skills' text for level 1 readers and left each body its heading
    (``component-discovery``, ``overfit-check``, ``portfolio-review``, ``recover-from-error``,
    ``strategy-fork-and-iterate``). Such a skill is never served over MCP: ``keel.mcp.skills_over_mcp``
    refuses a served list that names one. Read off the rendering, never a list, so a skill withheld later is caught
    too. Raises on an unknown skill."""
    skill = load_skill(name).for_reader(True)
    body = render_body_for_profile(skill.body, "full", name=name, level1=True)
    return not [
        line for line in body.splitlines() if line.strip() and not line.lstrip().startswith("#")
    ]


def served_level1(name: str, level1: bool) -> bool:
    """The level 1 state ``name``'s body is rendered with for a reader in ``level1`` (F171, open list L4-22): level 1's
    text where the skill has one, today's where level 1 withholds it (:func:`level1_withheld`: its body is its heading
    only). The one rule the MCP prompts and ``keel_help skill:<name>`` share, so both serve one body."""
    return level1 and not level1_withheld(name)


#: The frontmatter keys the Agent Skills specification defines that the store
#: rendering emits. Keel's own keys (``references``, ``tools``) stay in the
#: source: the index goes in the body and the tools are the server's to list.
STORE_FRONTMATTER_KEYS = ("name", "description")


def render_store(name: str, *, profile: str, level1: bool) -> str:
    """The skill as an Agent Skills store serves it (spec 02 §7.4; L2-64).

    One function, used by every channel that hands a skill to a host as a
    file: skills served over MCP (``keel.mcp.skills_over_mcp``) and the
    ChatGPT plugin package. Its shape:

    * frontmatter with only :data:`STORE_FRONTMATTER_KEYS`: ``name`` and a
      one-line ``description`` (the source's text, its line breaks folded
      into spaces);
    * the body, every profile and level 1 fence resolved for ``profile`` and
      ``level1`` (:func:`render_body_for_profile`);
    * the reference index last, as the body's "References" section
      (:func:`render_reference_index`).

    Both ``profile`` and ``level1`` are required: a store rendering is always
    for a named reader. A pure function of its three arguments and the
    bundled file, so a host's digest of it is stable until one of them
    changes. Raises on an unknown skill, profile or malformed fence.
    """
    skill = load_skill(name).for_reader(level1)
    body = render_body_for_profile(skill.body, profile, name=name, level1=level1)
    description = " ".join(skill.description.split())
    frontmatter = "\n".join(
        (
            "---",
            f"name: {skill.name}",
            f"description: {_yaml_scalar(description)}",
            "---",
        )
    )
    return frontmatter + "\n\n" + body.strip("\n") + "\n\n" + render_reference_index(skill)


def _yaml_scalar(text: str) -> str:
    """Quote a reference `why` so the re-emitted frontmatter round-trips."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _indent(text: str, prefix: str) -> str:
    """Indent every line after the first by `prefix` (YAML block scalar)."""
    lines = text.splitlines() or [""]
    return ("\n" + prefix).join(lines)


__all__ = [
    "BUNDLED_SKILLS",
    "STORE_FRONTMATTER_KEYS",
    "Reference",
    "Skill",
    "compose_skill",
    "level1_withheld",
    "list_skills",
    "load_skill",
    "render_body_for_profile",
    "render_reference_index",
    "render_store",
    "served_level1",
]
