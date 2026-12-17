"""The search index's one builder (spec 08-search §5.1, QD-97: one index, built once, read by every surface).

One corpus, two kinds of document:

* **components**: every component of the bundled registry, fielded (the name and its words, the category, the
  description's first paragraph, the usage hint, the rest of the description, the parameters);
* **sections**: every ``##`` / ``###`` section of every doc ``keel_help`` serves, split exactly as ``keel_help``
  splits it (:func:`doc_sections`, the one splitter, which ``help.py`` imports back), so every hit is a
  ``topic#section`` that ``keel_help`` reads. Each section carries its context (the topic's title and, for a ``###``,
  its ``##``), the concept lines Keel's own ``composition_patterns`` topic writes for it, and its first line.

Nothing is written for search alone: the concept layer is the topic's own ``concept:`` / ``cannot:`` lines, and the
one hand-written vocabulary file (``vocabulary.py``) is read at query time and never served (QD-85).

The input is the BUNDLE (``keel/data``: ``registry.json`` and the ``knowledge`` / ``reference`` / ``patterns`` docs),
which ``scripts/build_data.py`` writes from the monorepo's sources just before it calls :func:`build_index` and
writes ``keel/data/search_index.json``. A process whose bundle carries no index builds the same thing in memory from
the same files (:func:`keel.search.score.load_index`), so the two paths cannot disagree.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from importlib import resources
from importlib.resources.abc import Traversable
from typing import Any

from .score import CAMEL, FIELDS, words


#: The bundled docs' directories, as ``keel_help`` reads them.
KNOWLEDGE_DIRS = ("knowledge", "reference", "patterns")
#: The index file ``build_data.py`` writes beside ``registry.json``.
INDEX_FILE = "search_index.json"
#: Bumped when the index's shape changes; the reader refuses any other.
INDEX_FORMAT = 2
#: Topics left out of the index. ``operating_core`` is in every server's instructions already, and the text a
#: surface serves for it is assembled per profile (``keel.data.knowledge.served_section``), so no single split of it
#: is the one a caller reads.
UNINDEXED_TOPICS = frozenset({"operating_core"})
#: The composition topic, whose ``concept:`` and ``cannot:`` lines are the concept layer.
COMPOSITION_TOPIC = "composition_patterns"
#: The section every ``cannot:`` line belongs to.
CANNOT_SECTION = f"{COMPOSITION_TOPIC}#what-cannot-be-composed"

_SECTION_HEADING = re.compile(r"^(#{2,3})\s+(.+?)\s*#*\s*$")
_FENCE = re.compile(r"^\s*(```|~~~)")
_COMMENT = re.compile(r"<!--.*?-->\n?", re.S)
_CODE_BLOCK = re.compile(r"```.*?```", re.S)
_CONCEPT = re.compile(r"<!--\s*concept:(.*?)\|\s*parts:(.*?)-->")
#: ``read:`` (optional, Q-9755): the ``topic#section`` that carries a strategy building the nearest.
_CANNOT = re.compile(r"<!--\s*cannot:(.*?)\|\s*why:(.*?)\|\s*nearest:(.*?)(?:\|\s*read:(.*?))?-->")
#: A section's first line, as a search answer quotes it.
FIRST_LINE_CHARS = 160


def normalize_topic(stem: str) -> str:
    """A doc's topic as ``keel_help`` folds it: lower case, ``-`` and spaces to ``_``."""
    return stem.strip().lower().replace("-", "_").replace(" ", "_")


def section_slug(title: str) -> str:
    """A heading's anchor as GitHub writes one: lower case, punctuation dropped, each run of spaces, ``_`` or ``-``
    one ``-``. The request's anchor folds the same way, so ``Study types``, ``study_types`` and ``study-types``
    read one section."""
    text = re.sub(r"[^\w\s-]", "", title.lower())
    return re.sub(r"[\s_-]+", "-", text).strip("-")


def doc_sections(body: str) -> list[tuple[str, str, str]]:
    """``(slug, title, text)`` for each ``##`` and ``###`` heading outside fenced code, in order. A section's text
    runs from its heading to the next heading of the same or a higher level, so a ``##`` holds its ``###``s. A
    repeated slug gets ``-1``, ``-2`` after the first, as GitHub's anchors do. THE splitter: ``keel_help`` reads a
    section with it and the index is built with it, so every hit reads back."""
    lines = body.splitlines(keepends=True)
    heads: list[tuple[int, int, str]] = []
    fenced = False
    for i, line in enumerate(lines):
        if _FENCE.match(line):
            fenced = not fenced
            continue
        match = None if fenced else _SECTION_HEADING.match(line.rstrip("\n"))
        if match:
            heads.append((i, len(match.group(1)), match.group(2).strip()))
    out: list[tuple[str, str, str]] = []
    seen: dict[str, int] = {}
    for n, (start, level, title) in enumerate(heads):
        end = next((i for i, lv, _t in heads[n + 1 :] if lv <= level), len(lines))
        base = section_slug(title) or "section"
        count = seen.get(base, 0)
        seen[base] = count + 1
        slug = base if count == 0 else f"{base}-{count}"
        out.append((slug, title, "".join(lines[start:end]).rstrip() + "\n"))
    return out


def _levels(body: str) -> dict[str, int]:
    """Each section's heading level (2 or 3), by the same walk :func:`doc_sections` makes."""
    levels: list[int] = []
    fenced = False
    for line in body.splitlines():
        if _FENCE.match(line):
            fenced = not fenced
            continue
        match = None if fenced else _SECTION_HEADING.match(line)
        if match:
            levels.append(len(match.group(1)))
    return {slug: lv for (slug, _t, _x), lv in zip(doc_sections(body), levels)}


def _first_line(text: str) -> str:
    """The section's first line of prose: not its heading, a comment, code, a table or a list marker alone."""
    fenced = False
    for raw in _COMMENT.sub("", text).splitlines()[1:]:
        line = raw.strip()
        if _FENCE.match(line):
            fenced = not fenced
            continue
        if fenced or not line or line.startswith(("#", "|", "---")):
            continue
        line = line.lstrip("-*> ").strip()
        if line:
            return (
                line
                if len(line) <= FIRST_LINE_CHARS
                else line[: FIRST_LINE_CHARS - 1].rstrip() + "…"
            )
    return ""


#: A passage grows paragraph by paragraph up to about this many characters (the measured median is about 500).
PASSAGE_CHARS = 900
#: The most a search answer quotes of a passage (08-search §9.6).
PASSAGE_MAX = 700


def own_text(text: str) -> str:
    """A section's own text: from under its heading to the next heading of any level (a ``##`` holds its intro, its
    ``###``s are their own sections), fenced code kept whole, comments dropped."""
    out: list[str] = []
    fenced = False
    for line in _COMMENT.sub("", text).splitlines()[1:]:
        if _FENCE.match(line):
            fenced = not fenced
        elif not fenced and _SECTION_HEADING.match(line):
            break
        out.append(line)
    return "\n".join(out).strip()


def passages(text: str) -> list[str]:
    """A section's own text (:func:`own_text`) in passages (08-search §9.3, R37): its paragraphs, a fenced block never
    split, merged up to about :data:`PASSAGE_CHARS`. The section's address stays the passage's stable id: a passage is
    what an answer quotes, the section what ``keel_help`` reads whole."""
    paragraphs: list[str] = []
    current: list[str] = []
    fenced = False
    for line in own_text(text).splitlines():
        if _FENCE.match(line):
            fenced = not fenced
        current.append(line)
        if not fenced and not line.strip():
            paragraphs.append("\n".join(current).strip())
            current = []
    paragraphs.append("\n".join(current).strip())
    out: list[str] = []
    chunk = ""
    for para in (p for p in paragraphs if p):
        if chunk and len(chunk) + len(para) > PASSAGE_CHARS:
            out.append(chunk)
            chunk = ""
        chunk = f"{chunk}\n\n{para}".strip()
    if chunk:
        out.append(chunk)
    return out


def _topic_lead(body: str) -> tuple[str, str]:
    """``(title, first sentence)`` of a doc: its ``#`` heading and the first sentence before its first section."""
    clean = _COMMENT.sub("", body)
    title = next((ln.lstrip("#").strip() for ln in clean.splitlines() if ln.startswith("# ")), "")
    lead = clean.split("\n## ", 1)[0]
    prose = " ".join(
        ln.strip() for ln in lead.splitlines() if ln.strip() and not ln.lstrip().startswith("#")
    )
    return title, re.split(r"(?<=[.!?])\s", prose, maxsplit=1)[0][:200]


def concept_lines(text: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The composition topic's concept layer: ``[{section, phrases, parts}]`` for each ``<!-- concept: … | parts: …
    -->`` (the ``##`` it sits under), and ``[{section, phrases, why, nearest}]`` for each ``<!-- cannot: … -->``, with
    ``read`` (the ``topic#section`` whose strategy builds the nearest) when the line names one (Q-9755).
    Keel's own text, read from the topic, so a new worked composition is searchable with no edit here."""
    builds: list[dict[str, Any]] = []
    cannot: list[dict[str, Any]] = []
    slugs = {title: slug for slug, title, _t in doc_sections(text)}
    section = ""
    for line in text.splitlines():
        if line.startswith("## "):
            section = f"{COMPOSITION_TOPIC}#{slugs.get(line[3:].strip(), section_slug(line[3:]))}"
            continue
        found = _CONCEPT.search(line)
        if found:
            builds.append(
                {
                    "section": section,
                    "phrases": [p.strip().lower() for p in found.group(1).split(",") if p.strip()],
                    "parts": [p.strip() for p in found.group(2).split(",") if p.strip()],
                }
            )
            continue
        found = _CANNOT.search(line)
        if found:
            entry = {
                "section": CANNOT_SECTION,
                "phrases": [p.strip().lower() for p in found.group(1).split(",") if p.strip()],
                "why": found.group(2).strip(),
                "nearest": found.group(3).strip(),
            }
            if found.group(4) and found.group(4).strip():
                entry["read"] = found.group(4).strip()
            cannot.append(entry)
    return builds, cannot


def _counts(text: str) -> dict[str, int]:
    return dict(Counter(words(text)))


def _pairs(*texts: str) -> list[str]:
    out: set[str] = set()
    for text in texts:
        w = words(text)
        out |= {f"{a} {b}" for a, b in zip(w, w[1:])}
    return sorted(out)


def _fields(values: dict[str, str]) -> dict[str, dict[str, int]]:
    return {f: c for f in FIELDS if (c := _counts(values.get(f, "")))}


def component_document(comp: dict[str, Any], questions: list[str] | None = None) -> dict[str, Any]:
    """One component as the index holds it (with its build-time questions, when it has them)."""
    name = str(comp["name"])
    desc = comp.get("description") or ""
    summary = desc.strip().split("\n\n")[0]
    values = {
        "name": f"{name} {' '.join(CAMEL.findall(name))}",
        "cat": f"{comp.get('category')} {comp.get('sub_category') or ''}".replace("_", " "),
        "summary": summary,
        "hint": comp.get("usage_hint") or "",
        "body": desc[len(summary) :][:3000],
        "params": " ".join(
            f"{p.get('name')} {(p.get('description') or '')[:120]}"
            for p in comp.get("parameters") or ()
        ),
        "questions": " ".join(questions or ()),
    }
    return {
        "id": name,
        "kind": "component",
        "deprecated": (comp.get("status") or "active") == "deprecated",
        "f": _fields(values),
        "p": _pairs(values["name"], values["summary"]),
    }


def section_documents(
    topic: str,
    body: str,
    concepts: dict[str, str],
    questions: dict[str, list[str]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Every section of one served doc as the index holds it (with its context, concept lines, parent and build-time
    questions), and its passages, each with its header: the topic's title and heading path, the topic's first
    sentence and, for a composition, its concept line (08-search §9.3)."""
    questions = questions or {}
    title, first_sentence = _topic_lead(body)
    title = title or topic
    levels = _levels(body)
    sections: list[dict[str, Any]] = []
    chunks: list[dict[str, Any]] = []
    parent, parent_id = "", None
    for slug, stitle, text in doc_sections(body):
        sid = f"{topic}#{slug}"
        if levels.get(slug, 2) == 2:
            parent, parent_id = stitle, sid
            context, up = title, None
        else:
            context, up = f"{title} > {parent}", parent_id
        prose = _CODE_BLOCK.sub(" ", _COMMENT.sub("", text))
        asked = " ".join(questions.get(sid, []))
        values = {
            "name": f"{stitle} {topic.replace('_', ' ')}",
            "concept": concepts.get(sid, ""),
            "context": context,
            "summary": prose[:600],
            "body": prose[600:3000],
            "questions": asked,
        }
        doc = {
            "id": sid,
            "kind": "section",
            "topic": topic,
            "title": stitle,
            "context": context,
            "first": _first_line(text),
            "f": _fields(values),
            "p": _pairs(values["name"], values["concept"], values["summary"]),
        }
        if up:
            doc["parent"] = up
        sections.append(doc)
        header = f"{context} > {stitle}. {first_sentence} {concepts.get(sid, '')}".strip()
        for n, chunk in enumerate(passages(text) or [stitle]):
            pvalues = {
                "name": header,
                "summary": chunk[:600],
                "body": chunk[600:],
                "questions": asked,
            }
            chunks.append(
                {
                    "id": f"{sid}~{n}",
                    "kind": "passage",
                    "section": sid,
                    "topic": topic,
                    "text": chunk,
                    "f": _fields(pvalues),
                    "p": _pairs(header, pvalues["summary"]),
                }
            )
    return sections, chunks


def build_index(
    components: list[dict[str, Any]],
    docs: dict[str, str],
    questions: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    """The index from the registry's components, the served docs (``{normalized topic: body}``) and the build-time
    questions (``{component name or topic#section: [question, ...]}``). Pure: the same inputs give the same index,
    byte for byte once serialized with sorted keys."""
    questions = questions or {}
    composition = docs.get(COMPOSITION_TOPIC, "")
    builds, cannot = concept_lines(composition)
    concepts: dict[str, str] = {}
    for entry in [*builds, *cannot]:
        concepts[entry["section"]] = (
            concepts.get(entry["section"], "") + " " + " ".join(entry["phrases"])
        ).strip()
    documents = [
        component_document(c, questions.get(c["name"])) for c in components if c.get("name")
    ]
    chunks: list[dict[str, Any]] = []
    for topic in sorted(docs):
        if topic in UNINDEXED_TOPICS:
            continue
        sections, passages_of = section_documents(topic, docs[topic], concepts, questions)
        documents.extend(sections)
        chunks.extend(passages_of)
    return {
        "format": INDEX_FORMAT,
        "documents": documents,
        "passages": chunks,
        "concepts": builds,
        "cannot": cannot,
    }


def _data_root(data: Traversable | None) -> Traversable:
    return data if data is not None else resources.files("keel.data")


def bundled_docs(data: Traversable | None = None) -> dict[str, str]:
    """``{normalized topic: body}`` for every doc in the bundle's knowledge, reference and patterns directories, as
    ``keel_help`` lists them (the first directory a topic appears in wins, as in ``help._bundled_index``)."""
    root = _data_root(data)
    docs: dict[str, str] = {}
    for sub in KNOWLEDGE_DIRS:
        folder = root.joinpath(sub)
        if not folder.is_dir():
            continue
        for entry in sorted(folder.iterdir(), key=lambda e: e.name):
            if entry.name.endswith(".md"):
                docs.setdefault(normalize_topic(entry.name[:-3]), entry.read_text(encoding="utf-8"))
    return docs


def bundled_components(data: Traversable | None = None) -> list[dict[str, Any]]:
    """The bundle's ``registry.json`` components, in registry order."""
    return json.loads(_data_root(data).joinpath("registry.json").read_text(encoding="utf-8"))[
        "components"
    ]


def build_bundled_index(data: Traversable | None = None) -> dict[str, Any]:
    """The index of a bundle (default: this package's ``keel/data``), with the build-time questions this package
    checks in. ``build_data.py`` calls it on the directory it has just written; a process with no vendored index calls
    it on its own bundle."""
    return build_index(bundled_components(data), bundled_docs(data), bundled_questions())


# ── Build-time questions (08-search §9.7 stage 3, R37 item 3) ────────────────────────────────────────────────────
#
# Four or five questions per section and per component, written once by a model from the document's own text, blind
# to the gate's query sets, and checked in as source (``questions/sections.json``, ``questions/components.json``).
# They are an index field (weight 2.0) and never served. Each file records the digest of the text every set was
# written from; :func:`stale_questions` names each document whose text has changed since, or that has none, and
# ``tests/test_search_questions.py`` holds that list empty. No model is called at build or query time.

QUESTION_FILES = ("sections.json", "components.json")


def section_digest(text: str) -> str:
    """The digest a section's questions record: its text from its heading on, comments dropped, ends trimmed."""
    return hashlib.sha256(_COMMENT.sub("", text).strip().encode("utf-8")).hexdigest()[:16]


def component_digest(comp: dict[str, Any]) -> str:
    """The digest a component's questions record: its name, description, usage hint and parameters' words."""
    words = {
        "name": comp.get("name"),
        "description": comp.get("description") or "",
        "usage_hint": comp.get("usage_hint") or "",
        "parameters": [
            [p.get("name"), p.get("description") or ""] for p in comp.get("parameters") or ()
        ],
    }
    return hashlib.sha256(json.dumps(words, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def _question_files() -> list[dict[str, Any]]:
    root = resources.files("keel.search").joinpath("questions")
    return [json.loads(root.joinpath(name).read_text(encoding="utf-8")) for name in QUESTION_FILES]


def bundled_questions() -> dict[str, list[str]]:
    """``{component name or topic#section: [question, ...]}`` from the checked-in files."""
    out: dict[str, list[str]] = {}
    for data in _question_files():
        out.update(data["questions"])
    return out


def stale_questions(data: Traversable | None = None) -> list[str]:
    """Every indexed section and visible component whose questions are missing or were written from other text, as
    ``"<id>: changed"`` / ``"<id>: none"``. Empty when every set matches the text it was written from."""
    written: dict[str, str] = {}
    have: set[str] = set()
    for file in _question_files():
        written.update(file["written_from"])
        have |= set(file["questions"])
    current: dict[str, str] = {}
    for topic, body in bundled_docs(data).items():
        if topic in UNINDEXED_TOPICS:
            continue
        for slug, _title, text in doc_sections(body):
            current[f"{topic}#{slug}"] = section_digest(text)
    for comp in bundled_components(data):
        if comp.get("name") and (comp.get("status") or "active") != "deprecated":
            current[comp["name"]] = component_digest(comp)
    return [
        f"{doc_id}: {'none' if doc_id not in have else 'changed'}"
        for doc_id, digest in sorted(current.items())
        if doc_id not in have or written.get(doc_id) != digest
    ]


def dumps(index: dict[str, Any]) -> str:
    """The index as the vendored file holds it: compact, keys sorted, so a rebuild of the same inputs is identical."""
    return json.dumps(index, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"
