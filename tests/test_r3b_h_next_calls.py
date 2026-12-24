"""Round 3b items 22, 30 (SDK words), 32, 33 (the entry half) and 18 (the hand-off half); lane R3b-H.

With level 1 on, each answer below carries the next call, ``{tool, args, reason}`` (the refusal shape's
``next_call``), and the facts the level 2 runs had to fetch elsewhere. Off, each is today's answer: no key added, no
request added.

* RW-52, L2-1: the library list (the fork, its slug to fill), the entry read (its fork), a fork (the paper start
  with its argument; the backtest when no paper slot is free, L2-3), a study running (the read that waits, and
  when) and done (its first view), the clock refusal (the one-call settings save, not the start that fails again).
* L2-22: a Retry or Resume with nothing to run names the study read.
* L2-3, L2-4: ``status`` says the paper slots and the backtest allowance, each in one sentence.
* L2-2: a library entry read leaves the equity curves out unless asked.
* RW-46: the go-live hand-off names the version it would deploy, the backtest that sized it and the paper books.

The fixtures' shapes are the saved answers' (J02 ``04-library-get.json``; a1 ``s0-03-paper-deploy.err``; a2
``101-w26-live-deploy.err``, ``26-w24-check-run.json``), cut to the keys read, with no ids that name anyone.

Seeded red (2026-12-14, each reverted by reversing the edit; the off arms, the controls, stayed green under each):
`answer_next_call` ignoring `level1_on` reds the list and entry arms (their off halves); `_floor_next_call` returning
None reds the clock arm; `fork_next_call` ignoring `remaining == 0` reds the full-slots arm; `_variants_with_curves`
keeping curves reds the curves arm; `study_next_call` reading every state as done reds the running arm;
`_level1_refusal_row` returning None reds the retry arm; `go_live_basis` treating every commit as the head's reds
the go-live arm.
"""

from __future__ import annotations

import copy

import pytest
from keel.errors import KeelError
from keel.tools.outcomes import _bootstrap, _toolsets
from keel.tools.outcomes._base import ToolContext


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES)
ON_NO_VARIATIONS = _toolsets.Level1State(
    on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES - {"variations"}
)
OFF = _toolsets.LEVEL1_OFF
SID = "str_0000000000000000000000000a"


@pytest.fixture(autouse=True)
def local(monkeypatch, paper_sdk_released):
    """The default local server's surface: the paper tools load, the live ones do not."""
    import keel.surface as surface

    monkeypatch.setattr(surface, "_SURFACE", "local-mcp")
    monkeypatch.delenv("KEEL_TOOLSETS", raising=False)
    monkeypatch.delenv("KEEL_SERVER_PROFILE", raising=False)


class Client:
    """Answers by path; records every call."""

    def __init__(self, answers: dict):
        self.answers = answers
        self.calls: list[tuple[str, str, dict]] = []

    def get(self, path, **params):
        self.calls.append(("GET", path, params))
        answer = self.answers.get(path)
        if isinstance(answer, Exception):
            raise answer
        return copy.deepcopy(answer)


# ── The library ────────────────────────────────────────────────────────────────────────────────────────────────


def _variant(i, default=False):
    return {
        "variant_id": f"var_{i}",
        "label": f"Variant {i}",
        "params": {"weight": 0.5},
        "metrics": {"sharpe_ratio": 1.0 + i / 10},
        "is_default": default,
        "forkable": True,
        "equity_curve": [[f"2025-01-{d:02d}", 10000 + d] for d in range(1, 29)],
    }


ENTRY = {
    "slug": "momentum-crypto",
    "name": "Momentum",
    "category": "momentum",
    "risk_band": "medium",
    "headline": {"sharpe": 1.8},
    "entry_version": 3,
    "data_as_of": "2026-12-01",
    "stale": False,
    "backtest_window": {"start": "2024-08-15", "end": "2026-12-01"},
    "variants": [_variant(0, True), _variant(1), _variant(2)],
}


def _library(handler_name, args, state):
    from keel.tools.outcomes import library

    client = Client(
        {"/v1/library": {"entries": [ENTRY], "count": 1}, "/v1/library/momentum-crypto": ENTRY}
    )
    with _toolsets.level1_context(state):
        envelope = getattr(library, handler_name)(
            args, ToolContext(api_client=client)
        ).to_envelope()
    return envelope, client


def test_the_list_names_the_fork_with_its_slug_to_fill():
    on, _ = _library("_list_handler", {}, ON)
    assert on["next_call"] == {
        "tool": "keel_library_fork",
        "args": {},
        "fill": ["slug"],
        "reason": on["next_call"]["reason"],
    }
    off, _ = _library("_list_handler", {}, OFF)
    assert "next_call" not in off


def test_the_entry_names_its_fork_and_leaves_the_curves_out_unless_asked():
    on, client = _library("_get_handler", {"slug": "momentum-crypto"}, ON)
    assert on["next_call"]["tool"] == "keel_library_fork"
    assert on["next_call"]["args"] == {"slug": "momentum-crypto"}
    assert len(on["variants"]) == 3 and all("equity_curve" not in v for v in on["variants"])
    assert all(v["metrics"] for v in on["variants"])  # the figures asked for stay
    assert on["curves"]["left_out"] == 3 and "curves=true" in on["curves"]["words"]
    asked, _ = _library("_get_handler", {"slug": "momentum-crypto", "curves": True}, ON)
    assert all(len(v["equity_curve"]) == 28 for v in asked["variants"]) and "curves" not in asked
    off, _ = _library("_get_handler", {"slug": "momentum-crypto"}, OFF)
    assert all(len(v["equity_curve"]) == 28 for v in off["variants"])
    assert "curves" not in off and "next_call" not in off
    assert [c[1] for c in client.calls] == ["/v1/library/momentum-crypto"]  # no request added


def _me(paper_used, paper_limit):
    return {
        "org": {"plan": "free"},
        "entitlements": [
            {"unit": "paper_strategies_max", "granted": paper_limit, "cap_current": paper_used},
            {
                "unit": "backtest_runs",
                "granted": 40,
                "spent": 1,
                "reserved": 0,
                "available": 39,
                "first_week": {"granted": 20, "remaining": 19, "ends_at": "2026-12-21T10:00:00Z"},
            },
        ],
    }


@pytest.mark.parametrize(
    "used, said",
    [
        (
            0,
            "`keel_paper_deploy` starts it on paper now, resting on its source's backtest (1 of 1 paper slots free).",
        ),
        (1, "No paper slot is free"),
    ],
)
def test_a_fork_names_the_backtest_of_the_copy_whatever_the_paper_slots(used, said):
    """Q-10684: the paper start of an untested copy is never the next call, even with a slot free (it trades at once).
    Seeded red (2026-12-17, reverted by reversing the edit): the paper-start branch restored reds the free-slot arm;
    the full-slots arm stays green."""
    from keel.tools.outcomes._handoff import fork_next_call

    client = Client({"/v1/me": _me(used, 1)})
    with _toolsets.level1_context(ON):
        nxt, slots = fork_next_call(ToolContext(api_client=client), SID)
    assert nxt["tool"] == "keel_backtest_run" and nxt["args"] == {"strategy_id": SID}
    assert said in nxt["reason"]
    assert slots == {
        "unit": "paper_strategies_max",
        "used": used,
        "limit": 1,
        "remaining": 1 - used,
    }
    with _toolsets.level1_context(OFF):
        assert fork_next_call(ToolContext(api_client=client), SID) == (None, None)
    assert len(client.calls) == 1  # off reads nothing


# ── status ─────────────────────────────────────────────────────────────────────────────────────────────────────


def test_status_says_the_paper_slots_and_the_backtest_allowance():
    from keel.tools.outcomes.status import plan_words

    me = _me(1, 1)
    me["entitlements"][1].update(period="month", resets_at="2027-01-13T00:00:00Z")
    words = plan_words(me)
    assert words["paper"]["words"] == (
        "Paper strategies: 1 of 1 running on Free; none free, so a paper start is refused until one stops."
    )
    assert words["paper"]["remaining"] == 0
    assert words["backtests"] == (
        "Backtests: 1 of 40 used on Free (20 plus your first-week 20); resets to 20 on Jan 13. "
        "The first-week 20 end on Dec 21."
    )
    # An older server that sends no reset: the clause already names the day, said once.
    older = plan_words(_me(0, 1))["backtests"]
    assert older.count("21") == 1 and "first-week" in older


# ── The clock refusal ──────────────────────────────────────────────────────────────────────────────────────────


def _floor_error():
    err = KeelError("Paper on Free runs daily; this strategy is 4h.", error_code="validation_error")
    err.detail = {
        "code": "SERVING_CLOCK_BELOW_PLAN_FLOOR",
        "unit": "paper_live_clock_floor",
        "kind": "floor",
        "applies": "paper",
        "floor": "1d",
        "requested": "4h",
        "plan": "free",
        "plan_name": "Free",
        "remedy": {"kind": "slower_clock", "applies": "paper", "admitted": ["1d"]},
        "more_plans": ["Trader", "Quant", "Pro"],
    }
    return err


def _floor_envelope(state):
    from keel.tools.outcomes._handoff import maybe_floor_handoff

    retry = {"tool": "keel_paper_deploy", "args": {"strategy_id": SID, "simulated_capital": 10000}}
    with _toolsets.level1_context(state):
        return maybe_floor_handoff(
            _floor_error(), blocked_action="paper_deploy", retry_call=retry
        ).to_envelope()


def test_the_clock_refusal_names_the_settings_save():
    on = _floor_envelope(ON)
    assert on["next_call"]["tool"] == "keel_strategy_compose"
    assert on["next_call"]["args"] == {
        "strategy_id": SID,
        "settings": {"globals.target_timeframe": "1d"},
    }
    assert (
        on["resume"]["verify_call"]["tool"] == "keel_paper_deploy"
    )  # the retry stays where it was
    # Without the save of settings the refusal's next call is chosen as before: the same start.
    assert _floor_envelope(ON_NO_VARIATIONS)["next_call"]["tool"] == "keel_paper_deploy"
    assert "next_call" not in _floor_envelope(OFF)


# ── Studies ────────────────────────────────────────────────────────────────────────────────────────────────────


def _study_env(state):
    return {
        "study": {"study_id": "stu_1", "version": 1, "state": state},
        "progress": {
            "done": 1,
            "children": 49,
            "words": "1 of 49 runs done",
            "receipt": "Queued behind other studies · starts in under a minute",
            "estimate_left_s": None,
        },
        "next": None,
    }


def test_a_running_study_names_the_read_that_waits_and_a_done_one_its_first_view():
    from keel.tools.outcomes._research_commands import study_result

    with _toolsets.level1_context(ON):
        running = study_result(_study_env("running"), "text", mode="run").to_envelope()["next_call"]
        done = study_result(_study_env("completed"), "text", mode="study").to_envelope()[
            "next_call"
        ]
    assert running["tool"] == "keel_research_get" and running["args"] == {
        "study_id": "stu_1",
        "version": 1,
    }
    assert "still running" in running["reason"] and "starts in under a minute" in running["reason"]
    assert "after_s" not in running  # no estimate served, none invented
    assert done["tool"] == "keel_research_get" and done["args"] == {
        "study_id": "stu_1",
        "version": 1,
        "view": 0,
    }
    with _toolsets.level1_context(OFF):
        assert (
            "next_call" not in study_result(_study_env("running"), "text", mode="run").to_envelope()
        )


@pytest.mark.parametrize("code", ["RESEARCH_NOTHING_TO_RETRY", "RESEARCH_NOTHING_TO_RESUME"])
def test_nothing_to_retry_or_resume_names_the_study_read(code):
    from keel.tools.outcomes._research_commands import apply_research_refusal

    def refused():
        err = KeelError("Nothing to run again.", error_code="conflict")
        err.detail = {"code": code}
        return err

    with _toolsets.level1_context(ON):
        on = apply_research_refusal(refused(), {"study_id": "stu_1"})
    assert on.recovery_tool == "keel_research_get" and on.recovery_tool_args == {
        "study_id": "stu_1"
    }
    with _toolsets.level1_context(OFF):
        off = apply_research_refusal(refused(), {"study_id": "stu_1"})
    assert off.recovery_tool is None


# ── The go-live hand-off ───────────────────────────────────────────────────────────────────────────────────────


def test_the_hand_off_names_the_version_the_sizing_backtest_and_the_paper_book():
    from keel.tools.outcomes._handoff import go_live_basis

    client = Client(
        {
            f"/v1/strategies/{SID}/versions/HEAD/source": {"sequence_number": 2, "commit_id": "cmt_v2"},
            "/v1/backtests/btr_9": {"commit_id": "cmt_v1"},
            "/v1/deployments": {
                "data": [
                    {"deployment_id": "dep_1", "strategy_id": SID, "deployed_version_string": "v1",
                     "deployed_commit_id": "cmt_v1", "status": "LIVE"},
                    {"deployment_id": "dep_2", "strategy_id": "str_other", "deployed_commit_id": "cmt_x"},
                ]
            },
        }
    )  # fmt: skip
    cost = {"suggested_sizing_usd": 250.0, "sizing_basis": {"backtest_run_id": "btr_9"}}
    with _toolsets.level1_context(ON):
        block = go_live_basis(ToolContext(api_client=client), SID, cost)
    assert block["deploys"] == {"version": 2, "commit_id": "cmt_v2", "read": True}
    assert block["sized_from"]["same_version"] is False
    assert [b["deployment_id"] for b in block["paper_books"]] == ["dep_1"]
    assert block["paper_books"][0]["same_version"] is False
    words = block["words"]
    assert "Going live deploys v2 (cmt_v2)" in words
    assert "btr_9, a backtest of another version (cmt_v1), not of v2" in words
    assert "Paper book dep_1 runs v1, not v2" in words
    with _toolsets.level1_context(OFF):
        assert go_live_basis(ToolContext(api_client=client), SID, cost) is None
    assert len(client.calls) == 3  # off read nothing
