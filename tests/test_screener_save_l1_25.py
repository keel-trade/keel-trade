"""L1-25 (F14, Q-10382): `keel screener save <run_id> --name …` saves the look a screen run showed as the caller's own
screen and keeps that run's values as its first result (keel-api ``POST /v1/result-runs/{run_id}/save``). CLI-only: no
hosted tool or input, so no description budget is spent; keel-api's level 1 gate on the route (``screens``) refuses an
account that is off.

Seeded red (recorded in the commit): the handler posting to the run's envelope instead of its save route reds the route
arm; dropping ``cli_only=True`` reds the hosted arm. Control green: the not-kept answer names the run call.
"""

from __future__ import annotations

import pytest
from click.testing import CliRunner
from keel.cli.main import cli
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._base import ToolContext


_bootstrap()
TOOL = OUTCOMES["keel_screener_save"]
RID = "res_" + "a" * 26
ON = _toolsets.Level1State(on=True, capabilities=frozenset({"screens"}))


class Client:
    def __init__(self, answer: dict):
        self.answer = answer
        self.posts: list[tuple[str, dict | None]] = []

    def post(self, path, json=None, **_):
        self.posts.append((path, json))
        return self.answer


def _kept(values_kept: bool, reason: str | None = None) -> dict:
    return {
        "strategy": {"id": "str_saved1", "name": "OI build-up"},
        "run": {"run_id": RID} if values_kept else None,
        "values_kept": values_kept,
        "reason": reason,
        "runs_started": 0,
    }


def _call(args: dict, client: Client, state=ON):
    with _toolsets.level1_context(state):
        return TOOL.handler(args, ToolContext(api_client=client))


def test_the_save_posts_the_run_and_says_its_values_were_kept() -> None:
    client = Client(_kept(True))
    result = _call({"run_id": RID, "name": "OI build-up"}, client)
    assert client.posts == [(f"/v1/result-runs/{RID}/save", {"name": "OI build-up"})]
    text = result.extra["view"]["markdown"]
    assert text == (
        "Saved OI build-up as your screen str_saved1, with this run's values as its first result. No run started."
    )
    assert result.extra["runs_started"] == 0


@pytest.mark.parametrize(
    ("reason", "said"),
    [
        ("execution_key_differs", "does not compute exactly what the run did"),
        ("run_not_keepable", "the run can no longer be kept"),
    ],
)
def test_control_a_save_that_kept_no_values_says_so_and_names_the_run_call(reason, said) -> None:
    text = _call({"run_id": RID, "name": "OI"}, Client(_kept(False, reason))).extra["view"]["markdown"]
    assert said in text and "No run started." in text
    assert text.splitlines()[-1] == "keel screener run str_saved1 gives it a result of its own."


def test_it_is_a_cli_command_and_never_a_hosted_tool() -> None:
    assert TOOL.cli_path == ("screener", "save") and TOOL.cli_only and not TOOL.hostable
    assert TOOL.annotations["readOnlyHint"] is False
    result = CliRunner().invoke(cli, ["screener", "save", "--help"])
    assert result.exit_code == 0, result.output

