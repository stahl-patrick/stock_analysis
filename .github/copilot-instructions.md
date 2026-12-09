# Copilot Instructions

## Documentation

Project documentation lives in [`docs/`](../docs/). Read the relevant doc before changing the
area it covers; `docs/data-models/` is the authoritative record of what is implemented. **When
you change the implementation, update the docs in the same change** — schema/calculation changes
go in `docs/data-models/`, pipeline/notebook/output changes in `docs/architecture.md`, and shipped
roadmap items move out of `docs/roadmap/`. Keep current implementation and future/TODO items in
separate files.

## Home-lab container releases

For Stock Analysis container releases, use only the WSL
[release runbook](../container/README.md#home-lab-release-runbook) and its
`scripts/release_homelab.py build|promote app|jobs <commit>` commands. A build is not
a promotion; do not promote or trigger a refresh unless requested. Do not improvise
with local Docker, GitHub, SSH, Proxmox, or one-off API calls. If the keyring is
locked, ask the user to run `seahorse` in a WSL terminal, unlock `home_lab`, and
confirm before retrying. Never ask them for the keyring password or API token.

## Project Purpose

Build a locally runnable SEC filing analysis project using `edgartools`. The unit of work is a single SEC submission, represented by an EdgarTools `Filing`. The first data product is normalized **CompanyFacts** extracted from 10-K and 10-Q filings for downstream analysis in tools such as Power BI.

## Strong Guideline: KISS

KISS is a primary project rule. Prefer a few explicit, importable functions over hidden orchestration layers, broad abstractions, placeholder packages, or framework-like structure. Add complexity only when the current workflow proves it needs it.

For data transformations and validation, prefer Polars dataset/table operations: expressions,
joins, aggregations, lazy scans, and sinks. Avoid Python row-by-row processing and manual
batch/partition orchestration when Polars can perform the operation directly. For migrations,
write the target separately, validate it against the source tables, then publish it.

For the first iteration:
- No `pipeline.py` abstraction.
- No broad project-specific cache/prewarm layer; rely on EdgarTools local storage behavior.
- Keep the explicit per-CIK submission-index refresh as a small boundary function because EdgarTools does not persist per-company refreshes itself.
- Public function files should match the function they contain.
- Notebooks are the orchestration surface.
- Small private helpers may live in the file that contains the public function they support.

## Environment

Use the repository's `.venv` and declared dependencies; see
[`README.md`](../README.md) for setup. Prefer invoking its interpreter directly so each
command is self-contained:

```bash
.venv/bin/python -m pytest --ignore=tests/test_extraction_integration.py --ignore=tests/test_bulk_company_basics.py
```

Project dependencies are listed in `pyproject.toml`. Check the environment for the installed
`edgartools` version rather than assuming it matches the source checkout.

The `edgartools` source checkout is the sibling `../edgartools` directory relative to the
`stock_analysis` repository root. Consult it before assuming API behavior, accounting for
any version differences.

### Local data snapshots from the home lab

The scheduled home-lab jobs keep the current data on the Proxmox host under
`/rpool/app-data/stock-analysis/` (`edgar/` = EdgarTools storage, `data/` = project `data/`).
When local modelling needs data that is missing or stale, pull it with `rsync` over the
existing `ssh proxmox` alias instead of re-downloading from SEC/Alpaca:

```bash
# Modelled tables (~1 GB). No --delete: keeps local-only run folders such as
# data/modelled/strategy_runs/ and data/modelled/backtest/runs/.
rsync -a proxmox:/rpool/app-data/stock-analysis/data/modelled/ data/modelled/
# Bulk SEC Company Facts + ticker reference (~19 GB on disk) for scripts/refresh_fundamentals.py.
mkdir -p ~/data/edgar
rsync -a proxmox:/rpool/app-data/stock-analysis/edgar/companyfacts \
  proxmox:/rpool/app-data/stock-analysis/edgar/reference ~/data/edgar/
```

This is read-only on the server. It is not a release or promotion. Rebuilding with
`.venv/bin/python scripts/refresh_fundamentals.py` after a sync overwrites the local
`basics`/`quality_features`/`red_flags` with the local code; copy the synced files aside first
when a before/after comparison is needed. If `ssh proxmox` fails, ask the user; do not
improvise another access path.

## Target Local Flow

Keep the core workflow explicit:

```python
from pathlib import Path

from stock_analysis.sec_filings.configure_edgar_storage import configure_edgar_storage
from stock_analysis.sec_filings.get_submissions import get_submissions
from stock_analysis.sec_filings.extract_company_facts import extract_company_facts
from stock_analysis.persistence.save_company_facts_parquet import save_company_facts_parquet

project_root = Path.cwd()
identity = "Your Name your.email@example.com"
local_storage_path = Path("~/data/edgar").expanduser()
forms = ["10-K", "10-Q"]
output_root = project_root / "data" / "parsed_submissions"

configure_edgar_storage(identity=identity, local_storage_path=local_storage_path)

submissions = get_submissions(
    tickers=["MSFT"],
    forms=forms,
    filing_date="2020-01-01:2024-12-31",
)

company_facts = [extract_company_facts(submission) for submission in submissions]
paths = [save_company_facts_parquet(facts) for facts in company_facts]
```

## Core Functions

```text
configure_edgar_storage(...)    # set SEC identity and edgartools local storage
refresh_submission_index(...)  # replace one local CIK submission index with the current SEC snapshot
get_submissions(...)            # select filings/submissions for latest or historical runs
extract_company_facts(...)      # one submission/Filing in -> one CompanyFacts out
save_company_facts_parquet(...) # one CompanyFacts in -> parquet path out
```

`get_submissions(...)` is the single public function responsible for selecting submissions. It should support both historical analysis and latest/current submission workflows.

`extract_company_facts(...)` must not save files, select filings, or configure global storage. It should be safe to map over many submissions later.

`save_company_facts_parquet(...)` belongs under project-level persistence, not SEC-specific code.

## CompanyFacts

`CompanyFacts` means normalized company facts extracted from a single SEC submission for this project. It is not the same as raw EdgarTools/XBRL facts.

The first version should stay small:
- Submission metadata: submission number/accession number, CIK, company name, ticker, form, filing date, period of report, amendment flag.
- Fiscal metadata: fiscal year, fiscal period, fiscal quarter, fiscal year-end fields.
- `facts`: flat mapping of company fact name to numeric value or `None`.
- `extraction_errors`: mapping of company fact name to error/reason string.
- `has_xbrl_financials`: bool.
- Optional extraction metadata such as timestamp.

Use accession number as `submission_number` everywhere.

## Extraction Strategy

`extract_company_facts()` uses edgartools' standardization system to map standard financial concept names to company-specific XBRL tags. The process:

1. **Standard names → XBRL concepts**: Maps user-friendly names like "Total Liabilities" to XBRL concepts like `us-gaap:Liabilities` and `us-gaap:LiabilitiesTotal` using `edgar.xbrl.standardization.get_default_store()`.

2. **Concept matching**: Searches XBRL facts for consolidated (non-dimensioned) values matching the filing's period end date.

3. **Fallback calculations**: When a concept is not found in XBRL (e.g., Amazon doesn't tag `us-gaap:Liabilities`), calculates it from the accounting equation:
   ```python
   total_liabilities = total_assets - stockholders_equity
   ```

4. **Error tracking**: Records extraction failures in `extraction_errors` with reasons.

**EdgarTools standardization reference:**
- Main module: `../edgartools/edgar/xbrl/standardization/` (relative to the repository root)
- Core concepts: `StandardConcept` enum (80+ standard financial concepts)
- Mapping store: `MappingStore` class maps standard names to XBRL concept sets
- Company variations: Handles concept differences across companies (e.g., `us-gaap:Revenues` vs `us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax`)

Consult the sibling `../edgartools` source before modifying extraction logic or adding new
facts, checking for version differences.

## Local Storage

The notebook should own runtime configuration such as SEC identity and local storage path. Keep those values visible in a parameter cell instead of hiding them in `src` defaults or environment variables.

```python
identity = "Your Name your.email@example.com"
local_storage_path = Path("~/data/edgar").expanduser()

configure_edgar_storage(identity=identity, local_storage_path=local_storage_path)
```

With local storage enabled, EdgarTools handles normal local reuse for calls such as `filing.xbrl()` and `filing.obj()`. Do not add a project-specific cache helper until measured historical workloads prove it is needed.

### Submission Index Cache

`<local_storage_path>/submissions/` is the local filing catalog used by `Company.get_filings()`:

- `CIK##########.json` contains company identity and the current/recent submission index.
- `CIK##########-submissions-###.json` files contain older paginated submission metadata.
- Submission metadata identifies filings; filing documents and XBRL data are separate resources fetched on demand and reused locally.
- SEC submissions are append-oriented. Amendments are new submissions with new accession numbers; existing submission identities should not be rewritten by project logic.

EdgarTools cache behavior verified against `edgartools==5.45.1` and rechecked in the
`edgartools==6.5.0` source (unchanged apart from `httpx2` error types):

- `Company.get_filings()` reads a valid local CIK JSON without refreshing it for age or newer filings.
- `trigger_full_load=True` loads older pagination pages; it does not refresh the recent CIK JSON.
- `download_entity_submissions_from_sec(cik)` fetches the current per-company JSON but does not save it locally.
- `edgar.storage.download_submissions()` replaces the full SEC bulk submissions dataset for all companies.
- EdgarTools has no public per-company refresh-and-persist function.

Use `refresh_submission_index(cik, local_storage_path)` only when current submissions must be discovered. It fetches the current SEC per-company snapshot and atomically replaces that CIK's top-level JSON. It does not delete older pagination files or download filing/XBRL content. After refresh, create new `Company` objects before calling `get_submissions()` so they read the updated file.

Keep the two notebook workflows explicit:

- Scheduled/latest: refresh the named CIK indexes, then select and parse the latest submissions.
- Historical/feature iteration: reuse local indexes and filing resources; use `trigger_full_load=True` only when older pagination history is needed.

## edgartools API Reference

Always call `edgar.set_identity("name@email.com")` first because SEC policy requires a user agent identity.

```python
from edgar import Company, get_current_filings

company = Company("MSFT")
filings = company.get_filings(form=["10-K", "10-Q"], filing_date="2020-01-01:2024-12-31")
filing = filings.latest()          # most recent; returns Filing, not Filings

report = filing.obj()              # TenK | TenQ typed object
financials = report.financials     # preferred XBRL-typed path

# Statements as dataframes
financials.income_statement().to_dataframe()
financials.balance_sheet().to_dataframe()
financials.cashflow_statement().to_dataframe()

# Trailing twelve months
company.get_ttm_revenue()                       # TTMMetric
company.income_statement(period="ttm")          # period: 'annual' | 'quarterly' | 'ttm'

current = get_current_filings(form="10-K", page_size=40)
```

`get_filings()` date/year parameters are calendar filing dates, not fiscal periods.

**Key edgartools source locations** (relative to the sibling `../edgartools` checkout):

| Area | Location |
|------|----------|
| Company / Entity | `edgar/entity/core.py` |
| Financials facade | `edgar/financials.py` |
| XBRL statements | `edgar/xbrl/statements.py` |
| XBRL standardization | `edgar/xbrl/standardization/` |
| TTM calculations | `edgar/ttm/` (see `USAGE.md`) |
| Typed reports (TenK/TenQ) | `edgar/company_reports/` |
| Local storage / caching | `edgar/storage/_local.py` |

## Conventions

- Use `from __future__ import annotations` and full type hints in project modules.
- Runtime paths, SEC identity, local Edgar storage path, forms, tickers, and date ranges should be visible in notebook parameter cells.
- Outputs go under `data/`.
- JSON should be written with `json.dumps(payload, indent=2, ensure_ascii=False)`.
- `if __name__ == "__main__":` is only needed in runnable scripts, not imported package modules.
- CIK values should be zero-padded to 10 digits for identifiers and URLs: `str(cik).zfill(10)`.

## Existing Files

The new active code path should live under `src/stock_analysis/`.

Files with `# Databricks notebook source` headers are exploratory scratch and should not be treated as patterns to follow.

`data_getters/exchange_rates.py` remains a separate local data utility. It fetches EUR-based rates from the Frankfurter API (ECB) and writes to `data/exchange_rates/frankfurter_ecb/{sample,historical}/{currency}.json`.