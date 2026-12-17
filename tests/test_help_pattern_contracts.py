"""A pattern topic carries the contracts of what its code uses (L2-74; 06-dsl-authoring K5, QD-92).

24% to 41% of first-draft components had no contract read, most of them taken from a pattern's code (06 §2.4). With
level 1 on, ``keel_help(topic=<a pattern>)`` also carries ``components``: one line per registered component the
pattern's code names (a call in a fenced block; F139, a call or a bare name in the prose's inline code), generated from the bundled registry at serve time (in → out, what each branch of a
composer must carry, the slots it reads, its required settings), so it cannot drift from the contracts. A section
read of a pattern carries only that section's. Off, the topic is today's.

Arms: every pattern's block names exactly the components its code calls (read here name by name against the
registry, not by the serving code's scan), in the order the code first calls each; each line is the registry's
contract; a section read carries that section's; level 1 off carries no block (the control). Not vacuous: most
pattern docs carry a block and the corpus names dozens of components.

SEEDS (each reversed by reversing the edit, sha unchanged, 2026-12-15):
  * ``_pattern_contracts_served`` returning False (the change absent) -> every arm that reads the block red (5);
    the two arms that need none stay green.
  * ``pattern_components`` appending one extra registered name (``ROC``) -> ``test_each_pattern_names_exactly_its_code``
    and the section arm red; the off control stays green.
  * ``_pattern_contracts_served`` returning True -> the off control red (both reads).
  * ``component_line`` without its branches part -> ``test_each_line_is_the_registry_contract`` red.
"""

from __future__ import annotations

import re

import pytest
from keel.data.registry import _load_json
from keel.tools.outcomes import ToolContext, _bootstrap
from keel.tools.outcomes import help as help_tool
from keel.tools.outcomes._toolsets import (
    LEVEL1_CAPABILITIES,
    Level1State,
    level1_context,
    research_served_context,
)


_bootstrap()

ON = Level1State(on=True, capabilities=frozenset(LEVEL1_CAPABILITIES))
OFF = Level1State(on=False)
REGISTRY = {c["name"]: c for c in _load_json("registry.json")["components"]}


def _call(topic: str, state: Level1State) -> dict:
    with level1_context(state), research_served_context(True):
        return help_tool._handler({"topic": topic}, ToolContext()).to_envelope()


def _patterns() -> list[str]:
    with research_served_context(True):
        index = help_tool._bundled_index()
    return sorted(stem for stem, subdir in index.values() if subdir == "patterns")


_FENCED = re.compile(r"^\s*(?:```|~~~)[^\n]*\n(.*?)^\s*(?:```|~~~)", re.S | re.M)


def _called(body: str) -> list[str]:
    """Each registered name the doc's code names, by its first place in the doc, read with patterns of this test's own:
    a call in a fenced block, and (F139) in an inline code span outside the blocks a call or the span's one bare name.
    Every name is looked for on its own."""
    found: dict[str, int] = {}

    def see(name: str, at: int) -> None:
        if name in REGISTRY and at < found.get(name, len(body) + 1):
            found[name] = at

    blocks = [m.span() for m in _FENCED.finditer(body)]
    for m in _FENCED.finditer(body):
        for name in REGISTRY:
            if hit := re.search(rf"(?<![A-Za-z0-9_]){re.escape(name)}\s*\(", m.group(1)):
                see(name, m.start(1) + hit.start())
    for m in re.finditer(r"`([^`\n]+)`", body):
        if any(a <= m.start() < b for a, b in blocks):
            continue
        span = m.group(1).strip()
        if "(" not in span:
            see(span, m.start())
            continue
        for name in REGISTRY:
            if hit := re.search(rf"(?<![A-Za-z0-9_]){re.escape(name)}\s*\(", span):
                see(name, m.start() + hit.start())
    return sorted(found, key=found.get)


def test_each_pattern_names_exactly_its_code() -> None:
    docs = _patterns()
    assert len(docs) >= 10, docs
    with_block = 0
    total = 0
    for topic in docs:
        env = _call(topic, ON)
        # level 1 answers a long topic with its outline (08-search §9.6, R37): its code is the whole topic's
        called = _called(env.get("body") or _call(topic, OFF)["body"])
        assert [
            line.split(":", 1)[0].removesuffix(" (deprecated)") for line in env["components"]
        ] == called, topic
        with_block += bool(called)
        total += len(called)
    assert with_block >= 9 and total >= 100, (with_block, total)


def test_each_line_is_the_registry_contract() -> None:
    env = _call("regime_conditioning", ON)
    lines = {line.split(":", 1)[0]: line for line in env["components"]}
    gate = REGISTRY["RegimeWeightedBlender"]
    line = lines["RegimeWeightedBlender"]
    assert line.startswith(f"RegimeWeightedBlender: {gate['input_type']} → {gate['output_type']}")
    for key, types in gate["composer_inputs"].items():
        assert f"{key}: {help_tool._either(types)}" in line
    required = [
        p["name"] for p in REGISTRY["CrossSectionalZScore"]["parameters"] if p.get("required")
    ]
    plain = lines["CrossSectionalZScore"]
    assert "branches" not in plain and "each branch" not in plain  # not a composer: no branch part
    assert ("needs" in plain) == bool(required)


def test_a_composer_whose_branches_share_one_type() -> None:
    """``composer_inputs`` as one type or a list reads "each branch ..."."""
    one = help_tool.component_line(
        {
            "name": "X",
            "input_type": "dict",
            "output_type": "ForecastSeries",
            "composer_inputs": "ForecastSeries",
        }
    )
    either = help_tool.component_line(
        {
            "name": "Y",
            "input_type": "dict",
            "output_type": "BinarySignal",
            "composer_inputs": ["BinarySignal", "SignalSeries"],
            "parameters": [{"name": "k", "required": True}],
        }
    )
    assert one == "X: dict → ForecastSeries · each branch ForecastSeries"
    assert either == "Y: dict → BinarySignal · each branch BinarySignal or SignalSeries · needs k"


def test_a_pattern_section_carries_that_sections_components() -> None:
    whole = _call("regime_conditioning", ON)
    # level 1 answers a long topic with its outline (08-search §9.6, R37): its rows carry the sections' addresses
    listed = whole.get("sections") or [row["address"] for row in whole.get("outline") or []]
    assert listed
    for section in listed:
        env = _call(section, ON)
        assert [ln.split(":", 1)[0] for ln in env["components"]] == _called(env["body"]), section
    assert any(len(_call(s, ON)["components"]) < len(whole["components"]) for s in listed)


@pytest.mark.parametrize("topic", ["regime_conditioning", "rank_select_patterns#minimal-example"])
def test_level1_off_is_todays_topic(topic: str) -> None:
    """The control: with level 1 off no pattern answer carries the block (the same reads carry it on)."""
    assert "components" not in _call(topic, OFF)
    assert _call(topic, ON)["components"]


def test_a_doc_that_is_not_a_pattern_carries_no_block() -> None:
    assert "components" not in _call("dsl_syntax", ON)


def test_inline_code_in_the_prose_names_its_components() -> None:
    """F139 (open list L4-24): a component the prose names in inline code (a call or the bare name) is in the block, in
    document order with the fenced code's; a span that is not a registered name, or not one name, adds nothing.

    SEED (2026-12-16, reversed by reversing the edit): ``pattern_components`` reading ``_fenced_code(body)`` again
    reds this arm, ``test_each_pattern_names_exactly_its_code`` and the section arm (9 pattern docs name 94 components
    only inline)."""
    body = (
        "Weights come from `EqualWeightAllocator`; a spread is `Difference(a, b)`; `not code`, `Foo`, "
        "`EqualWeightAllocator.k`.\n\n```python\nx = EWMA(span=10)\n```\n"
    )
    assert help_tool.pattern_components(body) == ["EqualWeightAllocator", "Difference", "EWMA"]
