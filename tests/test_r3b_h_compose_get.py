"""Round 3b items 16 (the SDK half), 22 (a save of settings) and 24 on `keel_strategy_compose` and
`keel_strategy_get` (RW-44, RW-47, RW-52, L2-16; lane R3b-H).

* Item 16: `settings_from` takes one reference as a string as well as a list, on MCP (the published schema) and the
  CLI (a repeatable flag); the payload is always the list keel-api takes.
* Item 22: a save of settings that made a version names the run of that version.
* Item 24: where a version's settings are listed with their addresses is named on the `strategy get` answer
  (`addresses`), on a save refused for an address (its next call), and in the CLI's and the local server's
  description of compose while level 1 is on; the hosted copy is untouched (QD-85).

Off (level 1 off), every answer and description is today's.

Seeded red (2026-12-14, each reverted by reversing the edit; the off arms, the controls, stayed green): the payload
taking `list(given)` reds the string arm (a string became a list of characters); the schema back to `"array"` reds
the schema arm; `_point_at_addresses` returning at once reds the refusal arm; the strategy read's pointer dropped reds
the get arm; the save's next call dropped reds the save arm.
"""

from __future__ import annotations

from unittest import mock

import pytest
from click.testing import CliRunner
from keel.errors import KeelError
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets, get
from keel.tools.outcomes import strategy_compose as compose
from keel.tools.outcomes._base import OutcomeResult, ToolContext

from tests.test_study_ref import SID, _client, _meta


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES)
OFF = _toolsets.LEVEL1_OFF
CELL = "stu_01aaaaaaaaaaaaaaaaaaaaaaaa@1/out:map/cell:{lookback=12}"


@pytest.fixture(autouse=True)
def local(monkeypatch):
    import keel.surface as surface

    monkeypatch.setattr(surface, "_SURFACE", "local-mcp")
    monkeypatch.delenv("KEEL_TOOLSETS", raising=False)
    monkeypatch.delenv("KEEL_SERVER_PROFILE", raising=False)


# ── settings_from: one reference or a list ─────────────────────────────────────────────────────────────────────


def test_one_reference_as_a_string_is_sent_as_a_one_item_list():
    assert compose._variation_payload({"settings_from": CELL})["from"] == [CELL]
    assert compose._variation_payload({"settings_from": [CELL, "b"]})["from"] == [CELL, "b"]


def test_the_published_schema_takes_a_string_or_a_list():
    import jsonschema
    from keel.tools.outcomes._mcp_adapter import effective_input_schema

    with _toolsets.level1_context(ON):
        schema = effective_input_schema(OUTCOMES["keel_strategy_compose"])
    assert schema["properties"]["settings_from"]["type"] == ["array", "string"]
    jsonschema.validate({"strategy_id": SID, "settings_from": CELL}, schema)
    jsonschema.validate({"strategy_id": SID, "settings_from": [CELL]}, schema)


def test_the_cli_takes_it_as_a_repeatable_flag():
    import dataclasses

    from keel.tools.outcomes._cli_adapter import _build_click_command

    seen = []

    def handler(args, ctx):
        seen.append(args.get("settings_from"))
        return OutcomeResult(extra={})

    with _toolsets.level1_context(ON):
        cmd = _build_click_command(
            dataclasses.replace(OUTCOMES["keel_strategy_compose"], handler=handler)
        )
        one = CliRunner().invoke(cmd, ["--strategy-id", SID, "--settings-from", CELL])
        two = CliRunner().invoke(
            cmd, ["--strategy-id", SID, "--settings-from", CELL, "--settings-from", "b"]
        )
    assert one.exit_code == two.exit_code == 0, one.output
    assert seen == [[CELL], [CELL, "b"]]


# ── A save of settings names the run of its version ────────────────────────────────────────────────────────────


def _save(monkeypatch, state):
    monkeypatch.setattr(compose, "_head_source", lambda client, sid: ("src", 2))
    monkeypatch.setattr(compose, "_head_version_stamp", lambda client, sid: (2, None))
    monkeypatch.setattr(
        compose,
        "_post_variation",
        lambda *a, **k: {
            "saved": True,
            "description": "Lookback 12 → 20",
            "strategy": {"strategy_id": SID, "current_sequence": 3},
        },
    )
    monkeypatch.setattr(
        compose,
        "_finish_save",
        lambda *a, **k: OutcomeResult(extra={"strategy_id": SID, "version": 3}),
    )
    import keel.hosting

    monkeypatch.setattr(keel.hosting, "is_hosted", lambda: True)  # no local write-back in a test
    with _toolsets.level1_context(state):
        return compose._variation_handler(
            {"strategy_id": SID, "settings": {"step[0].lookback": 20}},
            ToolContext(api_client=mock.MagicMock()),
        ).to_envelope()


def test_a_save_of_settings_names_the_run_of_its_version(monkeypatch):
    on = _save(monkeypatch, ON)
    assert on["next_call"]["tool"] == "keel_backtest_run"
    assert on["next_call"]["args"] == {"strategy_id": SID, "version": 3}
    assert "next_call" not in _save(monkeypatch, OFF)


# ── Where the addresses are read ───────────────────────────────────────────────────────────────────────────────


def _refused_by_address(state, base=None):
    client = mock.MagicMock()
    err = KeelError("Nothing was saved.", error_code="validation_error")
    err.detail = {
        "code": "VARIATION_REFUSED",
        "problems": [
            {
                "code": "STUDY_ADDRESS_NOT_FOUND",
                "address": "step[9].x",
                "message": "No such setting.",
            }
        ],
    }
    client.post.side_effect = err
    payload = {"set": {"step[9].x": 1}, **({"base": base} if base else {})}
    with _toolsets.level1_context(state):
        with pytest.raises(KeelError) as refused:
            compose._post_variation(client, SID, payload, {})
    return refused.value


def test_an_address_refusal_names_the_address_read():
    on = _refused_by_address(ON, base="3")
    assert on.recovery_tool == "keel_research_get"
    assert on.recovery_tool_args == {"subject": f'Strategy("{SID}@3")'}
    assert (
        "step[9].x: No such setting." in on.suggestion
        and "keel_research_get(subject=" in on.suggestion
    )
    off = _refused_by_address(OFF)
    assert off.recovery_tool is None and "keel_research_get" not in off.suggestion


def test_strategy_get_names_the_address_read():
    def read(state):
        ctx = ToolContext(api_client=_client(_meta()), app_url="https://app.usekeel.io")
        with _toolsets.level1_context(state):
            return (
                get("keel_strategy_get")
                .handler({"strategy_id": SID, "skip_readiness": True}, ctx)
                .extra
            )

    on = read(ON)
    assert on["addresses"]["tool"] == "keel_research_get"
    assert (
        on["addresses"]["args"]
        == {"subject": on["study_ref"]}
        == {"subject": f'Strategy("{SID}@7")'}
    )
    assert "addresses" not in read(OFF)


def test_the_compose_description_names_the_read_on_the_cli_and_local_server_only():
    from keel.tools.outcomes._mcp_adapter import effective_description

    tool = OUTCOMES["keel_strategy_compose"]
    with _toolsets.level1_context(ON):
        local = effective_description(tool)
    with _toolsets.level1_context(OFF):
        off = effective_description(tool)
    assert compose.ADDRESSES_SENTENCE in local and compose.ADDRESSES_SENTENCE not in off
    assert compose.ADDRESSES_SENTENCE not in tool.listed_description
    assert all(compose.ADDRESSES_SENTENCE not in str(edit) for edit in compose._LISTED_LEVEL1_EDITS)
