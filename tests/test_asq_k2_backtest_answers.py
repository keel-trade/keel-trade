"""The backtest tools' answers carry their next step, near the top of what the model reads (agent-surface-quality
spec 01 §4 K, lane K2). The lines themselves are ``test_asq_k2_backtest_steps.py``; this file drives the real
handlers over recording clients (no network) and reads the two forms a model is given:

* the structured answer (Claude Code, ChatGPT and the agent runs read its JSON from the top): ``next`` is the first
  of the answer's own keys, straight after the ids and links;
* the text block (all claude.ai's model reads): ``next:`` is the first line after the headline, before every table
  and data line, and ``more`` is words, not JSON.

Every arm has its off or does-not-apply control: level 1 off is today's answer, and a line whose condition does not
hold is absent. The size arm pins the model-read text of a real hosted summary (a staging answer of 2026-12-21,
ids replaced) at or under what it was before this change, with the next step moved from its last line to its first.

SEEDS (2026-12-21, each reversed by reversing the edit):

* ``_backtest_steps.answered``: return ``extra`` before ``lead_with`` ⇒ the three ``…leads…`` arms red on the key
  order; the text arms stay green (the text's order is the catalogue's).
* ``_channels.LEVEL1_TEXT_LINES["comparison"]``: move the ``decision_home`` row back to the end ⇒
  ``test_a_compare_leads_with_where_its_conclusion_is_kept`` reds on the first text line.
* ``backtest_run``: pass ``floor=None`` in place of ``floor_line`` ⇒ ``test_a_clock_the_plan_does_not_run_on_paper…``
  reds; the first-backtest arm stays green.
* ``_channels.LEVEL1_TEXT_RENDER``: drop the ``("backtest", "more")`` row ⇒ the size arm reds on the text length and
  on the ``more`` line's form.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from keel.tools.outcomes import _backtest_steps as steps
from keel.tools.outcomes import _bootstrap, _channels, _toolsets

from tests.test_r3b_backtest_answers import (
    DETAIL,
    OFF,
    ON,
    RUN,
    STRATEGY,
    SUBMITTED,
    TRIED,
    W13_RECORD,
    W13_SERIES,
    W13_TOTALS,
    _run,
    _tolerant,
)


_bootstrap()

FIXTURE = Path(__file__).parent / "fixtures" / "asq_k2" / "l1_backtest_summarize.json"
OTHER_STRATEGY = "str_01dddddddddddddddddddddddd"
WINDOW = {
    "ran": {
        "start": "2025-12-13",
        "end_exclusive": "2026-12-13",
        "last_bar": "2026-12-12",
        "days": 365,
    }
}
CHECK = f'keel_research_plan(template="check", subjects=["Strategy(\\"{STRATEGY}@3\\")"])'
#: Report I §2.4's run: return −97.9%, fees $4,927 on $10,000.
COST_KILLED = {
    # The current era's stamp: an earlier era records no turnover or holding time, and the line then leaves them out.
    "trade_model": "reducing_order",
    "sharpe_ratio": -66.51,
    "total_return": -97.88,
    "max_drawdown": 97.9,
    "fees_pct_of_initial": 49.27,
    "total_fees_paid": 4927.23,
    "turnover": 1094.9,
    "avg_holding_duration": "0 days 01:00:00",
}


COMMIT = "cmt_01" + "e" * 24


def _finished(listing=None, **detail):
    """A finished run of ``STRATEGY`` v3, with the account's newest runs as ``listing`` (none: this run only)."""
    return _tolerant(
        {
            "POST /v1/backtests": {**SUBMITTED, "status": "queued"},
            f"GET /v1/backtests/{RUN}": {
                **DETAIL,
                "sequence_number": 3,
                # the id of the version the run measured, as keel-api's run detail serves it (review C M4)
                "commit_id": COMMIT,
                "window": WINDOW,
                **detail,
            },
            f"GET /v1/backtests/{RUN}/record": W13_RECORD,
            "POST /v1/find": TRIED,
            "GET /v1/backtests": {"data": listing or []},
        }
    )


def _minutes_ago(minutes: int) -> str:
    return (datetime.now(UTC) - timedelta(minutes=minutes)).isoformat()


def _other_run(run_id: str, strategy: str, *, minutes: int = 5, **window) -> dict:
    return {
        "id": run_id,
        "strategy_id": strategy,
        "status": "COMPLETED",
        "completed_at": _minutes_ago(minutes),
        "start_date": window.get("start", DETAIL["start_date"]),
        "end_date": window.get("end", DETAIL["end_date"]),
    }


def _own_keys(env: dict) -> list[str]:
    """The answer's own keys, in order: everything after the envelope's ids and links."""
    keys = list(env)
    return keys[keys.index("resource_uri") + 1 :] if "resource_uri" in keys else keys


def _text(env: dict, tool: str) -> str:
    """The text block the model reads, after the one-line ``card:`` preface every card answer opens with (restored by
    lane K1; it says what the card already shows). The answer's own text starts at the headline."""
    from keel.tools.outcomes._mcp_adapter import CARD_SHOWN_LINE, view_tool_result

    text = view_tool_result(json.dumps(env, default=str), tool).content[0].text
    return text.removeprefix(CARD_SHOWN_LINE).lstrip("\n")


def _labelled(text: str) -> list[str]:
    """The text block's lines after the headline: every ``label: …`` line, in order."""
    after = text.split("\n\n", 1)[1] if "\n\n" in text else ""
    return [line for line in after.split("\n") if ": " in line]


# ── The run: a first backtest ────────────────────────────────────────────────────────────────────────────────────


#: Level 1 with every capability, ``books_events`` among them: the one under which ``keel_paper_deploy`` publishes
#: ``commit_id``, so a paper start can name the run's version (review C M4). ``ON`` (the R3b file's) lacks it.
ALL_ON = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES)


def test_a_first_backtest_leads_with_the_check_the_later_half_and_paper():
    # where the paper tool's schema takes no `commit_id`, no paper start is offered: never one for another version
    assert "keel_paper_deploy" not in _run({"wait": True}, _finished(), ON)["next"]
    env = _run({"wait": True}, _finished(), ALL_ON)
    said = env["next"]
    assert said.startswith("First backtest of this strategy. ")
    assert (
        f"{CHECK} adds the Sharpe discounted for the configs tried, and the result under higher costs"
        in said
    )
    assert (
        f'keel_backtest_run(strategy_id="{STRATEGY}", version=3, start_date="2026-06-13", end_date="2026-12-13") '
        "runs the later half of this window alone" in said
    )
    # the paper start of THIS run's version, by its id
    assert (
        f'keel_paper_deploy(strategy_id="{STRATEGY}", commit_id="{COMMIT}") starts a paper run of that version'
        in said
    )
    # First of the answer's own keys in the JSON, and the first line after the headline in the text.
    assert _own_keys(env)[0] == "next"
    lines = _labelled(_text(env, "keel_backtest_run"))
    assert lines[0] == f"next: {said}"
    assert len(lines) > 4  # not vacuous: the data lines it precedes are there
    # Said once: the Check left `more`; the read that only adds stays.
    tools = [m["tool"] for m in env["more"]]
    assert "keel_research_plan" not in tools and "keel_backtest_summarize" in tools


def test_off_a_first_backtest_is_todays_answer():
    env = _run({"wait": True}, _finished(), OFF)
    assert "next" not in env and "more" not in env


def test_a_strategy_run_before_is_not_told_it_is_a_first_backtest():
    earlier = {
        **_other_run("btr_earlier", STRATEGY, start="2025-01-01", end="2025-06-01"),
        "completed_at": "2026-01-05T09:00:00+00:00",
    }
    env = _run({"wait": True}, _finished([earlier]), ON)
    assert "next" not in env
    # Control for "said once": nothing was said, so the Check is where it always was.
    assert "keel_research_plan" in [m["tool"] for m in env["more"]]


def test_a_clock_the_plan_does_not_run_on_paper_names_no_paper_start():
    """keel-api's ``serving_floor`` heads-up on the submit (the ``plan:`` line) means paper does not run this clock
    on this account's plan: the first backtest keeps the Check and the later half, and offers no paper start."""
    client = _finished()
    client.answers["POST /v1/backtests"] = {
        **SUBMITTED,
        "status": "queued",
        "serving_floor": {"floor": "1d", "requested": "15min", "applies": "paper", "plan": "free"},
    }
    env = _run(
        {"wait": True}, client, ALL_ON
    )  # with the capability under which a paper start is offered at all
    assert env["floor_notice"].startswith(
        "Paper on Free runs daily; this backtest is 15min"
    )  # not vacuous
    assert env["next"].startswith("First backtest of this strategy. ")
    assert "keel_paper_deploy" not in env["next"] and CHECK in env["next"]


# ── The run: runs of several strategies ──────────────────────────────────────────────────────────────────────────


def test_a_run_beside_another_strategys_run_gets_the_compare_call():
    env = _run({"wait": True}, _finished([_other_run("btr_other", OTHER_STRATEGY)]), ON)
    assert env["next"] == (
        "2 completed runs of 2 strategies over this window in the last hour: "
        f'keel_backtest_compare(backtest_ids=["btr_other", "{RUN}"]) sets them side by side'
    )
    assert _own_keys(env)[0] == "next"


def test_another_strategys_run_over_another_window_is_no_set():
    other = _other_run("btr_other", OTHER_STRATEGY, start="2024-01-01", end="2024-06-01")
    env = _run({"wait": True}, _finished([other]), ON)
    assert "keel_backtest_compare" not in env.get("next", "")
    # This strategy has no other run among the account's runs: it is still its first backtest.
    assert env["next"].startswith("First backtest of this strategy. ")


# ── The run: fees at least the result ────────────────────────────────────────────────────────────────────────────


def test_a_run_fees_destroyed_leads_with_the_dollar_line():
    env = _run({"wait": True}, _finished(metrics=COST_KILLED), ON)
    assert env["next"] == (
        "Fees paid $4,927.23, 49.27% of starting capital, are at least as large as the result before them: the "
        "return after fees, slippage and carry is −97.88%. Turnover 1,094.9× capital, average holding time 1.0 "
        f'hours. The dollar split by price, carry, fees and slippage: keel_backtest_summarize(backtest_id="{RUN}").'
    )
    assert _labelled(_text(env, "keel_backtest_run"))[0].startswith("next: Fees paid $4,927.23")
    # Control: the same run with ordinary fees says nothing about costs.
    assert "Fees paid" not in _run({"wait": True}, _finished(), ON)["next"]


# ── The watch: a run it finds finished is that run's result ──────────────────────────────────────────────────────


def _watch(client, state=ON) -> dict:
    from keel.tools.outcomes import backtest_watch as watch_tool
    from keel.tools.outcomes._base import ToolContext

    with _toolsets.level1_context(state):
        return watch_tool.BACKTEST_WATCH.handler(
            {"backtest_id": RUN, "skip_readiness": True, "timeout_s": 0},
            ToolContext(api_client=client),
        ).to_envelope()


def test_a_watch_that_finds_the_run_finished_carries_its_next_step():
    """A watch reads no tried count and holds no submit answer: a first backtest is proven by the listing alone
    (every run of the account in view, none other of this strategy), and paper is named only on the daily clock,
    which this fixture's run does not state."""
    env = _watch(_finished(), ALL_ON)
    assert env["next"].startswith("First backtest of this strategy. ")
    assert CHECK in env["next"] and "keel_paper_deploy" not in env["next"]
    assert _own_keys(env)[0] == "next"
    # Another strategy's run over the same window: the compare call, as on the run tool.
    beside = _watch(_finished([_other_run("btr_other", OTHER_STRATEGY)]))
    assert beside["next"].startswith(
        "2 completed runs of 2 strategies over this window in the last hour: "
    )
    # Controls: level 1 off, and a run still going, carry no next step.
    assert "next" not in _watch(_finished(), OFF)
    assert "next" not in _watch(_finished(status="RUNNING"))


# ── The summary ──────────────────────────────────────────────────────────────────────────────────────────────────


def _summary_client(totals: dict):
    return _tolerant(
        {
            f"GET /v1/backtests/{RUN}": {**DETAIL, "sequence_number": 3},
            f"GET /v1/backtests/{RUN}/record": W13_RECORD,
            f"GET /v1/backtests/{RUN}/series": W13_SERIES,
            f"GET /v1/backtests/{RUN}/totals": totals,
            "POST /v1/find": TRIED,
        }
    )


def _summarize(client, state=ON) -> dict:
    from keel.tools.outcomes import backtest_summarize as summarize_tool
    from keel.tools.outcomes._base import ToolContext

    with _toolsets.level1_context(state):
        return summarize_tool.BACKTEST_SUMMARIZE.handler(
            {"backtest_id": RUN}, ToolContext(api_client=client)
        ).to_envelope()


COSTS_OVER_PRICE = {
    **W13_TOTALS,
    "whole": {"pnl": -9787.79, "return": -0.978779},
    "by_source": {"price": 68.68, "funding": 2.02, "fees": 4927.23, "slippage": 4927.23},
}


def test_a_summary_whose_costs_exceed_the_price_move_leads_with_the_dollar_line():
    env = _summarize(_summary_client(COSTS_OVER_PRICE))
    said = env["next"]
    assert said.startswith(
        "Costs are larger than the price move: price +$68.68 against fees $4,927.23 and slippage $4,927.23 over "
        "365 days."
    )
    assert f"{CHECK} plans the Check, which runs it at 0 to 6 times these costs" in said
    assert _own_keys(env)[0] == "next"
    assert _labelled(_text(env, "keel_backtest_summarize"))[0] == f"next: {said}"
    tools = [m["tool"] for m in env["more"]]
    assert "keel_research_plan" not in tools and "keel_backtest_positions" in tools


def test_a_summary_the_price_move_carried_and_level1_off_carry_no_next():
    env = _summarize(_summary_client(W13_TOTALS))  # price +$2,074.52 against $529.64 of costs
    assert "next" not in env
    assert "keel_research_plan" in [m["tool"] for m in env["more"]]
    assert "next" not in _summarize(_summary_client(COSTS_OVER_PRICE), OFF)


# ── The compare ──────────────────────────────────────────────────────────────────────────────────────────────────

RECORDS = _toolsets.Level1State(
    on=True, capabilities=frozenset({"records", "find", "comparable", "series", "measures"})
)


def _compare_one_strategy(state=RECORDS) -> dict:
    from keel.tools.outcomes import backtest_compare as compare_tool
    from keel.tools.outcomes._base import ToolContext

    from tests.test_r3c_c_answers import SET_IDS, _set_client

    with _toolsets.level1_context(state):
        return compare_tool.BACKTEST_COMPARE.handler(
            {"backtest_ids": SET_IDS[:2]}, ToolContext(api_client=_set_client())
        ).to_envelope()


def test_a_compare_leads_with_where_its_conclusion_is_kept():
    from tests.test_r3c_c_answers import SET_IDS, SET_STRATEGY

    env = _compare_one_strategy()
    assert env["decision_home"] == (
        f"A decision about {SET_STRATEGY} (keep, change, set aside, retire) is kept in Keel as a record: "
        f'keel_record(kind="decision", about="{SET_STRATEGY}", choice=<keep, change, set_aside or retire>, '
        f'rests_on=["{SET_IDS[0]}", "{SET_IDS[1]}"]). `keel_find` returns it in a later session.'
    )
    own = [key for key in list(env) if key not in ("share_url", "hero_url", "url_line")]
    assert own.index("decision_home") <= 1, own[:4]  # after `next`, when the compare carries one
    assert _channels.level1_lines(env, "comparison")[0] == f"decision: {env['decision_home']}"
    assert "decision_home" not in _compare_one_strategy(_toolsets.LEVEL1_OFF)


def test_a_compare_across_strategies_names_the_finding_record():
    """Today only runs of one strategy were told where a conclusion is kept (Q-9758's scope)."""
    from tests.test_r3c_c_answers import SET_IDS
    from tests.test_rl2_c5_series_compare import OTHER_STRATEGIES, _across

    env = _across(RECORDS, SET_IDS[:3], OTHER_STRATEGIES)
    said = env["decision_home"]
    assert said.startswith(
        f'What this comparison showed is kept in Keel as a record: keel_record(kind="finding", about="{SET_IDS[0]}", '
        "fact=<what it showed, one sentence>, rests_on=["
    )
    assert all(run_id in said for run_id in SET_IDS[:3])
    # A caller whose surface lists no `keel_record` is told nothing.
    without = _toolsets.Level1State(on=True, capabilities=frozenset({"comparable", "series"}))
    assert "decision_home" not in _across(without, SET_IDS[:3], OTHER_STRATEGIES)


def test_a_compares_more_says_a_repeated_read_once_with_every_call():
    """A compare offers the tried breakdown once a run, word for word the same: the text says the words once and
    keeps every call (three runs: about 300 characters; eight runs: about 1,000)."""
    from tests.test_r3c_c_answers import SET_IDS
    from tests.test_rl2_c5_series_compare import OTHER_STRATEGIES, _across

    env = _across(RECORDS, SET_IDS[:3], OTHER_STRATEGIES)
    tried = [m for m in env["more"] if m["tool"] == "keel_find"]
    assert (
        len(tried) == 3 and len({m["adds"] for m in tried}) == 1
    )  # not vacuous: three entries, one sentence
    with _toolsets.level1_context(RECORDS):
        (more,) = [x for x in _channels.level1_lines(env, "comparison") if x.startswith("more: ")]
    assert more.count(tried[0]["adds"]) == 1 and " each add " in more
    for entry in tried:
        assert f'keel_find(question="tried", ref="{entry["args"]["ref"]}")' in more
    # Control: entries that add different things are each said with their own words.
    assert (
        steps.more_text(
            [
                {"tool": "keel_a", "args": {"x": 1}, "adds": "one thing"},
                {"tool": "keel_b", "args": {"y": "z"}, "adds": "another"},
            ]
        )
        == 'keel_a(x=1) adds one thing; keel_b(y="z") adds another'
    )
    assert (
        steps.more_text([{"tool": "keel_a", "args": "x", "adds": "y"}]) is None
    )  # not an entry: the block as served


# ── Size: a real hosted summary's model-read text ────────────────────────────────────────────────────────────────

#: The text block of the fixture before this change (measured 2026-12-21 with ``operational_lines`` and
#: ``level1_lines`` as they were): 6,365 characters, its ``more`` line 1,053 of them and last.
TEXT_BEFORE = 6_365
MORE_LINE_BEFORE = 1_053
#: After (measured): 6,175, with the next step (176 characters) added as the first line and ``more`` and
#: ``volatility`` as words. The structured answer is 184 characters longer (the ``next`` string), its next step at
#: character 1,145 where ``more`` sat at 12,478. Review C M4 (2026-12-21): the next step's paper call names the run's
#: version (``commit_id="cmt_…"``) and says "meets the thresholds in `good_result`", 60 characters more: 6,235, still
#: 130 under the text before. agentic-finance (2026-12-22): the paper call uses a paper slot, so the step names its
#: dry run (``_backtest_steps.PRICE_FIRST_WORDS``), a sentence more: 6,288, still 77 under.
TEXT_PIN = 6_288


def _fixture_answer() -> dict:
    """The fixture as the summarize tool would now serve it: its own keys through ``summary_answered``."""
    served = json.loads(FIXTURE.read_text())
    base = ("share_url", "run_id", "hero_url", "url_line", "summary_metrics", "resource_uri")
    extra = {k: v for k, v in served.items() if k not in base}
    extra = steps.summary_answered(extra, summary_metrics=served["summary_metrics"], completed=True)
    return {**{k: served[k] for k in base}, **extra}


def test_a_hosted_summarys_text_is_no_longer_and_leads_with_its_next_step():
    new = _toolsets.Level1State(
        on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES, hosted_definitions="new"
    )
    with _toolsets.level1_context(new), _toolsets.research_served_context(True):
        env = _fixture_answer()
        text = _text(env, "keel_backtest_summarize")
        structured, _card = _channels.partition(env, "backtest", move_card=True)
    lines = _labelled(text)
    assert lines[0].startswith(
        "next: This run meets the thresholds in `good_result`. keel_paper_deploy("
        'strategy_id="str_01k2fixture0000000000000001", commit_id="cmt_01k2fixture0000000000000001")'
    )
    assert (
        text.index("next: ") < 800
    )  # straight after the headline; the next step was the last line, at 5,300
    (more,) = [line for line in lines if line.startswith("more: ")]
    assert more.startswith(
        'more: keel_backtest_positions(backtest_id="btr_01k2fixture0000000000000001") adds '
    )
    assert len(more) < MORE_LINE_BEFORE and "{" not in more.replace(
        '{"', ""
    )  # words, every entry kept
    assert more.count(" adds ") == len(env["more"]) == 4
    assert len(text) <= TEXT_PIN < TEXT_BEFORE, len(text)
    # The structured answer: `next` is the first of the answer's own keys, before every block.
    dumped = json.dumps(structured, default=str)
    assert dumped.index('"next"') < dumped.index('"status"') < dumped.index('"conditions"')
    # Nothing an agent or the card reads left the answer: every key of the served answer is still there.
    assert set(json.loads(FIXTURE.read_text())) <= set(env)


def test_the_volatility_line_keeps_its_figure_measure_and_days():
    block = json.loads(FIXTURE.read_text())["volatility"]
    said = steps.volatility_text(block)
    assert said == (
        "0.4693861735338053 (volatility.research.daily, 192 days, warm-up days counted); carry basis curves"
    )
    # A block with no served figure is not worded: the line falls back to the block as served.
    assert steps.volatility_text({"warmup": {"traded_from": "2026-01-10"}}) is None
    assert _channels.level1_lines({"volatility": {"days": {"count": 3}}}, "backtest") == [
        'volatility: {"days":{"count":3}}'
    ]
