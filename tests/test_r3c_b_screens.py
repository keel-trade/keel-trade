"""Round 3c, lane B: screens (quant-direction-and-plans ``specs/_work/03-round-3c-plan.md``, 3C-10, 3C-14 to 3C-17,
3C-21).

* 3C-10 (all): the screen list says how often a screen refreshes at the plan's pace, as the refresh answer does.
* 3C-14 (level 1, ``screens``): the refresh answer's ``schedule`` holds no org, principal or execution key.
* 3C-15: the refresh answer says when its first run is due (all); a not-run refusal for a screen whose refresh is on
  says so, and what running it now spends (level 1).
* 3C-16 (all): a screen's compile refusal leads with its first error issue and names the same call as the next one.
* 3C-17 (all): on the local MCP server the view-source refusal names ``keel_strategy_fork`` as its next call.
* 3C-21 (all): a followed screen's row says its two numbers are publications and computes, not the screen's version.
  Cause: keel-api's follow row ``version`` is the share's publication count (``screeners.shares.publication``) and
  ``compute_revision`` its compute count, while the view's ``screener.version`` is the screen's commit sequence
  (``routers/screener_runs.py``, ``commit_sequence``).

SEEDS (2026-12-15, each reversed by reversing the edit): ``mine_line`` reading ``cadence_minutes`` only reds
``test_the_list_says_the_plan_fitted_pace``; ``without_internals`` returning the answer unchanged reds the on arm of
the schedule test; ``_compile_failed`` returning ``err`` first reds the compile arm.
"""

from __future__ import annotations

import json

import pytest
from keel.errors import KeelError, translate_http_error
from keel.tools.outcomes import _bootstrap, _toolsets, screener_list, screener_refresh
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._screener_commands import apply_refusal


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset({"screens"}))
SID = "str_01hzzzzzzzzzzzzzzzzzzzzzzz"
SCHEDULE = {
    "strategy_id": SID,
    "org_id": "org_x",
    "principal_id": "prn_x",
    "execution_key": "dafe",
    "cadence_minutes": 60,
    "next_due_at": "2026-12-15T01:40:18.918452Z",
    "latest_run_id": None,
}
FITTED = {
    "unit": "screener_refresh_min_minutes",
    "cadence_minutes": 60,
    "floor_minutes": 1440,
    "refresh_minutes": 1440,
}


class Client:
    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def get(self, path, **params):
        self.calls.append(("GET", path))
        answer = self.routes[("GET", path)]
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def post(self, path, json=None, **params):
        self.calls.append(("POST", path))
        return self.routes[("POST", path)]


# ── 3C-10 ──────────────────────────────────────────────────────────────────────────────────────────────────────


def test_the_list_says_the_plan_fitted_pace():
    client = Client(
        {
            ("GET", "/v1/screener-shares"): {"items": []},
            ("GET", f"/v1/screeners/{SID}/refresh"): {
                "enabled": True,
                "schedule": SCHEDULE,
                "plan_fitted": FITTED,
            },
        }
    )
    line = screener_list.mine_line(
        client, {"strategy_id": SID, "name": "Funding", "current_sequence": 2}
    )
    assert "auto-refresh daily" in line and "hourly" not in line
    # control: a refresh the plan does not hold back reads its own clock
    client.routes[("GET", f"/v1/screeners/{SID}/refresh")] = {"enabled": True, "schedule": SCHEDULE}
    assert "auto-refresh hourly" in screener_list.mine_line(
        client, {"strategy_id": SID, "name": "Funding"}
    )


# ── 3C-14 and 3C-15 (the answer) ───────────────────────────────────────────────────────────────────────────────


def _refresh_on(state):
    client = Client(
        {
            ("GET", "/v1/screener-shares"): {"items": [{"commit_id": "cmt_1"}]},
            ("POST", f"/v1/screeners/{SID}/refresh"): {
                "enabled": True,
                "schedule": dict(SCHEDULE),
                "plan_fitted": {**FITTED, "message": "Saved screens on Free refresh daily."},
            },
        }
    )
    with _toolsets.level1_context(state):
        return screener_refresh._handler(
            {"strategy_id": SID}, ToolContext(api_client=client)
        ).to_envelope()


def test_on_the_refresh_answer_holds_no_internals_and_says_when_it_first_runs():
    env = _refresh_on(ON)
    assert not {"org_id", "principal_id", "execution_key"} & set(env["schedule"])
    assert env["schedule"]["next_due_at"] == SCHEDULE["next_due_at"]
    assert (
        env["view"]["markdown"].splitlines()[-1]
        == "Its first run is due about 15 Dec 2026 at 01:40 UTC."
    )


def test_off_the_refresh_answers_schedule_is_todays():
    env = _refresh_on(_toolsets.LEVEL1_OFF)
    assert env["schedule"]["org_id"] == "org_x" and env["schedule"]["execution_key"] == "dafe"
    # the first-run line is for every account (QD-86: a more correct fact)
    assert "Its first run is due about" in env["view"]["markdown"]


# ── 3C-15 (the refusal) ────────────────────────────────────────────────────────────────────────────────────────

NOT_RUN = json.dumps(
    {"detail": {"code": "SCREENER_NOT_RUN_YET", "detail": "This screen hasn't run yet."}}
)


def _not_run(state, refresh):
    """The refusal carries the screen's refresh state, as GET /refresh serves it (keel-api L2-20, Q-10077); the SDK
    reads it there and makes no second read (Q-10232). SEED (2026-12-16): ``_refresh_due`` ignoring the refusal's
    state (``refresh = None``) reds the due-time arm; the off and absent controls stay green."""
    client = Client({("GET", f"/v1/screeners/{SID}/refresh"): refresh})
    body = json.loads(NOT_RUN)
    body["detail"]["refresh"] = refresh
    err = translate_http_error(404, json.dumps(body))
    with _toolsets.level1_context(state):
        apply_refusal(err, {"strategy_id": SID}, screen=True, ctx=ToolContext(api_client=client))
    return err, client


def test_on_a_not_run_screen_with_refresh_on_names_its_due_time():
    err, client = _not_run(ON, {"enabled": True, "schedule": SCHEDULE})
    assert client.calls == []  # the refusal's own refresh state, no second read
    assert str(err).startswith("This screen hasn't run yet.")
    assert "Auto-refresh is on: its first run is due about 15 Dec 2026 at 01:40 UTC." in str(err)
    assert "spends one backtest" in str(err) and err.recovery_tool == "keel_screener_run"


def test_a_refusal_with_no_refresh_state_is_todays():
    """A refusal that carries no refresh state reads as before and reads nothing."""
    client = Client({})
    err = translate_http_error(404, NOT_RUN)
    with _toolsets.level1_context(ON):
        apply_refusal(err, {"strategy_id": SID}, screen=True, ctx=ToolContext(api_client=client))
    assert "Auto-refresh" not in str(err) and client.calls == []


def test_a_not_run_screen_with_refresh_off_or_level_1_off_is_todays():
    err, _ = _not_run(ON, {"enabled": False})
    assert "Auto-refresh" not in str(err)
    err, client = _not_run(_toolsets.LEVEL1_OFF, {"enabled": True, "schedule": SCHEDULE})
    assert "Auto-refresh" not in str(err) and client.calls == []  # off reads nothing new


# ── 3C-16 ──────────────────────────────────────────────────────────────────────────────────────────────────────

COMPILE = json.dumps(
    {
        "detail": {
            "code": "COMPILE_FAILED",
            "message": "Compile failed: The screener must validate with a drawable descriptor for every output.",
            "issues": [
                {"severity": "warning", "code": "W", "message": "a warning first"},
                {
                    "severity": "error",
                    "code": "OUTPUTS_TOO_MANY",
                    "message": "Outputs(slots=[...]) names 4 slots; a screen may declare at most 3.",
                    "suggestion": "Keep the 3 outputs you want to see.",
                },
            ],
        }
    }
)


def test_a_compile_refusal_leads_with_its_first_error_issue():
    err = translate_http_error(422, COMPILE)
    apply_refusal(err, {"source": "Globals()...", "wait": True}, screen=True)
    assert str(err).startswith(
        "Outputs(slots=[...]) names 4 slots; a screen may declare at most 3. Keep the 3 outputs you want to see."
    )
    assert "drawable descriptor" in str(err)  # keel-api's headline stays, after
    assert err.recovery_tool == "keel_screener_run"
    assert err.recovery_tool_args == {
        "source": "<the source, fixed as the first issue says>",
        "wait": True,
    }


# ── 3C-17 ──────────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(("surface", "tool"), [("local-mcp", "keel_strategy_fork"), ("cli", None)])
def test_the_view_source_refusal_names_the_fork_on_every_mcp_surface(monkeypatch, surface, tool):
    from keel import surface as surfaces
    from keel.tools.outcomes import screener_view

    monkeypatch.delenv("KEEL_SERVER_PROFILE", raising=False)
    monkeypatch.setattr(surfaces, "_SURFACE", surface)
    with pytest.raises(KeelError) as refused:
        screener_view._shared_view_source_refusal("SHAREabc")
    assert refused.value.recovery_tool == tool
    if tool:
        assert refused.value.recovery_tool_args == {"source": "SHAREabc"}
    else:
        assert "keel screener copy SHAREabc" in refused.value.suggestion


# ── 3C-21 ──────────────────────────────────────────────────────────────────────────────────────────────────────


def test_a_followed_screens_numbers_are_named_for_what_they_count():
    row = {
        "version": 5,
        "compute_revision": 5,
        "share_id": "EDvN",
        "title": "Funding extremes",
        "url": "https://app.usekeel.io/share/EDvN",
        "status": "live",
        "status_at": "2026-11-02T23:17:07Z",
        "notice": "",
    }
    line = screener_list.following_line(row)
    assert (
        "published 5 times, computed 5 times (not the screen's version: keel_screener_view shows that)"
        in line
    )
    assert "version 5" not in line
