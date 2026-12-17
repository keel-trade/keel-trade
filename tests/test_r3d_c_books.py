"""Round 3d, lane C: paper books, shares and screens in the SDK (plan ``specs/_work/04-round-3d-plan.md``).

* 3D-6: a paper book's record whose Keel run of its version never traded (flat at the starting capital at every
  point) is served as "not measured", never as a gap with a status (a1 W37: "-50.1 bps (drifting)" on day one).
* 3D-7: the record's points in time order, the start apart as "the start (capital)", each bar by its close, and the
  note counts bars (a1 W37, a2 W23: "2 points from X to X").

Every arm drives the real handler over a recording client (no network). With level 1 off nothing here is read or
served (the book reads are level 1 only, ``test_d6_book_tools_level1.py::test_off_a_paper_books_overview_reads_nothing_new``).
The fixtures copy the shape of the saved staging answers ``r4-a1/a1-trader/w37-03-monitor-macd`` and
``r4-a2/a2-trader/04-w23-book-carry``, with no ids that identify anyone.
"""

from __future__ import annotations

import pytest
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._base import ToolContext


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset({"books_events", "books_return"}))


class Recorder:
    """A ``KeelClient`` stand-in answering from a route table; an unknown route fails the test."""

    def __init__(self, routes: dict[tuple[str, str], object]) -> None:
        self.routes = routes
        self.calls: list[tuple[str, str]] = []

    def get(self, path, *, headers=None, **params):
        self.calls.append(("GET", path))
        if ("GET", path) not in self.routes:
            raise AssertionError(f"unexpected GET {path}")
        return self.routes[("GET", path)]


def _run(tool: str, args: dict, client, state=None):
    ctx = ToolContext(api_client=client, app_url="https://app.usekeel.io")
    if state is None:
        return OUTCOMES[tool].handler(args, ctx).to_envelope()
    with _toolsets.level1_context(state):
        return OUTCOMES[tool].handler(args, ctx).to_envelope()


ROW = {
    "deployment_id": "dep_b",
    "strategy_id": "str_b",
    "status": "LIVE",
    "deployed_at": "2026-12-14 14:10:35.737374+00:00",
    "venue": {"code": "PAPER", "capital_class": "practice"},
    "parity": {"residual_bps": -50.06174868071019, "status": "drifting", "eval_count": 3},
}

GAP = {
    "residual_bps": -50.06174868071019,
    "status": "drifting",
    "window_start": "2026-12-14T12:00:00+00:00",
    "window_end": "2026-12-14T20:00:00+00:00",
    "as_of": "2026-12-15T02:01:32.591989+00:00",
    "eval_count": 3,
    "meter_eligible": False,
    "is_day0": False,
    "paper_return_pct": -0.5006174868071018,
    "backtest_return_pct": 0.0,
    "measured": True,
}

#: a1 W37's record: the start (stamped with the deploy instant) first, then three 4h bars by their close, the
#: first of which closed before the book started. Keel's run is the capital at every point.
FLAT = {
    "as_of": "2026-12-15T02:01:32.591989Z",
    "window_start": "2026-12-14T12:00:00Z",
    "window_end": "2026-12-14T20:00:00Z",
    "points": [
        {"at": "2026-12-14T14:10:35.737374Z", "paper": 10000.0, "backtest": 10000.0},
        {"at": "2026-12-14T12:00:00Z", "paper": 9997.599351557466, "backtest": 10000.0},
        {"at": "2026-12-14T16:00:00Z", "paper": 9953.65638642629, "backtest": 10000.0},
        {"at": "2026-12-14T20:00:00Z", "paper": 9949.93825131929, "backtest": 10000.0},
    ],
}

#: The control: the same record where Keel's run traded (its first fill paid a fee).
TRADED = {
    **FLAT,
    "points": [
        FLAT["points"][0],
        {"at": "2026-12-14T12:00:00Z", "paper": 9997.599351557466, "backtest": 9997.61},
        {"at": "2026-12-14T16:00:00Z", "paper": 9953.65638642629, "backtest": 9990.12},
        {"at": "2026-12-14T20:00:00Z", "paper": 9949.93825131929, "backtest": 10004.9},
    ],
}


def _book(gap: dict) -> dict:
    return {"deployment_id": "dep_b", "status": "RUNNING", "gap": dict(gap)}


def _monitor(chart: dict, gap: dict = GAP) -> dict:
    client = Recorder(
        {
            ("GET", "/v1/deployments/dep_b"): dict(ROW),
            ("GET", "/v1/deployments/dep_b/stats"): {},
            ("GET", "/v1/deployments/dep_b/equity"): {},
            ("GET", "/v1/deployments/dep_b/executions"): [],
            ("GET", "/v1/paper/dep_b/book"): _book(gap),
            ("GET", "/v1/paper/dep_b/comparison"): chart,
        }
    )
    return _run("keel_live_monitor", {"deployment_id": "dep_b"}, client, ON)


# ── 3D-6 ──────────────────────────────────────────────────────────────────────────────────────────────────────────


def test_a_record_whose_keel_run_never_traded_reads_not_measured(paper_sdk_released):
    """3D-6: Keel's run flat at the starting capital at every point is "not measured": the words carry no "drifting"
    and the book's gap block no ``status``; the stored status is kept apart as ``stored_status`` and the stored
    figures are unchanged.

    SEED (reversed by edit): ``reference_not_traded`` answering False reds this arm (the line reads
    "-50.1 bps (drifting)")."""
    env = _monitor(FLAT)
    gap = env["book"]["gap"]
    assert gap["measured"] is False and gap["not_measured"] == "reference_not_traded"
    assert gap["stored_status"] == "drifting" and "status" not in gap
    assert gap["residual_bps"] == GAP["residual_bps"]  # a stored figure is copied, never changed
    notes = env["book_notes"]
    gap_notes = [n for n in notes if n.startswith("Gap to its test")]
    assert len(gap_notes) == 1
    assert gap_notes[0].startswith(
        "Gap to its test: not measured: Keel's run of this version has not traded yet"
    )
    assert not any("drifting" in n for n in notes)
    # `data.parity` is today's row field (QD-86): served as stored, and the gap line says so.
    assert env["data"]["parity"]["status"] == "drifting"
    assert "`data.parity`" in gap_notes[0]


def test_a_record_whose_keel_run_traded_keeps_its_gap(paper_sdk_released):
    """3D-6 control: the same record with a Keel run that traded keeps the gap, its status and its words."""
    env = _monitor(TRADED)
    assert env["book"]["gap"] == GAP
    assert (
        "Gap to its test: -50.1 bps (drifting), as of 2026-12-15T02:01:32.591989+00:00."
        in (env["book_notes"])
    )


@pytest.mark.parametrize(
    ("points", "expected"),
    [
        ([], False),
        ([{"at": "a", "paper": 1.0, "backtest": 10000.0}], False),
        (
            [
                {"at": "a", "paper": 1.0, "backtest": 10000.0},
                {"at": "b", "paper": 2.0, "backtest": None},
            ],
            False,
        ),
        (
            [
                {"at": "a", "paper": 1.0, "backtest": 10000.0},
                {"at": "b", "paper": 2.0, "backtest": 10000.0},
            ],
            True,
        ),
    ],
    ids=["no-points", "one-point", "a-missing-value", "two-flat"],
)
def test_reference_not_traded_needs_two_served_values(points, expected):
    from keel.tools.outcomes._paper_book import reference_not_traded

    assert reference_not_traded({"points": points}) is expected
    assert reference_not_traded(None) is False


# ── 3D-7 ──────────────────────────────────────────────────────────────────────────────────────────────────────────

#: a2 W23's daily record: the start, then one bar that closed before the book started (stored after the start).
ONE_BAR = {
    "as_of": "2026-12-15T02:01:32.323657Z",
    "window_start": "2026-12-14T00:00:00Z",
    "window_end": "2026-12-14T00:00:00Z",
    "points": [
        {"at": "2026-12-14T14:05:06.010345Z", "paper": 10000.0, "backtest": 10000.0},
        {"at": "2026-12-14T00:00:00Z", "paper": 9990.251517401291, "backtest": 9990.235490602405},
    ],
}


def _instants(comparison: dict) -> list:
    from keel.tools.outcomes._paper_book import parse_instant

    return [parse_instant(p[0]) for p in comparison["points"]]


def test_a_one_bar_record_reads_one_bar_and_serves_the_start_apart(paper_sdk_released):
    """3D-7: a record of the start and one bar reads "1 bar compared, closed …" (never "2 points from X to X"),
    names the start "the start (capital)" apart from the bars, and says the bar closed before the book started.

    SEED (reversed by edit): ``_split_start`` answering ``(None, pts)`` reds this arm (two points, the start among
    them)."""
    env = _monitor(ONE_BAR, gap={**GAP, "status": "tracking", "residual_bps": 0.0})
    comparison = env["comparison"]
    assert comparison["bars"] == 1 and comparison["source_points"] == 2
    assert comparison["start"] == {
        "at": "2026-12-14T14:05:06.010345Z",
        "capital": 10000.0,
        "what": "the start (capital)",
    }
    assert comparison["points"] == [["2026-12-14T00:00:00Z", 9990.251517401291, 9990.235490602405]]
    line = env["book_notes"][-1]
    assert "1 bar compared, closed 2026-12-14T00:00:00Z" in line
    assert "points from" not in line
    assert "closed before the book started" in line
    assert line.startswith(
        "Record per bar against Keel's own run of its version over the same days (`comparison`): "
        "the start (capital 10000.0 at 2026-12-14T14:05:06.010345Z), then 1 bar compared"
    )


def test_no_point_is_dated_before_the_one_in_front_of_it(paper_sdk_released):
    """3D-7: a1 W37's record (the start, then a bar dated before it, then two more) serves its bars in time order
    and counts three of them; the stored record is copied, not recomputed."""
    env = _monitor(TRADED)
    comparison = env["comparison"]
    instants = _instants(comparison)
    assert len(instants) == 3 and comparison["bars"] == 3
    assert all(a <= b for a, b in zip(instants, instants[1:]))
    assert [p[2] for p in comparison["points"]] == [9997.61, 9990.12, 10004.9]
    assert comparison["start"]["what"] == "the start (capital)"
    line = env["book_notes"][-1]
    assert "3 bars compared, closed 2026-12-14T12:00:00Z to 2026-12-14T20:00:00Z" in line
    assert "the first closed before the book started" in line
    assert line.endswith(
        "At the last bar the run's value is 9949.93825131929 against Keel's run's 10004.9."
    )


def test_a_record_without_a_start_point_is_served_as_before(paper_sdk_released):
    """3D-7 control: a record whose first point is its first bar (no start point) keeps every point; nothing is
    taken out as a start and no word says a bar closed before the start."""
    chart = {**TRADED, "points": TRADED["points"][1:]}
    env = _monitor(chart)
    comparison = env["comparison"]
    assert "start" not in comparison and comparison["bars"] == 3 == comparison["source_points"]
    assert "before the book started" not in env["book_notes"][-1]


# ── 3D-23 ─────────────────────────────────────────────────────────────────────────────────────────────────────────

INTERNALS = ("s3_key", "org_id", "account_id", "source_hash", "config_id", "cron(")


class PostRecorder(Recorder):
    def post(self, path, json=None, *, headers=None, **params):
        self.calls.append(("POST", path))
        if ("POST", path) not in self.routes:
            raise AssertionError(f"unexpected POST {path}")
        return self.routes[("POST", path)]


#: a2 W25's replace answer's row: the internals the CLI served (values made up).
REPLACED_ROW = {
    "deployment_id": "dep_new",
    "strategy_id": "str_b",
    "status": "LIVE",
    "restarted_from": "dep_b",
    "schedule": "cron(59 11 * * ? *)",
    "source_hash": "716e15240e37",
    "s3_key": "strategies/str_b/versions/716e15240e37",
    "org_id": "org_x",
    "account_id": "acc_x",
    "config_id": "scf_x",
    "venue": {"code": "PAPER", "capital_class": "practice"},
}


@pytest.mark.parametrize("action", ["replace", "update"])
def test_on_a_paper_control_answer_holds_no_internals(paper_sdk_released, action):
    """3D-23: with level 1 on a replace (and every action's) row holds no storage key, org, account, content hash,
    config id or cron string on the CLI and the local server; the ids it is named by stay.

    SEED (reversed by edit): the level 1 arm in ``_status_fields`` taken out reds both cases."""
    client = PostRecorder({("POST", f"/v1/paper/dep_b/{action}"): dict(REPLACED_ROW)})
    env = _run("keel_paper_control", {"deployment_id": "dep_b", "action": action}, client, ON)
    served = str(env["result"])
    assert not [k for k in INTERNALS if k in served]
    assert env["result"]["strategy_id"] == "str_b"


def test_off_a_paper_control_answer_keeps_the_whole_row(paper_sdk_released):
    """3D-23 control: level 1 off, the route's whole row as today (its callers script on it)."""
    client = PostRecorder({("POST", "/v1/paper/dep_b/update"): dict(REPLACED_ROW)})
    env = _run("keel_paper_control", {"deployment_id": "dep_b", "action": "update"}, client)
    assert env["result"]["org_id"] == "org_x" and env["result"]["s3_key"].startswith("strategies/")


#: c W05's screen list row: the internals the CLI served (values made up).
SCREEN_ROW = {
    "strategy_id": "str_s",
    "name": "Funding screen",
    "current_sequence": 2,
    "source_hash": "adbe9d1f1898",
    "library_source_hash": None,
    "head_source_hash": None,
    "s3_key": "strategies/str_s/versions/adbe9d1f1",
    "org_id": "org_x",
    "journey_projection": {"source_hash": "adbe9d1f1898", "stage": "draft"},
}


def _screen_list(state=None):
    client = Recorder(
        {
            ("GET", "/v1/strategies"): {"data": [dict(SCREEN_ROW)]},
            ("GET", "/v1/screen-follows"): {"items": []},
            ("GET", "/v1/screener-shares"): {"items": []},
            ("GET", "/v1/screeners/str_s/refresh"): {"enabled": False},
        }
    )
    return _run("keel_screener_list", {}, client, state)


def test_on_the_screen_list_holds_no_internals():
    """3D-23: with level 1 on the screen list's rows hold no storage key, org or content hash, at any depth; the
    line and the id the view takes are unchanged.

    SEED (reversed by edit): the level 1 arm in ``screener_list._handler`` taken out reds this arm."""
    env = _screen_list(ON)
    row = env["mine"]["data"][0]
    assert not [k for k in INTERNALS if k in str(env["mine"])]
    assert row["strategy_id"] == "str_s" and row["journey_projection"] == {"stage": "draft"}
    assert "Funding screen v2" in env["view"]["markdown"]


def test_off_the_screen_list_is_todays():
    """3D-23 control: level 1 off, the rows as served."""
    env = _screen_list()
    assert env["mine"]["data"][0] == SCREEN_ROW


# ── 3D-24 ─────────────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("row", "word"),
    [
        ({"status": "LIVE"}, "Paper"),
        ({"status": "LIVE", "health": "degraded"}, "Paper · degraded"),
        ({"status": "PAUSED", "pause_reason": "idle"}, "Paused · idle"),
    ],
    ids=["running", "degraded", "paused-idle"],
)
def test_the_go_live_hand_off_names_a_paper_books_status_in_the_paper_word(row, word):
    """3D-24 (a2 W26): the go-live hand-off's paper book reads keel-app's word for a paper run, as the monitor and
    a save's ``books_left`` (3D-34) do, never the deployment vocabulary's "LIVE".

    SEED (reversed by edit): ``status`` read back as ``row.get("status")`` reds the running and degraded cases."""
    from keel.tools.outcomes._handoff import go_live_basis

    client = Recorder(
        {
            ("GET", "/v1/strategies/str_b/versions/HEAD/source"): {
                "sequence_number": 2,
                "commit_id": "cmt_v2",
            },
            ("GET", "/v1/deployments"): {
                "data": [
                    {
                        "deployment_id": "dep_b",
                        "strategy_id": "str_b",
                        "deployed_version_string": "v2",
                        "deployed_commit_id": "cmt_v2",
                        **row,
                    }
                ]
            },
        }
    )
    with _toolsets.level1_context(ON):
        block = go_live_basis(ToolContext(api_client=client), "str_b", None)
    assert block["paper_books"][0]["status"] == word
    assert "LIVE" not in str(block["paper_books"])


# ── 3D-25 (the answers' half) ─────────────────────────────────────────────────────────────────────────────────────

HOSTED_APP = "https://staging-app.tailf4d598.ts.net"
HOSTED_SHARE_ROOT = "https://staging-s98fg9i.usekeel.io/share"
SHARE_ID = "odRteaiJZ0KIDaAWOWUR_"


def _hosted_ctx(client) -> ToolContext:
    """A hosted context on staging: the app on the tailnet, the public share pages on their own root."""
    return ToolContext(api_client=client, app_url=HOSTED_APP, share_url_root=HOSTED_SHARE_ROOT)


def _share_create(state=None) -> dict:
    client = PostRecorder(
        {
            ("POST", "/v1/backtests/btr_b/share-link"): {
                "share_id": SHARE_ID,
                "share_type": "backtest",
                "artifacts_status": "ready",
            }
        }
    )
    ctx = _hosted_ctx(client)
    if state is None:
        return OUTCOMES["keel_share_create"].handler({"target_id": "btr_b"}, ctx).to_envelope()
    with _toolsets.level1_context(state):
        return OUTCOMES["keel_share_create"].handler({"target_id": "btr_b"}, ctx).to_envelope()


@pytest.mark.parametrize("state", [None, ON], ids=["off", "on"])
def test_a_shares_url_line_is_on_the_root_its_link_is(paper_sdk_released, state):
    """3D-25 (every account, the plan's "all"): a share's ``url_line`` names the share link on the root
    ``share_url`` uses (a2 h-120, c h-91: the link on the public staging root, the line on the tailnet app);
    ``hero_url`` is the shared backtest's own page (F-A1: ``/share-links`` was a 404).

    SEED (reversed by edit): ``ShareOutcome.to_envelope`` returning the parent's envelope reds both cases (the line
    reads "View in Keel: <the tailnet app>/share-links")."""
    env = _share_create(state)
    assert env["share_url"] == f"{HOSTED_SHARE_ROOT}/{SHARE_ID}"
    assert env["url_line"] == f"Share link: {HOSTED_SHARE_ROOT}/{SHARE_ID}"
    assert env["hero_url"].split("?")[0].endswith("/backtests/btr_b")
    assert "share-links" not in env["hero_url"]


def test_the_share_list_serves_each_link_on_the_create_root():
    """3D-25: a context with a share root lists a share on that root (keel-api built the url from its app base); a
    url that is not a share page is left as served."""
    from keel.tools.outcomes.shares_list import _handler

    links = [
        {
            "share_id": SHARE_ID,
            "kind": "paper",
            "url": f"{HOSTED_APP}/share/{SHARE_ID}",
            "target": {"type": "deployment", "id": "dep_b", "name": "carry"},
            "created_at": "2026-12-15T00:00:00Z",
            "state": "active",
        },
        {
            "share_id": "other_id",
            "kind": "study",
            "url": f"{HOSTED_APP}/research/s/other_id",
            "target": {"type": "study", "id": "stu_1", "name": "s"},
            "created_at": "2026-12-15T00:00:00Z",
            "state": "active",
        },
    ]
    client = Recorder({("GET", "/v1/share-links"): {"data": links, "next_cursor": None}})
    with _toolsets.level1_context(
        _toolsets.Level1State(on=True, capabilities=frozenset({"shares"}))
    ):
        env = _handler({}, _hosted_ctx(client)).to_envelope()
    assert [link["url"] for link in env["links"]] == [
        f"{HOSTED_SHARE_ROOT}/{SHARE_ID}",
        f"{HOSTED_APP}/research/s/other_id",
    ]
    assert f"{HOSTED_SHARE_ROOT}/{SHARE_ID}" in env["view"]["markdown"]
    assert f"{HOSTED_APP}/share/" not in env["view"]["markdown"]
