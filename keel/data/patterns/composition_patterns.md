<!-- keywords: compose, composition, minimum, maximum, lowest, highest, rolling min, rolling max, rolling low, rolling high, running low, running high, since the open, square root, sqrt, standard deviation, variance, value area, vwap band, per coin regime, market regime mask, gate a ranked book, weekly hold, until out of the top, rank band, flat mean, own signal, percent change, blend, cap -->
<!-- pattern: composition_patterns -->
<!-- topic: composition_patterns -->

# Composition Patterns

When no single component does what was asked, compose it from parts. The DSL
does arithmetic on series (`SignalSum`, `SignalDifference`, `SignalProduct`,
`SignalRatio`, `Scale`, `Abs`, `Lag`), normalises and ranks, takes many and
nested branches, and stores values in slots. Most requests that read as
"Keel has no X" are one of the compositions below. The few that have no
composition are listed last, each with why and its nearest buildable version,
a whole strategy that compiles as written.

Each entry says what it builds, the identity it rests on and the property it
holds; the code compiles as written (each block is checked by
`fenced_blocks_test.py`, each property by `composition_patterns_test.py`).
Read every component's contract before you write it
(`keel_components_get_many`).

## Minimum and maximum of two series

<!-- concept: minimum of, maximum of, min of, max of, lesser of, greater of, smaller of, larger of, element wise min, element wise max | parts: SignalSum, SignalDifference, Abs, Scale -->

`min(a, b) = (a + b − |a − b|) / 2` and `max(a, b) = (a + b + |a − b|) / 2`,
per coin and per bar. Property: `lower` equals the element-wise minimum.

```python
Globals(target_timeframe="1d")
Universe(mode="manual", symbols=["BTC", "ETH", "SOL"])
Outputs(slots=["lower", "upper"])
Pipeline([
    PriceDataLoader(), Store("ohlcv"),
    Load("ohlcv"), ExtractSeries(series_name="close"), Store("a"),
    Load("ohlcv"), EWMA(window=20), Store("b"),
    {"left": [Load("a")], "right": [Load("b")]}, SignalSum(), Store("total"),
    {"left": [Load("a")], "right": [Load("b")]}, SignalDifference(), Abs(), Store("gap"),
    {"left": [Load("total")], "right": [Load("gap")]}, SignalDifference(), Scale(by=0.5), Store("lower"),
    {"left": [Load("total")], "right": [Load("gap")]}, SignalSum(), Scale(by=0.5), Store("upper"),
], name="min_and_max_of_two")
```

## A rolling low (or high) of N bars

<!-- concept: rolling min, rolling max, rolling minimum, rolling maximum, rolling low, rolling high, lowest low, highest high, lowest close, highest close, n bar low, n bar high | parts: Lag, SignalSum, SignalDifference, Abs, Scale -->

There is no rolling-minimum component: double the window with `Lag` and the
minimum above. `low_2` is the low of this bar and the one before; `low_4` the
minimum of `low_2` and `low_2` two bars back. Three doublings give 8 bars,
six give 64. For a rolling high, use the maximum's `SignalSum` in place of the
last `SignalDifference`. Property: `low_4` equals the 4-bar rolling minimum of
the lows.

```python
Globals(target_timeframe="1h")
Universe(mode="manual", symbols=["BTC", "ETH", "SOL"])
Outputs(slots=["low_4"])
Pipeline([
    PriceDataLoader(), ExtractSeries(series_name="low"), Store("low_1"),
    Load("low_1"), Lag(periods=1), Store("low_1_lag"),
    {"left": [Load("low_1")], "right": [Load("low_1_lag")]}, SignalSum(), Store("sum_2"),
    {"left": [Load("low_1")], "right": [Load("low_1_lag")]}, SignalDifference(), Abs(), Store("gap_2"),
    {"left": [Load("sum_2")], "right": [Load("gap_2")]}, SignalDifference(), Scale(by=0.5), Store("low_2"),
    Load("low_2"), Lag(periods=2), Store("low_2_lag"),
    {"left": [Load("low_2")], "right": [Load("low_2_lag")]}, SignalSum(), Store("sum_4"),
    {"left": [Load("low_2")], "right": [Load("low_2_lag")]}, SignalDifference(), Abs(), Store("gap_4"),
    {"left": [Load("sum_4")], "right": [Load("gap_4")]}, SignalDifference(), Scale(by=0.5), Store("low_4"),
], name="rolling_low_4_bars")
```

## A running low since the session's open

<!-- concept: running low, running high, running min, running max, day low, day high, low of the day, high of the day, session low, session high, since the open, so far today | parts: SessionMask, CumulativeSum, Lag, SignalSum, SignalDifference, Abs, Scale, LevelStop -->

The day's low so far (a stop "under the day's low") is the rolling low above
with each lag dropped when it reaches back before the session's open. Count
the bars since the open with `SessionMask` and `CumulativeSum(reset="session")`,
and at each doubling raise the lagged value to 1,001 times itself on the bars
where the count is not past the lag, so the minimum ignores it. Three
doublings cover a day of 4h bars, five of 1h, six of 30min. Then
`LevelStop(level=...)` freezes the level at entry. The mask runs 00:00 to
23:59 UTC, so the bar that closes at midnight is outside it and the count
starts again on the next bar (with `anchor="day"` and `days="all"` the mask
never drops, and the count never starts again). That bar has no count and
drops no lag, which holds while the longest lag is shorter than the day. For
a running high, take the maximum with `Scale(by=-1000.0)`. Property: on
every bar `day_low` is the lowest low since 00:00 UTC, and on a day's first
bar it is that bar's own low.

```python
Globals(target_timeframe="4h")
Universe(mode="manual", symbols=["BTC", "ETH", "SOL"])
Execution(rebalance="on_change")
Pipeline([
    PriceDataLoader(), Store("ohlcv"),
    Load("ohlcv"), ExtractSeries(series_name="low"), Store("low"),
    Load("ohlcv"), SessionMask(timezone="UTC", open="00:00", close="23:59", days="all"), Store("day"),
    Load("day"), CumulativeSum(reset="session", session_mask_slot="day"), Store("count"),
    Load("low"), Lag(periods=1), Store("lag_1"),
    {"left": [Load("count"), BelowThresholdFilter(threshold=1.5)], "right": [Load("lag_1")]}, SignalProduct(), Scale(by=1000.0), Store("pen_1"),
    {"left": [Load("lag_1")], "right": [Load("pen_1")]}, SignalSum(), Store("prior_1"),
    {"left": [Load("low")], "right": [Load("prior_1")]}, SignalSum(), Store("sum_2"),
    {"left": [Load("low")], "right": [Load("prior_1")]}, SignalDifference(), Abs(), Store("gap_2"),
    {"left": [Load("sum_2")], "right": [Load("gap_2")]}, SignalDifference(), Scale(by=0.5), Store("low_2"),
    Load("low_2"), Lag(periods=2), Store("lag_2"),
    {"left": [Load("count"), BelowThresholdFilter(threshold=2.5)], "right": [Load("lag_2")]}, SignalProduct(), Scale(by=1000.0), Store("pen_2"),
    {"left": [Load("lag_2")], "right": [Load("pen_2")]}, SignalSum(), Store("prior_2"),
    {"left": [Load("low_2")], "right": [Load("prior_2")]}, SignalSum(), Store("sum_4"),
    {"left": [Load("low_2")], "right": [Load("prior_2")]}, SignalDifference(), Abs(), Store("gap_4"),
    {"left": [Load("sum_4")], "right": [Load("gap_4")]}, SignalDifference(), Scale(by=0.5), Store("low_4"),
    Load("low_4"), Lag(periods=4), Store("lag_4"),
    {"left": [Load("count"), BelowThresholdFilter(threshold=4.5)], "right": [Load("lag_4")]}, SignalProduct(), Scale(by=1000.0), Store("pen_4"),
    {"left": [Load("lag_4")], "right": [Load("pen_4")]}, SignalSum(), Store("prior_4"),
    {"left": [Load("low_4")], "right": [Load("prior_4")]}, SignalSum(), Store("sum_8"),
    {"left": [Load("low_4")], "right": [Load("prior_4")]}, SignalDifference(), Abs(), Store("gap_8"),
    {"left": [Load("sum_8")], "right": [Load("gap_8")]}, SignalDifference(), Scale(by=0.5), Store("day_low"),
    Load("ohlcv"), ROC(period=6), AboveThresholdFilter(threshold=0.0), Store("entries"),
    TradeManager(entries="entries", prices="ohlcv"),
    {"stop": [LevelStop(level="day_low")]},
    Exposure(),
    EqualWeightSizer(target_leverage=1.0),
], name="day_low_stop_4h")
```

## A square root, and a standard deviation from moments

<!-- concept: square root, sqrt, standard deviation, stdev, std dev, variance, root mean square | parts: SignalProduct, RollingMean, SignalDifference, BoxCox, Scale, ConstantForecast, SignalSum -->

`BoxCox(lambda_param=0.5)` computes `(x^0.5 − 1) / 0.5 = 2(√x − 1)`, not `√x`.
For `√x`, halve it and add 1: `Scale(by=0.5)`, then `SignalSum` with a
`ConstantForecast(value=1.0)` branch. A standard deviation over N bars is the
square root of `mean(x²) − mean(x)²`. Property: `sd_20` equals the 20-day
rolling standard deviation of the daily returns (population form). Where a
spread is all you need, a mean absolute deviation (`Abs` of the difference
from the mean, then `RollingMean`) needs no root at all.

```python
Globals(target_timeframe="1d")
Universe(mode="manual", symbols=["BTC", "ETH", "SOL"])
Outputs(slots=["sd_20"])
Pipeline([
    PriceDataLoader(), Store("ohlcv"),
    Load("ohlcv"), ROC(period=1), Store("r"),
    {"left": [Load("r")], "right": [Load("r")]}, SignalProduct(), RollingMean(window="20d"), Store("mean_sq"),
    Load("r"), RollingMean(window="20d"), Store("mean"),
    {"left": [Load("mean")], "right": [Load("mean")]}, SignalProduct(), Store("mean_2"),
    {"left": [Load("mean_sq")], "right": [Load("mean_2")]}, SignalDifference(), Store("variance"),
    Load("variance"), BoxCox(lambda_param=0.5), Scale(by=0.5), Store("root_less_1"),
    {"left": [Load("root_less_1")], "right": [Load("ohlcv"), ConstantForecast(value=1.0)]}, SignalSum(), Store("sd_20"),
], name="sd_from_moments")
```

## The prior day's VWAP and a volume-weighted band

<!-- concept: prior day vwap, previous day vwap, yesterday vwap, vwap band, value area, value area high, value area low | parts: SignalProduct, SignalResampler, SignalRatio, TargetSignalProjector -->

The nearest composable version of a value area: the prior day's VWAP and a
band of k volume-weighted standard deviations around it. A strategy that
compiles as written follows: on 30min BTC bars, a close under the band's low
(k = 1) enters long and a close over the VWAP, the band's middle, exits.

```python
Globals(target_timeframe="30min")
Universe(mode="manual", symbols=["BTC"])
Execution(rebalance="on_change")
Pipeline([
    PriceDataLoader(), Store("ohlcv"),
    Load("ohlcv"), ExtractSeries(series_name="close"), Store("close"),
    Load("ohlcv"), ExtractSeries(series_name="volume"), Store("vol"),
    {"left": [Load("ohlcv"), ExtractSeries(series_name="high")], "right": [Load("ohlcv"), ExtractSeries(series_name="low")]}, SignalSum(), Store("hl"),
    {"left": [Load("hl")], "right": [Load("close")]}, SignalSum(), Scale(by=0.3333333333333333), Store("tp"),
    {"left": [Load("tp")], "right": [Load("vol")]}, SignalProduct(), Store("tpv"),
    {"left": [Load("tp")], "right": [Load("tpv")]}, SignalProduct(), Store("tp2v"),
    {"numerator": [Load("tpv"), SignalResampler(target_timeframe="1d", method="sum")], "denominator": [Load("vol"), SignalResampler(target_timeframe="1d", method="sum")]}, SignalRatio(), Store("vwap_d"),
    {"numerator": [Load("tp2v"), SignalResampler(target_timeframe="1d", method="sum")], "denominator": [Load("vol"), SignalResampler(target_timeframe="1d", method="sum")]}, SignalRatio(), Store("m2_d"),
    {"left": [Load("vwap_d")], "right": [Load("vwap_d")]}, SignalProduct(), Store("vwap_sq_d"),
    {"left": [Load("m2_d")], "right": [Load("vwap_sq_d")]}, SignalDifference(), Store("var_d"),
    Load("vwap_d"), TargetSignalProjector(), Store("va_mid"),
    Load("var_d"), TargetSignalProjector(), BoxCox(lambda_param=0.5), Scale(by=0.5), Store("sd_less_1"),
    {"left": [Load("sd_less_1")], "right": [Load("ohlcv"), ConstantForecast(value=1.0)]}, SignalSum(), Store("sd"),
    {"left": [Load("va_mid")], "right": [Load("sd")]}, SignalDifference(), Store("va_low"),
    {"left": [Load("va_low")], "right": [Load("close")]}, SignalDifference(), AboveThresholdFilter(threshold=0.0), Store("under_band"),
    {"left": [Load("close")], "right": [Load("va_mid")]}, SignalDifference(), AboveThresholdFilter(threshold=0.0), Store("over_mid"),
    TradeManager(entries="under_band", prices="ohlcv"),
    {"mid": [Load("over_mid"), Exit()]},
    Exposure(),
    EqualWeightSizer(target_leverage=1.0),
], name="prior_day_vwap_band")
```

The strategy above compiles as written: a dry run of it
(`keel_strategy_compose(dry_run=true)`) saves nothing, and a save adds it as
version 1 of a new strategy. Its backtest reports how this band trades. The
day's VWAP is the day's sum of price × volume over the day's sum of volume:
`SignalProduct` of the typical price and the volume, each summed to the day
with `SignalResampler(target_timeframe="1d", method="sum")`, then
`SignalRatio`; `TargetSignalProjector()` brings the completed day back to the
strategy's clock. The variance is the day's sum of price² × volume over its
volume, less the VWAP squared, and its root is the section above's.

The strategy above, which compiles as written, takes a stop under the day's
low so far from `composition_patterns#a-running-low-since-the-sessions-open`:
that section's steps go before `TradeManager`, and its `LevelStop` joins the
`mid` exit in one branch step,
`{"mid": [Load("over_mid"), Exit()], "stop": [LevelStop(level="day_low")]}`.
An entry on a close back inside the band after a close under it joins the bar
before's `under_band` with a close over `va_low` (the `over_mid` step with
`va_low` for `va_mid`, stored as `inside_band`):
`{"was_under": [Load("under_band"), Lag(periods=1)], "back_inside": [Load("inside_band")]}, MaskAnd()`.
With both, the strategy compiles as written too.

How the strategy above, which compiles as written, compares with a value area:
its band is the prior day's volume-weighted average price (VWAP) and k
volume-weighted standard deviations either side of it. The share of the day's
volume inside the band is not fixed; it changes from day to day. A value area
is the range of prices that holds a set share of the day's volume, read from a
volume profile, the volume at each price, with its point of control at the
price that traded the most; no part bins volume by price, and the band weights
price by volume over time instead.

## A market-wide regime as a per-coin mask, gating a ranked book

<!-- concept: per coin regime, market regime mask, regime per coin, btc regime gate, gate a ranked book, switch the book off, only trade when, gated daily, weekly hold | parts: ConstantForecast, RegimeGate, AboveThresholdFilter, TradeManager, Exit, AllowEntry, MaxHold -->

A regime read on one market (BTC's trend) is one series; a gate on a ranked
book needs it per coin. `RegimeGate` on a constant forecast broadcasts it:
1 on every coin while the regime holds, 0 while it does not. Here it gates a
ranked long-short book daily, over a seven-day hold on the position layer:
`Exit` closes everything the day BTC turns down, `AllowEntry` admits entries
only while it is up, and `MaxHold` ends each position seven days after its
own entry (its own seventh day, not a shared weekday). Property: on a day
the regime is off, the book holds nothing.

This block validates with two warnings that are wrong here (logged for the
validator's owner): `TRANSITION_OUTPUT_MISMATCH` on the two threshold filters
(a threshold on a forecast is a mask, as it is on any signal) and
`VALUE_DOMAIN_UNPROVEN` on the entries (a 0/1 mask plus a 0/−1 mask is
−1/0/1, which the sum does not prove).

```python
Globals(target_timeframe="1d")
Universe(mode="manual", symbols=["BTC", "ETH", "SOL", "AVAX", "LINK", "DOGE"])
Execution(rebalance="on_change")
Pipeline([
    PriceDataLoader(), Store("ohlcv"),
    AssetSelect(symbols=["BTC"]), MarketTrendRegimeFilter(fast_period=10, slow_period=50), Store("btc_trend"),
    {"ones": [Load("ohlcv"), ConstantForecast(value=1.0)], "btc": [Load("btc_trend")]},
    RegimeGate(signal_key="ones", index_key="btc", condition="index > 0"),
    Store("btc_up_per_coin"),
    Load("btc_up_per_coin"), AboveThresholdFilter(threshold=0.5), Store("btc_up"),
    Load("btc_up_per_coin"), BelowThresholdFilter(threshold=0.5), Store("btc_not_up"),
    Load("ohlcv"), ROC(period=30), Store("mom"),
    {
        "long": [Load("mom"), TopNAssetSelector(n=2, method="largest")],
        "short": [Load("mom"), TopNAssetSelector(n=2, method="smallest"), NegateTransform()],
    },
    SignalSum(left_key="long", right_key="short"),
    Store("picks"),
    TradeManager(entries="picks", prices="ohlcv", reentry="any_bar"),
    {
        "week": [MaxHold(window="7d")],
        "btc_off": [Load("btc_not_up"), Exit()],
        "btc_on": [Load("btc_up"), AllowEntry()],
    },
    Exposure(),
    EqualWeightSizer(target_leverage=1.0),
], name="ranked_book_daily_btc_gate_weekly_hold")
```

## Hold until out of the top N

<!-- concept: hold until, rank band, out of the top, falls below rank, drop out of the top, rank hysteresis | parts: RankTransform, BelowThresholdFilter, AboveThresholdFilter, TradeManager, Exit -->

Enter the top two, hold until a coin falls below fourth: a rank, two masks,
entries into `TradeManager` and an `Exit` on the wider band.

```python
Globals(target_timeframe="1d")
Universe(mode="manual", symbols=["BTC", "ETH", "SOL", "AVAX", "LINK", "DOGE"])
Execution(rebalance="on_change")
Pipeline([
    PriceDataLoader(), Store("ohlcv"),
    ROC(period=20), RankTransform(ascending=False), Store("rank"),
    Load("rank"), BelowThresholdFilter(threshold=2.0, inclusive=True), Store("enter_top2"),
    Load("rank"), AboveThresholdFilter(threshold=4.0), Store("out_of_top4"),
    TradeManager(entries="enter_top2", prices="ohlcv"),
    {
        "drop": [Load("out_of_top4"), Exit()],
    },
    Exposure(),
    EqualWeightSizer(target_leverage=1.0),
], name="top2_hold_until_below_4th")
```

## A strategy's own signal as a study subject

<!-- concept: own signal, my signal, strategy signal as a study subject, signal as a subject | parts: Store -->

A study reads a strategy's signal only when the file declares it as an
output. Save a signal file and the study takes
`Output("str_…@1", output="momentum")`; without `Outputs`, the study can only
read Keel's own signals, which are a different signal.

```python
Globals(target_timeframe="1d")
Universe(mode="manual", symbols=["BTC", "ETH", "SOL", "AVAX", "LINK", "DOGE"])
Outputs(slots=["momentum"], roles={"momentum": "signal"})
Pipeline([
    PriceDataLoader(),
    ROC(period=20),
    Store("momentum"),
], name="momentum_20d")
```

## A percentage change before a cross-coin rank, and a flat N-day mean

<!-- concept: percent change, percentage change, oi change, open interest change, flat mean, n day mean, 7 day average, seven day average, average funding | parts: SignalROC, RollingMean -->

Open interest is in each coin's own units: rank its percentage change
(`SignalROC`), never a `Difference`. A stream's flat N-day mean is
`RollingMean(window="7d")` on the stream itself.

```python
Globals(target_timeframe="1d")
Universe(mode="manual", symbols=["BTC", "ETH", "SOL", "AVAX", "LINK", "DOGE"])
Outputs(slots=["oi_chg_7d", "funding_7d", "ret_7d"])
Pipeline([
    {
        "oi": [OpenInterestLoader(), SignalROC(period=7), Store("oi_chg_7d")],
        "funding": [FundingDataLoader(), RollingMean(window="7d"), Store("funding_7d")],
        "ret": [PriceDataLoader(), ROC(period=7), Store("ret_7d")],
    },
])
```

## Two signals on one scale, combined, under a cap

<!-- concept: blend two signals, combine two signals, momentum and carry, combine momentum and funding | parts: CrossSectionalZScore, ForecastScaler, ForecastCombiner, ForecastWeightNormalizer, LeverageCap -->

Each signal is z-scored across coins and scaled to the same forecast range
before `ForecastCombiner`; carry is inverted (short the high payers); the book
is capped at 1.5x.

```python
Globals(target_timeframe="1d")
Universe(mode="manual", symbols=["BTC", "ETH", "SOL", "AVAX", "LINK", "DOGE"])
Execution(rebalance="buffered", buffer_threshold=0.2, buffer_mode="relative", rebalance_method="to_center")
Pipeline([
    {
        "mom": [PriceDataLoader(), ROC(period=20), CrossSectionalZScore(), ForecastScaler(), ForecastCapper()],
        "carry": [FundingDataLoader(), RollingMean(window="7d"), NegateTransform(), CrossSectionalZScore(), ForecastScaler(), ForecastCapper()],
    },
    ForecastCombiner(weights={"mom": 0.5, "carry": 0.5}),
    ForecastWeightNormalizer(target_leverage=1.5),
    LeverageCap(max_leverage=1.5),
], name="momentum_carry_blend")
```

## An open-interest washout day

<!-- concept: liquidation day, oi washout, open interest washout, deleveraging day | parts: OpenInterestLoader, SignalROC, ROC, BelowThresholdFilter, MaskAnd -->

The nearest buildable version of a day of heavy liquidations: a day when open
interest and price fell together. A strategy that compiles as written follows:
a day with open interest down more than 5% and price down more than 3% is a
washout; it enters long, and `MaxHold(window="7d")` closes each trade.

```python
Globals(target_timeframe="1d")
Universe(mode="manual", symbols=["BTC", "ETH", "SOL", "AVAX", "LINK", "DOGE"])
Execution(rebalance="on_change")
Pipeline([
    PriceDataLoader(), Store("ohlcv"),
    {
        "oi_down": [OpenInterestLoader(), SignalROC(period=1), BelowThresholdFilter(threshold=-5.0)],
        "price_down": [Load("ohlcv"), ROC(period=1), BelowThresholdFilter(threshold=-3.0)],
    },
    MaskAnd(), Store("washout"),
    TradeManager(entries="washout", prices="ohlcv"),
    {"week": [MaxHold(window="7d")]},
    Exposure(),
    EqualWeightSizer(target_leverage=1.0),
], name="oi_washout_day")
```

The strategy above compiles as written: a dry run of it
(`keel_strategy_compose(dry_run=true)`) saves nothing, and a save adds it as
version 1 of a new strategy. Its backtest reports how the coins traded after
such a day. Open interest is in each coin's own units, so its one-day change
is a percentage (`SignalROC(period=1)`), as the price's is (`ROC(period=1)`),
and `MaskAnd` joins the two. A fall in open interest counts every position
closed that day, forced or not; a liquidation count, the forced ones only, is
served by no loader. Property: `washout` is 1 exactly on the days both fell
past their thresholds.

## What cannot be composed

<!-- cannot: volume profile, point of control, volume at price, value area | why: no part bins volume by price | nearest: the prior day's VWAP and a band k volume-weighted standard deviations around it; the share of volume in the band changes from day to day | read: composition_patterns#the-prior-days-vwap-and-a-volume-weighted-band -->
<!-- cannot: liquidations, liquidation, liquidated, liquidate, liquidating | why: no loader serves liquidations | nearest: a day with open interest down more than 5% and price down more than 3%; the fall in open interest counts every position closed that day, forced or not | read: composition_patterns#an-open-interest-washout-day -->

Neither of these can be composed; each nearest version is a whole strategy above that compiles as written:

- **A volume profile** (volume at each price, its point of control): no part
  bins volume by price. Nearest: the volume-weighted band above.
- **Liquidations**: no loader serves them. Nearest: the open-interest washout
  day above, which counts every position closed that day, forced or not.
