# Market data

Stooq delayed US daily bulk data supplies current split-adjusted OHLCV history for market
screening and retrospective analysis. The project retains only the latest archive and adjusted
series, so this model is **not point-in-time safe** and must not be used to claim a
survivorship-free or as-known-at-the-time backtest.

## Acquisition

The source archive is `d_us_txt.zip` from Stooq's historical-data page. Stooq may require
interactive browser verification. `get_stooq_bulk_archive()` attempts an ordinary documented
download only; when verification content is returned, the operator downloads the ZIP in a
browser and passes its local path. The project does not bypass access controls.

`data/raw/stooq/d_us_txt.zip` and its manifest are latest-only, local, and gitignored. The
manifest records acquisition time, source, byte size, and SHA-256.

## `daily_prices`

Written to `data/modelled/market_data/daily_prices.parquet` by
`extract_stooq_daily_prices()`. One row per Stooq security and trading date.

| Attribute | Description |
|---|---|
| `stooq_symbol` | Native Stooq identifier including `.US`; never overwritten. |
| `ticker` | Uppercase Stooq ticker without `.US`. |
| `trade_date` | Daily bar date. |
| `exchange` | `NASDAQ`, `NYSE`, or `NYSE_AMERICAN`, derived from the archive path. |
| `instrument_type` | `STOCK` or `ETF`, derived from the archive path. |
| `open`, `high`, `low`, `close` | Stooq daily prices. Treat as split-adjusted only after the real-archive verification check. |
| `volume` | Daily share volume. |
| `provider` | `STOOQ`. |
| `source_acquired_at` | Acquisition time of the latest source archive. It is provenance, not historical observation-versioning. |

Invalid rows are counted in the extraction summary. Conflicting duplicate bars and duplicate
symbol files are not resolved silently.

## `daily_market_features`

Written to `data/modelled/market_data/daily_market_features.parquet`. It contains
`daily_prices` plus:

| Attribute | Calculation |
|---|---|
| `dollar_volume` | `close * volume`. |
| `median_dollar_volume_63d` | Rolling median over 63 trading rows; null before a complete window. |
| `moving_average_200d` | Rolling mean of close over 200 trading rows. |
| `above_moving_average_200d` | `close > moving_average_200d`; null before 200 rows. |
| `momentum_12_1_price_return` | `close[t-21] / close[t-252] - 1`; price return excluding the most recent 21 trading rows. |

Momentum is a price return, not a dividend-reinvested total return.

## Security bridge

`build_stooq_security_bridge()` maps Stooq stocks to SEC companies using ticker and exchange
compatibility while preserving both native identifiers. Mapping status is one of
`matched_exact`, `matched_ticker_only`, `unmatched`, `ambiguous`, or `excluded_non_stock`.
Ambiguous mappings do not receive a CIK. ETFs remain in daily market data but are excluded from
company/fundamental integration by default.

## `market_features`

`align_market_features_to_fundamentals()` selects the latest trading row on or before each SEC
row's `filing_date`, grouped by CIK and company ticker. It never aligns on `period_end`. The
notebook persists the selected columns as a separate fact table at
`data/modelled/market_features/bulk_features.parquet`, keyed on `(cik, period_end)`.

| Attribute | Description |
|---|---|
| `trade_date`, `close` | Market bar used for the filing row. |
| `market_cap` | `close * common_shares_outstanding`. |
| `market_cap_shares_date` | Fundamental `period_end` of the reported share count used in the estimate. |
| `fcf_yield` | `fcf_ttm / market_cap`; null when market cap is unavailable or non-positive. |
| `median_dollar_volume_63d` | Liquidity input at the aligned market date. |
| `moving_average_200d`, `above_moving_average_200d` | Trend input at the aligned market date. |
| `momentum_12_1_price_return` | Momentum input at the aligned market date. |
| `market_data_point_in_time_safe` | Always `false` for the latest-only Stooq implementation. |

The filing-date join prevents simple report-date lookahead, but it does not make the latest-only
adjusted source point-in-time safe.

## Latest market snapshot

`data/modelled/market_features/latest.parquet` contains one row per mapped CIK for current
screening. It combines the latest Stooq trading row with the latest reported
`common_shares_outstanding` and `fcf_ttm`. The watchlist uses this table, not the historical
filing-date-aligned fact, so price and liquidity filters reflect the current Stooq snapshot.
`market_cap_shares_date` makes the age of the reported share count explicit.
