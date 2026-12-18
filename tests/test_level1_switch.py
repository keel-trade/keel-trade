"""Level 1 behind one switch, in the SDK (quant-direction-and-plans build plan §3; lane D1).

keel-api's ``/v1/me`` carries ``level1: {state, capabilities, hosted_definitions}``. This file holds what the SDK
does with it, on three fake tools built here (no real tool declares level 1 in this lane):

- ``keel_l1_fake_overview``: a level 1 TOOL, ``Level1("overview")``.
- ``keel_l1_fake_local``: a level 1 tool marked local only, ``Level1("records", local_only=True)``.
- ``keel_l1_fake_run``: an ordinary tool with two level 1 INPUTS (``"x-level1": "run_conditions"``), level 1 copy,
  and a handler that sends to a fake service and checks its echo.

What is proven:

- the block is read strictly (missing, off, malformed are off) and, locally, once per process from the caller's
  ``/v1/me``; no credential makes no request; hosted and listed read off unbound;
- a level 1 tool is absent when the block is missing, off, or lacks the capability, and present when on, on the
  local MCP server and on the CLI;
- a level 1 input is unpublished and refused BEFORE any request on an older service, published and sent on a newer
  one, and a service that does not echo it is caught;
- the hosted (listed) definitions are the frozen head for ``reviewed``, with level 1 declared on a real listed tool
  and a fake level 1 tool in the hosted list, and move only for ``new``;
- the default denies: a level 1 tool outside ``LISTED_LEVEL1_TOOLS``, or marked local only, is never on hosted.

Seeded red 2026-12-14 (each reverted by reversing the edit, the file green after each; every other test stayed
green under each seed):

- ``level1_from_me`` reading any block as on: the off, wrong-state and "new while off" parser arms, and the
  older-service local read;
- ``is_tool_loaded`` ignoring the block: the local server's off, on-without-the-capability and missing-block arms
  (the on arm, their control, stays green); ``level1_tool_served`` answering true: the same three for the CLI;
- the guard not raising for an unsupported input: the four "refused before any request" arms (MCP, false-is-not-
  given, the direct call, the CLI), each on ``sent`` being empty;
- ``level1_schema_view`` publishing under ``reviewed``, and the new listed copy riding ``level1_on``: the
  on-but-reviewed head arm alone (unbound and off stay green);
- each of the three local-only holds dropped alone (the listed set, the listed profile, the hosted server):
  ``test_the_local_only_marker``;
- the listed set keeping a level 1 tool named in the reviewed base set: the default-denies arm;
- ``require_applied`` confirming anything: the dropping-service arm and ``test_require_applied``;
- the tool guard not raising: the called-while-off arm; the registration context binding nothing: the hosted-build
  arm.
"""

from __future__ import annotations

import ast
import asyncio
import dataclasses
import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import click
import httpx
import pytest
import respx
from click.testing import CliRunner
from keel.errors import KeelError
from keel.tools.outcomes import OUTCOMES, _l1_local, _toolsets
from keel.tools.outcomes import _bootstrap as _outcomes_bootstrap
from keel.tools.outcomes._base import (
    LEVEL1_INPUT_KEY,
    Level1,
    OutcomeResult,
    OutcomeTool,
    ToolContext,
    level1_given,
    level1_inputs,
    level1_schema_view,
    require_applied,
    without_level1_inputs,
)
from keel.tools.outcomes._cli_adapter import register_all as cli_register_all
from keel.tools.outcomes._mcp_adapter import (
    _make_handler,
    effective_description,
)
from keel.tools.outcomes._mcp_adapter import register_all as mcp_register_all
from keel.tools.outcomes._toolsets import (
    LEVEL1_CAPABILITIES,
    LEVEL1_OFF,
    Level1State,
    is_tool_loaded,
    level1_context,
    level1_from_me,
    level1_on,
    level1_registration_context,
    level1_state,
    listed_profile_tools,
    load_toolsets,
)

from tests._listed_head_fixtures import SURFACE_FIXTURE, listed_hosted_env, listed_surface_snapshot


_outcomes_bootstrap()

API = "http://keel-api.test"
CAPS = frozenset({"overview", "run_conditions", "records"})
ON = Level1State(on=True, capabilities=CAPS)
#: On, but the service lists none of the fakes' capabilities.
ON_OTHER = Level1State(on=True, capabilities=frozenset({"find"}))
NEW = Level1State(on=True, capabilities=CAPS, hosted_definitions="new")
NEW_OTHER = Level1State(on=True, capabilities=frozenset({"find"}), hosted_definitions="new")
ME_ON = {"principal_id": "prn_1", "level1": {"state": "on", "capabilities": sorted(CAPS)}}
#: An older keel-api: no block at all.
ME_OLDER = {"principal_id": "prn_1"}

OVERVIEW, LOCAL, RUN, PLAIN = (
    "keel_l1_fake_overview",
    "keel_l1_fake_local",
    "keel_l1_fake_run",
    "keel_l1_fake_plain",
)
READ = {"readOnlyHint": True, "openWorldHint": False, "destructiveHint": False}
RUN_SCHEMA = {
    "type": "object",
    "properties": {
        "strategy_id": {"type": "string", "description": "The strategy to run."},
        "conditions_of": {
            "type": "string",
            "description": "Run on the conditions of this result.",
            LEVEL1_INPUT_KEY: "run_conditions",
        },
        "pick_today": {
            "type": "boolean",
            "description": "Pick the coins as of today.",
            LEVEL1_INPUT_KEY: "run_conditions",
        },
    },
    "required": ["strategy_id"],
}


def _newer_service(body: dict) -> dict:
    """A keel-api that knows the level 1 inputs: it applies them and says so."""
    return {"ok": True, "applied": {k: v for k, v in body.items() if k != "strategy_id"}}


def _dropping_service(body: dict) -> dict:
    """One of the four route families that drop an input they do not know, without a word."""
    return {"ok": True}


@pytest.fixture
def world():
    """The three fake tools, an ordinary control tool, the requests their handlers sent and the service they send to.
    Every declaration is dropped again afterwards."""
    w = SimpleNamespace(sent=[], service=_newer_service)

    def _ran(_args, _ctx):
        w.sent.append({"ran": True})
        return OutcomeResult(extra={"ran": True})

    def _run(args, _ctx):
        given = level1_given(RUN_SCHEMA, args)
        body = {"strategy_id": args["strategy_id"], **given}
        w.sent.append(body)
        answer = w.service(body)
        require_applied(RUN, given, answer.get("applied"))
        return OutcomeResult(extra={"sent": body})

    def _tool(name, **kw):
        return OutcomeTool(
            name=name,
            cli_path=("l1fake", name.removeprefix("keel_l1_fake_")),
            toolset="read-only",
            description=f"{name}: today's description.",
            input_schema=kw.pop("input_schema", {"type": "object", "properties": {}}),
            annotations=READ,
            handler=kw.pop("handler", _ran),
            **kw,
        )

    w.tools = {
        PLAIN: _tool(PLAIN),
        OVERVIEW: _tool(OVERVIEW, level1=Level1("overview")),
        LOCAL: _tool(LOCAL, level1=Level1("records", local_only=True)),
        RUN: _tool(
            RUN,
            input_schema=RUN_SCHEMA,
            handler=_run,
            listed_description="keel_l1_fake_run: the reviewed listed description.",
            level1_description="keel_l1_fake_run: the level 1 description.",
            listed_level1_description="keel_l1_fake_run: the NEW listed description.",
        ),
    }
    try:
        yield w
    finally:
        for name in (OVERVIEW, LOCAL):
            _toolsets.forget_level1_declaration(name)


@pytest.fixture
def local(monkeypatch, real_local_level1_read):
    """A local full-profile process (the CLI, ``keel mcp serve``), reading its caller's own block: the suite's pin
    of every caller off (``tests/conftest.py``, handoffs/D1.md §9) is lifted for these tests."""
    monkeypatch.delenv("KEEL_EXECUTION_MODE", raising=False)
    monkeypatch.delenv("KEEL_SERVER_PROFILE", raising=False)
    monkeypatch.delenv("KEEL_TOOLSETS", raising=False)
    _l1_local.forget()
    yield
    _l1_local.forget()


def _mcp_tools(tools: dict) -> dict:
    """``{name: served tool}`` of a local MCP server built from ``tools`` in the current level 1 state."""
    from fastmcp import FastMCP

    server = FastMCP("level1-test")
    mcp_register_all(server, tools)
    return {t.name: t for t in asyncio.run(server.list_tools())}


def _mcp_call(tools: dict, name: str, args: dict) -> dict:
    """One call through FastMCP (its own argument validation included), as the envelope the caller reads."""
    from fastmcp import FastMCP

    server = FastMCP("level1-test")
    mcp_register_all(server, tools)
    result = asyncio.run(server.call_tool(name, args))
    return json.loads(result.content[0].text)


def _cli(tools: dict) -> click.Group:
    root = click.Group("keel")
    cli_register_all(root, tools)
    return root


def _cli_commands(root: click.Group) -> set[str]:
    group = root.commands.get("l1fake")
    return set(group.commands) if isinstance(group, click.Group) else set()


# ── The block is read strictly ───────────────────────────────────────────────


@pytest.mark.parametrize(
    "me",
    [
        None,
        [],
        {},
        ME_OLDER,
        {"level1": None},
        {"level1": "on"},
        {"level1": {"state": "off", "capabilities": [], "hosted_definitions": "reviewed"}},
        {"level1": {"state": "ON", "capabilities": ["overview"]}},
        {"level1": {"state": True, "capabilities": ["overview"]}},
        {"level1": {"state": "on"}},
        {"level1": {"state": "on", "capabilities": "overview"}},
        {"level1": {"state": "on", "capabilities": ["overview", 1]}},
        # keel-api never serves "new" with the switch off; if a body did, it is still off.
        {"level1": {"state": "off", "capabilities": ["overview"], "hosted_definitions": "new"}},
    ],
)
def test_a_missing_off_or_unreadable_block_is_off(me):
    assert level1_from_me(me) == LEVEL1_OFF
    assert LEVEL1_OFF.supports() is False and LEVEL1_OFF.hosted_new is False


def test_an_on_block_is_read_whole():
    state = level1_from_me(
        {
            "level1": {
                "state": "on",
                "capabilities": ["overview", "later_thing"],
                "hosted_definitions": "new",
            }
        }
    )
    assert state.on and state.hosted_new
    assert state.supports() and state.supports("overview") and not state.supports("records")
    # A capability this SDK does not know yet is kept, not an error: a newer service may list more.
    assert "later_thing" in state.capabilities
    reviewed = level1_from_me(
        {"level1": {"state": "on", "capabilities": [], "hosted_definitions": "x"}}
    )
    assert reviewed.on and not reviewed.hosted_new and not reviewed.supports("overview")


def test_a_typo_cannot_read_as_off():
    with pytest.raises(ValueError, match="not a level 1 capability"):
        level1_on("overveiw")
    with pytest.raises(ValueError, match="not a level 1 capability"):
        Level1("overveiw")
    with pytest.raises(ValueError):
        Level1State(on=False, capabilities=frozenset({"overview"}))
    with pytest.raises(ValueError):
        Level1State(on=False, hosted_definitions="new")


def test_the_sdk_knows_exactly_keel_apis_capabilities():
    """The SDK's list is keel-api's (lane D0), read from its source (the SDK venv does not import keel-api), plus
    the names handed to keel-api that it does not serve yet. Neither side may know a name the other has never
    heard of, and a name keel-api now serves is no longer pending."""
    from keel.tools.outcomes._toolsets import LEVEL1_PENDING_CAPABILITIES as PENDING

    source = Path(__file__).resolve().parents[4] / "services/keel-api/src/utils/level1_flag.py"
    if not source.exists():
        pytest.skip("not in the monorepo (the public mirror ships the SDK alone)")
    served: tuple[str, ...] = ()
    for node in ast.walk(ast.parse(source.read_text())):
        if (
            isinstance(node, ast.AnnAssign)
            and getattr(node.target, "id", "") == "LEVEL1_CAPABILITIES"
        ):
            served = tuple(ast.literal_eval(node.value))
    assert len(served) >= 9, served  # not vacuous: the constant was found and read
    assert set(served) | PENDING == LEVEL1_CAPABILITIES, (
        "keel-api's LEVEL1_CAPABILITIES and _toolsets.LEVEL1_CAPABILITIES differ: hand lane D1 the name "
        f"(handoffs/D1.md §7). Only keel-api: {sorted(set(served) - LEVEL1_CAPABILITIES)}; only the SDK, and "
        f"not marked pending: {sorted(LEVEL1_CAPABILITIES - set(served) - PENDING)}"
    )
    assert not PENDING & set(served), (
        f"keel-api now serves {sorted(PENDING & set(served))}: take them out of "
        "_toolsets.LEVEL1_PENDING_CAPABILITIES (they stay in LEVEL1_CAPABILITIES)."
    )


def test_a_pending_capability_is_known_and_off_for_every_caller(local):
    """A tool may be written against a name keel-api does not serve yet: it is known (no error), and off even for
    a caller whose block is on, because no block lists it."""
    from keel.tools.outcomes._toolsets import LEVEL1_PENDING_CAPABILITIES as PENDING

    everything_served = Level1State(on=True, capabilities=LEVEL1_CAPABILITIES - PENDING)
    for name in PENDING:
        assert Level1(name).capability == name
        with level1_context(everything_served):
            assert level1_on(name) is False and level1_on() is True


# ── The local read ───────────────────────────────────────────────────────────


@pytest.fixture
def caller(monkeypatch, local):
    monkeypatch.setenv("KEEL_API_KEY", "keel_test_key")
    monkeypatch.setenv("KEEL_API_URL", API)


def test_a_local_caller_reads_its_own_block_once(caller):
    with respx.mock(assert_all_called=True) as mock:
        route = mock.get(f"{API}/v1/me").mock(return_value=httpx.Response(200, json=ME_ON))
        assert level1_state() == ON
        assert level1_on() and level1_on("overview") and not level1_on("find")
        assert level1_state().hosted_new is False  # a local surface never reads the hosted value
        assert route.call_count == 1  # one request per process


def test_an_older_service_reads_off_and_the_answer_is_cached(caller):
    with respx.mock(assert_all_called=True) as mock:
        route = mock.get(f"{API}/v1/me").mock(return_value=httpx.Response(200, json=ME_OLDER))
        assert level1_state() == LEVEL1_OFF
        _l1_local.forget()  # a new process within the TTL reads the disk, not the API
        assert level1_state() == LEVEL1_OFF
        assert route.call_count == 1


def test_no_credential_is_signed_out_on_and_makes_no_request(monkeypatch, local):
    """RW-55 (QD-115, QD-117): signed out, a local surface reads level 1 on with what keel-api serves when on, so
    ``keel --help`` lists ``find``, ``get`` and the other level 1 commands before the sign-in; no request is made."""
    from keel.tools.outcomes._toolsets import LEVEL1_PENDING_CAPABILITIES as PENDING

    monkeypatch.delenv("KEEL_API_KEY", raising=False)
    with respx.mock(assert_all_mocked=True) as mock:
        state = level1_state()
        assert state.on and state.capabilities == LEVEL1_CAPABILITIES - PENDING
        assert level1_on("find") and not any(level1_on(name) for name in PENDING)
        assert mock.calls.call_count == 0


def test_signed_out_help_lists_the_level1_commands(monkeypatch, local):
    """The CLI built signed out (the real read, no credential) serves the level 1 commands RW-55 found missing."""
    import click

    from keel.tools.outcomes import OUTCOMES
    from keel.tools.outcomes._cli_adapter import register_all

    monkeypatch.delenv("KEEL_API_KEY", raising=False)
    root = click.Group("keel", help="Keel.")
    register_all(root, OUTCOMES)
    names = set(root.list_commands(click.Context(root)))
    assert {"find", "get", "markets", "overview", "record"} <= names, sorted(names)


def test_a_failed_read_keeps_the_last_good_answer_else_off(caller, monkeypatch):
    with respx.mock() as mock:
        mock.get(f"{API}/v1/me").mock(return_value=httpx.Response(503))
        assert level1_state() == LEVEL1_OFF  # nothing on disk: could not tell is never on
    _l1_local.forget()
    with respx.mock() as mock:
        mock.get(f"{API}/v1/me").mock(return_value=httpx.Response(200, json=ME_ON))
        assert level1_state() == ON
    _l1_local.forget()
    monkeypatch.setattr(_l1_local, "TTL_S", -1)  # the disk answer is stale: the API is asked again
    with respx.mock() as mock:
        mock.get(f"{API}/v1/me").mock(return_value=httpx.Response(503))
        assert level1_state() == ON


@pytest.mark.parametrize(
    "env", [{"KEEL_EXECUTION_MODE": "hosted"}, {"KEEL_SERVER_PROFILE": "listed"}]
)
def test_hosted_and_listed_read_off_unbound_with_no_request(caller, monkeypatch, env):
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    with respx.mock(assert_all_called=False) as mock:
        mock.get(f"{API}/v1/me").mock(return_value=httpx.Response(200, json=ME_ON))
        assert level1_state() == LEVEL1_OFF
        assert mock.calls.call_count == 0
        with level1_context(NEW):  # a bound state always wins
            assert level1_state() == NEW


# ── A level 1 tool ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "state, present",
    [(LEVEL1_OFF, False), (ON_OTHER, False), (ON, True)],
    ids=["off", "on-without-the-capability", "on"],
)
def test_a_level1_tool_follows_the_block_on_the_local_server_and_the_cli(
    world, local, state, present
):
    with level1_context(state):
        served = set(_mcp_tools(world.tools))
        commands = _cli_commands(_cli(world.tools))
    assert PLAIN in served and "plain" in commands  # not vacuous: an ordinary tool is always there
    assert (OVERVIEW in served) is present
    assert ("overview" in commands) is present
    # The local-only tool is a local tool: it follows the block the same way here.
    assert (LOCAL in served) is present and ("local" in commands) is present


def test_a_level1_tool_is_absent_when_the_block_is_missing(world, caller):
    """Unbound: the local read itself, against an older keel-api that serves no block."""
    with respx.mock(assert_all_called=True) as mock:
        mock.get(f"{API}/v1/me").mock(return_value=httpx.Response(200, json=ME_OLDER))
        served = set(_mcp_tools(world.tools))
        commands = _cli_commands(_cli(world.tools))
    assert PLAIN in served and OVERVIEW not in served and LOCAL not in served
    assert commands == {"plain", "run"}


def test_a_level1_tool_is_present_when_the_callers_own_block_is_on(world, caller):
    with respx.mock(assert_all_called=True) as mock:
        mock.get(f"{API}/v1/me").mock(return_value=httpx.Response(200, json=ME_ON))
        assert {OVERVIEW, LOCAL, PLAIN, RUN} <= set(_mcp_tools(world.tools))
        assert _cli_commands(_cli(world.tools)) == {"plain", "run", "overview", "local"}


def test_no_tool_without_a_declaration_reads_the_switch(world, caller):
    """A surface with nothing declared makes no new request: only a declared tool asks."""
    plain = {PLAIN: world.tools[PLAIN]}
    with respx.mock(assert_all_mocked=True) as mock:
        assert set(_mcp_tools(plain)) == {PLAIN}
        assert _cli_commands(_cli(plain)) == {"plain"}
        assert mock.calls.call_count == 0


def test_a_level1_tool_called_while_off_is_refused_before_it_runs(world, local):
    """A host holding an older catalogue calls a tool its account no longer has."""
    with level1_context(ON):
        handler = _make_handler(world.tools[OVERVIEW], load_toolsets())
        assert json.loads(handler())["ran"] is True
    assert world.sent == [{"ran": True}]
    with level1_context(LEVEL1_OFF):
        refused = json.loads(handler())
    assert refused["code"] == "tool_not_found"
    assert refused["detail"] == {"reason": "level1_off", "tool": OVERVIEW}
    assert "not available for this account yet" in refused["message"]
    assert world.sent == [{"ran": True}]  # nothing ran the second time


# ── A level 1 input ──────────────────────────────────────────────────────────


def test_a_level1_input_is_declared_on_its_property(world):
    assert level1_inputs(RUN_SCHEMA) == {
        "conditions_of": "run_conditions",
        "pick_today": "run_conditions",
    }
    today = without_level1_inputs(world.tools[RUN].input_schema)
    assert set(today["properties"]) == {"strategy_id"} and today["required"] == ["strategy_id"]
    plain = world.tools[PLAIN].input_schema
    assert (
        level1_schema_view(plain) is plain
    )  # nothing declared: the same object, so nothing can move


@pytest.mark.parametrize(
    "state, published",
    [(LEVEL1_OFF, False), (ON_OTHER, False), (ON, True)],
    ids=["older-service", "on-without-the-capability", "newer-service"],
)
def test_a_level1_input_is_published_only_when_supported(world, local, state, published):
    with level1_context(state):
        schema = _mcp_tools(world.tools)[RUN].parameters
        described = effective_description(world.tools[RUN])
        help_text = CliRunner().invoke(_cli(world.tools), ["l1fake", "run", "--help"]).output
    assert "strategy_id" in schema["properties"]  # not vacuous
    assert ("conditions_of" in schema["properties"]) is published
    assert ("--conditions-of" in help_text) is published
    assert ("--pick-today" in help_text) is published
    assert LEVEL1_INPUT_KEY not in json.dumps(schema)  # the marker is never published
    # The level 1 copy rides the switch itself, not a capability.
    assert described == (
        "keel_l1_fake_run: the level 1 description."
        if state.on
        else "keel_l1_fake_run: today's description."
    )


def test_off_the_schema_and_copy_are_exactly_todays(world, local):
    """Off equals today: the published schema is the one the tool would have with the input never written."""
    never_written = dataclasses.replace(
        world.tools[RUN],
        input_schema={
            "type": "object",
            "properties": {"strategy_id": deepcopy(RUN_SCHEMA["properties"]["strategy_id"])},
            "required": ["strategy_id"],
        },
        level1_description=None,
        listed_level1_description=None,
    )
    with level1_context(LEVEL1_OFF):
        with_input = _mcp_tools(world.tools)[RUN]
        without = _mcp_tools({RUN: never_written})[RUN]
    assert with_input.parameters == without.parameters
    assert with_input.description == without.description
    assert json.dumps(with_input.parameters, sort_keys=False) == json.dumps(
        without.parameters, sort_keys=False
    )


def test_on_an_older_service_a_level1_input_is_refused_before_any_request(world, local):
    with level1_context(LEVEL1_OFF):
        refused = _mcp_call(world.tools, RUN, {"strategy_id": "str_1", "conditions_of": "btr_1"})
    assert world.sent == []  # refused BEFORE the handler sent anything
    assert refused["code"] == "usage_error"
    assert refused["detail"] == {
        "reason": "level1_input_unsupported",
        "inputs": ["conditions_of"],
        "capabilities": ["run_conditions"],
    }
    assert (
        "`conditions_of` is not supported by this Keel service for this account yet"
        in refused["message"]
    )
    assert "nothing was sent" in refused["message"]


def test_on_a_newer_service_a_level1_input_is_sent_and_its_echo_checked(world, local):
    with level1_context(ON):
        ok = _mcp_call(world.tools, RUN, {"strategy_id": "str_1", "conditions_of": "btr_1"})
    assert world.sent == [{"strategy_id": "str_1", "conditions_of": "btr_1"}]
    assert ok["sent"] == {"strategy_id": "str_1", "conditions_of": "btr_1"}


def test_without_the_input_the_call_is_todays_on_either_service(world, local):
    for state in (LEVEL1_OFF, ON):
        with level1_context(state):
            ok = _mcp_call(world.tools, RUN, {"strategy_id": "str_1"})
        assert ok["sent"] == {"strategy_id": "str_1"}
    assert world.sent == [{"strategy_id": "str_1"}] * 2


def test_false_is_not_given_so_it_is_dropped_not_refused(world, local):
    with level1_context(LEVEL1_OFF):
        ok = _mcp_call(world.tools, RUN, {"strategy_id": "str_1", "pick_today": False})
        refused = _mcp_call(world.tools, RUN, {"strategy_id": "str_1", "pick_today": True})
    assert ok["sent"] == {"strategy_id": "str_1"}  # never sent to a service that does not know it
    assert refused["detail"]["inputs"] == ["pick_today"]
    assert world.sent == [{"strategy_id": "str_1"}]


def test_a_service_that_lists_the_capability_but_drops_the_input_is_caught(world, local):
    """The echo: one of the route families that drops what it does not know answers with no ``applied``."""
    world.service = _dropping_service
    with level1_context(ON):
        caught = _mcp_call(world.tools, RUN, {"strategy_id": "str_1", "conditions_of": "btr_1"})
        plain = _mcp_call(world.tools, RUN, {"strategy_id": "str_1"})
    assert caught["code"] == "unexpected_response"
    assert caught["detail"] == {"reason": "level1_not_applied", "inputs": ["conditions_of"]}
    assert "did not confirm it applied `conditions_of`" in caught["message"]
    assert plain["sent"] == {"strategy_id": "str_1"}  # nothing sent, nothing to check


def test_require_applied():
    require_applied("t", {}, None)  # nothing sent: nothing checked
    require_applied("t", {"a": 1}, {"a": "normalised", "b": 2})
    with pytest.raises(KeelError) as missing:
        require_applied("t", {"a": 1, "b": 2}, {"a": 1})
    assert missing.value.detail == {"reason": "level1_not_applied", "inputs": ["b"]}
    with pytest.raises(KeelError):
        require_applied("t", {"a": 1}, "applied")  # an echo that is not an object confirms nothing
    with pytest.raises(KeelError):
        require_applied("t", {"a": 1}, {"a": 2}, exact=True)
    require_applied("t", {"a": 1}, {"a": 1}, exact=True)


def test_a_direct_call_of_the_handler_is_guarded_too(world, local):
    tool = world.tools[RUN]
    with level1_context(LEVEL1_OFF), pytest.raises(KeelError) as refused:
        tool.handler({"strategy_id": "str_1", "conditions_of": "btr_1"}, ToolContext())
    assert refused.value.error_code == "usage_error" and world.sent == []
    with level1_context(ON):
        tool.handler({"strategy_id": "str_1", "conditions_of": "btr_1"}, ToolContext())
    assert world.sent == [{"strategy_id": "str_1", "conditions_of": "btr_1"}]


def test_an_unknown_argument_is_still_unexpected_and_names_no_unsupported_input(world, local):
    with level1_context(LEVEL1_OFF):
        handler = _make_handler(world.tools[RUN], load_toolsets())
        off = json.loads(handler(strategy_id="str_1", nonsense=1))
    assert off["code"] == "usage_error" and "unexpected argument(s) nonsense" in off["message"]
    assert "(known: strategy_id)" in off["message"]  # today's words: the dark input is not named
    with level1_context(ON):
        on = json.loads(handler(strategy_id="str_1", nonsense=1))
    assert "(known: conditions_of, pick_today, strategy_id)" in on["message"]
    assert world.sent == []


def test_the_cli_refuses_an_unsupported_input_in_words_and_sends_one_that_is_supported(
    world, local
):
    with level1_context(LEVEL1_OFF):
        refused = CliRunner().invoke(
            _cli(world.tools),
            ["l1fake", "run", "str_1", "--conditions-of", "btr_1", "--format", "json"],
        )
        plain = CliRunner().invoke(
            _cli(world.tools), ["l1fake", "run", "str_1", "--format", "json"]
        )
    assert refused.exit_code == 2 and "No such option" not in refused.output
    assert "is not supported by this Keel service for this account yet" in refused.output
    assert plain.exit_code == 0, plain.output
    assert world.sent == [{"strategy_id": "str_1"}]  # only the plain call sent anything
    with level1_context(ON):
        sent = CliRunner().invoke(
            _cli(world.tools),
            ["l1fake", "run", "str_1", "--conditions-of", "btr_1", "--pick-today"],
        )
    assert sent.exit_code == 0, sent.output
    assert world.sent[-1] == {"strategy_id": "str_1", "conditions_of": "btr_1", "pick_today": True}


@pytest.mark.parametrize(
    "schema, said",
    [
        (
            {"properties": {"a": {"type": "string", LEVEL1_INPUT_KEY: "overveiw"}}},
            "not a level 1 capability",
        ),
        (
            {
                "properties": {"a": {"type": "string", LEVEL1_INPUT_KEY: "overview"}},
                "required": ["a"],
            },
            "never required",
        ),
        (
            {"properties": {"a": {"type": "string", "default": "x", LEVEL1_INPUT_KEY: "overview"}}},
            "declares no default",
        ),
        (
            {
                "properties": {
                    "config": {
                        "type": "object",
                        "properties": {"deep": {"type": "string", LEVEL1_INPUT_KEY: "overview"}},
                    }
                }
            },
            "below the top level",
        ),
    ],
    ids=["typo", "required", "default", "nested"],
)
def test_a_level1_input_declared_wrongly_is_refused_at_import(schema, said):
    with pytest.raises(ValueError, match=said):
        OutcomeTool(
            name="keel_l1_fake_bad",
            cli_path=("l1fake", "bad"),
            toolset="read-only",
            description="bad",
            input_schema={"type": "object", **schema},
            annotations=READ,
            handler=lambda a, c: OutcomeResult(),
        )


# ── The hosted (listed) definitions ──────────────────────────────────────────


def _extended_backtest_run():
    """The real, listed ``keel_backtest_run`` with a level 1 input and new hosted copy declared on it."""
    tool = OUTCOMES["keel_backtest_run"]
    extra = {
        "type": "string",
        "description": "Run on the conditions of this result.",
        LEVEL1_INPUT_KEY: "run_conditions",
    }

    def _with(schema):
        out = deepcopy(schema)
        out["properties"]["conditions_of"] = dict(extra)
        return out

    return dataclasses.replace(
        tool,
        input_schema=_with(tool.input_schema),
        listed_input_schema=_with(tool.listed_input_schema),
        listed_level1_description="Runs a backtest. The NEW hosted description.",
    )


@pytest.fixture
def hosted_world(world, monkeypatch):
    """The real registry with level 1 declared in it: a level 1 input and new copy on the listed
    ``keel_backtest_run``, the fake level 1 tools registered, and BOTH fakes named in the hosted list (the
    local-only one by mistake, which the marker must hold off)."""
    assert OUTCOMES["keel_backtest_run"].listed_input_schema is not None
    monkeypatch.setitem(OUTCOMES, "keel_backtest_run", _extended_backtest_run())
    monkeypatch.setitem(OUTCOMES, OVERVIEW, world.tools[OVERVIEW])
    monkeypatch.setitem(OUTCOMES, LOCAL, world.tools[LOCAL])
    monkeypatch.setattr(_toolsets, "LISTED_LEVEL1_TOOLS", frozenset({OVERVIEW, LOCAL}))
    return world


def _head():
    return json.loads(SURFACE_FIXTURE.read_text())


def _carries_listed_level1_copy(names) -> set[str]:
    """Those of ``names`` that declare new hosted copy (``listed_level1_description``; the base list's are whole
    texts, so each moves for a ``new`` caller)."""
    return {n for n in names if OUTCOMES[n].listed_level1_description is not None}


def _but_description(tool: dict) -> dict:
    return {k: v for k, v in tool.items() if k != "description"}


def _head_tool(name: str) -> dict:
    return next(t for t in _head()["tools"] if t["name"] == name)


@pytest.mark.parametrize("state", [None, LEVEL1_OFF, ON], ids=["unbound", "off", "on-but-reviewed"])
def test_the_hosted_definitions_are_the_frozen_head_unless_new(hosted_world, state):
    """Off equals today, with level 1 declared: the reviewed listing is the head fixture, tool for tool."""
    head = _head()
    if state is None:
        served = listed_surface_snapshot()
    else:
        with level1_context(state):
            served = listed_surface_snapshot()
    assert served["tool_count"] == head["tool_count"] == 29
    assert served["tools"] == head["tools"]
    assert served["instructions"] == head["instructions"]
    assert served["card_resources"] == head["card_resources"]


def test_the_hosted_definitions_are_new_for_new(hosted_world):
    head = {t["name"]: t for t in _head()["tools"]}
    with level1_context(NEW):
        served = {t["name"]: t for t in listed_surface_snapshot()["tools"]}
    assert set(served) - set(head) == {
        OVERVIEW
    }  # the hosted level 1 tool; the local-only one never
    assert LOCAL not in served
    run = served["keel_backtest_run"]
    assert run["description"] == "Runs a backtest. The NEW hosted description."
    assert run["description"] != head["keel_backtest_run"]["description"]
    assert "conditions_of" in run["inputSchema"]["properties"]
    assert "conditions_of" not in head["keel_backtest_run"]["inputSchema"]["properties"]
    assert LEVEL1_INPUT_KEY not in json.dumps(served)
    # Nothing else moved but the description of a tool that carries new hosted copy (QD-85, lane R3-F): every
    # other tool is the head's, byte for byte, and those differ from the head in their description only.
    copy = _carries_listed_level1_copy(head) - {"keel_backtest_run"}
    moved = sorted(n for n in head if n != "keel_backtest_run" and served[n] != head[n])
    assert moved == sorted(copy) and len(head) == 29 and copy
    for name in copy:
        assert _but_description(served[name]) == _but_description(head[name]), name


def test_new_without_the_capability_lists_neither_the_tool_nor_the_input(hosted_world):
    head = {t["name"]: t for t in _head()["tools"]}
    with level1_context(NEW_OTHER):
        served = {t["name"]: t for t in listed_surface_snapshot()["tools"]}
    assert set(served) == set(head)
    assert "conditions_of" not in served["keel_backtest_run"]["inputSchema"]["properties"]


def test_the_default_denies_a_level1_tool_the_hosted_list_does_not_name(hosted_world, monkeypatch):
    monkeypatch.setattr(_toolsets, "LISTED_LEVEL1_TOOLS", frozenset())
    with level1_context(NEW):
        served = {t["name"] for t in listed_surface_snapshot()["tools"]}
    assert OVERVIEW not in served and LOCAL not in served and len(served) == 29
    # Nor does naming it in the reviewed base set put it on hosted.
    monkeypatch.setattr(
        _toolsets, "LISTED_PROFILE_TOOLS", _toolsets.LISTED_PROFILE_TOOLS | {OVERVIEW, LOCAL}
    )
    for state in (LEVEL1_OFF, ON, NEW):
        with level1_context(state), listed_hosted_env():
            assert not {OVERVIEW, LOCAL} & listed_profile_tools()


def test_the_hosted_build_registers_the_listed_level1_tools_and_builds_reviewed_definitions(
    hosted_world,
):
    """What ``services/mcp-server`` ``main`` does: one build every caller shares. The hosted level 1 tool is
    registered (so a caller whose block allows it can call it), the local-only one is not, and every existing
    definition is the reviewed one."""
    from keel.mcp.server import create_server

    head = {t["name"]: t for t in _head()["tools"]}
    with listed_hosted_env(), level1_registration_context():
        built = {t.name: t for t in asyncio.run(create_server().list_tools())}
        assert is_tool_loaded("read-only", frozenset(), name=OVERVIEW) is True
        assert is_tool_loaded("read-only", frozenset(), name=LOCAL) is False
    assert set(built) - set(head) == {OVERVIEW}
    run = built["keel_backtest_run"]
    assert run.description == head["keel_backtest_run"]["description"]
    assert run.parameters == head["keel_backtest_run"]["inputSchema"]


def test_the_local_only_marker(world, local, monkeypatch):
    # The fake local-only tool, beside the registry's own (keel_series, keel_shares_end); the hostable one is not.
    real = {name for name in OUTCOMES if name in _toolsets._LEVEL1_DECLARED}
    assert _l1_local.local_only_tools() - real == {LOCAL}
    assert OVERVIEW not in _l1_local.local_only_tools()
    assert world.tools[LOCAL].hostable is False and world.tools[OVERVIEW].hostable is True
    monkeypatch.setattr(_toolsets, "LISTED_LEVEL1_TOOLS", frozenset({OVERVIEW, LOCAL}))
    with level1_context(NEW):
        assert (
            is_tool_loaded("read-only", load_toolsets(), name=LOCAL) is True
        )  # local: it is a local tool
        monkeypatch.setenv("KEEL_EXECUTION_MODE", "hosted")
        assert is_tool_loaded("read-only", load_toolsets(), name=LOCAL) is False
        monkeypatch.setenv("KEEL_SERVER_PROFILE", "listed")
        assert is_tool_loaded("read-only", load_toolsets(), name=LOCAL) is False
        assert is_tool_loaded("read-only", load_toolsets(), name=OVERVIEW) is True  # the control
        # Each hold is its own: the listed SET never carries it ...
        assert listed_profile_tools() & {OVERVIEW, LOCAL} == {OVERVIEW}
        # ... and a listed profile that is not hosted refuses it whatever the set says.
        monkeypatch.delenv("KEEL_EXECUTION_MODE")
        monkeypatch.setattr(_toolsets, "listed_profile_tools", lambda: frozenset({OVERVIEW, LOCAL}))
        assert is_tool_loaded("read-only", load_toolsets(), name=LOCAL) is False
        assert is_tool_loaded("read-only", load_toolsets(), name=OVERVIEW) is True
    # A local-only write tool needs no hosted rate tier; a hostable one still must declare it.
    write = {"readOnlyHint": False, "openWorldHint": False, "destructiveHint": False}
    kw = dict(
        cli_path=("l1fake", "w"),
        toolset="read-only",
        description="w",
        input_schema={},
        annotations=write,
    )
    try:
        OutcomeTool(
            name=LOCAL, handler=lambda a, c: OutcomeResult(), level1=Level1(local_only=True), **kw
        )
        with pytest.raises(ValueError, match="rate_tier"):
            OutcomeTool(name=OVERVIEW, handler=lambda a, c: OutcomeResult(), level1=Level1(), **kw)
    finally:
        _toolsets.forget_level1_declaration(LOCAL)


def _listed_level1_problems() -> list[str]:
    """What is wrong with ``LISTED_LEVEL1_TOOLS`` against the registry: a name that is not a registered level 1
    tool, or one marked local only."""
    problems = []
    for name in sorted(_toolsets.LISTED_LEVEL1_TOOLS):
        declared = _toolsets.level1_declaration(name)
        if name not in OUTCOMES or declared is None:
            problems.append(f"{name}: not a registered level 1 tool")
        elif declared.local_only:
            problems.append(f"{name}: marked local only")
    return problems


def test_the_hosted_list_names_only_hostable_level1_tools(hosted_world, monkeypatch):
    # The check can fail: the fixture's list names the local-only fake, and a name nobody registered.
    monkeypatch.setattr(
        _toolsets, "LISTED_LEVEL1_TOOLS", frozenset({OVERVIEW, LOCAL, "keel_no_such_tool"})
    )
    assert _listed_level1_problems() == [
        f"{LOCAL}: marked local only",
        "keel_no_such_tool: not a registered level 1 tool",
    ]
    monkeypatch.undo()
    # The real list, as landed (empty in this lane; every later line is held to this).
    assert _listed_level1_problems() == []
    assert not _toolsets.LISTED_LEVEL1_TOOLS & _l1_local.local_only_tools()


# ── The submitted definition (the ChatGPT builder's fourth axis) ─────────────


@pytest.fixture
def builder():
    """``build_chatgpt_submission``, from the repo (the public mirror ships the SDK without it)."""
    import importlib
    import sys

    here = Path(__file__).resolve().parents[4] / "projects/fable/agent-first-build/submission"
    if not (here / "build_chatgpt_submission.py").exists():
        pytest.skip("not in the monorepo (the submission builder is not shipped with the SDK)")
    sys.path.insert(0, str(here))
    try:
        yield importlib.import_module("build_chatgpt_submission")
    finally:
        sys.path.remove(str(here))


def test_what_is_submitted_has_level1_on_and_the_off_surface_never_touches_it(builder):
    # QD-115, QD-117: level 1 ships on for every account, so the submitted files (the 1.4.0 package) carry the new
    # definitions; the level 1 off surface of the 1.3 listing builds beside them, never over them.
    submitted = builder.AS_SUBMITTED
    assert submitted.level1 is True
    assert submitted.label() == (
        "listed profile, ChatGPT host, paper + screens + research on; level 1, the new definitions"
    )
    assert submitted.outputs() == (builder.OUTPUT, builder.TOOLS_MD)
    off = dataclasses.replace(submitted, level1=False)
    assert off.label() == "listed profile, ChatGPT host, paper + screens + research on"
    assert {p.parent for p in off.outputs()} == {builder.LEVEL1_OFF_DIR}
    assert not set(off.outputs()) & {builder.OUTPUT, builder.TOOLS_MD}


def test_the_builder_serves_the_new_definitions_as_submitted_and_the_reviewed_ones_level1_off(
    builder, hosted_world, monkeypatch
):
    """With level 1 declared on the listed ``keel_backtest_run``, what the builder builds for the surface as
    submitted is the new description (level 1 on, QD-117); ``level1=False`` still builds the reviewed one. A hosted
    level 1 tool with no written justification is refused, never written into a package."""
    reviewed_text = _head_tool("keel_backtest_run")["description"]
    monkeypatch.setattr(_toolsets, "LISTED_LEVEL1_TOOLS", frozenset())
    off = dataclasses.replace(builder.AS_SUBMITTED, level1=False)
    submitted = builder._tool_rows(off)
    assert len(submitted) == 38 and OVERVIEW not in submitted
    assert submitted["keel_backtest_run"]["description"] == reviewed_text
    new = builder._tool_rows(builder.AS_SUBMITTED)
    assert set(new) == set(submitted)
    assert new["keel_backtest_run"]["description"] == "Runs a backtest. The NEW hosted description."
    moved = {n for n in new if new[n] != submitted[n]}
    # keel_backtest_run, and the tools with new hosted copy (QD-85) whose copy on this list carries the edited text.
    assert "keel_backtest_run" in moved and moved <= {
        "keel_backtest_run"
    } | _carries_listed_level1_copy(new)
    assert len(moved) > 1
    for name in moved - {"keel_backtest_run"}:
        assert _but_description(new[name]) == _but_description(submitted[name]), name
    monkeypatch.setattr(_toolsets, "LISTED_LEVEL1_TOOLS", frozenset({OVERVIEW}))
    with pytest.raises(ValueError, match="justifications do not cover exactly the served tools"):
        builder._tool_rows(builder.AS_SUBMITTED)
    assert OVERVIEW not in builder._tool_rows(off)  # level 1 off: never listed


# ── The suite's own caller ───────────────────────────────────────────────────


def _declares_level1(outcomes: dict) -> list[str]:
    return sorted(
        name
        for name, tool in outcomes.items()
        if tool.level1 is not None
        or tool.level1_description is not None
        or level1_inputs(tool.input_schema)
    )


def test_the_suite_pins_its_caller_off_once_a_tool_declares_level1(world):
    """From the first registered tool that declares level 1, importing the CLI reads the caller's ``/v1/me``. The
    suite must then run as a caller level 1 is off for, pinned in ``tests/conftest.py`` as Research and xyz are
    (the lines are in ``handoffs/D1.md`` §9). Until a tool declares it, nothing reads the switch."""
    assert _declares_level1(world.tools) == [LOCAL, OVERVIEW, RUN]  # the finder finds a declaration
    declared = _declares_level1(OUTCOMES)
    if not declared:
        return
    import tests.conftest as conftest

    assert hasattr(conftest, "_REAL_LOCAL_LEVEL1"), (
        f"{declared} declare level 1 and tests/conftest.py does not pin the suite's caller off: add the lines "
        "in handoffs/D1.md §9 (a logged-in machine would otherwise read its own /v1/me at collection)."
    )
