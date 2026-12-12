# Market regimes

Daily binary market-regime indicators used as **backtest splits and position-sizing inputs**,
not as return forecasts. Written by
[../../scripts/refresh_market_regimes.py](../../scripts/refresh_market_regimes.py) to
`data/modelled/market_data/market_regimes.parquet`.

## `market_regimes`

[build_market_regimes()](../../src/stock_analysis/market_data/build_market_regimes.py)
derives the **R1 market-trend** indicator from one exact `(source, adjustment)` series of the
benchmark ETF (`IVV`, default `alpaca_sip` / `all`) in `daily_prices.parquet`:

- **R1 (`r1_market_trend`)**: `"r1_on"` when `benchmark_close > benchmark_ma200`, `"r1_off"`
  when `benchmark_close <= benchmark_ma200`, and `null` when `benchmark_ma200` is missing or
  `<= 0` (including the initial 199-session warm-up window).
- If `daily_prices` already contains `moving_average_200d`, that column is used directly;
  otherwise a 200-session rolling mean of `close` ordered by `trade_date` is computed.
- Missing values are preserved as `null` and never coerced to `False` or `0.0`.

| Attribute | Type | Description |
|---|---|---|
| `observation_date` | `pl.Date` | Trading session date (`trade_date` of the benchmark bar). |
| `indicator` | `pl.String` | Regime indicator identifier (`"r1_market_trend"`). |
| `benchmark_ticker` | `pl.String` | Benchmark symbol (default `"IVV"`). |
| `benchmark_close` | `pl.Float64` | Benchmark closing price on `observation_date`. |
| `benchmark_ma200` | `pl.Float64` | 200-session moving average of `benchmark_close`; null during warm-up. |
| `indicator_value` | `pl.Float64` | `benchmark_close / benchmark_ma200 - 1`; null when `benchmark_ma200` is null or `<= 0`. |
| `is_on` | `pl.Boolean` | `benchmark_close > benchmark_ma200`; strictly null when `benchmark_ma200` is null or `<= 0`. |
| `regime` | `pl.String` | `"r1_on"`, `"r1_off"`, or `null` (when `is_on` is null). |
| `source` | `pl.String` | Price provider provenance (e.g. `"alpaca_sip"`). |
| `adjustment` | `pl.String` | Price adjustment basis provenance (e.g. `"all"`). |

Identity is `(indicator, observation_date)`.

## Strictly-before rebalance join

[attach_rebalance_regimes()](../../src/stock_analysis/market_data/build_market_regimes.py)
attaches the latest observation **strictly before** each rebalance date
(`observation_date < strategy_date`) using a backward as-of join on `strategy_date - 1 day`.
It preserves the input row order and adds:

- `r1_market_trend` (`pl.String`): regime label (`"r1_on"`, `"r1_off"`, or `null` if no prior
  observation exists or its MA200 was in warm-up);
- `r1_market_trend_observation_date` (`pl.Date`): exact benchmark session date used for that
  rebalance, providing date provenance.

Same-day benchmark observations are never matched, preventing same-day close look-ahead at
the rebalance date.

## Per-regime backtest evaluation

[evaluate_strategies()](../../src/stock_analysis/backtest/evaluate_strategies.py) accepts an
optional `market_regimes` DataFrame:

- When `market_regimes` is provided, `r1_market_trend` and `r1_market_trend_observation_date`
  are attached to the quarterly `portfolio` output strictly before `strategy_date`.
- Alongside `"all"` and the fixed calendar subperiods (`2010-2014`, `2015-2019`, `2020-2021`,
  `2022-present`), `evaluation` emits per-regime slices under `subperiod`:
  - `"regime:r1_on"`
  - `"regime:r1_off"`
  - `"regime:r1_unknown"` (emitted only if at least one rebalance has a null regime).
- Each slice reports `quarter_count` (rebalance count in that slice), rank IC, quintile
  returns, top-N returns and excess returns, turnover, coverage, paired QVM-minus-Quality
  (`paired_qvm_minus_quality_return`, `paired_qvm_minus_quality_t_stat`), and paired forensic
  veto effect (`paired_vetoed_minus_unvetoed_return`, `paired_vetoed_minus_unvetoed_t_stat`).
- `horizons_overlap` (`pl.Boolean`, `horizon_months > 3`) flags 6-month and 12-month rows
  whose forward return windows overlap across quarterly rebalances.

## Limitations

- **Sample size:** Alpaca SIP history starts in 2016 (quarterly backtests from 2017-03-31,
  ~39 rebalances total). Regime slices — especially `"regime:r1_off"` — contain relatively
  few rebalances; treat regime-split metrics and t-statistics as descriptive diagnostics, not
  proof.
- **Overlapping horizons:** 6-month and 12-month forward returns overlap across consecutive
  quarters (`horizons_overlap = true`); their naive t-statistics overstate effective sample
  size.
- **Price-series limitations:** Inherits the underlying `daily_prices` basis (`alpaca_sip`
  `all` is split- and dividend-adjusted by the provider). Backtest evaluation remains subject
  to the existing `point_in_time_safe`, `survivorship_controlled`, and
  `restatement_controlled` limitations.
