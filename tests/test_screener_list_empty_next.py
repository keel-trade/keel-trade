"""An empty screens list says what holds no screen and names the next call (Q-10966).

Lane J5 (CLI and MCP usability sweep): ``keel screener list`` with nothing answered "No screens." and nothing else,
so the agent had no next step from it. Level 1 on, the empty list says, as facts (QD-103), that a screen runs from its
source through ``keel_screener_run`` and that Keel's curated screens are the ``keel`` scope, which
``keel_strategy_fork`` copies by ``share_id``; ``next_call`` is that scope. Level 1 off: today's "No screens.".

SEED (recorded in the commit): ``empty_list_next`` answering ``(["No screens."], None)`` with level 1 on reds the
three empty arms; the rows control and the level 1 off control stay green.
"""

from __future__ import annotations

from unittest.mock import MagicMock

from keel import surface as keel_surface
from keel.tools.outcomes import _bootstrap, _toolsets, get
from keel.tools.outcomes._base import ToolContext


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=frozenset())


def _list(args: dict, *, mine=(), keel=(), state=ON, surface: str = "local-mcp") -> dict:
    client = MagicMock()

    def fake_get(path, **_kw):
        if path == "/v1/strategies":
            return {"data": list(mine)}
        if path == "/v1/screen-follows":
            return {"items": []}
        if path == "/v1/screener-shares":
            return {"items": []}
        if path.endswith("/refresh"):
            return {"enabled": False}
        return {}

    client.get.side_effect = fake_get
    client.get_public.return_value = {"items": list(keel)}
    ctx = ToolContext(api_client=client, app_url="https://app.usekeel.io", is_tty=False)
    keel_surface.set_surface(surface)  # conftest resets the process-global surface after every test
    with _toolsets.level1_context(state):
        return get("keel_screener_list").handler(args, ctx).to_envelope()


def _text(env: dict) -> str:
    return env["view"]["markdown"]


def test_an_account_with_no_screen_names_the_run_and_keels_screens() -> None:
    env = _list({})
    text = _text(env)
    assert text.startswith("This account holds no screen and follows none.")
    assert "`keel_screener_run` runs one from its source" in text and "`source`" in text
    assert '`keel_screener_list` with `scope="keel"`' in text and "`keel_strategy_fork`" in text
    assert env["next_call"]["tool"] == "keel_screener_list"
    assert env["next_call"]["args"] == {"scope": "keel"}


def test_the_cli_names_the_commands_and_flags() -> None:
    text = _text(_list({"scope": "mine"}, surface="cli"))
    assert text.startswith("This account holds no screen yet.")
    assert "`keel screener run` runs one" in text and "`--source-file`" in text
    assert "`keel screener list` with `--scope keel`" in text and "`keel strategy fork`" in text


def test_an_empty_keel_scope_names_the_run_and_no_loop() -> None:
    env = _list({"scope": "keel"})
    assert _text(env).startswith("Keel lists no curated screens now.")
    assert "`keel_screener_run`" in _text(env)
    assert "next_call" not in env  # never the same empty list again


def test_control_a_list_with_rows_carries_no_empty_words() -> None:
    env = _list({"scope": "mine"}, mine=[{"strategy_id": "str_a", "name": "a", "current_sequence": 1}])
    assert _text(env).startswith("Your screens:")
    assert "holds no screen" not in _text(env) and "next_call" not in env


def test_control_level1_off_is_todays_answer() -> None:
    env = _list({}, state=_toolsets.LEVEL1_OFF)
    assert _text(env) == "No screens."
    assert "next_call" not in env
