"""The two reads that say what the account's plan includes (research spec 14 §3.7, item 17; Q-8791).

* ``keel_plan_usage`` on the LISTED profile names the plans that include each other study type and the re-pick
  step, as the full profile does: this read is the person asking, where plans are named by name (R6, D-14, D-422).
  Until Q-8791 ``plan_status._research_block`` projected ``templates_more`` and ``repick`` on the full profile only
  (MC D-12, Q-2080), so the one read that states "Study types on Free: Check." did not say which plans include the
  others. Production, 2026-12-02: an agent read that line about 90 seconds before planning a Map.
* ``keel_research_get(subject=…)`` (a strategy's settings, read to map them) leads with the fact that Settings maps
  are not on the account's plan, and the Check call of the same strategy, when the served ``scope`` says so. The
  lead names no plan: the read serves ``scope``, which names none (SC-6).

SEEDS (each reversed by reversing the edit, 2026-12-03):
  * ``maps_lead`` returning ``[]`` -> the lead arm and the signal-subject arm red; the two no-lead controls and the
    plan-usage arms stay green.
  * In this file, the listed arm compares against the full profile's lines, so a listed profile that leaves the
    study-type lines out (the tree before) reds it: ``test_seeded_…`` projects the block as the old gate did.
"""

from __future__ import annotations

import copy

import pytest
import respx
from httpx import Response
from keel.errors import assert_plan_copy, join_plan_names

from . import _plan_catalog as cat
from ._surface_fixtures import PAID_PLAN_NAME_RE, plan_name_violations
from .test_outcomes_plan_status import API, PLAN_STATUS_BLOCK, _call_mcp, _me_response
from .test_research_listed_strip import _call


@pytest.fixture()
def api_env(monkeypatch):
    """An authenticated SDK config pointed at the mock API (``test_outcomes_plan_status._api_env``'s)."""
    monkeypatch.setenv("KEEL_API_KEY", "test-key")
    monkeypatch.setenv("KEEL_API_URL", API)
    monkeypatch.delenv("KEEL_EXECUTION_MODE", raising=False)
    monkeypatch.delenv("KEEL_LISTED_CLIENT", raising=False)
    monkeypatch.setattr("keel.client.time.sleep", lambda *_: None)


FREE = cat.catalog()["catalog"]["free"]
KINDS = ("check", "signal", "compare", "map", "entries")


def _higher(unit: str) -> list[dict]:
    return cat.higher_plans("free", unit, FREE)


def _research() -> dict:
    """``plan_status.research`` as ``platform_auth.pricing.research_block`` serves it for a Free org, from the
    catalog."""
    included = [k for k in KINDS if cat._value("free", FREE, f"feature:research_template_{k}") > 0]
    return {
        "templates_included": included,
        "templates_more": [
            {"template": k, "higher_plans": _higher(f"feature:research_template_{k}")}
            for k in KINDS
            if k not in included
        ],
        "repick": {"included": False, "higher_plans": _higher("feature:research_repick")},
        "map_max_settings": {"limit": None, "higher_plans": _higher("research_backtests_max")},
    }


def _points(monkeypatch, profile: str) -> list[str]:
    from keel.tools.outcomes._toolsets import research_served_context

    block = copy.deepcopy(PLAN_STATUS_BLOCK)
    block["research"] = _research()
    respx.get(f"{API}/v1/me").mock(return_value=Response(200, json=_me_response(block)))
    monkeypatch.setenv("KEEL_SERVER_PROFILE", profile)
    with research_served_context(True):
        return _call_mcp()["talking_points"]


@respx.mock
def test_plan_usage_names_what_other_plans_include_on_the_listed_profile(
    api_env, monkeypatch
) -> None:
    listed = _points(monkeypatch, "listed")
    full = _points(monkeypatch, "full")
    research = [
        p
        for p in listed
        if "stud" in p.lower() or "settings" in p.lower() or "re-pick" in p.lower()
    ]
    assert research == [
        p for p in full if p in research
    ]  # the listed lines are the full profile's own
    # one line per study type Free lacks and one for the re-pick step, each naming exactly the served plans
    said = "\n".join(listed)
    for kind in ("map", "signal", "entries", "compare"):
        names = join_plan_names(cat.names(_higher(f"feature:research_template_{kind}")))
        assert sum(f"included on {names}." in p for p in listed) >= 1, (kind, names)
    assert any(p.startswith("Study types on Free: ") for p in listed)
    assert (
        len([p for p in listed if " included on " in p]) >= 5
    )  # non-vacuity: four study types and re-pick
    more = cat.names(_higher("backtest_runs"))
    # Lane R (ASQ-9): the plans page is named by its one sanctioned line (keel.plans_link) on every host but
    # ChatGPT and Codex; every other line is plan copy.
    plans_lines = [line for line in listed if line.startswith("Keel's plans page: ")]
    assert len(plans_lines) == 1, plans_lines
    for line in listed:
        if line in plans_lines:
            continue
        assert_plan_copy(line)  # no price, no "now", "only", "unlock", no link
        assert "http" not in line and "$" not in line
    # every plan named is one the server served for that line's own unit
    served = {
        tuple(cat.names(_higher(u)))
        for u in (
            *(f"feature:research_template_{k}" for k in KINDS),
            "feature:research_repick",
            "research_backtests_max",
        )
    }
    for line in (p for p in listed if " included on " in p):
        names = line.split(" included on ", 1)[1].split(".", 1)[0]
        assert any(names == join_plan_names(list(s)) for s in served if s), line
    assert plan_name_violations(said, own="Free", more=more) == [] or PAID_PLAN_NAME_RE.search(said)


@respx.mock
def test_control_the_full_profile_still_names_them(api_env, monkeypatch) -> None:
    full = _points(monkeypatch, "full")
    assert len([p for p in full if " included on " in p]) >= 5


# ── The settings read ──────────────────────────────────────────────────

REF = "str_momrot0000000000000000000@3"
SUBJECT = f'Strategy("{REF}")'
ROWS = [{"address": "step[2].period", "value": 20, "component": "ROC", "version": 1}]


def _scope(included: list[str]) -> dict:
    return {
        "study_types": {
            "included": included,
            "not_included": [k for k in KINDS if k not in included],
        },
        "check_runs_without": ["repick", "nearby"],
        "map_max_settings": None,
        "studies": {"used": 0, "limit": 2, "resets_at": "2026-12-30"},
        "days": None,
    }


def _settings(subject: str, scope: dict | None) -> list[str]:
    page = {"data": ROWS, "rows_total": 1, **({"scope": scope} if scope is not None else {})}
    result = _call("listed", "keel_research_get", {"subject": subject}, page)
    from keel.tools.outcomes._mcp_adapter import CARD_SHOWN_LINE

    text = "\n".join(getattr(b, "text", "") or "" for b in result.content or [])
    return text.removeprefix(CARD_SHOWN_LINE).lstrip("\n").splitlines()


def test_the_settings_read_leads_with_maps_not_on_the_plan_and_the_check_call() -> None:
    lines = _settings(SUBJECT, _scope(["check"]))
    assert lines[0] == "Settings maps are not on this account's plan."
    assert lines[1] == (
        "A Check of the same strategy runs on it: "
        'keel_research_plan(template="check", subjects=["Strategy(\\"' + REF + '\\")"]) plans it.'
    )
    assert lines[2].startswith(
        f"Addresses of {SUBJECT}: 1 shown of 1"
    )  # the settings follow as before
    assert lines[3].startswith("- step[2].period = 20")
    assert not PAID_PLAN_NAME_RE.search("\n".join(lines))  # the lead names no plan


@pytest.mark.parametrize(
    "subject,scope",
    [
        (SUBJECT, _scope(["check", "map", "entries"])),  # the plan includes maps
        (SUBJECT, None),  # an older keel-api, or an anonymous reader: no scope served
    ],
)
def test_control_no_lead_when_maps_are_on_the_plan_or_scope_is_not_served(subject, scope) -> None:
    lines = _settings(subject, scope)
    assert lines[0].startswith(f"Addresses of {subject}: 1 shown of 1")
    assert "Settings maps are not on this account's plan." not in lines


def test_control_a_subject_that_is_not_a_strategy_gets_the_fact_and_no_check_call() -> None:
    signal = 'Output("str_abc@2", output="rank")'
    lines = _settings(signal, _scope(["check"]))
    assert lines[0] == "Settings maps are not on this account's plan."
    assert lines[1].startswith(f"Addresses of {signal}") and "keel_research_plan(" not in "\n".join(
        lines
    )


@respx.mock
def test_seeded_the_old_listed_gate_leaves_the_lines_out(api_env, monkeypatch) -> None:
    """Proof the listed arm can fail: with ``templates_more`` and ``repick`` taken out of the served block (what the
    listed profile projected before Q-8791), the study-type lines are gone, so the arm above would red."""
    from keel.tools.outcomes import plan_status

    real = plan_status._research_block

    def gated(me):
        out = real(me)
        return {
            k: v for k, v in (out or {}).items() if k not in ("templates_more", "repick")
        } or None

    monkeypatch.setattr(plan_status, "_research_block", gated)
    listed = _points(monkeypatch, "listed")
    assert len([p for p in listed if " included on " in p]) < 5
