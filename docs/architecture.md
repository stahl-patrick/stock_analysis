# Architecture

Local SEC filing analysis built on `edgartools`. Two parallel pipelines turn SEC data
into the same shape of output — a `basics` dataframe (vanilla extracted facts +
submission/period metadata) and a `features` dataframe (`basics` + derived metrics like
TTM, revenue trend, and rule of 40) — at two different scales:

- **Bulk**: every publicly-traded company at once, from SEC's bulk Company Facts snapshot.
- **Per submission**: one company/filing at a time, via `edgartools` `Filing` objects, with
  richer per-filing extraction (standardized concept mapping, fallback calculations).

The two flows use different data sources and different quarterization code, but converge
at the `basics` schema: both produce a `basics` frame with identical columns, which both
feed into the same `src/stock_analysis/features/` functions.

A third supporting flow fetches Alpaca SIP daily bars (raw and split/dividend-adjusted, from
2016) for the primary ticker of every company with fundamentals, plus optional ad-hoc Stooq
history before 2016, and computes rolling features within each ticker/provider/adjustment
series in one canonical daily table. The market models select one price history per company
and align the latest available trading row to each filing date; research consumers explicitly
select one provider and basis. See [market-data.md](data-models/market-data.md). The data
support current screening and explicitly bias-limited retrospective strategy comparison, not
point-in-time claims.

```mermaid
flowchart TD
    subgraph Bulk["Bulk flow (all in refresh_bulk_company_facts.ipynb)"]
        B1["edgar.storage.download_edgar_data()"] --> B2["~/data/edgar/companyfacts/CIK*.json"]
        B2 --> B3["extract_bulk_company_basics()<br/>quarterizes via edgar.ttm.TTMCalculator"]
        B3 --> B4["data/modelled/basics/bulk_company_basics.parquet"]
    end

    subgraph PerSub["Per-submission flow"]
        P1["get_submissions() / refresh_submission_index()"] --> P2["edgartools Filing objects"]
        P2 --> P3["extract_company_facts()<br/>one CompanyFacts row per submission"]
        P3 --> P4["data/parsed_submissions/&#123;TICKER&#125;/*.parquet"]
        P4 --> P5["basics_modelling.ipynb<br/>normalize_discrete_quarters() + add_time_intelligence()"]
        P5 --> P6["data/modelled/basics/basics.parquet"]
    end

    B4 --> Conv{{"same `basics` schema"}}
    P6 --> Conv

    Conv --> Feat["add_all_features() then split_feature_tables()"]

    Feat --> QF["data/modelled/quality_features/ (Track A)"]
    Feat --> RF["data/modelled/red_flags/ (Track B)"]
    Feat --> LC["data/modelled/lynch_categories/ (research segment)"]
    Dim["data/modelled/companies/ (dimension)"] -.->|join on cik| Conv
```

## Flows

### Bulk

| Step | Responsibility | Implementation | Status |
|---|---|---|---|
| 1. Edgar downloader | Refresh the full SEC bulk Company Facts (+ submissions, reference) snapshot into local Edgar storage (`~/data/edgar/companyfacts`, `.../submissions`, `.../reference`). | [refresh_bulk_company_facts.ipynb](../notebooks/refresh_bulk_company_facts.ipynb) → `edgar.storage.download_edgar_data()` | Implemented |
| 2. Bulk basics parser | Parse every `CIK*.json` Company Facts file directly (no `Filing`/XBRL objects), keep only publicly-traded companies (joined against `company_tickers.json`), quarterize flow metrics via `edgar.ttm.TTMCalculator`, align balance-sheet metrics to the same period ends, and resolve missing share counts from filing-matched DEI, a one-quarter carry-forward, then weighted-average diluted shares. Emits the **same `basics` schema** as the per-submission pipeline, including `shares_source`. | [extract_bulk_company_basics()](../src/stock_analysis/sec_filings/extract_bulk_company_basics.py) → [refresh_bulk_company_facts.ipynb](../notebooks/refresh_bulk_company_facts.ipynb) | Implemented |
| 3. Bulk feature modelling | Compute TTM, `revenue_trend_rolling_12_months`, `rule_of_40` per company/quarter. | Same [src/stock_analysis/features/](../src/stock_analysis/features/) functions the per-submission pipeline uses → [refresh_bulk_company_facts.ipynb](../notebooks/refresh_bulk_company_facts.ipynb) | Implemented (reused, not duplicated) |

**Current state vs. plan:** `refresh_bulk_company_facts.ipynb` now drives all three steps
end to end: refresh the snapshot, call `extract_bulk_company_basics()` (writing
`data/modelled/basics/bulk_company_basics.parquet`), then apply the same
`src/stock_analysis/features/` functions used by the per-submission pipeline and write the
split `data/modelled/{quality_features,red_flags,lynch_categories}/bulk_features.parquet`. This mirrors the per-submission pipeline's
split across notebooks, just combined into one notebook since the bulk basics/feature steps
have no per-filing decisions to make.

Bulk extraction accepts `workers` (default `1`, serial). The notebook exposes
`extraction_workers = 4` in its extraction parameter cell. With more than one worker,
spawned processes independently read and quarterize company JSON files; the parent
aggregates diagnostics and writes the existing single parquet in source-file order.
No network requests occur in these workers. Outputs, schema, and downstream readers
are unchanged; partitioned output is not required to parallelize extraction.
Increase workers conservatively: process startup, memory, and disk throughput can
limit gains. A local 200-file sample measured 3.26 seconds serial versus 2.94 seconds
with four workers (1.11x); full-snapshot speedup has not been measured.

Two caveats:

- A bulk basics row's `submission_number`/`form`/`filing_date`/`is_amendment` identify the
  filing that first made the period available, while its values are the latest reported
  (possibly restated) ones — see
  [bulk filing provenance](data-models/basics.md#bulk-filing-provenance).
- The underlying **quarterization algorithm** still differs from the per-submission
  pipeline's hand-rolled `normalize_discrete_quarters()` (bulk uses `edgar.ttm.TTMCalculator`,
  which classifies periods by actual duration in days instead of assuming 10-Q values are
  already discrete). Both are validated against the same independently-sourced MSFT figures
  and agree, but they are not (yet) the same code path.

### Per submission

| Step | Responsibility | Implementation | Notebooks |
|---|---|---|---|
| 1. Single submission in | Select one or more `Filing`s: latest, historical date range, or current/today's filings. Optionally refresh a company's submission index first so newly-filed forms are discoverable. | [get_submissions()](../src/stock_analysis/sec_filings/get_submissions.py), [refresh_submission_index()](../src/stock_analysis/sec_filings/refresh_submission_index.py), [configure_edgar_storage()](../src/stock_analysis/sec_filings/configure_edgar_storage.py) | [latest_company_facts.ipynb](../notebooks/latest_company_facts.ipynb), [historical_company_facts.ipynb](../notebooks/historical_company_facts.ipynb) |
| 2. Basics parser | Extract one `CompanyFacts` record per submission via standardized XBRL concept mapping (with fallback calculations), save one parquet per submission, then combine + normalize all of them into one `basics` frame. | [extract_company_facts()](../src/stock_analysis/sec_filings/extract_company_facts.py), [save_company_facts_parquet()](../src/stock_analysis/persistence/save_company_facts_parquet.py) → [basics_modelling.ipynb](../notebooks/basics_modelling.ipynb) | [basics_modelling.ipynb](../notebooks/basics_modelling.ipynb) |
| 3. Feature modelling | Load `basics`, apply feature functions (`DataFrame in -> DataFrame out`), drop rows with incomplete rolling history, persist. | [src/stock_analysis/features/](../src/stock_analysis/features/) | [feature_modelling.ipynb](../notebooks/feature_modelling.ipynb) |

## Notebook run order

Use the project `.venv` kernel (see [../README.md](../README.md)) and check each notebook's
parameter cell before running. SEC notebooks load `SEC_IDENTITY` from the process environment
or the repository's ignored `.env` file (the environment takes precedence). Add
`SEC_IDENTITY="Your Name you@example.com"` with your own contact details to `.env` (see
[`.env.example`](../.env.example)); do not overwrite an existing `.env`. `python-dotenv` is a
declared project dependency.
Complete each producing step successfully before starting its consumers;
existing parquet files and saved notebook outputs can belong to an older run.

### Bulk refresh track

1. In [refresh_bulk_company_facts.ipynb](../notebooks/refresh_bulk_company_facts.ipynb),
  run setup and the `download_edgar_data()` step to refresh the SEC snapshot. Pause
  before basics extraction. If the snapshot has already been refreshed, skip the download.
2. Run [full_company_info.ipynb](../notebooks/full_company_info.ipynb) to rebuild
  `data/modelled/companies/companies.parquet` from the refreshed local submissions.
  Keep `refresh_submissions=False` when reusing the bulk download.
3. Resume [refresh_bulk_company_facts.ipynb](../notebooks/refresh_bulk_company_facts.ipynb):
  extract bulk basics, then compute and persist quality features and red flags. Run
  setup again if the kernel was restarted, but do not repeat the download unnecessarily.
4. Run `.venv/bin/python scripts/refresh_watchlist.py --alpaca --skip-ownership --skip-events`
  to fetch Alpaca SIP prices and rebuild quarterly/latest market outputs using the refreshed
  company dimension and bulk fundamentals; it also republishes the watchlist
  (`--refresh-market` instead rebuilds the market outputs from existing prices without fetching).
  See [homelab-schedule.md](homelab-schedule.md); pre-2016 Stooq history is a separate
  ad-hoc step ([market-data.md](data-models/market-data.md#stooq-history-ad-hoc)).
5. Run [build_watchlist.ipynb](../notebooks/build_watchlist.ipynb) to regenerate the
  Quality/QVM watchlists from bulk quality features, red flags, and market outputs.
6. Run [refresh_ownership.ipynb](../notebooks/refresh_ownership.ipynb) if ownership
  monitoring is needed for the newly generated watchlist.
7. Refresh Power BI after the required modelled outputs are complete. Optionally run
  [backtest_watchlist.ipynb](../notebooks/backtest_watchlist.ipynb) after step 4 for
  retrospective strategy evaluation; it is not a prerequisite for the live watchlist.

Do not run [basics_modelling.ipynb](../notebooks/basics_modelling.ipynb) or
[feature_modelling.ipynb](../notebooks/feature_modelling.ipynb) to model the bulk snapshot:
the bulk notebook already performs those transformations and writes separate bulk files.

### Newest-submission track

1. Ensure the company dimension exists and covers the selected companies. Run
  [full_company_info.ipynb](../notebooks/full_company_info.ipynb) if it needs rebuilding;
  otherwise reuse it.
2. Before selecting the latest filings, configure Edgar storage and refresh each target
  CIK with [refresh_submission_index(cik, local_storage_path)](../src/stock_analysis/sec_filings/refresh_submission_index.py),
  unless the local index is already current from a bulk refresh. Create new `Company`
  objects after refreshing rather than reusing previously loaded ones.
3. Run [latest_company_facts.ipynb](../notebooks/latest_company_facts.ipynb) for the
  selected ticker to extract and save the latest submissions under
  `data/parsed_submissions/`. The notebook currently calls `get_submissions(latest=True)`
  but does **not** refresh the submission index itself; step 2 is a separate prerequisite.
4. Run [basics_modelling.ipynb](../notebooks/basics_modelling.ipynb) to rebuild
  `data/modelled/basics/basics.parquet` from all saved per-submission files.
5. Run [feature_modelling.ipynb](../notebooks/feature_modelling.ipynb) to write
  `data/modelled/quality_features/features.parquet`,
  `data/modelled/red_flags/features.parquet` and
  `data/modelled/lynch_categories/features.parquet`.

For a new company, first seed sufficient per-submission history with
[historical_company_facts.ipynb](../notebooks/historical_company_facts.ipynb), then run
steps 4 and 5. A latest filing alone is not enough for quarter normalization and rolling
metrics; feature modelling drops rows with incomplete rolling history.

This track does not update the bulk files. The market refresh and the watchlist and backtest
notebooks currently consume **bulk** fundamentals, not these per-submission outputs.
Running them after step 5 therefore does not incorporate the newly extracted filings
into the screening pipeline. The two tracks remain separate; there is no automatic union.

### Strategy decisions (on demand, local)

Run [strategy_decisions.ipynb](../notebooks/strategy_decisions.ipynb) on a local copy of `data/`
once the bulk refresh and daily-price files exist. It reads the bulk `basics`, feature, `companies`
and `daily_prices` files. It is not part of `scripts/run_schedule.py`. Rerun it when those inputs
change; the manifest records their modification times.

## Data folders

| Path | Contents |
|---|---|
| `~/data/edgar/` | EdgarTools local storage root (outside the repo): `companyfacts/CIK*.json` (bulk facts), `submissions/CIK*.json` (per-company filing indexes), `reference/company_tickers.json`, plus cached filing/XBRL documents. |
| `data/parsed_submissions/{TICKER}/` | One parquet per submission from the per-submission pipeline (`{TICKER}_{accession}.parquet`), as written by `save_company_facts_parquet()`. Input to `basics_modelling.ipynb`. |
| `data/modelled/companies/companies.parquet` | **Dimension.** Company descriptives (CIK, name, tickers, exchanges, SIC, sector, gate flags, entity type, EIN). Built by `full_company_info.ipynb` + `add_sector_classification()`. Single source of truth; every fact table joins here on `cik`. See [data-models/companies.md](data-models/companies.md). |
| `data/modelled/basics/{basics,bulk_company_basics}.parquet` | **Slim `basics` fact** (`cik` × `period_end`): raw facts + period metadata + sector gate flags, including common-share count source. No descriptions. Written by `basics_modelling.ipynb` / bulk. |
| `data/modelled/quality_features/{features,bulk_features}.parquet` | **Track A** quality KPIs (`cik` × `period_end`). Written by `feature_modelling.ipynb` / bulk via `split_feature_tables()`. |
| `data/modelled/red_flags/{features,bulk_features}.parquet` | **Track B** red-flag metrics + flags (`cik` × `period_end`). Same writers. |
| `data/modelled/lynch_categories/{features,bulk_features}.parquet` | Lynch fast-grower/stalwart fundamental categories with reasons (`cik` × `period_end`), via `lynch_category_table()`. Same writers. See [data-models/lynch-categories.md](data-models/lynch-categories.md). |
| `data/modelled/watchlist/watchlist.parquet` | Quality and QVM live watchlists at `(strategy, cik)` grain, with Track B vetoes. Written by `build_watchlist.ipynb`. |
| `data/modelled/insider_transactions/insider_transactions.parquet` | Form 4 insider transactions for watchlist companies (hot track). Written by `refresh_ownership.ipynb` or `scripts/refresh_watchlist.py`. See [data-models/ownership.md](data-models/ownership.md). |
| `data/modelled/insider_transactions/insider_transactions_harmonized.parquet` | **Local discovery.** Harmonized Form 4 insider transactions combining SEC quarterly Form 3/4/5 bulk archives (`data/raw/sec_form345/`) with the live watchlist hot track, deduplicated by `accession_number`. Written by `scripts/refresh_form345_bulk.py`. Not scheduled. See [data-models/ownership.md](data-models/ownership.md). |
| `data/modelled/beneficial_owners/beneficial_owners.parquet` | Schedule 13D/13G >5% holders for watchlist companies. Written by `refresh_ownership.ipynb` or `scripts/refresh_watchlist.py`. See [data-models/ownership.md](data-models/ownership.md). |
| `data/modelled/filing_events/filing_events.parquet` | Tracked `NT 10-K/Q` late filings and `8-K` corporate/forensic events (`4.01`, `4.02`, `5.02`, `2.02`) for watchlist companies. Written by `scripts/refresh_watchlist.py`. |
| `data/modelled/run_status.json` | Structured summary of the latest scheduled home-lab run (`scripts/run_schedule.py`): status, durations, watchlist diff, and recent forensic events. See [homelab-schedule.md](homelab-schedule.md). |
| `data/raw/stooq/d_us_txt.zip` | Optional manually downloaded Stooq US daily bulk archive; gitignored. Read, not replaced, by the ad-hoc `scripts/backfill_stooq_history.py`. |
| `data/modelled/market_data/daily_prices.parquet` | Canonical daily OHLCV plus mapping and rolling liquidity/MA200/momentum; key `(ticker, trade_date, source, adjustment)`, typed dates, nullable adjustment bool. Alpaca SIP raw/all rows for the price universe (written by `refresh_watchlist.py --alpaca`) and optional Stooq history (written by `backfill_stooq_history.py`); each writer replaces the file atomically. |
| `data/modelled/market_data/selected_company_prices.parquet` | Primary-company price history: SIP raw bars with indicators from the SIP adjusted series, and Stooq observations only before a company's first SIP bar. Written by `refresh_market_models` with `market_features/{bulk_features,latest}.parquet`. Power BI reads this file. |
| `data/modelled/market_data/{corporate_actions,total_return,listing_history}.parquet` | Alpaca corporate actions, daily price/total returns from one source's raw closes, and per-ticker listing span and delisting outcome. Written by `scripts/refresh_corporate_actions.py`. See [data-models/corporate-actions.md](data-models/corporate-actions.md). |
| `data/modelled/market_data/security_master.parquet` | **Published weekly.** Dated `(cik, ticker, valid_from, valid_to)` security master reconstructing rename chains, delistings, and symbol-reuse flags from SEC companies and Alpaca corporate actions. Written by `scripts/backfill_delisted_prices.py`, the weekly `delisted_prices` step, which also backfills delisted-ticker raw SIP bars. See [data-models/security-master.md](data-models/security-master.md). |
| `data/raw/fred/<series_id>.parquet` | **Local discovery.** Cached raw FRED and ALFRED point-in-time first-release macro series (gitignored). Written by `scripts/refresh_fred_data.py` or `scripts/refresh_market_regimes.py --fetch-fred`. Not scheduled. |
| `data/modelled/market_data/{market_regimes,market_regime_daily}.parquet` | **Local discovery.** Daily market-regime tables — long format (`market_regimes.parquet`: benchmark vs. MA200, market structure trend × volatility, global regime breadth, macro & liquidity) and wide daily table (`market_regime_daily.parquet` for the Market Regimes dashboard page). Written by `scripts/refresh_market_regimes.py`. Not scheduled. See [data-models/market-regimes.md](data-models/market-regimes.md). |
| `data/modelled/market_features/bulk_features.parquet` | **Market fact** (`cik` × `period_end`): filing-date-aligned price, market cap, FCF yield, liquidity, MA200, and momentum. |
| `data/modelled/market_features/latest.parquet` | **Current market snapshot** (`cik`): latest explicitly selected price/signals combined with latest reported shares and FCF for watchlist filters; retains source/basis provenance. |
| `data/modelled/strategy_runs/<strategy_run_id>/<strategy>_<version>/` | Run-scoped strategy outputs for `quality_v1/`, `qvm_v1/`, `quality_v2/`, `qvm_v2/` and the S10 `growth_v1/`: `strategy_state.parquet` (daily state per `cik`), `decisions.parquet` (decision points with reasons) and `manifest.json` (definition, inputs, coverage diagnostics and bias flags). Written by `strategy_decisions.ipynb`. See [data-models/strategies.md](data-models/strategies.md). |
| `data/modelled/backtest/{strategy_scores,portfolio_returns,evaluation}.parquet` | Quarterly score panel, portfolio diagnostics, and aggregated Quality/QVM evaluation. Every row carries explicit bias-control flags. |
| `data/modelled/backtest/runs/<experiment_id>/` | Portfolio simulation runs (current: `all-strategies-2026-12`, all five strategy versions × 8 policies × 3 controls; earlier runs were deleted as obsolete): `orders`, `cash_ledger`, `positions`, `portfolio_values` and `summary` parquet files plus `manifest.json`, each with a `strategy_key` column. Written by `portfolio_simulation.ipynb`. See [data-models/portfolio-simulation.md](data-models/portfolio-simulation.md). |
| `data/modelled/backtest/runs/20260913-exclude-affected-symbols/` | **Retired.** Stooq-based run inputs that excluded 51 anomalous or orphaned symbols for the planned monthly backtest; obsolete since prices moved to Alpaca SIP and kept only as a record. See [data-models/market-data.md](data-models/market-data.md#documented-analytical-exclusions). |
| `temp/bulk_company_basics_concepts.parquet` | XBRL concept inventory (taxonomy/concept/label + company/fact counts) discovered while parsing the bulk snapshot. Diagnostic, not part of the `basics` data model — kept out of `data/modelled/` on purpose. |
| `temp/bulk_company_basics_summary.json` | Run summary for the bulk parser: files seen, companies written/skipped, skip reasons. Same diagnostic-only treatment. |

## Notebooks

| Notebook | Flow | Responsibility |
|---|---|---|
| [refresh_bulk_company_facts.ipynb](../notebooks/refresh_bulk_company_facts.ipynb) | Bulk, steps 1–3 | Refresh the SEC bulk Company Facts snapshot, extract bulk `basics` via `extract_bulk_company_basics()`, then compute TTM/trend/rule_of_40 and write `bulk_features.parquet`. |
| [latest_company_facts.ipynb](../notebooks/latest_company_facts.ipynb) | Per submission, step 1–2 | Fetch and parse the latest submission(s) for one company (thin example driver). |
| [historical_company_facts.ipynb](../notebooks/historical_company_facts.ipynb) | Per submission, step 1–2 | Fetch and parse a historical date range across multiple companies; refreshes each company's submission index first. |
| [basics_modelling.ipynb](../notebooks/basics_modelling.ipynb) | Per submission, step 2 | Combine all per-submission parquet files, normalize flow metrics to discrete quarters, add time-intelligence columns, write `basics.parquet`. |
| [feature_modelling.ipynb](../notebooks/feature_modelling.ipynb) | Per submission, step 3 | Load `basics.parquet`, apply the `src/stock_analysis/features/` functions, drop incomplete rows, write `features.parquet`. |
| [full_company_info.ipynb](../notebooks/full_company_info.ipynb) | Supporting/reference | Build the company dimension dataset (`data/modelled/companies/companies.parquet`) from the SEC bulk submissions archive. Feeds `add_company_sector` in both facts pipelines. |
| [build_watchlist.ipynb](../notebooks/build_watchlist.ipynb) | Screen → watchlist | Publish fixed Quality and QVM top-100 lists after market floors and forensic vetoes. |
| [refresh_ownership.ipynb](../notebooks/refresh_ownership.ipynb) | Watchlist → ownership | For the watchlist companies, refresh indexes and extract Form 4 insider transactions + 13D/13G beneficial owners into `data/modelled/`. |
| [backtest_watchlist.ipynb](../notebooks/backtest_watchlist.ipynb) | Strategy research | Read canonical daily prices, explicitly select Alpaca SIP `alpaca_sip`/`all` as LIMITED retrospective input, filter primary companies, and compare frozen Quality/QVM definitions with ticker IVV on the same basis. |
| [strategy_decisions.ipynb](../notebooks/strategy_decisions.ipynb) | Strategy research (on demand, local) | Score every session of the frozen Quality/QVM/Growth versions selected in `definitions` on Alpaca SIP data for 2017-04-01 to 2021-12-31, report share-count and top-150 revenue coverage, then write run-scoped state, decisions and manifests to `data/modelled/strategy_runs/<strategy_run_id>/`. Not scheduled. See [data-models/strategies.md](data-models/strategies.md). |
| [portfolio_simulation.ipynb](../notebooks/portfolio_simulation.ipynb) | Strategy research (on demand, local) | Simulate all five strategy versions under the MVP and top-3 policies, plus the IVV and cash controls, on the strategy outputs and Alpaca SIP prices for 2017-04-01 to 2021-12-31; write orders, cash ledger, positions, portfolio values, summary and manifest to `data/modelled/backtest/runs/<experiment_id>/`. Every strategy and policy shares one experiment so the dashboard compares them on the same settings. Not scheduled. See [data-models/portfolio-simulation.md](data-models/portfolio-simulation.md). |
| [exploratory_analysis.ipynb](../notebooks/exploratory_analysis.ipynb) | Ad hoc | Scratch notebook for exploring whatever is currently under `data/modelled/`. |

## Daily-price migration boundary

Active consumers no longer read or write `company_daily_prices.parquet` or
`daily_market_features.parquet`; company projections and daily features are now in-memory views
of canonical daily prices. Quarterly market facts and latest snapshots remain separate because
their grains and purposes differ. The compatibility company-selection function remains for
the canonical builder's retrospective ranking policy.

Code changes do not migrate or delete existing real parquet files. Before running the updated
notebooks on legacy local data:

1. Back up the current canonical file and inventory all legacy daily sources outside active
  dataset folders. Preserve the raw archive and existing alternate-provider observations.
2. Normalize **only proven Stooq rows** with `normalize_stooq_daily_bars`, assigning
  `adjustment="unknown"` and null `is_adjusted` unless independent evidence supports another
  basis. Preserve known Alpaca raw/all metadata. Do not infer raw Stooq from old false flags.
3. Restore missing security metadata from the legacy native daily table or local archive.
  Resolve duplicate observation identities explicitly; never deduplicate on ticker/date or
  CIK/date across providers/bases, and do not use a company-only table as full source history.
4. Run `build_daily_prices(bars, companies, securities=None)` then
  `add_daily_market_features(...)` into a staging parquet under workspace `temp/`, without network
  acquisition. Validate Date dtype, full observation-key uniqueness, row counts per source/basis,
  ETF/unmapped/secondary retention, and exact OHLCV reconciliation against each source input.
5. Validate `select_daily_price_series(staged, "stooq", "unknown")` followed by
  `filter_company_daily_prices(...)`, then atomically replace the canonical file. Rebuild
  quarterly/latest outputs with `scripts/refresh_watchlist.py --refresh-market` and refresh
  Power BI locally.
6. Only after all readers and reconciliation pass, archive redundant old daily outputs outside
  active dataset folders. The implementation does not delete these files automatically.

The Stooq/unknown basis is LIMITED retrospective research, not verified raw or total
returns. Unknown classification stays UNKNOWN; primary ranking uses current ticker metadata
and full-history liquidity. Offline tests cover source schema and report references, not
Power BI M/DAX execution; a Desktop refresh is a separate runtime acceptance check.

`migrate_daily_prices` uses Polars lazy scans, joins, and a single Parquet sink, without
manual daily-row batch or partition loops. It validates the persisted table against source
prices, legacy features, and the primary-company projection with null-safe bidirectional joins
before publishing any output. Quarterly/latest tables are rebuilt through table operations
in the same migration. It stores staged output and temporary manifests under
`temp/market_data_migration/<run-id>/` on the target filesystem. Successful runs remove their
scratch directory; blocked runs retain it for diagnosis. Recovery backups, retired legacy
files, and the durable run manifest remain under `data/raw/market_data_migration/<run-id>/`.
Temporary scripts, diagnostics, and test logs also belong under the workspace `temp/` folder.

## Screening funnel

Beyond the two facts pipelines, a **funnel** turns the broad bulk panel into a small monitored
set: `bulk_features` (all traded companies) → **`build_watchlist`** (fixed Quality/QVM scores,
hard Track B veto) → **`watchlist`** (top companies per strategy, with reason + event date)
→ **`refresh_ownership`** (Form 4 insiders + 13D/13G holders for those names, in company
context). The bulk panel is the research/screen surface; the watchlist + ownership models are
the "live" monitoring layer, and both feed the dashboard.

## Streamlit dashboard

[`app/`](../app/) is a read-only Streamlit app over `data/modelled/`. See
[README.md](README.md#published-vs-local-discovery) and [dashboard.md](dashboard.md) for the
full split between **published** and **local-discovery** pages:

- **Published on home-lab (`stock-analysis-app`, revision `60eb2cf`):** Home, watchlist
  explanations (per-feature sector percentiles and score contributions), financial-statement
  learning built from `basics`, single-company time series, and the selector-driven activist
  campaign case-study page (`reference/activism/`).
- **Local discovery (local Streamlit only, not yet promoted to home-lab):**
  - `5_Portfolio_simulation.py` — saved runs from `data/modelled/backtest/runs/` only, with
    manifest limitation flags, optional multi-timeframe selector, a ranked overview against IVV
    monthly, and a selector-driven deep dive. It runs no simulation itself.
  - `6_Market_regimes.py` — reads `market_regime_daily.parquet` to show Layer A macro &
    liquidity and Layer B trend × volatility regime badges, four-pillar summary, interactive
    timelines, and plain-English hover/focus tooltips.

Dashboard logic lives in `src/stock_analysis/dashboard/` and `src/stock_analysis/activism/`.
See [dashboard.md](dashboard.md), [data-models/activist-campaigns.md](data-models/activist-campaigns.md),
[data-models/portfolio-simulation.md](data-models/portfolio-simulation.md), and
[data-models/market-regimes.md](data-models/market-regimes.md).

## Home-lab container releases

The WSL release command sends a committed Git snapshot to Portainer for a build on the
Docker VM. Build and promotion are separate; the dashboard container and the image used by
the systemd refresh jobs can be released independently. See the
[container release runbook](../container/README.md#home-lab-release-runbook).

## Power BI semantic model

`powerbi/stock_analysis.SemanticModel` exposes exactly five tables: **Date**, **Company**,
**Basic Metrics**, **Features**, and **Stock Quotations**. This is a presentation-only selection:
all modelled parquet outputs, ownership models, watchlists, red flags, and market-feature
pipelines remain intact.

Company and Date filter the three facts through single-direction relationships. Basic Metrics
and Features use the quarter-end date assigned from `period_end - 15 days`; Stock Quotations
uses its real `trade_date`. An inactive Date-to-filing-date relationship is activated only by the
daily filing-marker measure. No fact-to-fact relationship mixes daily and quarterly grains.

The report has two pages: a **Growth trends** page (four quarterly line charts, one series per
selected company, on a shared `Year Quarter` axis) and a **Quality comparison** table (one row
per selected company, all seventeen quality measures). A single `Is Listed` flag and an
`Exchanges` listing-combination selector operate on Company
without multiplying rows for multiple listings. Features imports only the existing quality-feature output, not red flags or
market-derived features. See [data-models/semantic-model.md](data-models/semantic-model.md) for
calendar, aggregation, filing-price, and report-interaction semantics.

## Design decisions (captured for the future)

Rationale for how the storage layers are shaped, and the evolutions we've deliberately
deferred. None of the "future" items are built yet.

### The `parsed_submissions/` layer stays

`data/parsed_submissions/` (one parquet per filing, ~15 KiB each) is **not redundant**
with edgartools' `~/data/edgar` cache. Three distinct layers stack:

1. `~/data/edgar/` — edgartools caches raw filing documents + XBRL.
2. `data/parsed_submissions/` — caches the result of **our** extraction
   (`extract_company_facts`: standardized concept mapping + fallbacks), and doubles as
   the raw source-of-record at filing grain — it keeps the columns `basics` drops
   (`accession_number`, `extracted_at`, `extraction_errors_json`). Append-only, matching
   SEC (new filing/amendment → new accession → new file; originals never rewritten).
3. `data/modelled/` — combined, normalized, feature-enriched views.

Keeping layer 2 decouples the **expensive** step (network + XBRL parse per filing) from
cheap re-modelling: editing `normalize_discrete_quarters` or adding a feature rebuilds
`basics` from a few MiB of local files in well under a second, with no SEC round-trips.
Drop it only if the per-submission pipeline is abandoned for bulk.

### `basics.parquet` is a full rebuild — and that's fine, for now

`basics` is a **recomputed combined view**, not a concatenation of per-run files, because
normalization needs each company's full history together (discrete Q4 = `FY − (Q1+Q2+Q3)`;
TTM = trailing 4 quarters; YoY = shift 4). A run that adds only the latest 10-Q cannot
normalize itself in isolation. Rebuild cost is negligible at current and bulk scale
(sub-second to seconds), so we keep the single monolithic `basics.parquet` (KISS).

**Future evolution — partition `basics` by company.** Every normalization/feature window
is `.over(company_ticker/cik)`, so when the curated universe grows enough that full
re-extract/rebuild time hurts, partition `basics` per company
(`data/modelled/basics/company_ticker=XXX/…`) and recompute only companies with new
filings. The union of the per-company files is the full history, updated incrementally
and correctly; Polars scans the partitioned dataset back as one frame.

### Reconciling bulk history with per-submission (unresolved policy)

The bulk and per-submission pipelines currently write **separate** frames with the same
schema (`bulk_company_basics.parquet` vs `basics.parquet`); nothing unions them, so today
they never overlap. When bulk is refreshed to cover quarters a curated ticker already has,
the same `(cik, period_end)` will appear in both with potentially different values —
different quarterization (`edgar.ttm.TTMCalculator` vs `normalize_discrete_quarters`) and
different provenance (a bulk row's metadata is taken from the *revenue* fact and can mix
accessions; a per-submission row has one true accession).

**Recommended (not yet decided/built):** if a single continuous series per name is wanted,
union on `(cik, period_end)` preferring **per-submission** (richer extraction, single true
accession, point-in-time correct), fall back to **bulk** for history and non-curated
companies; add a `source` column and a divergence guard that *flags* rather than silently
resolves disagreements beyond a tolerance. Alternative is to keep them separate by role
(bulk = broad cross-sectional screen; per-submission = deep point-in-time analysis).
