---
name: keel-component-discovery
description: "Use when the user asks Keel which of its components implements a trading concept (\"does Keel have a funding-rate filter\", \"find the Keel component for X\"). Searches Keel's components by concept, compares the candidates' inputs and outputs, and shows what fits before and after the best one. Not for building a whole strategy (keel-strategy-creation)."
license: "MIT"
compatibility: "Needs Keel's MCP server (https://mcp.usekeel.io/mcp; sign in once with hermes mcp login keel) or the keel-trade CLI (pipx install keel-trade==0.13.1). Hermes does not ask before calls made through the CLI; use the MCP server to keep Hermes's approvals."
metadata:
  author: "Keel"
  homepage: "https://usekeel.io"
  repository: "https://github.com/keel-trade/keel-trade"
---

# Method

## Gotchas

- **Search the concept, not only a name.** `keel_components_search(query=...)`
  for each concept in the person's words ("coins as they stood back then", "a
  trailing stop", "one scale"), and a near word when the first misses. A name
  finds that indicator; the concept also finds the adapter or the selector
  beside it.
- **Read the candidates in one batch.** `keel_components_get_many(names=[...])`
  gives each contract: the input and output types, the required settings and
  the slots it reads. Say what comes before and after the pick (a raw indicator
  value takes `ThresholdCross` before an entry slot).
- **Patterns hold the rules no single part does.** The `composition_patterns`,
  `rank_select_patterns` and `entry_exit_patterns` topics have worked
  compositions: a running low, a regime gating a ranked book, hold until out of
  the top N.
- **Which coins is a declaration, not a component.** The coins named or the
  top N by volume: `Universe(...)` (the `universe_selection` topic). A saved
  strategy on its coins as they stood on a past day is a run, not a part:
  `keel_backtest_run` with `pick_day`, beside the original run (a named list
  is first `set` to a top-N rule).
- **An empty search is a finding.** When nothing takes the shape asked for, say
  so, with the nearest part that does and what it changes.

## Output

The component, its contract in one line (what it takes and gives, its
settings), where it sits in a pipeline, and the nearest alternative. A question
about a strategy's own result is answered by the run that measures it.

# References

Reference topics this workflow cites (keel_help topics):

- Any step — `composition_patterns` — worked compositions for rules no single component does
- Any step — `rank_select_patterns` — rank-and-select with its hold
- Any step — `entry_exit_patterns` — entries, exits, stops, targets and gates
- Any step — `universe_selection` — Universe modes: named coins, top N by volume, a past day's pick (pick_day)
- Any step — `types` — the type each component takes and gives
