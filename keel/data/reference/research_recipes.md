# Research recipes: which study answers which question

What a person asks, and the study or read that answers it. Each call below plans as written on Keel's library; the
person's own strategy or signal goes in the same place, by its id. The signal inside one of the person's strategies is
studied as a signal file of its own (a strategy declares no outputs): the strategy's steps up to `Store("<slot>")`,
with `Outputs(slots=["<slot>"], roles={"<slot>": "signal"})` in place of `Execution(...)`, saved; its subject is then
`Output("<its id>@1", output="<slot>")`. The person's own signals, saved as signal files, go in the same subjects
list, so a Compare of them measures what each adds after the others and `SignalMix` mixes them. Planning spends
nothing. The forms are in `keel_help(topic="research")`; every step in `keel_help(topic="research_steps")`.

## Is it real, or luck

The Check, on one strategy version. `DeflatedSharpe` lowers the Sharpe for the versions tried, and the plan states
that count. `ResampledPaths` builds many years ahead from stretches of the strategy's own daily returns.
`WithoutBestCoins` and `TopCoins` show how much of the result rests on a few coins.

`keel_research_plan(template="check", subjects=["keel/momentum_hyperliquid"])`

## Are costs eating it

The Check's `CostStress` runs the strategy at 0, 1, 2, 3, 4 and 6 times its fees and slippage, funding unchanged,
and names the multiple at which its return is gone. `DelayStress` fills its orders 1, 2 and 3 days late. A stored
run's fees paid, their share of its profit and its funding are read with `keel_backtest_summarize`, at no cost.

`keel_research_plan(template="check", subjects=["keel/rsi_crypto"], costs={"fee": 0.0005, "slippage": 0.0005})`

## Does my signal rank or predict

The signal study, on one signal. `RankIC` measures how well its ranking of the coins matched their returns 1 to 30
days ahead, `Fifths` shows each fifth's return, `DateShuffle` compares the skill with the same returns shifted in
time, and `WhatsLeft` measures what is left after Keel's signals. A signal is named with its output;
`keel_research_get(library="mine")` lists the person's own, each with the call that names it. An output whose role is
`event` is measured by the returns after each event against random dates.

`keel_research_plan(template="signal", subjects=['Output("keel/carry_7d@1", output="carry_7d")'])`

## Does it add to mine, or what is left after mine

A Compare of two or more signals. `WhatsLeft` measures each signal's skill alone and after the others,
`Correlations` how alike they are, and `SignalMix` an equal and a skill-weighted mix of up to three of them.
The make-signal call, where it is served, saves a mix as a new signal. On a saved signal study,
`keel_research_plan(study_id=…, add=[…], to="left")` adds a signal to the study's `left` step, so the first signal's
skill is also measured after that one.

`keel_research_plan(template="compare", subjects=['Output("keel/carry_7d@1", output="carry_7d")', 'Output("keel/momentum_28d@1", output="momentum_28d")'])`

## What happens after my entries, or after an event

The entries study, on one strategy. `EventReturns` shows the return around each entry against the same coins on
random dates, `ExitsByReason` each exit's result and what followed it, `StopTargetMap` other stops and targets on the
same entries, `TradeStats` the trade count, hold times and win rate, and `TradeShuffle` the real drawdown against
shuffled trade orders. What follows an event X is the entries study of a strategy that enters on X and holds one day:
that is how a plan without the signal study measures an event.

`keel_research_plan(template="entries", subjects=["keel/macd_crossover_crypto"])`

## How the settings behave

The map, of one strategy's settings over one to three `SettingAxis` calls, each address copied as written from
`keel_research_get(subject="keel/<name>@1")`. `Neighbours` compares the strategy's own setting with the ones a step
away, and `SplitCompare` each setting before and after the split. Only a cell of the map can be kept from it:
`settings_from="stu_…@1/out:map/cell:{period=14}"` on `keel_strategy_compose`, where that input is served, saves
that cell's settings as a version, so the values on the grid decide what can be kept; any other value is a
`settings` save. `cell=` plans one cell's full report.

`keel_research_plan(template="map", subjects=["keel/supertrend_crypto"], axes=['SettingAxis("step[5].period", [10, 14, 20, 30], name="period")'])`

## Split it by X

For a signal, `RankIC` splits its skill by market state (`regime=`, a regime output such as Keel's BTC trend), by
the most traded coins first (`tiers=`, on coins picked by volume) and by coin (`by_coin=True`); `SplitCompare`
compares the skill before and after the study's split day, and `ICOverTime` reads it each month. The splits are steps
added to Keel's document for the study (`show_source=true`, then the whole document back as `source`):

`keel_research_plan(template="signal", subjects=['Output("keel/carry_7d@1", output="carry_7d")'], show_source=true)`

```study-edit
# Split by market state, by the top ten coins and the rest, and by coin.
Steps(…, by_state=RankIC(horizons=[1, 7], regime=Output("keel/btc_trend@1", output="trend", role="regime")), by_tier=RankIC(horizons=[1, 7], tiers=[10]), by_coin=RankIC(horizons=[7], by_coin=True))
```

For a strategy, the Check splits its return by market state (`MarketStates`), by coin (`ReturnByCoin`) and before
and after its split day.

`keel_research_plan(template="check", subjects=["keel/funding_carry"])`

## Is it getting weaker

A stored run splits by stretch and by coin at no cost: `keel_backtest_summarize` with `periods="monthly"` or
`"quarterly"`, and `keel_backtest_positions` (P&L by asset). A study adds an interval: the Check compares the
strategy before and after its split day (two thirds of the way through the days unless `split` is given), and a
signal study's `SplitCompare` and `ICOverTime` do the same for its skill. Where the markets read is served, each coin's
`listed_since` groups the coins by age.

`keel_research_plan(template="check", subjects=["keel/momentum_hyperliquid"], days={"start": "2025-06-01", "end": "2026-06-01"}, split="2026-01-01")`

`keel_research_plan(template="signal", subjects=['Output("keel/momentum_28d@1", output="momentum_28d")'], days={"start": "2025-06-01", "end": "2026-06-01"}, split="2026-01-01")`

## A grid of runs

A grid such as four signals, three lookbacks and two clocks is one run a cell: N cells are N backtests, or one map
of a strategy's settings (one to three settings) where the plan includes the map. `keel_backtest_compare` reads up to
8 runs at once. Where `set` is served, `keel_backtest_run` with `set` runs one cell as a variation of a saved version,
with no new version; each variation run counts as a version tried.

`keel_research_plan(template="map", subjects=["keel/supertrend_crypto"], axes=['SettingAxis("step[5].period", [10, 14, 20], name="period")', 'SettingAxis("step[5].multiplier", [2.0, 3.0], name="multiplier")'])`

## A signal question on Free

Free includes the Check only. A signal is measured there as a strategy: save a strategy that trades the signal, run
it with `keel_backtest_run` beside a benchmark on the same coins and days, and read the two with
`keel_backtest_compare`. The Check then runs on that strategy.

`keel_research_plan(template="check", subjects=["keel/funding_carry"])`

## Which plans include which study

On the plans sold today:

| Study   | Plans                    |
| ------- | ------------------------ |
| check   | Free, Trader, Quant, Pro |
| entries | Trader, Quant, Pro       |
| map     | Trader, Quant, Pro       |
| signal  | Quant, Pro               |
| compare | Quant, Pro               |

A plan's answer says what the account's own plan includes; `keel_plan_usage` reports the plan.
