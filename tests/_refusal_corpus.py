"""Real refusal paths, one or more per refusal cause (lane D2, spec 01 T15).

Each entry builds a refusal through the code that builds it in production: ``translate_http_error`` on the body a
keel-api route answers with, the handoff builders, the level 1 guard and echo check, a tool's own refusal. Nothing
here constructs an envelope by hand. ``tests/test_refusal_shape.py`` reads this list three ways:

- the cause each path produces (``cause``);
- every cause of :data:`keel.errors.REFUSAL_CAUSES` has at least one path here (no value without a producer);
- the envelope each path gives with level 1 OFF is byte for byte the one recorded before lane D2's change
  (``PINS``), and with level 1 ON it is that same envelope plus the new fields and nothing else.

Eight pins moved once since, on purpose (fix round 3, QD-103, Q-9762): the plan-limit paths' suggestion became facts
("Tell the user the numbers ..." -> "The message carries the person's numbers ..."). Each new envelope, with those
words mapped back, hashes to its old pin, so nothing else in it moved.

Six moved again in round 7, on purpose: a plan wall's head states its reset and what is left as a fact (Q-9798,
"Plan limit; don't retry before the reset." -> "Plan limit; the allowance resets Dec 21 and 0 of 20 are left until
then; a call before the reset is refused the same way.", and the slot and feature heads alike), and a handoff's
``limit_view`` headline names no plan (Q-9791, "on Free" -> "on this plan"). The round 7 integrator rendered every
path on the tree before them (d355f8a1c0, where each old pin holds) and on the batch: those six paths differ, each in
exactly those fields, and the other 25 are byte-equal.

One moved in round 9, on purpose: tonight's sheet group A (805b3cdb08, QD-112, QD-110 (2)) states the paper wall's
slot line as a fact ("Ask the user which paper run to stop before stopping one; a stop ends its record." -> "Stopping
a paper run frees its slot and ends that run's record."). ``paper_slot_handoff``'s envelope, with that line mapped
back, hashes to its old pin (d3aea2adfc03...), so nothing else in it moved (RF1).

Two moved in the guidelines run J9 (2026-12-17, Q-10540, QD-103), on purpose: ``http_403_not_provisioned``'s suggestion
("Direct the user to finish onboarding at ..." -> "The account is not set up yet: onboarding at ... sets it up, and
re-authenticating will not help.") and ``level1_not_applied``'s message ("...; do not read this result as if it had."
-> "..., so this result does not show that it did."). Each new envelope, with those words mapped back, hashes to its
old pin, and the same computation reproduced the old pins on the tree before the change (``61125fb20c``).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from keel.errors import KeelError, rate_limited_error, translate_http_error, transport_error


def _body(obj: Any) -> str:
    return json.dumps(obj)


class _RefusingClient:
    """A client whose every request fails, so a handoff builder falls back to its owned URL (no network)."""

    def post(self, *_a: Any, **_k: Any) -> Any:
        raise RuntimeError("no network in this test")

    get = post


@dataclass(frozen=True)
class Path:
    name: str
    cause: str
    build: Callable[[], KeelError]
    #: The tool the refusal came from, as an adapter names it (``refusal_shape(tool=...)``).
    tool: str | None = None
    args: dict | None = None


def _quota_403(code: str, unit: str, **quota: Any) -> KeelError:
    return translate_http_error(
        403,
        _body(
            {
                "type": "about:blank",
                "title": "Forbidden",
                "status": 403,
                "detail": "Plan limit.",
                "code": code,
                "quota": {"unit": unit, **quota},
            }
        ),
    )


def _backtests_spent() -> KeelError:
    return _quota_403(
        "quota_exhausted",
        "backtest_runs",
        kind="insufficient",
        limit=20,
        used=20,
        remaining=0,
        period="weekly",
        resets_at="2026-12-21T00:00:00Z",
        plan="free",
        plan_name="Free",
    )


def _paper_slots_full() -> KeelError:
    return _quota_403(
        "quota_cap_reached",
        "paper_strategies_max",
        kind="cap_exceeded",
        limit=1,
        used=1,
        plan="free",
        plan_name="Free",
    )


def _research_locked() -> KeelError:
    return _quota_403(
        "plan_feature_unavailable",
        "feature:research",
        kind="feature_not_available",
        plan="free",
        plan_name="Free",
    )


def _clock_floor() -> KeelError:
    return translate_http_error(
        422,
        _body(
            {
                "detail": {
                    "code": "SERVING_CLOCK_BELOW_PLAN_FLOOR",
                    "message": "Below the plan's floor.",
                    "floor": "1h",
                    "requested": "15m",
                    "applies": "paper",
                    "plan": "free",
                    "plan_name": "Free",
                }
            }
        ),
    )


def _coins_over_plan() -> KeelError:
    return translate_http_error(
        422,
        _body(
            {
                "detail": {
                    "code": "SCREEN_COINS_OVER_PLAN",
                    "message": "Free screens cover up to 30 coins; this one resolves to 42.",
                    "unit": "screen_assets_max",
                    "limit": 30,
                    "resolved": 42,
                    "plan": "free",
                    "plan_name": "Free",
                    "remedy": {
                        "kind": "narrow",
                        "max_coins": 30,
                        "apply": {"narrow_to_plan": True},
                    },
                }
            }
        ),
    )


def _quota_handoff() -> KeelError:
    from keel.tools.outcomes._handoff import maybe_quota_handoff

    wall = maybe_quota_handoff(
        _backtests_spent(),
        blocked_action="backtest_run",
        retry_call={"tool": "keel_backtest_run", "args": {"strategy_id": "str_abc"}},
    )
    assert wall is not None
    return wall


def _slot_handoff() -> KeelError:
    from keel.tools.outcomes._paper_walls import paper_wall

    wall = paper_wall(
        _paper_slots_full(),
        blocked_action="paper_deploy",
        retry_call={"tool": "keel_paper_deploy", "args": {"strategy_id": "str_abc"}},
    )
    assert wall is not None
    return wall


def _floor_handoff() -> KeelError:
    from keel.tools.outcomes._handoff import maybe_floor_handoff

    wall = maybe_floor_handoff(
        _clock_floor(),
        blocked_action="paper_deploy",
        retry_call={"tool": "keel_paper_deploy", "args": {"strategy_id": "str_abc"}},
    )
    assert wall is not None
    return wall


def _scope_403() -> KeelError:
    return translate_http_error(
        403, _body({"detail": "Forbidden", "reasons": ["credential:scope_denied:live.deploy"]})
    )


def _live_scope_handoff() -> KeelError:
    from keel.tools.outcomes._handoff import live_scope_handoff

    return live_scope_handoff(
        _scope_403(),
        blocked_action="live_control",
        action_url="https://app.usekeel.io/app/live",
        retry_call={
            "tool": "keel_live_control",
            "args": {"deployment_id": "dep_abc", "action": "pause"},
        },
    )


def _unlinked_account() -> KeelError:
    from keel.tools.outcomes._base import ToolContext
    from keel.tools.outcomes._handoff import unlinked_account_handoff

    return unlinked_account_handoff(
        blocked_action="live_deploy",
        strategy_id="str_abc",
        ctx=ToolContext(api_client=_RefusingClient(), app_url="https://app.usekeel.io"),
    )


def _level1_tool_off() -> KeelError:
    from keel.tools.outcomes._base import level1_tool_refusal

    return level1_tool_refusal("keel_find")  # type: ignore[return-value]


def _level1_input_unsupported() -> KeelError:
    from keel.tools.outcomes._base import level1_input_refusal

    return level1_input_refusal(  # type: ignore[return-value]
        "keel_backtest_run", ["conditions_of"], {"conditions_of": "run_conditions"}
    )


def _level1_not_applied() -> KeelError:
    from keel.tools.outcomes._base import require_applied

    try:
        require_applied("keel_backtest_run", {"conditions_of": "btr_abc"}, {})
    except KeelError as err:
        return err
    raise AssertionError("require_applied confirmed an input the service never echoed")


def _unlisted_paper() -> KeelError:
    from keel.tools.outcomes.live_monitor import _refuse_unlisted_paper

    try:
        _refuse_unlisted_paper("practice")
    except KeelError as err:
        return err
    raise AssertionError("a paper id on the listed profile with the flag off was not refused")


#: Every path. ``needs`` in a name: the entry is only valid under the environment its test sets (see the tests).
PATHS: tuple[Path, ...] = (
    Path(
        "http_404",
        "not_found",
        lambda: translate_http_error(404, _body({"detail": "Strategy not found"})),
    ),
    Path(
        "http_404_coded_library",
        "not_found",
        lambda: translate_http_error(
            404,
            _body(
                {
                    "detail": {
                        "code": "unknown_library_entry",
                        "message": "No such entry.",
                        "known_slugs": [],
                    }
                }
            ),
        ),
    ),
    Path(
        "http_410_gone",
        "not_found",
        lambda: translate_http_error(
            410,
            _body(
                {"detail": {"code": "RESEARCH_SHARE_REMOVED", "message": "This share was removed."}}
            ),
        ),
    ),
    Path(
        "http_404_research_paused",
        "not_supported_yet",
        lambda: translate_http_error(
            404,
            _body(
                {
                    "detail": "Research isn't available yet.",
                    "code": "RESEARCH_PAUSED",
                    "status": 404,
                }
            ),
        ),
    ),
    Path(
        "http_404_paper_not_enabled",
        "not_supported_yet",
        lambda: translate_http_error(
            404, _body({"detail": "Not enabled.", "code": "paper_not_enabled"})
        ),
    ),
    Path(
        "level1_tool_off",
        "not_supported_yet",
        _level1_tool_off,
        tool="keel_find",
        args={"question": "since"},
    ),
    Path(
        "level1_input_unsupported",
        "not_supported_yet",
        _level1_input_unsupported,
        tool="keel_backtest_run",
        args={"strategy_id": "str_abc", "conditions_of": "btr_abc"},
    ),
    Path(
        "http_400_uncoded",
        "invalid_input",
        lambda: translate_http_error(400, _body({"detail": "Bad slug."})),
    ),
    Path(
        "http_400_rule_code",
        "invalid_input",
        lambda: translate_http_error(
            400,
            _body(
                {
                    "detail": {
                        "detail": "Parse failed.",
                        "issues": [
                            {
                                "code": "PARAM_EXPRESSION_NOT_ALLOWED",
                                "message": "No expressions here.",
                            }
                        ],
                    }
                }
            ),
        ),
    ),
    Path(
        "http_422_window",
        "invalid_input",
        lambda: translate_http_error(
            422, _body({"detail": {"code": "WINDOW_EMPTY", "message": "No data in that window."}})
        ),
    ),
    Path(
        "http_422_uncoded",
        "invalid_input",
        lambda: translate_http_error(422, _body({"detail": "Validation failed: bad source"})),
    ),
    Path(
        "http_409_coded",
        "conflict",
        lambda: translate_http_error(
            409,
            _body(
                {
                    "detail": "The head moved.",
                    "code": "HEAD_MOVED",
                    "status": 409,
                    "head": "cmt_new",
                }
            ),
        ),
    ),
    Path(
        "http_409_uncoded",
        "conflict",
        lambda: translate_http_error(409, _body({"detail": "Resource changed"})),
    ),
    Path(
        "http_401",
        "auth_required",
        lambda: translate_http_error(401, _body({"detail": "Unauthorized"})),
    ),
    Path("http_403_scope", "auth_required", _scope_403),
    Path("live_scope_handoff", "auth_required", _live_scope_handoff, tool="keel_live_control"),
    Path(
        "http_403_not_provisioned",
        "user_step",
        lambda: translate_http_error(
            403, _body({"detail": "Finish onboarding.", "code": "not_provisioned"})
        ),
    ),
    Path("unlinked_account_handoff", "user_step", _unlinked_account, tool="keel_live_deploy"),
    Path("http_403_backtests_spent", "plan_limit", _backtests_spent),
    Path(
        "quota_handoff",
        "plan_limit",
        _quota_handoff,
        tool="keel_backtest_run",
        args={"strategy_id": "str_abc"},
    ),
    Path("http_403_paper_slots_full", "slot_limit", _paper_slots_full),
    Path(
        "paper_slot_handoff",
        "slot_limit",
        _slot_handoff,
        tool="keel_paper_deploy",
        args={"strategy_id": "str_abc"},
    ),
    Path("http_403_research_locked", "locked_part", _research_locked),
    Path("http_422_clock_floor", "clock_limit", _clock_floor),
    Path(
        "floor_handoff",
        "clock_limit",
        _floor_handoff,
        tool="keel_paper_deploy",
        args={"strategy_id": "str_abc"},
    ),
    Path("http_422_coins_over_plan", "size_limit", _coins_over_plan),
    Path(
        "http_429",
        "rate_limited",
        lambda: rate_limited_error(15.0, "Rate limit exceeded."),
        tool="keel_backtest_run",
        args={"strategy_id": "str_abc"},
    ),
    Path(
        "http_500",
        "service_error",
        lambda: translate_http_error(500, "<html>boom</html>"),
        tool="keel_strategy_get",
        args={"strategy_id": "str_abc"},
    ),
    Path("transport", "service_error", lambda: transport_error(OSError("refused"), sent=False)),
    Path("level1_not_applied", "service_error", _level1_not_applied, tool="keel_backtest_run"),
    Path("listed_paper_id", "not_on_surface", _unlisted_paper, tool="keel_live_monitor"),
)


#: sha256 of ``json.dumps(err.to_envelope(), sort_keys=True)`` for each path with level 1 OFF, recorded at
#: ``b06b75620e`` BEFORE lane D2 changed anything (the full profile, no anonymous session, the suite's environment;
#: ``listed_paper_id`` on the listed profile with paper off). A change to any existing refusal's bytes reds here.
PINS: dict[str, str] = {
    "http_404": "437e9c8cbad1c3d2bbeeb731c1ee429d513319580abd2cf22f0948e74334eb83",
    "http_404_coded_library": "4427ee7ab8aa0c3b85a564a11cebf61d9e63431df11e635b3dd232b99b3e9f58",
    "http_410_gone": "d6deedbb241937f15aed8e43ffd9d9a5aa68e24295ea5be2a4048d90b7b3dcc8",
    "http_404_research_paused": "37d3e40fce02f0b17e0e41f5917e296195a3c742bef43e08166ff049c7632f65",
    "http_404_paper_not_enabled": "5ef593366d0138b59b662535be6f25910cd352efddf0d165bd980fd4877bef86",
    "level1_tool_off": "0001eb65ea11032262f06ea1fdc62d5dfa5b2c10cd32e6925cc547b026d11d54",
    "level1_input_unsupported": "f221960e2cb3dd494e93cc20d0d3303b2abb407a1060a6e29dba9c505f73b778",
    "http_400_uncoded": "2606a324ffb22066a3e84bd7cf7106cd4ea13c57ccf0132887f620f40d5e9d05",
    "http_400_rule_code": "7518bd1bb8182299f939174d2e55b84376dda978296989a61ab7ad8f86e2a58e",
    "http_422_window": "02e9b139fb05131eebcf52b89aa0e4723e9a6ab31632d6b40b5cb4e95c349866",
    "http_422_uncoded": "c390c4251a49fbd900c71595dd1e61148b1087829067b3bec881e84998216dbc",
    "http_409_coded": "16dff0de8114788addc028c6bca7e42e6b28f68a5a62afe1df7006d1fc9ef252",
    "http_409_uncoded": "867dd3fe992d67533f5049c8e09ac4a4773fca6688d48e641117f239a1bdbc48",
    "http_401": "74a93bfca8c8bb3c8e3c98bf383ba51177a90779eb1f582b82ade7bad8d4e995",
    "http_403_scope": "a77e507bce7a592e6cbf9a4fffd9c887184bed1f1d13153af7ce5b3f19840d8a",
    "live_scope_handoff": "084f755488502948af8019adf3fceb81032d06ff7a84e8dd204be61a8bac3a6c",
    "http_403_not_provisioned": "c889e3da5f81c9e244f9832195fab5e63f0999004e8269d1fe9716c29f465058",
    "unlinked_account_handoff": "5774fe8d973a73c1b19fb803f8770a901ef0e0caa57ef81e1d99477b4b2e38ca",
    "http_403_backtests_spent": "131801490ec67a0abdde24c79d774fa07f302baca0b0a9641ede7d0557f8e2fe",
    "quota_handoff": "43e02cdcfaf78628790eda330a50d75dfa39d046e9365a6c59bcb9a1bd477dc2",
    "http_403_paper_slots_full": "a62296d0e86cda0f7f8d4406ea01df76dac7c3dd137b5984d674ce48030d895a",
    "paper_slot_handoff": "a23d1c47057487c5090e83c5b11a9f0a8a50f6b1206cdc100037695da136492d",
    "http_403_research_locked": "9d5916b109f22593a4eb0249e5d216141c9a001ac77e28397af7e3b2985e0c73",
    # Re-pinned 2026-12-17 for Q-10631 (the floor wall states a slower version is a different strategy): a dump
    # before and after differs only in the change line, in `message` and `talking_points`, and the card's
    # `limit_view.reset` becoming `limit_view.note` (floor_handoff).
    "http_422_clock_floor": "9000796505fea716bf60f8bbf5fddacc8cc3c24a844e820de71d670de982543e",
    "floor_handoff": "42216f4ea5459be408f1c20b2817b2c434a4cd9d771912c7bb4f3f653f1eaf20",
    "http_422_coins_over_plan": "bcb753cc98a2529635c44bd91a6293dd9ba6199389f0934d195739b997908200",
    "http_429": "9ec52fd4e3e8bc24f7061bfa88a2bcb063a450431992bfd778c6488f9ad8e6e1",
    "http_500": "74472dd409419813ff6ed00d7f19a7bf9e4e6af4783970563a4e85d967a40fda",
    "transport": "4cb2bffecbb85811e2cc0392b1bb5b18be1d91f992a8b304f2e6195a7a85a747",
    "level1_not_applied": "0c3c55c4deaa61839598409f67e2f597bada6d31e783ffa0ed99900d7d4345bb",
    "listed_paper_id": "3da1105a8f9c355cd8a6952dacf3646c276e8e89689ec5f64592683c5f73bb87",
}
