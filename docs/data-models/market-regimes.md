# Market regimes

> **Status: Local discovery.** Built and explored locally on demand via
> [../../scripts/refresh_market_regimes.py](../../scripts/refresh_market_regimes.py) and
> [../../scripts/refresh_fred_data.py](../../scripts/refresh_fred_data.py). Not yet part of
> the scheduled home-lab `scripts/run_schedule.py` pipeline or the promoted home-lab dashboard
> container.

Daily two-layer market-regime indicators used as **backtest splits, position-sizing inputs,
and dashboard context**, not as return forecasts. Written by
[../../scripts/refresh_market_regimes.py](../../scripts/refresh_market_regimes.py) to:

- `data/modelled/market_data/market_regimes.parquet` (long format keyed by `(indicator, observation_date)`)
- `data/modelled/market_data/market_regime_daily.parquet` (wide daily table for the Streamlit
  **Market Regimes** page, `app/pages/6_Market_regimes.py`)

Raw FRED/ALFRED series are cached under `data/raw/fred/<series_id>.parquet` via
[fetch_fred_series()](../../src/stock_analysis/market_data/fetch_fred_series.py) using
`FRED_API_KEY` from `.env` (run `scripts/refresh_market_regimes.py --fetch-fred` to refresh).

## Two-layer framework

[build_all_market_regimes()](../../src/stock_analysis/market_data/build_market_regimes.py)
combines three modules:

1. **R1 market trend (`r1_market_trend`)** — [build_market_regimes()](../../src/stock_analysis/market_data/build_market_regimes.py):
   `IVV close > MA200` (`"r1_on"` / `"r1_off"`, null during the 199-session warm-up).
2. **Layer B: Fast Market Structure (`layer_b_market_structure` + `r4_volatility`)** —
   [build_market_structure_regime()](../../src/stock_analysis/market_data/build_market_structure_regime.py):
   4-state `Trend × Volatility` grid (`"low_vol_bull"`, `"high_vol_bull"`, `"low_vol_bear"`,
   `"high_vol_bear"`) combining `IVV > MA200` with `VIXCLS` (or `IVV` 21d realized volatility
   when FRED is absent) vs. its strictly trailing 252-session rolling median.
3. **Layer A: Slow Macro & Liquidity (`layer_a_macro_regime` + `r2_credit_stress`,
   `r3_rate_direction`, `r5_liquidity`)** —
   [build_macro_regime()](../../src/stock_analysis/market_data/build_macro_regime.py):
   deterministic 4-bucket classification (`"goldilocks"`, `"reflation"`, `"tightening"`,
   `"crisis"`) built from four pillars aligned strictly backward (`available_date <= observation_date`):
   - **Liquidity (`r5_liquidity`):** US Fed Net Liquidity (`WALCL - WTREGEN - RRPONTSYD * 1000`),
     6-month (`126d`) % change.
   - **Cost of Capital (`r3_rate_direction`):** `DGS10` 6-month (`126d`) change, plus `DFII10`
     (10Y TIPS real yield) and `T10Y2Y` (yield curve).
   - **Economy (Growth & Inflation):** ALFRED point-in-time first-release vintages for
     `CFNAI` (3m average), `INDPRO` (YoY), and `CPIAUCSL` (YoY + 6m change), complemented by
     daily `T10YIE` (10Y breakeven inflation).
   - **Credit Stress (`r2_credit_stress`):** `BAA10Y` (Moody's Baa corporate spread vs. 10Y
     Treasury, unrestricted history back to 2000) and `BAMLH0A0HYM2` (ICE BofA HY OAS, rolling
     3-year FRED API window) vs. strictly trailing 756-session (3-year) rolling medians.

Missing values are preserved as `null` and never coerced to `False` or `0.0`.

## `market_regimes` (long table)

[build_market_regimes()](../../src/stock_analysis/market_data/build_market_regimes.py)
derives the **R1 market-trend** indicator from one exact `(source, adjustment)` series of the
benchmark ETF (`IVV`, default `alpaca_sip` / `all`) in `daily_prices.parquet`, and
[build_all_market_regimes()](../../src/stock_analysis/market_data/build_market_regimes.py)
appends Layer B (`r4_volatility`, `layer_b_market_structure`) and Layer A
(`r2_credit_stress`, `r3_rate_direction`, `r5_liquidity`, `layer_a_macro_regime`) in the same
10-column schema:

| Attribute | Type | Description |
|---|---|---|
| `observation_date` | `pl.Date` | Trading session date (`trade_date` of the benchmark bar). |
| `indicator` | `pl.String` | Regime indicator identifier (`"r1_market_trend"`, `"r4_volatility"`, `"layer_b_market_structure"`, `"r2_credit_stress"`, `"r3_rate_direction"`, `"r5_liquidity"`, `"layer_a_macro_regime"`). |
| `benchmark_ticker` | `pl.String` | Benchmark symbol (default `"IVV"`). |
| `benchmark_close` | `pl.Float64` | Benchmark closing price on `observation_date`. |
| `benchmark_ma200` | `pl.Float64` | 200-session moving average of `benchmark_close`; null during warm-up. |
| `indicator_value` | `pl.Float64` | Indicator numeric reading (for R1: `benchmark_close / benchmark_ma200 - 1`; for Layer A/B: the underlying pillar or volatility metric; null when inputs are missing or warm-up is incomplete). |
| `is_on` | `pl.Boolean` | Binary on/off flag where defined (e.g. `benchmark_close > benchmark_ma200` for R1); strictly null when unavailable or not applicable. |
| `regime` | `pl.String` | Discrete regime label (`"r1_on"`/`"r1_off"`, Layer B `"low_vol_bull"`/`"high_vol_bull"`/`"low_vol_bear"`/`"high_vol_bear"`, Layer A `"goldilocks"`/`"reflation"`/`"tightening"`/`"crisis"`, or `null`). |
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
  `2022-present`), `evaluation` emits independent per-regime slices under `subperiod`:
  - `"regime:r1_on"`, `"regime:r1_off"`, `"regime:r1_unknown"`
  - `"regime:layer_b:<label>"` (when `layer_b_market_structure` rows are present)
  - `"regime:layer_a:<label>"` (when `layer_a_macro_regime` rows are present)
  Layer A and Layer B are evaluated independently — never crossed into 16 sparse cells.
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
