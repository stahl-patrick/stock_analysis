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

A third supporting flow ingests the latest Stooq US daily bulk archive, computes rolling market
features, maps Stooq securities to SEC companies, and aligns the latest available trading row to
each filing date. See [market-data.md](data-models/market-data.md). The latest-only archive is for
current screening and retrospective exploration, not point-in-time backtesting.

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
    Dim["data/modelled/companies/ (dimension)"] -.->|join on cik| Conv
```

## Flows

### Bulk

| Step | Responsibility | Implementation | Status |
|---|---|---|---|
| 1. Edgar downloader | Refresh the full SEC bulk Company Facts (+ submissions, reference) snapshot into local Edgar storage (`~/data/edgar/companyfacts`, `.../submissions`, `.../reference`). | [refresh_bulk_company_facts.ipynb](../notebooks/refresh_bulk_company_facts.ipynb) → `edgar.storage.download_edgar_data()` | Implemented |
| 2. Bulk basics parser | Parse every `CIK*.json` Company Facts file directly (no `Filing`/XBRL objects), keep only publicly-traded companies (joined against `company_tickers.json`), quarterize flow metrics via `edgar.ttm.TTMCalculator`, align balance-sheet metrics to the same period ends. Emits the **same `basics` schema** as the per-submission pipeline. | [extract_bulk_company_basics()](../src/stock_analysis/sec_filings/extract_bulk_company_basics.py) → [refresh_bulk_company_facts.ipynb](../notebooks/refresh_bulk_company_facts.ipynb) | Implemented |
| 3. Bulk feature modelling | Compute TTM, `revenue_trend_rolling_12_months`, `rule_of_40` per company/quarter. | Same [src/stock_analysis/features/](../src/stock_analysis/features/) functions the per-submission pipeline uses → [refresh_bulk_company_facts.ipynb](../notebooks/refresh_bulk_company_facts.ipynb) | Implemented (reused, not duplicated) |

**Current state vs. plan:** `refresh_bulk_company_facts.ipynb` now drives all three steps
end to end: refresh the snapshot, call `extract_bulk_company_basics()` (writing
`data/modelled/basics/bulk_company_basics.parquet`), then apply the same
`src/stock_analysis/features/` functions used by the per-submission pipeline and write the
split `data/modelled/{quality_features,red_flags}/bulk_features.parquet`. This mirrors the per-submission pipeline's
split across notebooks, just combined into one notebook since the bulk basics/feature steps
have no per-filing decisions to make.

Two caveats:

- A bulk basics row's `submission_number`/`form`/`filing_date`/`is_amendment` are taken from
  the **revenue** fact for that period and are representative, not exhaustive — the other
  metrics for the same `period_end` can, in principle, come from a different accession
  (e.g. a restatement).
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

## Data folders

| Path | Contents |
|---|---|
| `~/data/edgar/` | EdgarTools local storage root (outside the repo): `companyfacts/CIK*.json` (bulk facts), `submissions/CIK*.json` (per-company filing indexes), `reference/company_tickers.json`, plus cached filing/XBRL documents. |
| `data/parsed_submissions/{TICKER}/` | One parquet per submission from the per-submission pipeline (`{TICKER}_{accession}.parquet`), as written by `save_company_facts_parquet()`. Input to `basics_modelling.ipynb`. |
| `data/modelled/companies/companies.parquet` | **Dimension.** Company descriptives (CIK, name, tickers, exchanges, SIC, sector, gate flags, entity type, EIN). Built by `full_company_info.ipynb` + `add_sector_classification()`. Single source of truth; every fact table joins here on `cik`. See [data-models/companies.md](data-models/companies.md). |
| `data/modelled/basics/{basics,bulk_company_basics}.parquet` | **Slim `basics` fact** (`cik` × `period_end`): raw facts + period metadata + sector gate flags. No descriptions. Written by `basics_modelling.ipynb` / bulk. |
| `data/modelled/quality_features/{features,bulk_features}.parquet` | **Track A** quality KPIs (`cik` × `period_end`). Written by `feature_modelling.ipynb` / bulk via `split_feature_tables()`. |
| `data/modelled/red_flags/{features,bulk_features}.parquet` | **Track B** red-flag metrics + flags (`cik` × `period_end`). Same writers. |
| `data/modelled/watchlist/watchlist.parquet` | Monitoring watchlist screened from `bulk_features` by a placeholder composite score. Written by `build_watchlist.ipynb`. See [data-models/watchlist.md](data-models/watchlist.md). |
| `data/modelled/insider_transactions/insider_transactions.parquet` | Form 4 insider transactions for watchlist companies. Written by `refresh_ownership.ipynb`. See [data-models/ownership.md](data-models/ownership.md). |
| `data/modelled/beneficial_owners/beneficial_owners.parquet` | Schedule 13D/13G >5% holders for watchlist companies. Written by `refresh_ownership.ipynb`. See [data-models/ownership.md](data-models/ownership.md). |
| `data/raw/stooq/d_us_txt.zip` | Latest operator-supplied or directly downloaded Stooq US daily bulk archive. Gitignored and replaced atomically after validation. |
| `data/modelled/market_data/daily_prices.parquet` | Normalized Stooq daily OHLCV for US stocks and ETFs. |
| `data/modelled/market_data/daily_market_features.parquet` | Daily prices plus dollar volume, 63-session median liquidity, MA200, and 12-minus-1 price momentum. |
| `data/modelled/market_features/bulk_features.parquet` | **Market fact** (`cik` × `period_end`): filing-date-aligned price, market cap, FCF yield, liquidity, MA200, and momentum. |
| `data/modelled/market_features/latest.parquet` | **Current market snapshot** (`cik`): latest Stooq price/signals combined with latest reported shares and FCF for watchlist filters. |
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
| [build_watchlist.ipynb](../notebooks/build_watchlist.ipynb) | Screen → watchlist | Screen `bulk_features` into `data/modelled/watchlist/watchlist.parquet` via `build_watchlist()`. |
| [refresh_ownership.ipynb](../notebooks/refresh_ownership.ipynb) | Watchlist → ownership | For the watchlist companies, refresh indexes and extract Form 4 insider transactions + 13D/13G beneficial owners into `data/modelled/`. |
| [refresh_stooq_market_data.ipynb](../notebooks/refresh_stooq_market_data.ipynb) | Stooq market data | Validate/acquire the latest bulk ZIP, extract daily prices, calculate rolling market features, map stocks to SEC companies, and enrich bulk filing features. |
| [exploratory_analysis.ipynb](../notebooks/exploratory_analysis.ipynb) | Ad hoc | Scratch notebook for exploring whatever is currently under `data/modelled/`. |

## Screening funnel

Beyond the two facts pipelines, a **funnel** turns the broad bulk panel into a small monitored
set: `bulk_features` (all traded companies) → **`build_watchlist`** (rank by a placeholder
quality score, surface red flags) → **`watchlist`** (top companies, with reason + event date)
→ **`refresh_ownership`** (Form 4 insiders + 13D/13G holders for those names, in company
context). The bulk panel is the research/screen surface; the watchlist + ownership models are
the "live" monitoring layer, and both feed the dashboard.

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
