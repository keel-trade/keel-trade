"""QD-103 (founder, 2026-12-15): shipped answers describe; they never tell the agent to ask, wait, confirm or tell the
person. This scans every string literal an answer can be built from in the plan-limit and research-refusal owners and
in every outcome tool module (docstrings and comments are not answers and are skipped) for agent-directed phrasing.

The kept lines are a NAMED exception list, each with its reason: the paper-stop lines and the four paper tool
descriptions are the founder's call (not rewritten in fix round 3). A new hit anywhere else reds; an exception whose
line is gone reds too, so the list cannot silently outlive what it excuses.

SEED (fix round 3 integrator, reversed by reversing the exact edit): ``keel/limit_copy.py``'s ``_CAP_SUGGESTION`` back
to "Plan limit. Tell the user the numbers ...; ask before stopping ..." -> ``test_no_answer_string_directs_the_agent``
red naming that line; the exception and population arms stay green.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path


KEEL = Path(__file__).resolve().parents[1] / "keel"

#: The phrasing QD-103 retires from answers.
DIRECTED = re.compile(
    r"\bask the user\b|\btell the user\b|\bconfirm with\b|\bbefore spending\b|\bwhen they agree\b",
    re.IGNORECASE,
)

#: The modules scanned: the plan-limit copy (both halves of every wall's suggestion), the error envelope owner, and
#: every outcome tool (answers, descriptions, research refusals, auth).
SCANNED: tuple[Path, ...] = (
    KEEL / "limit_copy.py",
    KEEL / "errors.py",
    *sorted((KEEL / "tools" / "outcomes").glob("*.py")),
)

#: (module relative to keel/, a substring of the kept string) -> why it is kept.
KEPT: dict[tuple[str, str], str] = {
    # Empty since QD-112 (2026-12-16): the paper-stop lines and the paper descriptions state what a stop costs as a
    # fact (QD-110 (2)), so nothing in these modules is kept any more.
}


def _docstring_ids(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = node.body
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                ids.add(id(body[0].value))
    return ids


def answer_strings(path: Path) -> list[tuple[int, str]]:
    """Every string literal in ``path`` that is not a docstring, an f-string read as its literal parts joined (so a
    phrase split by a placeholder still reads whole), with its line."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = _docstring_ids(tree)
    out: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            text = "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in node.values)
            out.append((node.lineno, text))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            out.append((node.lineno, node.value))
    return out


def _hits() -> list[tuple[str, int, str]]:
    hits = []
    for path in SCANNED:
        rel = path.relative_to(KEEL).as_posix()
        for line, text in answer_strings(path):
            if DIRECTED.search(text):
                hits.append((rel, line, text))
    return hits


def _kept(rel: str, text: str) -> bool:
    return any(rel == mod and part in text for mod, part in KEPT)


def test_the_scan_reads_a_real_population() -> None:
    # non-vacuity: every module exists and the scan reads thousands of strings, the wall suggestions among them
    assert all(path.is_file() for path in SCANNED) and len(SCANNED) > 50
    strings = [text for path in SCANNED for _, text in answer_strings(path)]
    assert len(strings) > 5_000
    assert any(text.startswith("Plan limit. The message carries") for text in strings)


def test_no_answer_string_directs_the_agent() -> None:
    stray = [f"{rel}:{line}: {text[:120]!r}" for rel, line, text in _hits() if not _kept(rel, text)]
    assert not stray, "agent-directed phrasing in an answer (QD-103):\n" + "\n".join(stray)


def test_every_kept_line_still_exists_and_still_directs() -> None:
    hits = _hits()
    for (mod, part), why in KEPT.items():
        assert any(rel == mod and part in text for rel, _, text in hits), (mod, part, why)


def test_control_the_pattern_reads_each_phrase() -> None:
    for said in (
        "Tell the user the numbers.",
        "ask the user first",
        "Confirm with the person.",
        "Ask before spending them",
        "when they agree, run it",
    ):
        assert DIRECTED.search(said), said
    for fact in (
        "The message carries the person's numbers.",
        "The same plan sent by its id alone, with no max_runs, runs them:",
        "the user's own plan",
    ):
        assert not DIRECTED.search(fact), fact
