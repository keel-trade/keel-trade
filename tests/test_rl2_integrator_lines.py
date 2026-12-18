"""Round L2's integrator lines in the SDK (``projects/fable/quant-direction-and-plans/orchestration/buildplan/
handoffs/RL2-integrator.md``): I-13's reading of a client that draws no card (L2-31's data page, L2-93's card-only
blocks), I-1's text lines, I-2's kept ``allowed``, L2-49's snapshot line, the hosted backtest wait, the pinned-id
refusal (J09), the study's document (W11) and the compose save's settings (L2-90's pair).

Each non-control arm was seen red on a ``git archive`` copy of the SDK before the change (or with the change
reversed by edit); every control stays green both ways.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from keel.tools.outcomes import OUTCOMES, _bootstrap, _channels, _toolsets
from keel.tools.outcomes._base import ToolContext


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES)
OFF = _toolsets.LEVEL1_OFF
PAYLOADS = Path(__file__).parent / "fixtures" / "payloads"


def _structured(name: str) -> dict:
    """A recorded MCP answer's structured content (today's envelope as a card client reads it)."""
    return json.loads((PAYLOADS / f"{name}.json").read_text())["structuredContent"]


def _size(value) -> int:
    return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False, default=str).encode())


# ── I-13: whether the client draws cards ─────────────────────────────────────────────────────────────────────────


def test_a_declared_capability_reads_true_false_or_unsaid():
    read = _toolsets.declared_card_capability
    ui = _toolsets.UI_EXTENSION_ID
    assert read(None) is None
    assert read({"extensions": {ui: {"mimeTypes": ["text/html;profile=mcp-app"]}}}) is True
    assert read({"roots": {}}) is False and read({"extensions": {}}) is False
    assert read(SimpleNamespace(extensions={ui: {}})) is True
    assert read(SimpleNamespace(extensions=None, model_extra={"extensions": {ui: {}}})) is True
    assert read(SimpleNamespace(extensions=None, model_extra={})) is False


def test_only_a_client_that_declared_no_card_with_level1_on_is_a_no_card_client():
    with _toolsets.level1_context(ON):
        assert not _toolsets.no_card_client()  # nothing bound: the CLI, a direct call
        for draws, expected in ((False, True), (True, False), (None, False)):
            with _toolsets.client_cards_context(draws):
                assert _toolsets.no_card_client() is expected, draws
    with _toolsets.level1_context(OFF), _toolsets.client_cards_context(False):
        assert not _toolsets.no_card_client()  # control: level 1 off is today's answer


def test_outside_an_mcp_call_the_adapter_reads_nothing_declared():
    from keel.tools.outcomes._mcp_adapter import declared_cards_now

    assert declared_cards_now() is None


# ── L2-93: a run or compare answer for a client that draws no card ───────────────────────────────────────────────


def _partition(env: dict, kind: str, *, state, draws):
    with _toolsets.level1_context(state), _toolsets.client_cards_context(draws):
        return _channels.partition(env, kind, move_card=False)


def _facts(value) -> set:
    return {_channels._fact_key(leaf) for leaf in _channels._leaves(value)}


@pytest.mark.parametrize("name", ["backtest_run", "backtest_summarize"])
def test_a_no_card_run_answer_is_at_most_half_and_keeps_every_fact(name):
    """A-16: blocks only a card draws were about half of a run answer in Opus's saved MCP answers. For a client that
    declared no card, with level 1 on, they leave for the card, named in ``left_out``; each block's facts are kept:
    the tiles' values and the stored metrics are said elsewhere in the answer (``summary_metrics``, ``view.metrics``)
    or kept in the trimmed ``metrics_raw``; the curve's points are the daily series' read; the card's link line is the
    kept ``url_line``. SEED: ``unrestated`` returning None -> the stored-metrics facts arm reds."""
    env = _structured(name)
    today, _ = _partition(env, "backtest", state=ON, draws=True)
    got, card = _partition(env, "backtest", state=ON, draws=False)
    assert _size(got) * 2 <= _size(today), (_size(got), _size(today))
    left = got["left_out"]
    assert left["line"] == _channels.NO_CARD_LEFT_OUT_LINE
    assert {"curve.points", "render", "metrics_raw", "view.tiles", "view.more_tiles"} <= set(
        left["fields"]
    )
    assert "keel_backtest_summarize" in left["fields"]["curve.points"]
    kept = _facts({k: v for k, v in got.items() if k != "left_out"})
    for tile in env["view"]["tiles"] + env["view"]["more_tiles"]:
        assert _channels._fact_key(tile["value"]) in kept, tile
    assert _facts(env["metrics_raw"]) <= kept  # every stored metric is in the answer, once
    assert got["url_line"] == env["url_line"]
    assert card["curve"]["points"] == env["curve"]["points"] and card["render"] == env["render"]
    assert "left_out" not in _channels.unassigned_paths(got, "backtest")


@pytest.mark.parametrize("name", ["backtest_run", "backtest_summarize"])
def test_a_card_client_a_client_that_said_nothing_and_level1_off_are_todays_split(name):
    env = _structured(name)
    with _toolsets.level1_context(OFF):
        today = _channels.partition(env, "backtest", move_card=False)
    for state, draws in ((ON, True), (ON, None), (OFF, False)):
        assert _partition(env, "backtest", state=state, draws=draws) == today, (state, draws)


def test_a_no_card_compare_keeps_every_fact_and_its_own_left_out():
    env = _structured("backtest_compare")
    env["left_out"] = {"line": "Three runs or more leave some fields out.", "fields": {"x": "y"}}
    today, _ = _partition(env, "comparison", state=ON, draws=True)
    got, _card = _partition(env, "comparison", state=ON, draws=False)
    assert _size(got) < _size(today)
    left = got["left_out"]
    assert left["fields"]["x"] == "y" and left["line"].startswith("Three runs or more")
    assert _channels.NO_CARD_LEFT_OUT_LINE in left["line"] and "render" in left["fields"]
    kept = _facts({k: v for k, v in got.items() if k != "left_out"})
    for block in ("metrics_raw_a", "metrics_raw_b"):
        assert _facts(env[block]) <= kept, block
    assert got["spec_diffs"] == env["spec_diffs"]  # the card's two-run diff is spec_diffs[1]


def test_unrestated_keeps_a_member_with_any_fact_said_nowhere_else():
    block = {"said": {"a": 1.5, "b": "x"}, "unsaid": {"a": 1.5, "c": 7}, "none": None}
    assert _channels.unrestated(block, {"m": [1.5, "x"]}) == {"unsaid": {"a": 1.5, "c": 7}}
    assert (
        _channels.unrestated({"said": -2.0}, {"m": 2.0}) is None
    )  # a signed drawdown is the same fact
    assert _channels.unrestated([{"a": 1}, {"a": 2}], {"m": 1}) == [None, {"a": 2}]


# ── L2-31: a data page for a client that draws no card (C2's arms drive the page; this one the partition) ──────────


def test_a_no_card_data_page_keeps_its_rows_and_a_card_client_keeps_todays():
    page = {
        "data": [{"result": "r", "lookback": 5, "sharpe": 1.0, "status": "computed", "words": "w"}],
        "view": {"kind": "study", "size": "view", "markdown": "m"},
    }
    with _toolsets.level1_context(ON), _toolsets.client_cards_context(False):
        got, card = _channels.partition(page, "study", move_card=True)
    assert got["data"] and "data" not in card
    with _toolsets.level1_context(ON), _toolsets.client_cards_context(True):
        carded, card = _channels.partition(page, "study", move_card=True)
    assert "data" not in carded and card["data"] == page["data"]


# ── I-1: the joined conditions line, the backtest and strategy text lines ────────────────────────────────────────


def test_the_conditions_line_joins_its_words_and_first_trading_day():
    env = {
        "conditions": {
            "words": "Ran 365 days on 10 coins.",
            "first_trading_day_line": "Trading starts Mar 2.",
        },
        "view": {"markdown": "m"},
    }
    assert _channels.level1_lines(env, "backtest")[0] == (
        "conditions: Ran 365 days on 10 coins. Trading starts Mar 2."
    )
    # control: a block with only its `line` (an older SDK's join) reads as before
    env["conditions"] = {"line": "Ran 365 days on 10 coins. Trading starts Mar 2."}
    assert _channels.level1_lines(env, "backtest")[0] == (
        "conditions: Ran 365 days on 10 coins. Trading starts Mar 2."
    )


def test_the_new_keys_have_homes_and_text_lines():
    backtest = {"more", "funding_words", "activity", "settings", "left_out"}
    assert backtest <= _channels.CHANNEL_MAP["backtest"].level1_structured
    assert "more" in _channels.CHANNEL_MAP["comparison"].level1_structured
    strategy = {"contracts", "next_call", "declarations_absent", "built_from_note", "settings"}
    assert strategy <= _channels.CHANNEL_MAP["strategy"].level1_structured
    said = {key for key, *_ in _channels.LEVEL1_TEXT_LINES["strategy"]}
    assert strategy <= said
    # Q-11068: `part`, a chart or output read's part with no results (its words lead the study's text block).
    study = {
        "tried",
        "config_set",
        "versions_tried_by_family",
        "no_data",
        "applied",
        "document",
        "part",
    }
    assert study == _channels.CHANNEL_MAP["study"].level1_structured


def test_a_study_read_with_its_tried_block_logs_no_missing_home(caplog):
    env = {
        "study": {"study_id": "stu_x"},
        "tried": {"words": "3 tried"},
        "view": {"kind": "study", "size": "view"},
    }
    with _toolsets.level1_context(ON):
        _channels.partition(env, "study", move_card=True)
    assert "has no declared home" not in caplog.text


def test_a_plans_document_is_never_moved_by_the_bound():
    document = "x" * 20_000
    env = {
        "plan_id": "pln_x",
        "document": document,
        "words": {"line": "w"},
        "view": {"kind": "study", "size": "receipt"},
    }
    with _toolsets.level1_context(ON):
        got, card = _channels.partition(env, "study", move_card=True)
    assert got["document"] == document and got["words"] == {"line": "w"} and "words" not in card


# ── W11: a plan asked for with show_source carries its document in the structured answer (level 1) ───────────────


def test_show_source_serves_the_document_in_structured_content_with_level1_on():
    from keel.tools.outcomes.research_plan import plan_result

    env = {"plan_id": "pln_x", "source": 'Study(title="T")', "steps": [], "issues": []}
    with _toolsets.level1_context(ON):
        on = plan_result(env, show_source=True).to_envelope()
        plain = plan_result(env, show_source=False).to_envelope()
    off = plan_result(env, show_source=True).to_envelope()
    assert on["document"] == 'Study(title="T")'
    assert "document" not in plain and "document" not in off  # controls: not asked, level 1 off


# ── I-2: a refusal keeps the allowed list keel-api served ────────────────────────────────────────────────────────


def test_a_refusal_keeps_keel_apis_allowed_list():
    from keel.errors import refusal_shape

    names = ["costs", "report", "pick_day"]
    envelope = {"code": "RECORD_UNKNOWN_FIELD", "message": "m", "detail": {"allowed": names}}
    with _toolsets.level1_context(ON):
        shaped = refusal_shape(envelope)
        own = refusal_shape({**envelope, "allowed": {"plan": "trader"}})
        bare = refusal_shape({"code": "RECORD_UNKNOWN_FIELD", "message": "m"})
    assert shaped["allowed"] == names
    assert own["allowed"] == {"plan": "trader"}  # control: the envelope's own is kept, as before
    assert bare["allowed"] is None  # control: nothing to keep


# ── L2-49: what a strategy or backtest link's page is, every account ─────────────────────────────────────────────


def test_a_strategy_and_a_backtest_share_say_their_page_is_a_snapshot(monkeypatch):
    from keel.tools.outcomes import share_create

    def no_read(*_a, **_k):
        raise AssertionError("the level 1 switch was read")

    monkeypatch.setattr(_toolsets, "level1_state", no_read)
    monkeypatch.setattr(_toolsets, "level1_on", no_read)
    # The snapshot line reads no switch; the answer's page does (level 3 item 6: /share-links with level 1
    # `shares`), driven in test_s2_shares_screens_level1, so it is stubbed here.
    monkeypatch.setattr(
        share_create, "share_hero_url", lambda target_type, target_id, ctx: "https://app.test/x"
    )

    class Client:
        def post(self, path, json=None, **params):
            if "/strategies/" in path:
                return {"share_id": "s" * 22, "share_type": "strategy", "commit_id": "cmt_1",
                        "backtest_run_id": "btr_1"}  # fmt: skip
            return {"share_id": "b" * 22, "share_type": "backtest", "backtest_run_id": "btr_2"}

    strategy = share_create._handler(
        {"target_id": "str_01hzzzzzzzzzzzzzzzzzzzzzzz"}, ToolContext(api_client=Client())
    ).to_envelope()
    backtest = share_create._handler(
        {"target_id": "btr_01hzzzzzzzzzzzzzzzzzzzzzzz"}, ToolContext(api_client=Client())
    ).to_envelope()
    assert strategy["snapshot_line"] == (
        "The page is a snapshot of the version saved now (commit cmt_1) and its latest backtest btr_1; "
        "it does not change, and a link cannot be edited."
    )
    assert "btr_2 as it ran" in backtest["snapshot_line"]
    assert (
        share_create.snapshot_line("paper", {}, "dep_x") is None
    )  # control: a paper page follows its run


# ── The hosted backtest run's wait (the coordinator's ruling beside L2-81) ───────────────────────────────────────


def test_the_backtest_run_waits_50s_on_the_hosted_connector_and_as_before_elsewhere(monkeypatch):
    import keel.hosting
    from keel.tools.outcomes.backtest_run import run_wait_s

    monkeypatch.setattr(keel.hosting, "is_hosted", lambda: True)
    assert run_wait_s(ToolContext()) == 50.0
    assert run_wait_s(ToolContext(is_tty=True)) == 300.0
    monkeypatch.setattr(keel.hosting, "is_hosted", lambda: False)
    assert run_wait_s(ToolContext()) == 90.0


# ── J09: an id with a version pinned on it ───────────────────────────────────────────────────────────────────────


def test_a_pinned_id_is_refused_with_the_form_that_works_with_level1_on():
    from keel.tools.outcomes._declared_choices import choice_violation

    tool = OUTCOMES["keel_strategy_get"]
    sid = "str_01hzzzzzzzzzzzzzzzzzzzzzzz"
    with _toolsets.level1_context(ON):
        refusal = choice_violation(tool, {"strategy_id": f"{sid}@4"})
    assert refusal is not None and refusal.input == {"strategy_id": sid, "version": "4"}
    assert "version 4" in str(refusal)
    today = choice_violation(tool, {"strategy_id": f"{sid}@4"})
    assert today is not None and today.input == {
        "strategy_id": f"{sid}@4"
    }  # control: off, today's refusal


# ── L2-90's pair: a compose save carries the version's settings ──────────────────────────────────────────────────


def test_a_saved_version_reads_its_settings_once_with_level1_and_research(monkeypatch):
    from keel.tools.outcomes import strategy_compose

    seen = []

    def block(client, subject):
        seen.append(subject)
        return {"lines": ["pipeline.step[0].period = 20 (ROC period)"], "shown": 1, "total": 1}

    monkeypatch.setattr("keel.tools.outcomes._settings_view.settings_block", block)
    sid = "str_01hzzzzzzzzzzzzzzzzzzzzzzz"
    with _toolsets.level1_context(ON), _toolsets.research_served_context(True):
        got = strategy_compose._saved_settings(object(), sid, 3)
    assert got["total"] == 1 and seen == [f'Strategy("{sid}@3")']
    with _toolsets.level1_context(OFF):
        assert strategy_compose._saved_settings(object(), sid, 3) is None  # control: off, no read
    assert seen == [f'Strategy("{sid}@3")']


def test_a_copy_of_a_dict_is_not_moved_by_the_partition():
    """Non-vacuity of the partition arms above: the envelope handed in is never changed."""
    env = _structured("backtest_run")
    before = copy.deepcopy(env)
    _partition(env, "backtest", state=ON, draws=False)
    assert env == before


# ── G6's guard: a chat tool name that is also a served doc topic is a pointer, not a tool ────────────────────────


def test_a_served_topic_named_like_a_chat_tool_is_not_a_tool_mention():
    """``composition_patterns`` is the in-app chat's composition query AND the DSL lane's K5 topic, served by
    ``keel_help``. G6 (served text names only listed tools) read every pointer to the topic as a tool. SEED: drop the
    ``- SERVED_DOC_TOPICS`` in ``tool_name_hits`` -> the first assert reds. Control: another chat tool name (one
    that is no served topic) still counts, so the guard is not blinded."""
    from tests._surface_fixtures import SERVED_DOC_TOPICS, chat_tool_names, tool_name_hits

    assert (
        "composition_patterns" in chat_tool_names() and "composition_patterns" in SERVED_DOC_TOPICS
    )
    listed = frozenset({"keel_help"})
    assert tool_name_hits('read `keel_help(topic="composition_patterns")`', listed) == []
    other = sorted(chat_tool_names() - SERVED_DOC_TOPICS)
    assert other  # not vacuous
    assert tool_name_hits(f"call `{other[0]}` next", listed) == [other[0]]
