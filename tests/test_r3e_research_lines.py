"""Q-9643 and Q-9644 (X11; lane D6 §3, round 3 lane R3-E).

- Q-9643: the library's "Add one to a study" line said nothing of which studies take the add, and an add to a signal
  study is refused (it becomes a Compare of signals, which reads scores only). The market-state line now names the
  studies that take one and says a signal study takes none; the benchmark line keeps its first clause.
- Q-9644: a share id can begin with "-", which the CLI's parser reads as an option, so the printed
  ``keel research copy <id>`` failed. Such an id is printed after "--", on the MCP line and in the CLI's own text.

Seeded red (2026-12-14), both at once: print ``copy_id`` as the bare id again and drop ``_ADD_NOT_SIGNAL``; the
hyphen arm and both library arms fail while the plain-id arm (the control) passes.
"""

from __future__ import annotations

import json

from keel.tools.outcomes import OUTCOMES, _bootstrap
from keel.tools.outcomes import _research_view as rv
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._research_commands import cli_text
from keel.tools.outcomes._toolsets import research_served_context


_bootstrap()

STATE = {
    "label": "BTC trend state",
    "universe": "BTC alone",
    "writes": 'Output("keel/btc_trend_state@1", output="state", role="regime")',
    "kind": "market_state",
}
BENCH = {
    "label": "BTC buy and hold",
    "universe": "BTC alone",
    "ref": "keel/btc_hold@1",
    "kind": "benchmark",
}


class _Client:
    def __init__(self):
        self.calls: list = []

    def get(self, path, *, headers=None, **params):
        self.calls.append((path, params))
        if path == "/v1/research/library":
            data = (
                [STATE] if params.get("params", params).get("kind") == "market_states" else [BENCH]
            )
            return json.loads(json.dumps({"data": data}))
        return {"data": []}


def _library(kind: str) -> str:
    with research_served_context(True):
        got = OUTCOMES["keel_research_get"].handler(
            {"library": kind}, ToolContext(api_client=_Client())
        )
    return got.extra["view"]["markdown"]


def test_a_market_state_line_names_the_studies_that_take_it():
    text = _library("market_states")
    line = next(ln for ln in text.splitlines() if ln.startswith("Add one to a study"))
    assert line.endswith(
        ", on a Check or a Compare of strategies. A signal study takes none: an add turns it into a Compare of "
        "signals, which reads scores only."
    )
    assert STATE["writes"] in line


def test_the_benchmark_line_keeps_its_first_clause_and_says_the_same_of_a_signal_study():
    text = _library("benchmarks")
    line = next(ln for ln in text.splitlines() if ln.startswith("Add one to a study"))
    assert line.startswith(
        "Add one to a study: keel_research_plan(study_id=<its id>, add=['Strategy(\"keel/btc_hold@1\")'])."
    )
    assert "A signal study takes none" in line


def _make_line(share_id: str) -> str:
    lines = [str(x) for x in rv._share_next_lines({"study": {"share_id": share_id}})]
    return next(ln for ln in lines if ln.startswith("Make it yours"))


def test_a_share_id_that_begins_with_a_hyphen_is_printed_after_double_dash():
    share = "-dXjURKqWPs8CZ4eXdqAI"
    line = _make_line(share)
    assert line.endswith(f"(the CLI: keel research copy -- {share})")
    assert (
        cli_text(line) == f"Make it yours, a copy with nothing run: keel research copy -- {share}"
    )


def test_a_plain_share_id_prints_as_before():
    share = "AbCdEfGhIjKlMnOpQrStUvW"
    line = _make_line(share)
    assert line.endswith(f"(the CLI: keel research copy {share})")
    assert cli_text(line) == f"Make it yours, a copy with nothing run: keel research copy {share}"
