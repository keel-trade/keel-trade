# Research

<!-- topic: research -->

Research measures a strategy or signal the user already has: how it holds against costs, delay and chance, how a
signal ranks coins, how two things compare, what a map of its settings looks like, and what happens around its
entries and exits. A study names its subjects, the days and coins, the steps to run, the user's bars and the charts.
Keel plans it, says what it would run and spend, and runs only what is new.

Not for building or editing a strategy (`keel_strategy_compose`), and not for one backtest (`keel_backtest_run`).
Which study answers which question, in a person's words: `keel_help(topic="research_recipes")`.

## The flow

1. `keel_research_plan` checks a study and states the work: what would run, what is reused, the research time it
   spends and the versions tried. Planning spends nothing and runs nothing: it is how a study is checked before it
   runs. The answer says `ready`; when it is not, it lists everything to fix, with the corrected call when Keel has it.
2. `keel_research_run(plan_id=…)` saves the study and runs what is new. It waits briefly, then returns the study
   or its progress.
3. `keel_research_get(study_id=…)` reads every measurement with its sample and interval, the user's bars, and the
   progress while it runs. With `view` (an index or a chart's title) it reads that chart's rows, 25 at a time, by
   cursor. With no id it lists the user's studies.

A plan lasts 24 hours. A second run of one plan returns the run it already made. Planning, reading and saving do not
count against the account; a run that reuses everything, or runs nothing, does not either.

## Study types

`keel_research_plan(template=…, subjects=[…])` plans one of five studies, and Keel writes the document. Each call
below plans as written, on Keel's library; the user's own strategy goes in the same place, by its id.

- `check` a strategy: costs, delay, fewer coins, without its best coins, re-picking the settings, nearby settings
  and the Sharpe discounted for the versions tried.
  `keel_research_plan(template="check", subjects=["keel/supertrend_crypto"])`
- `signal`: how a signal ranks the coins 1 to 30 days ahead, by fifths, against chance and after Keel's signals.
  `keel_research_plan(template="signal", subjects=['Output("keel/momentum_7d@1", output="momentum_7d")'])`
- `compare`: two to eight strategies or signals side by side on one footing.
  `keel_research_plan(template="compare", subjects=["keel/supertrend_crypto", "keel/btc_hold"])`
- `map` a strategy's settings over `axes`, 1 to 3 `SettingAxis(address, [values], name=…)` calls, each address
  copied as written from `keel_research_get(subject="keel/supertrend_crypto@1")`.
  `keel_research_plan(template="map", subjects=["keel/supertrend_crypto"], axes=['SettingAxis("step[5].period", [10, 14, 20, 30], name="period")'])`
- `entries`: what happens to returns around a strategy's entries and exits.
  `keel_research_plan(template="entries", subjects=["keel/supertrend_crypto"])`

What a call can send plainly (Keel writes it in full and notes it), and what Keel fills in for a field left out:

- A strategy by its id, `str_…` (its current version) or `str_…@3`, or by a library name such as `keel/btc_hold`.
  A signal is named with its output: `Output("str_…@1", output="…")`.
- `coins` as a list, `["BTC", "ETH"]`, as plain names, `"BTC, ETH"`, or as one whole `Coins(...)` call:
  `Coins(["BTC", "ETH"], chosen=ByHand())` names them, and `Coins(chosen=TopByVolume(30, days=30, on="2025-05-01"))`
  takes the top 30 by 30-day volume, picked on that day. Left out: a strategy's own coins, a signal's top 100.
- `days={"start": "2025-03-23", "end": "2026-10-29"}`. Days that start before Keel's data or end after it are moved
  to the data's first and last day. Left out: the 365 days up to the last day of data.
- `split`, a date that divides the days into before and after. Left out: two thirds of the way through the days
  for a check, a signal study and a map.
- `costs={"fee": 0.00045, "slippage": 0.00045}`, fractions a fill, or `"none"`. Left out: 4.5 bp each; a signal, none.

Leave `days`, `coins`, `split` and a template's grid out unless the person named them: the defaults above are
what a study is sized for, and the plan states them. One ask is one study; a wider window, more coins or a further
study is offered in one line, not planned or run unasked.

The answer says what the account's plan includes and what it runs a study without; `keel_plan_usage` reports the plan.

## Changing what a study measures: start from Keel's document

A study is a `study/1` document of six sections, in this order: `Study`, `Subjects`, `Run`, `Steps`, `Bars`, `Views`.
`keel_research_plan(template="check", subjects=["keel/supertrend_crypto"], show_source=true)` returns the document
Keel built, in its text. Edit that and send the whole document back as `source`. It reads like this one; Keel's has
more steps, bars and charts, writes the coins out and adds a data stamp and seeds, and those lines stay as they are.

```study
Study(title="Supertrend, costs and delay")
Subjects(s1=Strategy("keel/supertrend_crypto@1"))
Run(days=Days("2025-03-23", "2026-10-29"), split=Split("2026-04-17"),
    coins=Coins(chosen=SubjectUniverse("s1")), costs=Costs(fee=0.00045, slippage=0.00045))
Steps(base=Backtest(), costs=CostStress(multiples=[0, 1, 2, 4]), late=DelayStress(days=[1, 2, 3]))
Bars(Bar("costs", "sharpe", ">=", 0.3, at={"cost_multiple": 2}))
Views(
    Lines("Growth of 1", of="base", plot=Raw("growth")),
    Curve("Sharpe as costs rise", of="costs", x=Axis("cost_multiple"), y=Raw("sharpe"), marks=[HLine(0)]),
)
```

Four edits, each as the lines that change (`…` is what the section already holds); each plans on both documents.

```study-edit
# Add a step. keel_help(topic="research_steps") lists every step; topic="step:RandomBooks" serves one in full.
Steps(…, books=RandomBooks(books=200))
# Add a bar: the step it reads, the measure, the comparison and the level.
Bars(…, Bar("late", "sharpe", ">=", 0.2, at={"days_late": 2}))
# Change the costs: fractions a fill, so 0.001 is 10 bp.
Run(…, costs=Costs(fee=0.001, slippage=0.001))
# Map two settings: a step with one SettingAxis a setting, and a chart of it.
Steps(…, map=SettingsGrid(axes=[
    SettingAxis("step[5].period", [10, 14, 20, 30], name="period"),
    SettingAxis("step[5].multiplier", [2.0, 3.0, 4.0], name="multiplier"),
]))
Views(…, Heatmap("Period × multiplier", of="map", x=Axis("period"), y=Axis("multiplier"), colour=Raw("sharpe")))
```

A document that parses comes back with every issue at its place (`/steps/map/axes/0`), each with its fix and the
valid values Keel knows. `keel_help(topic="rule:STUDY_ADDRESS_NOT_FOUND")` explains one code.

## The other plan forms

- `source` alone: a new study from a whole document (131,072 bytes or fewer).
- `study_id` with `source`: an edit of a saved study, the whole document and not a diff. Send `base` too, the read
  the source came from: `keel_research_get(study_id=…, include="source")` serves both. When the study's Draft holds
  changes that read does not, the edit is refused with the Draft named: read the Draft (`version` = its number) and
  edit that. A change to the title, bars or views alone reruns nothing: it is made in the app (`keel_app_link`).
- `study_id` with `add`: a subject or a reference to add, e.g. `add=['Output("str_…@1", output="…")']`; `to` names
  a step for an inline `against=` list.
- `share_id` (with your own `subjects`): run a shared study on yours.
- `study_id` with `cell={"grid": "map", "at": {"period": 14, "multiplier": 3.0}}`: one map cell's full report, as
  the next version (`grid` the map's step id, `at` the cell's settings by name, `subject` when it has several).
- `from_plan`: plan again from an expired or stale plan. When Keel refreshed its market data since a Draft was saved
  or a version ran, the refusal's `stale` fact (kind `newer_data`) carries `offer.plan`: planning that (`study_id`
  with its `source`) plans the study again on today's data, as a linked study.
- `study_id` with `resume: true` or `retry: true`: run what was stopped, or what could not run on Keel's side.
- `study_id` with `version` alone: plan that study's Draft, one that has not run, as it is saved.

## References

- Strategies: `Strategy("str_…@n")`, pinned in a document. `keel_strategy_search` finds the user's and
  `keel_research_get(library="strategies")` lists Keel's.
- Signals, other pipeline outputs and a screen's column: `Output("str_…@n", output="name")`.
  `keel_research_get(library="signals")` lists Keel's, each with the call a study names it by; `library="mine"` the
  user's own; `library="benchmarks"` and `library="market_states"` what `add=[…]` adds to a study.
- A paper run, a stored backtest, another study's output: `Paper("dep_…")`, `Stored("btr_…")`,
  `StudyOut("stu_…", version=n, output="…")`.

## Reading the answer

Every number is Keel's. Each measurement names its unit, its sample (days, coins, books) and its interval, or why
the interval is withheld. What was not measured is said. A run that could not finish on Keel's side is said plainly
and costs nothing. Keel does not grade a result: each of the user's bars is reported as met or not met.

## Where each verb lives

- plan, run, get: the listed connector, the full profile (`keel mcp serve`), the CLI (`keel research <verb>`), the app.
- view_set, brief, note, cancel, make_signal: the full profile, the CLI and the app; on the listed connector,
  `keel_app_link`.
- add, save, run-draft, watch, data, list, resume, retry, steps: the CLI and the app; on either connector, through
  plan, run and get.
- copy, projects, set aside, restore, archive, delete, shares: the CLI and the app; `keel_app_link` on either connector.
