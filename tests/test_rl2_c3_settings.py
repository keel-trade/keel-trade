"""L2-90 (A-19): a version's settings, compact, on the strategy read (level 1 on).

No answer listed a strategy's settable addresses with their values; agents read the 35 to 47 KB strategy, a study or
a diff to find ``step[i].param`` (11 calls, 250,000 characters). The strategy read now carries ``settings``: each
address with its value and what it is, from keel-api's address list (the one owner), compact.
"""

from __future__ import annotations

from typing import Any

from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._settings_view import (
    ADDRESSES_PATH,
    setting_line,
    settings_block,
    settings_from_page,
)


_bootstrap()
SID = "str_01m9vkc5hbkqjs8k8d8ypsve3a"
SUBJECT = f'Strategy("{SID}@4")'
ON = _toolsets.Level1State(on=True, capabilities=frozenset(_toolsets.LEVEL1_CAPABILITIES))


def _row(address, value, label, **more) -> dict[str, Any]:
    return {
        "address": address,
        "kind": "param",
        "component": more.pop("component", None),
        "version": 1,
        "param": address.rsplit(".", 1)[-1],
        "value": value,
        "default": value,
        "written": True,
        "settable": True,
        "why_not": None,
        "bound_to": [],
        "instances": 1,
        "label": label,
        "domain": {"type": "int", "min": 1},
        "constraints": [],
        "active": True,
        "graph": None,
        "stamp": {"component": "x", "version": 1},
        **more,
    }


#: A five-step strategy's address page as keel-api serves it (the shape of research.addresses.AddressRow.to_dict):
#: the coin rule, the clock, the execution, and each step's arguments.
FIVE_STEP_PAGE = {
    "data": [
        _row("globals.target_timeframe", "1d", "Bar timeframe"),
        _row("universe.top_n", 30, "Coins by volume"),
        _row("execution.rebalance", "buffered", "Rebalance"),
        _row("execution.buffer_threshold", 0.2, "Buffer threshold"),
        _row("pipeline.step[1].period", 20, "ROC period", component="ROC"),
        _row("pipeline.step[2].avg_abs_target", 10.0, "ForecastScaler average absolute target"),
        _row("pipeline.step[3].limit", 20.0, "ForecastCapper limit"),
        _row("pipeline.step[4].target_leverage", 1.0, "ForecastWeightNormalizer target leverage"),
        _row(
            "pipeline.step[2].window",
            None,
            "ForecastScaler window",
            settable=False,
            why_not="bound",
            why_not_words="its value follows another setting",
            bound_to=["pipeline.step[1].period"],
        ),
    ],
    "rows_total": 9,
    "by_reason": {"bound": 1},
    "pagination": {"has_more": False, "cursor": None},
}


def test_every_address_and_value_in_under_1500_characters():
    block = settings_from_page(FIVE_STEP_PAGE, SUBJECT)
    assert block is not None
    assert block["shown"] == block["total"] == len(FIVE_STEP_PAGE["data"]) == 9
    text = "\n".join(block["lines"])
    for row in FIVE_STEP_PAGE["data"]:
        assert row["address"] in text, row["address"]
    assert "pipeline.step[1].period = 20 (ROC period)" in block["lines"]
    assert 'execution.rebalance = "buffered" (Rebalance)' in block["lines"]
    assert len(text) < 1_500, len(text)
    assert "more" not in block
    # The row that cannot be set says so and what decides it.
    bound = next(line for line in block["lines"] if line.startswith("pipeline.step[2].window"))
    assert "not settable" in bound and "pipeline.step[1].period" in bound


def test_a_page_with_more_rows_names_the_read_that_pages_them():
    page = {**FIVE_STEP_PAGE, "rows_total": 75, "pagination": {"has_more": True, "cursor": "c2"}}
    block = settings_from_page(page, SUBJECT)
    assert block["total"] == 75 and block["shown"] == 9
    assert block["more"] == [
        {
            "tool": "keel_research_get",
            "args": {"subject": SUBJECT, "cursor": "c2"},
            "adds": "the other 66 settings",
        }
    ]


def test_an_empty_or_failed_read_is_no_block():
    assert settings_from_page({"data": []}, SUBJECT) is None
    assert settings_from_page(None, SUBJECT) is None
    assert setting_line({"value": 1}) is None

    class Failing:
        def get(self, path, **params):
            raise RuntimeError("down")

    assert settings_block(Failing(), SUBJECT) is None


class _Client:
    def __init__(self):
        self.calls: list[tuple[str, dict]] = []

    def get(self, path, **params):
        self.calls.append((path, params))
        if path == ADDRESSES_PATH:
            return FIVE_STEP_PAGE
        if path == f"/v1/strategies/{SID}":
            return {
                "strategy_id": SID,
                "name": "BTC trend",
                "current_sequence": 4,
                "kind": "strategy",
            }
        return {}

    def post(self, path, json=None, **params):
        self.calls.append((path, json or {}))
        return {}


def _strategy_read(state) -> tuple[dict, _Client]:
    client = _Client()
    with _toolsets.level1_context(state):
        out = (
            OUTCOMES["keel_strategy_get"]
            .handler({"strategy_id": SID, "skip_readiness": True}, ToolContext(api_client=client))
            .to_envelope()
        )
    return out, client


def test_the_strategy_read_carries_settings_with_level1_on():
    out, client = _strategy_read(ON)
    assert out.get("study_ref") == SUBJECT  # non-vacuous: the read named the version
    assert out["settings"]["lines"][4] == "pipeline.step[1].period = 20 (ROC period)"
    asked = [params for path, params in client.calls if path == ADDRESSES_PATH]
    assert asked == [{"subject": SUBJECT, "limit": 60}]


def test_off_the_strategy_read_asks_for_no_settings():
    out, client = _strategy_read(_toolsets.LEVEL1_OFF)
    assert "settings" not in out
    assert ADDRESSES_PATH not in [path for path, _ in client.calls]
