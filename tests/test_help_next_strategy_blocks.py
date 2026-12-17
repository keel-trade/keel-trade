"""The section ``next`` rule's dry run, reviewed beyond composition_patterns (open list L4-26; FR3-P3 §10).

Q-9754 made a section whose code is a whole strategy (a fenced block whose info string is exactly ``python``) name
``keel_strategy_compose`` with ``dry_run: true`` as its next read instead of the components its code calls. The rule
reads every topic, not only ``composition_patterns``: entry and exit, data loading, screens, slots, composition.

Review (2026-12-16, lane LN4-B): the bundle serves 57 such blocks in 13 topics, and every one parses and validates
clean against the bundled registry, so every dry run the rule names compiles as written. libs'
``reference/fenced_blocks_test.py`` holds the source docs under ``libs/pipeline_engine/reference``; this file holds
what the SDK serves, whichever source a topic comes from (``libs/research/reference`` too), so a ``python`` fragment
in any served topic reds here before an agent is sent to dry-run it.

SEED (2026-12-16, reversed by reversing the edit): a served section's fragment fenced as ``python`` (the control arm
does it in memory) is named; the bundle as it ships names none.
"""

from __future__ import annotations

import re

import pytest
from keel.data.registry import load_registry
from keel.search import build
from keel.tools.outcomes import help as help_tool


_PYTHON_BLOCK = re.compile(r"^```python[ \t]*\n(.*?)^```", re.M | re.S)


@pytest.fixture(scope="module", autouse=True)
def _registry():
    load_registry()


def _not_compiling(docs: dict[str, str]) -> tuple[list[str], int, set[str]]:
    """Every section the ``next`` rule reads as a whole strategy whose ``python`` block does not compile clean, with
    how many blocks were read and in which topics."""
    from pipeline_engine.dsl import parse_strategy, validate_strategy

    bad, read, topics = [], 0, set()
    for topic, body in docs.items():
        for slug, _title, text in build.doc_sections(body):
            if not help_tool._STRATEGY_BLOCK.search(text):
                continue
            for code in _PYTHON_BLOCK.findall(text):
                read += 1
                topics.add(topic)
                try:
                    errors = validate_strategy(parse_strategy(code)).errors
                except Exception as exc:  # a parse failure is the finding, by its type
                    errors = [type(exc).__name__]
                if errors:
                    bad.append(f"{topic}#{slug}: {str(errors[0])[:120]}")
    return bad, read, topics


def test_every_dry_run_the_next_rule_names_compiles() -> None:
    bad, read, topics = _not_compiling(build.bundled_docs())
    assert bad == []
    # Not vacuous: the rule reads strategies well beyond composition_patterns.
    assert read >= 50 and len(topics) >= 10 and len(topics - {"composition_patterns"}) >= 9, (read, topics)


def test_control_a_fragment_fenced_as_python_is_named() -> None:
    docs = build.bundled_docs()
    heading = "## Buffered execution (turnover)\n"
    assert heading in docs["risk_management"]
    docs["risk_management"] = docs["risk_management"].replace(
        heading, heading + "\n```python\nRollingMean(window=20)\n```\n", 1
    )
    bad, _read, _topics = _not_compiling(docs)
    assert [b.split(":", 1)[0] for b in bad] == ["risk_management#buffered-execution-turnover"]
