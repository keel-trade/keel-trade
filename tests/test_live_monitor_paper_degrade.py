"""Q-9508: a failed paper read never fails the portfolio view.

``keel_live_monitor()`` reads the real summary, then the practice summary for
its paper section (S06 §3.5.5). On staging the paper read was refused under the
account-performance contract (Q-9507) and the whole tool failed, although the
real read had succeeded (MCP.md journey 4). Now the section keeps its label and
says one plain line instead of its rows; the live totals stand.

Proof it can fail (seeded 2026-12-10, reversed): removing the ``try``/``except``
around the practice read in ``_paper_portfolio`` reds exactly the two failing-
read arms (the tool raises); the success control stays green.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from keel.errors import KeelError
from keel.tools.outcomes import _bootstrap, get
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._paper_strings import (
    PORTFOLIO_PAPER_SECTION_LABEL,
    PORTFOLIO_PAPER_UNAVAILABLE_LINE,
)


_bootstrap()

REAL = {"capital_class": "real", "deployments": [{"deployment_id": "dep_real"}], "total": "100"}
PAPER = {"capital_class": "practice", "deployments": [{"deployment_id": "dep_paper"}]}


def _client(paper_answer):
    client = MagicMock()

    def get_(path, headers=None, **params):
        if params.get("capital_class") == "practice":
            if isinstance(paper_answer, Exception):
                raise paper_answer
            return paper_answer
        return REAL

    client.get.side_effect = get_
    return client


def _portfolio(client):
    return (
        get("keel_live_monitor")
        .handler({}, ToolContext(api_client=client, app_url="https://app.usekeel.io"))
        .to_envelope()
    )


@pytest.mark.parametrize(
    "failure",
    [
        KeelError(
            "Keel could not load these results just now.",
            error_code="performance_sources_unavailable",
        ),
        KeelError("Something went wrong on Keel's side.", error_code="server_error"),
    ],
    ids=["coded", "generic"],
)
def test_a_failed_paper_read_keeps_the_real_portfolio(failure):
    env = _portfolio(_client(failure))
    assert env["view"] == "portfolio"
    assert env["data"] == REAL
    assert env["paper_label"] == PORTFOLIO_PAPER_SECTION_LABEL.for_profile()
    assert env["paper_unavailable"] == "Paper data is unavailable right now."
    assert "paper" not in env


def test_CONTROL_a_paper_read_that_succeeds_rides_as_before():
    env = _portfolio(_client(PAPER))
    assert env["paper"]["deployments"][0]["deployment_id"] == "dep_paper"
    assert "paper_unavailable" not in env


def test_the_line_has_both_forms_and_names_nothing_internal():
    for form in (PORTFOLIO_PAPER_UNAVAILABLE_LINE.full, PORTFOLIO_PAPER_UNAVAILABLE_LINE.listed):
        assert form == "Paper data is unavailable right now."
        assert "contract" not in form.lower() and "try again" not in form.lower()
