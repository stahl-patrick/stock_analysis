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

    Conv --> Feat["src/stock_analysis/features/<br/>add_trailing_twelve_months()<br/>add_revenue_trend_rolling_12_months()<br/>add_rule_of_40()"]

    Feat --> FBulk["data/modelled/features/bulk_features.parquet<br/>(refresh_bulk_company_facts.ipynb)"]
    Feat --> FSub["feature_modelling.ipynb -> data/modelled/features/features.parquet"]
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
`src/stock_analysis/features/` functions used by the per-submission pipeline and write
`data/modelled/features/bulk_features.parquet`. This mirrors the per-submission pipeline's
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
| `data/modelled/basics/basics.parquet` | Combined, normalized `basics` frame (per-submission pipeline). Written by `basics_modelling.ipynb`. |
| `data/modelled/basics/bulk_company_basics.parquet` | Bulk `basics` output. Written by `extract_bulk_company_basics()`. |
| `data/modelled/features/features.parquet` | `basics` + derived features (per-submission pipeline). Written by `feature_modelling.ipynb`. |
| `data/modelled/features/bulk_features.parquet` | `basics` + derived features (bulk pipeline). Written by `refresh_bulk_company_facts.ipynb`. |
| `data/companies.parquet` | Company dimension table (CIK, name, SIC, tickers, exchanges, entity type, EIN) built by `full_company_info.ipynb` from the SEC bulk submissions archive. Joined into `basics` on `cik` by [add_company_sector()](../src/stock_analysis/basics/add_company_sector.py) to attach `sic`/`sector`/gate-flag columns. |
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
| [full_company_info.ipynb](../notebooks/full_company_info.ipynb) | Supporting/reference | Build the company dimension dataset (`data/companies.parquet`) from the SEC bulk submissions archive. Feeds `add_company_sector` in both facts pipelines. |
| [exploratory_analysis.ipynb](../notebooks/exploratory_analysis.ipynb) | Ad hoc | Scratch notebook for exploring whatever is currently under `data/modelled/`. |
