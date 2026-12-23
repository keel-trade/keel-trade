"""Component aliases, names written as one word, the one-edit fallback and a served near-match (agent-surface-quality
Q4; report N §2.2, §2.4 and appendix A).

Report N's component query sets (``fixtures/report_n_search_sets.json``, 50 queries a mode) are scored here, with the
before arm being this code with the aliases and the correction turned off (``alias_map`` empty, ``correct`` finding
nothing), so the gain is measured on the same bundle:

========= ========================= =========================
mode      before (hit@1 / hit@5)    after
========= ========================= =========================
query     41 / 46                   44 / 48
keyword   40 / 45                   44 / 47
========= ========================= =========================

(Report N measured 40 / 45 and 39 / 44 on staging's older bundle.) The misses left are descriptions of a regime gate
and "mean reversion on funding", which no alias answers.

Named arms: "ema" leads with EWMA in both modes (it ranked MarketTrendRegimeFilter, TEMA, KeltnerChannel);
"supertrend" in ``query`` mode finds SuperTrend (nothing before); "rsii" finds RSI with a note saying so (nothing
before, in both modes); ``keel_components_get`` serves EWMA for "ema" and SuperTrend for "SuperTrnd", saying what was
asked, and still refuses a pattern name (``EWMAC``) and a name with no single neighbour. SEED (reversed by reversing the
edit): ``alias_map`` returning ``{}`` -> the ema and supertrend arms red; ``confident_name`` returning None -> the get
arms red; the controls (an exact name, a known word) stay green.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from keel.data.registry import get_components_dump
from keel.errors import NotFoundError
from keel.search import score
from keel.search.vocabulary import ABBREVIATIONS
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._base import ToolContext


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset())
SETS = json.loads((Path(__file__).parent / "fixtures" / "report_n_search_sets.json").read_text())
#: The measured scores (see the module docstring): after must hold them, before must sit under them.
AFTER = {"query": (44, 48), "keyword": (44, 47)}


def _search(args: dict) -> dict:
    with _toolsets.level1_context(ON):
        return (
            OUTCOMES["keel_components_search"]
            .handler(args, ToolContext(api_client=None))
            .to_envelope()
        )


def _names(env: dict) -> list[str]:
    return [r["name"] for r in env["results"]]


def _get(name: str) -> dict:
    with _toolsets.level1_context(ON):
        return (
            OUTCOMES["keel_components_get"]
            .handler({"name": name}, ToolContext(api_client=None))
            .to_envelope()
        )


def _score(mode: str) -> tuple[int, int]:
    top1 = top5 = 0
    for row in SETS[mode]:
        names = _names(_search({mode: row["query"]}))
        accepted = set(row["accepted"])
        top1 += bool(names) and names[0] in accepted
        top5 += any(n in accepted for n in names[:5])
    return top1, top5


def test_every_alias_names_a_registered_component() -> None:
    names = {c["name"] for c in get_components_dump()}
    assert ABBREVIATIONS  # non-vacuous
    for key, targets in score.alias_map().items():
        assert targets and set(targets) <= names, key


@pytest.mark.parametrize("mode", ["query", "keyword"])
def test_report_n_sets_hold_the_measured_score(mode) -> None:
    assert len(SETS[mode]) == 50
    top1, top5 = _score(mode)
    print(f"components {mode}: hit@1 {top1}/50, hit@5 {top5}/50")
    assert (top1, top5) >= AFTER[mode]


@pytest.mark.parametrize("mode", ["query", "keyword"])
def test_before_sits_under_the_after(mode, monkeypatch) -> None:
    """The proof the score can fail: the same bundle with the aliases and the correction off scores under it."""
    monkeypatch.setattr(score, "alias_map", lambda: {})
    monkeypatch.setattr(score, "correct", lambda text, **_k: {})
    top1, top5 = _score(mode)
    assert top1 < AFTER[mode][0] and top5 < AFTER[mode][1]


@pytest.mark.parametrize("mode", ["query", "keyword"])
def test_ema_leads_with_ewma(mode) -> None:
    assert _names(_search({mode: "ema"}))[0] == "EWMA"


def test_supertrend_as_one_word_in_query_mode() -> None:
    assert _names(_search({"query": "supertrend"}))[0] == "SuperTrend"


@pytest.mark.parametrize("mode", ["query", "keyword"])
def test_a_typo_reads_the_name_one_edit_away(mode) -> None:
    env = _search({mode: "rsii"})
    assert _names(env)[0] == "RSI"
    assert env["corrected"] == {"rsii": "rsi"}
    assert "'rsii'" in env["note"] and "'rsi'" in env["note"]


def test_control_a_known_word_is_not_corrected() -> None:
    env = _search({"query": "rsi"})
    assert _names(env)[0] == "RSI" and "corrected" not in env
    assert score.correct("rolling mean") == {}


@pytest.mark.parametrize(
    ("asked", "served"),
    [("ema", "EWMA"), ("SuperTrnd", "SuperTrend"), ("RateOfChange", "ROC"), ("rsi", "RSI")],
)
def test_get_serves_a_confident_near_match(asked, served) -> None:
    env = _get(asked)
    assert env["name"] == served
    assert env["asked"] == asked and env["served"] == served
    assert repr(asked) in env["note"] and served in env["note"]


def test_control_get_an_exact_name_says_nothing_more() -> None:
    env = _get("RSI")
    assert env["name"] == "RSI" and "asked" not in env and "note" not in env


@pytest.mark.parametrize("asked", ["EWMAC", "Zzzzzz"])
def test_get_still_refuses_a_pattern_or_a_name_with_no_single_neighbour(asked) -> None:
    with pytest.raises(NotFoundError):
        _get(asked)
