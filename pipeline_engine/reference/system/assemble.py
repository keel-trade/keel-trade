"""The corpus builder — one source, three assemblies (guidance spec §4).

`operating_core.md` beside this module is the SOURCE. It is a sequence of
front-mattered sections; this module parses them and assembles:

* the MCP server instructions, per profile (`instructions()`);
* the 512-character head every surface starts with (`head()`), and its
  chat rendering through one vocabulary map (`chat_head()`);
* the two REGISTERS (agent-surface-cleanup spec 01 §2.1): the served base
  document, every `register: base` section in full (`base_document()` —
  what `keel_help topic=operating_core` returns), and the chat's opinion
  layer, every `register: opinion` section (`chat_layer()` — Keel's own
  chat prompt, nowhere else);
* the declared always-on / pull split for Keel's own chat
  (`declared_always_on()`, `declared_pull()`);
* the rule-id owner map and the sole-carrier anchor table, plus the pure
  verdict functions the guards run (`rule_owner_violations()`,
  `missing_anchors()`, `staleness_violations()`, `directive_violations()`,
  `description_size_report()`, `missing_index_entries()`).

**Stdlib only, by contract.** `scripts/build_data.py` vendors this file
into the `keel-trade` wheel exactly as it vendors `dsl/catalog.py`, and
`assert_vendored_bundle_self_contained()` imports the vendored tree with
`libs/` off `sys.path`. A third-party import here ships a wheel that dies
at first use. chat-api imports it from `libs/`; the SDK imports the
vendored copy — one builder, two callers (spec §3 "Own chat", P5).

Section format
--------------

A section is a front-matter block followed by a body. Blocks are
delimited by lines that are exactly ``---`` (the shape prettier
round-trips: a blank line before the closing fence, so the key lines are
never read as a setext heading)::

    ---

    id: quota
    layer: body
    surfaces: [mcp, chat, docs]
    profiles: [listed, full]      # optional; absent = every profile
    when: live_write_absent       # optional emission condition
    register: base                # REQUIRED: base | opinion
    rules: [R-QUOTA]

    ---

    Runs and compute are metered ... (terse, emitted into the instructions)

    Metered units: ... (long form, served by keel_help topic=operating_core)

One rule, stated once and mechanically checked by the head/size guards:
**`layer: body` emits its FIRST PARAGRAPH into the instructions.** Every
paragraph of every section is available to the other assemblies. `layer:
head` is the head; `layer: skill` and `layer: reference` are never
emitted into instructions at all (they are pull-tier text, which is why a
sentence that lives in one of them still has a sole-carrier twin).

A second rule, enforced at load: **`register` is required and has no
default.** `base` is a capability, a contract or a fact — true and useful
printed in a reference manual with no reader in mind; it is served to
every MCP profile, to the base document and to the chat prompt's head.
`opinion` is a method, a gate, a posture or a tone; it is served ONLY to
Keel's chat prompt through `chat_layer()`. A missing or unknown register
raises, and so does an always-on MCP section (`layer: head|body` with
`mcp` in `surfaces`) in the opinion register — opinion has no always-on
MCP slot, so the assembler cannot emit it by accident.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from typing import Mapping, Sequence


_SYSTEM_DIR = Path(__file__).parent

#: Where `operating_core.md` lives, in the two trees this module runs in.
#: Both entries are the SAME BYTES — `build_data.py` copies the libs file
#: into the wheel and `tests/test_operating_core.py` proves byte identity —
#: so this is a location lookup, not a semantic fallback. Neither present
#: is a loud error, never a synthesised default.
_CORE_CANDIDATES = (
    # monorepo: beside this file
    _SYSTEM_DIR / "operating_core.md",
    # vendored wheel: <sdk_root>/pipeline_engine/reference/system/assemble.py
    # → <sdk_root>/keel/data/knowledge/operating_core.md
    _SYSTEM_DIR.parents[2] / "keel" / "data" / "knowledge" / "operating_core.md",
)


#: The screens corpus source (screeners L13): the same sectioned format, kept
#: out of `system/` (a strategy prompt carrier for Keel's chat). The SAME
#: relative place in both trees: `reference/screens_core.md` in the monorepo,
#: `<sdk_root>/pipeline_engine/reference/screens_core.md` in the wheel
#: (`build_data.py` copies it beside the vendored builder).
SCREENS_CORE_NAME = "screens_core.md"


def screens_core_path() -> Path:
    """The screens corpus source, or a loud error naming the rebuild."""
    path = _SYSTEM_DIR.parent / SCREENS_CORE_NAME
    if not path.exists():
        raise FileNotFoundError(
            f"{SCREENS_CORE_NAME} not found at {path}. Re-run: PYTHONPATH=libs python "
            "packages/keel-trade/keel-sdk/scripts/build_data.py"
        )
    return path


#: The research corpus source (Research 07 §5.3): one section, kept out of
#: `system/` for the screens core's reason, in the same relative place in
#: both trees (`build_data.py` copies it beside the vendored builder).
RESEARCH_CORE_NAME = "research_core.md"


def research_core_path() -> Path:
    """The research corpus source, or a loud error naming the rebuild."""
    path = _SYSTEM_DIR.parent / RESEARCH_CORE_NAME
    if not path.exists():
        raise FileNotFoundError(
            f"{RESEARCH_CORE_NAME} not found at {path}. Re-run: PYTHONPATH=libs python "
            "packages/keel-trade/keel-sdk/scripts/build_data.py"
        )
    return path


def core_path() -> Path:
    """The corpus source file, or a loud error naming the rebuild."""
    for candidate in _CORE_CANDIDATES:
        if candidate.exists():
            return candidate
    raise FileNotFoundError(
        "operating_core.md not found beside assemble.py or in the bundled "
        f"knowledge directory (tried {[str(c) for c in _CORE_CANDIDATES]}). "
        "Re-run: PYTHONPATH=libs python "
        "packages/keel-trade/keel-sdk/scripts/build_data.py"
    )


# ── The layer manifest (mcp-conversion 05 §3, R-L1 / L5) ────────────────
#
# Every `.md` under `libs/pipeline_engine/reference/` declares its LAYER in
# ONE manifest, `reference/LAYERS.yaml` — never in front matter, which would
# leak into the chat prompt and into the served bodies. There is no default:
# a file the manifest does not name is a build failure, the way spec 01 made
# a missing `register` a `load_sections` error.
#
# * `reference` — shared: vendored into the SDK wheel, served over MCP, and
#   loaded by Keel's chat.
# * `opinion` — in-app only: lives under a `chat/` directory, loaded by
#   Keel's chat right after the shared file whose name it shares, and never
#   vendored or served.
# * `sectioned` — `system/operating_core.md` alone: its register is
#   declared per SECTION (the spec 01 mechanism below).

#: The three layer values, in the manifest's vocabulary.
LAYER_VALUES = frozenset({"reference", "opinion", "sectioned"})

#: The layers the SDK wheel vendors and MCP serves (R-L2).
SERVED_LAYERS = frozenset({"reference", "sectioned"})

#: The one `sectioned` file of the strategy corpus (05 §3.3).
SECTIONED_PATH = "system/operating_core.md"
#: Every `sectioned` file: the operating core, the screens core (L13) and the
#: research core (Research 07 §5.3).
SECTIONED_PATHS = frozenset({SECTIONED_PATH, "screens_core.md", "research_core.md"})

#: The directory name that marks an in-app-only file, at any depth.
CHAT_DIR = "chat"

_LAYERS_FILE = "LAYERS.yaml"
_LAYERS_VERSION = "1"
_MANIFEST_KEY_RE = re.compile(r"^([A-Za-z0-9_./-]+\.md):\s*([a-z]+)\s*$")


def reference_root() -> Path:
    """`libs/pipeline_engine/reference/` — the tree the manifest describes."""
    return _SYSTEM_DIR.parent


def layers_path() -> Path:
    """The manifest, or a loud error.

    The manifest is a MONOREPO file: the wheel ships only the files it
    names as served, so a vendored `assemble.py` has no manifest to read and
    no caller there needs one. Absent is never a synthesised default.
    """
    path = reference_root() / _LAYERS_FILE
    if not path.exists():
        raise FileNotFoundError(
            f"{_LAYERS_FILE} not found at {path}. The layer manifest lives in the "
            "monorepo (libs/pipeline_engine/reference/); the SDK wheel does not "
            "carry it and does not need it."
        )
    return path


def parse_layers(text: str) -> dict[str, str]:
    """Parse the manifest's one flat shape, strictly.

    ::

        version: 1
        files:
          system/composition_mechanics.md: reference

    Blank lines and whole-line ``#`` comments are allowed anywhere. Every
    other line must be exactly one of those three shapes (entries indented
    by two spaces), keys must be unique ``.md`` paths, and values must be a
    `LAYER_VALUES` member. Anything else raises: a leniently-skipped line is
    a file whose layer silently changed.
    """
    lines = [
        (n, ln.rstrip("\n"))
        for n, ln in enumerate(text.splitlines(), start=1)
        if ln.strip() and not ln.lstrip().startswith("#")
    ]
    if len(lines) < 2:
        raise ValueError(f"{_LAYERS_FILE}: expected 'version: 1' and 'files:'")
    (n0, first), (n1, second) = lines[0], lines[1]
    if first != f"version: {_LAYERS_VERSION}":
        raise ValueError(
            f"{_LAYERS_FILE}:{n0}: expected 'version: {_LAYERS_VERSION}', got {first!r}"
        )
    if second != "files:":
        raise ValueError(f"{_LAYERS_FILE}:{n1}: expected 'files:', got {second!r}")
    out: dict[str, str] = {}
    for n, ln in lines[2:]:
        if not ln.startswith("  ") or ln.startswith("   "):
            raise ValueError(
                f"{_LAYERS_FILE}:{n}: an entry is indented by exactly two spaces: {ln!r}"
            )
        m = _MANIFEST_KEY_RE.match(ln[2:])
        if not m:
            raise ValueError(f"{_LAYERS_FILE}:{n}: not a '<path>.md: <layer>' entry: {ln!r}")
        path, value = m.group(1), m.group(2)
        if value not in LAYER_VALUES:
            raise ValueError(
                f"{_LAYERS_FILE}:{n}: {path} has layer {value!r}; valid: {sorted(LAYER_VALUES)} "
                "(there is no default)"
            )
        if path in out:
            raise ValueError(f"{_LAYERS_FILE}:{n}: {path} is listed twice")
        out[path] = value
    if not out:
        raise ValueError(f"{_LAYERS_FILE}: 'files:' lists nothing")
    return out


@lru_cache(maxsize=1)
def load_layers() -> Mapping[str, str]:
    """The manifest, parsed: `{path relative to reference/: layer}`."""
    return parse_layers(layers_path().read_text())


def is_chat_path(path: str) -> bool:
    """Whether a manifest path sits under a `chat/` directory (any depth)."""
    return CHAT_DIR in Path(path).parts[:-1]


def expected_layer(path: str) -> str:
    """The one layer a path may declare (05 §3 invariants)."""
    if path in SECTIONED_PATHS:
        return "sectioned"
    return "opinion" if is_chat_path(path) else "reference"


def layer_violations(
    root: Path | None = None,
    layers: Mapping[str, str] | None = None,
) -> list[str]:
    """Every breach of the manifest's invariants (guard G1), or ``[]``.

    * every `.md` under `root` is listed, and every listed path exists;
    * every value is a `LAYER_VALUES` member;
    * a path under a `chat/` directory is `opinion`, any other path is
      `reference`, and `system/operating_core.md` alone is `sectioned`.
    """
    base = root if root is not None else reference_root()
    declared = dict(layers) if layers is not None else dict(load_layers())
    on_disk = {p.relative_to(base).as_posix() for p in base.rglob("*.md")}
    out: list[str] = []
    for path in sorted(on_disk - set(declared)):
        out.append(f"{path}: not listed in {_LAYERS_FILE} (every corpus file declares its layer)")
    for path in sorted(set(declared) - on_disk):
        out.append(f"{path}: listed in {_LAYERS_FILE} but does not exist")
    for path, value in sorted(declared.items()):
        if value not in LAYER_VALUES:
            out.append(f"{path}: unknown layer {value!r}")
            continue
        want = expected_layer(path)
        if value != want:
            out.append(f"{path}: declared {value!r}, but a path here must be {want!r}")
    return out


def served_paths(layers: Mapping[str, str] | None = None) -> tuple[str, ...]:
    """The manifest paths the wheel vendors and MCP serves (R-L2), sorted."""
    declared = layers if layers is not None else load_layers()
    return tuple(sorted(p for p, v in declared.items() if v in SERVED_LAYERS))


def chat_only_paths(layers: Mapping[str, str] | None = None) -> tuple[str, ...]:
    """The manifest paths only Keel's chat loads (never vendored), sorted."""
    declared = layers if layers is not None else load_layers()
    return tuple(sorted(p for p, v in declared.items() if v == "opinion"))


__all__ = [
    "AIM_DESCRIPTION_CHARS",
    "AIM_LISTED_TOTAL_CHARS",
    "CHAT_VOCABULARY",
    "CLAIMS_PHASES",
    "DEFAULT_CLAIMS_PHASE",
    "LIVE_EDITS",
    "live_edits",
    "LIVE_HEAD_FACTS",
    "LIVE_SECTION_EDITS",
    "MARKETS_TEXT",
    "MARKETS_TOPIC",
    "DESCRIPTION_MAX_CHARS",
    "DIRECTIVE_PATTERNS",
    "DESCRIPTION_CLASSES",
    "HEAD_FACTS",
    "HEAD_MAX_CHARS",
    "IMPERATIVE_RE",
    "INSTRUCTIONS_MAX_CHARS",
    "LISTED_INSTRUCTIONS_MAX_CHARS",
    "LISTED_TOTAL_CEILING_CHARS",
    "MIN_DESCRIPTION_CHARS",
    "PROFILE_TAGS",
    "REGISTERS",
    "REGISTER_WORD_RE",
    "RULE_OWNERS",
    "SOLE_CARRIER",
    "STALENESS_ACKNOWLEDGED",
    "UNVERIFIED",
    "Anchor",
    "CHAT_DIR",
    "HeadFact",
    "LAYER_VALUES",
    "RuleOwner",
    "SECTIONED_PATH",
    "SECTIONED_PATHS",
    "SCREENS_CORE_NAME",
    "RESEARCH_CORE_NAME",
    "SERVED_LAYERS",
    "Section",
    "base_document",
    "base_sections",
    "chat_head",
    "check_claims_phase",
    "chat_layer",
    "chat_only_paths",
    "core_twin_violations",
    "declared_always_on",
    "declared_pull",
    "description_shape_violations",
    "description_size_report",
    "directive_violations",
    "earliest_data_violations",
    "expected_layer",
    "forward_reference_violations",
    "head",
    "head_fact_positions",
    "head_facts",
    "host_chars",
    "instructions",
    "instructions_cut_violations",
    "instruction_variants",
    "is_chat_path",
    "layer_violations",
    "layers_path",
    "load_layers",
    "load_sections",
    "parse_layers",
    "live_claims_from_doc",
    "markets_text",
    "phase_section",
    "phase_text",
    "reference_root",
    "served_paths",
    "missing_anchors",
    "missing_index_entries",
    "register_violations",
    "render_claims",
    "rule_owner_violations",
    "section",
    "sections_for_phase",
    "staleness_violations",
    "unknown_tool_violations",
]


# ── Host limits (HARD) and aims (REPORTED) ──────────────────────────────
#
# Founder ruling 2026-09-22 (spec §2, decision #38): only a cited host
# limit is a guard. Everything else is an aim — measured and printed,
# never asserted.

#: Claude Code cuts a server's instructions at 4,096 CHARACTERS, counted as
#: its JavaScript string length (UTF-16 code units, `host_chars`), and puts
#: "… [truncated]" after the cut. Its docs say 4,096 characters; its code
#: (2.1.319) is `CLAUDE_CODE_MAX_MCP_DESCRIPTION_LENGTH ?? 4096` for a stdio
#: server. Measured 2026-12-15 (round L2, L2-59): one `claude -p` session
#: received the local server's 2,694-byte string whole (an internal
#: session capture). The
#: 2,048-byte figure this replaced was never the instructions' cut.
INSTRUCTIONS_MAX_CHARS = 4096
#: Claude Code cuts a tool description where it cuts the instructions (F134, L4-29): the same
#: `CLAUDE_CODE_MAX_MCP_DESCRIPTION_LENGTH ?? 4096` (16,384 once a tool is loaded through tool search), counted
#: the same way (`host_chars`). It replaced a 2,048-byte bound ("2 KB is BYTES"), L2-59's mistake made for the
#: descriptions: the wrong unit at half the size. The figure is the CLI's code, as the instructions' is; a cut seen
#: on a toy server (F135) needs a paid `claude -p` session and was not run.
DESCRIPTION_MAX_CHARS = INSTRUCTIONS_MAX_CHARS
#: OpenAI: ChatGPT and Codex read the first 512 CHARACTERS first, so the
#: head must be self-contained inside them.
HEAD_MAX_CHARS = 512


def host_chars(text: str) -> int:
    """``text``'s length as Claude Code counts it against
    :data:`INSTRUCTIONS_MAX_CHARS`: UTF-16 code units, a JavaScript string's
    ``length``. Equal to ``len(text)`` unless a character lies outside the
    Basic Multilingual Plane (an emoji counts two)."""
    return len(text.encode("utf-16-le")) // 2


def instructions_cut_violations(strings: Mapping[str, str]) -> list[str]:
    """The named instructions strings Claude Code would cut: each one longer
    than :data:`INSTRUCTIONS_MAX_CHARS` by :func:`host_chars`, with its size.
    The verdict the instructions-size guards run (L2-59)."""
    return [
        f"{name}: {host_chars(text)} characters (> {INSTRUCTIONS_MAX_CHARS}, Claude Code's cut)"
        for name, text in strings.items()
        if host_chars(text) > INSTRUCTIONS_MAX_CHARS
    ]


#: AIM — a description with no skeleton or table of contents to carry.
AIM_DESCRIPTION_CHARS = 1200
#: AIM — the listed profile's total description budget (spec §2 L1).
AIM_LISTED_TOTAL_CHARS = 22_000
#: AIM — Agent Skills' "< 5,000 tokens on activation".
AIM_SKILL_TOKENS = 5000

# ── Project ceilings (ASSERTED, cited) ──────────────────────────────────
#
# Not host limits: founder-ratified ceilings of the agent-surface-cleanup
# project (GOAL.md "Done when", 2026-09-23). Asserted by the guards that
# cite them, and named here so the number has one home.

#: The listed instructions string, in CHARACTERS (spec 01 §2.2).
LISTED_INSTRUCTIONS_MAX_CHARS = 1000
#: The listed profile's description TOTAL, in characters (spec 01 §2.5).
LISTED_TOTAL_CEILING_CHARS = 13_000
#: A description shorter than this is not describing the tool (spec 01 §4 #1).
MIN_DESCRIPTION_CHARS = 200


# ── Section parsing ─────────────────────────────────────────────────────

_FENCE = "---"
_KEY_RE = re.compile(r"^([a-z_]+):\s*(.*)$")
_LIST_RE = re.compile(r"^\[(.*)\]$")

PROFILE_TAGS: Mapping[str, frozenset[str]] = {
    # profile name → the tags a section's `profiles:` may name to be in it
    "listed": frozenset({"listed"}),
    "full-hosted": frozenset({"full", "hosted"}),
    "full-local": frozenset({"full", "local"}),
}


@dataclass(frozen=True)
class Section:
    """One front-mattered section of `operating_core.md`."""

    id: str
    layer: str
    surfaces: tuple[str, ...]
    body: str
    profiles: tuple[str, ...] = ()
    when: str | None = None
    rules: tuple[str, ...] = ()
    #: `base` or `opinion` (module docstring). The default exists only so a
    #: test can build a synthetic Section; the PARSER requires the key.
    register: str = "base"

    @property
    def paragraphs(self) -> tuple[str, ...]:
        return tuple(p.strip() for p in self.body.split("\n\n") if p.strip())

    @property
    def terse(self) -> str:
        """The first paragraph — what `layer: body` emits into instructions."""
        paras = self.paragraphs
        if not paras:
            raise ValueError(f"section '{self.id}' has an empty body")
        return paras[0]


_VALID_LAYERS = frozenset({"head", "body", "skill", "reference"})

#: The emission conditions a section's `when:` may name. An unknown value
#: raises at load: a typo'd condition would otherwise emit the section
#: unconditionally.
#:
#: * ``live_write_absent`` — emitted only while the live-write toolset is not
#:   loaded;
#: * ``paper_loaded`` — emitted only while ``keel_paper_deploy`` is loaded
#:   (paper-trading-v2 S06 §3.9 row 3, §3.11 item 1): the held paper SDK
#:   registers no paper tool, so a paper section reaches no instructions and
#:   no served document until the wheel's follow-up releases it (PT2-28);
#: * ``paper_listed`` / ``paper_listed_absent`` — emitted only while the
#:   listed flag ``KEEL_LISTED_PAPER`` is on / off (S06 §3.4.2): the amended
#:   boundary sentence and the listed paper row replace their flag-off forms
#:   only with the flag on, so the flag-off listed instructions are HEAD's.
#: * ``screens`` — emitted on the full profiles always, and on the listed
#:   profile only while ``KEEL_LISTED_SCREENS_HOSTS`` is on for the caller
#:   (screeners L13): with it off the listed instructions are the base's.
#: * ``research_served`` — emitted only while this server's caller is served
#:   Research (its ``/v1/me``; Research 07 §5.3, D-387), and on the listed
#:   profile only beside the screens line (Research is a peer of Screens
#:   there): off, every instructions string is the pre-Research one byte for
#:   byte (gate E).
#: * ``level1_local`` — emitted only on the ``full-local`` profile while its
#:   one caller's level 1 is on (``level1.rollout``, that caller's
#:   ``/v1/me``; round L2's L2-79); ``level1_local_research`` — the same, and
#:   only while that caller is served Research; ``level1_local_absent`` —
#:   every other case, so a section it marks is today's everywhere but there.
#:   Never in the served document (``_served``): a level 1 line is an
#:   instructions variant of a section the document already serves. With
#:   level 1 off, and on every hosted and listed string, the instructions
#:   are today's byte for byte.
WHEN_CONDITIONS = frozenset(
    {
        "live_write_absent",
        "paper_loaded",
        "paper_listed",
        "paper_listed_absent",
        "screens",
        "research_served",
        "level1_local",
        "level1_local_research",
        "level1_local_absent",
    }
)

#: The `when:` values a level 1 instructions line carries: never served in
#: the base document (it is an instructions variant of a served section).
_LEVEL1_ONLY_WHENS = frozenset({"level1_local", "level1_local_research"})

#: The two registers (spec 01 §2.1). No default: a silently-defaulted
#: register is a sentence emitted on the wrong surface.
REGISTERS = frozenset({"base", "opinion"})


def _parse_front_matter(chunk: str) -> dict[str, object] | None:
    """Return the parsed keys, or None when `chunk` is not front matter.

    Front matter is a chunk whose every non-blank line is ``key: value``
    and whose first key is ``id``. Anything else is a body. There is no
    lenient path: a chunk that begins with ``id:`` and then carries a
    non-key line raises, because a silently-dropped key is a section
    quietly emitted on the wrong profile.
    """
    lines = [ln for ln in chunk.splitlines() if ln.strip()]
    if not lines:
        return None
    first = _KEY_RE.match(lines[0])
    if not first or first.group(1) != "id":
        return None
    out: dict[str, object] = {}
    for ln in lines:
        m = _KEY_RE.match(ln)
        if not m:
            raise ValueError(
                f"operating_core.md front matter for '{out.get('id')}' has a non-key line: {ln!r}"
            )
        key, raw = m.group(1), m.group(2).strip()
        lst = _LIST_RE.match(raw)
        if lst:
            out[key] = tuple(v.strip() for v in lst.group(1).split(",") if v.strip())
        else:
            out[key] = raw
    return out


@lru_cache(maxsize=1)
def load_sections(path: str | None = None) -> tuple[Section, ...]:
    """Parse the corpus into its ordered sections: `operating_core.md`, then
    `screens_core.md` (L13), then `research_core.md`. An explicit ``path``
    parses that one file."""
    if path is None:
        return (
            _parse_sections(core_path().read_text())
            + _parse_sections(screens_core_path().read_text())
            + _parse_sections(research_core_path().read_text())
        )
    return _parse_sections(Path(path).read_text())


def _parse_sections(text: str) -> tuple[Section, ...]:
    """One sectioned file's text, parsed."""
    # Everything before the first fence is the file's own preamble (an HTML
    # comment naming this module as the only reader). Dropping it here is
    # what keeps the file from opening with a YAML front-matter block —
    # prettier reformats THOSE, and a reflowed `rules:` list would change
    # what the builder parses.
    parts = re.split(r"(?m)^---\s*$", text, maxsplit=1)
    text = parts[1] if len(parts) == 2 else text
    chunks = re.split(r"(?m)^---\s*$", text)
    sections: list[Section] = []
    i = 0
    while i < len(chunks):
        meta = _parse_front_matter(chunks[i])
        if meta is None:
            if chunks[i].strip():
                raise ValueError(
                    f"operating_core.md: text outside a section at chunk {i}: "
                    f"{chunks[i].strip()[:80]!r}"
                )
            i += 1
            continue
        if i + 1 >= len(chunks):
            raise ValueError(f"operating_core.md: section '{meta['id']}' has no body")
        body = chunks[i + 1].strip("\n")
        layer = str(meta.get("layer", ""))
        if layer not in _VALID_LAYERS:
            raise ValueError(
                f"operating_core.md: section '{meta['id']}' has layer {layer!r}; "
                f"valid: {sorted(_VALID_LAYERS)}"
            )
        register = str(meta.get("register", ""))
        if register not in REGISTERS:
            raise ValueError(
                f"operating_core.md: section '{meta['id']}' has register {register!r}; "
                f"valid: {sorted(REGISTERS)} (there is no default)"
            )
        when = str(meta["when"]) if meta.get("when") else None
        if when is not None and when not in WHEN_CONDITIONS:
            raise ValueError(
                f"operating_core.md: section '{meta['id']}' has when {when!r}; "
                f"valid: {sorted(WHEN_CONDITIONS)}"
            )
        surfaces = tuple(meta.get("surfaces") or ())  # type: ignore[arg-type]
        if register == "opinion" and layer in ("head", "body") and "mcp" in surfaces:
            raise ValueError(
                f"operating_core.md: section '{meta['id']}' is `layer: {layer}` on the "
                "mcp surface in the opinion register — opinion has no always-on MCP "
                "slot; make it `layer: skill` with `surfaces: [chat]`, or state the fact "
                "in the base register"
            )
        sections.append(
            Section(
                id=str(meta["id"]),
                layer=layer,
                surfaces=surfaces,
                profiles=tuple(meta.get("profiles") or ()),  # type: ignore[arg-type]
                when=when,
                rules=tuple(meta.get("rules") or ()),  # type: ignore[arg-type]
                body=body,
                register=register,
            )
        )
        i += 2
    if not sections:
        raise ValueError("operating_core.md parsed to zero sections")
    return tuple(sections)


def section(section_id: str) -> Section:
    for s in load_sections():
        if s.id == section_id:
            return s
    raise KeyError(f"no section '{section_id}' in operating_core.md")


# ── The head ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class HeadFact:
    """One of the five facts the head must carry inside 512 characters."""

    id: str
    #: A phrase that appears VERBATIM in the rendered head.
    anchor: str


#: agent-surface-cleanup spec 01 §2.2 — the facts, in the order they
#: appear. Fact 3 is scoped to what a result actually names (review 06
#: M-5 #4: the `config:` line is the strategy's declarations — no result
#: names the cost model). Fact 4 was reply conduct in the base register
#: ("explain it rather than repeat it", proposals §7 row 12) until QD-103
#: (2026-12-15: shipped text describes, it never directs the agent): it is
#: now the fact the conduct followed from, what the drawn card already
#: shows (Q-10187). Fact 1 names the category without a "use it for ..."
#: trigger, which read to a host as any crypto task (audit P8, Q-10187).
#: The sixth fact, `Method: keel_help(topic="skill:strategy-creation")`,
#: left the head (mcp-conversion 05 §3.2, R-L3: nothing we serve tells the
#: model to fetch guidance); the chat keeps its rendering of that sentence
#: as the opinion section `chat-route-method`.
HEAD_FACTS: tuple[HeadFact, ...] = (
    HeadFact("category", "Keel builds strategies for Hyperliquid's crypto perps"),
    HeadFact("status-first", "keel_account_status reports identity, quota and capabilities"),
    HeadFact("defaults-stated", "a run's result names its window and declarations"),
    HeadFact("explain-not-repeat", "already shows names, ids and links"),
    HeadFact(
        "summarize-or-compare",
        "One run: keel_backtest_summarize; several: keel_backtest_compare once",
    ),
)

#: Template parity (decision #29): the chat head is the SAME sentences
#: with the chat's own tool vocabulary. Substitutions are applied
#: longest-key-first so no key is a prefix of another's match. The last
#: four entries do not occur in the head; they stay because other
#: renderings use them, and a dead entry is harmless to the parity guard
#: (its `applied` set is computed from the head). `chat_layer()` is NOT
#: rendered through this map — it is written in the chat's vocabulary.
CHAT_VOCABULARY: Mapping[str, str] = {
    "keel_account_status reports identity, quota and capabilities when a task needs them.": (
        "The per-turn context carries identity, plan and quota."
    ),
    # Fact 1: the connector's head names the category as a fact (a host picks
    # a connector by it, so it carries no "use it for ..." trigger, Q-10187);
    # the chat is not picked by a host, and keeps its own sentence byte for
    # byte, so no in-app digest moves.
    "Keel builds strategies for Hyperliquid's crypto perps.": (
        "Keel builds crypto strategies on Hyperliquid; use it for crypto strategy, backtest or "
        "portfolio tasks."
    ),
    # Fact 4 has no chat twin: no chat tool result carries a `view`, and the
    # editor renders the strategy and the run beside the conversation. The
    # head is a TEMPLATE, so the chat states its own mechanism (decision #29).
    # The connector's sentence is a fact (Q-10187: what the card shows, no
    # reply rule); the chat's is unchanged.
    "When a result carries `view`, the card the host draws already shows names, ids and links.": (
        "The editor renders the strategy and the run beside this chat; "
        "explain what they show in your own words."
    ),
    "One run: keel_backtest_summarize; several: keel_backtest_compare once.": (
        "One run: read its results; several: compare them once."
    ),
    "keel_components_get_many": "strategy_component_detail_batch",
    "keel_components_search": "strategy_components_search",
    "keel_strategy_compose": "update_strategy",
    "keel_backtest_run": "run_backtest",
}


def head(live_claims: Mapping[str, str] | None = None) -> str:
    """The MCP head — `layer: head`, one paragraph, ≤ 512 characters.

    ``live_claims`` is the caller's live claims text (hip3-markets S00
    §3.8), or ``None`` where xyz is not active for the org: then the head is
    HEAD's byte for byte; live, it opens with the ``identity`` claim alone
    (S06 §5.3)."""
    return phase_section("head", live_claims).terse


def chat_head(live_claims: Mapping[str, str] | None = None) -> str:
    """The head rendered in the chat's vocabulary (template parity)."""
    return render_vocabulary(head(live_claims))


def render_vocabulary(text: str) -> str:
    for key in sorted(CHAT_VOCABULARY, key=len, reverse=True):
        text = text.replace(key, CHAT_VOCABULARY[key])
    return text


def head_fact_positions(
    text: str | None = None, live_claims: Mapping[str, str] | None = None
) -> dict[str, int]:
    """Map each head fact id → the index where its anchor begins (-1 if absent)."""
    rendered = head(live_claims) if text is None else text
    return {f.id: rendered.find(f.anchor) for f in head_facts(live_claims)}


# ── The two claim texts (hip3-markets S00 §3.8; S06 §5.2, §5.3) ─────────
#
# Every surface that renders per request follows the requesting org: the
# ``live`` text where xyz is active for it, ``crypto_only`` otherwise (S00
# §2, §3.8). For this corpus ``crypto_only`` is HEAD's text byte for byte
# (HM-42, S00 §3.1: nothing that runs today changes), so the corpus files
# stay as they are and ``live`` is built from them by the edits below: one
# exact anchor each, applied only in ``live``, the way `CHAT_VOCABULARY`
# renders the chat head. A missing or repeated anchor raises, never a
# silent no-op. ``{key}`` in an edit's new text (and in a ``live``-only
# file) is S07a's claim ``key``: the caller passes the live claims as
# ``live_claims`` (``{key: text}`` for the variable-free keys), read from the
# generated ``market_claims.json`` by its own reader (``db.market_claims`` in
# chat-api, ``keel.data.claims`` in the wheel; this module stays stdlib-only
# and reads no file of another package). ``live_claims=None`` is the
# ``crypto_only`` text, HEAD's. Every support sentence stays a claim (I-3).

#: The two texts (``db.market_claims.PHASES``; S00 §4: no middle phase).
CLAIMS_PHASES: tuple[str, ...] = ("crypto_only", "live")

#: The phase a caller that does not say is served: HEAD's text (S00 §3.1).
DEFAULT_CLAIMS_PHASE = "crypto_only"

_CLAIM_KEY_RE = re.compile(r"\{([a-z_]+)\}")


def check_claims_phase(phase: str) -> str:
    """``phase`` when it is one of :data:`CLAIMS_PHASES`; raises otherwise."""
    if phase not in CLAIMS_PHASES:
        raise ValueError(f"claims phase must be one of {list(CLAIMS_PHASES)}, got {phase!r}")
    return phase


def live_claims_from_doc(doc: Mapping[str, object]) -> dict[str, str]:
    """``{key: live text}`` for every variable-free claim of a claims document
    (S07a's version-3 JSON: ``doc["claims"][key]["live"]``)."""
    claims = doc["claims"]
    if not isinstance(claims, Mapping):
        raise ValueError("a claims document's 'claims' must be a mapping")
    return {key: str(texts["live"]) for key, texts in claims.items()}


def render_claims(text: str, live_claims: Mapping[str, str], *, source: str) -> str:
    """``text`` with every ``{key}`` replaced by its live claim.

    An unknown key raises naming ``source``: a placeholder that reaches a
    prompt verbatim is a defect, never a fallback."""

    def _one(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in live_claims:
            raise KeyError(f"{source}: no variable-free claim {key!r}")
        return live_claims[key]

    return _CLAIM_KEY_RE.sub(_one, text)


#: The ``markets`` topic (S06 §5.2.3): what a run does with stock, index,
#: commodity and FX markets. It is served ONLY in ``live`` (a chat pull, the
#: MCP's ``keel_help topic=markets``), so it is not a corpus file: every file
#: under ``reference/`` is reachable by HEAD's chat and listed in
#: ``LAYERS.yaml``, and a ``crypto_only`` caller is served HEAD's corpus with
#: no such topic (S00 §3.1). It lives here, the one module both the chat and
#: the wheel read, and renders through :func:`markets_text`.
MARKETS_TOPIC = "markets"

MARKETS_TEXT = (
    "<!-- topic: markets -->\n"
    "\n"
    "## Markets beyond crypto\n"
    "\n"
    "{what_works}\n"
    "\n"
    "A strategy holds these markets through its Universe: `asset_classes` in a `top_volume`"
    " universe, or their symbols in a manual basket (`xyz:NVDA`, `xyz:GOLD`). Universe "
    "Selection has the grammar; this section says what a run does with them.\n"
    "\n"
    "### History\n"
    "\n"
    "{history} A run whose window opens before a market's first day says so once per market"
    ' and input (`SYMBOL_HISTORY_STARTS`, for example "xyz:SP500: Hyperliquid history '
    'starts 2026-03-18 — not traded before it"), and the market holds no position before '
    "that day. Nothing is borrowed from the stock's home exchange. A short history is a "
    "fact to tell the user, never a reason to refuse: say where it starts, and compare a "
    "mixed run with a crypto run over the same window.\n"
    "\n"
    "### Fees\n"
    "\n"
    "Each of these markets has its own Hyperliquid fee: the usual perp rate times the market's "
    "multiplier, below it while the market is in growth mode and above it outside (0.2 and 2 at "
    'a fee scale of 1; Backtest costs, "Fees on markets from other dexes"). Backtests and paper '
    "fills charge it per market and record what they charged.\n"
    "\n"
    "### Hours and prices outside them\n"
    "\n"
    "{off_hours} A run that held one of these markets says so once (`OFF_HOURS_PRICING`). "
    "A daily bar closes at 00:00 UTC, after the US session closes, so a stock or index "
    "market's daily close is Hyperliquid's own price at that hour, not the exchange's "
    "closing price. "
    'Keel adds no session filter. Stock markets: "Holders of this market are not paid '
    "dividends. On the ex-dividend date its price drops by the dividend, and funding "
    'usually pays longs part of it back in the days before."\n'
    "\n"
    "### Splits, halts, relists and delistings\n"
    "\n"
    "- **A stock split.** Hyperliquid closes every position in the market at the split. A "
    "backtest closes it too (`SPLIT_SETTLED`). The strategy's inputs see earlier prices "
    "divided by the split ratio, so a split is never a fake drop, while fills and P&L stay "
    "on the prices that traded.\n"
    "- **A halt by the market's deployer.** Hyperliquid closes every position at the halt. "
    "A backtest closes it and trades the market again from when Keel had checked the halt "
    "(`HALT_SETTLED`).\n"
    "- **A relist Keel is still checking.** When Hyperliquid relists a market, Keel holds "
    "it until it has checked whether the venue halted it. A held market gets no order of "
    "any kind on paper or live, no increase and no close, and the position stays as the "
    "venue left it. A backtest run meanwhile assumes the venue settled the market "
    "(`RELIST_PENDING`); run it again later for the final answer. If the check finds no "
    "halt, a later backtest shows the hold window instead (`RELIST_HOLD`).\n"
    "- **A halt, then a price jump no recorded split explains.** The market stays held "
    "until a person records what happened (`SPLIT_REVIEW_PENDING` in a backtest).\n"
    "- **A large move with no relist.** It never holds a market. A backtest notes it "
    "(`SPLIT_SUSPECTED`), and the strategy's inputs show the move as it happened.\n"
    "- **A delisting.** A backtest exits at the last listed bar, and paper and live stop "
    "trading the market, as for a delisted crypto perp.\n"
    "\n"
    "A paper position the venue settled (a split, a deployer halt, a delisting) closes "
    "once, at the last price Keel recorded, and the run's history says so. If Keel records "
    "a split only after a paper run traded the market, it corrects the run's balance as if "
    "the earlier position had settled at its pre-split price.\n"
    "\n"
    "### Margin, leverage and the exposure cap\n"
    "\n"
    "Each market has Hyperliquid's margin mode for it: cross where the market allows it, "
    "isolated where it does not, and many of these markets are isolated only. Paper records"
    " the margin type and leverage a live run would use for each fill, without simulating "
    "isolated margin or liquidation. Hyperliquid caps each market's leverage, and "
    "`PortfolioMarginCap` reads every market's cap from the resolved universe.\n"
    "\n"
    "Keel keeps the total size of positions on markets from the xyz dex at no more than the"
    " account's value, the same in backtests, paper and live, and leaves crypto positions "
    "alone. "
    "A run that was scaled says so (`BUILDER_DEX_EXPOSURE_SCALED`, with "
    "`metrics.builder_dex_cap`).\n"
    "\n"
    "### Open-interest limits\n"
    "\n"
    "Hyperliquid caps the open interest of each of these markets. At the cap nobody can add"
    " to a position there, and reducing one still works. Paper does not send the increase "
    "and says so; a backtest does not model the cap.\n"
    "\n"
    "### Fixed markets in components\n"
    "\n"
    "Some components name fixed markets: the benchmarks of `BenchmarkDemean` (BTC, ETH and "
    "SOL by default), `ResidualMomentum` (BTC and ETH) and `BetaEstimator` (BTC), the "
    "benchmark column of `RollingBeta`, and the weights of `ManualWeightAllocator`. In a "
    "universe without those markets the validator warns (`FIXED_MEMBER_NOT_IN_UNIVERSE`), "
    "and the run either changes nothing on those bars, stops with an error, or leaves those"
    " weights unused, as the warning says. Name markets the universe holds.\n"
    # S06 §5.2.7 (A3), with HM-49 (2026-11-26): Keel sets an isolated market's
    # leverage at open and never adds margin afterwards.
    "\n"
    "### Live runs on these markets\n"
    "\n"
    "Every live deployment that starts trading these markets, on any account, is started or "
    "updated in the Keel web app: a deploy, an update that adds them, a managed activation, "
    "or a strategy save that a live deployment follows. A chat, MCP or CLI request that "
    "would start them is refused with a sentence that points to the app "
    "(`BUILDER_DEX_START_NEEDS_APP`); relay it as written, with its link. The app asks to "
    "turn on Hyperliquid's unified account when the wallet uses a standard one, and asks for"
    " one acknowledgment for each dex a deployment starts: that the user does not trade "
    "from a restricted territory, and that Keel will manage the account's positions on that"
    " dex, including ones the user opened by hand, while the strategy trades there. Tell "
    "the user that before you hand off. An update that only removes these markets can be "
    "made from here; Keel then closes only the positions it opened there.\n"
    "\n"
    "A live run trades each market in its margin mode. On an isolated market it sets the "
    "leverage before it opens a position and never adds margin afterwards: an isolated "
    "position that runs out of its own margin is liquidated on its own, and Keel never moves"
    " funds into it from the rest of the account. Say so before a live deploy with these "
    "markets. If the wallet stops being a unified account, Keel closes its own positions on"
    " these markets and the deployment trades crypto only until it is updated in the app "
    "(`BUILDER_DEX_CLOSED_NOT_UNIFIED`). A market in the strategy that the deployment does "
    "not trade shows `BUILDER_DEX_NOT_TRADED`. When a run did not send an order, its history"
    " names a word and a sentence; relay the sentence. The words are `not_unified` (the "
    "wallet is not a unified account), `oi_cap` (the market is at its open-interest limit),"
    " `margin_type` (the user holds the market in isolated margin and Keel trades it in "
    "cross), `leverage` (the market's leverage or margin tier did not allow the order), "
    "`price_band` (the price was outside what Hyperliquid accepts at that moment), "
    "`no_liquidity` (no one to trade with near the price) and `delisted`. A position the "
    "market's deployer closed shows as settled, with its price.\n"
)


def markets_text(live_claims: Mapping[str, str]) -> str:
    """The ``markets`` topic with its claims rendered (``live`` only)."""
    if live_claims is None:
        raise TypeError("the markets topic is served only in the live claims phase")
    return render_claims(MARKETS_TEXT, live_claims, source="assemble.MARKETS_TEXT")


_UNIVERSE_SELECTION_MARKET = (
    '**Market**: Keel trades Hyperliquid perpetual futures only, so `"perp"` is the only valid '
    '`market` value and the default — omit `market=` or write `market="perp"`. Spot is not '
    'supported: `market="spot"`, or any other value, is refused with `UNSUPPORTED_MARKET`. '
    'There is NO `"hl_perp"` market type — when users say "HL perps", "Hyperliquid perps", or '
    '"Hyperliquid perpetuals", use `market="perp"`. The platform trades exclusively on '
    'Hyperliquid, so `"perp"` already means Hyperliquid perpetual futures.'
)

_UNIVERSE_SELECTION_MARKETS_HEAD = (
    '**Markets and asset classes**: Keel trades Hyperliquid perps, so `market="perp"` stays the '
    'only valid `market` value and the default: omit `market=` or write `market="perp"`. Spot '
    'is not supported, and `market="spot"` or any other value is refused with '
    '`UNSUPPORTED_MARKET`; there is no `"hl_perp"` market type, and "HL perps" or '
    '"Hyperliquid perpetuals" is `market="perp"`. {what_works} A `top_volume` universe picks '
    "its markets with `asset_classes`: `crypto` (Hyperliquid's native perps, the default), "
    "`stocks`, `indices`, `commodities`, `fx` and `preipo`. With no `asset_classes` the "
    'universe is crypto, so "top 30 by volume" means the 30 most traded crypto perps, and '
    "every strategy saved before the field existed keeps exactly its markets. `universe_set` "
    'keeps the classes when you leave `asset_classes` out, and `["crypto"]` clears them. A '
    "source you write is saved as written, so keep `asset_classes` in it when you edit a "
    "universe that has them. Several classes share one ranking by dollar volume: "
    '`asset_classes=["crypto", "stocks"], top_n=30` is the 30 most traded across both, and '
    "the split between them is whatever that ranking gives, so tell the user the split before "
    "saving. Category mode picks crypto sectors and a manual basket names its markets, so "
    "`asset_classes` belongs to `top_volume` alone. A market outside crypto is written with "
    "its dex prefix (`xyz:NVDA`, `xyz:GOLD`, `xyz:SP500`), never as a bare ticker: a basket "
    "that names `NVDA` drops it with a did-you-mean note, and the save still goes through "
    "with the rest. Two bare tickers are traps, because they are native crypto perps: `SPX` "
    "is a memecoin, not the S&P 500 (`xyz:SP500`), and `PAXG` is a gold token, not "
    "`xyz:GOLD`. {history} A saved list keeps its markets until the universe is resolved "
    "again. A list holding a market outside its declared classes draws a validator warning "
    "(`UNIVERSE_CLASS_EXCLUDED`), and its runs leave that market out and say so "
    "(`SYMBOL_NOT_IN_CLASS`). Resolving again changes the strategy's markets, and on a ranked "
    "universe it can change all of them, so do it only when the user asks for it: say what "
    "it would change and ask first. Stock, index, commodity and FX markets: see the "
    "`markets` section for history notes, fees, hours, splits, halts, margin and the "
    "exposure cap."
)

#: The picks paragraph (design §4.4): part of the live markets paragraph only while
#: ``KEEL_UNIVERSE_PICKS`` is on; off, the live text is main's byte for byte.
_UNIVERSE_SELECTION_PICKS = (
    "\n\n"
    "**Picks: counts per class, all of a class, a share, a history floor**. A `top_volume` "
    "universe is one or more picks. A pick is its classes plus exactly one size: `top_n`, "
    "`top_fraction` (a share of the class, `0.5` is the top half, `0.25` the top quarter) or "
    "`all=True` (every market of the class; a word, never a large `top_n`, so the count follows "
    'the venue\'s listings), plus an optional `min_history` (a duration such as `"180d"`: only '
    "markets listed on Hyperliquid at least that long). One pick is written flat, as today: "
    '`Universe(mode="top_volume", top_n=30)` (the 30 most traded crypto perps), '
    '`Universe(mode="top_volume", asset_classes=["stocks"], all=True)` (all stocks), '
    '`Universe(mode="top_volume", asset_classes=["commodities"], top_fraction=0.5)` (the top '
    'half of commodities), `Universe(mode="top_volume", top_n=20, asset_classes=["stocks"], '
    'min_history="180d")` (the 20 most traded stocks listed at least six months). Two or more '
    'picks give each class its own count: `Universe(mode="top_volume", picks=[{"classes": '
    '["crypto"], "top_n": 50}, {"classes": ["stocks"], "top_n": 10, "min_history": "180d"}])`. '
    "A class belongs to one pick; the classes inside one pick share one ranking; `picks` is "
    "never written beside `asset_classes`, `top_n`, `top_fraction`, `all` or `min_history`. "
    "`exclude_tags` leaves a kind of market out of every pick's pool before it is ranked: "
    "`etf`, `leveraged_etf`, `inverse_etf`, `preipo` (top 10 stocks with no leveraged ETFs is "
    "the 10 most traded stocks that are not leveraged ETFs). `inclusions` add named markets "
    "after everything, unranked. "
    "`volume_quartiles` is the old spelling of a share: never write it beside `top_fraction`. "
    'What the user says and what you write: "top 30 by volume", "the 30 biggest coins" is '
    '`top_n=30` (crypto); "top 50 crypto and the top 10 stocks" is `picks=[{"classes": '
    '["crypto"], "top_n": 50}, {"classes": ["stocks"], "top_n": 10}]`; "all stocks", "every '
    'commodity" is `asset_classes=["stocks"], all=True`; "top half of commodities" is '
    '`asset_classes=["commodities"], top_fraction=0.5`; "stocks that have been around a '
    'while", "established stocks", or any non-crypto pick backtested over more than a year, is '
    '`min_history="180d"` on that pick, and say why in one line; "the 60 most traded markets '
    'of any kind" is `asset_classes=["crypto", "stocks", "indices", "commodities", "fx"], '
    'top_n=60` (one pooled pick); "no ETFs", "no leveraged stuff", "no pre-IPO" is '
    '`exclude_tags=["etf"]`, `["leveraged_etf"]`, `["preipo"]`; "top 30 crypto plus gold and '
    'the S&P" is a crypto pick plus `inclusions=["xyz:GOLD", "xyz:SP500"]`, and say the two '
    'are named, not ranked; "only US stocks" cannot be written yet: say Keel cannot filter by '
    "listing country and offer a named basket from `universe_instruments` keywords. Every "
    'resolve result carries `label` (the words the app shows, such as "Top 50 crypto + Top 10 '
    'stocks · 6+ months listed"), `pick_counts` (per pick: `pool`, `after_history_floor`, '
    "`taken`) and `total` (the resolved count): before saving, state the split from "
    '`pick_counts` ("Stocks: 10 of 84 with six months of history; 107 listed"). A pick whose '
    "history floor empties its class is refused; shorten the floor or remove the class. "
    "Crypto stays the default: nothing outside crypto appears unless the user names it."
)


def _as_fact(text: str, old: str, new: str) -> str:
    """``text`` with ``old`` (exactly once) replaced by ``new``; anything else is a build error."""
    if text.count(old) != 1:
        raise ValueError(f"expected one {old[:60]!r} in the paragraph, found {text.count(old)}")
    return text.replace(old, new)


#: The served markets paragraph (``KEEL_UNIVERSE_PICKS`` on, prod and staging). QD-112 (founder, 2026-12-16;
#: Q-9824): its resolve-again and split sentences are facts, the same facts the ``refresh_universe`` input states
#: (sheet row A5). ``_UNIVERSE_SELECTION_MARKETS_HEAD`` stays main's words byte for byte
#: (``universe_picks_main_text.json``), so the off arm still serves main's text.
_UNIVERSE_SELECTION_MARKETS = (
    _as_fact(
        _as_fact(
            _UNIVERSE_SELECTION_MARKETS_HEAD,
            "the split between them is whatever that ranking gives, so tell the user the split before "
            "saving.",
            "the split between them is whatever that ranking gives; `class_counts` names it.",
        ),
        "Resolving again changes the strategy's markets, and on a ranked "
        "universe it can change all of them, so do it only when the user asks for it: say what "
        "it would change and ask first.",
        "Resolving again can change every market of a ranked universe; the save is a new version "
        "and the earlier list stays in its history.",
    )
    + _UNIVERSE_SELECTION_PICKS
)

_CHAT_SYMBOL_TRUTH = (
    "**Symbol truth**: `universe_instruments` is the ground truth for what trades on "
    "Hyperliquid — it lists every market, including delisted ones with their status. Check it "
    "(pass `symbols=[...]` for specific symbols) before asserting a symbol trades on the "
    "venue or writing any symbol into `symbols=[...]` that you have not seen in a resolver or "
    "instruments result this session. Assets with no listing (e.g. most FX pairs) do not "
    "exist on the venue no matter how common they are elsewhere — the tool's `not_found` list "
    "is the proof. Stocks, indices and commodities such as oil and gold ARE listed, on "
    "Hyperliquid's HIP-3 builder markets, which Keel does not support yet: the tool returns "
    "them under `listed_not_supported`; they are on Hyperliquid and coming soon to Keel."
)

_CHAT_SYMBOL_TRUTH_LIVE = (
    "**Symbol truth**: `universe_instruments` is the ground truth for what trades on "
    "Hyperliquid: it lists every market Keel trades, crypto and the other classes, delisted "
    "ones included with their status, and each row outside crypto carries its class. Check "
    "it (pass `symbols=[...]` for specific symbols) before asserting a symbol trades on the "
    "venue or writing any symbol into `symbols=[...]` that you have not seen in a resolver or "
    "instruments result this session. A name the user types that is listed under another "
    "symbol comes back under `listed_as` (`NVDA` is `xyz:NVDA`): write the listed symbol; more "
    "than one listed symbol means more than one market. A market listed on a dex Keel trades that has "
    "never traded comes back under `listed_without_trades`: it has no history to backtest. "
    "Assets with no listing (most FX pairs, most single stocks) do not exist on the venue "
    "however common they are elsewhere; the tool's `not_found` list is the proof. A market on "
    "another Hyperliquid dex comes back under `listed_not_supported` with its reason: it is "
    "on Hyperliquid, on a dex Keel does not trade, and it never goes in a Universe. When the "
    "entry names `also_listed_as`, the same ticker is on a dex Keel trades, and it is a "
    "different market from the one named."
)

#: Main's chat paragraphs (served while ``KEEL_UNIVERSE_PICKS`` is off).
_CHAT_MIXED_AND_RESOLVING_HEAD = (
    "**Mixed universes in the chat**. Before you set a universe that mixes classes, run "
    "`universe_resolve` on the edited source and tell the user how many markets each class "
    'got (`class_counts`). One ranking by dollar volume decides the split, so "crypto and '
    'stocks, top 30" can come back mostly stocks. The save resolves at its own moment, and '
    "its result says what it got.\n\n"
    "**Resolving again in the chat**. A saved list keeps its markets until it is resolved "
    "again, and resolving again can change every market in a ranked list. When the user asks "
    "for it (to refresh a list, or to add markets a basket dropped when it was saved), save "
    "the strategy with `update_strategy` and `refresh_universe=true`; the save resolves the "
    "declaration and reports what it got. `universe_resolve` only previews: never save the "
    "source it returns as a way to resolve again. Saving the source unchanged keeps the list "
    "it has.\n\n"
)

#: The served chat paragraphs (``KEEL_UNIVERSE_PICKS`` on). QD-112 (Q-9824): the class counts, the history floor and
#: the refresh are facts; the HEAD paragraphs above stay main's words (the off arm).
_CHAT_MIXED_AND_RESOLVING = (
    "**Mixed universes in the chat**. Before you set a universe that mixes classes, run "
    "`universe_resolve` on the edited source: its `class_counts` says how many markets each "
    'class got. One ranking by dollar volume decides the split, so "crypto and '
    'stocks, top 30" can come back mostly stocks. The save resolves at its own moment, and '
    "its result says what it got. When the user wants a count per class, write `picks` "
    "(Universe Selection, Picks) and state each pick's line from the result's `pick_counts` "
    'before saving: "Stocks: 10 of 84 with six months of history; 107 listed". A backtest '
    "window longer than a year over a non-crypto pick with no `min_history` ranks today's "
    "listings back through years some of them did not trade; `min_history='180d'` keeps the "
    "pick to markets that existed through the window, and adding it changes the universe the "
    "user asked for. A save that adds named markets (`inclusions`) to a ranked "
    "list keeps the ranking and says so (`kept_ranking`): relay its note as written; named "
    "markets are added to the ranking, never ranked into it.\n\n"
    "**Resolving again in the chat**. A saved list keeps its markets until it is resolved "
    "again, and resolving again can change every market in a ranked list. A refresh (of a "
    "list, or to add markets a basket dropped when it was saved) is a save of the strategy "
    "with `update_strategy` and `refresh_universe=true`; the save resolves the "
    "declaration and reports what it got. `universe_resolve` only previews: never save the "
    "source it returns as a way to resolve again. Saving the source unchanged keeps the list "
    "it has.\n\n"
)

_FEES_OTHER_DEXES = (
    "### Fees on markets from other dexes\n\n"
    "Hyperliquid charges each market on a builder dex its own fee: the account's perp rate "
    "times a multiplier from the market's deployer fee scale (twice the scale, or the scale "
    "plus 1 below 1), times 0.1 while the market is in growth mode. With a scale of 1, that "
    "is 0.2 in growth mode (0.9 bps against the 4.5 bps taker rate) and 2 outside it (9 "
    "bps). A backtest charges each market `fees` times its multiplier as it stands today and "
    "records every multiplier it used in `data_info.fees`; a `fees=` override scales every "
    "market the way a fee tier would. Slippage stays one number for every market. A market "
    "whose fee terms Keel does not have is not traded in that run (`FEE_TERMS_MISSING`). Read "
    "a market's multiplier from the run's `data_info.fees` or its market info, never from a "
    "table.\n\n"
)

_MAKER_SCENARIO_HEADING = "### A maker-fee backtest is a scenario, not the live default"

#: The ``live`` text of each corpus file: ``(old, new)`` pairs, each ``old``
#: exactly once in the file (S06 §5.2.1, §5.2.2, §5.2.4 to §5.2.6).
LIVE_EDITS: Mapping[str, tuple[tuple[str, str], ...]] = {
    "system/universe_selection.md": (
        (
            "`market` (`perp` only — the default), ",
            "`market` (`perp` only — the default), `asset_classes` (`top_volume` mode: the "
            "classes its ranking draws from; see Markets below), ",
        ),
        (_UNIVERSE_SELECTION_MARKET, _UNIVERSE_SELECTION_MARKETS),
    ),
    "system/chat/universe_selection.md": (
        (_CHAT_SYMBOL_TRUTH, _CHAT_SYMBOL_TRUTH_LIVE),
        (
            "**Resolved universe in the reply**.",
            _CHAT_MIXED_AND_RESOLVING + "**Resolved universe in the reply**.",
        ),
    ),
    "system/backtest_costs.md": (
        (_MAKER_SCENARIO_HEADING, _FEES_OTHER_DEXES + _MAKER_SCENARIO_HEADING),
    ),
    "system/trading_domain.md": (
        (
            "**Trend-following as the default style**: Crypto has structural momentum bias — "
            "trend strategies are more robust by default. Mean-reversion intent",
            "**Trend-following as the default style**: trend strategies are the default. Crypto "
            "has a structural momentum bias, which makes them more robust there; for stocks, "
            "indices, commodities and FX the default holds, but do not give the crypto reason "
            "for it. Mean-reversion intent",
        ),
    ),
    "system/chat/trading_domain.md": (
        (
            "Crypto has structural momentum bias — trend strategies are more robust by default. "
            "Mean reversion should only be used",
            "On crypto, a structural momentum bias makes trend strategies more robust by "
            "default; on other classes keep the default without that reason. Mean reversion "
            "should only be used",
        ),
    ),
    "system/strategy_paths.md": (
        (
            "Crypto has structural long bias and long-only is simpler to reason about.",
            "Long-only is simpler to reason about, and on crypto there is a structural long "
            "bias as well.",
        ),
    ),
    "system/chat/collaboration.md": (
        (
            "Simpler, less risk, crypto long bias.",
            "Simpler and less risk, and on crypto it follows the long bias.",
        ),
    ),
    "system/capability_boundaries.md": (
        (
            "which covers every\n  Hyperliquid market, delisted ones included, with their status.",
            "which covers every\n  Hyperliquid market Keel can hold in a strategy, crypto and "
            "the other classes,\n  delisted ones included, with their status.",
        ),
    ),
    "system/chat/costs_and_fees.md": (
        (
            "all-in maker is\n1.5 bps plus the builder fee.\n",
            "all-in maker is\n1.5 bps plus the builder fee. {keel_fee_note}\n",
        ),
    ),
}

#: The ``live`` text of two `operating_core.md` sections (S06 §5.3): the
#: head's first sentence is the ``identity`` claim alone, and the identity
#: section drops "crypto". ``(section id, ((old, new), ...))``.
LIVE_SECTION_EDITS: Mapping[str, tuple[tuple[str, str], ...]] = {
    "head": (
        (
            "Keel builds strategies for Hyperliquid's crypto perps.",
            "{identity}",
        ),
    ),
    "identity": (
        (
            "Keel is a quantitative crypto research platform for Hyperliquid:",
            "Keel is a quantitative research platform for Hyperliquid perps:",
        ),
    ),
}

#: The ``live`` head's category fact: a phrase in every phase's ``identity``
#: claim (S06 §5.3, SG9); the other four facts are the head's own.
LIVE_HEAD_FACTS: tuple[HeadFact, ...] = (
    HeadFact("category", "Keel builds strategies for Hyperliquid"),
) + HEAD_FACTS[1:]


def head_facts(live_claims: Mapping[str, str] | None = None) -> tuple[HeadFact, ...]:
    """The five facts the head carries: HEAD's, or the live head's."""
    return HEAD_FACTS if live_claims is None else LIVE_HEAD_FACTS


def _apply_edits(
    text: str, edits: Sequence[tuple[str, str]], live_claims: Mapping[str, str], *, source: str
) -> str:
    for old, new in edits:
        count = text.count(old)
        if count != 1:
            raise ValueError(
                f"{source}: a live edit's anchor occurs {count} times (must be once): {old[:80]!r}"
            )
        text = text.replace(old, render_claims(new, live_claims, source=source))
    return text


def live_edits() -> Mapping[str, tuple[tuple[str, str], ...]]:
    """The live edits as served: :data:`LIVE_EDITS` while ``KEEL_UNIVERSE_PICKS``
    is on, else the same edits with the markets paragraph as main serves it
    (no picks paragraph), so an agent is never taught a field the API refuses.

    The switch module is stdlib-only and vendored beside this builder
    (``build_data.py``), at the same place in both trees
    (``pipeline_engine/universe_picks_switch.py``), so it is read through the
    package, relatively: the vendoring contract allows this file no absolute
    import outside the standard library (``assemble_test``)."""
    from ...universe_picks_switch import universe_picks_enabled

    if universe_picks_enabled():
        return LIVE_EDITS
    return {
        path: tuple(
            (
                old,
                new.replace(_UNIVERSE_SELECTION_MARKETS, _UNIVERSE_SELECTION_MARKETS_HEAD).replace(
                    _CHAT_MIXED_AND_RESOLVING, _CHAT_MIXED_AND_RESOLVING_HEAD
                ),
            )
            for old, new in edits
        )
        for path, edits in LIVE_EDITS.items()
    }


def phase_text(path: str, text: str, live_claims: Mapping[str, str] | None = None) -> str:
    """The corpus file ``path``'s ``text`` as served.

    ``live_claims=None`` (``crypto_only``) returns ``text`` itself, HEAD's
    bytes; a mapping (``live``) applies :func:`live_edits` (:data:`LIVE_EDITS`
    with the picks paragraph while the switch is on)."""
    if live_claims is None:
        return text
    return _apply_edits(text, live_edits().get(path, ()), live_claims, source=path)


def sections_for_phase(live_claims: Mapping[str, str] | None = None) -> tuple[Section, ...]:
    """The corpus's sections as served (``None``: HEAD's, the very tuple
    :func:`load_sections` returns; a mapping: the live sections)."""
    if live_claims is None:
        return load_sections()
    return _live_sections(tuple(sorted(live_claims.items())))


@lru_cache(maxsize=4)
def _live_sections(claim_items: tuple[tuple[str, str], ...]) -> tuple[Section, ...]:
    live_claims = dict(claim_items)
    sections = load_sections()
    out = []
    for sec in sections:
        edits = LIVE_SECTION_EDITS.get(sec.id, ())
        body = _apply_edits(sec.body, edits, live_claims, source=f"operating_core.md:{sec.id}")
        out.append(sec if body == sec.body else replace(sec, body=body))
    missing = set(LIVE_SECTION_EDITS) - {s.id for s in sections}
    if missing:
        raise KeyError(f"live section edits name no section: {sorted(missing)}")
    return tuple(out)


def phase_section(section_id: str, live_claims: Mapping[str, str] | None = None) -> Section:
    """One section as served (``None``: HEAD's)."""
    if live_claims is None:
        return section(section_id)
    for s in sections_for_phase(live_claims):
        if s.id == section_id:
            return s
    raise KeyError(f"no section '{section_id}' in operating_core.md")


# ── Instructions assembly ───────────────────────────────────────────────


def _when_holds(
    sec: Section,
    *,
    live_write_loaded: bool,
    paper_loaded: bool,
    paper_listed: bool = False,
    screens: bool = False,
    research_served: bool = False,
    level1_local: bool = False,
) -> bool:
    """Whether a section's `when:` condition holds (absent = always).
    ``level1_local`` is already "the full-local profile and level 1 on"."""
    if sec.when == "level1_local":
        return level1_local
    if sec.when == "level1_local_research":
        return level1_local and research_served
    if sec.when == "level1_local_absent":
        return not level1_local
    if sec.when == "research_served":
        return research_served
    if sec.when == "screens":
        return screens
    if sec.when == "live_write_absent":
        return not live_write_loaded
    if sec.when == "paper_loaded":
        return paper_loaded
    if sec.when == "paper_listed":
        return paper_listed
    if sec.when == "paper_listed_absent":
        return not paper_listed
    return True


def _included(
    sec: Section,
    profile: str,
    *,
    live_write_loaded: bool,
    paper_loaded: bool = False,
    paper_listed: bool = False,
    screens_listed: bool = False,
    research_served: bool = False,
    level1: bool = False,
) -> bool:
    if "mcp" not in sec.surfaces:
        return False
    if sec.layer not in ("head", "body"):
        return False
    # Belt and braces: `load_sections` already refuses an always-on MCP
    # section in the opinion register; this keeps a synthetic one out too.
    if sec.register != "base":
        return False
    tags = PROFILE_TAGS[profile]
    if sec.profiles and not (set(sec.profiles) & tags):
        return False
    return _when_holds(
        sec,
        live_write_loaded=live_write_loaded,
        paper_loaded=paper_loaded,
        paper_listed=paper_listed,
        screens=screens_listed or profile != "listed",
        research_served=research_served and (screens_listed or profile != "listed"),
        level1_local=level1 and profile == "full-local",
    )


def instructions(
    profile: str = "listed",
    *,
    live_write_loaded: bool = False,
    paper_loaded: bool = False,
    paper_listed: bool = False,
    screens_listed: bool = False,
    research_served: bool = False,
    level1: bool = False,
    include_ids: bool = False,
    live_claims: Mapping[str, str] | None = None,
) -> str:
    """Assemble the server instructions for one profile.

    `profile` is a key of `PROFILE_TAGS` (`listed`, `full-hosted`,
    `full-local`). Each included section contributes its FIRST paragraph;
    blocks join with a blank line. ``paper_loaded`` is true when the server
    loaded ``keel_paper_deploy`` (S06 §3.9 row 3); a `when: paper_loaded`
    section is emitted only then. ``paper_listed`` is the listed flag (S06
    §3.4.2): `when: paper_listed` sections are emitted only with it on and
    `when: paper_listed_absent` sections only with it off. ``screens_listed``
    is the listed screens flag: a `when: screens` section is emitted on the
    full profiles always and on `listed` only with it on. ``research_served``
    is whether this server's caller is served Research: a `when:
    research_served` section is emitted only with it on. ``level1`` is
    whether the caller's level 1 is on; it moves only the ``full-local``
    string (the `level1_local*` conditions, L2-79), so off, and on every
    other profile, the string is today's. ``live_claims``
    is the caller's live claims text (hip3-markets S00 §3.8); ``None``, the
    default, is HEAD's string, and a mapping serves the live head (S06 §5.3).
    """
    if profile not in PROFILE_TAGS:
        raise ValueError(f"unknown profile {profile!r}; valid: {sorted(PROFILE_TAGS)}")
    flags = {
        "live_write_loaded": live_write_loaded,
        "paper_loaded": paper_loaded,
        "paper_listed": paper_listed,
        "screens_listed": screens_listed,
        "research_served": research_served,
        "level1": level1,
    }
    sections = sections_for_phase(live_claims)
    blocks = [s.terse for s in sections if _included(s, profile, **flags)]
    if include_ids:  # pragma: no cover - debugging aid
        return "\n\n".join(
            f"[{s.id}] {s.terse}" for s in sections if _included(s, profile, **flags)
        )
    return "\n\n".join(blocks)


#: The flags each profile's assembly reads (`_included`): listed reads the
#: listed paper and screens flags and Research; the full profiles read the
#: live-write toolset, the loaded paper tool and Research.
_PROFILE_FLAGS: Mapping[str, tuple[str, ...]] = {
    "listed": ("paper_listed", "screens_listed", "research_served"),
    "full-hosted": ("live_write_loaded", "paper_loaded", "research_served"),
    "full-local": ("live_write_loaded", "paper_loaded", "research_served"),
}


def instruction_variants(
    live_claims: Mapping[str, str] | None = None, *, level1: bool = False
) -> dict[str, str]:
    """Every instructions string the builder assembles for one claims text
    and one level 1 state: each profile under every combination of the flags
    it reads, keyed ``"<profile> <flag>=<0|1> ..."``. What the size and
    golden guards measure (L2-59), so a flag added to a profile is measured
    without a guard edit."""
    out: dict[str, str] = {}
    for profile, names in _PROFILE_FLAGS.items():
        for bits in range(1 << len(names)):
            flags = {name: bool(bits >> i & 1) for i, name in enumerate(names)}
            key = " ".join([profile] + [f"{name}={int(on)}" for name, on in flags.items()])
            out[key] = instructions(profile, live_claims=live_claims, level1=level1, **flags)
    return out


def instruction_section_ids(
    profile: str,
    *,
    live_write_loaded: bool = False,
    paper_loaded: bool = False,
    paper_listed: bool = False,
    screens_listed: bool = False,
) -> tuple[str, ...]:
    return tuple(
        s.id
        for s in load_sections()
        if _included(
            s,
            profile,
            live_write_loaded=live_write_loaded,
            paper_loaded=paper_loaded,
            paper_listed=paper_listed,
            screens_listed=screens_listed,
        )
    )


# ── The two registers (spec 01 §2.1, §2.4) ──────────────────────────────


def base_sections(sections: Sequence[Section] | None = None) -> tuple[Section, ...]:
    """Every `register: base` section, in file order."""
    secs = tuple(sections) if sections is not None else load_sections()
    return tuple(s for s in secs if s.register == "base")


def _in_profile(sec: Section, profile: str) -> bool:
    """Whether a section's `profiles:` admit `profile` (absent = every one)."""
    return not sec.profiles or bool(set(sec.profiles) & PROFILE_TAGS[profile])


def base_document(
    sections: Sequence[Section] | None = None,
    *,
    profile: str | None = None,
    paper_loaded: bool = False,
    paper_listed: bool = False,
    screens_listed: bool = False,
    live_claims: Mapping[str, str] | None = None,
) -> str:
    """The SERVED form of the corpus (spec 01 §2.1.1, R-5).

    Every `register: base` section, in file order, front matter stripped,
    the FULL body (every paragraph), joined by one blank line. This is what
    `keel_help topic=operating_core` returns — never the raw file, which
    also carries the chat's opinion layer.

    `profile` (a `PROFILE_TAGS` key) filters by each section's `profiles:`
    exactly as `instructions()` does (mcp-conversion 05 §3.3), so the listed
    profile is never served the full-only AUTH, write-through STATE, LIVE
    or `KEEL_TOOLSETS` sections. ``None`` is the whole base register, for a
    caller that is not serving one profile; an unknown profile raises.

    Serving a profile, a `when: paper_loaded` section is included only with
    ``paper_loaded`` true (S06 §3.11 item 1, PT2-28): while the paper SDK is
    held no surface, `keel_help topic=operating_core` included, names a
    paper tool. Every other `when:` keeps today's rule (served regardless;
    the live-write notice is a fact about configuration, not a held
    surface), and ``profile=None`` stays the whole base register.

    Serving a profile, the listed flag's pair follows ``paper_listed`` (S06
    §3.4.2): a `when: paper_listed` section is included only with it on and a
    `when: paper_listed_absent` section only with it off, so the flag-off
    served document is HEAD's. A `when: screens` section follows
    ``screens_listed`` on `listed` and is served on every other profile.

    ``live_claims`` (hip3-markets S00 §3.8) picks the sections' text when
    ``sections`` is not given: ``None`` (the default) is HEAD's.

    A level 1 instructions line (`when: level1_local` or
    `level1_local_research`, L2-79) is never served, on any profile or
    none: it is an instructions variant of a section this document already
    serves, so the document is today's whatever a caller's level 1 says.
    """
    if profile is not None and profile not in PROFILE_TAGS:
        raise ValueError(f"unknown profile {profile!r}; valid: {sorted(PROFILE_TAGS)}")
    if sections is None and live_claims is not None:
        sections = sections_for_phase(live_claims)
    return "\n\n".join(
        s.body.strip()
        for s in base_sections(sections)
        if s.when not in _LEVEL1_ONLY_WHENS
        and (
            profile is None
            or (
                _in_profile(s, profile)
                and _served(s, paper_loaded, paper_listed, screens_listed or profile != "listed")
            )
        )
    )


def _served(sec: Section, paper_loaded: bool, paper_listed: bool, screens: bool = True) -> bool:
    """`base_document`'s `when:` rule serving one profile: the held paper
    section and the listed flag's pair follow their flags; every other
    `when:` is served regardless (a fact about configuration)."""
    if sec.when == "paper_loaded":
        return paper_loaded
    if sec.when == "paper_listed":
        return paper_listed
    if sec.when == "paper_listed_absent":
        return not paper_listed
    if sec.when == "screens":
        return screens
    if sec.when == "research_served":
        # A pointer to Research's own topic (keel_help topic=research), not a
        # fact about configuration: the served document stays pre-Research.
        return False
    if sec.when in _LEVEL1_ONLY_WHENS:
        return False  # an instructions variant (L2-79); `base_document` drops it first
    return True


def chat_layer(sections: Sequence[Section] | None = None) -> str:
    """Keel's own chat's opinion layer (spec 01 §2.4).

    Every `register: opinion` section whose `surfaces` names `chat`, in
    file order, joined by one blank line. It is written in the chat's own
    tool vocabulary and is emitted nowhere else — not into any MCP
    instructions string, not into the base document.
    """
    secs = tuple(sections) if sections is not None else load_sections()
    return "\n\n".join(
        s.body.strip() for s in secs if s.register == "opinion" and "chat" in s.surfaces
    )


# ── The chat's always-on / pull split (W2 §6; the guard reads THIS) ─────

#: Eleven knowledge files Keel's own chat keeps always-on (86,779 B).
_ALWAYS_ON: tuple[str, ...] = (
    "pipeline_system",
    "strategy_paths",
    "strategy_patterns",
    "collaboration",
    "mistakes",
    "trading_domain",
    "composition_mechanics",
    "universe_selection",
    "reasoning_principles",
    "tool_usage",
    "dsl_syntax",
)

#: Six that move behind the chat's `dsl_reference` / knowledge tool and
#: the route modules (43,734 B — 33.5 % of the always-on knowledge).
_PULL: tuple[str, ...] = (
    "capability_boundaries",
    "strategy_phases",
    "platform-operations",
    "costs_and_fees",
    "editor_ui",
    "component_versioning",
)


def declared_always_on() -> tuple[str, ...]:
    """The knowledge sections the chat's static prompt carries always-on.

    The chat's parity guard reads ITS file set from here rather than from
    any live list, so a file added to one side and not the other reds
    (spec §5 `chat parity`).
    """
    return _ALWAYS_ON


def declared_pull() -> tuple[str, ...]:
    """The sections that move to route-, state- or tool-pull."""
    return _PULL


# ── Rule ids: one owner each ────────────────────────────────────────────


@dataclass(frozen=True)
class RuleOwner:
    """A rule id, its one owner, and the canonical sentence."""

    rule: str
    #: `core:<section-id>`, `tool:<name>`, `param:<tool>.<name>` or
    #: `rule:<CODE>` (a validator code — valid only while ARMED, R-30).
    owner: str
    canonical: str


#: agent-surface-cleanup spec 01 §2.6, as amended by review 06. One owner
#: per rule. `core:` owners are checked verbatim against their section
#: body; `tool:`/`param:` owners against the live description strings the
#: caller supplies; `rule:` owners against the validator catalog the caller
#: supplies — a `rule:` owner resolves ONLY while its code is at WARNING or
#: ERROR on the tree being built (R-30): a dormant rule is no carrier, so
#: its prose keeps the fact. For a `rule:` owner the canonical is the code.
RULE_OWNERS: tuple[RuleOwner, ...] = (
    RuleOwner("R-CATEGORY", "core:head", "Keel builds strategies for Hyperliquid's crypto perps"),
    RuleOwner(
        "R-STATUS-FIRST",
        "core:head",
        "keel_account_status reports identity, quota and capabilities",
    ),
    RuleOwner(
        "R-DEFAULTS-STATED",
        "core:head",
        "Omitted arguments take platform defaults; a run's result names its window and "
        "declarations.",
    ),
    RuleOwner("R-EXPLAIN-NOT-REPEAT", "core:head", "already shows names, ids and links"),
    RuleOwner(
        "R-SUMMARIZE-OR-COMPARE",
        "core:head",
        "One run: keel_backtest_summarize; several: keel_backtest_compare once.",
    ),
    RuleOwner(
        "R-ROUTE",
        "core:sequence",
        "keel_components_search → keel_components_get_many → "
        "keel_strategy_compose(dry_run=true) until clean → save → keel_backtest_run",
    ),
    # The chat's opinion layer owns the method rules (spec 01 §2.4).
    RuleOwner(
        "R-TWO-STEP",
        "core:chat-method",
        "strategy_component_detail_batch the whole set before update_strategy",
    ),
    RuleOwner("R-NO-HANDROLL", "core:chat-method", "search for it rather than hand-rolling it"),
    RuleOwner("R-ITERATE", "core:chat-method", "Edits are the smallest change, one at a time"),
    RuleOwner(
        "R-DEFAULTS-NOT-ASK", "core:chat-method", "Use sensible platform defaults and keep moving"
    ),
    # QD-112 (founder, 2026-12-16): the rule keeps its id; its fact is that the architecture is the request's to set
    # (sheet row B1), no longer an instruction to ask.
    RuleOwner(
        "R-ONE-QUESTION",
        "core:chat-method",
        "the request is the only source for them",
    ),
    RuleOwner("R-MECHANISM", "core:chat-method", "the mechanism, not the outcome"),
    # The composition facts moved to the validator (Q-1947, 2026-09-25):
    # ChatGPT's approval gate read compose's "required composition rules"
    # sentences as the tool prescribing classifier behaviour. Each rule is
    # armed (`TERMINAL_NOT_WEIGHTS` WARNING, `MISSING_UNIVERSE` and
    # `DICT_NOT_CONSUMED` ERROR) and has an accept fixture of its suggested
    # shape in the conformance corpus (review 06 §3.2 #3), so each owns its
    # fact (R-30); the example skeleton still shows all three.
    RuleOwner("R-WEIGHTSERIES", "rule:TERMINAL_NOT_WEIGHTS", "TERMINAL_NOT_WEIGHTS"),
    RuleOwner("R-UNIVERSE-REQUIRED", "rule:MISSING_UNIVERSE", "MISSING_UNIVERSE"),
    RuleOwner("R-PARALLEL-CONSUMED", "rule:DICT_NOT_CONSUMED", "DICT_NOT_CONSUMED"),
    # Review 06 M-1: the old "normalize after WeightConcatenator, not per
    # branch" was BACKWARDS — WeightConcatenator accepts only WeightSeries
    # branches. NORMALIZER_BEFORE_CONCAT is at WARNING on this tree and its
    # fix validates (NORMALIZER_BEFORE_CONCAT/accept_normalized_branches_*),
    # so the validator owns the fact and compose's sentence left (R-1/R-30).
    # The reference corpus keeps it as method (mistakes.md M-29).
    RuleOwner(
        "R-CONCAT-BRANCHES-SIZED",
        "rule:NORMALIZER_BEFORE_CONCAT",
        "NORMALIZER_BEFORE_CONCAT",
    ),
    # Armed on this tree (G-B, `bdfa79ddd`): the validator owns these now,
    # with a coded message and a fix, so compose's sentences left.
    RuleOwner(
        "R-FORECAST-NORMALIZER",
        "rule:FORECAST_MAGNITUDE_DISCARDED",
        "FORECAST_MAGNITUDE_DISCARDED",
    ),
    RuleOwner("R-FIXEDWEIGHT-LEVERAGECAP", "rule:FIXED_WEIGHT_UNCAPPED", "FIXED_WEIGHT_UNCAPPED"),
    RuleOwner("R-MASK-DIRECTION", "rule:MASK_ON_DIRECTIONAL_SIGNAL", "MASK_ON_DIRECTIONAL_SIGNAL"),
    RuleOwner(
        "R-POLARITY",
        "tool:keel_strategy_compose",
        "polarity is trend-following by default",
    ),
    RuleOwner(
        "R-DEFAULTS-UNIVERSE",
        "tool:keel_strategy_compose",
        "Universe(mode='top_volume', top_n=30, market='perp')",
    ),
    RuleOwner("R-HELP-TOC", "tool:keel_help", "With no `topic` it lists"),
    RuleOwner("R-SKILLS-VIA-HELP", "tool:keel_help", '`topic="skills"` lists the agent skills'),
    RuleOwner("R-QUOTA", "core:quota", "Runs and compute are metered per period"),
    RuleOwner(
        "R-OPEN-IN-APP",
        "core:surface-listed",
        "strategies that are running are managed in the Keel web app (keel_app_link)",
    ),
    # The listed line no longer carries the state sentence (04 §5.3, 05
    # §3.3: research and backtests only; no orders, funds or wallets). The
    # fact stays owned by the tool whose result states it: a read of a
    # non-HEAD version names the server's HEAD apart.
    RuleOwner("R-STATE-ON-SERVER", "tool:keel_strategy_get", "names HEAD apart"),
    RuleOwner("R-ERROR-TWICE", "tool:keel_connection_check", "failing twice on one root cause"),
    RuleOwner("R-AUTH-FLOW", "core:auth", "means call keel_auth_login"),
    RuleOwner("R-SERVER-HEAD", "core:state-model", "server HEAD is the truth"),
    RuleOwner("R-FRESHNESS", "core:live", "read its freshness first"),
    RuleOwner(
        "R-LIVE-HANDOFF", "core:live", "hand off to the web app (handoff_required, action_url)"
    ),
    RuleOwner("R-TOOLSETS", "core:live-write-notice", "KEEL_TOOLSETS="),
    RuleOwner(
        "R-DEFAULT-WINDOW",
        "tool:keel_backtest_run",
        "the window is the platform's default for the strategy's timeframe",
    ),
    RuleOwner(
        "R-DESCRIPTION-PARAM",
        "param:keel_strategy_compose.description",
        "Shown on the strategy page",
    ),
    RuleOwner("R-WATCH-NO-POLL", "tool:keel_backtest_watch", "polls to a terminal status"),
    RuleOwner("R-MONITOR-BARE", "tool:keel_live_monitor", "With no arguments"),
    RuleOwner(
        "R-DEPLOY-CEREMONY",
        "param:keel_live_deploy.direct",
        "starts the strategy from here instead of the web app, and is required with `preview=false`",
    ),
)

#: The prefix of a finding the caller did not supply the evidence to
#: settle. "I could not tell" is never "there is nothing wrong"
#: (`.claude/rules`), so an unverifiable owner is REPORTED, marked as such.
UNVERIFIED = "unverified"

#: A validator severity that makes a code a carrier (R-30).
_ARMED_SEVERITIES = frozenset({"warning", "error"})


def rule_owner_violations(
    sections: Sequence[Section] | None = None,
    *,
    rule_severities: Mapping[str, str] | None = None,
    carriers: Mapping[str, str] | None = None,
) -> list[str]:
    """Every rule id has exactly ONE owner, and the owner says it.

    Failures reported:

    * a rule id named by two or more sections whose `layer` is `head` or
      `body` — two always-on owners is the 25-places problem regrowing;
    * a `core:<id>` owner whose section does not list the rule, or whose
      canonical sentence is not in its body;
    * a `tool:`/`param:` owner whose canonical is not in the live string
      `carriers` maps it to (keys `tool:<name>` / `param:<tool>.<name>`);
    * a `rule:<CODE>` owner whose code is absent from `rule_severities`
      (code → effective severity; `""` for a DORMANT code) or is not at
      WARNING or ERROR — a dormant rule is no carrier (R-30).

    `carriers` and `rule_severities` are the caller's evidence: this module
    is stdlib-only and imports neither the tool registry nor the catalog.
    When one is not supplied, every owner it would settle is reported with
    the `UNVERIFIED` prefix rather than passed.
    """
    secs = tuple(sections) if sections is not None else load_sections()
    by_rule: dict[str, list[str]] = {}
    for s in secs:
        for rule in s.rules:
            by_rule.setdefault(rule, []).append(f"{s.id}({s.layer})")
    out: list[str] = []
    for rule, owners in sorted(by_rule.items()):
        emitted = [o for o in owners if o.endswith("(head)") or o.endswith("(body)")]
        if len(emitted) > 1:
            out.append(f"{rule}: {len(emitted)} always-on owners {sorted(emitted)}")
    declared = {s.id: s for s in secs}
    for owner in RULE_OWNERS:
        kind, _, target = owner.owner.partition(":")
        if kind == "core":
            sec = declared.get(target)
            if sec is None:
                out.append(f"{owner.rule}: owner section '{target}' does not exist")
                continue
            if owner.rule not in sec.rules:
                out.append(f"{owner.rule}: owner section '{target}' does not declare it")
            if owner.canonical not in sec.body:
                out.append(f"{owner.rule}: canonical sentence not found verbatim in '{target}'")
        elif kind in ("tool", "param"):
            if carriers is None:
                out.append(f"{UNVERIFIED} {owner.rule}: no carriers supplied for {owner.owner}")
                continue
            live = carriers.get(owner.owner)
            if live is None:
                out.append(f"{owner.rule}: owner {owner.owner} is not a registered carrier")
            elif owner.canonical not in live:
                out.append(f"{owner.rule}: canonical not found verbatim in {owner.owner}")
        elif kind == "rule":
            if rule_severities is None:
                out.append(f"{UNVERIFIED} {owner.rule}: no catalog supplied for {owner.owner}")
                continue
            if target not in rule_severities:
                out.append(f"{owner.rule}: {owner.owner} names no catalog code")
            elif rule_severities[target] not in _ARMED_SEVERITIES:
                state = rule_severities[target] or "dormant"
                out.append(
                    f"{owner.rule}: {owner.owner} is {state}, not armed — a dormant rule "
                    "is no carrier; its prose keeps the fact (R-30)"
                )
        else:
            out.append(f"{owner.rule}: unknown owner kind {owner.owner!r}")
    # Every rule a section names must have an entry in the owner map.
    mapped = {o.rule for o in RULE_OWNERS}
    for rule in sorted(by_rule):
        if rule not in mapped:
            out.append(f"{rule}: named by a section but absent from RULE_OWNERS")
    return out


# ── Sole-carrier: every instructions sentence has a live twin ───────────


@dataclass(frozen=True)
class Anchor:
    """One instructions sentence and the live strings that twin it.

    `phrases` are ANCHOR PHRASES: each must be found VERBATIM in the
    string its locator names. A paraphrase is not a twin (spec §5).
    Locators are `(kind, name[, sub])` tuples the guard resolves:

    * `("core", "<section-id>")` — a `register: base` section, served in
      full by `keel_help topic=operating_core` (`base_document()`); an
      opinion section is not served on MCP and does not resolve;
    * `("knowledge", "<stem>")` — a bundled knowledge section;
    * `("skill", "<name>")` — a bundled skill's composed text;
    * `("tool", "<keel_name>")` — that tool's description;
    * `("param", "<keel_name>", "<param>")` — a parameter description.
    """

    id: str
    sentence: str
    rules: tuple[str, ...]
    twins: tuple[tuple[tuple[str, ...], str], ...] = field(default=())


def _a(id_: str, sentence: str, rules: str, *twins: tuple[tuple[str, ...], str]) -> Anchor:
    return Anchor(id_, sentence, tuple(r.strip() for r in rules.split()), tuple(twins))


#: spec 01 §2.6, as anchors: the sentences of the LISTED instructions
#: (H*, S*, Q*, L*; H6 and L3 left with mcp-conversion 05 §3.3), then the full profiles' own sentences
#: (A*, T*, V*, N*, SH*, SL*), which claude.ai never sees and Claude Code
#: receives whole (it cuts at 4,096 characters). At least ONE twin per sentence must
#: resolve verbatim; the guard reports which, so a sentence down to its
#: last twin is visible before it becomes a sole carrier.
SOLE_CARRIER: tuple[Anchor, ...] = (
    _a(
        "H1",
        "Keel builds strategies for Hyperliquid's crypto perps",
        "R-CATEGORY",
        (("core", "identity"), "quantitative crypto research platform"),
    ),
    _a(
        "H2",
        "keel_account_status reports identity, quota and capabilities when a task needs them",
        "R-STATUS-FIRST",
        # The description names what the call returns, not when to make it
        # (Q-2080, 2026-10-01): "the first of a session" read to OpenAI's
        # scan as a trigger beyond the user's request; the head owns the
        # sequencing fact, the description twins its substance.
        (("tool", "keel_account_status"), "who is signed in"),
    ),
    _a(
        "H3",
        "omitted arguments take defaults; a run's result names what ran",
        "R-DEFAULTS-STATED",
        (("tool", "keel_backtest_run"), "the result names the window"),
    ),
    _a(
        "H4",
        "when a result carries `view`, the drawn card already shows names, ids and links",
        "R-EXPLAIN-NOT-REPEAT",
        (("skill", "strategy-creation"), "explain it in your own words"),
    ),
    _a(
        "H5",
        "one run: summarize; several: compare once",
        "R-SUMMARIZE-OR-COMPARE",
        (("tool", "keel_backtest_summarize"), "several runs together are `keel_backtest_compare`"),
    ),
    _a(
        "S1",
        "New strategy: search → detail_batch → compose(dry_run) until clean → save → run",
        "R-ROUTE",
        (("tool", "keel_strategy_compose"), "keel_components_get_many"),
        (("knowledge", "tool_usage"), "keel_components_get_many"),
    ),
    _a(
        "S2",
        "an edit to it saves its next version, not a fork",
        "R-ROUTE",
        # 2026-09-25: out of the compose/fork descriptions — ChatGPT's
        # per-call review flagged request-sorting copy there as a
        # "Suspicious Instruction". The skill (tool output) carries it; the
        # descriptions carry the FACT instead (Q-1961: compose keeps every
        # earlier version, a fork starts its own history).
        (("skill", "strategy-fork-and-iterate"), "are VERSIONS of that strategy"),
        (("tool", "keel_strategy_compose"), "earlier versions and their backtests stay"),
    ),
    _a(
        "Q1",
        "Runs and compute are metered per period",
        "R-QUOTA",
        (("tool", "keel_account_status"), "reset instant"),
        (("tool", "keel_plan_usage"), "reset instant"),
        (("core", "quota"), "Metered units"),
    ),
    _a(
        "Q2",
        "keel_plan_usage spends nothing",
        "R-QUOTA",
        (("tool", "keel_plan_usage"), "spends no quota"),
        (("core", "quota"), "so the remaining allowance is known"),
    ),
    _a(
        "Q3",
        "a plan-limit refusal is not retryable and carries its details and the resume",
        "R-QUOTA",
        (("skill", "recover-from-error"), "limit_details"),
        (("core", "quota"), "no re-login clears it"),
    ),
    _a(
        "L1",
        "This connector is for research and backtests; no orders, funds or wallets",
        "R-OPEN-IN-APP",
        (("tool", "keel_account_status"), "what this connector can do"),
    ),
    _a(
        "L2",
        "strategies that are running are managed in the Keel web app (keel_app_link)",
        "R-OPEN-IN-APP",
        (("tool", "keel_app_link"), "web app"),
    ),
    # ── the full profiles' own sentences ──
    _a(
        "A1",
        "authenticated:false / envelope → keel_auth_login",
        "R-AUTH-FLOW",
        (("tool", "keel_auth_login"), "authenticated: false"),
    ),
    _a(
        "A2",
        "scope='live' adds live consent",
        "R-AUTH-FLOW",
        (("param", "keel_auth_login", "scope"), "live-trading consent"),
    ),
    _a(
        "T1",
        "server HEAD is the truth",
        "R-SERVER-HEAD",
        (("tool", "keel_strategy_history"), "server HEAD is the source of truth"),
        (("tool", "keel_strategy_push"), "Server HEAD is the source of truth"),
    ),
    _a(
        "T2",
        "backtest_run pushes unpushed edits; auto_push=false → local_ahead",
        "R-SERVER-HEAD",
        (("param", "keel_backtest_run", "auto_push"), "local_ahead"),
    ),
    _a(
        "T3",
        "compose writes back into a same-machine checkout",
        "R-SERVER-HEAD",
        (("tool", "keel_strategy_compose"), "workspace_sync"),
    ),
    _a(
        "T4",
        "sync_conflict stops; nothing merges automatically",
        "R-SERVER-HEAD",
        (("tool", "keel_strategy_push"), "Conflict-safe"),
    ),
    _a(
        "V1",
        "keel_live_monitor reads; read freshness first",
        "R-FRESHNESS",
        (("tool", "keel_live_monitor"), "freshness"),
    ),
    _a(
        "V2",
        "deploy/control need live-write + explicit request",
        "R-LIVE-HANDOFF",
        (("tool", "keel_live_control"), "already live"),
    ),
    _a(
        "V3",
        "hand off to the web app (handoff_required, action_url)",
        "R-LIVE-HANDOFF",
        (("tool", "keel_live_deploy"), "handoff_required"),
    ),
    _a(
        "N1",
        "live-write notice / KEEL_TOOLSETS",
        "R-TOOLSETS",
        (("tool", "keel_account_status"), "KEEL_TOOLSETS"),
    ),
    _a(
        "SH1",
        "hosted: no workspace tools or keel_auth_login",
        "R-OPEN-IN-APP",
        (("tool", "keel_account_status"), "toolsets"),
        (("skill", "recover-from-error"), "hosted endpoint"),
    ),
    _a(
        "SH2",
        "hosted: files need the CLI",
        "R-OPEN-IN-APP",
        (("tool", "keel_connection_check"), "Keel CLI"),
    ),
    _a(
        "SH3",
        "hosted: keel_app_link opens charts and actions",
        "R-OPEN-IN-APP",
        (("tool", "keel_app_link"), "web app"),
    ),
    _a(
        "SL1",
        "local: charts and visual review",
        "R-OPEN-IN-APP",
        (("tool", "keel_app_link"), "tearsheet and charts"),
    ),
    _a(
        "SL2",
        "local: live management without an install",
        "R-LIVE-HANDOFF",
        (("skill", "recover-from-error"), "hosted endpoint"),
    ),
    _a(
        "SL3",
        "hosted/local: erroring twice → keel_connection_check, then keel_feedback",
        "R-ERROR-TWICE",
        (("tool", "keel_connection_check"), "failing twice on one root cause"),
        (("tool", "keel_feedback"), "when the user asks to send feedback"),
    ),
    # ── the research core's sentence (local, Research served; research_core.md) ──
    _a(
        "RS1",
        "a question about a strategy or signal the user already has is a study: plan, then run",
        "",
        # QD-112 (sheet row C2): the description opens with what the tool does; the routing words moved later.
        (("tool", "keel_research_plan"), "a study of a strategy or signal the user already has"),
    ),
    # ── the local level 1 lines (L2-79; `screens-local-level1` in screens_core.md, `study-local-level1` in
    # research_core.md: outside `system/`, every file of which is a chat strategy prompt carrier) ──
    _a(
        "LL1",
        "local, level 1: a signal is built the same way as a screen (Outputs in place of Execution), "
        "then keel_screener_run",
        "",
        (("tool", "keel_screener_run"), "`Outputs(...)` in place of `Execution(...)`"),
    ),
    _a(
        "LL2",
        "local, level 1, Research served: a study is planned from a template with show_source, its "
        "source edited and planned again, then run",
        "",
        (
            ("param", "keel_research_plan", "show_source"),
            "as the starting point for an edit sent back as source",
        ),
    ),
)


def core_twin_violations() -> list[str]:
    """A `core:` twin must be text the INSTRUCTIONS do not carry.

    The sole-carrier rule is "nothing lives only in the instructions", so
    a twin that is itself an instructions sentence proves nothing. Every
    `("core", <id>)` anchor phrase must therefore be absent from all
    three assembled strings — which is true of a `layer: skill` /
    `reference` section, and of the LONG-FORM paragraphs of a `layer:
    body` section (the builder emits only the first).
    """
    assemblies = {p: instructions(p, live_write_loaded=False) for p in PROFILE_TAGS}
    served = {s.id for s in base_sections()}
    out: list[str] = []
    for anchor in SOLE_CARRIER:
        for locator, phrase in anchor.twins:
            if locator[0] != "core":
                continue
            if locator[1] not in served:
                out.append(
                    f"{anchor.id}: core twin {locator[1]!r} is not a served base section "
                    "(an opinion section never reaches an MCP host)"
                )
            for profile, text in assemblies.items():
                if phrase in text:
                    out.append(
                        f"{anchor.id}: core twin {locator[1]!r} phrase {phrase!r} is "
                        f"itself in the {profile} instructions — not a twin"
                    )
    return out


def missing_anchors(resolved: Mapping[tuple[str, ...], str]) -> list[str]:
    """Sentences with no twin found verbatim in any live string.

    `resolved` maps each locator tuple to the live string it names. A
    locator absent from `resolved` is reported as unresolvable — "I could
    not tell" is never "there is nothing wrong" (`.claude/rules`).
    """
    out: list[str] = []
    for anchor in SOLE_CARRIER:
        found = False
        for locator, phrase in anchor.twins:
            live = resolved.get(locator)
            if live is None:
                out.append(f"{anchor.id}: locator {locator} did not resolve to a live string")
                continue
            if phrase in live:
                found = True
        if not found:
            twins = ", ".join(f"{loc}:{ph!r}" for loc, ph in anchor.twins)
            out.append(f"{anchor.id} ({anchor.sentence}): no twin found — tried {twins}")
    return out


def anchor_locators() -> tuple[tuple[str, ...], ...]:
    """Every distinct locator the sole-carrier table names."""
    seen: list[tuple[str, ...]] = []
    for anchor in SOLE_CARRIER:
        for locator, _ in anchor.twins:
            if locator not in seen:
                seen.append(locator)
    return tuple(seen)


# ── The description register (directives audit §4) ──────────────────────

#: Behavioural-directive patterns. A description states what the tool
#: does and when to invoke it; conduct belongs in the instructions and
#: the skills (directory review criteria, audit §1).
#: The list is the audit's, verbatim (§4): `BE PROACTIVE`, `ALWAYS`,
#: `NEVER`, `Do NOT ask`, `Don't ask`, `you're`, `you should`, `you must`,
#: `Load the`, `FIRST-TIME`, `Start here`, `Reach for it`, `just run it`,
#: `without asking`, `don't rewrite`, `rearchitect`, `not optional`,
#: `composing blind`, `sweep`. Nothing is added to it here — a wider net
#: would flag mechanics ("just call it again" on `keel_backtest_watch`)
#: that state what the tool DOES.
DIRECTIVE_PATTERNS: tuple[tuple[str, str], ...] = (
    ("be-proactive", r"\bBE PROACTIVE\b"),
    ("always-shout", r"\bALWAYS\b"),
    ("never-shout", r"\bNEVER\b"),
    ("do-not-ask", r"\b(?:Do NOT ask|Don't ask|do not ask|don't ask)\b"),
    ("second-person-state", r"\byou're\b|\byou should\b|\byou must\b"),
    ("load-first", r"\bLoad the\b|\bFIRST-TIME\b"),
    ("start-here", r"\bStart here\b"),
    ("reach-for-it", r"\bReach for it\b"),
    ("just-run-it", r"\bjust run it\b"),
    ("without-asking", r"\bwithout asking\b"),
    ("dont-rewrite", r"\bdon't rewrite\b|\brearchitect\b"),
    ("not-optional", r"\bnot optional\b|\bcomposing blind\b"),
    ("sweep", r"\bsweep\b"),
)

#: Class-A routing sentences are EXEMPT: "when to invoke it" is required
#: by the same rule, and intra-server sequencing is what every surveyed
#: server does (spec §0). A sentence matching this and naming one of our
#: own tools is not a directive.
ROUTING_EXEMPTION_RE = re.compile(
    r"(?:Do NOT use|Don't use|Use)\b[^.]{0,120}?\bkeel_[a-z0-9_]+"
    r"|\bkeel_[a-z0-9_]+\b[^.]{0,120}?\b(?:instead|enumerat|renders|covers|finds)"
)

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_SPLIT_RE.split(text or "") if s.strip()]


def directive_violations(descriptions: Mapping[str, str]) -> tuple[list[str], int, int]:
    """(violations, sentences scanned, routing sentences exempted).

    The two counts are the guard's non-vacuity arm: a scanner that
    exempted everything would report zero violations AND zero
    exemptions, and a scanner reading nothing would report zero
    sentences.
    """
    violations: list[str] = []
    scanned = 0
    exempted = 0
    compiled = [(name, re.compile(pat)) for name, pat in DIRECTIVE_PATTERNS]
    for owner, text in sorted(descriptions.items()):
        for sentence in _sentences(text):
            scanned += 1
            if ROUTING_EXEMPTION_RE.search(sentence):
                exempted += 1
                continue
            for name, rx in compiled:
                if rx.search(sentence):
                    violations.append(f"{owner}: [{name}] {sentence[:120]}")
                    break
    return violations, scanned, exempted


# ── The base register lint (spec 01 §4 #7) ──────────────────────────────

#: The descriptive register's one regex (Q-1804), shared by the base
#: register lint here and the listed policy scan
#: (`keel-sdk/tests/test_policy_scan.py::IMPERATIVE_RE`, which pins its
#: pattern to this one). Case-insensitive on purpose: "never auto-merged"
#: is an imperative to a model whatever its case.
IMPERATIVE_RE = re.compile(
    r"\bDo NOT\b|\bNEVER\b|\bALWAYS\b|\bMUST\b|\byou should\b|\brelay"
    r"|\bdo not use\b|\binstead call\b",
    re.IGNORECASE,
)

#: The opinion register's own words — method and posture that no
#: IMPERATIVE_RE match catches because they read as description. Head
#: fact 4 was "explain it rather than repeat it" (proposals §7 row 12),
#: deliberately NOT listed; since Q-10187 it is a fact about the card.
REGISTER_WORD_RE = re.compile(
    r"\b(keep moving|be proactive|proactively|smallest change|rearchitect|hand-roll(?:ing)?)\b",
    re.IGNORECASE,
)


def register_violations(emissions: Mapping[str, str]) -> tuple[list[str], int]:
    """(violations, emissions scanned) for text served in the BASE register.

    Every base emission — the instructions on each profile, the base
    document — must match none of `DIRECTIVE_PATTERNS` (no routing
    exemption: the instructions are not a description), `IMPERATIVE_RE`
    or `REGISTER_WORD_RE`. The count is the lint's non-vacuity arm.
    """
    compiled = [(name, re.compile(pat)) for name, pat in DIRECTIVE_PATTERNS]
    compiled += [("imperative", IMPERATIVE_RE), ("opinion-word", REGISTER_WORD_RE)]
    out: list[str] = []
    for owner, text in sorted(emissions.items()):
        for name, rx in compiled:
            for m in rx.finditer(text or ""):
                out.append(f"{owner}: [{name}] {m.group(0)!r}")
    return out, len(emissions)


# ── The description shape rule (spec 01 §2.5, R-4) ──────────────────────

#: Forbidden sentence classes, `(name, pattern, scope)`. `scope` is `all`
#: (every profile's description) or `listed` (a LISTED description only —
#: the hosted server is file-free, so a write-through mechanism is not a
#: fact about the tool that reader holds). Case-insensitive.
DESCRIPTION_CLASSES: tuple[tuple[str, str, str], ...] = (
    (
        "rendering-cadence",
        r"renders as|one-line receipt|the rendering for|at full size|one-line form"
        r"|renders what changed|renders several|renders one run",
        "all",
    ),
    ("method", r"\bMethod —|after discovery:", "all"),
    ("reply-style", r"in a reply|never needs repeating|restat|in your reply|\bpaste", "all"),
    (
        "off-surface",
        r"auto_push|local_ahead|checkout|source_file|workspace_sync|push_message|unpushed",
        "listed",
    ),
)

#: One `keel_help(topic="skill:…")` pointer per description is a fact
#: about where the method is; a second one is the method creeping back.
_SKILL_POINTER_RE = re.compile(r'topic="skill:')
_BACKTICKED_TOOL_RE = re.compile(r"`(keel_[a-z0-9_]+)`")


def _first_line(text: str) -> str:
    parts = _sentences(text)
    return parts[0] if parts else ""


def description_shape_violations(
    descriptions: Mapping[str, str],
    *,
    listed: bool,
) -> tuple[list[str], int]:
    """(violations, sentences scanned) under the description shape rule.

    `descriptions` maps an owner label to its text; `listed` says whether
    they are LISTED strings (the off-surface class applies to those only).
    Classes checked: the `DESCRIPTION_CLASSES` table, more than one
    `skill:` pointer, `IMPERATIVE_RE`, `DIRECTIVE_PATTERNS` (with the
    routing exemption `directive_violations` applies), and duplicate
    routing — a later sentence of the form "… is `keel_x`" naming a tool
    the first line already names.
    """
    classes = [
        (name, re.compile(pat, re.IGNORECASE))
        for name, pat, scope in DESCRIPTION_CLASSES
        if scope == "all" or listed
    ]
    out: list[str] = []
    scanned = 0
    for owner, text in sorted(descriptions.items()):
        sentences = _sentences(text)
        scanned += len(sentences)
        for sentence in sentences:
            for name, rx in classes:
                m = rx.search(sentence)
                if m:
                    out.append(f"{owner}: [{name}] {m.group(0)!r} in {sentence[:100]!r}")
            m = IMPERATIVE_RE.search(sentence)
            if m:
                out.append(f"{owner}: [imperative] {m.group(0)!r} in {sentence[:100]!r}")
        pointers = len(_SKILL_POINTER_RE.findall(text or ""))
        if pointers > 1:
            out.append(
                f"{owner}: [method] {pointers} skill pointers (one is a fact; more is method)"
            )
        first = _first_line(text or "")
        for tool in set(_BACKTICKED_TOOL_RE.findall(first)):
            again = re.compile(rf"\b(?:is|are)\s+`{re.escape(tool)}`")
            for sentence in sentences[1:]:
                if again.search(sentence):
                    out.append(
                        f"{owner}: [duplicate-routing] {tool} is named by the first line "
                        f"and routed again in {sentence[:100]!r}"
                    )
    directives, _, _ = directive_violations(descriptions)
    out += [f"[directive] {v}" for v in directives]
    return out, scanned


# ── Description size (HARD: the host's cut; chars REPORTED) ──────────────


def description_size_report(descriptions: Mapping[str, str]) -> dict[str, object]:
    """Measure every description. Only `over_host_cut` is a failure: past :data:`DESCRIPTION_MAX_CHARS`, counted as
    Claude Code counts it (:func:`host_chars`), the host cuts the description."""
    sizes = {
        name: {
            "chars": len(text or ""),
            "bytes": len((text or "").encode("utf-8")),
            "host_chars": host_chars(text or ""),
        }
        for name, text in descriptions.items()
    }
    return {
        "count": len(sizes),
        "sizes": sizes,
        "over_host_cut": sorted(
            f"{name}: {v['host_chars']} characters (> {DESCRIPTION_MAX_CHARS})"
            for name, v in sizes.items()
            if v["host_chars"] > DESCRIPTION_MAX_CHARS
        ),
        "over_aim_chars": sorted(
            f"{name}: {v['chars']} chars (aim {AIM_DESCRIPTION_CHARS})"
            for name, v in sizes.items()
            if v["chars"] > AIM_DESCRIPTION_CHARS
        ),
        "total_chars": sum(v["chars"] for v in sizes.values()),
        "total_bytes": sum(v["bytes"] for v in sizes.values()),
    }


# ── Skill-index conservation (size REPORTED, conservation ASSERTED) ─────


def missing_index_entries(declared: Sequence[str], composed: str) -> list[str]:
    """Sections a skill declares that its composed text never names.

    The guard asserts CONSERVATION, not a size: a skill may move a
    section out of its body, but its reference index must still name it
    (spec §5 `skill size`).
    """
    return [name for name in declared if name not in composed]


# ── Staleness lint (spec §4) ────────────────────────────────────────────

#: Forward references: prose that promises a future the product either
#: already has or never shipped.
FORWARD_REFERENCE_PATTERNS: tuple[tuple[str, str], ...] = (
    ("yet", r"\(yet\)"),
    ("future-resource", r"\bfuture\s+`?keel://|\bfuture\s+\w+\s+resource\b"),
    ("phase-2c", r"\bPhase 2C\b"),
    ("ships-in-phase", r"\bships? in Phase\b"),
)

#: Claims that a specific date is the EARLIEST data Keel has. Exactly one
#: such date may exist, and it must be the owner's
#: (`backtest_run._DEFAULT_START_DATE`) — decision D-g.
_EARLIEST_CLAIM_RE = re.compile(
    r"(?:earliest|oldest|history begins|data begins|start of history)"
    r"[^.\n]{0,80}?(20\d\d-\d\d-\d\d)"
    r"|(20\d\d-\d\d-\d\d)[^.\n]{0,40}?(?:earliest|oldest)",
    re.IGNORECASE,
)

_TOOL_NAME_RE = re.compile(r"\bkeel_[a-z0-9_]+\b")

#: Pending staleness items, each owned by another lane of this build and
#: named with the W2 §5 item it is. The guard REQUIRES each to still be
#: present: an acknowledgement that no longer matches anything is itself
#: a failure, so this list cannot rot into a permanent exemption.
STALENESS_ACKNOWLEDGED: Mapping[str, str] = {
    # Empty, and it should stay that way: W2 §5's S1 ("(yet)" in
    # backtest-and-analyze) and S2 (the "future `keel://…` resource" in
    # strategy_log) were both fixed by lane G2/G3 before this lint
    # landed, so nothing needs acknowledging. An entry here is a
    # DATED exemption another lane owns, and
    # `acknowledged_but_absent()` fails once its item is gone, so the map
    # cannot rot into a permanent hole.
}


def forward_reference_violations(
    corpus: Mapping[str, str],
    acknowledged: Mapping[str, str] | None = None,
) -> list[str]:
    acks = STALENESS_ACKNOWLEDGED if acknowledged is None else acknowledged
    out: list[str] = []
    for owner, text in sorted(corpus.items()):
        for name, pat in FORWARD_REFERENCE_PATTERNS:
            if re.search(pat, text or "", re.IGNORECASE):
                if acks.get(owner) == name:
                    continue
                out.append(f"{owner}: forward reference [{name}]")
    return out


def acknowledged_but_absent(
    corpus: Mapping[str, str],
    acknowledged: Mapping[str, str] | None = None,
) -> list[str]:
    """Acknowledgements whose item is gone — remove the acknowledgement."""
    acks = STALENESS_ACKNOWLEDGED if acknowledged is None else acknowledged
    out: list[str] = []
    patterns = dict(FORWARD_REFERENCE_PATTERNS)
    for owner, name in sorted(acks.items()):
        text = corpus.get(owner)
        if text is None:
            out.append(f"{owner}: acknowledged but the owner is not in the corpus")
            continue
        if not re.search(patterns[name], text, re.IGNORECASE):
            out.append(f"{owner}: acknowledged [{name}] no longer present — drop the entry")
    return out


def unknown_tool_violations(
    corpus: Mapping[str, str], known: frozenset[str] | set[str]
) -> list[str]:
    """`keel_*` names in prose that the registry does not know (S11)."""
    out: list[str] = []
    for owner, text in sorted(corpus.items()):
        for ref in sorted(set(_TOOL_NAME_RE.findall(text or ""))):
            if ref not in known:
                out.append(f"{owner}: unknown tool name {ref}")
    return out


def earliest_data_violations(corpus: Mapping[str, str], owner_date: str) -> list[str]:
    """One earliest-data owner: every such claim renders the same date."""
    found: dict[str, list[str]] = {}
    for owner, text in sorted(corpus.items()):
        for match in _EARLIEST_CLAIM_RE.finditer(text or ""):
            date = match.group(1) or match.group(2)
            found.setdefault(date, []).append(owner)
    out = [
        f"{date}: claimed as earliest data in {sorted(set(owners))} (owner is {owner_date})"
        for date, owners in sorted(found.items())
        if date != owner_date
    ]
    return out


def earliest_data_claims(corpus: Mapping[str, str]) -> dict[str, list[str]]:
    """Every earliest-data claim by date — the lint's non-vacuity arm."""
    found: dict[str, list[str]] = {}
    for owner, text in sorted(corpus.items()):
        for match in _EARLIEST_CLAIM_RE.finditer(text or ""):
            date = match.group(1) or match.group(2)
            found.setdefault(date, []).append(owner)
    return found


def staleness_violations(
    corpus: Mapping[str, str],
    known_tools: frozenset[str] | set[str],
    owner_date: str,
) -> list[str]:
    """Every staleness rule, in one call."""
    return (
        forward_reference_violations(corpus)
        + acknowledged_but_absent(corpus)
        + unknown_tool_violations(corpus, known_tools)
        + earliest_data_violations(corpus, owner_date)
    )
