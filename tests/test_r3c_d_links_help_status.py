"""Round 3c lane D: CLI help, discovery, status and links (3C-34 to 3C-43).

3C-34 (BATCH-3 "Production links"): a CLI or local server pointed at staging, with no ``KEEL_APP_URL``, linked the
production app wherever a tool built its link from ``ToolContext.app_url`` (components, the monitor, the deployments
list, strategy search, audit): the context's default was the production host, and only ``KEEL_APP_URL`` moved it. The
default is now the configured API's app twin (``keel.config.configured_app_origin``); the production API still
resolves to today's host. A paper book's ``keel_app_link`` goes to ``/paper/`` (level 1), and the status line names
the web app's chat with no host.
"""

from __future__ import annotations

import dataclasses
import json

import pytest
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._base import OutcomeResult, ToolContext


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES)
OFF = _toolsets.LEVEL1_OFF
STAGING_API = "https://staging-api.tailf4d598.ts.net"
STAGING_APP = "https://staging-app.tailf4d598.ts.net"
PROD_APP = "https://app.usekeel.io"


@pytest.fixture
def pointed_at(monkeypatch):
    def point(api_url: str) -> None:
        monkeypatch.delenv("KEEL_APP_URL", raising=False)
        monkeypatch.delenv("KEEL_SHARE_URL_ROOT", raising=False)
        monkeypatch.delenv("KEEL_EXECUTION_MODE", raising=False)
        # a key in the env is the whole credential: no stored login is read (Q-2579)
        monkeypatch.setenv("KEEL_API_KEY", "keel_test_key")
        monkeypatch.setenv("KEEL_API_URL", api_url)

    return point


def _capturing(seen: list):
    def handler(args, ctx):
        seen.append(ctx.app_url)
        return OutcomeResult(hero_url=f"{ctx.app_url}/components")

    return handler


# ── 3C-34: the link origin follows the configured API ─────────────────────


def test_a_context_made_against_staging_links_staging(pointed_at):
    pointed_at(STAGING_API)
    assert ToolContext().app_url == STAGING_APP


def test_the_cli_and_the_local_server_link_staging_with_no_app_env(pointed_at):
    """The two adapters build their contexts with no ``app_url`` when ``KEEL_APP_URL`` is unset: both now link the
    staging app (the local server needs no line of its own, so I-7 is not needed)."""
    from click.testing import CliRunner
    from keel.tools.outcomes._cli_adapter import _build_click_command
    from keel.tools.outcomes._mcp_adapter import _make_handler

    pointed_at(STAGING_API)
    seen: list = []
    tool = dataclasses.replace(OUTCOMES["keel_components_search"], handler=_capturing(seen))
    out = CliRunner().invoke(_build_click_command(tool), ["volume", "--format", "json"])
    assert out.exit_code == 0, out.output
    env = json.loads(_make_handler(tool, frozenset())(query="volume"))
    assert seen == [STAGING_APP, STAGING_APP]
    assert env["hero_url"] == f"{STAGING_APP}/components"
    assert "app.usekeel.io" not in out.output + json.dumps(env)


def test_control_the_production_api_keeps_the_production_host(pointed_at):
    pointed_at("https://api.usekeel.io")
    assert ToolContext().app_url == PROD_APP


def test_control_no_configuration_keeps_the_production_host(monkeypatch):
    monkeypatch.delenv("KEEL_APP_URL", raising=False)
    monkeypatch.delenv("KEEL_EXECUTION_MODE", raising=False)
    assert ToolContext().app_url == PROD_APP


def test_an_explicit_app_url_still_wins(pointed_at, monkeypatch):
    pointed_at(STAGING_API)
    monkeypatch.setenv("KEEL_APP_URL", "https://example-app.test/")
    assert ToolContext().app_url == "https://example-app.test"
    assert ToolContext(app_url="https://named.test").app_url == "https://named.test"


class _Detail:
    """A client that answers the deployment's detail row and records each read."""

    def __init__(self, capital_class: str | None):
        self.capital_class = capital_class
        self.reads: list[str] = []

    def get(self, path, **_):
        self.reads.append(path)
        venue = {"capital_class": self.capital_class} if self.capital_class else None
        return {"id": "dep_book", "venue": venue}


def test_a_paper_books_app_link_goes_to_its_paper_page():
    client = _Detail("practice")
    with _toolsets.level1_context(ON):
        result = OUTCOMES["keel_app_link"].handler(
            {"id": "dep_book"}, ToolContext(api_client=client)
        )
    assert result.hero_url == f"{PROD_APP}/paper/dep_book"
    assert client.reads == ["/v1/deployments/dep_book"]


def test_a_live_books_app_link_stays_on_live():
    client = _Detail("real")
    with _toolsets.level1_context(ON):
        result = OUTCOMES["keel_app_link"].handler(
            {"id": "dep_book"}, ToolContext(api_client=client)
        )
    assert result.hero_url == f"{PROD_APP}/live/dep_book"
    assert client.reads == ["/v1/deployments/dep_book"]  # non-vacuous: the class was read


def test_off_a_dep_link_is_todays_and_reads_nothing():
    client = _Detail("practice")
    with _toolsets.level1_context(OFF):
        result = OUTCOMES["keel_app_link"].handler(
            {"id": "dep_book"}, ToolContext(api_client=client)
        )
    assert result.hero_url == f"{PROD_APP}/live/dep_book"
    assert client.reads == []


def test_a_failed_class_read_keeps_the_live_link():
    from keel.errors import KeelError

    class _Failing:
        def get(self, path, **_):
            raise KeelError("not found", error_code="not_found")

    with _toolsets.level1_context(ON):
        result = OUTCOMES["keel_app_link"].handler(
            {"id": "dep_book"}, ToolContext(api_client=_Failing())
        )
    assert result.hero_url == f"{PROD_APP}/live/dep_book"


def _status_envelope(monkeypatch, balances: list[dict]) -> dict:
    from unittest.mock import patch

    monkeypatch.setenv("KEEL_API_KEY", "keel_test_key")
    monkeypatch.delenv("KEEL_APP_URL", raising=False)
    identity = {
        "principal": {"id": "prn_x"},
        "org": {"id": "org_x", "plan": "free"},
        "credential_scopes": [],
    }
    with (
        patch("keel.auth.get_identity", return_value=identity),
        patch("keel.client.KeelClient.get", return_value={"balances": balances}),
    ):
        return OUTCOMES["keel_account_status"].handler({}, ToolContext()).to_envelope()


def test_the_chat_unit_names_no_host(monkeypatch):
    unit = {"type": "consumable", "granted": 15, "spent": 3, "reserved": 0, "available": 12}
    env = _status_envelope(monkeypatch, [{"unit": "ai_messages", **unit}])
    (chat,) = [b for b in env["entitlements"]["summary"] if b["unit"] == "ai_messages"]
    assert chat["consumed_by"] == ["the Keel web app's chat ONLY"]
    assert "usekeel.io" not in json.dumps(chat)


# ── 3C-37: a search says when nothing matches ─────────────────────────────


def _search(args: dict) -> dict:
    return (
        OUTCOMES["keel_components_search"].handler(args, ToolContext(api_client=None)).to_envelope()
    )


def test_an_empty_keyword_search_says_why_and_widens():
    env = _search({"keyword": "zzqqxx"})
    assert env["results"] == [] and env["total"] == 0
    assert "`keyword`" in env["hint"] and "`query`" in env["hint"] and "indicator" in env["hint"]
    assert env["next_call"] == {"tool": "keel_components_search", "args": {"query": "zzqqxx"}}


def test_an_empty_filtered_search_widens_to_its_words():
    env = _search({"keyword": "zzqqxx", "category": "indicator", "input_type": "SignalSeries"})
    assert env["total"] == 0 and "category='indicator'" in env["hint"]
    assert env["next_call"]["args"] == {"query": "zzqqxx"}


def test_a_weak_ranked_search_leads_with_nearest():
    env = _search({"query": "volume profile"})
    assert env["total"] > 0  # non-vacuous: the nearest are still served
    assert env["note"].startswith("Nothing matches closely; these are the nearest")
    assert "hint" not in env


def test_control_a_close_ranked_search_carries_no_note():
    for query in (
        "risk parity",
        "trailing stop",
        "price above 50 day moving average bullish filter",
    ):
        env = _search({"query": query})
        assert env["total"] > 0 and "note" not in env and "hint" not in env, query


def test_control_a_keyword_hit_carries_neither():
    env = _search({"keyword": "momentum"})
    assert env["total"] > 0 and "note" not in env and "hint" not in env and "next_call" not in env


# ── 3C-35: a group's help is enough to make the usual calls ───────────────


def _root():
    import click
    from keel.tools.outcomes._cli_adapter import register_all

    root = click.Group("keel", help="Keel.")
    register_all(root, OUTCOMES)
    return root


def _help(*argv: str) -> str:
    from click.testing import CliRunner

    out = CliRunner().invoke(_root(), [*argv, "--help"])
    assert out.exit_code == 0, out.output
    return out.output


def test_every_outcome_group_has_a_line_in_the_top_level_help():
    import click

    root = _root()
    ctx = click.Context(root)
    groups = [
        n for n in root.list_commands(ctx) if isinstance(root.get_command(ctx, n), click.Group)
    ]
    assert len(groups) >= 15  # non-vacuous: the outcome groups were built
    for name in ("app", "blocks", "plan", "screener", "use", "view"):
        assert name in groups, name
    missing = [n for n in groups if not root.get_command(ctx, n).get_short_help_str()]
    assert missing == []


def _line(top: str, name: str) -> str:
    return next(line for line in top.splitlines() if line.strip().startswith(name + " "))


def test_the_paper_and_live_lines_name_the_read():
    """As the top-level list prints them (Click cuts a line at its first sentence, about 60 characters)."""
    top = _help()
    assert "keel live monitor" in _line(top, "paper") and "..." not in _line(top, "paper")
    assert "live and paper" in _line(top, "live") and "..." not in _line(top, "live")


def test_a_groups_help_ends_with_its_usual_calls_in_full():
    backtest = _help("backtest")
    assert "keel backtest run str_" in backtest
    assert "keel backtest summarize btr_" in backtest
    assert "keel paper deploy str_… --capital 10000" in _help("paper")
    assert "keel live monitor dep_" in _help("paper")


def test_the_top_level_help_says_where_the_language_is_taught():
    assert "keel help <topic>    reads one" in _help()


# ── 3C-36: a read of a declaration answers with its parameters ────────────


def _get(name: str) -> dict:
    return (
        OUTCOMES["keel_components_get"]
        .handler({"name": name}, ToolContext(api_client=None))
        .to_envelope()
    )


def test_a_read_of_execution_answers_with_the_band():
    env = _get("Execution")
    params = {p["name"]: p for p in env["parameters"]}
    assert {"rebalance", "buffer_threshold", "buffer_mode", "rebalance_method"} <= set(params)
    assert "no-trade buffer band" in params["buffer_threshold"]["description"]
    assert params["rebalance"]["options"] == ["every_bar", "on_change", "buffered"]
    assert env["category"] == "declaration" and env["help_topic"] == "dsl_syntax"
    assert env["next_call"] == {"tool": "keel_help", "args": {"topic": "dsl_syntax"}}


@pytest.mark.parametrize(
    "name,field,topic",
    [
        ("Globals", "target_timeframe", "dsl_syntax"),
        ("Universe", "top_n", "universe_selection"),
        ("Outputs", "slots", "screener"),
    ],
)
def test_each_declaration_answers(name, field, topic):
    env = _get(name)
    names = [p["name"] for p in env["parameters"]]
    assert field in names and "location" not in names and env["help_topic"] == topic
    assert "resolved" not in names and "min_trailing_notional_proxy" not in names


def test_the_batch_reads_a_declaration_too():
    env = (
        OUTCOMES["keel_components_get_many"]
        .handler({"names": ["Execution", "RSI"]}, ToolContext(api_client=None))
        .to_envelope()
    )
    assert env["found"] == 2 and env["missing"] == 0


def test_control_an_unknown_name_is_still_not_found():
    from keel.errors import KeelError

    with pytest.raises(KeelError):
        _get("Executionn")


# ── 3C-38: an org name made from the auth provider's id is not served ─────

DEFAULT_ORG = "User (user_2abcDEF345ghi678JKL901mno)'s Org"


def _status_with_org(monkeypatch, name: str) -> dict:
    from unittest.mock import patch

    monkeypatch.setenv("KEEL_API_KEY", "keel_test_key")
    identity = {"principal": {"id": "prn_x"}, "org": {"id": "org_x", "name": name, "plan": "free"}}
    with (
        patch("keel.auth.get_identity", return_value=identity),
        patch("keel.client.KeelClient.get", return_value={"balances": []}),
    ):
        return OUTCOMES["keel_account_status"].handler({}, ToolContext()).to_envelope()


def test_status_serves_a_default_org_name_as_your_account(monkeypatch):
    env = _status_with_org(monkeypatch, DEFAULT_ORG)
    assert env["identity"]["org_name"] == "your account"
    assert "user_" not in json.dumps(env)


def test_control_a_chosen_org_name_is_served(monkeypatch):
    env = _status_with_org(monkeypatch, "Ada's Org")
    assert env["identity"]["org_name"] == "Ada's Org"


def test_login_and_doctor_summaries_serve_it_too():
    import keel.cli.main  # noqa: F401  (keel.cli.commands.auth imports it; importing auth first is a cycle)
    from keel.cli.commands.auth import _login_summary as cli_summary
    from keel.tools.outcomes.auth_login import _login_summary

    info = {
        "principal": {"id": "prn_x"},
        "org": {"id": "org_x", "name": DEFAULT_ORG, "plan": "free"},
    }
    assert _login_summary(info)["org_name"] == "your account"
    assert cli_summary(info)["org_name"] == "your account"


def test_the_connection_check_serves_it_too(monkeypatch):
    me = {"principal": {"id": "prn_x"}, "org": {"id": "org_x", "name": DEFAULT_ORG, "plan": "free"}}

    class _Client:
        has_credentials = True

        def get(self, path, **_):
            return me if path == "/v1/me" else {}

    monkeypatch.setenv("KEEL_API_KEY", "keel_test_key")
    monkeypatch.setattr("keel.auth.get_identity", lambda: dict(me))
    env = (
        OUTCOMES["keel_connection_check"]
        .handler({}, ToolContext(api_client=_Client()))
        .to_envelope()
    )
    auth = next(c for c in env["checks"] if c["name"] == "auth")
    assert auth["detail"]["org_name"] == "your account"


# ── 3C-39: the CLI's status names commands, and routes follow the scopes ──

KEY_SCOPES = ["strategy.*", "backtest.*", "component.*", "runner.read", "audit.read", "org.read"]


def _routes_for(monkeypatch, scopes) -> dict:
    from unittest.mock import patch

    monkeypatch.setenv("KEEL_API_KEY", "keel_test_key")
    monkeypatch.delenv("KEEL_TOOLSETS", raising=False)
    me = {"principal": {"id": "prn_x"}, "org": {"id": "org_x", "name": "A", "plan": "free"}}
    me["credential_scopes"] = scopes
    with (
        patch("keel.auth.get_identity", return_value=me),
        patch("keel.client.KeelClient.get", return_value={"balances": []}),
    ):
        env = OUTCOMES["keel_account_status"].handler({}, ToolContext()).to_envelope()
    return {r["name"]: r["tools"] for r in env["workflow_routes"]}


def test_a_route_leaves_out_a_tool_the_scopes_do_not_cover(monkeypatch):
    routes = _routes_for(monkeypatch, KEY_SCOPES)
    assert routes["live_monitoring"] == ["keel_live_monitor"]
    assert "keel_backtest_run" in routes["research_strategy"]  # non-vacuous: covered tools stay


def test_control_a_scope_that_covers_it_keeps_it(monkeypatch):
    routes = _routes_for(monkeypatch, [*KEY_SCOPES, "account.read"])
    assert routes["live_monitoring"] == ["keel_accounts_list", "keel_live_monitor"]
    assert (
        "keel_accounts_list" in _routes_for(monkeypatch, [])["live_monitoring"]
    )  # no scope list: today's


def _cli_status(monkeypatch, state) -> tuple[str, dict]:
    from unittest.mock import patch

    import keel.surface as surface
    from click.testing import CliRunner
    from keel.tools.outcomes._cli_adapter import _build_click_command

    monkeypatch.setattr(surface, "_SURFACE", "cli")
    monkeypatch.setenv("KEEL_API_KEY", "keel_test_key")
    monkeypatch.delenv("KEEL_TOOLSETS", raising=False)
    me = {"principal": {"id": "prn_x"}, "org": {"id": "org_x", "name": "A", "plan": "free"}}
    me["credential_scopes"] = KEY_SCOPES
    with (
        _toolsets.level1_context(state),
        patch("keel.auth.get_identity", return_value=me),
        patch("keel.client.KeelClient.get", return_value={"balances": []}),
    ):
        out = CliRunner().invoke(
            _build_click_command(OUTCOMES["keel_account_status"]), ["--format", "json"]
        )
    assert out.exit_code == 0, out.output
    return out.output, json.loads(out.output)


def test_the_cli_status_names_commands_not_tools(monkeypatch):
    text, env = _cli_status(monkeypatch, ON)
    assert "keel_" not in text
    assert "keel backtest run" in env["commands"] and len(env["commands"]) > 20
    assert "tools_visible" not in env
    assert "This CLI:" in env["view"]["markdown"] and "This server:" not in env["view"]["markdown"]
    assert ["keel live monitor"] == next(
        r["tools"] for r in env["workflow_routes"] if r["name"] == "live_monitoring"
    )


def test_off_the_cli_status_is_todays(monkeypatch):
    _, env = _cli_status(monkeypatch, OFF)
    assert "commands" not in env and "keel_backtest_run" in env["tools_visible"]
    assert "This server:" in env["view"]["markdown"]


# ── 3C-40: keel context answers write paths from ~ ────────────────────────


def _context(monkeypatch, tmp_path, *argv: str) -> str:
    import keel.cli.main  # noqa: F401  (the context commands import it)
    from click.testing import CliRunner
    from keel.cli.commands.context import context

    monkeypatch.setenv("HOME", str(tmp_path))
    # L2-45: KEEL_CONFIG_DIR moves the user context file; this arm is about the home path, so none is set
    monkeypatch.delenv("KEEL_CONFIG_DIR", raising=False)
    out = CliRunner().invoke(context, [*argv], obj={"format": "json"})
    assert out.exit_code == 0, out.output
    return out.output


def test_context_answers_hold_no_home_path(monkeypatch, tmp_path):
    shown = _context(monkeypatch, tmp_path, "show")
    added = _context(monkeypatch, tmp_path, "add", "a note")
    shown_after = _context(monkeypatch, tmp_path, "show")
    for out in (shown, added, shown_after):
        assert str(tmp_path) not in out, out
        assert "~/.keel/context.md" in out, out  # non-vacuous: the path is still there


# ── 3C-41: a component read carries no internal ledger id ─────────────────


def test_a_component_read_strips_ledger_ids():
    import re

    from keel.data.registry import get_component_detail

    raw = json.dumps(get_component_detail("ForecastWeightNormalizer"))
    assert "Zero vs NaN (Q-2369)" in raw  # non-vacuous: the bundled docstring carries one
    env = _get("ForecastWeightNormalizer")
    assert not re.search(r"\(Q-\d+", json.dumps(env)), env
    assert "Zero vs NaN:" in env["description"]


def test_the_batch_strips_them_too():
    """The batch reads each name through the single read. (No search row carries an id: a row's description is the
    first paragraph, cut at 200 characters, and none of the 262 has one.)"""
    import re

    batch = (
        OUTCOMES["keel_components_get_many"]
        .handler({"names": ["ForecastWeightNormalizer"]}, ToolContext(api_client=None))
        .to_envelope()
    )
    assert batch["found"] == 1 and not re.search(r"\(Q-\d+", json.dumps(batch))


def test_control_a_read_with_no_id_is_unchanged_and_a_known_issue_keeps_its_id():
    from keel.data.registry import get_component_detail

    assert (
        _get("RSI")["description"] == (get_component_detail("RSI").get("description") or "").strip()
    )
    deprecated = [
        c["name"]
        for c in __import__("keel.data.registry", fromlist=["x"]).get_components_dump()
        if (c.get("known_issue") or {}).get("id")
    ]
    assert deprecated  # non-vacuous
    assert _get(deprecated[0])["known_issue"]["id"].startswith("Q-")


# ── 3C-42: a universe command given a saved strategy's id names the read ──


def _universe(monkeypatch, tmp_path, *argv: str, fmt: str = "human"):
    import keel.cli.main  # noqa: F401  (the universe commands import it)
    from click.testing import CliRunner
    from keel.cli.commands.universe import universe

    monkeypatch.chdir(tmp_path)
    return CliRunner().invoke(universe, [*argv], obj={"format": fmt})


def test_universe_get_of_a_strategy_id_names_strategy_get(monkeypatch, tmp_path):
    out = _universe(monkeypatch, tmp_path, "get", "str_x")
    assert out.exit_code != 0
    assert "keel strategy get str_x" in out.output


def test_control_a_missing_file_is_still_file_not_found(monkeypatch, tmp_path):
    out = _universe(monkeypatch, tmp_path, "get", "nope.py")
    assert out.exit_code != 0 and "File not found: nope.py" in out.output
    assert "keel strategy get" not in out.output


# ── 3C-43: the older CLI error printer writes the next call as a command ──


def test_a_universe_refusal_prints_next_as_a_command(monkeypatch, tmp_path):
    with _toolsets.level1_context(ON):
        human = _universe(monkeypatch, tmp_path, "get", "str_x")
        as_json = _universe(monkeypatch, tmp_path, "get", "str_x", fmt="json")
    assert "  next: keel strategy get str_x" in human.output
    assert "keel_strategy_get" not in human.output
    envelope = json.loads(as_json.output[as_json.output.index("{") :])
    assert envelope["next_call"]["command"] == "keel strategy get str_x"
    assert envelope["next_call"]["tool"] == "keel_strategy_get"  # the machine id stays


def test_off_the_older_printer_is_todays(monkeypatch, tmp_path):
    with _toolsets.level1_context(OFF):
        human = _universe(monkeypatch, tmp_path, "get", "str_x")
    assert "next:" not in human.output  # off, no next call is served at all
    assert "keel strategy get str_x" in human.output  # 3C-42's words are for every account


def test_the_local_servers_latest_backtest_resource_links_staging(pointed_at, monkeypatch):
    """3C-34's last literal: ``keel://strategy/{id}/backtest/latest`` built its ``hero_url`` on the production host."""
    import asyncio

    from keel.mcp.server import create_server

    pointed_at(STAGING_API)

    def fake_get(_self, path, **params):
        if path == "/v1/backtests":
            return {"data": [{"id": "btr_1", "strategy_id": "str_1", "status": "running"}]}
        raise AssertionError(f"unexpected GET {path}")

    monkeypatch.setattr("keel.client.KeelClient.get", fake_get)
    monkeypatch.setattr("keel.client.KeelClient.close", lambda _self: None)

    async def go():
        result = await create_server().read_resource("keel://strategy/str_1/backtest/latest")
        return json.loads(result.contents[0].content)

    body = asyncio.run(go())
    assert body["backtest_id"] == "btr_1"
    assert body["hero_url"] == f"{STAGING_APP}/backtests/btr_1?tab=tearsheet"
