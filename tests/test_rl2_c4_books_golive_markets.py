"""Round L2, lane C4: paper books, the go-live hand-off and markets in the SDK (``specs/_work/06-round-l2-plan.md``
§3.7).

* L2-53 (T32): a paper book's overview prints its fee per fill beside its test's, from the book read's ``fees``
  block (W23 Opus and Sonnet: "7.5 bp against 4.5 bp" was read nowhere side by side).
* L2-54 (T25): ``keel_app_link`` for a strategy (the go-live hand-off) carries Keel's size and the run it rests on,
  read from keel-api's size preview, which mints nothing (W26 Sonnet did not reach).
* L2-55 (T20): ``keel_markets`` as of a day before volume data says no market is ranked and gives keel-api's reason,
  never "does not serve the volume ranking" (W34 Opus and Sonnet).

Seeded red (2026-12-15, each reverted by reversing the edit): ``read_notes`` without ``fees_line`` reds the four L2-53
arms, the no-fees control green; ``keel_app_link`` passing ``preview_size=False`` reds the L2-54 sizing arms (three since D-03),
while the listed-profile, capability, live-deploy and off controls stay green; the zero-ranked branch removed reds
the L2-55 list arm, the older-service and ranked controls green.

Every arm drives the real handler over a recording client (no network). The book reads are level 1 only
(``test_d6_book_tools_level1.py::test_off_a_paper_books_overview_reads_nothing_new``); a service that serves no
``fees`` block gets today's lines. Fixtures copy the shape of the saved staging answers with no ids that identify
anyone.
"""

from __future__ import annotations

import pytest
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._base import ToolContext


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset({"books_events", "books_return"}))
ON_ALL = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES)


class Recorder:
    """A ``KeelClient`` stand-in answering from a route table; an unknown route fails the test."""

    def __init__(self, routes: dict[tuple[str, str], object]) -> None:
        self.routes = routes
        self.calls: list[tuple[str, str, dict]] = []

    def get(self, path, *, headers=None, **params):
        self.calls.append(("GET", path, params))
        if ("GET", path) not in self.routes:
            raise AssertionError(f"unexpected GET {path}")
        return self.routes[("GET", path)]


def _run(tool: str, args: dict, client, state=None):
    ctx = ToolContext(api_client=client, app_url="https://app.usekeel.io")
    if state is None:
        return OUTCOMES[tool].handler(args, ctx).to_envelope()
    with _toolsets.level1_context(state):
        return OUTCOMES[tool].handler(args, ctx).to_envelope()


# ── L2-53: a paper book's fee per fill beside its test's ───────────────────────────────────────────────────────────

ROW = {
    "deployment_id": "dep_b",
    "strategy_id": "str_b",
    "status": "LIVE",
    "deployed_at": "2026-12-14 14:10:35.737374+00:00",
    "venue": {"code": "PAPER", "capital_class": "practice"},
}

PROMISED = {
    "rests_on": {
        "basis": "latest_result",
        "refs": ["btr_test"],
        "detail": None,
        "stored": True,
        "recorded_at": "2026-12-14T14:10:35+00:00",
    },
    "terms": [],
    "run_that_would_give_one": None,
}

#: W23's book: 4.5 bp venue + 3 bp Keel's builder fee on paper, against a test that charged 4.5 bp.
FEES = {"paper_bps": 7.5, "venue_bps": 4.5, "builder_bps": 3.0, "test": "btr_test", "test_bps": 4.5}


def _monitor(book: dict) -> dict:
    client = Recorder(
        {
            ("GET", "/v1/deployments/dep_b"): dict(ROW),
            ("GET", "/v1/deployments/dep_b/stats"): {},
            ("GET", "/v1/deployments/dep_b/equity"): {},
            ("GET", "/v1/deployments/dep_b/executions"): [],
            ("GET", "/v1/paper/dep_b/book"): book,
            ("GET", "/v1/paper/dep_b/comparison"): {"points": []},
        }
    )
    return _run("keel_live_monitor", {"deployment_id": "dep_b"}, client, ON)


def _fee_notes(env: dict) -> list[str]:
    return [n for n in env["book_notes"] if n.startswith("Fee per fill")]


def test_a_paper_book_prints_its_fee_per_fill_beside_its_tests(paper_sdk_released):
    """W23: both rates, the builder part, the test that charged the other and the difference, on one line."""
    env = _monitor(
        {"deployment_id": "dep_b", "status": "RUNNING", "promised": PROMISED, "fees": FEES}
    )
    assert _fee_notes(env) == [
        "Fee per fill on a native market: paper charges 7.5 bp (4.5 bp venue + 3 bp Keel's builder fee); its test "
        "btr_test charged 4.5 bp, 3 bp less."
    ]
    assert env["book"]["fees"] == FEES  # the block rides as served
    # The line follows what the book rests on, which names the same test.
    notes = env["book_notes"]
    assert (
        notes.index(_fee_notes(env)[0])
        == notes.index(next(n for n in notes if n.startswith("Rests on btr_test"))) + 1
    )


@pytest.mark.parametrize(
    ("fees", "said"),
    [
        (
            {**FEES, "test_bps": None},
            "; the fee its test btr_test charged is not recorded.",
        ),
        (
            {**FEES, "test": None, "test_bps": None},
            "; it rests on no backtest of this account, so no test fee is set beside it.",
        ),
        (
            {**FEES, "paper_bps": None, "builder_bps": None},
            "Fee per fill on a native market: paper charges 4.5 bp venue plus Keel's builder fee, which could not "
            "be read; its test btr_test charged 4.5 bp.",
        ),
    ],
    ids=["test_fee_not_recorded", "no_test", "builder_unread"],
)
def test_a_part_that_was_not_read_is_said_to_be_missing(paper_sdk_released, fees, said):
    env = _monitor(
        {"deployment_id": "dep_b", "status": "RUNNING", "promised": PROMISED, "fees": fees}
    )
    (line,) = _fee_notes(env)
    assert line.endswith(said)
    assert " 0 bp" not in line  # a missing figure is never written as zero


def test_control_a_service_that_serves_no_fees_reads_as_today(paper_sdk_released):
    env = _monitor({"deployment_id": "dep_b", "status": "RUNNING", "promised": PROMISED})
    assert _fee_notes(env) == [] and "fees" not in env["book"]
    assert any(n.startswith("Rests on btr_test") for n in env["book_notes"])


# ── L2-54: the go-live hand-off carries Keel's size and the run it rests on ────────────────────────────────────────

SID = "str_0000000000000000000000000a"
SIZE_RUN = "btr_size"
PREVIEW = "/v1/deployments/deploy-intents/preview"

#: keel-api's preview (D-03) for a strategy whose version going live (v2) has a backtest with Suggested $1,000 and
#: "runs from" $800 (``test_deploy_intent_preview.py``'s on arm: one rule, one evidence, nothing minted).
_BLOCK = {
    "sizing_usd": 1000,
    "rule": "capital_guide_suggested_v1",
    "evidence": "matched",
    "version": 2,
    "commit_id": "cmt_v2",
    "backtest_run_id": SIZE_RUN,
    "capital_guide_minimum_usd": 800,
    "capital_guide_closest_usd": 2000,
    "max_drawdown_pct": 10.0,
    "worst_case_loss_usd": 100,
    "good_result": False,
    "newest_backtest_run_id": None,
    "newest_backtest_version": None,
}
SIZED = {
    "sizing_usd": 1000,
    "sizing_basis": {
        "rule": "capital_guide_suggested_v1",
        "backtest_run_id": SIZE_RUN,
        "version": 2,
        "commit_id": "cmt_v2",
        "minimum_usd": 800,
        "suggested_usd": 1000,
        "closest_usd": 2000,
        "max_drawdown_pct": 10.0,
        "worst_case_loss_usd": 100,
        "good_result": False,
    },
    "sizing_with_minimum": _BLOCK,
}
#: v2 goes live; only v1 has a backtest: no size, and the run is named as another version's.
UNSIZED = {
    "sizing_usd": None,
    "sizing_basis": None,
    "sizing_with_minimum": {
        **{k: None for k in _BLOCK},
        "rule": "capital_guide_suggested_v1",
        "evidence": "stale",
        "version": 2,
        "commit_id": "cmt_v2",
        "newest_backtest_run_id": "btr_v1_only",
        "newest_backtest_version": 1,
    },
}


class Reads:
    """Reads answered from a table (a missing route raises, as an older service's 404 does); a POST fails the test,
    so the hand-off mints nothing."""

    def __init__(self, answers: dict) -> None:
        self.answers = answers
        self.gets: list[tuple[str, dict]] = []

    def get(self, path, **params):
        import copy

        from keel.errors import KeelError

        self.gets.append((path, params))
        if path not in self.answers:
            raise KeelError("Not Found", error_code="not_found")
        return copy.deepcopy(self.answers[path])

    def post(self, path, json=None, **kwargs):
        raise AssertionError(f"the hand-off minted or wrote: POST {path}")


def _answers(preview=None, run_commit="cmt_v2") -> dict:
    out = {
        f"/v1/strategies/{SID}/versions/HEAD/source": {"sequence_number": 2, "commit_id": "cmt_v2"},
        f"/v1/backtests/{SIZE_RUN}": {"commit_id": run_commit},
        "/v1/deployments": {"data": []},
    }
    if preview is not None:
        out[PREVIEW] = {"strategy_id": SID, "suggested_config": preview}
    return out


def _link(client, state=ON_ALL):
    from keel.tools.outcomes import open_in_app

    with _toolsets.level1_context(state):
        return open_in_app._handler({"id": SID}, ToolContext(api_client=client)).to_envelope()


@pytest.fixture
def local(monkeypatch, paper_sdk_released):
    import keel.surface as surface

    monkeypatch.setattr(surface, "_SURFACE", "local-mcp")
    monkeypatch.delenv("KEEL_TOOLSETS", raising=False)
    monkeypatch.delenv("KEEL_SERVER_PROFILE", raising=False)


def test_the_app_link_carries_keels_size_and_the_run_it_rests_on(local):
    """W26: the hand-off names the size, the minimum it respects, the worst case at that size and the run, read from
    the preview (a GET); nothing is minted. D-03: the size is the app's suggested minimum for the version going
    live."""
    client = Reads(_answers(SIZED))
    go_live = _link(client)["go_live"]
    assert go_live["size"] == {"read": True, **SIZED["sizing_with_minimum"]}
    assert go_live["sized_from"] == {
        "backtest_run_id": SIZE_RUN,
        "commit_id": "cmt_v2",
        "same_version": True,
    }
    assert (
        "Suggested minimum $1,000, the figure the app shows when you go live: the least v2, the version going live, "
        "needs to trade like its backtest btr_size. It runs from $800; $2,000 tracks the backtest more closely. At "
        "$1,000 its worst tested drawdown costs about $100."
    ) in go_live["words"]
    assert go_live["words"].count(SIZE_RUN) == 1  # the run is named once
    assert (PREVIEW, {"strategy_id": SID}) in client.gets


def test_a_version_with_no_backtest_gets_no_size_and_says_why(local):
    """D-03: only another version has a backtest. The service serves no size (never that version's) and its block
    names the run that exists; the words say the version going live has no completed backtest, as the app does."""
    go_live = _link(Reads(_answers(UNSIZED)))["go_live"]
    assert go_live["size"] == {"read": True, **UNSIZED["sizing_with_minimum"]}
    assert "sized_from" not in go_live
    assert (
        "No suggested size: v2, the version going live, has no completed backtest. The newest backtest, "
        "btr_v1_only, is of v1, another version, so it does not size this one. Backtest v2 for its size."
    ) in go_live["words"]
    assert "$" not in go_live["words"]


def test_a_preview_that_cannot_be_read_says_so(local):
    """An older service (no preview route) or a refusal: the block says it was not read; nothing is guessed."""
    go_live = _link(Reads(_answers()))["go_live"]
    assert go_live["size"] == {"read": False}
    assert "Keel's size for going live could not be read." in go_live["words"]
    assert "$" not in go_live["words"]


def test_no_size_is_read_on_the_listed_profile_or_without_the_capability(local, monkeypatch):
    from keel.tools.outcomes import _handoff

    no_minimum = _toolsets.Level1State(
        on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES - {"go_live_minimum"}
    )
    client = Reads(_answers(SIZED))
    go_live = _link(client, no_minimum)["go_live"]
    assert "size" not in go_live and all(path != PREVIEW for path, _ in client.gets)

    monkeypatch.setattr(_handoff, "is_listed_profile", lambda: True)
    client = Reads(_answers(SIZED))
    go_live = _link(client)["go_live"]
    assert "size" not in go_live and all(path != PREVIEW for path, _ in client.gets)
    assert "deploys" in go_live  # control: the hand-off itself is still served


def test_control_the_live_deploy_hand_off_keeps_its_minted_size_words(local):
    """``keel_live_deploy`` passes the minted intent's cost: no preview is read and its words are today's."""
    from keel.tools.outcomes._handoff import _intent_cost, go_live_basis

    client = Reads(_answers())
    cost = _intent_cost({"suggested_config": SIZED})
    with _toolsets.level1_context(ON_ALL):
        go_live = go_live_basis(ToolContext(api_client=client), SID, cost)
    assert "size" not in go_live and all(path != PREVIEW for path, _ in client.gets)
    assert "The suggested size is from btr_size, a backtest of v2." in go_live["words"]


def test_off_the_app_link_reads_nothing_new(local):
    client = Reads(_answers(SIZED))
    off = _link(client, _toolsets.LEVEL1_OFF)
    assert "go_live" not in off and client.gets == []


# ── L2-55: markets as of a day before volume data ──────────────────────────────────────────────────────────────────

#: keel-api's words for W34's pick (``services/keel-api/tests/test_universe_before_volume.py``).
BEFORE_VOLUME = (
    "no volume data before 2025-03-23: as of 2025-01-01 this rule reads no volume, so 0 of 200 requested assets are "
    "picked; the earliest day it can be picked as of is 2025-03-30"
)
INSTRUMENTS = [
    {"symbol": "BTC", "status": "active", "history_start": "2024-01-01"},
    {"symbol": "ETH", "status": "active", "history_start": "2024-01-01"},
]


class Markets:
    """The two universe routes, answered from a table."""

    def __init__(self, resolve: dict) -> None:
        self.resolve = resolve
        self.posts: list[dict] = []

    def get(self, path, **params):
        assert path == "/v1/universe/instruments", path
        return [dict(row) for row in INSTRUMENTS]

    def post(self, path, json=None, **kwargs):
        assert path == "/v1/universe/resolve", path
        self.posts.append(json)
        return dict(self.resolve)


def _markets(resolve: dict, args: dict) -> dict:
    return _run("keel_markets", args, Markets(resolve), ON_ALL)


def test_the_list_before_volume_data_says_nothing_is_ranked_and_why(paper_sdk_released):
    """W34's list as of 2025-01-01: the service ranked none and serves its ranking as null. Not an older service."""
    env = _markets(
        {
            "resolved": [],
            "rankings": None,
            "supply_before_filters": 0,
            "as_of": "2025-01-01T00:00:00+00:00",
            "warnings": [BEFORE_VOLUME],
        },
        {"as_of": "2025-01-01"},
    )
    assert env["ranked"] == 0 and all(m["volume"] is None for m in env["markets"])
    assert env["words"].endswith(
        "No market is ranked by traded dollar volume over the 7d ending at 2025-01-01T00:00:00+00:00, so `volume` "
        f"is null on every row. The ranking says: {BEFORE_VOLUME}."
    )
    assert "does not serve the volume ranking" not in env["words"]


@pytest.mark.parametrize(
    ("resolve", "said"),
    [
        (
            {"resolved": ["BTC"], "as_of": "2026-12-01T00:00:00+00:00"},
            "does not serve the volume ranking",
        ),
        (
            {
                "resolved": ["BTC"],
                "rankings": {"BTC": {"rank": 1, "trailing_notional": 1.0e9}},
                "supply_before_filters": 1,
                "as_of": "2026-12-01T00:00:00+00:00",
            },
            "Volume is traded dollar volume over the 7d ending at 2026-12-01T00:00:00+00:00",
        ),
    ],
    ids=["older_service", "ranked"],
)
def test_control_an_older_service_and_a_ranked_list_read_as_today(
    paper_sdk_released, resolve, said
):
    env = _markets(resolve, {})
    assert said in env["words"] and "No market is ranked" not in env["words"]


def test_a_pick_before_volume_data_carries_the_services_words(paper_sdk_released):
    """The pick form serves the resolve's warnings as they are: keel-api's words, never the venue's."""
    env = _markets(
        {
            "resolved": [],
            "rankings": None,
            "supply_before_filters": 0,
            "count": 0,
            "as_of": "2025-01-01T00:00:00+00:00",
            "warnings": [BEFORE_VOLUME.replace("0 of 200", "0 of 20")],
        },
        {"pick": {"mode": "top_volume", "top_n": 20}, "as_of": "2025-01-01"},
    )
    assert env["coins"] == [] and env["warnings"][0].startswith("no volume data before 2025-03-23")
