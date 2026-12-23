"""The search's one scorer (spec 08-search §5.1, design A): words in, ranked components and sections out.

BM25 over fields (BM25F) on one index of components and knowledge sections, with:

* a light stemmer and names split on their capitals (``RollingMean`` is "rolling mean");
* the concept layer: the ``composition_patterns`` topic's own ``concept:`` / ``cannot:`` lines, indexed as a field
  of their section and used as a pin (a query that names a concept phrase leads with that section, as K4 did);
* the vocabulary map (``vocabulary.py``), adding Keel's words for a person's at half weight;
* the name pin: a component whose every name word is in the query leads ("rolling mean" names ``RollingMean``);
* the alias pin: an abbreviation or a curated name hint ("ema" is ``EWMA``), or a name written as one word
  ("supertrend"), names its component (agent-surface-quality Q4); :func:`correct` reads a word at one edit from one
  component name when the words find nothing.

Plain Python, no dependency, the same bytes on every surface (hosted, the local server, the CLI). Stage 2 of the
spec (a second ranking fused by rank, or a reranker) slots in as another arm in :func:`rank`; the index's documents
already carry their context (the topic and parent heading) for it.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Collection
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from typing import Any

from .vocabulary import ABBREVIATIONS, VOCABULARY


#: Words that carry no meaning for a search.
STOP = frozenset(
    "a an the of to and or by for in on at with as is it its my over into from per each when until so that this "
    "be are was were i me we you your our their they them what which who how do does did can could should would "
    "will just than then there here all any some one two not no up down out".split()
)
#: A name's words: ``RollingMean`` -> ``Rolling``, ``Mean``; ``VWAPBand`` -> ``VWAP``, ``Band``.
CAMEL = re.compile(r"[A-Z]+(?![a-z])|[A-Z][a-z0-9]*|[a-z0-9]+")
_RAW = re.compile(r"[A-Za-z0-9]+")
_LOWER = re.compile(r"[a-z0-9]+")
_MIXED = re.compile(r"[a-z][A-Z]|[A-Z]{2}[a-z]")

#: The fields a document may carry, and each one's weight. ``context`` (the topic and parent heading of a section)
#: weighs nothing on a section (a passage carries it as its name); ``questions`` are the build-time questions written
#: from the document's own text (08-search §9.7 stage 3), checked in as source and never served. Their weight, 1.0,
#: was chosen on the gate's development half (the prototype's 2.0 scored knowledge 52 / 67 / 91 there, 1.0 55 / 70 /
#: 91) and holds better on every held-out arm.
FIELDS: tuple[str, ...] = (
    "name",
    "concept",
    "context",
    "cat",
    "summary",
    "hint",
    "body",
    "params",
    "questions",
)
WEIGHTS: dict[str, float] = {
    "name": 3.0,
    "concept": 3.0,
    "context": 0.0,
    "cat": 1.0,
    "summary": 1.5,
    "hint": 1.0,
    "body": 0.4,
    "params": 0.4,
    "questions": 1.0,
}
#: The fields each kind of document has (a missing one counts as empty in the field's average length). A passage is
#: scored apart from the components and sections (its own lengths and word counts), as 08-search §9.3 measured it.
KIND_FIELDS: dict[str, tuple[str, ...]] = {
    "component": ("name", "cat", "summary", "hint", "body", "params", "questions"),
    "section": ("name", "concept", "context", "summary", "body", "questions"),
    "passage": ("name", "summary", "body", "questions"),
}
#: Reciprocal-rank fusion's constant: a knowledge search fuses the section and the passage rankings (08-search §9.3).
RRF_K = 60
K1 = 1.2
B = 0.6
#: Points for each pair of adjacent query words a document's name, concept or summary also has side by side.
PAIR_BONUS = 1.5
#: A vocabulary word's weight against a word the query itself used.
VOCABULARY_WEIGHT = 0.5
#: How deep the scored ranking goes before the pins (the pins may add named components from below it).
DEPTH = 40
#: At most this many concept-pinned or leading composition sections head a component search.
LEAD_SECTIONS = 2
_COMPOSITION = "composition_patterns#"
#: A one-word name (``Lag``, ``IsLong``: "is" is a stop word) pins only in a query of at most this many words: in a
#: longer one ("long the top N and short the bottom N") the word is not naming the component. Chosen on the gate's
#: development half (answer top 1 58 to 64, the index 58 to 61); held-out half 59 to 63 and 59 to 62.
NAME_PIN_ONE_WORD: int | None = 2


def stem(token: str) -> str:
    """A light suffix stripper: ``rolling`` -> ``roll``, ``coins`` -> ``coin``, ``classes`` -> ``class``."""
    for suffix, repl in (
        ("ies", "y"),
        ("sses", "ss"),
        ("ing", ""),
        ("ed", ""),
        ("es", ""),
        ("s", ""),
    ):
        if len(token) > 4 and token.endswith(suffix) and not token.endswith("ss"):
            return token[: -len(suffix)] + repl
    return token


def words(text: str | None) -> list[str]:
    """The text's search words, in order: split on its capitals where it mixes case, lower case, stop words out,
    stemmed."""
    out: list[str] = []
    for raw in _RAW.findall(text or ""):
        parts = CAMEL.findall(raw) if _MIXED.search(raw) else [raw]
        for part in parts:
            low = part.lower()
            if low not in STOP:
                out.append(stem(low))
    return out


def name_words(name: str) -> frozenset[str]:
    """A component name's words, as :func:`words` reads them (``RollingMean`` -> ``roll``, ``mean``)."""
    return frozenset(words(" ".join(CAMEL.findall(name))))


def split_name(name: str) -> str:
    """A component name with its capitals split into lower-case words: ``RollingMean`` -> ``rolling mean``."""
    return " ".join(part.lower() for part in CAMEL.findall(name or ""))


_SEPARATORS = re.compile(r"[\s_\-]+")


def keyword_matches(components: list[dict[str, Any]], keyword: str) -> list[dict[str, Any]]:
    """The components ``keyword`` names (it narrows; the caller's ranking orders): its text inside the name, or
    inside the name with its capitals split into words ("rolling mean" is inside "rolling mean", which the literal
    test of ``RollingMean`` never matched: R32), or a word of the description that starts with it. Name matches
    first; case-insensitive; ``_``, ``-`` and spaces in the keyword read as one space against the split name."""
    kw = (keyword or "").strip().lower()
    if not kw:
        return list(components)
    spaced = _SEPARATORS.sub(" ", kw)
    word_start = re.compile(r"(?<![a-z0-9])" + re.escape(kw))
    by_name = {c.get("name"): c for c in components}
    # Q4: the components an alias or the name written as one word names lead ("ema" keeps EWMA, which it is not inside)
    named = [by_name[n] for n in aliased(kw, [n for n in by_name if n])]
    named += [
        c
        for c in components
        if c not in named
        and (kw in (c.get("name") or "").lower() or spaced in split_name(c.get("name") or ""))
    ]
    seen = {id(c) for c in named}
    described = [
        c
        for c in components
        if id(c) not in seen and word_start.search((c.get("description") or "").lower())
    ]
    return named + described


@lru_cache(maxsize=1)
def alias_map() -> dict[str, tuple[str, ...]]:
    """Every alias a search reads, lower case: :data:`~keel.search.vocabulary.ABBREVIATIONS` and the curated
    unknown-name hints (``COMPONENT_NAME_HINTS``, 17 entries; the vendored ``pipeline_engine`` copy ships in the
    wheel). A pattern hint (``EWMAC``) names every component its recipe uses."""
    from pipeline_engine.dsl.component_names import COMPONENT_NAME_HINTS

    out: dict[str, tuple[str, ...]] = {
        key.lower(): hint.targets for key, hint in COMPONENT_NAME_HINTS.items()
    }
    for key, targets in ABBREVIATIONS.items():
        out[key.lower()] = tuple(dict.fromkeys((*out.get(key.lower(), ()), *targets)))
    return out


def aliased(text: str, names: Collection[str], *, max_words: int | None = None) -> list[str]:
    """The components ``text`` names by an alias or by its name written as one word, in the order said: the whole
    query with its words joined, read against the aliases only (``rate of change`` is the hint ``RateOfChange``),
    then each word, against the aliases and the names (``ema`` is ``EWMA``; ``supertrend`` is ``SuperTrend``). A name
    said in its words ("rolling mean") is the name split's to find, never found by joining the words back. Only names
    in ``names``. A word alone names a component only in a query of at most ``max_words`` search words (a longer one
    is describing, as :data:`NAME_PIN_ONE_WORD` reads it)."""
    raw = [w.lower() for w in _RAW.findall(text or "")]
    if not raw:
        return []
    joined_names = {n.lower(): n for n in names}
    aliases = alias_map()
    keys = [("".join(raw), False)]
    if max_words is None or len(words(text)) <= max_words:
        keys += [(w, True) for w in raw]
    out: list[str] = []
    for key, as_name in keys:
        named = (joined_names[key],) if as_name and key in joined_names else ()
        for target in (*aliases.get(key, ()), *named):
            if target in names and target not in out:
                out.append(target)
    return out


def one_edit(a: str, b: str) -> bool:
    """``a`` and ``b`` differ by one insertion, deletion, substitution or swap of two neighbours."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diffs = [i for i in range(len(a)) if a[i] != b[i]]
        return len(diffs) == 1 or (
            len(diffs) == 2
            and diffs[1] == diffs[0] + 1
            and a[diffs[0]] == b[diffs[1]]
            and a[diffs[1]] == b[diffs[0]]
        )
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    return any(long_[:i] + long_[i + 1 :] == short for i in range(len(long_)))


#: The shortest word a one-edit correction is tried for (``rsii``); a shorter one has too many neighbours.
CORRECT_MIN = 4


def correct(
    text: str, *, index: Index | None = None, names: Collection[str] | None = None
) -> dict[str, str]:
    """``{asked: used}`` for each word of ``text`` the index holds nowhere and no alias names, where exactly one
    component name (lower case) or, failing that, exactly one indexed word is one edit away (``rsii`` is ``rsi``;
    ``supertrnd`` is ``supertrend``). Empty when every word is known or none has a single neighbour. ``names``: the
    component names a correction may use (default: every component in the index)."""
    idx = load_index() if index is None else index
    pool = {n.lower() for n in (idx.names if names is None else names)}
    aliases = alias_map()
    out: dict[str, str] = {}
    for word in dict.fromkeys(w.lower() for w in _RAW.findall(text or "")):
        if len(word) < CORRECT_MIN or word in STOP or word in aliases or word in pool:
            continue
        if stem(word) in idx.idf:
            continue
        near = sorted(n for n in pool if one_edit(word, n))
        if not near:
            near = sorted(t for t in idx.idf if len(t) >= CORRECT_MIN - 1 and one_edit(word, t))
        if len(near) == 1:
            out[word] = near[0]
    return out


def expand(text: str, vocabulary: dict[str, str] | None = None) -> tuple[list[str], list[str]]:
    """``(the query's words, the words the vocabulary adds)``."""
    vocab = VOCABULARY if vocabulary is None else vocabulary
    extra: list[str] = []
    for word in _LOWER.findall((text or "").lower()):
        if word in vocab:
            extra += words(vocab[word])
    return words(text), extra


@dataclass(frozen=True)
class Hit:
    """One ranked document: a component name or a ``topic#section``, its BM25F score, and why it leads when a pin
    put it there (``concept``: the query names its concept phrase; ``lead``: a composition section ranked first;
    ``name``: the query names every word of the component's name)."""

    id: str
    kind: str
    score: float
    why: str | None = None
    passage: str | None = None


class _Collection:
    """BM25F over one set of documents: postings, idf and the adjacent pairs, with its own field lengths."""

    def __init__(self, documents: list[dict[str, Any]], weights: dict[str, float]) -> None:
        live = {f for f, w in weights.items() if w}
        totals: dict[str, list[int]] = {f: [] for f in FIELDS}
        for doc in documents:
            for f in KIND_FIELDS[doc["kind"]]:
                totals[f].append(sum(doc["f"].get(f, {}).values()))
        avg = {f: (sum(v) / len(v)) if v and sum(v) else 1.0 for f, v in totals.items()}
        df: dict[str, int] = {}
        self.postings: dict[str, list[tuple[int, float]]] = {}
        for i, doc in enumerate(documents):
            per_term: dict[str, float] = {}
            for f, counts in doc["f"].items():
                if f not in live:
                    continue
                length = sum(counts.values())
                norm = 1 - B + B * length / avg[f]
                for term, n in counts.items():
                    per_term[term] = per_term.get(term, 0.0) + weights[f] * n / norm
            for term, tfw in per_term.items():
                df[term] = df.get(term, 0) + 1
                self.postings.setdefault(term, []).append((i, tfw))
        n = len(documents)
        self.idf = {t: math.log(1 + (n - v + 0.5) / (v + 0.5)) for t, v in df.items()}
        self.pairs = [frozenset(doc.get("p", ())) for doc in documents]

    def scores(self, text: str, vocabulary: dict[str, str] | None = None) -> dict[int, float]:
        """BM25F points for every document sharing a word with ``text`` (vocabulary words at half weight)."""
        base, extra = expand(text, vocabulary)
        weights: dict[str, float] = {}
        for w in base:
            weights[w] = weights.get(w, 0.0) + 1.0
        for w in extra:
            weights[w] = weights.get(w, 0.0) + VOCABULARY_WEIGHT
        out: dict[int, float] = {}
        for term, wq in weights.items():
            idf = self.idf.get(term)
            if idf is None:
                continue
            for i, tfw in self.postings[term]:
                out[i] = out.get(i, 0.0) + wq * idf * tfw / (K1 + tfw)
        query_pairs = {f"{a} {b}" for a, b in zip(base, base[1:])}
        if query_pairs:
            for i in list(out):
                shared = len(query_pairs & self.pairs[i])
                if shared:
                    out[i] += PAIR_BONUS * shared
        return out


class Index:
    """A loaded index: the documents, their postings and the concept layer."""

    def __init__(self, data: dict[str, Any], *, weights: dict[str, float] | None = None) -> None:
        from .build import INDEX_FORMAT

        if data.get("format") != INDEX_FORMAT:
            raise ValueError(
                f"search index format {data.get('format')!r} is not {INDEX_FORMAT}; regenerate it "
                "(PYTHONPATH=libs python packages/keel-trade/keel-sdk/scripts/build_data.py)."
            )
        self.weights = dict(WEIGHTS if weights is None else weights)
        self.documents: list[dict[str, Any]] = data["documents"]
        self.ids = [d["id"] for d in self.documents]
        self.position = {doc_id: i for i, doc_id in enumerate(self.ids)}
        self.kinds = [d["kind"] for d in self.documents]
        self.concepts: list[dict[str, Any]] = [*data.get("concepts", []), *data.get("cannot", [])]
        self.builds = {c["section"]: c for c in data.get("concepts", [])}
        self.cannot: list[dict[str, Any]] = list(data.get("cannot", []))
        self.names = {
            d["id"]: name_words(d["id"]) for d in self.documents if d["kind"] == "component"
        }
        self.main = _Collection(self.documents, self.weights)
        self.idf = self.main.idf
        self.passages: list[dict[str, Any]] = list(data.get("passages", []))
        self.passage_scorer = _Collection(self.passages, self.weights)

    def document(self, doc_id: str) -> dict[str, Any] | None:
        i = self.position.get(doc_id)
        return None if i is None else self.documents[i]

    def scores(self, text: str, vocabulary: dict[str, str] | None = None) -> dict[int, float]:
        """BM25F points for every component and section sharing a word with ``text``."""
        return self.main.scores(text, vocabulary)


def _named(phrase: str, query_words: list[str]) -> bool:
    """``phrase`` is named by the query: its words appear in it, in order and side by side."""
    want = _LOWER.findall(phrase)
    return bool(want) and any(
        query_words[i : i + len(want)] == want for i in range(len(query_words))
    )


def concept_sections(index: Index, text: str) -> list[str]:
    """The composition sections whose concept or cannot phrase ``text`` names, in the topic's order."""
    query_words = _LOWER.findall((text or "").lower())
    hits: list[str] = []
    for entry in index.concepts:
        if entry["section"] not in hits and any(_named(p, query_words) for p in entry["phrases"]):
            hits.append(entry["section"])
    return hits


def rank(
    text: str,
    *,
    index: Index | None = None,
    sections_only: bool = False,
    topics: Collection[str] | None = None,
    components: Collection[str] | None = None,
    include_deprecated: bool = False,
    vocabulary: dict[str, str] | None = None,
    depth: int = DEPTH,
) -> list[Hit]:
    """Rank the index for ``text``.

    ``sections_only``: a knowledge search (no components, no pins). ``topics``: the topics whose sections may be
    returned (``None``: all), so a caller is never pointed at a doc it is not served. ``components``: the component
    names that may be returned (``None``: every visible one), so a ``keyword`` or a filter narrows and the index
    orders. A component search leads with the sections whose concept phrase the query names, then a composition
    section that ranked first, then the components the query names, then the rest by score; only documents that share
    a word with the query, or are pinned, are returned.
    """
    idx = load_index() if index is None else index
    allowed_components = None if components is None else set(components)
    allowed_topics = None if topics is None else set(topics)

    def allowed(i: int) -> bool:
        doc = idx.documents[i]
        if doc["kind"] == "section":
            return allowed_topics is None or doc["topic"] in allowed_topics
        if sections_only:
            return False
        if allowed_components is not None:
            return doc["id"] in allowed_components
        return include_deprecated or not doc.get("deprecated")

    scored = idx.scores(text, vocabulary)
    order = sorted((i for i in scored if allowed(i)), key=lambda i: (-scored[i], i))[:depth]
    hits = [Hit(idx.ids[i], idx.kinds[i], scored[i]) for i in order]
    if sections_only:
        return _fused_with_passages(idx, text, hits, allowed_topics, vocabulary, depth)

    # The concept pin: a section whose concept phrase the query names leads (K4's rule, kept).
    pinned = [
        s for s in concept_sections(idx, text) if s in idx.position and allowed(idx.position[s])
    ][:LEAD_SECTIONS]
    by_id = {h.id: h for h in hits}
    ranking = [
        Hit(s, "section", by_id[s].score if s in by_id else 0.0, "concept") for s in pinned
    ] + [h for h in hits if h.id not in pinned]
    # A composition section at the top leads, with the next one if it is a composition section too.
    head: list[Hit] = []
    if ranking and ranking[0].id.startswith(_COMPOSITION):
        head = [
            h if h.why else Hit(h.id, h.kind, h.score, "lead")
            for h in ranking[:LEAD_SECTIONS]
            if h.id.startswith(_COMPOSITION)
        ]
    rest = [h for h in ranking if h.id not in {x.id for x in head}]
    # The name pin: every word of a component's name is in the query; longer names first, then by score.
    query_list = words(text)
    query_words = set(query_list)
    place = {h.id: n for n, h in enumerate(rest)}
    named = sorted(
        (
            name
            for name, nw in idx.names.items()
            if nw
            and nw <= query_words
            and (len(nw) > 1 or NAME_PIN_ONE_WORD is None or len(query_list) <= NAME_PIN_ONE_WORD)
            and allowed(idx.position[name])
        ),
        key=lambda name: (-len(idx.names[name]), place.get(name, len(place))),
    )
    pins = [
        Hit(name, "component", by_id[name].score if name in by_id else 0.0, "name")
        for name in named
    ]
    # The alias pin (agent-surface-quality Q4): a component an abbreviation or a curated hint names ("ema" is EWMA),
    # or whose name the query writes as one word ("supertrend"), follows the components the query names in full.
    visible = [n for n in idx.names if allowed(idx.position[n])]
    pins += [
        Hit(name, "component", by_id[name].score if name in by_id else 0.0, "alias")
        for name in aliased(text, visible, max_words=NAME_PIN_ONE_WORD)
        if name not in named
    ]
    named_set = {p.id for p in pins}
    return head + pins + [h for h in rest if h.id not in named_set]


def _fused_with_passages(
    idx: Index,
    text: str,
    sections: list[Hit],
    topics: set[str] | None,
    vocabulary: dict[str, str] | None,
    depth: int,
) -> list[Hit]:
    """A knowledge search (08-search §9.3, R37): the section ranking fused by rank with the sections' passages
    (each section placed by its best passage), every hit carrying that best passage, the text an answer quotes."""
    if not idx.passages:
        return sections
    pscores = idx.passage_scorer.scores(text, vocabulary)
    best: dict[str, int] = {}
    for i in sorted(pscores, key=lambda i: (-pscores[i], i)):
        p = idx.passages[i]
        if topics is None or p["topic"] in topics:
            best.setdefault(p["section"], i)
    fused: dict[str, float] = {}
    for ranking in ([h.id for h in sections], list(best)[:depth]):
        for n, sid in enumerate(ranking):
            fused[sid] = fused.get(sid, 0.0) + 1.0 / (RRF_K + n + 1)
    order = sorted(fused, key=lambda sid: (-fused[sid], idx.position.get(sid, len(idx.ids))))
    return [
        Hit(
            sid,
            "section",
            fused[sid],
            None,
            idx.passages[best[sid]]["text"] if sid in best else None,
        )
        for sid in order[:depth]
    ]


@lru_cache(maxsize=1)
def load_index() -> Index:
    """THE index this process reads: the bundle's ``search_index.json`` when it ships one, else the same index built
    in memory from the same bundle (:func:`keel.search.build.build_bundled_index`)."""
    from .build import INDEX_FILE, build_bundled_index

    ref = resources.files("keel.data").joinpath(INDEX_FILE)
    if ref.is_file():
        return Index(json.loads(ref.read_text(encoding="utf-8")))
    return Index(build_bundled_index())
