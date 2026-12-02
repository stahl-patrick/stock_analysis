# `watchlist`

The live monitoring set produced from the latest bulk quality facts, Track B red flags, current
market snapshot, and companies dimension. It is written by
[`build_watchlist()`](../../src/stock_analysis/watchlist/build_watchlist.py) through
[`build_watchlist.ipynb`](../../notebooks/build_watchlist.ipynb) to
`data/modelled/watchlist/watchlist.parquet`.

The grain is **one row per `(strategy, cik)`**. The notebook publishes up to 100 eligible,
non-vetoed companies for each fixed strategy. Ownership refresh deduplicates CIKs before fetching
filings, so a company selected by both strategies is processed once.

## Fixed strategies

All inputs are ranked within sector on a common `strategy_date`; missing sector uses `Unknown`.
Ranks are higher-is-better percentiles. Score ties are resolved by CIK.

| Strategy | Definition | Eligibility |
|---|---|---|
| `quality` | Gross profitability 25%, FCF margin 25%, Piotroski F-score 20%, ROA TTM 20%, revenue acceleration 10%. | At least 3 of 5 inputs. Missing remaining inputs receive neutral percentile 0.5. |
| `qvm` | Quality block 50%, FCF yield 25%, 12-1 price momentum 25%. | Quality eligible and both value and momentum present. |

Track B remains outside both scores. Any applicable true red flag sets `forensic_veto=true` and
removes the company from the live output. MA200 is carried as context only and is not blended into
either score.

Before scoring, the current market snapshot must pass close at least `$5`, market cap at least
`$300M`, and trailing 63-session median dollar volume at least `$1M`.
Older prices remain eligible but are flagged relative to the newest available market date.
This does not detect an entirely outdated market dataset.

## Schema

| Attribute | Description |
|---|---|
| `strategy`, `cik` | Composite key: `quality` or `qvm`, plus company CIK. |
| `company_ticker`, `company_name`, `sector` | Display identity from the companies dimension. |
| `strategy_date` | Common date used for the sector cross-section. |
| `watchlist_score`, `score_rank` | Fixed strategy score and deterministic one-based rank within strategy. |
| `quality_score`, `value_score`, `momentum_score` | Strategy blocks; value and momentum are null for Quality. |
| `reason` | Per-signal rationale showing the leading Quality percentiles or all three QVM blocks. |
| `red_flags`, `red_flag_count`, `forensic_veto` | Active Track B flags. Published rows have no veto, but the fields preserve the rule explicitly. |
| `gross_profitability`, `fcf_margin`, `piotroski_f_score`, `roa_ttm`, `revenue_acceleration` | Raw Quality inputs. |
| `*_percentile` (`gross_profitability`, `fcf_margin`, `piotroski_f_score`, `roa_ttm`, `revenue_acceleration`, `fcf_yield`, `momentum_12_1_price_return`) | Sector/date percentile of each input as used in the score; `quality_score` is the weighted sum of the five Quality percentiles, and QVM's `value_score`/`momentum_score` equal the FCF-yield/momentum percentiles. A missing input carries the neutral 0.5 the score used — check the raw column for null. |
| `sector_peer_count` | Companies in the ranked sector/date cross-section for this strategy (after market filters, before eligibility and veto filtering), including the company itself. Small groups make percentiles uninformative. |
| `trade_date`, `close`, `market_cap`, `market_cap_shares_date`, `fcf_yield` | Current market/value context. |
| `source`, `adjustment`, `technical_adjustment` | Price and technical-indicator provenance. |
| `market_data_reference_date`, `market_data_is_stale` | Newest available market date and whether this company's price is older. |
| `median_dollar_volume_63d`, `moving_average_200d`, `above_moving_average_200d`, `momentum_12_1_price_return` | Liquidity, trend, and momentum context. |
| `asof_period_end`, `event_date` | Latest fiscal period and its filing date. |
| `flagged_at` | Date the notebook produced the dataset. |

These are comparative research scores, not validated investment recommendations. See
[`watchlist-backtest.md`](../strategies/watchlist-backtest.md) for the historical methodology and
bias limitations.
