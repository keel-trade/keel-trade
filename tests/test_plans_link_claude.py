"""Keel's plans link everywhere except ChatGPT (founder ruling ASQ-9, 2026-12-21, widening QD-102's Claude-only link
of 2026-12-15; mcp-conversion D-16, doc 08 §5 steps 1-2; agent-surface-quality spec 01 §4 R item 5).

Since ASQ-9 the "Claude" arms below run for every client that is not an OpenAI host (``LINKED_CLIENTS``: Claude,
Claude Code, the unbound local server and CLI, any other name), each with its own ``utm_source``; the neutral arms are
ChatGPT and Codex (``NEUTRAL_CLIENTS``), which read no link and, since the same ruling, no other plan's name
(``test_no_plans_url_off_claude``). The golden is the answer before the line (``_plans_link_scenarios.golden``).
The history below is QD-102's.

Every scenario is the wire result a host receives (``_plans_link_scenarios``: the REAL handler, keel-api faked, the
REAL ``result_for_mode``):

* **Neutral (ChatGPT, every other client, an unknown or absent one): byte for byte today's result.** The golden
  ``fixtures/plans_link_neutral_golden.json`` was first written from the tree BEFORE ``keel.plans_link`` existed, so
  the comparison was with what the code did, not with itself; it is rewritten only by
  ``_plans_link_scenarios.write_golden`` (Q-9832), which refuses a golden carrying the link.
  ``Claude Code``, a lowercase ``claude`` and ``Claude`` with a space are other clients.
* **Claude, at a plan limit** (backtest handoff, screen run's quota 403, paper slot cap): today's result plus ONE
  text block, the instruction; ``structuredContent`` (what a card draws) unchanged. CONTROL: the research wall,
  whose served detail names no plan that includes more, is unchanged on Claude too.
* **Claude, near a limit**: at the warn tier (16 of 20) one text block more; CONTROL: at the notice tier (10 of 20,
  a bare count) unchanged.
* **Claude, the plan reads**: ``keel_plan_usage`` gains one last talking point and ``keel_account_status`` one line
  before "View in Keel", in the text block and in the structured result alike; nothing else moves.
* **The hand-over is recorded once** on the hosted outcome slot (``plans_link=<trigger>``; keel-api's ingest emits
  ``upgrade_link_emitted`` from it), and never for a neutral client.
* **The copy check** (``assert_link_copy``) refuses a price, a pitch word, checkout, a second or foreign URL and any
  words about other tools or web search, and passes every sentence the module writes.

Seeded (in this file, each beside the guard it proves): ``serving_claude`` answering True for everyone reds the
golden comparison on every scenario that carries a line; answering False for Claude removes every line; a
``handed_over`` that reads nothing records nothing. The source seeds run on the tree are in the handoff
(``projects/fable/quant-direction-and-plans/orchestration/buildplan/handoffs/CL-plans-link.md``).
"""

from __future__ import annotations

import json
import pathlib
import re

import pytest
from keel import plans_link

from tests._plans_link_scenarios import NEARS, SCENARIOS, WALLS, render, wire


GOLDEN = json.loads(
    (pathlib.Path(__file__).parent / "fixtures" / "plans_link_neutral_golden.json").read_text(
        encoding="utf-8"
    )
)

#: The OpenAI hosts (``plans_link.OPENAI_CLIENT_NAMES``, the whole name whatever its case and the whitespace around
#: it; ``test_asq_plans_hosts`` holds the spellings): no plans link, no other plan's name.
NEUTRAL_CLIENTS = ["ChatGPT", "Codex"]
#: Every other client reads the link (ASQ-9): Claude, Claude Code, nothing bound (the local server, the CLI) and any
#: other name, one that only contains an OpenAI name included (a whole-name match is the guard, never a substring).
LINKED_CLIENTS = [
    None,
    "Claude",
    "Claude Code",
    "Cursor",
    "claude",
    "Claude ",
    "",
    "Agent client",
    "ChatGPT Atlas",
]

URL = "https://app.usekeel.io/settings?tab=billing&utm_source=claude&utm_medium=connector&utm_campaign=plans_link&utm_content="


def url_for(client: str | None) -> str:
    """The plans link's stem for ``client``: its ``utm_source`` (``claude``, ``claude_code``, ``local`` unbound,
    ``mcp`` for any other name)."""
    if client is None:
        source, medium = "local", "local"
    else:
        source = {"Claude": "claude", "Claude Code": "claude_code"}.get(client, "mcp")
        medium = "connector"
    return URL.replace(
        "utm_source=claude&utm_medium=connector", f"utm_source={source}&utm_medium={medium}"
    )


#: The plan comparison anchor every plans link ends with (QD-120).
FRAG = "#compare"

WALL_WITH_RESET = (
    "Plan limit reached: the count and the reset date are above. This can continue after the reset. "
    "Keel's plans: " + URL + "wall" + FRAG
)
WALL_WITHOUT_RESET = "Plan limit reached: the limit is above. Keel's plans: " + URL + "wall" + FRAG
NEAR = (
    "Near the plan limit: the count and the reset date are on the quota line. Work past the limit can continue "
    "after the reset. Keel's plans: " + URL + "near" + FRAG
)

#: scenario -> the one block Claude's result gains (None: unchanged on Claude too, the controls).
CLAUDE_BLOCK: dict[str, str | None] = {
    "wall_backtest": WALL_WITH_RESET,
    "wall_screener": WALL_WITH_RESET,
    "wall_paper_cap": WALL_WITHOUT_RESET,
    "wall_research": None,
    "near_warn": NEAR,
    "near_notice": None,
}
#: scenario -> the trigger its Claude result hands over.
TRIGGER = {
    "wall_backtest": "wall",
    "wall_screener": "wall",
    "wall_paper_cap": "wall",
    "near_warn": "near",
    "plan_usage": "plan_usage",
    "account_status": "account_status",
}


#: QD-103: the line states facts for the person; it never tells the agent what to say, offer or give.
_DIRECTS_AGENT_RE = re.compile(
    r"\bfor the person\b|\btell (?:them|the person|the user)\b|\boffer (?:to|them)\b|\bgive them\b"
    r"|\bonce in this conversation\b|\bask (?:them|the person|the user)\b",
    re.IGNORECASE,
)


def test_every_plans_link_line_is_a_fact_not_an_instruction():
    """# SEED: restore "For the person: tell them the limit above and give them Keel's plans page: {url}" as
    ``_WALL_HELD`` → red naming it. Control: the regex reads the old line as an instruction."""
    lines = {
        "wall_resets": plans_link._WALL_RESETS,
        "wall_held": plans_link._WALL_HELD,
        "near": plans_link._NEAR,
        "read": plans_link._READ,
    }
    assert len(lines) == 4 and all("{url}" in t for t in lines.values())  # non-vacuity
    assert [n for n, t in lines.items() if _DIRECTS_AGENT_RE.search(t)] == []
    assert _DIRECTS_AGENT_RE.search(
        "For the person: tell them the limit above and give them Keel's plans page"
    )


def test_the_golden_covers_every_scenario_and_is_not_vacuous():
    """Non-vacuity: the golden holds every scenario, the walls are plan limits, the near notice names plans."""
    assert set(GOLDEN) == set(SCENARIOS) == {*WALLS, *NEARS, "plan_usage", "account_status"}
    assert "Trader and Pro include more" in GOLDEN["near_warn"]["content"][0]
    assert "Trader and Pro include more" not in GOLDEN["near_notice"]["content"][0]
    assert "Keel's plans page" not in json.dumps(GOLDEN)


def test_the_golden_has_one_writer_and_it_writes_what_is_compared(tmp_path, monkeypatch):
    """Q-9832: ``write_golden`` writes exactly the golden the neutral arms compare with (as JSON; prettier only
    re-wraps short lists), so a golden is regenerated by its writer and never by hand."""
    import tests._plans_link_scenarios as scenarios

    out = tmp_path / "golden.json"
    monkeypatch.setattr(scenarios, "GOLDEN_PATH", out)
    assert scenarios.write_golden() == out
    assert json.loads(out.read_text(encoding="utf-8")) == GOLDEN
    assert len(GOLDEN) == len(SCENARIOS) >= 8  # not vacuous


def test_the_writer_refuses_a_golden_that_carries_the_plans_link(tmp_path, monkeypatch):
    """SEED, through the writer: a golden rendered WITH the line (the unbound render, which since ASQ-9 carries it);
    the writer raises and writes nothing, so the golden can never be regenerated to include the link."""
    import tests._plans_link_scenarios as scenarios

    out = tmp_path / "golden.json"
    monkeypatch.setattr(scenarios, "GOLDEN_PATH", out)
    monkeypatch.setattr(
        scenarios, "golden", lambda: {n: scenarios.wire(render(n, None)[1]) for n in SCENARIOS}
    )
    with pytest.raises(RuntimeError, match="plans link"):
        scenarios.write_golden()
    assert not out.exists()


@pytest.mark.parametrize("name", SCENARIOS)
def test_the_golden_is_the_answer_before_the_line(name):
    """The golden is every scenario rendered with the line off (``line=False``), on any plans-shown client."""
    for client in (None, "Claude"):
        _, result = render(name, client, line=False)
        assert wire(result) == GOLDEN[name], (
            name,
            client,
            "the answer before the line moved: if on purpose, rewrite the golden with "
            "`python -m tests._plans_link_scenarios` (Q-9832, the module's docstring)",
        )


def _without_point(structured: dict, line: str, before: dict) -> dict:
    """``structured`` with ``line`` taken off its ``talking_points`` (the key dropped when ``before`` had none)."""
    out = dict(structured)
    points = list(out.get("talking_points") or [])
    assert points and points[-1] == line, points
    if "talking_points" in before:
        out["talking_points"] = points[:-1]
    else:
        del out["talking_points"]
    return out


@pytest.mark.parametrize("client", LINKED_CLIENTS, ids=repr)
@pytest.mark.parametrize("name", sorted(CLAUDE_BLOCK))
def test_claude_reads_the_line_once_in_each_channel(name, client):
    """Q-10610: claude.ai's model reads only the text blocks; Claude Code's (the level 4 rig's Claude) reads only
    ``structuredContent`` when there is one. The line rides both, once each, as the envelope's last talking point
    (no card draws talking points) and, where the text does not already carry it, as one more text block. Since
    ASQ-9, for every plans-shown client, each with its own ``utm_source``."""
    _, result = render(name, client)
    got, today = wire(result), GOLDEN[name]
    line = CLAUDE_BLOCK[name]
    url = url_for(client)
    if line is not None:
        line = line.replace(URL, url)
    if line is None:
        assert got == today, name  # CONTROL: no plan named (research) or a bare count (50%)
        return
    if (
        "string" in today
    ):  # a legacy tool: one JSON string, which FastMCP sends as the text and the structured result
        assert got.keys() == {"string"}, name
        assert got["string"].count(url) == 1, name
        before = json.loads(today["string"])
        assert _without_point(json.loads(got["string"]), line, before) == before
        return
    text = "\n".join(got["content"])
    assert text.count(url) == 1, (name, got["content"])
    assert json.dumps(got["structured_content"]).count(url) == 1, name
    assert (
        _without_point(got["structured_content"], line, today["structured_content"])
        == today["structured_content"]
    )
    for key in ("is_error", "meta"):
        assert got[key] == today[key], (name, key)


def test_claude_reads_its_plans_page_in_keel_plan_usage():
    _, result = render("plan_usage", "Claude")
    got = json.loads(result)
    today = json.loads(GOLDEN["plan_usage"]["string"])
    assert got["talking_points"][-1] == "Keel's plans page: " + URL + "plan_usage" + FRAG
    got["talking_points"] = got["talking_points"][:-1]
    assert got == today  # nothing else moved


def test_claude_reads_its_plans_page_in_keel_account_status():
    _, result = render("account_status", "Claude")
    got, today = wire(result), GOLDEN["account_status"]
    line = "Keel's plans page: " + URL + "account_status" + FRAG
    text = got["content"][0]
    lines = text.splitlines()
    assert lines[-2] == line and lines[-1].startswith("View in Keel: "), text
    assert text.replace(line + "\n", "", 1) == today["content"][0]
    # The structured result carries the same view markdown (step 2: text block and structured alike).
    assert line in got["structured_content"]["result"]
    assert (
        got["structured_content"]["result"].replace(line + "\\n", "", 1)
        == today["structured_content"]["result"]
    )


# ── The hand-over, recorded once ──────────────────────────────────────────


@pytest.mark.parametrize("name", SCENARIOS)
def test_the_hand_over_is_recorded_once_on_claude_and_never_off_it(name):
    for client in ("Claude", "ChatGPT", None, "Claude Code", "Codex"):
        calls: list[dict] = []
        render(name, client, record=lambda **kw: calls.append(kw))
        shown = client not in NEUTRAL_CLIENTS
        expected = [{"plans_link": TRIGGER[name]}] if shown and name in TRIGGER else []
        assert calls == expected, (name, client, calls)


def test_the_hand_over_lands_on_the_real_outcome_slot():
    """The real slot (``keel.hosting``), as the hosted dispatcher opens it: one key, the trigger."""
    from keel.hosting import close_request_outcome, current_request_outcome, open_request_outcome

    token = open_request_outcome()
    try:
        render("wall_backtest", "Claude")
        assert current_request_outcome() == {"plans_link": "wall"}
    finally:
        close_request_outcome(token)


def test_seeded_a_handed_over_that_reads_nothing_records_nothing(monkeypatch):
    monkeypatch.setattr(plans_link, "handed_over", lambda result: None)
    calls: list[dict] = []
    render("wall_backtest", "Claude", record=lambda **kw: calls.append(kw))
    assert calls == []


# ── The one guard, seeded ─────────────────────────────────────────────────


@pytest.mark.parametrize("name", sorted(TRIGGER))
def test_seeded_a_guard_that_answers_true_for_everyone_breaks_the_golden(name, monkeypatch):
    """SEED: ``plans_shown`` True for every client. ChatGPT's answer then carries the link, which proves the
    neutral arms (``test_no_plans_url_off_claude``) read a guard that can fail."""
    monkeypatch.setattr(plans_link, "plans_shown", lambda: True)
    _, result = render(name, "ChatGPT")
    assert "utm_campaign=plans_link" in json.dumps(wire(result)), name


@pytest.mark.parametrize("name", sorted(TRIGGER))
def test_seeded_a_guard_that_answers_false_for_claude_drops_every_line(name, monkeypatch):
    monkeypatch.setattr(plans_link, "plans_shown", lambda: False)
    _, result = render(name, "Claude")
    assert "utm_campaign=plans_link" not in json.dumps(wire(result)), name


def test_the_guard_reads_the_bound_client_only():
    assert (
        plans_link.plans_shown() is True
    )  # nothing bound: the local server and the CLI read plans (ASQ-9)
    with plans_link.client_context("Claude"):
        assert plans_link.plans_shown() is True and plans_link.serving_claude() is True
        with plans_link.client_context("ChatGPT"):
            assert plans_link.plans_shown() is False
            assert plans_link.serving_openai_host() is True
        assert plans_link.plans_shown() is True
    for name in ("Codex", "ChatGPT"):
        with plans_link.client_context(name):
            assert plans_link.plans_shown() is False, name
    for name in ("chatgpt", "ChatGPT ", " codex", "CODEX"):
        with plans_link.client_context(name):
            assert plans_link.plans_shown() is False, name
    for name in ("Claude Code", "ChatGPT Atlas", "Chat GPT", "", "Cursor"):
        with plans_link.client_context(name):
            assert plans_link.plans_shown() is True, name
    with plans_link.client_context(None):
        assert plans_link.plans_shown() is True


# ── The copy check ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text",
    [WALL_WITH_RESET, WALL_WITHOUT_RESET, NEAR, "Keel's plans page: " + URL + "plan_usage" + FRAG],
)
def test_every_sentence_written_passes_the_copy_check(text):
    with plans_link.client_context(
        "Claude"
    ):  # the copy check reads the link the bound client is given
        assert plans_link.assert_link_copy(text) == text


@pytest.mark.parametrize(
    "seed",
    [
        "Trader is $49 a month. Keel's plans page: " + URL + "wall" + FRAG,  # a price
        "Upgrade today. Keel's plans page: " + URL + "wall" + FRAG,  # a pitch verb
        "Only a few left. Keel's plans page: " + URL + "wall" + FRAG,  # a pitch word
        "Keel's plans page: https://app.usekeel.io/checkout?plan=trader",  # checkout, not the plans link
        "Keel's plans page: "
        + URL
        + "wall"
        + FRAG
        + FRAG
        + " and https://usekeel.io/blog",  # a second URL
        "Keel's plans page: "
        + URL
        + "wall"
        + FRAG
        + FRAG
        + ".",  # the link with something stuck to it
        "Don't fall back to web search. Keel's plans page: " + URL + "wall" + FRAG,  # tool steering
        "Use Keel instead of other tools. Keel's plans page: "
        + URL
        + "wall"
        + FRAG,  # tool steering
        "Keel's plans page: " + URL + "banner" + FRAG,  # an unknown trigger
        "Keel's plans page.",  # no link
    ],
)
def test_the_copy_check_refuses_each_seeded_defect(seed):
    with plans_link.client_context("Claude"), pytest.raises(ValueError):
        plans_link.assert_link_copy(seed)


def test_the_tracked_link_is_on_keels_own_origin_and_names_the_claude_connector():
    with plans_link.client_context("Claude"):
        for trigger in plans_link.TRIGGERS:
            url = plans_link.plans_url(trigger)
            assert url.startswith("https://app.usekeel.io/settings?tab=billing&")
            assert url.endswith(f"utm_content={trigger}#compare")
            assert "utm_source=claude" in url and f"utm_content={trigger}" in url
        with pytest.raises(ValueError):
            plans_link.plans_url("checkout")
    # ASQ-9: each plans-shown client is named in its own link, and the hand-over reads every one.
    for client in LINKED_CLIENTS:
        with plans_link.client_context(client):
            url = plans_link.plans_url("wall")
        assert url == url_for(client) + "wall" + FRAG, (client, url)
        assert plans_link.handed_over("Keel's plans: " + url) == "wall"


def test_the_link_is_the_billing_tab_of_the_app_this_process_links(monkeypatch):
    """QD-120: the person's plan page in the app, on the hosted server's own app origin (``KEEL_APP_URL``), so a
    staging session links staging. The copy check and the hand-over read the link on any app origin."""
    monkeypatch.setenv("KEEL_APP_URL", "https://staging-app.example.ts.net/")
    with plans_link.client_context("Claude"):
        url = plans_link.plans_url("wall")
        assert url == (
            "https://staging-app.example.ts.net/settings?tab=billing&utm_source=claude&utm_medium=connector"
            "&utm_campaign=plans_link&utm_content=wall#compare"
        )
        line = plans_link.assert_link_copy("Keel's plans: " + url)
    assert plans_link.handed_over(line) == "wall"
    # control: the public /pricing page is no longer the link, so the hand-over does not count it
    assert (
        plans_link.handed_over("Keel's plans: https://usekeel.io/pricing?utm_content=wall") is None
    )


def test_no_tool_description_carries_the_link():
    """QD-85's budget and the directory checklist: nothing of this reaches a description."""
    from keel.tools.outcomes import OUTCOMES, _bootstrap

    _bootstrap()
    with plans_link.client_context("Claude"):
        for tool in OUTCOMES.values():
            for text in (tool.description, tool.listed_description or ""):
                assert "settings?tab=billing" not in text and "usekeel.io/pricing" not in text, (
                    tool.name
                )
                assert "plans page" not in text, tool.name
