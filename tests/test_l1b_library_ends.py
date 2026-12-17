"""Lane L1B, R12-API's SDK half of L2-30 (F49, 3C-31; Q-10088): a library signal row says which way its fifths run.

keel-api now serves each library signal row's ``ends`` in the Fifths' words ("Top fifth: the lowest 7-day funding.
Bottom fifth: the highest 7-day funding."); the library list printed label, universe and call only, so a reversed
signal read the right way up only after a study ran. The row now says its ends.

Seed: the ``ends`` clause taken off the row (``if isinstance(ends, str) and ends.strip():`` -> ``if False:``) -> the
signal arm red; the row without ends (a strategy, a signal declaring none) stays as before.
"""

from __future__ import annotations

import json

from keel.tools.outcomes import OUTCOMES, _bootstrap
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._toolsets import research_served_context

_bootstrap()

ENDS = "Top fifth: the lowest 7-day funding. Bottom fifth: the highest 7-day funding."
SIGNAL = {
    "label": "Funding, 7 days",
    "universe": "Top 30 by volume",
    "ref": "keel/funding_7d@1",
    "kind": "signal",
    "ends": ENDS,
}
PLAIN = {"label": "Momentum, 28 days", "universe": "Top 30 by volume", "ref": "keel/momentum_28d@1", "kind": "signal"}


class _Client:
    def get(self, path, *, headers=None, **params):
        if path == "/v1/research/library":
            return json.loads(json.dumps({"data": [SIGNAL, PLAIN]}))
        return {"data": []}


def _lines() -> list[str]:
    with research_served_context(True):
        got = OUTCOMES["keel_research_get"].handler({"library": "signals"}, ToolContext(api_client=_Client()))
    return got.extra["view"]["markdown"].splitlines()


def test_a_signal_row_says_its_ends():
    row = next(ln for ln in _lines() if ln.startswith("- Funding, 7 days"))
    assert row.endswith(f" · {ENDS}"), row


def test_control_a_row_with_no_ends_reads_as_before():
    row = next(ln for ln in _lines() if ln.startswith("- Momentum, 28 days"))
    assert "fifth" not in row and row.count(" · ") == 2, row
