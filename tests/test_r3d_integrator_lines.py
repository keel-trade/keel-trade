"""Round 3d's integrator lines in the SDK (lane A's 3D-2, 3D-16 and 3D-9 halves; lane B's 3D-15 and 3D-17 cards).

Source: ``projects/fable/quant-direction-and-plans/orchestration/buildplan/handoffs/R3d-A.md`` §2 and ``R3d-B.md``
("Lines for others"). Each arm was seen red with its change reversed by edit.
"""

from __future__ import annotations

from keel.tools.outcomes import _bootstrap, _toolsets


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES)
OFF = _toolsets.LEVEL1_OFF

_RECORD = {
    "record": {"coverage": {"coins": {"in_run": [f"C{n}" for n in range(19)]}}},
    "words": "20 coins named, 19 with data in this window (PONS has none).",
}
_GAP = {
    "named": 20,
    "with_data": 19,
    "no_data": ["PONS"],
    "line": "20 coins named, 19 with data in this window (PONS has none).",
}


# ── 3D-2: conditions.coins carries the record route's named and no-data coins ──


def test_conditions_coins_carry_the_listed_coins_with_no_data() -> None:
    from keel.tools.outcomes._backtest_view import conditions_block

    block = conditions_block({**_RECORD, "coins": _GAP})
    assert block["coins"]["count"] == 19 and block["coins"]["named"] == 20
    assert block["coins"]["no_data"] == ["PONS"] and "PONS has none" in block["coins"]["line"]


def test_control_a_record_with_every_coin_run_keeps_todays_coins_block() -> None:
    """Not vacuous: the route serves no ``coins`` when every listed coin ran (and with level 1 off)."""
    from keel.tools.outcomes._backtest_view import conditions_block

    block = conditions_block(_RECORD)
    assert block["coins"] == {"count": 19, "names": [f"C{n}" for n in range(19)]}


# ── 3D-16: the applied line says both pick days, and the call is the next call ──


def _variation_submission(*, words: bool) -> dict:
    echo = {
        "status": "left_out",
        "why": "a variation's pick day is its own: its pick_day, or the coins its save would hold",
    }
    if words:
        echo.update(
            this_run="2025-09-01T00:00:00Z",
            source="2025-04-22T00:00:00Z",
            words=(
                "This run's coins were picked on 2025-09-01; btr_src's on 2025-04-22. A compare with btr_src will"
                " need its pick day: the same run with pick_day 2025-04-22."
            ),
            by={
                "tool": "keel_backtest_run",
                "input": {"strategy_id": "str_x", "commit_id": "cmt_x", "pick_day": "2025-04-22"},
                "method": "POST",
                "path": "/v1/backtests/variations",
                "body": {"pick_day": "2025-04-22"},
            },
        )
    return {
        "applied": {
            "conditions_of": {
                "source": "btr_src",
                "groups": {"period": {"status": "copied"}, "pick_day": echo},
            }
        }
    }


def test_a_variation_on_another_runs_conditions_names_both_pick_days_and_offers_the_call() -> None:
    from keel.tools.outcomes.backtest_run import _applied_fields

    out = _applied_fields(_variation_submission(words=True), conditions=True, varied=False)
    assert out["applied_line"].startswith(
        "On the conditions of btr_src: period copied; pick day left out. This run's coins were picked on"
    )
    assert out["applied_line"].endswith("the same run with pick_day 2025-04-22.")
    assert out["next_call"]["tool"] == "keel_backtest_run"
    assert out["next_call"]["args"]["pick_day"] == "2025-04-22"
    assert "btr_src" in out["next_call"]["reason"]


def test_control_an_echo_without_the_words_reads_as_before() -> None:
    """Not vacuous: an echo with no words (level 1 off, or the same day) prints today's line and no call."""
    from keel.tools.outcomes.backtest_run import _applied_fields

    out = _applied_fields(_variation_submission(words=False), conditions=True, varied=False)
    assert out["applied_line"] == "On the conditions of btr_src: period copied; pick day left out."
    assert "next_call" not in out


# ── 3D-9: a repeated variation run says variation ──────────────────────────


def test_a_repeated_variation_run_says_this_variation() -> None:
    from keel.tools.outcomes.backtest_run import repeat_fields

    sub = {"repeat_of": {"ref": "btr_first", "at": "2026-12-01"}, "variation": {"ref": "str_x@2{a=1}"}}
    with _toolsets.level1_context(ON):
        varied = repeat_fields(sub)["repeat_of"]["line"]
        plain = repeat_fields({"repeat_of": sub["repeat_of"]})["repeat_of"]["line"]
    assert varied.startswith("This variation already has a result on these conditions (btr_first).")
    assert plain.startswith("This version already has a result on these conditions (btr_first).")
    with _toolsets.level1_context(OFF):
        assert repeat_fields(sub) == {}


# ── 3D-15 and 3D-17: the record card says what the service says ────────────


def test_a_saved_preference_says_whether_keel_applies_it() -> None:
    from keel.tools.outcomes.record import where_of

    words = "Keel keeps the period preference and does not apply it to runs or plans yet. Applied to runs …"
    said = where_of({"kind": "preference", "prefers": {"name": "period", "applied_words": words}})
    assert said == f"Saved on the account as the period preference; earlier versions stay. {words}"


def test_a_terms_record_prints_each_bar_in_words() -> None:
    from keel.tools.outcomes.record import where_of

    bars = ["drawdown.book.daily: a fall of at most 0.2%. If you meant 20%, the bar is 20.", "sharpe: at least 1."]
    said = where_of(
        {"kind": "terms", "about": {"ref": "str_x@2", "kind": "version"}, "terms": {"bar_words": bars}}
    )
    assert said.split("\n") == ["Saved on str_x@2 (version).", *bars]


def test_control_records_without_the_words_read_as_before() -> None:
    """Not vacuous: a record the service served without the new words prints today's sentence."""
    from keel.tools.outcomes.record import where_of

    assert (
        where_of({"kind": "preference", "prefers": {"name": "period"}})
        == "Saved on the account as the period preference; earlier versions stay."
    )
    assert (
        where_of({"kind": "terms", "about": {"ref": "str_x@2", "kind": "version"}, "terms": {}})
        == "Saved on str_x@2 (version)."
    )


# ── 3D-31 on plan and run: a pasted share link is its id there too ─────────

SHARE_ID = "AchkV3oct19eightOfTen01"


class _Stop(Exception):
    pass


class _FirstCall:
    """Records the first request and stops there: what matters is the body the link became."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def __getattr__(self, name):
        def call(path, *_a, **kw):
            self.calls.append((name, path, kw.get("json")))
            raise _Stop()

        return call


def _first_body(tool: str, share_id: str, state) -> dict:
    from keel.tools.outcomes import OUTCOMES
    from keel.tools.outcomes._base import ToolContext

    client = _FirstCall()
    try:
        with _toolsets.level1_context(state):
            OUTCOMES[tool].handler({"share_id": share_id}, ToolContext(api_client=client))
    except _Stop:
        pass
    assert client.calls, tool
    return client.calls[0][2]


def test_plan_and_run_read_a_pasted_share_link_as_its_id() -> None:
    """D's left-out (R3d-D §5): ``keel_research_plan`` and ``keel_research_run`` declare ``share_id`` at 23
    characters, so a pasted link was refused by its length there as on ``get`` before 3D-31."""
    link = f"https://staging-app.tailf4d598.ts.net/share/{SHARE_ID}?ref=AB12"
    for tool in ("keel_research_plan", "keel_research_run"):
        for state in (ON, OFF):
            assert _first_body(tool, link, state)["share_id"] == SHARE_ID, (tool, state.on)


def test_control_a_too_long_id_is_still_refused_on_plan_and_run() -> None:
    from keel.errors import ValidationError

    for tool in ("keel_research_plan", "keel_research_run"):
        try:
            _first_body(tool, SHARE_ID + "x" * 10, ON)
        except ValidationError as refused:
            assert "must be at most 23 characters" in str(refused)
        else:  # pragma: no cover
            raise AssertionError(f"{tool}: a 33-character id was not refused")


# ── I-1: a 403 that names no missing scope is not sent to a live-scope login ──


def _403(reasons: list[str]) -> object:
    import json

    from keel.errors import _translate_403

    return _translate_403(
        json.dumps({"detail": "Only the strategy owner can create share links.", "reasons": reasons})
    )


def test_a_403_naming_no_scope_says_the_servers_sentence_and_no_login() -> None:
    """b1 h-x-01 (3D-14's other half): an owner refusal read "Re-login with live scope", which fixes nothing."""
    with _toolsets.level1_context(ON):
        err = _403(["sharing:not_owner"])
    assert str(err).startswith("Only the strategy owner can create share links.")
    assert "live" not in (err.suggestion or "") and err.recovery_tool is None


def test_control_a_scope_refusal_and_level1_off_read_as_before() -> None:
    """Not vacuous: a refusal that names a missing scope keeps the login, and off every 403 reads as today."""
    with _toolsets.level1_context(ON):
        scoped = _403(["credential:scope_denied:runner.write"])
    with _toolsets.level1_context(OFF):
        off = _403(["sharing:not_owner"])
    assert "Re-login with live scope" in (scoped.suggestion or "")
    assert "Re-login with live scope" in (off.suggestion or "")


# ── I-2: a refusal of one wrong value carries that input's description only ──


def _refused_value(state) -> dict:
    from pydantic import BaseModel, ValidationError

    from keel.tools.outcomes import OUTCOMES
    from keel.tools.outcomes._mcp_adapter import _validation_error_envelope

    class Args(BaseModel):
        strategy_id: str

    try:
        Args(strategy_id=2)
    except ValidationError as raw:
        with _toolsets.level1_context(state):
            return _validation_error_envelope(OUTCOMES["keel_backtest_run"], raw)
    raise AssertionError("not refused")  # pragma: no cover


def test_a_wrong_value_refusal_describes_only_that_input() -> None:
    """b1 mcp-14-01, a2 h-67: ``compose(base=2)`` was refused with every input's description (4.7 to 9.8 KB)."""
    env = _refused_value(ON)
    assert list(env["example"]) == ["strategy_id"]
    assert env["code"] == "usage_error" and "strategy_id" in env["message"]


def test_control_off_the_refusal_describes_every_input() -> None:
    """Not vacuous: with level 1 off the example is today's, every input's description."""
    env = _refused_value(OFF)
    assert len(env["example"]) > 5 and "strategy_id" in env["example"]
