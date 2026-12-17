"""The fork-of-own-strategy note (spec 03 §2.9, R-2 — guard 17).

`fork_note` and its `next` line are present EXACTLY when the caller's org
owns the source strategy (`source_org_id == org_id` on keel-api's fork
response). Another org's PUBLIC strategy forked by `str_` id and a
share-link fork carry neither — the id shape proves nothing about ownership.

SEED (run 2026-09-23, reverted by reversing the edit): in
`strategy_fork.fork_note`, return a note whenever `source` starts with
`str_` (drop the org comparison) — `test_another_orgs_public_strategy_carries_no_note`
reds while the own-org arm stays green.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from keel.tools.outcomes import OUTCOMES
from keel.tools.outcomes import strategy_fork as _fork_mod  # noqa: F401 — registers
from keel.tools.outcomes._base import ToolContext


def _fork(source: str, response: dict) -> dict:
    client = MagicMock()
    client.post.return_value = response
    client.get.side_effect = Exception("no read-back in this test")
    ctx = ToolContext(api_client=client, is_tty=False)
    return OUTCOMES["keel_strategy_fork"].handler({"source": source}, ctx).to_envelope()


ARMS = [
    # (source, response, expects a note)
    ("str_mine", {"strategy_id": "str_new1", "org_id": "org_a", "source_org_id": "org_a"}, True),
    ("str_theirs", {"strategy_id": "str_new2", "org_id": "org_a", "source_org_id": "org_b"}, False),
    ("shr_link", {"strategy_id": "str_new3", "org_id": "org_a", "source_org_id": "org_a"}, False),
]


def test_the_arms_name_exactly_two_orgs():
    """Non-vacuity on the INPUTS: the three fixtures name two distinct
    source orgs, so the arms really differ in ownership."""
    assert len({resp["source_org_id"] for _, resp, _ in ARMS}) == 2


@pytest.mark.parametrize("source,response,expects", ARMS)
def test_the_note_follows_ownership(source, response, expects):
    env = _fork(source, response)
    assert ("fork_note" in env) is expects
    assert ("next" in env) is expects


def test_an_own_org_fork_names_the_version_path():
    env = _fork(ARMS[0][0], ARMS[0][1])
    # No always-null `parent_name`: keel-api's fork response carries no
    # source name (review 2 #4).
    assert env["fork_note"] == {"parent_strategy_id": "str_mine"}
    assert env["next"] == (
        'This is your own strategy — a new version is keel_strategy_compose(strategy_id="str_mine"); '
        "this fork is a separate copy. A variant is a version, not a fork."
    )


def test_another_orgs_public_strategy_carries_no_note():
    env = _fork(ARMS[1][0], ARMS[1][1])
    assert "fork_note" not in env


def test_an_older_keel_api_without_the_field_carries_no_note():
    env = _fork("str_mine", {"strategy_id": "str_new", "org_id": "org_a"})
    assert "fork_note" not in env


# ── Q-8395: a screen's share id is a source, and a copy is fitted in one call ──
#
# Founder, 2026-11-24: an agent on a host makes a Keel screen or a screen shared
# with the user their own through this tool ("it should use fork and same
# approach there"), and the copy is made fitted to the plan in one call, with
# one line saying what was kept (replacing D-40's refuse-then-repeat for copies).
#
# SEEDED 2026-11-24, each reversed by reversing the edit (the ownership arms
# above stayed green through all three):
# - `copy_shared_screen` never called (its result read as None): the three
#   screen arms, the neither-knows arm and the screen-refusal arm red.
# - `narrow_asked` returning `bool(args.get("narrow_to_plan"))` (the old
#   default): the screen arms, the strategy-share arm, both default-fit arms
#   and the CLI copy arm red.
# - the screen route called FIRST for a share id: among others
#   `test_a_strategy_share_link_sends_what_it_sent_before` and
#   `test_a_refusal_from_the_strategy_route_never_tries_the_screen_route` red.

SCREEN_SHARE = "RLPLF4EaUX7IlFFP5hBRmk"
STRATEGY_ROUTE = "/v1/strategies/fork-with-edits"
SCREEN_ROUTE = f"/public/screener-shares/{SCREEN_SHARE}/fork"
#: keel-api's own words for a Free copy of a 180-coin Keel screen (`Narrowed.to_dict`, computed from the server's
#: functions on the v3 plan data on 2026-11-24).
SERVED_LINE = (
    "Keeps the 30 most traded of the 180. Free screens cover up to 30 coins. Keel's screen ranks all 180, "
    "and 4 of its top 10 are outside your 30. Trader, Quant and Pro screen every coin."
)
NARROWED_COPY = {
    "strategy_id": "str_copy1",
    "name": "Top movers (copy)",
    "url": "https://app.usekeel.io/strategies/str_copy1/edit?pane=view",
    "plan_narrowed": {
        "unit": "screen_assets_max",
        "max_coins": 30,
        "resolved_coins": 180,
        "kept_coins": 30,
        "mode": "top_volume",
        "words": "Keeps the 30 most traded of the 180.",
        "message": SERVED_LINE,
        "higher_plans": [
            {"plan": p, "name": p.capitalize(), "limit": 500} for p in ("trader", "quant", "pro")
        ],
    },
    "run": {"run_id": "res_copyrun1", "status": "QUEUED"},
}


def _not_found(code: str | None = None):
    from keel.errors import NotFoundError

    err = NotFoundError(
        "share_link not found"
        if code is None
        else "This shared screen does not exist or was removed."
    )
    if code is not None:
        err.detail = {"code": code}
    return err


def _coin_refusal():
    from keel.errors import KeelError

    err = KeelError(
        "This screen covers 180 coins; Free screens cover up to 30.", error_code="plan_limit"
    )
    err.detail = {
        "code": "SCREEN_COINS_OVER_PLAN",
        "remedy": {"kind": "narrow_universe", "apply": {"narrow_to_plan": True}},
    }
    return err


class _Api:
    """keel-api's two share key spaces: the strategy route knows `strategy_shares`, the screen route `screens`."""

    def __init__(self, *, strategy_shares=(), screens=None, screen_error=None):
        self.strategy_shares = set(strategy_shares)
        self.screens = dict(screens or {})
        self.screen_error = screen_error
        self.posts: list[tuple[str, dict]] = []

    def post(self, path, json=None, **_):
        self.posts.append((path, dict(json or {})))
        if path == STRATEGY_ROUTE:
            if (json or {}).get("share_id") in self.strategy_shares:
                return {
                    "strategy_id": "str_from_share",
                    "org_id": "org_a",
                    "source_org_id": "org_b",
                }
            raise _not_found()
        if path.startswith("/public/screener-shares/"):
            if self.screen_error is not None:
                raise self.screen_error
            share_id = path.split("/")[3]
            if share_id in self.screens:
                return self.screens[share_id]
            raise _not_found("SCREENER_SHARE_NOT_FOUND")
        return {"strategy_id": "str_forked", "org_id": "org_a", "source_org_id": "org_b"}

    def get(self, *_a, **_k):
        raise Exception("no read-back in this test")

    def patch(self, *_a, **_k):
        return {}


def _call(api, args):
    ctx = ToolContext(api_client=api, is_tty=False)
    return OUTCOMES["keel_strategy_fork"].handler(args, ctx).to_envelope()


def test_a_keel_screen_is_copied_fitted_in_one_call_with_its_line():
    api = _Api(screens={SCREEN_SHARE: NARROWED_COPY})
    env = _call(api, {"source": SCREEN_SHARE})
    # The strategy key space is asked first (its forks send what they sent before), then the screen's.
    assert [path for path, _ in api.posts] == [STRATEGY_ROUTE, SCREEN_ROUTE]
    # One call, asking for the plan's coins without being told to: nothing is refused.
    assert api.posts[1][1] == {"narrow_to_plan": True}
    assert env["strategy_id"] == "str_copy1" and env["parent"] == SCREEN_SHARE
    # The one line: what was kept and which plans screen more, keel-api's own words, names and no numbers.
    assert env["plan_narrowed_notice"] == SERVED_LINE
    assert env["plan_narrowed"]["more_plans"] == ["Trader", "Quant", "Pro"]
    assert "higher_plans" not in env["plan_narrowed"] and "500" not in str(env["plan_narrowed"])
    # The fitted copy's run was submitted by keel-api: the next call reads it.
    assert env["next"] == (
        'This copy is your own screen and its run has started; keel_screener_view(run_id="res_copyrun1") reads it.'
    )


def test_a_screen_that_fits_is_copied_whole_and_names_its_run_call():
    """The control: a copy the plan covers carries no narrowing line, and has not run."""
    api = _Api(
        screens={SCREEN_SHARE: {"strategy_id": "str_copy2", "name": "Small (copy)", "url": "u"}}
    )
    env = _call(api, {"source": SCREEN_SHARE, "name": "Mine"})
    assert api.posts[1] == (SCREEN_ROUTE, {"name": "Mine", "narrow_to_plan": True})
    assert "plan_narrowed" not in env and "plan_narrowed_notice" not in env
    assert env["next"] == (
        "This copy is your own screen. This version of the screen has not run yet, so it has no values to view; "
        'keel_screener_run(strategy_id="str_copy2") runs it.'
    )


def test_the_screen_route_takes_a_name_and_the_fit_and_nothing_else():
    """`ForkScreenerRequest` is closed: a workspace or a thesis in its body would be a 422."""
    api = _Api(screens={SCREEN_SHARE: NARROWED_COPY})
    _call(
        api,
        {
            "source": SCREEN_SHARE,
            "name": "Mine",
            "target_workspace_id": "ws_1",
            "description": "why",
        },
    )
    assert api.posts[1] == (SCREEN_ROUTE, {"name": "Mine", "narrow_to_plan": True})


def test_a_strategy_share_link_sends_what_it_sent_before():
    """The control for the order: a strategy share link's fork is one request, and never the screen route."""
    api = _Api(strategy_shares={"abcDEF123"})
    env = _call(api, {"source": "abcDEF123"})
    assert api.posts == [(STRATEGY_ROUTE, {"narrow_to_plan": True, "share_id": "abcDEF123"})]
    assert env["strategy_id"] == "str_from_share" and "next" not in env


@pytest.mark.parametrize(
    "source,route", [("str_any", "/v1/strategies/str_any/fork"), ("abcDEF123", STRATEGY_ROUTE)]
)
def test_every_copy_asks_for_the_plans_coins_unless_told_not_to(source, route):
    fitted = _Api(strategy_shares={"abcDEF123"})
    _call(fitted, {"source": source})
    assert fitted.posts[0][0] == route and fitted.posts[0][1].get("narrow_to_plan") is True
    # The control: false is the caller asking for the refusal, and sends no flag.
    exact = _Api(strategy_shares={"abcDEF123"})
    _call(exact, {"source": source, "narrow_to_plan": False})
    assert "narrow_to_plan" not in exact.posts[0][1]


def test_an_id_neither_key_space_knows_says_so_once():
    from keel.errors import NotFoundError

    api = _Api()
    with pytest.raises(NotFoundError) as raised:
        _call(api, {"source": "nobodysId"})
    assert [path for path, _ in api.posts] == [
        STRATEGY_ROUTE,
        "/public/screener-shares/nobodysId/fork",
    ]
    assert "No strategy share link has the id nobodysId" in str(raised.value)
    assert "keel_screener_list" in raised.value.suggestion
    assert raised.value.error_code == "not_found"


def test_a_refusal_from_the_screen_route_is_the_callers_answer():
    """Only "no such shared screen" falls through; a coin-cap refusal (the caller said false) keeps its recovery."""
    from keel.errors import KeelError

    refusal = _coin_refusal()
    api = _Api(screen_error=refusal)
    with pytest.raises(KeelError) as raised:
        _call(api, {"source": SCREEN_SHARE, "narrow_to_plan": False})
    assert raised.value is refusal
    assert raised.value.recovery_tool == "keel_strategy_fork"
    assert raised.value.recovery_tool_args == {"source": SCREEN_SHARE, "narrow_to_plan": True}


def test_a_copy_that_asked_to_fit_and_was_still_refused_is_not_told_to_ask_again():
    """The remedy "the same call with narrow_to_plan" belongs to a call that said false. A copy fits by default,
    so a coin-cap refusal it still meets (a universe that cannot be trimmed) names no call to repeat."""
    from keel.errors import KeelError

    class Refusing(_Api):
        def post(self, path, json=None, **_):
            self.posts.append((path, dict(json or {})))
            raise _coin_refusal()

    for source in ("str_any", "abcDEF123"):
        with pytest.raises(KeelError) as raised:
            _call(Refusing(), {"source": source})
        assert getattr(raised.value, "recovery_tool", None) is None, source
        # The control: the same refusal for a call that said false names the narrowed call.
        with pytest.raises(KeelError) as exact:
            _call(Refusing(), {"source": source, "narrow_to_plan": False})
        assert exact.value.recovery_tool == "keel_strategy_fork"
        assert exact.value.recovery_tool_args == {"source": source, "narrow_to_plan": True}


def test_a_refusal_from_the_strategy_route_never_tries_the_screen_route():
    """Not found is the one answer that means "another key space": a refused strategy share stays refused."""
    from keel.errors import EntitlementError

    class Refusing(_Api):
        def post(self, path, json=None, **_):
            self.posts.append((path, dict(json or {})))
            raise EntitlementError("Source not included in this share link")

    api = Refusing(screens={SCREEN_SHARE: NARROWED_COPY})
    with pytest.raises(EntitlementError):
        _call(api, {"source": SCREEN_SHARE})
    assert [path for path, _ in api.posts] == [STRATEGY_ROUTE]


def test_a_host_reads_the_screen_source_in_the_parameter_and_the_fit_default():
    """What a host's agent is told: with screens on, `source` names a screen's share id; a copy fits by default."""
    tool = OUTCOMES["keel_strategy_fork"]
    with_screens = tool.listed_screens_input_schema["properties"]
    without = tool.listed_input_schema["properties"]
    assert (
        "a screen's `share_id` from `keel_screener_list`" in with_screens["source"]["description"]
    )
    assert "screen" not in without["source"]["description"]
    for props in (with_screens, without, tool.input_schema["properties"]):
        assert props["narrow_to_plan"]["default"] is True
        assert "False refuses that copy" in props["narrow_to_plan"]["description"]
    # The host's description is the base's bytes (the F4 budget is spent); the full profile names the screen.
    assert "screen" not in tool.listed_description and tool.listed_screens_description is None
    assert "a screen's `share_id`" in tool.description
