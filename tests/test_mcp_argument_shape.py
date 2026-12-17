"""Q-8739 (agent tool audit F1): how the MCP adapter answers a wrong-shaped argument.

Every arm drives the real hosted path — ``keel.mcp.server.create_server()`` and an in-process FastMCP client, the
listed profile with Research served — because the defects lived in the layer a direct handler call skips: FastMCP
validates against the signature the adapter synthesises (``_mcp_adapter._json_type_to_py``), not the published
schema. Network: every request is recorded and answered 404, so a call that passes argument validation ends in a
``not_found`` envelope after its body was recorded.

Seeded reds (each reversed by reversing the edit; evidence in Q-8739):
- drop the ``oneOf``/``anyOf`` arm of ``_json_type_to_py`` -> the census and the costs-object arms red;
- drop ``as_one_item_lists`` from ``run_with_keel_validation`` -> the bare-subject arm reds;
- ``union_missing_words`` returning None -> the missing-slippage arm reds (the call reaches keel-api);
- ``usage_call`` returning None -> the worked-call arm reds (``args`` is ``{}`` again);
- the shape reason never chosen -> the reason arm reds.
"""

from __future__ import annotations

import asyncio
import json
import os
from contextlib import contextmanager
from unittest import mock

import pytest


API = "https://api.example.test"
SUBJECT = 'Strategy("str_abc@3")'
_ENV = (
    "KEEL_SERVER_PROFILE",
    "KEEL_EXECUTION_MODE",
    "KEEL_CARD_META_MOVE",
    "KEEL_NONVIEW_TEXT_ONLY",
)


@contextmanager
def _hosted(profile: str = "listed"):
    from keel.hosting import bind_request_credentials, clear_request_credentials
    from keel.tools.outcomes._toolsets import research_served_context

    saved = {k: os.environ.get(k) for k in _ENV}
    for k in _ENV:
        os.environ.pop(k, None)
    os.environ.update(
        KEEL_SERVER_PROFILE=profile,
        KEEL_EXECUTION_MODE="hosted",
        KEEL_CARD_META_MOVE="1",
        KEEL_NONVIEW_TEXT_ONLY="1",
    )
    token = bind_request_credentials(token="tok_test", api_url=API)
    try:
        with research_served_context(True):
            yield
    finally:
        clear_request_credentials(token)
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _call(name: str, args: dict, *, profile: str = "listed") -> tuple[object, list]:
    """(result, the requests the call sent) through the hosted FastMCP path."""
    from keel.errors import NotFoundError

    sent: list = []

    def record(self, method, path, **kwargs):
        sent.append((method, path, kwargs))
        raise NotFoundError(f"Nothing at {path}.")

    async def run():
        from fastmcp import Client
        from keel.mcp.server import create_server

        async with Client(create_server()) as client:
            return await client.call_tool(name, args, raise_on_error=False)

    with _hosted(profile), mock.patch("keel.client.KeelClient._request", record):
        return asyncio.run(run()), sent


def _envelope(result) -> dict:
    structured = result.structured_content
    if isinstance(structured, dict) and "code" in structured:
        return structured
    if isinstance(structured, dict) and isinstance(structured.get("result"), str):
        return json.loads(structured["result"])
    text = "\n".join(getattr(c, "text", "") for c in result.content)
    return json.loads(text[text.index("{") :] if not text.lstrip().startswith("{") else text)


def _text(result) -> str:
    return "\n".join(getattr(c, "text", "") for c in result.content)


# ── the synthesized signature admits every JSON type the published schema admits ──


def _json_types(schema: dict) -> set[str]:
    if "enum" in schema:
        kinds = {bool: "boolean", int: "integer", float: "number", str: "string"}
        return {kinds.get(type(v), "?") for v in schema["enum"] if v is not None}
    kind = schema.get("type")
    if isinstance(kind, list):
        return set(kind) - {"null"}
    if isinstance(kind, str):
        return {kind}
    out: set[str] = set()
    for key in ("oneOf", "anyOf"):
        for branch in schema.get(key) or []:
            out |= _json_types(branch)
    return out


_PY_ADMITS = {
    "str": {"string"},
    "int": {"integer"},
    "float": {"number", "integer"},
    "bool": {"boolean"},
    "list": {"array"},
    "dict": {"object"},
}


@pytest.mark.parametrize("profile", ["listed", "full"])
def test_every_parameter_signature_admits_what_its_schema_publishes(profile, monkeypatch):
    """FastMCP refuses, before any Keel code, a value whose JSON type the synthesized annotation does not admit. Until
    Q-8739 a ``oneOf`` parameter fell through to ``str``: the documented ``costs`` object and the screener's object
    ``view`` were refused on every call. Non-vacuity: hundreds of parameters, at least two of them unions."""
    from keel.tools.outcomes import OUTCOMES, _bootstrap
    from keel.tools.outcomes._mcp_adapter import _json_type_to_py, effective_input_schema
    from keel.tools.outcomes._toolsets import research_served_context

    monkeypatch.setenv("KEEL_SERVER_PROFILE", profile)
    _bootstrap()
    checked = unions = 0
    wrong = []
    with research_served_context(True):
        for name, tool in sorted(OUTCOMES.items()):
            for param, schema in effective_input_schema(tool).get("properties", {}).items():
                published = _json_types(schema)
                if not published:
                    continue
                checked += 1
                unions += bool(schema.get("oneOf") or schema.get("anyOf"))
                admits = set().union(
                    *(_PY_ADMITS[m] for m in _json_type_to_py(schema).split(" | "))
                )
                if not published <= admits:
                    wrong.append(
                        (name, param, _json_type_to_py(schema), sorted(published - admits))
                    )
    assert not wrong, wrong
    assert checked > 300 and unions >= 2, (checked, unions)


# ── the two shapes the audit found ──────────────────────────────────────────────


@pytest.mark.parametrize("tool", ["keel_research_plan", "keel_research_run"])
def test_a_bare_subject_is_sent_as_a_one_item_list(tool):
    """Q-8739: ``subjects`` sent as one string reaches keel-api as a one-item list (it was refused "subjects: Input
    should be a valid list." before any handler). Control: text written as a list, and an empty string, are not
    guessed at and are refused as before; a list is sent unchanged."""
    result, sent = _call(tool, {"template": "check", "subjects": SUBJECT})
    assert _envelope(result)["code"] == "not_found", _text(result)
    assert [(m, p) for m, p, _ in sent] == [("POST", "/v1/research/plans")]
    assert sent[0][2]["json"] == {"template": "check", "subjects": [SUBJECT]}

    _, listed_sent = _call(tool, {"template": "check", "subjects": [SUBJECT]})
    assert listed_sent[0][2]["json"] == sent[0][2]["json"]
    for written in (json.dumps([SUBJECT]), ""):
        refused, nothing = _call(tool, {"template": "check", "subjects": written})
        env = _envelope(refused)
        assert env["code"] == "usage_error" and not nothing, (written, env)
        assert "subjects: Input should be a valid list." in env["message"]


@pytest.mark.parametrize("tool", ["keel_research_plan", "keel_research_run"])
def test_the_documented_costs_object_reaches_keel_api(tool):
    """Q-8739: ``costs={"fee": …, "slippage": …}``, the object the parameter's description shows, was refused as
    "costs: Input should be a valid string." since RI-164. Control: ``"none"`` is sent as before."""
    costs = {"fee": 0.00045, "slippage": 0.00045}
    for value in (costs, "none"):
        result, sent = _call(tool, {"template": "check", "subjects": [SUBJECT], "costs": value})
        assert _envelope(result)["code"] == "not_found", (value, _text(result))
        assert sent[0][2]["json"]["costs"] == value


@pytest.mark.parametrize("tool", ["keel_research_plan", "keel_research_run"])
def test_a_costs_object_without_slippage_names_what_it_needs(tool):
    """Q-8739: the object branch's missing key is named, in the schema's own words, and nothing is sent. A value of
    no declared type names both shapes, once (pydantic tried two member types). Neither echoes what was sent."""
    result, sent = _call(
        tool, {"template": "check", "subjects": [SUBJECT], "costs": {"fee": 0.0005}}
    )
    env = _envelope(result)
    assert not sent
    assert (env["code"], env["message"]) == (
        "usage_error",
        f"Invalid arguments to {tool}: costs needs slippage as well as fee.",
    )
    typed, nothing = _call(tool, {"template": "check", "subjects": [SUBJECT], "costs": 12345})
    message = _envelope(typed)["message"]
    assert not nothing and "12345" not in message
    assert message == (
        f'Invalid arguments to {tool}: invalid argument value(s): costs takes an object with fee and slippage, or "none".'
    )


def test_a_research_refusal_names_a_worked_call_and_only_the_failing_field():
    """Q-8739: a research refusal named ``keel_research_plan()`` (refused again: no form named) and carried all 23
    descriptions (2,563 bytes). It names the Check call, its subject a placeholder, in the text the model reads and
    in ``suggested_next_action``; ``example`` keeps the failing field's description only. Same contract: code, the
    envelope's top-level keys, a dict ``example``. Control: ``keel_research_get``, whose bare call lists studies,
    keeps every description and ``args: {}``."""
    from keel.tools.outcomes._output_schemas import RESEARCH_INPUT_SCHEMAS

    result, _ = _call(
        "keel_research_plan", {"template": "check", "subjects": [SUBJECT], "days": "365"}
    )
    env = _envelope(result)
    assert env["code"] == "usage_error" and result.is_error
    assert set(env) == {
        "code",
        "message",
        "what_was_expected",
        "example",
        "suggested_next_action",
        "detail",
    }
    days = RESEARCH_INPUT_SCHEMAS["keel_research_plan"]["properties"]["days"]["description"]
    assert env["example"] == {"days": days}
    worked = {"template": "check", "subjects": ['Strategy("str_…@3")']}
    assert env["suggested_next_action"]["tool"] == "keel_research_plan"
    assert env["suggested_next_action"]["args"] == worked
    text = _text(result)
    assert 'keel_research_plan(template="check", subjects=["Strategy(\\"str_…@3\\")"])' in text
    assert "keel_research_plan()" not in text

    unknown, _ = _call("keel_research_plan", {"template": "check", "strategy_id": "str_abc"})
    assert _envelope(unknown)["example"] == {}
    assert _envelope(unknown)["suggested_next_action"]["args"] == worked

    control, _ = _call("keel_research_get", {"limit": "many"})
    control_env = _envelope(control)
    assert control_env["code"] == "usage_error"
    assert control_env["suggested_next_action"]["args"] == {}
    assert set(control_env["example"]) == set(
        RESEARCH_INPUT_SCHEMAS["keel_research_get"]["properties"]
    )


def test_a_wrong_type_refusal_gives_the_reason_that_applies():
    """Q-8739: "drop unknown arg names and fill required fields" was the reason for every refusal, a wrong type
    included. A shape-only refusal now says to send the named argument in a declared shape; a refusal naming an
    unknown argument keeps its sentence byte for byte, as do ``example`` and ``args`` on a tool without a worked
    call (``keel_backtest_run``: every description, its required name)."""
    typed, _ = _call("keel_backtest_run", {"strategy_id": ["str_abc"]})
    env = _envelope(typed)
    assert env["suggested_next_action"] == {
        "tool": "keel_backtest_run",
        "args": {"strategy_id": None},
        "reason": "Re-call `keel_backtest_run` with each argument named above in a shape its inputSchema declares.",
    }
    assert "strategy_id" in env["example"] and len(env["example"]) > 3

    unknown, _ = _call("keel_backtest_run", {"strategy_id": "str_abc", "not_an_argument": 1})
    assert _envelope(unknown)["suggested_next_action"]["reason"] == (
        "Re-call `keel_backtest_run` using only the named arguments from `tools/list`; drop unknown arg names and "
        "fill required fields."
    )


def test_an_object_screen_view_reaches_the_handler_on_the_full_profile():
    """Q-8739, same cause: the screener ``view`` is ``anyOf [string, object]`` and its handler sends an object as JSON
    text (``_screener_view.read_envelope``), but FastMCP refused every object as "view: Input should be a valid
    string.". Control: a number names both shapes."""
    result, sent = _call("keel_screener_view", {"view": {"top": 5}}, profile="full")
    assert _envelope(result)["code"] != "usage_error", _text(result)
    assert sent and sent[0][2]["params"]["view"] == '{"top":5}'
    typed, nothing = _call("keel_screener_view", {"view": 5}, profile="full")
    assert not nothing
    assert _envelope(typed)["message"].endswith("view takes a string or an object.")
