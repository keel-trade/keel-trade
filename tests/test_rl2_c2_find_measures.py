"""Round L2, lane C2, L2-92 (A-21): ``keel_find(question="measures")`` answers every id with its unit in one page.

Every arm builds no network request: a stand-in client answers ``GET /v1/measures`` with the list recorded from
``research.measures`` at this commit (``fixtures/rl2_c2/measures_list.json``) and ``POST /v1/find`` as today.
"""

from __future__ import annotations

import json
from pathlib import Path

from keel.tools.outcomes import _bootstrap, _toolsets


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset(_toolsets.LEVEL1_CAPABILITIES))


# ── L2-92: keel_find measures in one page ────────────────────────────────────────────────────────────────────────────

_MEASURES = json.loads((Path(__file__).parent / "fixtures" / "rl2_c2" / "measures_list.json").read_text())


def _find(args: dict, state) -> tuple[dict, list]:
    """``keel_find`` against a service that answers ``GET /v1/measures`` with the recorded list (``research.measures``
    at this commit) and ``POST /v1/find`` with today's first page of 25."""
    calls: list = []

    class Client:
        def get(self, path, **kw):
            calls.append(("get", path))
            assert path == "/v1/measures"
            return _MEASURES

        def post(self, path, json=None, **kw):  # noqa: A002 - the client's own keyword
            calls.append(("post", path, json))
            cards = [{"ref": r["id"], "kind": "measure", **r} for r in _MEASURES["measures"]]
            if json.get("family"):
                cards = [c for c in cards if c["family"] == json["family"]]
            return {"question": "measures", "cards": cards[:25], "total": len(cards),
                    "next_cursor": "c25" if len(cards) > 25 else None, "families": _MEASURES["families"]}  # fmt: skip

    from keel.tools.outcomes.find import answer_question

    with _toolsets.level1_context(state):
        return answer_question(Client(), {"question": "measures", **args}), calls


def test_l2_92_find_measures_with_no_family_is_one_page_with_each_unit():
    """L2-92 (A-21): the 37 ids paged over two reads and the unit sat in each full definition (7 calls). With level 1
    on and ``measures`` listed, one page: every id, its unit and what it reads, under 8 KB. SEED: drop the
    ``measures_index`` branch in ``find.answer_question`` -> red (one page, the unit, the size)."""
    answer, calls = _find({}, ON)
    assert len(_MEASURES["measures"]) == 37  # not vacuous
    assert calls == [("get", "/v1/measures")]
    assert answer["total"] == len(answer["cards"]) == 37 and answer["next_cursor"] is None
    by_id = {c["ref"]: c for c in answer["cards"]}
    assert by_id["drawdown.book.daily"]["unit"].startswith("percent")
    assert by_id["sharpe.engine.window"]["reads"] == "a backtest's bar returns, the first measured from starting cash"
    # a reads part that holds its own ";" is kept whole
    assert by_id["drawdown.engine.window"]["reads"].count(";") == 1
    size = len(json.dumps(answer, ensure_ascii=False).encode())
    assert size < 8_000, size
    assert 'family="sharpe"' in answer["words"]


def test_l2_92_a_family_and_level1_without_measures_are_todays_reads():
    """L2-92 controls: ``family`` reads the full definitions through ``POST /v1/find`` as today; a service that does
    not list ``measures`` pages as today."""
    one, calls = _find({"family": "sharpe"}, ON)
    assert [c[0] for c in calls] == ["post"] and "definition" in one["cards"][0]
    without = _toolsets.Level1State(
        on=True, capabilities=frozenset(_toolsets.LEVEL1_CAPABILITIES) - {"measures"}
    )
    paged, calls = _find({}, without)
    assert [c[0] for c in calls] == ["post"] and len(paged["cards"]) == 25 and paged["next"]
