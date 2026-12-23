"""A paper start an answer offers is of the version the answer is about (agent-surface-quality review C, M4).

``keel_paper_deploy(strategy_id=…)`` with no ``commit_id`` starts the strategy's NEWEST version. Two lines paired a
result on one version with that call: a backtest of ``version=2`` read "This run meets Keel's bar.
keel_paper_deploy(strategy_id=…) starts a paper run of its newest version", and a Check pinned to ``str_…@3`` read
"All 9 checks met … starts a simulated paper run of the strategy's newest saved version" whatever the newest was.

* **A backtest** (the run tool, a watch that finds the run finished, a summary): the ready call names the run's own
  version, ``commit_id``, and says "of that version". Where the run's id is not in the answer, or the paper tool's
  served schema does not take ``commit_id``, no paper start is offered.
* **A Check**: its answer holds no version id, so the line is said only when the version it measured is KNOWN to be
  the strategy's newest (keel-api's study read serves ``stale``, with a ``newer_subject`` fact when there is a newer
  one), and names the version.
* "This run meets Keel's bar." (the one line that read as an endorsement) is "This run meets the thresholds in
  ``good_result``."

SEEDS (2026-12-21, each an exact edit reversed by its exact inverse, ``PYTHONDONTWRITEBYTECODE=1``):

* ``paper_call`` returning ``_call("keel_paper_deploy", {"strategy_id": strategy_id})`` with no ``commit_id`` (the
  tree before) -> the three backtest arms red (a call that names no version; an offer with no version id); the
  schema arm and the Check arms stay green.
* ``checked_is_newest`` returning True -> the two older-version Check arms red; the newest arm stays green.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest
from keel.tools.outcomes import _backtest_steps as steps
from keel.tools.outcomes import _bootstrap, _toolsets
from keel.tools.outcomes import _study_next as study_next


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES)
#: Level 1 on without the capability under which ``keel_paper_deploy`` publishes ``commit_id``.
NO_BOOKS = _toolsets.Level1State(
    on=True, capabilities=frozenset(_toolsets.LEVEL1_CAPABILITIES) - {"books_events"}
)
STRATEGY = "str_01" + "a" * 24
COMMIT = "cmt_01" + "b" * 24
GOOD = {"sharpe": 1.4, "days": 365, "total_return": 22.0, "max_drawdown": -18.0}
PAPER_CALL = f'keel_paper_deploy(strategy_id="{STRATEGY}", commit_id="{COMMIT}")'
_CALL_RE = re.compile(r"keel_paper_deploy\(([^)]*)\)")


@pytest.fixture(autouse=True)
def _level1_and_research():
    with _toolsets.level1_context(ON), _toolsets.research_served_context(True):
        yield


def _call_args(line: str) -> dict[str, str]:
    """The keyword arguments of the one ``keel_paper_deploy(...)`` call ``line`` names."""
    (inside,) = _CALL_RE.findall(line)
    return dict(re.findall(r'(\w+)="([^"]*)"', inside))


# ── A backtest: the call names the run's own version ─────────────────────────────────────────────────────────────


def test_a_run_that_meets_the_marker_offers_the_paper_start_of_its_own_version() -> None:
    line = steps.bar_met_paper_line(GOOD, STRATEGY, commit_id=COMMIT)
    assert line == (
        f"This run meets the thresholds in `good_result`. {PAPER_CALL} starts a paper run of that version at live "
        f"prices, with simulated fills. {steps.PRICE_FIRST_WORDS}"
    )
    assert _call_args(line) == {"strategy_id": STRATEGY, "commit_id": COMMIT}
    assert "newest" not in line and "Keel's bar" not in line


def test_a_result_whose_version_cannot_be_named_offers_no_paper_start() -> None:
    """The old behaviour offered ``keel_paper_deploy(strategy_id=…)`` for any run, an older version's included. With
    no version id in the answer, or a paper tool whose served schema takes no ``commit_id``, nothing is offered."""
    assert steps.bar_met_paper_line(GOOD, STRATEGY) is None
    assert steps.bar_met_paper_line(GOOD, STRATEGY, commit_id="") is None
    assert steps.paper_call(STRATEGY) is None
    with _toolsets.level1_context(NO_BOOKS):
        assert steps.paper_call(STRATEGY, COMMIT) is None
        assert steps.bar_met_paper_line(GOOD, STRATEGY, commit_id=COMMIT) is None
    # control, on the same inputs: with the id and the capability the offer is made
    assert steps.paper_call(STRATEGY, COMMIT) == PAPER_CALL


def test_a_summary_and_a_first_backtest_name_the_runs_version_too() -> None:
    """The summary reads the run's ``commit_id`` off its own answer; a first backtest's paper offer is the same
    call. A summary of an OLDER version therefore names that version, never the newest."""
    older = "cmt_01" + "c" * 24
    summary = {
        "strategy_id": STRATEGY,
        "sequence_number": 2,
        "commit_id": older,
        "good_result": GOOD,
        "view": {"config": {"clock": "1d"}},
    }
    line = steps.summary_next(summary)
    assert _call_args(line) == {"strategy_id": STRATEGY, "commit_id": older}
    assert line.startswith("This run meets the thresholds in `good_result`. keel_paper_deploy(")
    assert steps.summary_next({**summary, "commit_id": None}) is None  # no id, no mismatched offer
    recent = steps.RecentRuns(alone=True, complete=True)
    first = steps.first_backtest_line(
        recent,
        tried=None,
        strategy_id=STRATEGY,
        sequence=2,
        window=None,
        total_return=12.0,
        commit_id=older,
    )
    assert first is not None and _call_args(first) == {"strategy_id": STRATEGY, "commit_id": older}
    assert "starts a paper run of that version at live prices" in first
    without = steps.first_backtest_line(
        recent, tried=None, strategy_id=STRATEGY, sequence=2, window=None, total_return=12.0
    )
    assert without is None or "keel_paper_deploy" not in without


def test_the_ready_call_validates_against_the_served_schema(paper_sdk_released) -> None:
    """The call an answer names is one the hosted connector accepts: every argument is an input of the served
    ``keel_paper_deploy`` (level 1 on, as production serves it), a string as the schema types it, and the required
    input is there."""
    from tests._listed_head_fixtures import listed_surface_snapshot

    new = _toolsets.Level1State(
        on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES, hosted_definitions="new"
    )
    with _toolsets.level1_context(new):
        snapshot = listed_surface_snapshot(
            {"KEEL_LISTED_SCREENS_HOSTS": "all", "KEEL_LISTED_PAPER_HOSTS": "all"}, research=True
        )
    (tool,) = [t for t in snapshot["tools"] if t["name"] == "keel_paper_deploy"]
    schema = tool["inputSchema"]
    args = _call_args(steps.bar_met_paper_line(GOOD, STRATEGY, commit_id=COMMIT))
    assert set(args) <= set(schema["properties"]), set(args) - set(schema["properties"])
    assert set(schema.get("required") or ()) <= set(args)
    for name in args:
        assert schema["properties"][name].get("type") == "string", name
    assert "version" in schema["properties"]["commit_id"]["description"].lower()


# ── A Check: said only when the version it measured is the newest ─────────────────────────────────────────────────

_SHAPES = json.loads(
    (Path(__file__).parent / "fixtures" / "research_server_shapes.json").read_text()
)
_STUDY_STRATEGY = "str_momrot00000000000000000000"


def _check(stale: object = ()) -> dict:
    """keel-api's finished Check of ``str_…@3`` with every counted check met. ``stale`` is the read's stale facts
    (``()`` leaves the fixture's own, an empty list; ``None`` removes the key)."""
    env = copy.deepcopy(_SHAPES["study_done"])
    env.pop("_provenance", None)
    for row in env["checks"]["rows"]:
        row["met"] = True
    env["checks"]["met"] = env["checks"]["count"]
    if stale is None:
        env.pop("stale")
    elif stale != ():
        env["stale"] = stale
    return env


@pytest.fixture
def paper_listed(paper_sdk_released, monkeypatch):
    monkeypatch.setenv("KEEL_SERVER_PROFILE", "listed")
    monkeypatch.setenv("KEEL_LISTED_PAPER_HOSTS", "all")


def test_a_check_of_the_newest_version_names_the_paper_start_and_the_version(paper_listed) -> None:
    env = _check()
    assert env["stale"] == [] and env["subjects"][0]["ref"].endswith(
        '@3")'
    )  # the fixture: v3, nothing newer
    line = study_next.checks_line(env)
    assert line.startswith("All 9 checks met on this study's days and coins")
    assert (
        f'keel_paper_deploy(strategy_id="{_STUDY_STRATEGY}") starts a simulated paper run of version 3, the one '
        "this Check measured and the strategy's newest; no real orders are placed." in line
    )


@pytest.mark.parametrize(
    "stale",
    [
        [
            {
                "kind": "newer_subject",
                "words": "Momentum rotation has a newer version, v4.",
                "short": "v4 is out",
            }
        ],
        None,
    ],
    ids=["a newer version is out", "the read serves no stale list"],
)
def test_a_check_of_an_older_or_unknown_version_names_no_paper_start(paper_listed, stale) -> None:
    """A Check of version 3 while version 4 exists said "starts a simulated paper run of the strategy's newest saved
    version": a result on v3 beside a call that starts v4. Now it names no paper start; and an answer that does not
    say whether a newer version exists names none either."""
    env = _check(stale)
    assert study_next.checked_strategy(env) == (
        _STUDY_STRATEGY,
        3,
    )  # not vacuous: the Check's subject is read
    assert study_next.checks_line(env) is None
    # control: the same answer with nothing newer names it
    assert "keel_paper_deploy" in study_next.checks_line(_check())
