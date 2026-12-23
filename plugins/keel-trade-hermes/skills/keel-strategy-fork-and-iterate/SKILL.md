---
name: keel-strategy-fork-and-iterate
description: "Use when the user asks Keel to change one of their Keel strategies, or to start from a Keel share link or Library strategy (\"tighten the stop on my Keel strategy\", \"fork this Keel share link\"). Makes one focused edit as the strategy's next version (earlier versions and backtests stay in its history), forking shared or Library strategies first, dry-runs, saves, and explains the change. Not for writing a strategy from scratch (keel-strategy-creation)."
license: "MIT"
compatibility: "Needs Keel's MCP server (https://mcp.usekeel.io/mcp; sign in once with hermes mcp login keel) or the keel-trade CLI (pipx install keel-trade==0.13.1). Hermes does not ask before calls made through the CLI; use the MCP server to keep Hermes's approvals."
metadata:
  author: "Keel"
  homepage: "https://usekeel.io"
  repository: "https://github.com/keel-trade/keel-trade"
---

# Method

## Gotchas

- **The person's own strategy changes in place.**
  `keel_strategy_compose(strategy_id=..., source=...)` saves the change as its
  next version; earlier versions and their backtests stay in its history
  (`keel_strategy_history`, `keel_strategy_diff`). A Keel Library entry
  (`keel_library_list`, `keel_library_get`) is copied with `keel_library_fork`,
  a share with `keel_strategy_fork`, before it changes.
- **The smallest edit that does what was asked.** Only what the request names
  changes; the clock, the coins and the Execution stay. A request can assume a
  part that is or is not there ("give it a no-trade band" on a strategy that
  already orders only when its picks change): `keel_strategy_get` shows the
  source, and the answer says what is there before adding to it.
- **Trading less.** Continuous weights trade less with
  `Execution(rebalance="buffered", buffer_threshold=...)`. Rank-and-select and
  entries and exits already order only when the picks change (`on_change`);
  they trade less with a longer `WeightCadence(duration=...)` or a wider
  selection.
- **Values tried without a new version.** `keel_backtest_run` with `set` runs
  one value as a variation of the saved version, where `set` is served. Many
  values are the map (`keel_research_plan(template="map", ...)`), with
  `Neighbours` beside the chosen value; a map cell becomes a version through
  `settings_from` on `keel_strategy_compose`. The version message names where
  the value came from ("lookback 28 from the map, Sharpe 1.4 against 1.2 at
  20").
- **Sizing from evidence.** "Size it properly" is sized from the strategy's own
  numbers (`VolTargetWeightConverter` with its target, a `LeverageCap` at the
  cap they name), each number said with where it came from.
- **Dry run, then save** once per change the person asked for:
  `keel_strategy_compose(dry_run=True, ...)` until no error remains.
- **"Run it"** is a backtest of the saved version; versions are read side by
  side with one `keel_backtest_compare`.

## Output

What changed in one sentence, the version it saved, what stayed, and the
numbers beside the last version's when a backtest ran.

# References

Reference topics this workflow cites (keel_help topics):

- Any step — `dsl_syntax` — which declarations stay unless asked; scope-to-request examples
- Any step — `composition_mechanics` — adding a branch: branch isolation, the two mask systems
- Any step — `rank_select_patterns` — the hold and the selection that set how often rank-and-select trades
- Any step — `research_recipes` — the map of a setting, Neighbours, and keeping a cell as a version
- Step 5 — `rule:<CODE>` — the lesson behind a validation issue code the dry run returns
