"""Q-10666 (lane J1b-1): in Claude, the plans line is the LAST thing a limit answer says, in both channels.

Level 4's final build: in five runs the agent left out a plans link that sat in an answer it read (L4-08 both,
L4-07 Sonnet, L4-11q Sonnet, L4-04 Sonnet). The text states facts and never directs the agent (QD-103), so nothing
here tells it to pass the link on; the line is placed where it cannot be read past: the envelope's last key is its
talking points, whose last point is the line, and a text block that does not already end with the line gains it as
the last block. Off Claude nothing changes (``test_plans_link_claude.py``'s neutral golden).

Seeded red (2026-12-17, each reverted by reversing the edit; the off-Claude control stayed green): see the lane
handoff ``projects/fable/quant-direction-and-plans/orchestration/buildplan/handoffs/J1b-1.md``.
"""

from __future__ import annotations

import json

import pytest

from tests._plans_link_scenarios import render, wire
from tests.test_plans_link_claude import CLAUDE_BLOCK, URL


LINED = sorted(name for name, line in CLAUDE_BLOCK.items() if line is not None)


def _last_text(got: dict) -> str:
    if "string" in got:
        return got["string"]
    texts = [t for t in got["content"] if isinstance(t, str)]
    return texts[-1]


@pytest.mark.parametrize("name", LINED)
def test_in_claude_the_plans_line_is_the_last_thing_a_limit_answer_says(name):
    assert len(LINED) >= 3  # not vacuous: walls with and without a reset, and the near notice
    line = CLAUDE_BLOCK[name]
    envelope_json, result = render(name, "Claude")
    got = wire(result)
    last = _last_text(got)
    assert last.rstrip().rstrip('"]} \n').endswith(line), (name, last[-200:])
    if (
        "string" in got
    ):  # a legacy tool: the envelope's JSON is the text and the structured result alike
        structured = json.loads(got["string"])
        assert list(structured)[-1] == "talking_points", (name, list(structured)[-3:])
    else:  # a view tool: the published refusal keeps its own key order; the line is still its last point
        structured = got["structured_content"]
    assert structured["talking_points"][-1] == line


@pytest.mark.parametrize("name", LINED)
def test_off_claude_no_answer_carries_the_line(name):
    for client in (None, "ChatGPT", "Claude Code"):
        _, result = render(name, client)
        assert URL not in json.dumps(wire(result)), (name, client)


def test_a_text_that_carries_the_line_earlier_gains_it_as_its_last_block():
    """A text that names the link before its end (a rendered answer whose talking points sit above other lines) still
    ends with the line; a text that already ends with it gains no second copy (the control)."""
    from fastmcp.tools import ToolResult
    from keel import plans_link
    from mcp.types import TextContent

    line = CLAUDE_BLOCK["wall_paper_cap"]
    envelope_json, _ = render("wall_paper_cap", None)
    earlier = ToolResult(
        content=[TextContent(type="text", text=f"Paper strategies: 1 of 1.\n{line}\nMore words.")]
    )
    ending = ToolResult(
        content=[TextContent(type="text", text=f"Paper strategies: 1 of 1.\n{line}")]
    )
    with plans_link.client_context("Claude"):
        out = plans_link.with_instruction(earlier, envelope_json)
        assert [b.text for b in out.content][-1] == line
        assert plans_link.with_instruction(ending, envelope_json) is ending
    with plans_link.client_context("ChatGPT"):
        assert plans_link.with_instruction(earlier, envelope_json) is earlier
