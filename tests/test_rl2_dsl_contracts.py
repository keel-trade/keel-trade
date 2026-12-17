"""K2 (L2-71): a component contract shows what each branch and slot must carry.

Type flow across a composer's branches was level 2's top compile failure (11 failed writes in 9 runs; weights fed
where ``RegimeGate`` wants a forecast), and 4 of the 7 with a composer came after a contract read: the registry's
``composer_inputs`` (what the validator checks the wiring against) was never in the read. With level 1 on the read,
a batch read and a composer's search entry carry ``branches``; off, the contract is today's, byte for byte.
"""

from __future__ import annotations

import json

import pytest
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._reading_markdown import READING_RENDERERS
from keel.tools.outcomes.components_help import (
    _shape_detail_base,
    branch_types_line,
    one_line_contract,
    without_ledger_ids,
)


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset())
OFF = _toolsets.LEVEL1_OFF
GATE = "signal_key: ForecastSeries · index_key: GlobalSeries or SignalSeries"


def _ctx() -> ToolContext:
    return ToolContext(api_client=None)


def _get(name: str, state) -> dict:
    with _toolsets.level1_context(state):
        return OUTCOMES["keel_components_get"].handler({"name": name}, _ctx()).to_envelope()


def test_a_composers_contract_says_what_each_branch_carries():
    env = _get("RegimeGate", ON)
    assert env["branches"] == GATE
    text = READING_RENDERERS["keel_components_get"](env)
    assert f"Branches: {GATE}" in text


def test_a_component_that_is_not_a_composer_has_no_branch_line():
    """The control: ROC takes one input; nothing is added."""
    env = _get("ROC", ON)
    assert "branches" not in env and "slot_reads" not in env


def test_a_composer_whose_every_branch_carries_one_type_says_so():
    assert _get("ForecastCombiner", ON)["branches"] == "every branch: ForecastSeries"
    assert _get("MaskAnd", ON)["branches"] == "every branch: BinarySignal or SignalSeries"


def test_slots_read_with_no_input_wired_are_named():
    env = _get("FundingLevelRegime", ON)
    assert env["slot_reads"] == ["funding_level_funding_data"]
    assert "Reads slots: funding_level_funding_data" in READING_RENDERERS["keel_components_get"](
        env
    )


def test_off_is_todays_contract_byte_for_byte():
    from keel.data.registry import get_component_detail

    for name in ("RegimeGate", "ROC", "FundingLevelRegime"):
        env = _get(name, OFF)
        assert "branches" not in env and "slot_reads" not in env
        today = without_ledger_ids(_shape_detail_base(get_component_detail(name)))
        assert {k: env[k] for k in today} == today
    on, off = _get("RegimeGate", ON), _get("RegimeGate", OFF)
    assert {k: v for k, v in on.items() if k != "branches"} == off


def test_a_batch_read_carries_the_branch_line():
    with _toolsets.level1_context(ON):
        env = (
            OUTCOMES["keel_components_get_many"]
            .handler({"names": ["RegimeGate", "EqualWeightAllocator"]}, _ctx())
            .to_envelope()
        )
    assert env["components"]["RegimeGate"]["branches"] == GATE
    assert "branches" not in env["components"]["EqualWeightAllocator"]


def test_a_composers_search_entry_carries_the_branch_line_and_grows_little():
    def search(state) -> list[dict]:
        with _toolsets.level1_context(state):
            out = OUTCOMES["keel_components_search"].handler(
                {"keyword": "gate", "limit": 20}, _ctx()
            )
        return out.to_envelope()["results"]

    on, off = search(ON), search(OFF)
    gate = next(r for r in on if r["name"] == "RegimeGate")
    assert gate["branches"] == GATE
    assert all("branches" not in r for r in off)
    composers = [r for r in on if "branches" in r]
    assert composers, "the search reached no composer: the arm proves nothing"
    grown = len(json.dumps(on)) - len(json.dumps(off))
    assert 0 < grown <= 120 * len(composers)


def test_one_line_contract():
    from keel.data.registry import get_component_detail

    line = one_line_contract(get_component_detail("RegimeGate"))
    assert line == (
        f"RegimeGate: dict → ForecastSeries; branches {GATE}; needs signal_key, index_key, condition"
    )
    assert one_line_contract(get_component_detail("ROC")).startswith("ROC: ")
    assert "branches" not in one_line_contract(get_component_detail("ROC"))


@pytest.mark.parametrize("name", ["RegimeGate", "ForecastCombiner", "ROC"])
def test_the_line_is_read_from_the_registry_record(name):
    from keel.data.registry import get_component_detail

    detail = get_component_detail(name)
    assert (branch_types_line(detail) is None) == (not detail.get("composer_inputs"))


# ── L2-10 (T19): a batch read pages by size, never cutting a contract ───────────────────────────────────────────


def _largest(n: int) -> list[str]:
    from keel.data.registry import get_component_detail, get_components_dump
    from keel.tools.outcomes.components_help import _shape_detail

    sizes = []
    for c in get_components_dump():
        if c.get("status") == "deprecated":
            continue
        sizes.append(
            (
                len(json.dumps(_shape_detail(get_component_detail(c["name"])), default=str)),
                c["name"],
            )
        )
    return [name for _, name in sorted(sizes, reverse=True)[:n]]


def test_ten_large_contracts_answer_under_the_bound_and_name_the_rest_with_one_call():
    from keel.tools.outcomes.components_detail_batch import TEXT_BUDGET

    names = _largest(10)

    def batch(state):
        with _toolsets.level1_context(state):
            return (
                OUTCOMES["keel_components_get_many"].handler({"names": names}, _ctx()).to_envelope()
            )

    on, off = batch(ON), batch(OFF)
    assert on["omitted"] >= 1  # non-vacuity: the ten largest do not fit
    kept = [n for n, e in on["components"].items() if "error" not in e]
    assert sum(
        len(json.dumps(on["components"][n], default=str)) for n in kept
    ) <= TEXT_BUDGET + max(len(json.dumps(on["components"][n], default=str)) for n in kept)
    assert on["left_out"] == [n for n in names if n not in kept]
    assert on["next_call"]["tool"] == "keel_components_get_many"
    assert on["next_call"]["args"] == {"names": on["left_out"]}
    assert "left_out" not in off and "next_call" not in off


def test_three_small_contracts_are_todays_answer():
    def batch(state):
        with _toolsets.level1_context(state):
            return (
                OUTCOMES["keel_components_get_many"]
                .handler({"names": ["ROC", "Lag", "Abs"]}, _ctx())
                .to_envelope()
            )

    on = batch(ON)
    assert on["omitted"] == 0 and "left_out" not in on and "next_call" not in on
