"""keel_backtest_watch says when its readiness read failed (open list L1-30, F44; 3C-27's other half).

3C-27 made `keel_backtest_run` say so when its readiness read failed (`run_readiness_fields`); the watch kept
`ownership_envelope_fields(fetch_ownership_projection(...))`, which answers `{}` on a failed read, so the watch's
answer dropped `next_recommended_action` and `missing_evidence` without a word. It now reads the same fields the run
does. The reason also stopped saying "The run itself is complete": the run's own answer can be a queued run's.

Seed (reversed by reversing the edit): the watch back on `ownership_envelope_fields(fetch_ownership_projection(...))`
→ the failure arm reds; the served control stays green.
"""

from __future__ import annotations

from unittest.mock import patch

from keel.errors import KeelError
from keel.tools.outcomes import OUTCOMES, _bootstrap
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._ownership import PROJECTION_PATH


_bootstrap()

_DONE = {"id": "btr_w", "status": "completed", "strategy_id": "str_w", "metrics": {}}


def _watch(projection) -> dict:
    def get(self, path, *, headers=None, **params):
        if path == PROJECTION_PATH:
            if isinstance(projection, Exception):
                raise projection
            return projection
        if path.endswith("/results"):
            return {}
        return dict(_DONE)

    with patch("keel.client.KeelClient.get", get):
        return (
            OUTCOMES["keel_backtest_watch"]
            .handler(
                {"backtest_id": "btr_w"},
                ToolContext(is_tty=False, app_url="https://app.usekeel.io"),
            )
            .to_envelope()
        )


def test_a_failed_readiness_read_is_said():
    env = _watch(KeelError("Internal error", error_code="internal_error"))
    assert env["projection_available"] is False
    assert env["unavailable_reason"].startswith("The readiness read failed")
    assert "The run itself is not affected." in env["unavailable_reason"]


def test_CONTROL_a_served_projection_adds_no_reason():
    env = _watch(
        {"overall_status": "draft", "next_recommended_action": None, "missing_evidence": []}
    )
    assert "unavailable_reason" not in env
