# Watchlist strategy backtest

The project compares two frozen, non-fitted watchlist definitions:

| Strategy | Frozen definition |
|---|---|
| Quality | Gross profitability 25%, FCF margin 25%, Piotroski F-score 20%, ROA TTM 20%, revenue acceleration 10%. |
| QVM | Quality composite 50%, FCF yield 25%, 12-1 price momentum 25%. |

Every input is ranked higher-is-better within sector and rebalance date. Missing sectors use an
`Unknown` bucket. Quality requires 3 of 5 inputs and assigns neutral 0.5 percentiles only to its
remaining missing inputs. QVM additionally requires FCF yield and momentum.

## Methodology

- Calendar-quarter rebalances from 2017-03-31, the first quarter end with 12-1 momentum on
  Alpaca SIP history (which begins in 2016).
- Latest feature row per CIK with `filing_date <= rebalance_date`, no more than 180 days stale.
- Latest company close no more than 7 calendar days before rebalance.
- Market cap (`raw_close × common_shares_outstanding`) and FCF yield (`fcf_ttm / market_cap`)
  are recomputed from the raw close of the rebalance date and the latest known share count.
- Pre-score universe floors: `$5` raw close, `$300M` market cap, `$1M` 63-session median raw
  dollar volume, all on the rebalance date's raw basis. Adjusted history embeds later splits
  (on 2017-03-31 NVDA was `$2.68` adjusted vs. `$108.93` raw), which would wrongly exclude
  names and inflate FCF yield for later winners.
- Forward price returns at 3, 6, and 12 months use the last close within 7 calendar days before
  each target date. Missing/stale exits remain null and contribute to missing-return diagnostics.
- Prices come from canonical `daily_prices.parquet`, explicitly selected by source and adjustment
  before applying the strict primary-company filter. The notebook selects Alpaca SIP
  split- and dividend-adjusted closes (`alpaca_sip`/`all`), marked LIMITED retrospective
  research. Adjusted closes are used for forward returns, momentum and the panel `close` (entry
  price). `build_rebalance_panel` also takes `raw_company_daily_prices` (same source, raw basis,
  same date) for the price floor, market cap, FCF yield and liquidity floor (`raw_close`
  column); it is required when the selected basis is adjusted and raises `ValueError` otherwise.
- Benchmarks: equal-weight eligible universe and ticker `IVV` price return on the same selected
  source/basis. Other providers, secondary stocks, and adjusted/raw variants cannot fill gaps.
- Each panel row carries `lynch_category` / `lynch_reason` (fast grower, stalwart or
  unclassified; see [lynch-categories.md](../data-models/lynch-categories.md)), classified
  from the same bulk basics with the stalwart `$10B` size rule at the (raw-based) rebalance
  market cap.
  It is a reporting segment only; per-category evaluation is not built yet.
- Primary variant applies the Track B forensic veto; an unvetoed variant is diagnostic. A
  QVM-plus-MA200 diagnostic is reported separately. MA200 is not part of either score.
- Fixed subperiods: 2010-2014, 2015-2019, 2020-2021, and 2022-present. From the 2017 start,
  2010-2014 has no rows and 2015-2019 covers 2017-2019.
- Only the non-overlapping quarterly 3-month top-100 series is compounded for CAGR, volatility,
  Sharpe at a zero risk-free rate, and max drawdown.

The development window is 2017–2021. The holdout starts 2022-01-01 and ends at the latest
rebalance with a complete 12-month horizon. This split was set when the notebook moved from
Stooq to Alpaca SIP and has **not yet been reviewed by the user**. The notebook records the git
revision and the modification time of `daily_prices.parquet` as the data acquisition time.
Changing an input or weight after inspecting holdout results makes that holdout in-sample.

## Outputs

[`backtest_watchlist.ipynb`](../../notebooks/backtest_watchlist.ipynb) writes:

| Table | Contents |
|---|---|
| `strategy_scores.parquet` | Company/rebalance/strategy scores, eligibility, veto, sample label, and signal inputs. |
| `portfolio_returns.parquet` | Quarterly IC, quintile, top-100, benchmark, coverage, missing-return, and turnover diagnostics. |
| `evaluation.parquet` | Full-period and fixed-subperiod aggregates, paired QVM-minus-Quality comparisons, and non-overlapping 3-month portfolio statistics. |

Generated numerical results are intentionally not checked into documentation. They depend on the
local price history at run time and are produced locally by the notebook; the three parquet
tables are the authoritative run output.

`add_forward_returns(strategy_scores, daily_prices, *, source, adjustment,
horizons=(3, 6, 12), benchmark_ticker="IVV", maximum_price_age_days=7)` selects the exact
basis, rejects duplicate security/date rows, and filters primary company exits. Entry source/basis
metadata carried by `build_rebalance_panel` must agree. Missing benchmark history yields null
benchmark returns without multiplying score rows. Outputs retain source, adjustment, and
`analysis_status="LIMITED"`; the frozen scoring definitions are unchanged.

## Limitations

Every output row is labelled:

- `point_in_time_safe=false`
- `total_return=false`
- `survivorship_controlled=false`
- `restatement_controlled=false`

Alpaca rewrites adjusted history after splits and dividends, and the refresh replaces it; the
adjusted closes reflect dividends but are not validated as total returns, and delisting returns
are absent; the company universe is not
reconstructed historically (only current companies with fundamentals are priced); and the SEC
bulk panel can contain later restatements. Share counts come from the latest filing (period end), so a split between period end and the rebalance date can still misalign market cap. Results are comparative research only, not an investable performance claim.
