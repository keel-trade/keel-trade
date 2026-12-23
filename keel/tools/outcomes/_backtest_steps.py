"""The next steps a backtest answer carries, each a fact about THIS result with a ready call (agent-surface-quality
spec 01 §4 K, lane K2; decisions ASQ-10, ASQ-15).

The usage review of 2026-12-21 (report I) read what an agent is given at the points where journeys stop. After a
first backtest the Check sat in the last 845 of about 14,000 characters, and a second window and the paper start
were in none of 132 results; runs of several strategies got no compare call; a run that costs destroyed showed the
fee rate and no dollars; a sweep of one-off strategies was never told a run takes ``set``; a compare named the
record only for runs of one strategy, as its last line.

Every line here is offered, never required (ASQ-15), appears only when its condition holds for the result at hand,
and is built from fields the answer already carries: no number is computed that the answer does not serve. They
ride keys the answers already publish (``next``, and ``decision_home`` on a compare), so no output schema moves,
and they are served with level 1 on only: off, every answer is today's.

Sources of the wording (the lane's handoff holds the full table): the ``overfit-check``, ``backtest-and-analyze``,
``strategy-fork-and-iterate`` and ``deploy-and-monitor`` skills, the ``research_recipes`` help topic, and the lines
earlier rounds proved (the compare hint, ``check_more``, ``sweep_note``, ``DECISION_HOME``).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any


#: Rows of the account's newest runs one finished run reads: the compare hint's own limit
#: (``_backtest_view.MAX_COMPARE_IDS``), so the one listing request is the same size it was (a listed run carries its
#: whole metrics block, about 5 KB a row; report M measured 25 KB for five rows). It drops only the strategy filter.
RECENT_RUNS_LIMIT = 8

#: Distinct strategies backtested within the hour from which the ``set`` and settings-map sentence is said (report
#: I §2.5: a sweep is four or more one-off strategies in a session; the third is where the pattern shows).
SEVERAL_STRATEGIES = 3

#: What a study plan call spends, as every plan offer says it (``_backtest_view.PLAN_SPENDS_WORDS``, R8W item 4).
SPENDS_NOTHING = "planning spends nothing"

#: ASQ-14: grids exist and are not part of this account's plan. No plan is named: a run's answer is not a limit the
#: person reached (research spec 14 SC-6, Q-9811); the plans that include maps are named at the map's own wall.
MAPS_EXIST_NOT_ON_PLAN = (
    "a settings map runs a range of values as one study and is not part of this account's plan"
)


def _call(tool: str, args: dict[str, Any]) -> str:
    from ._research_view import next_call

    return next_call(tool, args)


def _listed(tool: str) -> bool:
    from keel.errors import tool_on_surface

    return tool_on_surface(tool)


# ── The account's newest runs, read once ─────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class RecentRuns:
    """What the account's newest runs say about one finished run (:func:`recent_runs`).

    ``same`` and ``others`` are completed runs of the last hour over this run's window, oldest first, as ``(run id,
    end date, strategy id)``: ``same`` of this run's strategy (this run included, last), ``others`` of other
    strategies. ``other_windows`` counts this strategy's runs of the hour over another window. ``strategies`` is how
    many strategies have a completed run in the hour, this one included. ``alone`` is whether no other completed run
    of this strategy is among the rows, at any age; ``complete`` whether the rows are every run the account has."""

    same: tuple[tuple[str, date | None, str], ...] = ()
    others: tuple[tuple[str, date | None, str], ...] = ()
    other_windows: int = 0
    strategies: int = 1
    alone: bool = False
    complete: bool = False


def recent_runs(
    rows: Any,
    *,
    backtest_id: Any,
    strategy_id: Any,
    start_date: Any = None,
    end_date: Any = None,
    limit: int = RECENT_RUNS_LIMIT,
    now: datetime | None = None,
) -> RecentRuns:
    """:class:`RecentRuns` for one finished run, from the listing's rows (``GET /v1/backtests``, newest first).

    The window rule is the compare hint's own (``_backtest_view._same_window``, Q-1878): a run over another window is
    not a variant of this one. This run may not be in the listing yet (it finished moments ago); it is the newest,
    so it goes last."""
    from ._backtest_view import (
        _SUCCESS,
        COMPARE_WINDOW_S,
        _completed_at,
        _parse_date,
        _same_window,
        normalized_status,
    )

    rows = [row for row in rows or [] if isinstance(row, dict)]
    cutoff = (now or datetime.now(UTC)) - timedelta(seconds=COMPARE_WINDOW_S)
    this = (_parse_date(start_date), _parse_date(end_date))
    this_id, this_strategy = str(backtest_id), str(strategy_id)
    same: list[tuple[Any, str, date | None, str]] = []
    others: list[tuple[Any, str, date | None, str]] = []
    other_windows = 0
    alone = True
    in_hour = {this_strategy}
    for row in rows:
        if normalized_status(row) not in _SUCCESS:
            continue
        run_id = row.get("id") or row.get("backtest_id")
        owner = row.get("strategy_id")
        if not run_id or not owner:
            continue
        run_id, owner = str(run_id), str(owner)
        mine = owner == this_strategy
        if mine and run_id != this_id:
            alone = False
        stamp = _completed_at(row)
        if stamp is None:
            continue
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=UTC)
        if stamp < cutoff:
            continue
        in_hour.add(owner)
        row_end = _parse_date(row.get("end_date"))
        if run_id != this_id and not _same_window(
            this, (_parse_date(row.get("start_date")), row_end)
        ):
            other_windows += 1 if mine else 0
            continue
        (same if mine else others).append((stamp, run_id, row_end, owner))
    ordered = [(run_id, end, owner) for _, run_id, end, owner in sorted(same, key=lambda r: r[0])]
    if this_id not in [run_id for run_id, _, _ in ordered]:
        ordered.append((this_id, this[1], this_strategy))
    return RecentRuns(
        same=tuple(ordered),
        others=tuple(
            (run_id, end, owner) for _, run_id, end, owner in sorted(others, key=lambda r: r[0])
        ),
        other_windows=other_windows,
        strategies=len(in_hour),
        alone=alone,
        complete=len(rows) < limit,
    )


# ── Compare: runs of one strategy (the proven line), and of several ──────────────────────────────────────────────


def compare_line(recent: RecentRuns | None) -> str | None:
    """The compare call for the set a finished run joins, or None for a run that joins none.

    Runs of ONE strategy in the last hour keep the line as it has always read (``_backtest_view.compare_next``; in
    prod a compare followed a run directly in 161 of 224 first uses, report I §2.3). Runs of SEVERAL strategies over
    one window, which got no line, get the same call, counted by strategy: an agent that builds each variant as its
    own strategy compares them the same way. The ids are the latest ``MAX_HINT_IDS``, oldest first, this run last."""
    from ._backtest_view import MAX_HINT_IDS

    if recent is None:
        return None
    if len(recent.same) >= 2:
        runs = list(recent.same)
        where = "on this strategy" if not recent.other_windows else "over this run's window"
        count = f"{len(runs)} completed runs {where} in the last hour"
    elif recent.others:
        runs = [*recent.others, *recent.same]
        strategies = len({owner for _, _, owner in runs})
        count = f"{len(runs)} completed runs of {strategies} strategies over this window in the last hour"
    else:
        return None
    total = len(runs)
    runs = runs[-MAX_HINT_IDS:]
    if total > len(runs):
        count += f"; the latest {len(runs)}"
    listed = ", ".join(f'"{run_id}"' for run_id, _, _ in runs)
    line = f"{count}: keel_backtest_compare(backtest_ids=[{listed}]) sets them side by side"
    if len({end for _, end, _ in runs if end is not None}) > 1:
        line += "; their end dates differ"
    return line


def first_settable_address(settings: Any) -> str | None:
    """The first address of a run's ``settings`` block that a run can set (``_settings_view.setting_line``:
    ``address = value (label)``, a row that cannot be set says so after a dash), or None."""
    lines = settings.get("lines") if isinstance(settings, dict) else None
    for line in lines or []:
        if not isinstance(line, str) or " = " not in line or "not settable" in line:
            continue
        address = line.split(" = ", 1)[0].strip()
        if address:
            return address
    return None


def set_and_map_sentence(
    recent: RecentRuns | None,
    *,
    strategy_id: Any,
    sequence: Any,
    settings: Any = None,
    templates_included: Any = None,
    varied: Any = False,
) -> str | None:
    """Several one-off strategies in a row (report I §2.5: 95 orgs ran four or more separate strategies in a
    session, 17 ever ran a settings study, and no result named ``set``): that one run takes a setting with no new
    strategy, and that a settings map runs a range as one study, with its plan call where this account's plan
    includes maps and the plain fact where it does not (ASQ-14).

    Said from :data:`SEVERAL_STRATEGIES` strategies backtested in the hour, on a run of a saved version, where the
    service serves ``set``. ``templates_included`` is the study templates the account's plan includes, as the
    run's own settings read served them; unknown (None), the map is not mentioned."""
    from ._backtest_view import level1_on_for

    if recent is None or recent.strategies < SEVERAL_STRATEGIES or varied:
        return None
    if not isinstance(strategy_id, str) or not strategy_id or not level1_on_for("variations"):
        return None
    address = first_settable_address(settings)
    where = "; this version's addresses are in `settings`" if address else ""
    made = f'keel_backtest_run(strategy_id="{strategy_id}", set={{"{address or "<address>"}": <value>}})'
    line = f"One run takes a changed setting, with no new strategy or version: {made}{where}"
    if isinstance(templates_included, list):
        from ._toolsets import research_served
        from .strategy_get import study_ref

        subject = study_ref(strategy_id, sequence)
        if "map" not in templates_included:
            line += f"; {MAPS_EXIST_NOT_ON_PLAN}"
        elif subject is not None and research_served():
            plan = _call("keel_research_plan", {"template": "map", "subjects": [subject]})
            line += (
                f"; a settings map runs a range of values as one study: {plan} ({SPENDS_NOTHING})"
            )
    return line + "."


# ── Costs larger than what the run made before them ──────────────────────────────────────────────────────────────


def _num(value: Any) -> float | None:
    from ._backtest_view import _number

    return _number(value)


def _money(value: float) -> str:
    return f"${abs(value):,.2f}"


def _signed_money(value: float) -> str:
    from ._backtest_view import MINUS

    return f"{MINUS if value < 0 else '+'}{_money(value)}"


def _traded_and_held(metrics: Any) -> str | None:
    """``Turnover 1,094.9× capital, average holding time 1.0 hours`` from the run's stored turnover and holding
    time, each printed as the run's own headline prints it; None when neither is stored."""
    from ._backtest_view import _duration

    metrics = metrics if isinstance(metrics, dict) else {}
    parts = []
    turnover = _num(metrics.get("turnover"))
    if turnover is not None:
        parts.append(f"turnover {turnover:,.1f}× capital")
    held = metrics.get("avg_holding_duration") or metrics.get("avg_holding")
    if held not in (None, ""):
        shown = _duration(held)
        if shown and shown != "—":
            parts.append(f"average holding time {shown}")
    if not parts:
        return None
    said = ", ".join(parts)
    return said[0].upper() + said[1:]


def fees_at_least_the_result(metrics: Any) -> bool:
    """Whether a run's fees alone are at least as large as what it made or lost before them, from the two stored
    figures the worker's own fee share is derived from (``fees_pct_of_initial`` and ``total_return``, both percent
    of starting capital; ``services/backtest-worker/src/metrics.derive_fees_pct_of_gross_profit``): a net loss, with
    ``fees >= |return + fees|``. That is the run whose fee share line vanishes or passes 100% (report I §2.4)."""
    metrics = metrics if isinstance(metrics, dict) else {}
    fees, net = _num(metrics.get("fees_pct_of_initial")), _num(metrics.get("total_return"))
    if fees is None or net is None:
        return False
    return net < 0 and fees > 0 and fees >= abs(net + fees)


def run_cost_line(metrics: Any, backtest_id: Any) -> str | None:
    """A finished run that fees destroyed says so in dollars, with the read that splits them (report I §2.4: the
    run's answer showed the fee rate, the dollar line was one call further and mid-answer, and `fee share` is absent
    on exactly this run). Every figure is the run's stored one; the split by price, carry, fees and slippage is the
    summary's read, named, never estimated here."""
    if not fees_at_least_the_result(metrics):
        return None
    paid = _num(metrics.get("total_fees_paid"))
    fees, net = _num(metrics["fees_pct_of_initial"]), _num(metrics["total_return"])
    if paid is None or fees is None or net is None or not backtest_id:
        return None
    from ._backtest_view import _signed

    line = (
        f"Fees paid {_money(paid)}, {fees:.2f}% of starting capital, are at least as large as the result before "
        f"them: the return after fees, slippage and carry is {_signed(net, 2, '%')}."
    )
    traded = _traded_and_held(metrics)
    if traded:
        line += f" {traded}."
    split = _call("keel_backtest_summarize", {"backtest_id": str(backtest_id)})
    return f"{line} The dollar split by price, carry, fees and slippage: {split}."


def costs_exceed_price(by_source: Any) -> bool:
    """Whether a summary's served split says fees and slippage together are larger than the price move, in either
    direction: ``fees + slippage > |price|`` on the three figures ``GET /totals`` served. A split that kept no price
    or no slippage answers no."""
    parts = by_source.get("by_source") if isinstance(by_source, dict) else None
    if not isinstance(parts, dict):
        return False
    price, fees, slippage = (_num(parts.get(k)) for k in ("price", "fees", "slippage"))
    if price is None or fees is None or slippage is None:
        return False
    return fees + slippage > 0 and fees + slippage > abs(price)


def summary_cost_line(
    by_source: Any,
    *,
    metrics: Any = None,
    activity: Any = None,
    strategy_id: Any = None,
    sequence: Any = None,
    varied: Any = False,
) -> str | None:
    """The dollar line of a summary whose costs are larger than its price move: price against fees and slippage as
    served, the turnover, holding time and orders a day beside them, and the Check's plan call, whose cost stress
    runs the strategy at 0 to 6 times these costs and names the multiple at which its return is gone
    (``research_recipes``, "Are costs eating it").

    No holding period that would survive the costs is given: nothing the answer carries measures it."""
    if not costs_exceed_price(by_source):
        return None
    parts = by_source["by_source"]
    stretch = by_source.get("stretch") if isinstance(by_source.get("stretch"), dict) else {}
    days = stretch.get("days")
    over = f" over {days} days" if isinstance(days, int) and not isinstance(days, bool) else ""
    line = (
        f"Costs are larger than the price move: price {_signed_money(_num(parts['price']))} against fees "
        f"{_money(_num(parts['fees']))} and slippage {_money(_num(parts['slippage']))}{over}."
    )
    beside = [said for said in (_traded_and_held(metrics),) if said]
    per_day = _num(activity.get("orders_a_day")) if isinstance(activity, dict) else None
    if per_day is not None:
        beside.append(f"{per_day:,.1f} orders a day")
    if beside:
        line += (
            " " + ", ".join(beside) + "; each fill pays fees and slippage, on entry and on exit."
        )
    check = check_call(strategy_id, sequence, varied=varied)
    if check:
        line += (
            f" {check} plans the Check, which runs it at 0 to 6 times these costs and names the multiple at "
            f"which the return is gone ({SPENDS_NOTHING})."
        )
    return line


# ── The calls of a first backtest, and of a result that meets the bar ────────────────────────────────────────────


def check_call(strategy_id: Any, sequence: Any, *, varied: Any = False) -> str | None:
    """The Check's plan call on a saved version, or None: Research not served, a variation (a study names a saved
    version, L2-9), or no version a study can name."""
    from ._toolsets import research_served
    from .strategy_get import study_ref

    if varied or not research_served():
        return None
    subject = study_ref(strategy_id, sequence)
    if subject is None:
        return None
    return _call("keel_research_plan", {"template": "check", "subjects": [subject]})


def later_half_call(strategy_id: Any, sequence: Any, window: Any) -> str | None:
    """The run of the later half of this run's window, alone: the second window the ``overfit-check`` method and
    the good-result marker's ``halves`` already name (``_backtest_view.halves_for``, a run of 60 days or more), on
    the same version. One call, its dates the run's own window's; never a chain (spec 05 R-L4 kept the halves out of
    the good-result line as a three-call chain; spec 01 §4 K asks for the second window as one ready call)."""
    from ._backtest_view import halves_for

    halves = halves_for(window)
    if not halves or not isinstance(strategy_id, str) or not strategy_id:
        return None
    start, end = halves[1]
    args: dict[str, Any] = {"strategy_id": strategy_id}
    if isinstance(sequence, int) and not isinstance(sequence, bool) and sequence >= 1:
        args["version"] = sequence
    args.update({"start_date": start, "end_date": end})
    return _call("keel_backtest_run", args)


def paper_call(strategy_id: Any, commit_id: Any = None) -> str | None:
    """The paper start of the VERSION a result is about, or None.

    Review C M4 (2026-12-21): ``keel_paper_deploy(strategy_id=…)`` alone starts the strategy's newest version, which
    need not be the one the result measured (a run of ``version=2`` read "This run meets Keel's bar" beside a call
    that started version 5). So the call names the version by its ``commit_id``, the run's own, and is said only
    where all three hold: this surface lists the paper start, the result names its version's id, and the tool's
    served schema takes ``commit_id`` (published while the service lists ``books_events``,
    ``paper_deploy.BOOKS_CAPABILITY``). Otherwise None: no paper start is offered, never one for another version."""
    from . import _toolsets
    from .paper_deploy import BOOKS_CAPABILITY

    if not isinstance(strategy_id, str) or not strategy_id or not _listed("keel_paper_deploy"):
        return None
    if not isinstance(commit_id, str) or not commit_id or not _toolsets.level1_on(BOOKS_CAPABILITY):
        return None
    return _call("keel_paper_deploy", {"strategy_id": strategy_id, "commit_id": commit_id})


#: agentic-finance: a suggested call that uses an allowance can be priced first, by the same call.
PRICE_FIRST_WORDS = "The same call with `dry_run` says what it would use."


def _price_first(*calls: str | None) -> str:
    """:data:`PRICE_FIRST_WORDS` after a line that suggests a call that uses an allowance, once the service lists
    ``orders`` (``dry_run`` is refused before that); else nothing."""
    from ._orders import ORDERS_CAPABILITY
    from ._toolsets import level1_on

    return f" {PRICE_FIRST_WORDS}" if any(calls) and level1_on(ORDERS_CAPABILITY) else ""


PAPER_WORDS = "starts a paper run of that version at live prices, with simulated fills"


def is_first_backtest(recent: RecentRuns | None, tried: Any) -> str | None:
    """How this run is the strategy's first, in the words that are proven, or None when it is not known to be.

    ``"First backtest of this strategy."`` when the listing held every run of the account and no other of this
    strategy; ``"One version of this strategy tried so far."`` when keel-api's tried count for the strategy's family
    is one version and none of the account's newest runs is another run of it."""
    from ._backtest_view import _tried_configs

    if recent is None or not recent.alone:
        return None
    if recent.complete:
        return "First backtest of this strategy."
    if _tried_configs(tried) == 1:
        return "One version of this strategy tried so far."
    return None


def first_backtest_line(
    recent: RecentRuns | None,
    *,
    tried: Any,
    strategy_id: Any,
    sequence: Any,
    window: Any,
    total_return: Any = None,
    floor: Any = None,
    varied: Any = False,
    commit_id: Any = None,
) -> str | None:
    """A strategy's first backtest names what tests it next, each a ready call (report I §2.2: 112 of 175 orgs stop
    at one backtested strategy; the first recommendation named no tool): the Check, the later half of this window
    alone, and the paper start. Each part only where it applies: the Check where Research is served, the half for a
    run of 60 days or more, paper where the tool is listed, the run made money and the account's plan runs paper on
    this strategy's clock (``floor``: the submit's ``serving_floor`` heads-up says it does not).

    agentic-finance F7: with the Check offered, the line ends at its offers. The sentence that prices the spending
    calls stood last, right after the paper start, and Opus dry-ran the paper start and ran no Check where it had
    run two before (rig J02). Planning the Check spends nothing and says what it would use; without a Check
    to offer, the sentence stays."""
    if varied:
        return None
    fact = is_first_backtest(recent, tried)
    if fact is None:
        return None
    offers = []
    # The Check in the words its `more` entry always had (`_backtest_view.check_more`, L2-23 and R8W item 4: what it
    # adds, and what planning spends), so the step reads the same wherever an answer names it.
    from ._backtest_view import check_more

    check = check_more(strategy_id, sequence, tried=tried)
    if check:
        offers.append(f"{_call(check['tool'], check['args'])} adds {check['adds']}")
    half = later_half_call(strategy_id, sequence, window)
    if half:
        offers.append(f"{half} runs the later half of this window alone")
    made = _num(total_return)
    paper = None
    if made is not None and made > 0 and not floor:
        paper = paper_call(strategy_id, commit_id)
        if paper:
            offers.append(f"{paper} {PAPER_WORDS}")
    if not offers:
        return None
    return f"{fact} " + "; ".join(offers) + "." + ("" if check else _price_first(half, paper))


#: Review C M4: the marker is a set of thresholds the ``good_result`` line states, said as that ("meets Keel's bar"
#: read as Keel endorsing the run).
BAR_MET_WORDS = "This run meets the thresholds in `good_result`."


def bar_met_paper_line(
    good_result: Any, strategy_id: Any, *, commit_id: Any = None, varied: Any = False
) -> str | None:
    """A result that meets the recorded marker names the paper start of ITS version, one call (report I §2.6: a
    good result pointed at live in the web app, and paper was in 0 of 132 results). The marker is the worker's,
    whose thresholds the ``good_result`` line states; a person's own bar is not a field of a backtest answer. None
    where the run's version cannot be named in the call (:func:`paper_call`)."""
    if varied or not isinstance(good_result, dict) or not good_result:
        return None
    paper = paper_call(strategy_id, commit_id)
    if paper is None:
        return None
    return f"{BAR_MET_WORDS} {paper} {PAPER_WORDS}.{_price_first(paper)}"


# ── One `next` for a finished run, and for a summary ─────────────────────────────────────────────────────────────


def run_next(
    *,
    recent: RecentRuns | None,
    metrics: Any,
    tried: Any,
    window: Any,
    backtest_id: Any,
    strategy_id: Any,
    sequence: Any,
    good_result: Any = None,
    floor: Any = None,
    settings: Any = None,
    templates_included: Any = None,
    varied: Any = False,
    commit_id: Any = None,
) -> str | None:
    """The ``next`` of a finished run, level 1 on: at most two sentences, by what this result is. ``commit_id`` is
    the id of the version the run measured, which a paper start names (:func:`paper_call`).

    1. Fees at least the result: the dollar line (and the compare call, when the run joins a set).
    2. A set of runs: the compare call, alone exactly as it has always read; with runs of several strategies in the
       hour, the ``set`` and settings-map sentence after it.
    3. The strategy's first backtest: the Check, the later half and the paper start.
    4. A result that meets Keel's bar: the paper start.
    """
    compare = compare_line(recent)
    cost = run_cost_line(metrics, backtest_id)
    if cost:
        return f"{cost} {compare}." if compare else cost
    if compare:
        several = set_and_map_sentence(
            recent,
            strategy_id=strategy_id,
            sequence=sequence,
            settings=settings,
            templates_included=templates_included,
            varied=varied,
        )
        return f"{compare}. {several}" if several else compare
    total = (metrics or {}).get("total_return") if isinstance(metrics, dict) else None
    first = first_backtest_line(
        recent,
        tried=tried,
        strategy_id=strategy_id,
        sequence=sequence,
        window=window,
        total_return=total,
        floor=floor,
        varied=varied,
        commit_id=commit_id,
    )
    if first:
        return first
    if floor:
        return None
    return bar_met_paper_line(good_result, strategy_id, commit_id=commit_id, varied=varied)


#: The clock every plan runs on paper (``limit_copy.floor_notice``: "Paper on Free runs daily"): a summary carries no
#: submit, so no ``serving_floor``, and names the paper start only for a run on it.
PAPER_CLOCK_OF_EVERY_PLAN = "1d"


def summary_next(envelope: Any, *, varied: Any = None) -> str | None:
    """The ``next`` of a summary, level 1 on, from the answer's own keys: the dollar line when costs are larger than
    the price move; else, for a run that meets Keel's bar on the daily clock, the paper start. ``varied`` is the run
    row's variation, when the run is one (a study and a paper run name a saved version)."""
    if not isinstance(envelope, dict):
        return None
    varied = varied or envelope.get("variation")
    strategy_id, sequence = envelope.get("strategy_id"), envelope.get("sequence_number")
    cost = summary_cost_line(
        envelope.get("by_source"),
        metrics=envelope.get("summary_metrics"),
        activity=envelope.get("activity"),
        strategy_id=strategy_id,
        sequence=sequence,
        varied=varied,
    )
    if cost:
        return cost
    view = envelope.get("view") if isinstance(envelope.get("view"), dict) else {}
    config = view.get("config") if isinstance(view.get("config"), dict) else {}
    if config.get("clock") != PAPER_CLOCK_OF_EVERY_PLAN:
        return None
    return bar_met_paper_line(
        envelope.get("good_result"), strategy_id, commit_id=envelope.get("commit_id"), varied=varied
    )


def without_said(more: Any, said: str | None) -> Any:
    """``more`` without the entries whose call ``said`` (the answer's ``next``) already makes: a step is said once
    (QD-91: a restatement is removed, never moved). An entry is the same call when ``next`` names its tool with every
    one of its arguments' values."""
    if not isinstance(more, list) or not isinstance(said, str) or not said:
        return more
    kept = []
    for entry in more:
        tool = entry.get("tool") if isinstance(entry, dict) else None
        args = entry.get("args") if isinstance(entry, dict) else None
        if isinstance(tool, str) and isinstance(args, dict) and _call(tool, args) in said:
            continue
        kept.append(entry)
    return kept


def more_text(more: Any) -> str | None:
    """A backtest or compare answer's ``more`` as the text block says it: each optional read as its call and what it
    adds (``keel_backtest_positions(backtest_id="btr_…") adds positions and P&L by coin``), joined by semicolons.
    The entries rode the text as compact JSON, a fifth of a summary's text block; the call form is the one every
    ``next`` line uses. Entries that add the same thing (a compare's tried breakdown, one read a run, word for word)
    are said together, ``call, call and call each add …``, so the words are said once and every call is still
    there. None for a value that is not a list of entries, so the line falls back to the block as served."""
    if not isinstance(more, list) or not more:
        return None
    grouped: dict[str, list[str]] = {}
    for entry in more:
        tool = entry.get("tool") if isinstance(entry, dict) else None
        args = entry.get("args") if isinstance(entry, dict) else None
        adds = entry.get("adds") if isinstance(entry, dict) else None
        if not isinstance(tool, str) or not isinstance(args, dict) or not isinstance(adds, str):
            return None
        rendered = ", ".join(f"{k}={_quote(v)}" for k, v in args.items())
        grouped.setdefault(adds, []).append(f"{tool}({rendered})")
    said = []
    for adds, calls in grouped.items():
        if len(calls) == 1:
            said.append(f"{calls[0]} adds {adds}")
        else:
            said.append(f"{', '.join(calls[:-1])} and {calls[-1]} each add {adds}")
    return "; ".join(said)


def volatility_text(block: Any) -> str | None:
    """A summary's ``volatility`` block as the text block says it: the figure as served, its measure, the days it
    covers and how warm-up days were treated, then where trading starts and the carry basis when the block carries
    them (``0.4693 (volatility.research.daily, 192 days, warm-up days counted); carry basis curves``), the figure as
    served, never rounded. The block rode
    the text as compact JSON that repeated the window's days and the measure ids the ``measures`` line holds. None
    for a block without a served figure and measure, so the line falls back to the block as served."""
    figure = block.get("volatility") if isinstance(block, dict) else None
    if not isinstance(figure, dict):
        return None
    value, measure = figure.get("value"), figure.get("measure")
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not isinstance(measure, str)
    ):
        return None
    inside = [measure]
    days = figure.get("days")
    if isinstance(days, int) and not isinstance(days, bool):
        inside.append(f"{days} days")
    if isinstance(figure.get("warmup_days"), str) and figure["warmup_days"]:
        inside.append(f"warm-up days {figure['warmup_days']}")
    said = f"{value} ({', '.join(inside)})"
    warmup = block.get("warmup") if isinstance(block.get("warmup"), dict) else {}
    if isinstance(warmup.get("traded_from"), str) and warmup["traded_from"]:
        said += f"; trading from {warmup['traded_from']}"
    if isinstance(block.get("carry_basis"), str) and block["carry_basis"]:
        said += f"; carry basis {block['carry_basis']}"
    return said


def _quote(value: Any) -> str:
    import json

    return json.dumps(value, ensure_ascii=False)


def lead_with(extra: dict[str, Any], *keys: str) -> dict[str, Any]:
    """``extra`` with ``keys`` first, in that order, the rest as they were: the answer's JSON is read from the top
    (Claude Code, ChatGPT and the agent runs read the structured answer whole), and the next step sat at about
    character 9,300 of a 13,400-character summary. A key the answer does not carry is skipped; nothing is added or
    dropped."""
    lead = {key: extra[key] for key in keys if key in extra}
    if not lead:
        return extra
    return {**lead, **{k: v for k, v in extra.items() if k not in lead}}


# ── The wiring each tool calls ───────────────────────────────────────────────────────────────────────────────────


def read_recent_runs(client: Any, detail: Any, strategy_id: Any) -> RecentRuns | None:
    """:func:`recent_runs` for a finished run, from ONE listing read: ``GET /v1/backtests`` with a limit and no
    strategy filter, in place of the read by strategy the compare hint made (the same one request; the account's
    newest runs hold this strategy's and the others'). None when the run names no strategy or the read fails: a
    hint never fails a result, and a read that failed is not "no other run" (so no first-backtest line)."""
    from keel.errors import KeelError

    from ._pagination import extract_paginated

    detail = detail if isinstance(detail, dict) else {}
    if not strategy_id or not detail.get("id"):
        return None
    try:
        payload = client.get("/v1/backtests", limit=RECENT_RUNS_LIMIT)
    except KeelError:
        return None
    except Exception:  # noqa: BLE001 - a hint never fails the result
        return None
    rows, _ = extract_paginated(payload)
    return recent_runs(
        rows,
        backtest_id=detail.get("id"),
        strategy_id=strategy_id,
        start_date=detail.get("start_date"),
        end_date=detail.get("end_date"),
    )


def run_listing_read(
    client: Any, detail: Any, strategy_id: Any
) -> tuple[str | None, RecentRuns | None]:
    """The finished run's listing read as ``(line, recent)``: with level 1 off, today's compare line and nothing
    else (``_backtest_view.backtest_next``, the same request and words); on, the account's newest runs, from which
    :func:`run_next` words the line."""
    from ._backtest_view import backtest_next, is_success
    from ._toolsets import level1_on

    if not level1_on():
        return backtest_next(client, detail, None, strategy_id=strategy_id), None
    if not is_success(detail):
        return None, None
    return None, read_recent_runs(client, detail, strategy_id)


class PlanTap:
    """A client that passes every call through and keeps one fact of one answer: the study types the account's plan
    includes, from the address read a finished run already makes for its ``settings`` block
    (``_settings_view.settings_block``; the page's ``scope.study_types.included``, what ``research_get.maps_lead``
    reads). No request is added or changed: the run learns whether the plan has settings maps from an answer it was
    already given. ``included`` stays None when that read was not made, failed, or served no scope."""

    def __init__(self, client: Any) -> None:
        self._client = client
        self.included: list[str] | None = None

    def get(self, path: str, *args: Any, **params: Any) -> Any:
        from ._settings_view import ADDRESSES_PATH

        answer = self._client.get(path, *args, **params)
        if path == ADDRESSES_PATH and isinstance(answer, dict):
            scope = answer.get("scope")
            types = scope.get("study_types") if isinstance(scope, dict) else None
            included = types.get("included") if isinstance(types, dict) else None
            if isinstance(included, list):
                self.included = [t for t in included if isinstance(t, str)]
        return answer

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)


def finished_run_next(
    extra: dict[str, Any],
    *,
    recent: RecentRuns | None,
    metrics: Any,
    backtest_id: Any,
    strategy_id: Any,
    sequence: Any,
    floor: Any = None,
    templates_included: Any = None,
    varied: Any = False,
    commit_id: Any = None,
) -> str | None:
    """:func:`run_next` for a finished run's answer in progress (the run tool, and a watch that finds the run
    finished), from the keys the answer already holds: ``tried``, ``window``, ``good_result`` and ``settings``.
    ``commit_id`` is the run's version id (the run detail's), else the answer's own ``commit_id``. None with level
    1 off."""
    from ._toolsets import level1_on

    if not level1_on():
        return None
    return run_next(
        recent=recent,
        metrics=metrics,
        tried=extra.get("tried"),
        window=extra.get("window"),
        backtest_id=backtest_id,
        strategy_id=strategy_id,
        sequence=sequence,
        good_result=extra.get("good_result"),
        floor=floor,
        settings=extra.get("settings"),
        templates_included=templates_included,
        varied=varied,
        commit_id=commit_id or extra.get("commit_id"),
    )


def answered(extra: dict[str, Any]) -> dict[str, Any]:
    """A backtest answer as served, level 1 on: a step its ``next`` already makes leaves ``more`` (said once), and
    ``next`` leads the answer's own keys. Off, ``extra`` itself, so the answer is today's bytes."""
    from ._toolsets import level1_on

    if not level1_on() or not isinstance(extra, dict):
        return extra
    said = extra.get("next")
    more = extra.get("more")
    if isinstance(said, str) and isinstance(more, list):
        kept = without_said(more, said)
        if len(kept) != len(more):
            extra = {k: v for k, v in extra.items() if k != "more"} | (
                {"more": kept} if kept else {}
            )
    return lead_with(extra, "next", "decision_home")


def summary_answered(
    extra: dict[str, Any], *, summary_metrics: Any, completed: bool, varied: Any = None
) -> dict[str, Any]:
    """A summary's answer as served: with level 1 on and the run completed, its ``next`` (:func:`summary_next`) when
    one applies, then :func:`answered`. Off, or for a run that has not completed, ``extra`` as it came."""
    from ._toolsets import level1_on

    if not level1_on() or not completed or not isinstance(extra, dict):
        return extra
    if "next" not in extra:
        said = summary_next({**extra, "summary_metrics": summary_metrics}, varied=varied)
        if said:
            extra = {**extra, "next": said}
    return answered(extra)


# ── A compare's conclusion ───────────────────────────────────────────────────────────────────────────────────────

#: The opening earlier rounds proved (Q-9758, ``backtest_compare.DECISION_HOME``), kept word for word.
DECISION_OPENING = (
    "A decision about {strategy} (keep, change, set aside, retire) is kept in Keel as a record: "
)
FINDING_OPENING = "What this comparison showed is kept in Keel as a record: "
RECORD_FOUND = " {find} returns it in a later session."
#: ``keel_record``'s ``rests_on`` takes up to five references (``record.RESTS_ON_MAX``).
RESTS_ON_MAX = 5


def record_line(strategy_id: Any, run_ids: Any) -> str | None:
    """Where a compare's conclusion is kept, with the call that keeps it (report I §2.3: the record was named in 20
    of 47 compares, only for runs of one strategy, as the answer's last line; no record exists in prod).

    Runs of ONE strategy: a decision about it, its choice left to the caller. Runs of SEVERAL: a finding about the
    baseline run, its one-sentence fact left to the caller. Both rest on the compared runs. None where this surface
    lists no ``keel_record``. A fact about where a conclusion is kept, never a request to write one (ASQ-15)."""
    if not _listed("keel_record"):
        return None
    ids = [str(r) for r in run_ids or [] if r][:RESTS_ON_MAX]
    if not ids:
        return None
    rests = ", ".join(_quote(r) for r in ids)
    if strategy_id:
        line = DECISION_OPENING.format(strategy=strategy_id) + (
            f'keel_record(kind="decision", about={_quote(str(strategy_id))}, '
            f"choice=<keep, change, set_aside or retire>, rests_on=[{rests}])."
        )
    else:
        line = FINDING_OPENING + (
            f'keel_record(kind="finding", about={_quote(ids[0])}, fact=<what it showed, one sentence>, '
            f"rests_on=[{rests}])."
        )
    if _listed("keel_find"):
        from ._surface_hints import tool_ref

        line += RECORD_FOUND.format(find=tool_ref("keel_find"))
    return line
