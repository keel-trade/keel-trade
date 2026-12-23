"""The sentence the hosted tool list appends to ``keel_research_plan.template`` for one caller (research spec 14
§3.7, item 16; Q-8791): the study types the account's plan includes, by the enum's keys, and no plan named.

SEEDS (each reversed by reversing the edit, md5 checked, 2026-12-03):
  * ``template_field_words`` returning ``"Trader includes: …"`` -> the four per-plan scan arms red (the paid plan
    name) and the two exact-sentence arms red; the empty-input and catalog arms stay green (5 of 11).
  * ``template_field_words`` joining ``included`` as sent (no catalog order, no enum filter) ->
    ``test_keys_read_in_catalog_order`` red and the ``None`` arm red; the other 9 stay green.
"""

from __future__ import annotations

import pytest
from keel.tools.outcomes._output_schemas import RESEARCH_INPUT_SCHEMAS
from keel.tools.outcomes._research_scope import (
    TEMPLATE_KEYS,
    template_description_for,
    template_field_words,
)

from . import _plan_catalog
from ._surface_fixtures import PAID_PLAN_NAME_RE
from .test_policy_scan import FORBIDDEN_TEXT_RE, IMPERATIVE_RE, STEERING_RE


BASE = RESEARCH_INPUT_SCHEMAS["keel_research_plan"]["properties"]["template"]["description"]


def _included(plan: str, version: str) -> list[str]:
    """What ``scope.study_types.included`` serves for a plan: the study types plans.yaml declares for it
    (``feature:research_template_<type>``), read from the catalog, never a literal."""
    return [
        key
        for key in TEMPLATE_KEYS
        if _plan_catalog._value(plan, version, f"feature:research_template_{key}") == 1
    ]


#: Every plan the catalog sells, and Free, each at its catalog version.
BY_PLAN = {
    "free": _included("free", _plan_catalog.catalog()["catalog"]["free"]),
    **{plan: _included(plan, version) for plan, version in _plan_catalog.paid_rows()},
}


def test_the_fixture_reads_the_catalog() -> None:
    """Non-vacuity: every plan includes at least the Check, the plans do not all include the same types, and the top
    plan includes every type the enum spells."""
    assert set(BY_PLAN) >= {"free", "trader", "quant", "pro"}
    assert all("check" in keys for keys in BY_PLAN.values())
    assert BY_PLAN["free"] == ["check"] and BY_PLAN["free"] != BY_PLAN["pro"]
    assert tuple(BY_PLAN["pro"]) == TEMPLATE_KEYS


def test_the_sentence_for_a_free_caller() -> None:
    assert template_field_words(["check"]) == "This account's plan includes: check."
    # Agent-surface-quality (lane K3): the field also says what each study type measures (``_PLAN_WORDS_MORE``), after
    # the words chat-api shares and before this account's sentence.
    assert template_description_for(BASE, ["check"]) == (
        "The template form: which study to plan. Goes with `subjects`. check: costs, delay and chance. map: "
        "settings over `axes`. compare: two to eight side by side. signal: how a signal ranks coins. entries: "
        "returns around entries and exits. This account's plan includes: check."
    )


def test_keys_read_in_catalog_order() -> None:
    assert TEMPLATE_KEYS == ("check", "signal", "compare", "map", "entries")
    assert (
        template_field_words(["map", "entries", "check"])
        == "This account's plan includes: check, map, entries."
    )
    # a key the enum does not spell is not a value the field takes
    assert template_field_words(["check", "blend"]) == "This account's plan includes: check."


@pytest.mark.parametrize("included", [[], (), None, "check"])
def test_nothing_served_leaves_the_description_as_it_is(included) -> None:
    """Control: with no list (or a bare string, which is not a list of keys) the words are empty and the field's
    description is byte-identical."""
    assert template_field_words(included) == ""
    assert template_description_for(BASE, included) == BASE


@pytest.mark.parametrize("plan", sorted(BY_PLAN))
def test_every_plan_passes_the_description_rules(plan: str) -> None:
    """Each plan's rendered description passes the listed description scans and the 20 to 320 character parameter
    budget (``test_listed_screens``), and names no plan."""
    text = template_description_for(BASE, BY_PLAN[plan])
    assert text != BASE and 20 <= len(text) <= 320
    for scan in (PAID_PLAN_NAME_RE, FORBIDDEN_TEXT_RE, IMPERATIVE_RE, STEERING_RE):
        assert not scan.search(text), (plan, scan.pattern[:40], text)
    assert "only" not in text.lower() and "free" not in text.lower()
    # Proof the scan can fail: the same sentence with a plan named is what PAID_PLAN_NAME_RE exists to catch.
    assert PAID_PLAN_NAME_RE.search(text.replace("This account's plan", "Trader"))
