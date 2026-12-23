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

Install it with `hermes plugins install keel-trade`, then sign in once with `hermes mcp login keel` and your Keel account on the page that opens. The plugin marks Keel's server untrusted, so Hermes asks before each call to it (answer Always for a tool to stop the prompts). For an unattended research loop you can trust it yourself: set `trust: full` for `keel` in your config.yaml. Keel can't place trades or move funds: every write stays in your own Keel workspace and uses your plan. Then ask Hermes, for example:

- Build a momentum strategy across the top 20 Hyperliquid perps and backtest it
- Check whether my strategy holds up against costs, delay and chance
- Which Hyperliquid perps moved the most this week? Run a screen
- Paper trade the strategy you just built

## What you need

A Keel account. People without one create it on the sign-in page that opens when they connect. No exchange account is needed.

## What is in the plugin

Nine skills that teach Hermes how to work with Keel. They are instructions only:

- `keel-backtest-and-analyze`: Use when the person asks how a strategy performs or what it would have done: "how does it perform?", "what's the Sharpe or drawdown?", "what do you get?", "my own backtest says it does very well, what do you get?", "with and without", "against just holding BTC", or to run or test it on a period or coins it has not seen. Covers running a Keel backtest and reading it: the window, return, drawdown and costs, the result by coin and month by month, funding apart from price, and the mechanism behind it. Not for writing or changing the strategy (strategy-creation) or for whether the result is real (overfit-check).
- `keel-component-discovery`: Use when the person asks whether Keel can express a concept or which building block does something: "is there a component for X?", "what does Y in Keel?", "can Keel do Z?", or names a trading concept and wants what implements it. Covers searching by concept, reading the candidates' contracts in one batch, and where the pick sits in a pipeline. Not for writing a whole strategy (strategy-creation) or for a strategy's own result (backtest-and-analyze).
- `keel-deploy-and-monitor`: Use when the person wants a tested strategy running, on paper or with real money: "run it forward", "paper trade this", "try it without real money", "tell me when I'll know", "can my account even trade this?", "I have a few hundred dollars", "take it live", "put real money on it, but small" or "deploy". Covers starting a paper run in one call, what it rests on, Keel's size in dollars, the paper run's finish line and first reads, and the hand-off to the Keel web app for real money. Not for building, changing or backtesting a strategy.
- `keel-overfit-check`: Use when the person asks whether a result is real: "is it real?", "is this overfit?", "does this actually work?", "did I get lucky?", "is it fragile?", "what if costs double?", "out-of-sample" or "walk-forward", or wants a robustness check of a strategy. Covers Keel's Check study: costs, delay, chance, its best coins left out and the stretch after its split, each read against the person's own bar. Not for a first read of a backtest (backtest-and-analyze) or for writing the strategy (strategy-creation).
- `keel-portfolio-review`: Use when the person asks how their running strategies are doing together: "how are my books?", "anything need me today?", "is my paper book still running?", "which one is the weakest?", "is it the same bet as what I already run?", "broken, or a bad stretch?", or about several running strategies at once. Covers reading the running books in one overview: what needs attention, each book's age, return and gap to the backtest it rests on, and how a new strategy would sit beside them. Not for one backtest (backtest-and-analyze).
- `keel-recover-from-error`: Use when a Keel call keeps failing or being refused, or the person pastes a Keel error or asks "what's wrong?"; and when the person states a standing rule for every later Keel run (its costs, period, coins or report) or asks what Keel has kept about how they work. Covers each refusal's code and fix, the connection and account checks, and keeping those rules as preferences where Keel keeps them. Not for a single refusal whose answer already names its fix.
- `keel-screen-creation`: Use when the person asks which coins are highest or lowest on something right now ("which coins are paying the most funding, and is that unusual for them?", "top movers this week", "who is paying for the losing side"), wants a list of coins to look at again tomorrow, or asks to filter, sort, label or retitle a screen. Covers building a Keel screen: a table of coins ranked now on a measure (funding, returns, open interest, an indicator), the values it stores and the view that shows them. Not for a strategy that trades (strategy-creation) or for what a saved strategy holds today.
- `keel-strategy-creation`: Use when the person describes a trading idea and wants it built: to build, make, write or code a strategy, a trading system, a set of rules or a signal ("rank the coins on momentum, long the top two, short the bottom two, only trade when BTC is trending up", "put momentum on one scale at a few speeds", "long when price dips under yesterday's low and comes back"), to rebuild rules from another platform in Keel, or to change the rules of a strategy they saved. Covers writing it in Keel's DSL: finding the parts, reading their contracts, composing a rule no single component does, a clean dry run and the save. Not for a ranking of coins now (screen-creation) or for reading a backtest (backtest-and-analyze).
- `keel-strategy-fork-and-iterate`: Use when the person names a strategy and asks for a change ("it trades too much", "give it a no-trade band", "size it properly", "no more than 2x", "use 28, make that the new version"), asks whether a setting is right ("is 20 days the right lookback?"), or wants "something tested I can run", a fork, or "like that but ...". Covers the smallest edit that does what they asked, saved as the strategy's next version with the earlier ones kept, or a Library entry or share copied first. Not for a strategy from scratch (strategy-creation).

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
