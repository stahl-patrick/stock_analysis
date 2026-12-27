# Market data

Daily OHLCV supports market screening and **LIMITED retrospective price research**.
The regular source is Alpaca's **SIP** feed (consolidated volume from all US exchanges) for
the primary ticker of every company with fundamentals, from 2016. Optional Stooq history
before 2016 can be added ad hoc; its adjustment semantics are not verified and it is
recorded as `unknown`. The universe is today's company dimension: the regular SIP refresh is **not
point-in-time safe** or survivorship-free. Total returns from raw closes and corporate
actions are a separate model ([corporate-actions.md](corporate-actions.md)), and dated
ticker intervals plus raw-bar backfill for delisted/renamed securities live in
[security-master.md](security-master.md).

## Acquisition

### Alpaca SIP (regular)

`scripts/refresh_watchlist.py --alpaca` (also `run_schedule.py --alpaca`) builds the price
universe, fetches SIP bars into the canonical table and rebuilds the market models. It
requires `ALPACA_API_KEY_ID` and `ALPACA_API_SECRET_KEY`.

`build_alpaca_price_universe(companies, ciks)` returns one Alpaca symbol per company:

- the company's first SEC ticker, for CIKs present in bulk `basics` (companies with
  fundamentals);
- converted from SEC's share-class form `BRK-B` to Alpaca's `BRK.B`;
- skipped when that listing's exchange is `OTC`, which SIP does not cover;
- symbols claimed by two companies are dropped, as they cannot be attributed;
- plus the benchmark ETF `IVV` and the regional index ETFs `EFA`, `VGK`, `EZU` (developed
  ex-US, Europe, Eurozone), `EWJ`, `EWY`, `EWT` (Japan, South Korea, Taiwan), and `EEM`,
  `FXI`, `EWZ`, `INDA` (emerging markets, China, Brazil, India), listed in
  `BENCHMARK_TICKERS`. They have no CIK and are not primary series; the regional ETFs support
  cross-market regime research such as global regime breadth.

`fetch_alpaca_daily_bars(...)` calls the multi-symbol bars endpoint (`feed=sip`, daily
timeframe, `adjustment` `raw` or `all`) in batches of 100 symbols and reads all pages. The
end date must be a completed America/New_York day; the scripts use yesterday. Because
Alpaca's free plan rejects SIP queries within the last 15 minutes (HTTP 403), SIP `end`
timestamps are clamped to at least 16 minutes before now (still well after US extended-hours
close for any completed NY day). A symbol
Alpaca rejects (HTTP 400/422) fails its whole batch, so the batch is split until the symbol
is isolated and skipped with a warning; a symbol without bars returns none. HTTP 429 is
retried a bounded number of times (each delay at most 30 seconds). Requests are also paced
proactively with `min_request_interval`, shared across calls in one process; the scripts set
it from `--alpaca-requests-per-minute` (default 180; Alpaca's Basic plan allows 200
historical calls per minute). Credentials are never logged. Feeds are never substituted:
SIP rows use source `alpaca_sip`, with adjustment `raw` (unadjusted) or `all` (split- and
dividend-adjusted).

Terminal Alpaca HTTP errors include the endpoint, feed, adjustment, requested dates, symbol
count and pagination state, plus the provider's JSON error message and numeric code when
available. Credentials, page tokens and full request URLs are redacted; non-JSON and oversized
responses are not logged. Rate-limit retries are logged with their delay. The same request
diagnostics apply to corporate actions.

`backfill_alpaca_daily_bars(...)` is incremental per ticker, source and basis: each ticker
is fetched from its own latest stored bar (a one-day overlap), and tickers sharing a start
date are fetched together. Tickers without history start at `start_date`: 2016-01-01, the
start of Alpaca's SIP history, unless `--price-start` sets another date. Alpaca rewrites
adjusted history after each split or dividend, so when an `all` overlap-day close differs
from the stored one, that ticker's adjusted history is refetched from its first stored date
and replaced, keeping one adjustment basis. Raw bars are not refetched. Internal gaps are not
repaired. Incoming rows win on the exact observation key.

`refresh_alpaca_daily_prices(daily_prices_path, universe, start_date=..., end_date=...)`
processes the universe in groups of 300 tickers: fetch raw and `all` bars, annotate them from
the universe (`cik`, `company_ticker`, `instrument_type`, `mapping_status`,
`is_primary_series`, `primary_selection_reason`), compute rolling features and write a part
file. In a measured test a single pass over the full history (~19 million rows) peaked at
5.4 GiB of memory versus 1.9 GiB in groups, with identical results; features are computed
per series, so grouping does not change them. The refresh keeps rows of other sources
(ad-hoc Stooq) and SIP rows of tickers no longer in the universe (no longer updated, and
marked `is_primary_series = false`), and drops rows of the retired provisional `alpaca_iex` source. `daily_prices.parquet` is replaced
only after every group succeeds. The returned summary lists rows, tickers and date range per
basis, and universe tickers without bars.

### Stooq history (ad hoc)

`scripts/backfill_stooq_history.py` adds history from before Alpaca's SIP coverage. It is
not part of the schedule. Download `d_us_txt.zip` manually from Stooq's historical-data page
(Stooq requires interactive browser verification) to `data/raw/stooq/d_us_txt.zip`
(gitignored), or pass `--archive`:

```bash
.venv/bin/python scripts/backfill_stooq_history.py --archive data/raw/stooq/d_us_txt.zip
```

`extract_stooq_daily_prices(archive, output, start_date=..., end_date=...)` reads the US
daily members of the archive, converting each member to typed columns as it is read and
keeping only the date window (default 2007-01-01 to 2015-12-31, `--start`/`--end`). Rows are
then limited to the SEC tickers of companies with fundamentals plus the `BENCHMARK_TICKERS`
ETFs before mapping;
this gives the same result as mapping the whole archive with far less memory (measured peak
3.6 GiB versus 9.3 GiB unfiltered). `build_daily_prices` maps them through the Stooq security
bridge, and the script keeps the primary stock series of companies with fundamentals plus
the benchmark ETFs, computes rolling features and stores them as source `stooq`, adjustment
`unknown`, replacing all earlier Stooq rows in `daily_prices.parquet`. On the 2026-09-04
archive this produced 2,410,294 rows for 1,304 companies. Market models use these rows only
before a company's first SIP bar.

`--benchmarks-only` replaces only the Stooq rows of the benchmark ETFs and keeps the existing
Stooq stock history, e.g. after adding a ticker to `BENCHMARK_TICKERS`:

```bash
.venv/bin/python scripts/backfill_stooq_history.py --archive data/raw/stooq/d_us_txt.zip --benchmarks-only
```

On the 2026-09-04 archive it added 2007-01-03 to 2015-12-31 history for the 10 regional ETFs
(`INDA` from its 2012-05-30 launch), 23,532 rows including `IVV`.

## Canonical daily prices

`data/modelled/market_data/daily_prices.parquet` is one daily table containing source
observations, mapping metadata, and rolling features. Identity is
**`(ticker, trade_date, source, adjustment)`**, not company/date or ticker/date alone.
Raw, adjusted, and different-provider observations coexist without overwriting one another.
Existing local parquet files are not automatically migrated by a code change; see
[market-data-migration.md](market-data-migration.md) for the one-off legacy migration.

Rows are written ordered by `cik`, `ticker`, `adjustment`, `trade_date` (rows without a `cik`,
such as `IVV`, last) in row groups of 100,000 rows, so a scan filtered to one company reads only
one or two row groups (the dashboard's company page). The SIP refresh and the Stooq backfill
sort CIK ranges one at a time
([write_daily_prices.py](../../src/stock_analysis/market_data/write_daily_prices.py)): a single
sort of the ~16M-row table peaks at ~7.5 GB, the ranged write at ~0.9 GB. Do not rely on the
order for correctness; sort explicitly where order matters.

| Attribute | Description |
|---|---|
| `ticker` | Uppercase security ticker symbol in the provider's form (e.g. `AAPL`, `BRK.B`, `IVV`). |
| `trade_date` | Native `pl.Date` / Parquet date, displayed as `YYYY-MM-DD`. |
| `open`, `high`, `low`, `close` | Daily OHLC values from the source provider. |
| `volume` | Daily share volume. |
| `source` | Provider/series origin: `alpaca_sip` (regular) or `stooq` (ad-hoc history). |
| `adjustment` | Exact basis: `raw`, `all`, `unknown`; explicit `split`, `dividend`, and `spin-off` labels are also accepted. SIP rows are `raw` or `all`; Stooq rows are `unknown`. |
| `is_adjusted` | Nullable bool: false for raw, true for a known adjusted basis, null for unknown. |
| `instrument_type` | `STOCK`, `ETF`, or `UNKNOWN` when classification evidence is absent. SIP rows take it from the price universe; Stooq rows from the archive. Never inferred from CIK alone. |
| `cik` | Optional 10-digit SEC CIK mapped to this ticker (`null` for ETFs or unmapped securities). |
| `is_primary_series` | `true` for the single primary mapped stock series for a given CIK; `false` for secondary share classes or non-stock securities. |
| `company_ticker`, `mapping_status` | Matched SEC ticker (SEC form, e.g. `BRK-B`) and mapping outcome. SIP stock rows are `matched_exact`, the benchmark `excluded_non_stock`. |
| `primary_selection_reason` | `company_primary_ticker` or `highest_trailing_252d_dollar_volume` on the selected primary ticker; null otherwise. |
| `exchange`, `stooq_symbol` | Stooq source metadata; null on SIP rows. |

### Build and select

SIP rows are annotated directly from the price universe: every universe stock is its
company's primary series (`company_primary_ticker`). SIP rows of tickers that have left the
universe (for example after a ticker change) keep their history and CIK but are no longer a
primary series, so the market models use only the company's current ticker.

`build_daily_prices(daily_bars, companies, securities=None)` annotates Stooq bars without
dropping ETFs, unmapped stocks, or secondary classes. An optional ticker-grain `securities`
frame supplies missing `exchange` and `instrument_type`; conflicting reference metadata is
rejected. Missing classification stays `UNKNOWN` and cannot enter company analysis.
The builder rejects duplicate or null observation keys and rebuilds company annotations.
Its primary selection rule is:

1. the first ticker in the companies dimension, when mapped;
2. otherwise the highest trailing-252-row dollar volume;
3. lexical ticker as the deterministic final tie-break.

For liquidity ranking, one complete source/basis per ticker is selected lexically; daily prices
are not spliced between providers. Liquidity is the sum of the last 252 observed dollar-volume
rows. This uses the **current** company ticker order and end-of-history liquidity: it is
retrospective and can change when history or sources change. It is not historical
security-master evidence. `build_company_daily_prices` remains the ranking helper used by
`build_daily_prices`; no company-only daily table is written.

Analytical provider/basis selection for research is explicit:

```python
selected = select_daily_price_series(daily_prices, source="alpaca_sip", adjustment="all")
company_prices = filter_company_daily_prices(selected)
```

`select_daily_price_series(prices, source, adjustment)` requires an exact available basis and
rejects duplicate ticker/date rows. It never fills gaps from another source or basis.
The strict company filter requires classification, primary flag, CIK, and date; it excludes
null CIKs/non-primary/non-stock rows and rejects duplicate CIK/date rows. A primary flag alone
is insufficient when source observations coexist. Benchmark lookup uses ticker `IVV` from the
same selected basis.

### Selected company prices

`refresh_market_models(project_root)` (run by `refresh_watchlist.py --alpaca` or
`--refresh-market`) publishes `data/modelled/market_data/selected_company_prices.parquet`,
one price history per company:

- SIP primary stock rows: OHLCV, close and liquidity from the `raw` bars; MA200 and
  momentum from the `all`-adjusted series on the same ticker and date.
- Stooq primary stock rows only for dates before the company's first SIP bar, or for its
  whole history if it has no SIP bars. Missing dates after SIP begins are not filled from
  Stooq.

To bound memory, selection runs in groups of 500 companies, the filing-date alignment streams
only prices within 10 days before a filing (a semi-join on company and calendar date), and
the latest snapshot takes each company's last SIP row with a streamed aggregation. On the full
SIP history this build peaks at ~1.3 GiB (selecting all companies at once needed ~3.8 GiB);
the output is identical.

The source and adjustment remain visible on every row; `technical_adjustment` records the
basis of the moving average and momentum (`all` for SIP, `unknown` for Stooq). If any
adjusted close in a ticker's SIP history is null, non-finite, or non-positive, its SIP
technical indicators and `technical_adjustment` are null rather than using invalid values.
The refresh rejects invalid raw SIP closes, more than one SIP ticker per company, and
duplicate company/date or ticker/date rows before publishing. Rolling windows are computed
within each source and basis, never across the boundary, and the transition from Stooq to
SIP is not price-compatible: do not treat it as a continuous, consistently adjusted series.

### Rolling features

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

SIP features are computed per refresh group over each ticker's full stored history; Stooq
features over the backfill window. Both writers stage their output in a temporary directory
next to the canonical file and replace it atomically. No `company_daily_prices.parquet` or
`daily_market_features.parquet` writer remains.

### Documented analytical exclusions

`select_daily_price_series` and the selected company prices exclude Stooq `SNYR` via the
source-specific `STOOQ_ANALYTICAL_EXCLUSIONS` policy. The raw archive has zero OHLC on
2021-12-10, 2021-12-14, and 2021-12-16; these closes produce infinite momentum on
2025-09-12, 2025-09-15, and 2025-09-16. Sparse history makes 252 observations span years.
Source rows remain unchanged for audit. This exclusion does not cover Alpaca SNYR, other
symbols, or consumers bypassing these selectors.

Third-provider spot checks on 2026-09-13 compared Stooq anomalies with Alpaca SIP `all` and
Yahoo adjusted closes, with evidence in `temp/provider-comparison.json` (diagnostic only).
They do not certify an Alpaca series as a repair for an unreliable Stooq series. Yahoo is
validation-only, not a persisted source. Missing history or a provider error is not a pass.

| Window | Result |
|---|---|
| SNYR, 2021-12-09 through 2021-12-17 | Alpaca returned no bars; Yahoo rejected the range and reports history starting in October 2024. No independently verified replacement for the zero-price dates. |
| SNYR, 2025-09-11 through 2025-09-17 | OHLC agrees within floating-point precision on September 12, 15, 16, and 17. September 11 close differs: Alpaca 2.15 versus Yahoo 2.19 (1.83%). The whole series is not approved by this sample. |
| IVV, 2025-09-11 through 2025-09-17 | Five adjusted-close comparisons differ by less than 0.001%; a control sample, not full-history certification. |
| DRH, 2012-05-07 and 2012-05-08 | Yahoo has valid OHLC, but Alpaca returned no bars. No Alpaca replacement is available for these checked legacy anomalies. |

Of the 106 invalid Stooq OHLC observations found in the full archive, 103 predate 2016; the
remaining three are SNYR's December 2021 zero-price rows. These spot checks do not certify
all affected symbols or resolve adjustment semantics.

**Retired:** the run `data/modelled/backtest/runs/20260913-exclude-affected-symbols/`
excluded the 49 symbols with those anomalies plus the orphaned secondary series DDT and
TWOD (51 symbols, 291,601 rows) from the full Stooq history for the planned monthly
backtest. It was built on Stooq prices and is obsolete now that Alpaca SIP is the price
source; it is not maintained, and new analysis should not use its inputs. Its manifest
and validation report remain on disk as a record.

## Security bridge

`build_stooq_security_bridge()` maps Stooq stocks to SEC companies using ticker and exchange
compatibility while preserving both native identifiers. It is used for the Stooq backfill.
Mapping status is one of `matched_exact`, `matched_ticker_only`, `unmatched`, `ambiguous`,
or `excluded_non_stock`. Ambiguous mappings do not receive a CIK. ETFs remain in daily market
data but are excluded from company/fundamental integration by default.

## `market_features`

`align_market_features_to_fundamentals()` selects the latest company trading row on or before each
SEC row's `filing_date`, grouped by CIK. It never aligns on `period_end` or require a secondary
filing ticker to match the selected primary market series. `refresh_market_models`
aligns the selected company prices (SIP and earlier Stooq rows) to every company with
fundamentals and persists the selected columns as a separate fact table at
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
source history point-in-time safe. Alignment rejects duplicate company/date rows, and mixed
provider/basis inputs unless `allow_mixed_series=True`, which the market-model refresh uses
for the SIP/Stooq selection. The refresh passes `maximum_price_age_days=10`: a filing whose
latest price on or before its filing date is more than 10 calendar days older gets no market
values, so a company whose prices end (for example one with Stooq history only, ending 2015)
is not valued at a stale close.

## Latest market snapshot

`data/modelled/market_features/latest.parquet` contains one row per company with
fundamentals for current screening. It uses **SIP rows only**: Stooq history ends at its
archive window, so a company with only Stooq history has no current price. It combines the
latest SIP trading row with the latest reported
`common_shares_outstanding` and `fcf_ttm`. The watchlist uses this table, not the historical
filing-date-aligned fact, so price and liquidity filters reflect the selected current snapshot.
`market_cap_shares_date` makes the age of the reported share count explicit.
`market_data_reference_date` is the latest date among the selected prices and SIP raw bars
(normally the latest SIP bar); `market_data_is_stale` is true when the company's price predates it, and null when the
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
