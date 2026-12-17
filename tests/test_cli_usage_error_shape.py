"""F24 (L4-05): Click's own usage errors answer in the one refusal shape when the call asked for structured output.

An agent parsing `--format json` got Click's plain `Usage: … Error: No such option '--bogus'.` (exit 2) for an unknown
flag, a missing argument or a bad value, while every other refusal is the JSON envelope (`code`, `message`, …, and
with level 1 on `cause`, `refused`, `allowed`, `next_call`).
"""

from __future__ import annotations

import json

import pytest
from click.testing import CliRunner
from keel.cli.main import cli
from keel.tools.outcomes import _toolsets

ON = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES)


def _run(argv: list[str], state=_toolsets.LEVEL1_OFF):
    with _toolsets.level1_context(state):
        return CliRunner().invoke(cli, argv)


@pytest.mark.parametrize(
    "argv, said",
    [
        (["--format", "json", "strategy", "get", "--bogus"], "No such option '--bogus'"),
        (["strategy", "get", "--bogus", "--format", "json"], "No such option '--bogus'"),
        (["--format", "json", "nosuchcommand"], "No such command 'nosuchcommand'"),
    ],
    ids=["root-format", "command-format", "unknown-command"],
)
def test_a_usage_error_is_the_refusal_envelope(argv, said):
    out = _run(argv)
    assert out.exit_code == 2, out.output
    envelope = json.loads(out.stderr)
    assert envelope["code"] == "usage_error" and said in envelope["message"]
    assert envelope["exit_code"] == 2 and envelope["retryable"] is False
    assert "--help` prints its arguments and options" in envelope["what_was_expected"]


def test_level1_on_it_carries_the_cause():
    envelope = json.loads(_run(["--format", "json", "strategy", "get", "--bogus"], ON).stderr)
    assert envelope["cause"] == "invalid_input"
    assert {"refused", "allowed", "next_call"} <= set(envelope)


def test_a_person_at_a_terminal_still_reads_clicks_usage_text():
    # Control: human format keeps Click's text, so the arms above green on the format, not on a changed exit path.
    out = _run(["--format", "human", "strategy", "get", "--bogus"])
    assert out.exit_code == 2
    assert "Usage:" in out.stderr and "No such option '--bogus'" in out.stderr
    assert not out.stderr.lstrip().startswith("{")
