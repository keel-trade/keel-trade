# Keel: Hyperliquid backtesting

Backtesting and paper trading for the strategy you describe. Market screener, research, indicators and signals for quant and algo strategies on Hyperliquid perps: crypto, stocks, forex, gold and oil.

Keel turns a trading idea into a systematic strategy you can backtest and paper trade. Describe a strategy in your own words and Hermes builds it from Keel's indicators and signals, backtests it on real Hyperliquid perpetual futures (perps) history with fees, slippage and funding rates, and explains the results.

With Keel in Hermes you can:

- Build and edit quant and algo trading strategies by describing them, and keep every version
- Backtesting on real market history: run a backtest and compare runs side by side
- Test momentum, trend, mean reversion and funding rate ideas on one market or a whole portfolio
- Markets: Bitcoin, Ethereum, Solana and the rest of Hyperliquid's crypto perps, plus its perps on stocks, indices, forex (FX) and commodities such as gold and oil
- Paper trading: a simulated run at live prices that you can pause, update or stop
- Market screener: rank perps by momentum, volume, funding rates or your own signal
- Quant research: check a strategy with a study of how it holds up against costs, delay and chance
- Start from a verified strategy in the Keel library
- Keep notes and records of what you tested and decided, and share a result by link
- See how the strategies you run in Keel are doing

All you need is a Keel account: no exchange account or API key. Everything you create stays in your Keel workspace, and nothing is public unless you share it.

Hermes can't move money, place real orders, or run a strategy with real capital. Paper trading is simulated. Strategies that use real capital are started and stopped in the Keel web app.

Keel measures the strategies you design. It does not give investment advice or recommendations, and backtest results do not predict future returns.

## Use it

Install it with `hermes plugins install keel-trade`, then sign in once with `hermes mcp add keel --url https://mcp.usekeel.io/mcp --auth oauth` and your Keel account on the page that opens. Hermes asks before every call that writes to your Keel workspace. Then ask Hermes, for example:

- Build a momentum strategy across the top 20 Hyperliquid perps and backtest it
- Check whether my strategy holds up against costs, delay and chance
- Which Hyperliquid perps moved the most this week? Run a screen
- Paper trade the strategy you just built

## What you need

A Keel account. People without one create it on the sign-in page that opens when they connect. No exchange account is needed.

## What is in the plugin

Eight skills that teach Hermes how to work with Keel. They are instructions only:

- `keel-backtest-and-analyze`: Run a backtest on an existing strategy and read it: confirm the strategy, run on the strategy's default window unless the user named one, watch to terminal, present the run's view, and interpret the mechanism behind the result.
- `keel-component-discovery`: Find the Keel component(s) that implement a concept the user names: search by concept, batch the candidates' schemas, show what precedes and follows the best one.
- `keel-overfit-check`: Probe whether a backtest result holds outside the window it was fitted on: re-run the strategy on disjoint windows and regimes, optionally perturb the sensitive parameters, compare the runs once, and report what held and what moved against the person's own bar, with no grade.
- `keel-portfolio-review`: Summarise the strategies running on the user's account, read-only: positions, recent fills, drawdown against backtest expectations, and anything errored or stale. It changes nothing; starting or stopping a strategy happens in the Keel web app.
- `keel-recover-from-error`: Triage repeated keel\_\* tool failures: capture the errors, read keel_account_status and keel_connection_check, classify by the error's code (auth, scope, quota, sync, validation rule, handoff), and propose one specific next step.
- `keel-screen-creation`: Build a Keel screen from a plain request: split it into the outputs to compute and the view that shows them, pick a recipe or search components, write the declarations and one Pipeline ending in Store outputs, dry-run, run it, and set the view's title, labels and filter.
- `keel-strategy-creation`: Author a new Keel strategy from a natural-language thesis: fix path, universe and polarity; search every concept; batch-verify component types; draft the declarations and one Pipeline; dry-run until clean; save; backtest and read the result.
- `keel-strategy-fork-and-iterate`: Change an existing strategy with one focused edit: the user's own strategy takes the change as its next version (earlier versions and their backtests stay in its history); a shared link or a Keel Library entry is forked first. Read the whole source, choose the smallest edit that meets the intent, dry-run, save once per user-visible step, explain the change view.

And the address of Keel's hosted connector, https://mcp.usekeel.io/mcp. You sign in to it with your Keel account. The plugin holds no key. It has no hooks, agents or scripts and runs nothing on your computer.

## Data

The plugin sends what you ask Hermes to do in Keel to your Keel account through mcp.usekeel.io. It stores nothing itself.

It reads and writes your own Keel workspace: strategies, backtests, screens, studies, notes, records and simulated paper runs. It makes a public share link only when you ask for one. Backtests and studies use your plan's allowance. It can read how the strategies you run in Keel are doing, including positions on a Hyperliquid account you linked in Keel. It cannot place real orders or move money.

## Links

- Documentation: https://usekeel.io/docs/agents/setup
- Privacy policy: https://usekeel.io/privacy
- Terms of service: https://usekeel.io/terms
- Support: https://usekeel.io/contact
- Source: https://github.com/keel-trade/keel-trade
