"""Q-10946 (lane WORDS2): a study read's served ``counts.versions_tried.why`` stays out of structuredContent.

keel-api now serves the read the plan's reason (``research.words.versions_tried_why``, ``run_set_counts``) with level 1
on. The model already read it on the plan (``versions_tried.why``, printed after the work line), so on a read it would
only spend about 330 B of the 8,000 B bound on every call: ``_study_reduce`` leaves it to the envelope (CLI ``--json``,
the app). An empty ``why`` (level 1 off, an older keel-api) stays where it was: today's bytes. The read's text is
unchanged (``_runs_line`` never printed ``why``).

SEED (reversed by reversing the edit): ``_drop_read_tried_why`` returning at once -> the served arm reds; the empty
control, the plan control and the envelope control stay green.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

from keel.tools.outcomes import _channels


FIXTURES = Path(__file__).resolve().parent / "fixtures" / "cards" / "study"
WHY = (
    "Versions tried counts each version of the strategy a study evaluates that no study before it did, such as each "
    "setting of a map. The Sharpe discounted for versions tried allows for all of them, in this study and in the "
    "strategy's later ones: the more versions tried, the more a best result is discounted for luck."
)


def _envelope(why: str) -> dict:
    fx = json.loads((FIXTURES / "study-chk_v3.json").read_text(encoding="utf-8"))
    env = copy.deepcopy(fx["structuredContent"])
    _channels._merge(env, copy.deepcopy((fx.get("_meta") or {}).get("keel/card") or {}))
    env.pop("level1", None)
    # the read of a counted family, as keel-api serves it (the fixture was recorded with no family counted)
    env["counts"]["versions_tried"].update(family="fam:keel/momentum_hyperliquid", count=384, why=why)
    return env


def _vt(structured: dict) -> dict:
    return structured["counts"]["versions_tried"]


def test_a_reads_served_reason_leaves_structured_content() -> None:
    env = _envelope(WHY)
    structured, card = _channels.partition(env, "study")
    assert _vt(structured)["count"] == _vt(env)["count"]  # non-vacuity: the block is kept, only its reason leaves
    assert "why" not in _vt(structured)
    assert "why" not in json.dumps(card.get("counts") or {})


def test_control_an_empty_reason_is_todays_bytes() -> None:
    env = _envelope("")
    structured, _card = _channels.partition(env, "study")
    assert _vt(structured)["why"] == ""


def test_control_the_envelope_keeps_the_reason() -> None:
    env = _envelope(WHY)
    _channels.partition(env, "study")
    assert _vt(env)["why"] == WHY


def test_control_a_plans_reason_stays_for_the_model() -> None:
    plan = {"plan_id": "pln_" + "a" * 64, "versions_tried": {"added": 24, "why": WHY}, "words": {"work": "w"}}
    structured, _card = _channels.partition(copy.deepcopy(plan), "study")
    assert structured["versions_tried"]["why"] == WHY
