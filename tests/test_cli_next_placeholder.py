"""Q-9722: with level 1 on the CLI walks every answer and writes each connector call it finds as a ``keel`` command
(3D-28). A skill page writes ``keel_strategy_compose(dry_run=True, source=...)``; ``...`` read as a value reached
``json.dumps`` and ``keel help skill:strategy-creation`` crashed. A placeholder is not a value: the call stays as
written. Level 1 off: the walk does not run, nothing changes."""

from __future__ import annotations

import pytest

from keel.tools.outcomes import OUTCOMES, ToolContext, _bootstrap
from keel.tools.outcomes._cli_adapter import cli_next
from keel.tools.outcomes._research_commands import cli_text


_bootstrap()


def test_the_strategy_creation_skill_reads_on_the_cli():
    """SEED (reversed by reversing the edit): ``_call_literal`` returns the ``Ellipsis`` -> this raises TypeError."""
    result = OUTCOMES["keel_help"].handler({"topic": "skill:strategy-creation"}, ToolContext())
    envelope = result.to_envelope()
    assert "source=...)" in envelope["body"]  # the subject is present (not vacuous)
    walked = cli_next(envelope)
    assert "keel_strategy_compose(dry_run=True, source=...)" in walked["body"]


def test_a_placeholder_call_stays_as_written():
    text = "Then keel_strategy_compose(dry_run=True, source=...) checks it."
    assert cli_text(text) == text


def test_control_a_call_with_values_still_becomes_a_command():
    out = cli_text('Read keel_research_get(study_id="stu_x", view=0) next.')
    assert "keel_research_get(" not in out and "keel research" in out, out


@pytest.mark.parametrize("arg", ["source=[...]", "source={'a': ...}"])
def test_a_nested_placeholder_stays_as_written(arg):
    text = f"keel_strategy_compose(dry_run=True, {arg})"
    assert cli_text(text) == text
