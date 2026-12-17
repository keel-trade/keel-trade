"""Round 3b items 23 and 26 on the CLI (RW-53, RW-55, L2-5, L2-6; lane R3b-H).

* Item 23: with level 1 on, a next call the CLI prints is the ``keel`` command with the CLI's own flag names, never a
  connector tool and its input names: on a refusal (``next_call``, human and JSON), on an answer (``next_call``, a
  ``next`` that is a call, a ``next`` sentence, the text), and in help. One formatter
  (``_research_commands.cli_call``). Off: today's output, byte for byte.
* Item 26: ``keel get <ref>`` takes its references as positionals as well as ``--refs``.

Every arm drives the real Click command the adapter builds, over a fake handler; nothing reaches a network.

Seeded red (2026-12-14, each reverted by reversing the edit): `_emit_cli_error` always calling `emit_error` reds the
two refusal arms (the off arm, the control, stays green); `_render` skipping `cli_next` reds the answer arm alone;
`_names_as_commands` answering False reds the answer and help arms; `_also_positional` answering None reds the
positional arm alone (the flag arm stays green).
"""

from __future__ import annotations

import dataclasses
import json

import click
import pytest
from click.testing import CliRunner
from keel.errors import KeelError
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._base import OutcomeResult
from keel.tools.outcomes._cli_adapter import _build_click_command


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES)
OFF = _toolsets.LEVEL1_OFF
PAPER_CALL = {
    "tool": "keel_paper_deploy",
    "args": {"strategy_id": "str_x", "simulated_capital": 1000},
}
PAPER_COMMAND = "keel paper deploy str_x --capital 1000"


@pytest.fixture
def cli(monkeypatch, paper_sdk_released):
    import keel.surface as surface

    monkeypatch.setattr(surface, "_SURFACE", "cli")
    monkeypatch.delenv("KEEL_TOOLSETS", raising=False)


def _command(name: str, handler) -> click.Command:
    return _build_click_command(dataclasses.replace(OUTCOMES[name], handler=handler))


def _refusing(args, ctx):
    err = KeelError("Paper slots are full on this plan.", error_code="plan_limit")
    err.next_call = dict(PAPER_CALL)
    raise err


def _invoke(cmd, argv):
    return CliRunner().invoke(cmd, argv)


def test_a_refusal_names_the_command_on_the_cli(cli):
    with _toolsets.level1_context(ON):
        cmd = _command("keel_paper_deploy", _refusing)
        human = _invoke(cmd, ["str_x"])
        as_json = _invoke(cmd, ["str_x", "--format", "json"])
    assert f"next: {PAPER_COMMAND}" in human.output
    assert "keel_paper_deploy" not in human.output and "simulated_capital" not in human.output
    envelope = json.loads(as_json.output[as_json.output.index("{") :])
    assert envelope["next_call"]["command"] == PAPER_COMMAND
    assert envelope["next_call"]["tool"] == "keel_paper_deploy"  # the machine id stays


def test_off_a_refusal_is_todays(cli):
    with _toolsets.level1_context(OFF):
        cmd = _command("keel_paper_deploy", _refusing)
        human = _invoke(cmd, ["str_x"])
        as_json = _invoke(cmd, ["str_x", "--format", "json"])
    assert human.output.strip() == "Error: Paper slots are full on this plan."
    envelope = json.loads(as_json.output[as_json.output.index("{") :])
    assert "next_call" not in envelope and "command" not in json.dumps(envelope)


def _answering(args, ctx):
    return OutcomeResult(
        extra={
            "next_call": dict(PAPER_CALL),
            "next": 'keel_backtest_run(strategy_id="str_x") runs it.',
            "view": {
                "kind": "strategy",
                "markdown": "Forked. keel_paper_deploy starts it on paper.",
            },
        }
    )


def test_an_answer_names_commands_on_the_cli(cli):
    with _toolsets.level1_context(ON):
        cmd = _command("keel_paper_deploy", _answering)
        human = _invoke(cmd, ["str_x"])
        as_json = _invoke(cmd, ["str_x", "--format", "json"])
    assert f"next_call: {PAPER_COMMAND}" in human.output
    assert "next: keel backtest run str_x runs it." in human.output
    assert "Forked. keel paper deploy starts it on paper." in human.output
    assert "keel_" not in human.output
    envelope = json.loads(as_json.output)
    assert envelope["next_call"]["command"] == PAPER_COMMAND
    assert envelope["next"] == "keel backtest run str_x runs it."


def test_off_an_answer_is_todays(cli):
    with _toolsets.level1_context(OFF):
        cmd = _command("keel_paper_deploy", _answering)
        as_json = _invoke(cmd, ["str_x", "--format", "json"])
    envelope = json.loads(as_json.output)
    assert envelope["next_call"] == PAPER_CALL
    assert envelope["next"] == 'keel_backtest_run(strategy_id="str_x") runs it.'
    assert envelope["view"]["markdown"] == "Forked. keel_paper_deploy starts it on paper."


def test_help_names_commands_with_level_1_on(cli):
    with _toolsets.level1_context(ON):
        on = _invoke(_command("keel_library_fork", _answering), ["--help"]).output
    with _toolsets.level1_context(OFF):
        off = _invoke(_command("keel_library_fork", _answering), ["--help"]).output
    assert "keel_" in off  # today's help names the connector tools (the arm is not vacuous)
    assert "keel_" not in on and "keel strategy fork" in on


def test_get_takes_its_references_as_positionals_as_well_as_the_flag(cli):
    seen: list[dict] = []

    def handler(args, ctx):
        seen.append(dict(args))
        return OutcomeResult(extra={"cards": []})

    with _toolsets.level1_context(ON):
        cmd = _command("keel_get", handler)
        positional = _invoke(cmd, ["str_a", "str_b@2"])
        flag = _invoke(cmd, ["--refs", "str_a"])
        both = _invoke(cmd, ["btr_1", "--refs", "str_a"])
        neither = _invoke(cmd, [])
    assert positional.exit_code == flag.exit_code == both.exit_code == 0, positional.output
    assert [s["refs"] for s in seen] == [["str_a", "str_b@2"], ["str_a"], ["btr_1", "str_a"]]
    assert (
        neither.exit_code == 2 and "keel get <ref>" in neither.output and "--refs" in neither.output
    )
