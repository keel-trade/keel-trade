"""A variation run's answer offers the save that makes it a version a Check can read, and carries its base's settings
(open list L3-08, F119; routed from R11-ENGINE).

L2-23 offered a finished run's Check plan call in `more`, and L2-90 carried its version's settings; both skipped a
variation (`set`, `pick_day`), because a study and the address list name a saved version. So a variation's answer
offered no next read at all and no settings, though every address its `set` takes is its base's. Now its `more` is
the save of the settings it applied on its base (the one call that makes a version a Check can name), and its
`settings` are the base's, said as the base's.

Seeds (each applied by an exact edit, then reversed):
* `_save_variation_more` returns None: the save arm reds; the pick-day and saved-version controls stay green.
* the variation branch of `_settings_reads` returns `[]`: the base-settings arm reds.
"""

from __future__ import annotations

from keel.tools.outcomes import _toolsets
from keel.tools.outcomes._backtest_view import check_more


SID = "str_0000000000000000000000var0"


def _served():
    return _toolsets.research_served_context(True)


def test_a_variation_offers_saving_its_settings():
    varied = {"ref": f"{SID}@3{{step[2].period=30}}", "applied": {"step[2].period": 30}}
    with _served():
        entry = check_more(SID, 3, varied=varied)
    assert entry["tool"] == "keel_strategy_compose"
    assert entry["args"] == {"strategy_id": SID, "base": 3, "settings": {"step[2].period": 30}}
    assert "a Check" in entry["adds"]


def test_CONTROL_a_pick_day_alone_offers_nothing_and_a_saved_version_its_check():
    with _served():
        assert check_more(SID, 3, varied={"pick_day": "2025-06-01"}) is None
        plain = check_more(SID, 3)
    assert plain["tool"] == "keel_research_plan" and plain["args"]["template"] == "check"


def test_a_variation_carries_its_base_versions_settings():
    from keel.tools.outcomes import backtest_run

    class Client:
        def get(self, path, **params):
            return {
                "data": [{"address": "step[2].period", "value": 14, "label": "Lookback"}],
                "rows_total": 1,
            }

    on = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES)
    detail = {"strategy_id": SID, "sequence_number": 3, "variation": {"ref": f"{SID}@3{{…}}"}}
    with _toolsets.level1_context(on), _served():
        reads = backtest_run._settings_reads(Client(), detail, {"set": {"step[2].period": 30}})
        assert len(reads) == 1
        block = reads[0]()
    assert block is not None and block["of"].startswith("v3, this variation's base")
