"""Lane L1B, L1-11 (F43, 3C-23's margin; Q-10231): with level 1 on, a compare's run curves ride ``_meta["keel/card"]``.

An eight-run compare with level 1 on replayed to 24,847 characters of model-visible answer against its 25,000 pin
(``backtest_compare.COMPACT_SET_PIN``); about 5 KB of it was each run's curve (``view.runs[].curve``), which only the
card draws. The curves now leave structuredContent for the card's ``_meta`` block while level 1 is on (the stored-metrics
blocks stay: their facts are a model's); the card merges them back where it reads them. Off, today's bytes.

Seed: ``level1_card`` taken off the comparison's ChannelSpec -> the on arms red; the off control stays green.
"""

from __future__ import annotations

import json

import pytest

from keel.tools.outcomes import _toolsets
from keel.tools.outcomes import backtest_compare as compare_tool
from keel.tools.outcomes._channels import CARD_META_ENV, partition
from tests.test_r3c_c_answers import OFF, ON, _set_compare


@pytest.fixture(autouse=True)
def _probe_off(monkeypatch):
    monkeypatch.delenv(CARD_META_ENV, raising=False)


def _partitioned(state) -> tuple[dict, dict, dict]:
    env, _ = _set_compare(state)
    with _toolsets.level1_context(state):
        structured, card = partition(env, "comparison")
    return env, structured, card


def test_on_the_curves_ride_the_card_block_and_the_answer_has_room():
    env, structured, card = _partitioned(ON)
    assert all("curve" not in run for run in structured["view"]["runs"]), structured["view"]["runs"][0]
    curves = [run.get("curve") for run in card["view"]["runs"]]
    assert len(curves) == 8 and all(c and c["points"] for c in curves)
    size = len(json.dumps(structured, ensure_ascii=False))
    # The margin the pin lacked: at least the curves' bytes under it.
    assert size < compare_tool.COMPACT_SET_PIN - 3_000, size


def test_on_the_card_still_finds_every_run_whole():
    """The card's deep merge of ``_meta["keel/card"]`` puts each curve back on its run."""
    env, structured, card = _partitioned(ON)
    merged = json.loads(json.dumps(structured))
    for run, extra in zip(merged["view"]["runs"], card["view"]["runs"], strict=True):
        run.update(extra)
    assert merged["view"]["runs"] == env["view"]["runs"]


def test_control_off_the_answer_keeps_its_card_rows():
    env, structured, card = _partitioned(OFF)
    assert card == {}
    assert all("curve" in run for run in structured["view"]["runs"])
