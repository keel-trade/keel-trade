"""What the model is told about the card (spec 02 §2.6, guard G7) — and the
`card:` line's probe-gated retirement (R-9).

Every card-backed listed tool's DESCRIPTOR `_meta` carries
`openai/widgetDescription`: a fact about what the card shows, ≤ 200 chars,
clean under the listed word rules. `CARD_SHOWN_LINE` is served by default
(restored by agent-surface-quality, 2026-12-21: claude.ai drops the
instructions head that says its fact); `KEEL_CARD_LINE_RETIRED=1` retires it:
every state is asserted.

SEED (run 2026-09-23, reverted by reversing the edit): insert "deploy" into
the live string — `test_the_descriptions_are_word_rule_clean` reds; the
count/length arms stay green.
"""

from __future__ import annotations

import asyncio
import json

import pytest
from keel.widgets import (
    CARD_TOOLS,
    LISTED_EXCLUDED_CARDS,
    MAX_WIDGET_DESCRIPTION_CHARS,
    WIDGET_DESCRIPTIONS,
)

from tests.test_policy_scan import FORBIDDEN_TEXT_RE, HOST_ADDRESSED_RE, IMPERATIVE_RE


LISTED_KINDS = {"backtest", "compare", "strategy", "live"}


def test_every_listed_kind_is_declared_and_short() -> None:
    assert LISTED_KINDS <= set(WIDGET_DESCRIPTIONS)
    assert len(LISTED_KINDS) == 4
    for kind, text in WIDGET_DESCRIPTIONS.items():
        assert 0 < len(text) <= MAX_WIDGET_DESCRIPTION_CHARS, kind


def test_the_descriptions_are_word_rule_clean() -> None:
    for kind in LISTED_KINDS:
        text = WIDGET_DESCRIPTIONS[kind]
        for rule in (FORBIDDEN_TEXT_RE, IMPERATIVE_RE, HOST_ADDRESSED_RE):
            assert not rule.search(text), (kind, rule.pattern, text)


def test_every_listed_card_tool_publishes_one(monkeypatch) -> None:
    from keel.mcp.server import create_server

    monkeypatch.setenv("KEEL_SERVER_PROFILE", "listed")
    monkeypatch.delenv("KEEL_TOOLSETS", raising=False)
    tools = {t.name: t for t in asyncio.run(create_server().list_tools())}
    listed_card_tools = [
        name
        for name, kind in CARD_TOOLS.items()
        if kind not in LISTED_EXCLUDED_CARDS and name in tools
    ]
    # Non-vacuity: CARD_TOOLS minus keel_live_deploy.
    assert len(listed_card_tools) == 10
    for name in listed_card_tools:
        meta = tools[name].to_mcp_tool().meta or {}
        assert meta.get("openai/widgetDescription") == WIDGET_DESCRIPTIONS[CARD_TOOLS[name]], name


@pytest.mark.parametrize("retired,shown", [("", True), ("0", True), ("1", False)])
def test_the_card_line_is_probe_gated(monkeypatch, retired: str, shown: bool) -> None:
    """Served unless the probe's other arm (``1``) retires it (R10A item 3 retired it by default; agent-surface-quality
    restored it, 2026-12-21)."""
    from keel.tools.outcomes._mcp_adapter import CARD_SHOWN_LINE, view_tool_result

    monkeypatch.setenv("KEEL_CARD_LINE_RETIRED", retired)
    envelope = {"run_id": "str_x", "view": {"kind": "strategy", "markdown": "**X** · v1"}}
    text = view_tool_result(json.dumps(envelope), "keel_strategy_get").content[0].text
    assert (CARD_SHOWN_LINE in text) is shown
    # CONTROL: a tool with no card never carried the line.
    plain = view_tool_result(json.dumps(envelope), "keel_library_get").content[0].text
    assert CARD_SHOWN_LINE not in plain


# ── R8C item 2: the description rides the card RESOURCE, where ChatGPT reads it ─────────────────────────────────────
#
# The 2026-12-16 ChatGPT walk: after every Keel card the model drew its own block of the same numbers. OpenAI's
# reference documents `openai/widgetDescription` only on the component resource ("surfaced to the model when the
# component loads, reducing redundant assistant narration"), never on the tool descriptor where Keel put it, and it
# "takes precedence over resource.description" (changelog 2026-02-02), which read "Keel Backtest card (MCP Apps
# widget).". Both resources now say what the card shows; the MCP Apps resource's `_meta` keeps no ChatGPT key.


def _read_card_resources(monkeypatch, profile: str) -> dict[str, dict]:
    """``resources/list`` and ``resources/read`` through a real FastMCP client: {uri: {description, meta}}."""
    from fastmcp import Client
    from keel.mcp.server import create_server

    monkeypatch.setenv("KEEL_SERVER_PROFILE", profile)
    monkeypatch.delenv("KEEL_TOOLSETS", raising=False)

    async def read() -> dict[str, dict]:
        out: dict[str, dict] = {}
        async with Client(create_server()) as client:
            for res in await client.list_resources():
                uri = str(res.uri)
                if not uri.startswith("ui://keel/cards/"):
                    continue
                contents = await client.read_resource(uri)
                item = contents[0].model_dump(by_alias=True)
                out[uri] = {"description": res.description, "meta": item.get("_meta") or {}}
        return out

    return asyncio.run(read())


def _kind(uri: str) -> str:
    return uri.rsplit("/", 1)[-1].split(".", 1)[0]


@pytest.mark.parametrize("profile", ["listed", "full"])
def test_every_card_resource_says_what_its_card_shows(monkeypatch, profile: str) -> None:
    """Seeds (2026-12-16, each reversed): the twin's ``openai/widgetDescription`` line taken out -> red on every twin;
    the old ``"Keel {title} card (… widget)."`` descriptions back -> red on every resource."""
    resources = _read_card_resources(monkeypatch, profile)
    twins = [u for u in resources if u.endswith(".openai.html")]
    apps = [u for u in resources if not u.endswith(".openai.html")]
    # Non-vacuity: the listed profile serves at least its four kinds, the full profile six (the preflight card rides
    # the live-write toolset, off by default).
    assert len(twins) == len(apps) >= (4 if profile == "listed" else 6), sorted(resources)
    for uri in twins:
        assert (
            resources[uri]["meta"].get("openai/widgetDescription")
            == WIDGET_DESCRIPTIONS[_kind(uri)]
        ), uri
    for uri in twins + apps:
        assert resources[uri]["description"] == WIDGET_DESCRIPTIONS[_kind(uri)], uri


def test_control_the_mcp_apps_resource_carries_no_chatgpt_key(monkeypatch) -> None:
    resources = _read_card_resources(monkeypatch, "listed")
    apps = [u for u in resources if not u.endswith(".openai.html")]
    assert apps
    for uri in apps:
        assert not [k for k in resources[uri]["meta"] if k.startswith("openai/")], (
            uri,
            resources[uri]["meta"],
        )
