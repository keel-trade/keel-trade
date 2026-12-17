"""Round 3b integrator: lane R3b-G2's SDK lines (handoffs/R3b-G2.md §2, §5).

While ``/v1/me`` lists ``study_next_calls``, a study read asks keel-api for its next call (``include=next_call``,
L2-15, L2-27) and relays it as served; a data read asks for each map row's reference (``include=reference``, RW-47),
which the table prints. Without the capability (an older keel-api, whose study read refuses an include name it does
not know) neither is asked for. Seen red before: the read's include had no ``next_call`` / ``reference``.
"""

from __future__ import annotations

from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets

from tests.test_d5_research_level1 import _done_study
from tests.test_research_tools import FakeClient, _ctx


_bootstrap()

WITH = _toolsets.Level1State(
    on=True, capabilities=frozenset({"study_configs", "tried", "study_next_calls"})
)
WITHOUT = _toolsets.Level1State(on=True, capabilities=frozenset({"study_configs", "tried"}))
SERVED_NEXT = {
    "tool": "keel_strategy_compose",
    "args": {
        "strategy_id": "str_a",
        "settings_from": ["stu_a@1/out:map/cell:{period=7}"],
        "dry_run": True,
    },
    "reason": "The map's best cell, as a save of settings.",
}


def _read(state) -> tuple[dict, FakeClient]:
    def read(params):
        out = _done_study()
        if "next_call" in (params.get("include") or []):
            out["next_call"] = SERVED_NEXT
        return out

    client = FakeClient({("get", "/v1/research/studies/stu_a"): read})
    with _toolsets.level1_context(state):
        result = OUTCOMES["keel_research_get"].handler({"study_id": "stu_a"}, _ctx(client))
    return result.to_envelope(), client


def test_a_study_read_asks_for_and_relays_the_served_next_call():
    env, client = _read(WITH)
    assert client.calls[0][2]["include"] == ["config_set", "tried", "next_call"]
    assert env["next_call"] == SERVED_NEXT


def test_without_the_capability_no_next_call_is_asked_for():
    env, client = _read(WITHOUT)
    assert client.calls[0][2]["include"] == ["config_set", "tried"]
    # the SDK's own next call (lane R3b-H) stands in: the study read's first view
    assert env["next_call"]["tool"] == "keel_research_get"


def _data(state) -> tuple[str, dict]:
    study = _done_study()
    study["views"] = [{"index": 1, "title": "Nearby", "of": "nearby.grid"}]
    asked: dict = {}

    def data(params):
        asked.update(params)
        row = {"period": 7, "sharpe": 1.2}
        if "reference" in (params.get("include") or []):
            row["reference"] = 'stu_a@1/out:nearby.grid/cell:{period=7,vol_window="48d"}'
        return {"data": [row], "facts": {"rows_total": 1}}

    client = FakeClient(
        {
            ("get", "/v1/research/studies/stu_a/versions/"): data,
            ("get", "/v1/research/studies/stu_a"): study,
        }
    )
    with _toolsets.level1_context(state):
        result = OUTCOMES["keel_research_get"].handler(
            {"study_id": "stu_a", "version": 1, "view": 1}, _ctx(client)
        )
    return result.to_envelope()["view"]["markdown"], asked


def test_a_data_read_asks_for_each_rows_reference_and_prints_it():
    text, asked = _data(WITH)
    assert asked["include"] == ["cause", "reference"]
    assert 'cell:{period=7,vol_window="48d"}' in text


def test_without_the_capability_no_reference_is_asked_for():
    text, asked = _data(WITHOUT)
    assert asked["include"] == ["cause"]
    assert "cell:{" not in text


def test_l2_21_a_finished_checks_read_names_what_it_holds_once():
    """L1-38, L1-39 (Q-10361): keel-api serves `holds_words` beside `next_call` (none for a Check); the SDK's own
    next call leads its reason with it, and the sentence is not served a second time as its own key."""
    held = "Already in this study, each read by its view's title: Sharpe as costs rise."

    def read(params):
        out = _done_study()
        if "next_call" in (params.get("include") or []):
            out["next_call"] = None
            out["holds_words"] = held
        return out

    client = FakeClient({("get", "/v1/research/studies/stu_a"): read})
    with _toolsets.level1_context(WITH):
        env = (
            OUTCOMES["keel_research_get"].handler({"study_id": "stu_a"}, _ctx(client)).to_envelope()
        )
    assert env["next_call"]["tool"] == "keel_research_get"
    assert env["next_call"]["reason"].startswith(held + " The study is done")
    from keel.tools.outcomes import _channels

    # its one home is the reason: the study's channels drop the served key, and every key has a home (G1)
    assert "holds_words" in _channels.CHANNEL_MAP["study"].drop
    assert _channels.unassigned_paths(env, "study") == []
