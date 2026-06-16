# Copilot Instructions

## Project Purpose

Build a locally runnable SEC filing analysis project using `edgartools`. The unit of work is a single SEC submission, represented by an EdgarTools `Filing`. The first data product is normalized **CompanyFacts** extracted from 10-K and 10-Q filings for downstream analysis in tools such as Power BI.

## Strong Guideline: KISS

KISS is a primary project rule. Prefer a few explicit, importable functions over hidden orchestration layers, broad abstractions, placeholder packages, or framework-like structure. Add complexity only when the current workflow proves it needs it.

For the first iteration:
- No `pipeline.py` abstraction.
- No project-specific cache/prewarm helper; rely on EdgarTools local storage behavior.
- Public function files should match the function they contain.
- Notebooks are the orchestration surface.
- Small private helpers may live in the file that contains the public function they support.

## Environment

Use the **`stock-analysis` conda environment** exclusively. Do not suggest or create venv, virtualenv, or any other Python environment.

```bash
conda activate stock-analysis
python data_getters/exchange_rates.py
```

Key installed packages: `edgartools==5.30.0`, `pandas`, `pyarrow`, `pydantic`, `requests`, `httpx`, `rich`.

The full `edgartools` source is at `/mnt/c/code/playground/edgartools` and `/home/jpps/code/github_repos/edgartools` in this workspace context. Consult it before assuming API behavior.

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
output_root = project_root / "data" / "financials" / "quarter_locked"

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
- Main module: `/home/jpps/code/github_repos/edgartools/edgar/xbrl/standardization/`
- Core concepts: `StandardConcept` enum (80+ standard financial concepts)
- Mapping store: `MappingStore` class maps standard names to XBRL concept sets
- Company variations: Handles concept differences across companies (e.g., `us-gaap:Revenues` vs `us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax`)

Consult edgartools source at `/home/jpps/code/github_repos/edgartools` before modifying extraction logic or adding new facts.

## Local Storage

The notebook should own runtime configuration such as SEC identity and local storage path. Keep those values visible in a parameter cell instead of hiding them in `src` defaults or environment variables.

```python
identity = "Your Name your.email@example.com"
local_storage_path = Path("~/data/edgar").expanduser()

configure_edgar_storage(identity=identity, local_storage_path=local_storage_path)
```

With local storage enabled, EdgarTools handles normal local reuse for calls such as `filing.xbrl()` and `filing.obj()`. Do not add a project-specific cache helper until measured historical workloads prove it is needed.

## edgartools API Reference

Always call `edgar.set_identity("name@email.com")` first because SEC policy requires a user agent identity.

```python
from edgar import Company, get_current_filings

company = Company("MSFT")
filings = company.get_filings(form=["10-K", "10-Q"], filing_date="2020-01-01:2024-12-31")
filing = filings.latest()

report = filing.obj()
financials = report.financials

current = get_current_filings(form="10-K", page_size=40)
```

`get_filings()` date/year parameters are calendar filing dates, not fiscal periods.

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

`data_getters/filing_datapoints_example.ipynb` is the source for the first quarter-locked extraction logic, but new code should use `CompanyFacts` terminology rather than `datapoints`.

`data_getters/exchange_rates.py` remains a separate local data utility.