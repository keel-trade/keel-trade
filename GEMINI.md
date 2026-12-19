# Keel

Keel's MCP server, `keel`, lets you research, backtest and paper-trade strategies on Hyperliquid perps (crypto, plus stock, index, commodity and FX perps): build a strategy from Keel's typed components, backtest it on real Hyperliquid history with fees, funding and slippage, check whether it holds up, screen markets, and follow a simulated paper run at live prices.

- The server runs on this machine (`keel mcp serve`, installed with `pipx install keel-trade`) and signs in with the Keel API key this extension asked for. If a tool says the key is missing or refused, ask the person to create one at https://app.usekeel.io/settings?tab=api-keys and set it in the extension's settings.
- Keel researches and simulates. It places no real orders and moves no money; a strategy that uses real capital is started by the person in the Keel web app (https://app.usekeel.io).
- Keel measures the strategies the person designs. It gives no investment advice, and a backtest does not predict future returns.

Load the skill that matches the ask before calling the tools:

- `keel-backtest-and-analyze`: Run a backtest on an existing strategy and read it: confirm the strategy, run on the strategy's default window unless the user named one, watch to terminal, present the run's view, and interpret the mechanism behind the result.
- `keel-component-discovery`: Find the Keel component(s) that implement a concept the user names: search by concept, batch the candidates' schemas, show what precedes and follows the best one.
- `keel-overfit-check`: Probe whether a backtest result holds outside the window it was fitted on: re-run the strategy on disjoint windows and regimes, optionally perturb the sensitive parameters, compare the runs once, and report what held and what moved against the person's own bar, with no grade.
- `keel-portfolio-review`: Summarise the strategies running on the user's account, read-only: positions, recent fills, drawdown against backtest expectations, and anything errored or stale. It changes nothing; starting or stopping a strategy happens in the Keel web app.
- `keel-recover-from-error`: Triage repeated keel\_\* tool failures: capture the errors, read keel_account_status and keel_connection_check, classify by the error's code (auth, scope, quota, sync, validation rule, handoff), and propose one specific next step.
- `keel-screen-creation`: Build a Keel screen from a plain request: split it into the outputs to compute and the view that shows them, pick a recipe or search components, write the declarations and one Pipeline ending in Store outputs, dry-run, run it, and set the view's title, labels and filter.
- `keel-strategy-creation`: Author a new Keel strategy from a natural-language thesis: fix path, universe and polarity; search every concept; batch-verify component types; draft the declarations and one Pipeline; dry-run until clean; save; backtest and read the result.
- `keel-strategy-fork-and-iterate`: Change an existing strategy with one focused edit: the user's own strategy takes the change as its next version (earlier versions and their backtests stay in its history); a shared link or a Keel Library entry is forked first. Read the whole source, choose the smallest edit that meets the intent, dry-run, save once per user-visible step, explain the change view.
