"""One refusal shape on every surface, as an addition (quant-direction-and-plans spec 01 §3.3, T15; lane D2).

Every refusal gains, beside everything it carries today, ``cause`` (one value of ``REFUSAL_CAUSES``), ``refused``,
``allowed`` and ``next_call``, while level 1 is on for the caller. What is proven here, over the real refusal paths
of ``tests/_refusal_corpus.py``:

- each cause is produced by a real refusal path, and every cause has one (no value without a producer);
- level 1 OFF, every refusal is byte for byte the envelope recorded before this lane changed anything; level 1 ON,
  it is that same envelope plus the four fields and nothing else (code, words, error bit and exit code unchanged);
- ``next_call`` names only a tool the surface lists: the hosted (listed) set and the local set, with a real path
  whose hint names a tool the listed surface does not carry;
- the CLI's error output and the MCP adapter's own argument refusal carry the shape too.
"""

from __future__ import annotations

import hashlib
import json

import pytest
from keel.errors import (
    REFUSAL_CAUSES,
    REFUSAL_FIELDS,
    KeelError,
    refusal_cause,
    refusal_shape,
    tool_on_surface,
    translate_http_error,
)
from keel.tools.outcomes import OUTCOMES, _toolsets
from keel.tools.outcomes import _bootstrap as _outcomes_bootstrap
from keel.tools.outcomes._toolsets import (
    LEVEL1_OFF,
    Level1State,
    is_tool_loaded,
    level1_context,
    listed_profile_tools,
    load_toolsets,
)

from tests._refusal_corpus import PATHS, PINS, Path


_outcomes_bootstrap()

ON = Level1State(on=True, capabilities=frozenset({"run_conditions", "find"}))
BY_NAME = {p.name: p for p in PATHS}


def _bytes(envelope: dict) -> str:
    return json.dumps(envelope, sort_keys=True)


def _sha(envelope: dict) -> str:
    return hashlib.sha256(_bytes(envelope).encode()).hexdigest()


@pytest.fixture
def surface(monkeypatch):
    """Set the surface a path is served on: ``full`` (a local server or a direct SDK call), ``cli`` or ``listed``
    (the hosted connector's registration, paper off). The one path that exists only on the listed profile is always
    built there."""
    import keel.surface

    def _set(kind: str) -> None:
        for key in ("KEEL_SERVER_PROFILE", "KEEL_EXECUTION_MODE", "KEEL_TOOLSETS"):
            monkeypatch.delenv(key, raising=False)
        for key in ("KEEL_LISTED_PAPER", "KEEL_LISTED_PAPER_HOSTS", "KEEL_LISTED_SCREENS_HOSTS"):
            monkeypatch.delenv(key, raising=False)
        monkeypatch.setattr(keel.surface, "_SURFACE", None)
        if kind == "listed":
            monkeypatch.setenv("KEEL_SERVER_PROFILE", "listed")
        elif kind == "cli":
            monkeypatch.setattr(keel.surface, "_SURFACE", "cli")

    return _set


def _home(path: Path) -> str:
    return "listed" if path.name == "listed_paper_id" else "full"


def _served(path: Path, state: Level1State) -> dict:
    """The envelope ``path`` serves under ``state``, as an adapter serves it (with the call's tool and args)."""
    with level1_context(state):
        return refusal_shape(path.build().to_envelope(), tool=path.tool, args=path.args)


# ── Each cause from a real refusal path ──────────────────────────────────────


@pytest.mark.parametrize("path", PATHS, ids=lambda p: p.name)
def test_each_path_produces_its_cause(path, surface):
    surface(_home(path))
    envelope = _served(path, ON)
    assert envelope["cause"] == path.cause, envelope
    assert envelope["refused"]["tool"] == path.tool


def test_every_cause_has_a_producer_and_every_path_a_known_cause():
    produced = {p.cause for p in PATHS}
    assert len(PATHS) > 0 and len(REFUSAL_CAUSES) > 0
    assert produced <= set(REFUSAL_CAUSES), produced - set(REFUSAL_CAUSES)
    assert set(REFUSAL_CAUSES) <= produced, (
        f"causes with no producer: {sorted(set(REFUSAL_CAUSES) - produced)}"
    )


def test_a_builders_cause_wins_and_an_unknown_one_is_refused():
    envelope = translate_http_error(404, json.dumps({"detail": "gone"})).envelope_fields()
    assert refusal_cause(envelope) == "not_found"
    assert refusal_cause(envelope, cause="not_on_surface") == "not_on_surface"
    with pytest.raises(ValueError, match="not a refusal cause"):
        refusal_cause(envelope, cause="nope")


# ── Today's bytes, off and on ────────────────────────────────────────────────


def test_every_path_is_pinned():
    assert set(PINS) == set(BY_NAME) and len(PINS) == len(PATHS) > 0


@pytest.mark.parametrize("path", PATHS, ids=lambda p: p.name)
def test_off_every_refusal_is_byte_for_byte_today(path, surface):
    surface(_home(path))
    with level1_context(LEVEL1_OFF):
        raw = path.build().to_envelope()
        served = refusal_shape(raw, tool=path.tool, args=path.args)
    assert _sha(raw) == PINS[path.name], _bytes(raw)
    assert _bytes(served) == _bytes(raw)
    assert not set(REFUSAL_FIELDS) & set(served)


@pytest.mark.parametrize("path", PATHS, ids=lambda p: p.name)
def test_on_every_refusal_is_today_plus_the_shape(path, surface):
    surface(_home(path))
    envelope = _served(path, ON)
    assert set(REFUSAL_FIELDS) <= set(envelope)
    today = {k: v for k, v in envelope.items() if k not in REFUSAL_FIELDS}
    assert _sha(today) == PINS[path.name], _bytes(today)


def test_the_shape_is_idempotent_and_keeps_the_first_cause(surface):
    surface("full")
    path = BY_NAME["quota_handoff"]
    once = _served(path, ON)
    with level1_context(ON):
        twice = refusal_shape(once, tool=path.tool, args=path.args)
    assert _bytes(twice) == _bytes(once)


# ── allowed and next_call ────────────────────────────────────────────────────


def test_a_plan_limit_says_what_the_plan_allows_and_when_the_same_call_works(surface):
    surface("full")
    envelope = _served(BY_NAME["quota_handoff"], ON)
    assert envelope["allowed"] == {
        "plan": "free",
        "plan_name": "Free",
        "limit": 20,
        "used": 20,
        "remaining": 0,
        "period": "weekly",
        "resets_at": "2026-12-21T00:00:00Z",
    }
    assert envelope["refused"] == {
        "tool": "keel_backtest_run",
        "limit": "backtest_runs",
        "action": "backtest_run",
    }
    nxt = envelope["next_call"]
    assert (nxt["tool"], nxt["args"], nxt["after"]) == (
        "keel_backtest_run",
        {"strategy_id": "str_abc"},
        "2026-12-21T00:00:00Z",
    )


def test_allowed_names_the_own_plan_only(surface):
    surface("full")
    body = {
        "detail": "Plan limit.",
        "code": "quota_exhausted",
        "quota": {"unit": "backtest_runs", "limit": 20, "used": 20, "plan": "free"},
        "higher_plans": [{"plan": "pro", "name": "Pro", "limit": 9999}],
    }
    with level1_context(ON):
        envelope = translate_http_error(403, json.dumps(body)).to_envelope()
    assert envelope["cause"] == "plan_limit"
    assert "more_plans" not in envelope["allowed"] and "9999" not in json.dumps(envelope["allowed"])


@pytest.mark.parametrize(
    ("name", "allowed"),
    [
        ("floor_handoff", {"floor": "1h", "applies": "paper", "plan": "free", "plan_name": "Free"}),
        ("http_422_coins_over_plan", {"limit": 30, "plan": "free", "plan_name": "Free"}),
        ("http_403_research_locked", {"plan": "free", "plan_name": "Free"}),
    ],
)
def test_the_other_plan_causes_say_what_the_plan_allows(name, allowed, surface):
    surface("full")
    got = _served(BY_NAME[name], ON)["allowed"]
    assert {k: got[k] for k in allowed} == allowed


def test_a_cause_the_plan_does_not_decide_allows_nothing(surface):
    surface("full")
    for name in ("http_404", "http_409_coded", "http_500", "level1_input_unsupported"):
        assert _served(BY_NAME[name], ON)["allowed"] is None, name


def test_an_unsupported_level1_input_names_the_same_call_without_it(surface):
    surface("full")
    envelope = _served(BY_NAME["level1_input_unsupported"], ON)
    assert envelope["refused"]["inputs"] == ["conditions_of"]
    assert envelope["next_call"] == {
        "tool": "keel_backtest_run",
        "args": {"strategy_id": "str_abc"},
    }


def test_the_coin_cap_names_the_call_that_keeps_the_top_coins(surface):
    """``_plan_fit.apply_narrow_recovery`` sets the same call with ``narrow_to_plan``: that is the next call."""
    from keel.tools.outcomes._plan_fit import apply_narrow_recovery

    surface("full")
    err = BY_NAME["http_422_coins_over_plan"].build()
    args = {"source": "Pipeline(...)", "dry_run": True}
    assert apply_narrow_recovery(err, "keel_screener_run", args)
    with level1_context(ON):
        envelope = refusal_shape(err.to_envelope(), tool="keel_screener_run", args=args)
    assert envelope["cause"] == "size_limit"
    assert envelope["next_call"]["tool"] == "keel_screener_run"
    assert envelope["next_call"]["args"] == {"source": "Pipeline(...)", "narrow_to_plan": True}


# ── next_call is a tool the surface lists ────────────────────────────────────


def _local_tools() -> set[str]:
    active = load_toolsets()
    return {
        name
        for name, t in OUTCOMES.items()
        if is_tool_loaded(
            t.toolset, active, local_only=t.local_only, name=name, cli_only=t.cli_only
        )
    }


@pytest.mark.parametrize("kind", ["full", "cli", "listed"])
def test_next_call_is_only_a_tool_this_surface_lists(kind, surface):
    surface(kind)
    with level1_context(ON):
        listed = set(listed_profile_tools()) if kind == "listed" else None
    local = _local_tools() if kind == "full" else None
    named = 0
    for path in PATHS:
        if _home(path) == "listed" and kind != "listed":
            continue
        envelope = _served(path, ON)
        nxt = envelope["next_call"]
        if nxt is None:
            continue
        named += 1
        if kind == "listed":
            assert nxt["tool"] in listed, (path.name, nxt)
        elif kind == "full":
            assert nxt["tool"] in local, (path.name, nxt)
        else:
            tool = OUTCOMES[nxt["tool"]]
            assert not tool.mcp_only, (path.name, nxt)
    assert named > 0, "no path named a next call: the check above proved nothing"


def test_a_hint_naming_a_tool_the_listed_surface_lacks_is_not_served(surface):
    """The live-scope wall off the hosted server names ``keel_auth_login`` (its local recovery). On the listed
    profile that tool is not listed, so the shape serves no next call, while the full profile serves it."""
    surface("full")
    full = _served(BY_NAME["live_scope_handoff"], ON)
    assert full["next_call"]["tool"] == "keel_auth_login"
    surface("listed")
    with level1_context(ON):
        assert "keel_auth_login" not in listed_profile_tools()
    listed = _served(BY_NAME["live_scope_handoff"], ON)
    assert listed["resume"]["verify_call"]["tool"] == "keel_auth_login"  # today's field, unchanged
    assert listed["next_call"] is None


def test_tool_on_surface_follows_the_surface(surface):
    surface("listed")
    with level1_context(ON):
        assert tool_on_surface("keel_backtest_run") and not tool_on_surface("keel_auth_login")
        assert not tool_on_surface("keel_no_such_tool") and not tool_on_surface(None)
    surface("full")
    with level1_context(ON):
        assert tool_on_surface("keel_auth_login") and tool_on_surface("keel_backtest_run")


# ── The surfaces' own refusals ───────────────────────────────────────────────


def test_the_mcp_adapters_argument_refusal_takes_the_shape(surface):
    """The local server's own pre-flight refusal (a required argument missing): the handler's own output carries
    the shape with level 1 on (round 3 applied lane D2's adapter lines), and no field of it off."""
    from keel.tools.outcomes._mcp_adapter import _make_handler

    surface("full")
    tool = OUTCOMES["keel_strategy_get"]
    handler = _make_handler(tool, load_toolsets())
    with level1_context(LEVEL1_OFF):
        off = json.loads(handler())
    with level1_context(ON):
        envelope = json.loads(handler())
    assert off["code"] == "usage_error" and not set(REFUSAL_FIELDS) & set(off)
    assert envelope["cause"] == "invalid_input"
    assert envelope["refused"]["tool"] == "keel_strategy_get"
    assert envelope["next_call"]["tool"] == "keel_strategy_get"
    assert envelope["next_call"]["fill"] == sorted(tool.input_schema.get("required", []))
    assert {k: v for k, v in envelope.items() if k not in REFUSAL_FIELDS} == off


def test_the_mcp_adapters_raised_refusal_names_the_call(surface):
    """A tool's raised refusal as the MCP adapter returns it (``refusal_envelope``): the call's tool and args name
    what was refused and complete the same call; off, today's envelope."""
    from keel.tools.outcomes._mcp_adapter import refusal_envelope

    surface("full")
    path = BY_NAME["http_429"]
    with level1_context(LEVEL1_OFF):
        off = refusal_envelope(path.build(), path.tool, path.args)
    with level1_context(ON):
        on = refusal_envelope(path.build(), path.tool, path.args)
    assert not set(REFUSAL_FIELDS) & set(off)
    assert on["refused"]["tool"] == path.tool
    assert on["next_call"] == {
        "tool": "keel_backtest_run",
        "args": {"strategy_id": "str_abc"},
        "after_s": 15,
    }
    assert {k: v for k, v in on.items() if k not in REFUSAL_FIELDS} == off


def test_the_cli_command_prints_the_shape_of_its_own_call(surface):
    """``keel …`` itself, through the CLI adapter's callback: a raised refusal names the command's tool and
    completes its call with level 1 on; off, today's bytes."""
    import dataclasses

    from click.testing import CliRunner
    from keel.tools.outcomes._cli_adapter import _build_click_command

    surface("cli")
    path = BY_NAME["http_429"]
    tool = dataclasses.replace(
        OUTCOMES["keel_strategy_get"],
        handler=lambda args, ctx: (_ for _ in ()).throw(path.build()),
    )
    command = _build_click_command(tool)

    def run(state: Level1State) -> dict:
        with level1_context(state):
            result = CliRunner().invoke(command, ["str_abc", "--format", "json"])
        assert result.exit_code == path.build().exit_code, result.output
        err = getattr(result, "stderr", None) or result.output
        return json.loads(err[err.index("{") :])

    off, on = run(LEVEL1_OFF), run(ON)
    assert not set(REFUSAL_FIELDS) & set(off)
    assert on["cause"] == "rate_limited" and on["refused"]["tool"] == "keel_strategy_get"
    assert on["next_call"]["tool"] == "keel_strategy_get"
    assert on["next_call"]["args"].get("strategy_id") == "str_abc"
    assert {k: v for k, v in on.items() if k not in REFUSAL_FIELDS} == off


def test_next_call_on_hosted_is_held_to_the_callers_scoped_listing(surface):
    """The hosted server lists a caller only the tools its credential scopes grant (``dispatch.on_list_tools``).
    With that predicate bound (``caller_listing_context``), a ``next_call`` naming a tool the caller's own list
    lacks is not served, while the listed set alone would serve it. Unbound narrows nothing (today's answer)."""
    from keel.errors import caller_listing_context

    surface("listed")
    path = BY_NAME["http_429"]
    with level1_context(ON):
        assert tool_on_surface("keel_backtest_run")
        with caller_listing_context(lambda name: name != "keel_backtest_run"):
            assert not tool_on_surface("keel_backtest_run")
            assert tool_on_surface("keel_strategy_get")
            narrowed = refusal_shape(path.build().to_envelope(), tool=path.tool, args=path.args)
        with caller_listing_context(None):
            wide = refusal_shape(path.build().to_envelope(), tool=path.tool, args=path.args)
    assert wide["next_call"]["tool"] == "keel_backtest_run"
    assert narrowed["next_call"] is None
    assert narrowed["cause"] == wide["cause"] == "rate_limited"


def test_the_cli_prints_the_shape_with_level1_on_and_todays_bytes_off(surface, capsys):
    from keel.output import emit_error

    surface("cli")
    path = BY_NAME["http_429"]
    for fmt in ("json", "human"):
        with level1_context(LEVEL1_OFF):
            emit_error(path.build(), fmt)
            today = capsys.readouterr().err
            emit_error(path.build(), fmt, tool=path.tool, args=path.args)
            assert capsys.readouterr().err == today
        with level1_context(ON):
            emit_error(path.build(), fmt, tool=path.tool, args=path.args)
            shaped = capsys.readouterr().err
        if fmt == "json":
            data = json.loads(shaped)
            assert data["cause"] == "rate_limited"
            # 3C-43 (round 3c, lane D): the CLI's next call is the keel command, beside the tool and its args.
            assert data["next_call"] == {
                "tool": "keel_backtest_run",
                "args": {"strategy_id": "str_abc"},
                "after_s": 15,
                "command": "keel backtest run str_abc",
            }
            assert {k: v for k, v in data.items() if k not in REFUSAL_FIELDS} == json.loads(today)
        else:
            assert shaped.startswith(today.rstrip("\n"))
            assert shaped.rstrip("\n").endswith("next: keel backtest run str_abc")


def test_a_handoff_cause_is_read_from_what_it_asks(surface):
    """``handoff_required`` is one code for three causes: a plan limit, the session's consent, the person's step."""
    surface("full")
    causes = {
        name: _served(BY_NAME[name], ON)["cause"]
        for name in (
            "quota_handoff",
            "paper_slot_handoff",
            "floor_handoff",
            "live_scope_handoff",
            "unlinked_account_handoff",
        )
    }
    assert {name: BY_NAME[name].build().error_code for name in causes} == dict.fromkeys(
        causes, "handoff_required"
    )
    assert causes == {
        "quota_handoff": "plan_limit",
        "paper_slot_handoff": "slot_limit",
        "floor_handoff": "clock_limit",
        "live_scope_handoff": "auth_required",
        "unlinked_account_handoff": "user_step",
    }


def test_the_paper_slot_denial_with_no_grant_is_a_locked_part(surface):
    surface("full")
    body = {
        "detail": "No paper on this plan.",
        "code": "plan_feature_unavailable",
        "quota": {"unit": "paper_strategies_max", "kind": "no_cap_grants", "limit": 0},
    }
    with level1_context(ON):
        err = translate_http_error(403, json.dumps(body))
        assert isinstance(err, KeelError) and err.to_envelope()["cause"] == "locked_part"


def test_level1_on_without_a_surface_reads_no_state_it_was_not_given(surface):
    """``_toolsets`` is the one reader of the switch: bound off, nothing is added even on the full profile."""
    surface("full")
    assert _toolsets.level1_state() == LEVEL1_OFF  # the suite's pin (tests/conftest.py)
    envelope = BY_NAME["http_404"].build().to_envelope()
    assert not set(REFUSAL_FIELDS) & set(envelope)
