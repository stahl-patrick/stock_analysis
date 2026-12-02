# Market data

Daily OHLCV supports market screening and **LIMITED retrospective price research**.
Stooq adjustment semantics are not verified: the adapter records `unknown`, not raw or
split-adjusted. The latest archive and current company dimension are **not point-in-time
safe**, and there is no survivorship-free, total-return, or as-known-at-the-time claim.

## Acquisition

The refresh notebook supports two acquisition paths:

- Stooq is a manually acquired local bulk archive. It is the default analytical source for
  legacy local history, explicitly selected as `stooq` / `unknown`.
- Alpaca acquisition is optional and **disabled by default**. The notebook exposes tickers,
  initial start, completed end date, feed, timeout, retries, and raw/all requests. The default
  `iex` feed is single-exchange, not consolidated volume, and uses source `alpaca_iex`.
  A different feed must use a distinct source label; feeds must not be mixed under one identity.
- The separately downloaded SIP snapshot is under `data/raw/alpaca_sip/<snapshot>/`, with
  raw and all-adjusted parquet batches and `validation.json`. The preferred model uses
  the latest validated snapshot by its end date. Refreshing models does **not** download
  newer SIP observations; the optional `--alpaca` script flag fetches IEX, not SIP.

The Stooq source archive is `d_us_txt.zip` from Stooq's historical-data page, downloaded
manually (Stooq requires interactive browser verification) into `data/raw/stooq/`. That path is
latest-only, local, and gitignored.

## Canonical daily prices

The refresh notebook publishes `data/modelled/market_data/daily_prices.parquet`: one daily
table containing source observations, mapping metadata, and rolling features. Identity is
**`(ticker, trade_date, source, adjustment)`**, not company/date or ticker/date alone.
Raw, adjusted, and different-provider observations coexist without overwriting one another.
Existing local parquet files are not automatically migrated by a code change; legacy files
without `adjustment` are rejected by the refresh notebook until explicitly migrated.

| Attribute | Description |
|---|---|
| `ticker` | Uppercase security ticker symbol (e.g. `AAPL`, `GOOGL`, `SPY`). |
| `trade_date` | Native `pl.Date` / Parquet date, displayed as `YYYY-MM-DD`. |
| `open`, `high`, `low`, `close` | Daily OHLC values from the source provider. |
| `volume` | Daily share volume. |
| `source` | Provider/series origin, e.g. `stooq`, `alpaca`, or feed-specific `alpaca_iex`. |
| `adjustment` | Exact basis: `raw`, `all`, `unknown`; explicit `split`, `dividend`, and `spin-off` labels are also retained. Alpaca helper requests raw/all. |
| `is_adjusted` | Nullable bool: false for raw, true for a known adjusted basis, null for unknown. |
| `instrument_type` | `STOCK`, `ETF`, or `UNKNOWN` when classification evidence is absent. Never inferred from CIK alone. |
| `cik` | Optional 10-digit SEC CIK mapped to this ticker (`null` for ETFs or unmapped securities). |
| `is_primary_series` | `true` for the single primary mapped stock series for a given CIK; `false` for secondary share classes or non-stock securities. |
| `company_ticker`, `mapping_status` | Matched SEC ticker and bridge outcome; unmapped and non-stock observations remain in the table. |
| `primary_selection_reason` | `company_primary_ticker` or `highest_trailing_252d_dollar_volume` on the selected primary ticker; null otherwise. |
| `exchange`, `stooq_symbol` | Optional compatibility/source metadata; neutral consumers do not require a Stooq symbol. |

### Build and select

`build_daily_prices(daily_bars, companies, securities=None)` annotates normalized bars without
dropping ETFs, unmapped stocks, or secondary classes. An optional ticker-grain `securities`
frame supplies missing `exchange` and `instrument_type`; conflicting reference metadata is
rejected. Missing classification stays `UNKNOWN` and cannot enter company analysis.
The builder rejects duplicate or null observation keys and rebuilds company annotations.

Primary selection reuses the existing deterministic rule:

1. the first ticker in the companies dimension, when mapped;
2. otherwise the highest trailing-252-row dollar volume;
3. lexical ticker as the deterministic final tie-break (equivalent to the old `.US` suffix rule).

For liquidity ranking, one complete source/basis per ticker is selected lexically; daily prices
are not spliced between providers. Liquidity is the sum of the last 252 observed dollar-volume
rows. Primary ticker annotations apply across all retained provider/basis observations.
This uses the **current** company ticker order and end-of-history liquidity: it is retrospective
and can change when history or sources change. It is not historical security-master evidence.

Analytical provider/basis selection is separate and mandatory:

```python
selected = select_daily_price_series(daily_prices, source="stooq", adjustment="unknown")
company_prices = filter_company_daily_prices(selected)
```

`select_daily_price_series(prices, source, adjustment)` requires an exact available basis and
rejects duplicate ticker/date rows. It never fills gaps from another source or basis.
The strict company filter requires classification, primary flag, CIK, and date; it excludes
null CIKs/non-primary/non-stock rows and rejects duplicate CIK/date rows. A primary flag alone
is insufficient when source observations coexist. Benchmark lookup uses ticker `IVV` from the
same selected basis, not a Stooq-native symbol.

The current market-model and watchlist refresh instead publishes
`selected_company_prices.parquet`: for each existing classified primary stock,
SIP raw bars are preferred, with Stooq/unknown retained only before that company's
first SIP bar, or for the whole history if it has no SIP. Missing dates after SIP
begins are not filled from Stooq. SIP is joined using the existing primary-company
mapping and punctuation-normalized ticker; unmapped or unclassified securities are
not promoted to stocks. The source and adjustment remain visible on every row.
The transition is not guaranteed to be price-compatible and should not be treated as
a continuous, consistently adjusted return series.

SIP close and liquidity use raw bars; SIP moving average and momentum use the separately
computed all-adjusted series on the same date. `technical_adjustment` records this
distinction. If any adjusted close in a ticker's SIP history is null, non-finite, or
non-positive, its SIP technical indicators are null rather than using invalid values.
The refresh rejects invalid raw closes among mapped SIP symbols before publishing.
Stooq indicators remain based on its unknown adjustment. Rolling windows are computed
within each source and basis, never across the boundary.

The old `build_company_daily_prices` remains an in-memory compatibility/selection helper;
neither its output nor a second full daily-feature table is written by the active notebook.

### Rolling features and publication

`add_daily_market_features(daily_prices)` sorts and partitions strictly by
`(ticker, source, adjustment)` and rejects duplicate series/date rows. All input rows survive.
Windows count observed rows, not a validated exchange calendar; they do not establish gapless
history or adjust raw prices for corporate actions.

| Column | Calculation |
|---|---|
| `dollar_volume` | `close * volume` |
| `median_dollar_volume_63d` | Rolling median of 63 observations; null before a complete window |
| `moving_average_200d` | Rolling mean of 200 closes; null before a complete window |
| `above_moving_average_200d` | Close above MA200; null without MA200 |
| `momentum_12_1_price_return` | `close.shift(21) / close.shift(252) - 1`; requires 253 observations |

The notebook stages extraction in a temporary directory, upserts observations using
`backfill_alpaca_daily_bars(..., new_rows=...)`, rebuilds annotations/features, validates the
selected company projection, then writes and atomically replaces the canonical parquet.
Incoming rows win on the exact observation key; other sources/bases remain. No active
`company_daily_prices.parquet` or `daily_market_features.parquet` writer remains.
Old files are not deleted by the notebook.

The offline migration requires exact legacy CIK and matched-ticker parity. It may populate
a missing `mapping_status` only when both legacy identifiers remain null and the rebuilt
status is `unmatched`, `ambiguous`, or `excluded_non_stock`. Existing statuses and assigned
company identities must match exactly. The manifest records `mapping_status_enriched_rows`;
this metadata enrichment never assigns a previously unmapped observation to a company.

Alpaca incremental requests use per-ticker/source/basis watermarks and a one-day overlap.
They do not repair internal gaps or refresh all historical corporate-action adjustments.
Besides bounded HTTP 429 retries, requests can be paced proactively with
`min_request_interval` (seconds, shared across calls in one process; default 0). The
watchlist script sets it from `--alpaca-requests-per-minute` (default 180; Alpaca's Basic
plan allows 200 historical calls per minute).

### Documented analytical exclusions

`select_daily_price_series` excludes Stooq `SNYR` via the source-specific
`STOOQ_ANALYTICAL_EXCLUSIONS` policy. The raw archive has zero OHLC on 2021-12-10,
2021-12-14, and 2021-12-16; these closes produce infinite momentum on 2025-09-12,
2025-09-15, and 2025-09-16. Sparse history makes 252 observations span years.
Source rows remain unchanged for audit. This exclusion does not cover Alpaca SNYR,
other symbols, or consumers bypassing this selector. Whole-file validation still reports
retained source defects.

The spot checks below do not certify an Alpaca series as a repair for an unreliable Stooq
series. The preferred model's SIP selection is a separate source choice, not a third-party
validation of historical prices. Yahoo is validation-only, not a persisted modelled source.
Missing history or a provider error is not a pass; source boundaries remain visible and
rolling features never combine the feeds.

Third-provider spot checks on 2026-09-13 used Alpaca SIP `all` and Yahoo adjusted
closes, with evidence in `temp/provider-comparison.json` (diagnostic only):

| Window | Result |
|---|---|
| SNYR, 2021-12-09 through 2021-12-17 | Alpaca returned no bars; Yahoo rejected the range and reports history starting in October 2024. No independently verified replacement for the zero-price dates. |
| SNYR, 2025-09-11 through 2025-09-17 | OHLC agrees within floating-point precision on September 12, 15, 16, and 17. September 11 close differs: Alpaca 2.15 versus Yahoo 2.19 (1.83%). The whole series is not approved by this sample. |
| IVV, 2025-09-11 through 2025-09-17 | Five adjusted-close comparisons differ by less than 0.001%; a control sample, not full-history certification. |
| DRH, 2012-05-07 and 2012-05-08 | Yahoo has valid OHLC, but Alpaca returned no bars. No Alpaca replacement is available for these checked legacy anomalies. |

Of the 106 invalid Stooq OHLC observations, 103 predate 2016; the remaining three
are SNYR's December 2021 zero-price rows. These spot checks do not certify all affected
symbols or resolve adjustment semantics. No modelled price observations were replaced.

## Security bridge

### Run-only exclusion of affected symbols

For run `20260913-exclude-affected-symbols`, the user approved excluding all 49 symbols
with the 106 verified source OHLC anomalies until the full pattern is verified and repaired.
Unlike the general Stooq/SNYR selector rule, this run removes **all dates and provider
variants** for each affected symbol. It does not remove isolated days or reselect secondary
tickers as company primaries. Features on retained symbols remain unchanged because daily
windows are isolated by ticker/source/adjustment.

Excluded symbols (36 stocks including SNYR, 13 ETFs):

```text
AGIG ARE AVB BEN BXMT CCJ CMT CRT CWI DDS DE DRH EFV ENSG EPR EPR_C
EVX FITB GVA HST HUM ILTB ITM IWV KRC KRO LECO LII MLN NHI NUE PCG
PSEC RWX SLG SMB SNYR SPAB SPMB SPTI SPTL STAG SUI TOVX TRP TWO
UMH USB WCN
```

The initial gate then identified orphaned secondary histories: DDT (CIK 0000028917,
4,031 rows) and TWOD (CIK 0001465740, 46 rows), whose primaries DDS and TWO were
excluded above. The user separately approved excluding both residual series for this run,
without promoting them to replacements. These are dependency exclusions, not newly
identified OHLC defects. The final filter therefore excludes **51 symbols / 291,601 rows**,
retaining **27,681,216 rows / 13,262 symbols**. The manifest distinguishes the 49 source
anomaly exclusions from the two residual-series exclusions. The follow-up script is
`temp/exclude_residual_secondary_series.py`; it compares schema, row count, and two
row-hash sums against the canonical retained projection before publication.

The run-specific `daily_prices.parquet`, exclusion dates/counts/reason, exact input paths,
and validation report live under
`data/modelled/backtest/runs/20260913-exclude-affected-symbols/`. Preparation is performed
by `temp/prepare_excluded_symbol_run.py`, whose exclusion block records the reason in code.
Canonical prices, fundamentals, raw archives, and the original full-data validation remain
unchanged. Consumers must use the run manifest's inputs and rebuild their joins; existing
market/watchlist/backtest outputs are not certified for this filtered universe. A company
without eligible retained prices cannot enter a price-based portfolio.

This is a retrospective data-quality selection, not a historically known universe. Report
this exclusion bias with results. No permanent provider repair or blanket symbol ban is implied.

`build_stooq_security_bridge()` maps Stooq stocks to SEC companies using ticker and exchange
compatibility while preserving both native identifiers. Mapping status is one of
`matched_exact`, `matched_ticker_only`, `unmatched`, `ambiguous`, or `excluded_non_stock`.
Ambiguous mappings do not receive a CIK. ETFs remain in daily market data but are excluded from
company/fundamental integration by default.

## `market_features`

`align_market_features_to_fundamentals()` selects the latest company trading row on or before each
SEC row's `filing_date`, grouped by CIK. It never aligns on `period_end` or require a secondary
filing ticker to match the selected primary market series. The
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
| `ticker`, `source`, `adjustment` | Selected security/provider/basis provenance. |
| `technical_adjustment` | Adjustment basis used for trend and momentum, or null if unavailable or invalid. |
| `market_data_point_in_time_safe` | Always `false` for this retrospective implementation. |

The filing-date join prevents simple report-date lookahead, but does not make latest-only
source history point-in-time safe. Alignment rejects duplicates and mixed provider/basis inputs.

## Latest market snapshot

`data/modelled/market_features/latest.parquet` contains one row per mapped CIK for current
screening. It combines the latest selected trading row with the latest reported
`common_shares_outstanding` and `fcf_ttm`. The watchlist uses this table, not the historical
filing-date-aligned fact, so price and liquidity filters reflect the selected current snapshot.
`market_cap_shares_date` makes the age of the reported share count explicit.
`market_data_reference_date` is the latest available SIP raw or selected Stooq date;
`market_data_is_stale` is true when the company's price predates it, and null when the
company has no price. This is relative freshness only: if the entire dataset is old,
the flag alone does not detect it. Market capitalization uses raw SIP close and the
latest reported share count; splits between those dates or multiple share classes can
make the estimate inaccurate.

## Power BI

The semantic model imports daily OHLCV, security identifiers, and provenance from
`selected_company_prices.parquet` as **Stock Quotations**. It rejects empty inputs and duplicate company/date
or ticker/date keys. Existing measures and report bindings are preserved. It is related to `Company[CIK]` and
`Date[Date]` through `trade_date`. The market-feature parquet outputs remain available to
notebooks but are not imported into the five-table semantic model.

Filing comparison measures dynamically select the prior close, exact filing-day close, and
next-session close from Stock Quotations for one Basic Metrics row. They expose actual trading
dates and reject stale/missing observations rather than substituting a zero return. See
[semantic-model.md](semantic-model.md) for the date-window definition and disclosure caveats.
