"""Q-11066: on the listed connector the STRUCTURED content names Keel's fee as its text does (D-12, the G4 commerce
scan; Q-10985).

Q-10985's lane FIXCI3 made the listed connector say "Keel's fee" for "Keel's builder fee" where the SDK RENDERS a line
(``_toolsets.served_fee_words``: a run's cost line, a paper book's fee line, a study's footing sentences in notes).
keel-api's own fields rode ``structuredContent`` (and the card's ``_meta``) as served, so the same words reached the
host's model unswapped beside the swapped line: a paper book's ``book.fees.test_is`` (``keel_live_monitor``) and a
Side by side read's ``facts.footing_words`` (``keel_research_get``). The adapter now passes every string VALUE of a
listed result through the same swap (``_listed_projection.listed_fee_strings``) once, where the result is shaped
(``_mcp_adapter.result_for_mode``), so no tool's data can carry the words past it.

Each arm drives the real hosted server (``create_server().call_tool`` with a bound caller, keel-api's HTTP stubbed by
respx: ``_surface_fixtures._call``, the G4 runtime arm's own harness) and reads everything the result carries, its
text blocks, ``structuredContent`` and ``_meta``, through the G4 strict reader (``sf.family_hits``).

RC-A's open question, measured: a run read's ``fee_makeup.words`` reaches the listed result only as the rendered
cost line, already in Keel's fee (``keel_backtest_summarize`` here; ``_run``, ``_watch`` and ``_compare`` the same), so
its arm was green before this fix too and stands as the guard for a later raw pass-through.

SEED (applied and reversed by exact edit, md5 equal, 2026-12-18): ``result_for_mode`` without the listed pass (the
tree before this fix) reds 8 of 13: the paper-book and Side by side arms, each on its G4 hits assertion ("builder fee"
in ``book.fees.test_is``, in ``facts.footing_words``), and all six mode arms. The run-read arm, the full-profile
control, the success check and the two unit arms stay green.

Non-vacuity: every call answers (no refusal stands in), each stubbed read carries "Keel's builder fee" in the field
the arm names, the full profile serves it there as written, and the listed profile still serves the field (swapped,
never dropped).
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Any

import pytest
from keel.tools.outcomes import _toolsets

from pipeline_engine.backtest_config import BUILDER_FEE, KEEL_FEE, fee_makeup
from tests import _surface_fixtures as sf


ON = _toolsets.Level1State(on=True, capabilities=frozenset({"books_events", "books_return"}))
TEST_IS = fee_makeup(0.00045)
STUDY_ID = "stu_chkv3000000000000000000000"
FIXTURES = Path(__file__).parent / "fixtures"


@contextmanager
def _env(name: str, value: str) -> Iterator[None]:
    saved = os.environ.get(name)
    os.environ[name] = value
    try:
        yield
    finally:
        if saved is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = saved


def _profile(listed: bool, *, paper: bool = False, research: bool = False):
    """The hosted listed connector (or the hosted full profile, the control) with level 1 on for the caller, the
    listed paper flag on for every host when ``paper``, and Research served when ``research``."""

    @contextmanager
    def env() -> Iterator[None]:
        with ExitStack() as stack:
            stack.enter_context(sf.listed_env() if listed else sf.full_hosted_env())
            if paper and listed:
                stack.enter_context(_env("KEEL_LISTED_PAPER_HOSTS", "all"))
            if research:
                stack.enter_context(_toolsets.research_served_context(True))
            stack.enter_context(_toolsets.level1_context(ON))
            yield

    return env


# ── keel_live_monitor on a paper book: the book read's `fees` block ─────────────────────────────────────────────────

PAPER_ROW = {
    "deployment_id": "dep_p",
    "strategy_id": "str_a",
    "status": "RUNNING",
    "deployed_at": "2026-11-13T00:00:00+00:00",
    "venue": {"code": "PAPER", "capital_class": "practice"},
}

BOOK_READ = {
    "deployment_id": "dep_p",
    "status": "RUNNING",
    "idle_pause": {"applies": False, "why": "not_running"},
    "gap": {
        "status": "tracking",
        "residual_bps": 0.0,
        "eval_count": 0,
        "is_day0": True,
        "measured": False,
    },
    # keel-api `book_events.fees_block`: the test's fee in the one owner's words (FEEWORDS, Q-10985).
    "fees": {
        "paper_bps": 7.5,
        "venue_bps": 4.5,
        "builder_bps": 3.0,
        "test": "btr_test",
        "test_bps": 4.5,
        "test_is": TEST_IS,
    },
}

EQUITY = {
    "baseline_value": 1000.0,
    "current_value": 964.0,
    "points": [
        {"timestamp": "2026-11-13T00:00:00+00:00", "equity": 1000.0, "twr_pct": 0.0},
        {"timestamp": "2026-12-14T00:00:00+00:00", "equity": 964.0, "twr_pct": -3.6},
    ],
}

MONITOR_ROUTES = {
    ("GET", "/v1/deployments/dep_p"): PAPER_ROW,
    ("GET", "/v1/deployments/dep_p/stats"): {},
    ("GET", "/v1/deployments/dep_p/equity"): EQUITY,
    ("GET", "/v1/deployments/dep_p/executions"): [],
    ("GET", "/v1/paper/dep_p/book"): BOOK_READ,
}


def _monitor(listed: bool) -> sf.Payload:
    return sf._call(
        "keel_live_monitor",
        {"deployment_id": "dep_p"},
        MONITOR_ROUTES,
        env=_profile(listed, paper=True),
    )


# ── keel_research_get on a Side by side read: the page's `facts.footing_words` ──────────────────────────────────────

FOOTING_WORDS = [
    "Fee: Momentum rotation v4 0.045%; Momentum rotation v4 backtest of Oct 18 0.09%.",
    # keel-api `page_facts.builder_fee_words`: why two fees differ, in the one owner's words.
    f"The fee of Momentum rotation v4 backtest of Oct 18 includes {BUILDER_FEE}, which paper and live add.",
]

SIDE_BY_SIDE = {
    "data": [
        {"result": "Momentum rotation v4", "metric": "fee", "value": "0.00045"},
        {"result": "Momentum rotation v4 backtest of Oct 18", "metric": "fee", "value": "0.0009"},
    ],
    "pagination": {"cursor": None, "has_more": False},
    "facts": {"rows_total": 2, "footing_words": FOOTING_WORDS},
}


def _research(listed: bool) -> sf.Payload:
    study = json.loads((FIXTURES / "research_server_shapes.json").read_text(encoding="utf-8"))[
        "study_done"
    ]
    return sf._call(
        "keel_research_get",
        {"study_id": STUDY_ID, "view": 4},
        {
            ("GET", f"/v1/research/studies/{STUDY_ID}"): study,
            ("GET", f"/v1/research/studies/{STUDY_ID}/versions/1/data"): SIDE_BY_SIDE,
        },
        env=_profile(listed, research=True),
    )


# ── keel_backtest_summarize: the run read's `fee_makeup.words` (RC-A left it open) ──────────────────────────────────


def _summarize(listed: bool) -> sf.Payload:
    return sf._call(
        "keel_backtest_summarize",
        {"backtest_id": "btr_guard"},
        {("GET", "/v1/backtests/btr_guard"): sf._DETAIL},
        env=_profile(listed),
    )


def _builder_fee_hits(payload: sf.Payload) -> list[str]:
    """The G4 strict reader's "builder fee" hits over every string the host receives: the text blocks and every
    string value of ``structuredContent`` (``Payload.strings``)."""
    return [
        f"{payload.tool}: {fam} {m!r}"
        for text in payload.strings()
        for fam, m in sf.family_hits(text, scope="strict")
        if "builder fee" in m.lower()
    ]


def _values_at(node: Any, key: str) -> list[Any]:
    """Every value stored under ``key`` anywhere in ``node``."""
    if isinstance(node, dict):
        here = [node[key]] if key in node else []
        return here + [v for item in node.values() for v in _values_at(item, key)]
    if isinstance(node, list):
        return [v for item in node for v in _values_at(item, key)]
    return []


@pytest.fixture(scope="module")
def payloads() -> dict[tuple[str, bool], sf.Payload]:
    from tests._paper_sdk import paper_sdk_release

    with paper_sdk_release():
        return {
            (name, listed): build(listed)
            for name, build in (
                ("monitor", _monitor),
                ("research", _research),
                ("summarize", _summarize),
            )
            for listed in (True, False)
        }


def test_every_payload_is_a_success(payloads):
    """Non-vacuity for the arms below: each call reached its handler and answered (no refusal stands in for it)."""
    assert len(payloads) == 6
    for key, payload in payloads.items():
        assert not payload.is_error, (key, payload.text[:400])
        assert payload.text.strip(), key


def test_listed_paper_book_fee_block_says_keels_fee(payloads):
    """``keel_live_monitor`` on a paper book: the raw book read rides the result, and its ``fees.test_is`` (keel-api
    ``book_events.fees_block``) names Keel's fee. Non-vacuity: the field is still served, swapped, never dropped."""
    payload = payloads[("monitor", True)]
    assert not _builder_fee_hits(payload), _builder_fee_hits(payload)
    assert _values_at(payload.structured, "test_is") == [TEST_IS.replace(BUILDER_FEE, KEEL_FEE)]
    assert KEEL_FEE in payload.text


def test_listed_side_by_side_footing_words_say_keels_fee(payloads):
    """``keel_research_get`` on a Side by side read: the page's ``facts.footing_words`` (keel-api
    ``page_facts.builder_fee_words``) ride the structured content with Keel's fee named. Non-vacuity: both sentences
    are served, the one without the name as it came."""
    payload = payloads[("research", True)]
    assert not _builder_fee_hits(payload), _builder_fee_hits(payload)
    assert _values_at(payload.structured, "footing_words") == [
        [w.replace(BUILDER_FEE, KEEL_FEE) for w in FOOTING_WORDS]
    ]


def test_listed_run_read_says_keels_fee(payloads):
    """RC-A's open question: a run read's ``fee_makeup.words`` reaches the listed result only as the rendered cost
    line, already in Keel's fee (measured before this fix: green then too). The pass holds it whatever a later change
    passes through raw. Non-vacuity: the run's fee words are in the structured content."""
    payload = payloads[("summarize", True)]
    assert not _builder_fee_hits(payload), _builder_fee_hits(payload)
    assert any(KEEL_FEE in s for s in sf._string_values(payload.structured))


def test_control_the_full_profile_keeps_keels_builder_fee(payloads):
    """Control: the full profile (the CLI's twin, ``keel mcp serve``, the hosted full server) serves the same fields
    as written, so the listed arms above read a swap and not a missing field."""
    monitor = payloads[("monitor", False)]
    assert _values_at(monitor.structured, "test_is") == [TEST_IS]
    research = payloads[("research", False)]
    assert _values_at(research.structured, "footing_words") == [FOOTING_WORDS]
    summarize = payloads[("summarize", False)]
    assert any(BUILDER_FEE in s for s in sf._string_values(summarize.structured))
    for payload in (monitor, research, summarize):
        assert _builder_fee_hits(payload), payload.tool


# ── The adapter's one pass, in every registration mode ──────────────────────────────────────────────────────────────

#: A synthetic envelope that carries the name in raw fields the way a tool may pass keel-api's objects through.
ENVELOPE = {
    "run_id": "btr_q11066",
    "view": {"kind": "backtest", "markdown": "**Guard Momentum** · run btr_q11066"},
    "fee_makeup": {"rate": 0.00045, "words": TEST_IS},
    "book": {"fees": {"builder_bps": 3.0, "test_is": TEST_IS}},
    "notes": [f"Paper adds {BUILDER_FEE}."],
}

#: One tool per registration mode (``_mcp_adapter.registration_mode``).
MODES = (
    ("view", "keel_backtest_summarize"),
    ("live", "keel_live_monitor"),
    ("text", "keel_strategy_history"),
    ("receipt", "keel_research_note"),
    ("status_wrapped", "keel_account_status"),
    ("legacy", "keel_feedback"),
)


def _serialised(result: Any) -> str:
    """A FastMCP result as the wire carries it: its text blocks, ``structuredContent`` and ``_meta``."""
    if isinstance(result, str):
        return result
    text = "\n".join(getattr(block, "text", "") or "" for block in result.content or [])
    meta = getattr(result, "meta", None) or {}
    return "\n".join(
        [text, json.dumps(result.structured_content, default=str), json.dumps(meta, default=str)]
    )


@pytest.mark.parametrize(("mode", "tool"), MODES)
def test_every_mode_serves_keels_fee_on_listed(mode, tool):
    """The pass runs where every result is shaped (``result_for_mode``), so a raw field cannot carry the name past it
    in any mode: text, ``structuredContent`` and the card's ``_meta`` alike. Control (same call, full profile): the
    name is served as written."""
    from keel.tools.outcomes._mcp_adapter import result_for_mode

    with sf.listed_env():
        listed = _serialised(result_for_mode(mode, json.dumps(ENVELOPE), tool))
    with sf.full_hosted_env():
        full = _serialised(result_for_mode(mode, json.dumps(ENVELOPE), tool))
    assert not re.search(r"\bbuilder fees?\b", listed, re.IGNORECASE), listed
    assert KEEL_FEE in listed, listed  # non-vacuity: the swapped words are served
    assert BUILDER_FEE in full, full  # control


def test_the_pass_touches_string_values_only():
    """Exact and narrow: string values gain the listed name; keys (even one that spells the name), ids, numbers,
    booleans, nulls and key order are as they came."""
    from keel.tools.outcomes._listed_projection import listed_fee_strings

    served = {
        BUILDER_FEE: TEST_IS,
        "id": "btr_guard",
        "rate": 0.00045,
        "measured": False,
        "gap": None,
        "rows": [{"words": [f"Paper adds {BUILDER_FEE}."]}, 3],
    }
    out = listed_fee_strings(served)
    assert list(out) == list(served)
    assert out[BUILDER_FEE] == TEST_IS.replace(BUILDER_FEE, KEEL_FEE)
    assert out["rows"] == [{"words": [f"Paper adds {KEEL_FEE}."]}, 3]
    assert {k: out[k] for k in ("id", "rate", "measured", "gap")} == {
        "id": "btr_guard",
        "rate": 0.00045,
        "measured": False,
        "gap": None,
    }


def test_an_envelope_without_the_name_is_returned_as_it_came():
    """Byte for byte: a listed envelope that does not carry the name, and any full-profile envelope, are the same
    string object (no parse, no re-dump)."""
    from keel.tools.outcomes._mcp_adapter import listed_fee_envelope

    clean = json.dumps({"run_id": "btr_guard", "words": f"the fee is {KEEL_FEE}"})
    named = json.dumps(ENVELOPE)
    with sf.listed_env():
        assert listed_fee_envelope(clean) is clean
        assert json.loads(listed_fee_envelope(named)) == json.loads(
            named.replace(BUILDER_FEE, KEEL_FEE)
        )
    with sf.full_hosted_env():
        assert listed_fee_envelope(named) is named
