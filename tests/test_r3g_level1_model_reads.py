"""What the model reads for every new level 1 answer key (quant-direction-and-plans round 3, lane R3-G, the plan's D8).

The rule (``orchestration/buildplan/tool-lane-brief.md``; tool spec T16): a new field on an existing answer is served
in the answer the model reads, never only in a card's side block, and only when level 1 is on. With level 1 off the
listed surface and outputs are today's bytes (``tests/test_listed_outputs_head.py``, its fixtures unchanged).

The keys are the "for D8" rows of ``handoffs/D2.md``, ``D4.md``, ``D6.md``, ``C6b.md`` and ``S2.md``; the checklist
is ``handoffs/R3-G.md``. Every arm builds no network request (the suite's airlock).
"""

from __future__ import annotations

import jsonschema
import pytest
from keel.tools.outcomes import _bootstrap, _toolsets
from keel.tools.outcomes._channels import (
    CHANNEL_MAP,
    ERROR_FIELDS,
    LEVEL1_ERROR_FIELDS,
    partition,
    unassigned_paths,
)
from keel.tools.outcomes._output_schemas import (
    KIND_SCHEMAS,
    LEVEL1_KIND_SCHEMAS,
    LISTED_OUTPUT_OMISSIONS,
    OUTPUT_SCHEMAS,
    output_schema_for,
)


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset({"series", "comparable", "measures"}))
NEW = _toolsets.Level1State(
    on=True, capabilities=frozenset({"series", "comparable"}), hosted_definitions="new"
)

#: handoffs/D4.md, "for lane D8": `_BACKTEST.structured`.
D4_BACKTEST = {
    "conditions",
    "volatility",
    "by_source",
    "measures",
    "tried",
    "series",
    "totals",
    "level1_not_read",
    "applied",
    "applied_line",
    "variation",
    "view.counts_line",
}
#: handoffs/D4.md and C6b.md, "for lane D8": `_COMPARISON.structured`.
D4_C6B_COMPARISON = {
    "comparable",
    "lined_up",
    "by_source_by_run",
    "tried",
    "level1_not_read",
    "mode",
    "together",
    "lines",
}
#: handoffs/D2.md, "for lane D8": the refusal shape beside the error set.
D2_ERROR = {"cause", "refused", "allowed", "next_call"}
#: handoffs/S2.md (optional): the screen's rows by page and the meter.
S2_SCREENER = {"rows", "meter"}


def _top(paths) -> set[str]:
    return {p.split(".")[0].removesuffix("[]") for p in paths}


# ── The channel rows ────────────────────────────────────────────────────────────────────────────────────────────


def test_every_for_d8_row_has_the_models_home():
    """Each key the handoffs name is a level 1 structured row of its kind (or the refusal shape's set), never a card
    or drop row, and today's sets do not carry it (they are the published schema, held off)."""
    rows = {
        "backtest": D4_BACKTEST,
        "comparison": D4_C6B_COMPARISON,
        "screener": S2_SCREENER,
    }
    assert sum(len(keys) for keys in rows.values()) == 22  # non-vacuity: every row counted
    for kind, keys in rows.items():
        spec = CHANNEL_MAP[kind]
        assert keys <= spec.level1_structured, (kind, sorted(keys - spec.level1_structured))
        assert not (spec.level1_structured & (spec.card | spec.drop)), kind
        assert not (spec.level1_structured & spec.structured), kind
    assert LEVEL1_ERROR_FIELDS == D2_ERROR
    assert not (LEVEL1_ERROR_FIELDS & ERROR_FIELDS)
    for kind, spec in CHANNEL_MAP.items():
        assert not (LEVEL1_ERROR_FIELDS & (spec.card | spec.drop)), kind


def _level1_backtest_envelope() -> dict:
    return {
        "run_id": "btr_a",
        "status": "completed",
        "curve": [[1, 2]],
        "view": {
            "kind": "backtest",
            "status": "completed",
            "markdown": "**run**",
            "tiles": [],
            "counts_line": "Counts are trades.",
        },
        "conditions": {"words": "Ran 365 days on 10 coins.", "days": {"count": 365}},
        "volatility": {"volatility": {"value": 0.4, "measure": "vol.daily.v1"}},
        "by_source": {"line": "Over 365 days: P&L +$1.00.", "whole": {"pnl": 1.0}},
        "measures": {"ids": {"sharpe": "sharpe.v1"}},
        "tried": {"sentence": "3 versions tried.", "ref": "str_a@2"},
        "series": {"days": [{"day": "2026-01-01", "equity": 1000.0}] * 3, "count": 3},
        "totals": {"line": "Over 30 days: P&L +$1.00.", "whole": {"pnl": 1.0}},
        "level1_not_read": ["volatility"],
        "applied": {"conditions_of": "btr_b"},
        "applied_line": "Ran on the conditions of btr_b.",
        "variation": {"description": "with BTC", "base": {"ref": "str_a@2"}},
    }


@pytest.mark.parametrize("move_card", [False, True])
def test_a_level1_run_keeps_every_new_key_in_the_models_answer(move_card):
    """Both probe states (prod moves the card rows): every level 1 key stays in ``structuredContent``, none reaches
    the card, and G1 finds no undeclared key. The card row in the same envelope (``curve``) still moves, so the move
    ran (non-vacuity)."""
    envelope = _level1_backtest_envelope()
    structured, card = partition(envelope, "backtest", move_card=move_card)
    for key in _top(D4_BACKTEST) - {"view"}:
        assert structured[key] == envelope[key], key
        assert key not in card, key
    assert structured["view"]["counts_line"] == "Counts are trades."
    assert ("curve" in card) is move_card
    assert unassigned_paths(envelope, "backtest") == []


def test_a_level1_comparison_keeps_every_new_key_in_the_models_answer():
    envelope = {
        "view": {"kind": "comparison", "runs": [], "rows": [], "markdown": "x"},
        "comparable": {"lines": ["btr_b against btr_a: comparable."], "verdicts": []},
        "lined_up": [{"baseline": "btr_a", "other": "btr_b"}],
        "by_source_by_run": [{"backtest_id": "btr_a", "line": "P&L +$1.00."}],
        "tried": [{"sentence": "2 versions tried."}],
        "level1_not_read": ["comparable"],
    }
    together = {
        "mode": "together",
        "together": {"tables": {"set.daily": [[1]]}},
        "lines": ["Two books together."],
        "summary_text": "Two books together.",
    }
    for env in (envelope, together):
        structured, card = partition(env, "comparison", move_card=True)
        assert unassigned_paths(env, "comparison") == []
        for key in set(env) - {"view", "summary_text"}:
            assert structured[key] == env[key] and key not in card, key


def test_a_level1_refusal_carries_only_declared_fields(monkeypatch):
    """A real refusal built with level 1 on (``KeelError.to_envelope`` → ``refusal_shape``) carries the shape's
    fields, and every field it carries is declared. Non-vacuity: ``cause`` is there."""
    from keel.errors import KeelError

    with _toolsets.level1_context(ON):
        envelope = KeelError(
            "Nothing was run.", error_code="usage_error", exit_code=2
        ).to_envelope()
    assert "cause" in envelope
    assert set(envelope) <= ERROR_FIELDS | LEVEL1_ERROR_FIELDS, sorted(
        set(envelope) - ERROR_FIELDS - LEVEL1_ERROR_FIELDS
    )


# ── The output schemas ──────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("kind", sorted(KIND_SCHEMAS))
def test_each_level1_schema_is_its_level1_structured_home(kind):
    """The level 1 variant declares, at the top level, exactly today's home plus the kind's level 1 rows and the
    refusal shape (the rule ``test_channel_schemas`` holds for today's schema)."""
    spec = CHANNEL_MAP[kind]
    declared = set(LEVEL1_KIND_SCHEMAS[kind]["properties"])
    expected = _top(spec.structured | spec.level1_structured) | ERROR_FIELDS | LEVEL1_ERROR_FIELDS
    assert declared == expected, {
        "schema only": sorted(declared - expected),
        "table only": sorted(expected - declared),
    }
    # Today's schema is untouched by the variant (it is the published, reviewed one).
    assert not (set(KIND_SCHEMAS[kind]["properties"]) & LEVEL1_ERROR_FIELDS - _top(spec.structured))


def test_a_level1_run_validates_against_its_level1_schema():
    schema = LEVEL1_KIND_SCHEMAS["backtest"]
    jsonschema.validate(_level1_backtest_envelope(), schema)
    assert schema["properties"]["view"]["properties"]["counts_line"] == {"type": "string"}
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**_level1_backtest_envelope(), "applied_line": 3}, schema)


def test_off_every_output_schema_is_todays_object(monkeypatch):
    """Level 1 off (the suite's pinned caller), full profile: every view tool's schema is today's, the same object."""
    monkeypatch.delenv(_toolsets.SERVER_PROFILE_ENV, raising=False)
    assert len(OUTPUT_SCHEMAS) >= 20
    for name, schema in OUTPUT_SCHEMAS.items():
        if name == "keel_account_status":
            continue  # published only under the non-view probe arm
        assert output_schema_for(name) is schema, name


def test_on_a_local_caller_reads_the_level1_schema(monkeypatch):
    monkeypatch.delenv(_toolsets.SERVER_PROFILE_ENV, raising=False)
    with _toolsets.level1_context(ON):
        summarize = output_schema_for("keel_backtest_summarize")
        compare = output_schema_for("keel_backtest_compare")
        screen = output_schema_for("keel_screener_view")
    assert summarize is LEVEL1_KIND_SCHEMAS["backtest"]
    assert {"conditions", "series", "cause", "next_call"} <= set(summarize["properties"])
    assert {"comparable", "together", "cause"} <= set(compare["properties"])
    assert {"rows", "meter"} <= set(screen["properties"])


def test_listed_the_schema_never_moves(monkeypatch):
    """The hosted (listed) profile keeps today's listed output schema for every caller, ``"new"`` included: the
    variant would move every reviewed view tool's definition for keys an open schema already admits (QD-86). The keys
    still reach the model (the arms above). Control: the same call on the full profile does move."""
    monkeypatch.setenv(_toolsets.SERVER_PROFILE_ENV, "listed")
    today = output_schema_for("keel_backtest_summarize")
    for state in (ON, NEW):
        with _toolsets.level1_context(state):
            assert output_schema_for("keel_backtest_summarize") == today
    assert "cause" not in today["properties"] and "conditions" not in today["properties"]
    assert not (LISTED_OUTPUT_OMISSIONS["backtest"] & set(today["properties"]))
    monkeypatch.delenv(_toolsets.SERVER_PROFILE_ENV)
    with _toolsets.level1_context(NEW):
        assert "conditions" in output_schema_for("keel_backtest_summarize")["properties"]


# ── The hosted allow-lists (_listed_projection) ─────────────────────────────────────────────────────────────────

BOOKS_ON = _toolsets.Level1State(on=True, capabilities=frozenset({"books_events", "books_return"}))

#: lane K's all-books row as level 1 serves it (handoffs/K.md §2), with an internal id the allow-list must drop.
_BOOK_ROW = {
    "deployment_id": "dep_r",
    "name": "Trend",
    "total_pnl": 0.0,
    "account_id": "acct_internal",
    "book_return": {
        "starting_capital": 1000.0,
        "account_value": 964.0,
        "pnl_including_open": -36.0,
        "return_pct_including_open": -3.6,
        "realized_pnl": 0.0,
        "as_of": "2026-12-14T12:00:00+00:00",
    },
}


def test_off_the_listed_deployment_row_is_heads():
    from keel.tools.outcomes._listed_projection import (
        LISTED_DEPLOYMENT_FIELDS,
        LISTED_PAPER_DEPLOYMENT_FIELDS,
        listed_deployment_fields,
    )

    assert listed_deployment_fields(paper=False) == LISTED_DEPLOYMENT_FIELDS
    assert listed_deployment_fields(paper=True) == (
        LISTED_DEPLOYMENT_FIELDS + LISTED_PAPER_DEPLOYMENT_FIELDS
    )
    assert "book_return" not in LISTED_DEPLOYMENT_FIELDS


@pytest.mark.parametrize("state", [BOOKS_ON, ON], ids=["books_return listed", "not listed"])
def test_listed_the_all_books_row_keeps_its_return_only_with_the_capability(state):
    """Lane K's ``book_return`` survives the listed allow-list exactly when level 1 is on with ``books_return``
    (the only state in which ``keel_live_monitor`` asks for it); the internal id still goes. Control: the same row,
    level 1 on without the capability, loses it as today."""
    from keel.tools.outcomes._listed_projection import listed_live_data

    summary = {"capital_class": "real", "included": ["book_return"], "deployments": [_BOOK_ROW]}
    with _toolsets.level1_context(state):
        out = listed_live_data("portfolio", summary, paper=False)
    row = out["deployments"][0]
    assert "account_id" not in row and row["deployment_id"] == "dep_r"
    assert out["included"] == ["book_return"]
    assert ("book_return" in row) is state.supports("books_return")
    if "book_return" in row:
        assert row["book_return"] == _BOOK_ROW["book_return"]


class _Recorder:
    """A ``KeelClient`` stand-in answering from a route table; an unknown route fails the test."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def get(self, path, *, headers=None, **params):
        self.calls.append(("GET", path, dict(params)))
        if ("GET", path) not in self.routes:
            raise AssertionError(f"unexpected GET {path}")
        answer = self.routes[("GET", path)]
        return answer() if callable(answer) else answer


def _listed_portfolio(monkeypatch, state, summary=None):
    from keel.tools.outcomes import OUTCOMES
    from keel.tools.outcomes._base import ToolContext

    monkeypatch.setenv(_toolsets.SERVER_PROFILE_ENV, "listed")
    if summary is None:
        summary = {"capital_class": "real", "included": ["book_return"], "deployments": [_BOOK_ROW]}
    client = _Recorder({("GET", "/v1/deployments/portfolio/summary"): summary})
    ctx = ToolContext(api_client=client, app_url="https://app.usekeel.io")
    with _toolsets.level1_context(state):
        env = OUTCOMES["keel_live_monitor"].handler({}, ctx).to_envelope()
    return env, client


def test_listed_the_monitor_serves_each_books_return(monkeypatch):
    """The real ``keel_live_monitor`` handler on the listed profile, level 1 on with ``books_return``: it asks for
    the return and the row the model reads carries it. Before lane D8 the allow-list dropped it."""
    env, client = _listed_portfolio(monkeypatch, BOOKS_ON)
    assert client.calls == [
        (
            "GET",
            "/v1/deployments/portfolio/summary",
            {"capital_class": "real", "include": "book_return"},
        )
    ]
    row = env["data"]["deployments"][0]
    assert row["book_return"]["return_pct_including_open"] == -3.6
    assert "account_id" not in row


def test_listed_the_monitor_says_what_total_pnl_means(monkeypatch):
    """Lane D8's ruling on handoffs/D6.md §4: with each row's ``book_return`` served on listed, the sentence that
    ``total_pnl`` is realised only is served there too (the model reads both side by side)."""
    env, _ = _listed_portfolio(monkeypatch, BOOKS_ON)
    assert env["total_pnl_means"].startswith("`total_pnl` on each row is realised profit")
    # Control: level 1 off on listed, no ask, today's answer (no echo) and no sentence.
    today = {"capital_class": "real", "deployments": [{"deployment_id": "dep_r", "total_pnl": 0.0}]}
    env, client = _listed_portfolio(monkeypatch, _toolsets.LEVEL1_OFF, today)
    assert "total_pnl_means" not in env and client.calls[0][2] == {"capital_class": "real"}


# ── The text block (claude.ai's only channel) ───────────────────────────────────────────────────────────────────

_PAYLOADS = __import__("pathlib").Path(__file__).parent / "fixtures" / "payloads"


def test_every_level1_key_with_a_view_has_a_text_line():
    """A level 1 key of a view answer is either a line of the text block or already in ``view.markdown``
    (``view.counts_line``). The read together (``mode``, ``together``, ``lines``) carries no view: its text block is
    the whole structured answer as JSON, so the model reads it there."""
    from keel.tools.outcomes._channels import LEVEL1_TEXT_LINES

    together = {"mode", "together", "lines"}
    for kind in ("backtest", "comparison"):
        keyed = {key for key, _label, _covered in LEVEL1_TEXT_LINES[kind]}
        top = _top(CHANNEL_MAP[kind].level1_structured) - {"view"} - together
        assert top and top == keyed, (kind, sorted(top ^ keyed))


def test_a_level1_run_says_each_new_key_in_the_text():
    from keel.tools.outcomes._channels import level1_lines

    lines = level1_lines(_level1_backtest_envelope(), "backtest")
    assert lines[:5] == [
        "applied: Ran on the conditions of btr_b.",
        "conditions: Ran 365 days on 10 coins.",
        "tried: 3 versions tried.",
        "by source: Over 365 days: P&L +$1.00.",
        "totals: Over 30 days: P&L +$1.00.",
    ]
    labels = [line.split(":", 1)[0] for line in lines]
    assert labels[5:] == ["volatility", "measures", "not read", "series"]
    assert lines[-1].startswith('series: {"days":[{"day":"2026-01-01","equity":1000.0}')
    assert "not read: volatility" in lines
    # Without the words line, the echo itself is said.
    bare = {**_level1_backtest_envelope(), "applied_line": None}
    assert 'applied: {"conditions_of":"btr_b"}' in level1_lines(bare, "backtest")


def test_a_level1_comparison_says_each_new_key_in_the_text():
    from keel.tools.outcomes._channels import level1_lines

    envelope = {
        "view": {"kind": "comparison", "markdown": "x"},
        "comparable": {"lines": ["btr_b against btr_a: comparable."], "verdicts": [{}]},
        "by_source_by_run": [
            {"backtest_id": "btr_a", "line": "P&L +$1.00."},
            {"backtest_id": "btr_b", "line": "not read"},
        ],
        "tried": [{"sentence": "2 versions tried."}, {"sentence": "1 version tried."}],
    }
    assert level1_lines(envelope, "comparison") == [
        "comparable: btr_b against btr_a: comparable.",
        "by source: btr_a: P&L +$1.00.; btr_b: not read",
        "tried: 2 versions tried.; 1 version tried.",
    ]


@pytest.mark.parametrize(
    "payload, kind", [("backtest_summarize", "backtest"), ("backtest_compare", "comparison")]
)
def test_off_a_recorded_answer_gains_no_line(payload, kind):
    """Level 1 off: a real recorded hosted answer (``fixtures/payloads``) yields no level 1 line, so its text block is
    today's. Non-vacuity: the recorded answer carries a view and many keys."""
    import json

    from keel.tools.outcomes._channels import level1_lines

    envelope = json.loads((_PAYLOADS / f"{payload}.json").read_text())["structuredContent"]
    assert "view" in envelope and len(envelope) >= 8
    assert level1_lines(envelope, kind) == []
    assert (
        level1_lines({"code": "usage_error", "message": "m", "suggested_next_action": {}}, kind)
        == []
    )


def test_the_view_text_block_carries_the_level1_lines():
    """claude.ai's model reads only the text block: with the hook, a level 1 run's text says its conditions and the
    rest after the catalogue lines. Control: the recorded level-1-off answer's text is unchanged by the hook (its
    ``level1_lines`` are empty, ``test_off_a_recorded_answer_gains_no_line``)."""
    import json

    from keel.tools.outcomes._mcp_adapter import view_tool_result

    result = view_tool_result(json.dumps(_level1_backtest_envelope()), "keel_backtest_summarize")
    text = result.content[0].text
    assert "conditions: Ran 365 days on 10 coins." in text
    assert "series: {" in text
