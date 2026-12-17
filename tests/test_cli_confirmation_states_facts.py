"""The agent-mode ``--yes`` refusal states what the command does and the call that runs it (Q-10942, QD-103).

Agent mode refuses a confirmed CLI command without ``--yes`` (``cli_confirmation_required``, unchanged). Its
``what_was_expected`` read "Explicit user confirmation ... After confirmation, rerun the same command with `--yes`":
a directive to go and ask, which QD-103 removed from every agent-facing text (knowledge, skills, instructions,
answers describe; the one yes that stays is real capital). The refusal now says what the command does, in the
person's TTY prompt's own words (``CONFIRM_WORDS``), and that the same command with ``--yes`` runs it; the live tools
keep the real-capital yes as a fact, the person's call.

SEED (recorded in the commit): the old "Explicit user confirmation" suggestion put back reds the share, delete and
cancel arms; the refusal-code control stays green.
"""

from __future__ import annotations

import json
import re

import pytest
from click.testing import CliRunner
from keel.cli.main import cli
from keel.tools.outcomes._cli_adapter import CONFIRM_WORDS


runner = CliRunner()

#: The asking forms QD-103 removed (non-vacuity: the old suggestion matches, see the last arm).
ASKING = re.compile(
    r"\bconfirmation\b|\bask\b|\bconfirm with\b|\bthe user\b|\bAfter confirmation\b", re.IGNORECASE
)
OLD = (
    "Explicit user confirmation for this destructive CLI action. "
    "After confirmation, rerun the same command with `--yes`."
)


def _refusal(argv: list[str], monkeypatch) -> dict:
    def fail(*_a, **_k):
        raise AssertionError("handler should not run without --yes")

    for verb in ("post", "delete", "get", "patch", "put"):
        monkeypatch.setattr(f"keel.client.KeelClient.{verb}", fail)
    result = runner.invoke(cli, [*argv, "--format", "json"], env={"KEEL_AGENT_MODE": "true"})
    assert result.exit_code == 2, result.output
    data = json.loads(result.stderr)
    assert data["code"] == "cli_confirmation_required"
    return data


def test_the_share_refusal_says_what_publishing_does(monkeypatch) -> None:
    said = _refusal(["share", "create", "str_abc"], monkeypatch)["what_was_expected"]
    assert not ASKING.search(said), said
    assert "usekeel.io/share" in said and "shared publicly" in said
    assert said.endswith("The same command with `--yes` runs it.")


def test_the_delete_refusal_says_what_the_command_does(monkeypatch) -> None:
    said = _refusal(["strategy", "delete", "str_abc"], monkeypatch)["what_was_expected"]
    assert not ASKING.search(said), said
    assert said == (
        "This runs `keel strategy delete`, a change that may not be undone. "
        "The same command with `--yes` runs it."
    )


def test_a_cancel_refusal_reads_the_prompts_own_words(monkeypatch) -> None:
    said = _refusal(["research", "cancel", "stu_abc"], monkeypatch)["what_was_expected"]
    assert not ASKING.search(said), said
    assert CONFIRM_WORDS["keel_research_cancel"] in said


def test_the_live_refusal_keeps_the_real_capital_yes_as_a_fact(monkeypatch) -> None:
    argv = [
        "live",
        "deploy",
        "str_abc",
        "--account-id",
        "acct_1",
        "--direct",
        "--no-preview",
        "--confirmation-token",
        "tok_abc",
    ]
    said = _refusal(argv, monkeypatch)["what_was_expected"]
    assert not ASKING.search(said), said
    assert "real capital" in said and "the person's call" in said


@pytest.mark.parametrize("text", [OLD])
def test_control_the_pattern_reads_the_old_words(text: str) -> None:
    assert ASKING.search(text)
