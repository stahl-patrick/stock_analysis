# Stock Analysis — Architecture & Plan

## Core Architecture

Three concerns are always kept separate:

```
1. FETCH     – collect Filing objects for a scope (company list, date range, or "latest")
2. CACHE     – persist filing documents locally so parsing never requires re-downloading
3. PARSE     – filing_to_standardized_dict(filing, datapoints=DATA_PRODUCT_SCHEMA) → record
```

This separation means:
- **Adding a new attribute** to the data product only requires updating `DATA_PRODUCT_SCHEMA` and re-running the parser against already-cached filings.
- **Both workflows** (historical batch and latest-only) call the same parse function — they differ only in how filings are fetched.

### Workflow 1 — Historical batch

```python
import edgar
from edgar import Company, get_filings, download_filings

edgar.set_identity("name@email.com")
edgar.use_local_storage("~/data/edgar")

# Option A: per company
filings = Company("MSFT").get_filings(
    form=["10-K", "10-Q"],
    filing_date="2018-01-01:2024-12-31",
)

# Option B: all filers for a calendar year/quarter
filings = get_filings(year=range(2018, 2025), form=["10-K", "10-Q"])

# Pre-warm XBRL cache before parsing (downloads actual filing documents)
download_filings(filings=filings, overwrite_existing=False)

# Parse — same function used in both workflows
records = [filing_to_standardized_dict(f, datapoints=DATA_PRODUCT_SCHEMA)
           for f in filings]
```

### Workflow 2 — Latest submission (automated/scheduled)

```python
from edgar import get_current_filings   # today's real-time feed
# OR
filing = Company("MSFT").get_filings(form="10-K").latest()

record = filing_to_standardized_dict(filing, datapoints=DATA_PRODUCT_SCHEMA)
```

### Re-parsing with a new attribute

```python
# 1. Add the new getter to DATA_PRODUCT_SCHEMA in the parser module
DATA_PRODUCT_SCHEMA["gross_profit"] = "get_gross_profit"

# 2. Re-run the parser — filings already cached, no network needed
edgar.use_local_storage("~/data/edgar")
records = [filing_to_standardized_dict(f, datapoints=DATA_PRODUCT_SCHEMA)
           for f in previously_fetched_filings]
```

## Caching — Two Layers

| Layer | Function | What it stores | When to run |
|-------|----------|----------------|-------------|
| Metadata | `download_edgar_data(submissions=True, facts=True, reference=True)` | Company indexes, facts (~7 GB) | Once, then periodically |
| Filing documents | `download_filings(filings=..., overwrite_existing=False)` | XBRL files needed for `filing.xbrl()` | Before bulk parse runs |

Always call `edgar.use_local_storage("~/data/edgar")` at startup. With local storage enabled, `filing.xbrl()` and `filing.obj()` read from disk on subsequent calls.

## Data Product Schema

`DATA_PRODUCT_SCHEMA` is a `Dict[str, str]` mapping **output attribute name → edgartools Financials getter name**. It is the single definition of the model — it lives in the parser module and is passed to `filing_to_standardized_dict()`.

```python
DATA_PRODUCT_SCHEMA: Dict[str, str] = {
    "revenue":              "get_revenue",
    "net_income":           "get_net_income",
    "operating_income":     "get_operating_income",
    "total_assets":         "get_total_assets",
    "total_liabilities":    "get_total_liabilities",
    "stockholders_equity":  "get_stockholders_equity",
    "operating_cash_flow":  "get_operating_cash_flow",
    "capital_expenditures": "get_capital_expenditures",
    "free_cash_flow":       "get_free_cash_flow",
}
```

`filing_to_standardized_dict()` (in `data_getters/filing_datapoints_example.py`) is the canonical parser. It returns:
```python
{
    "submission": {...},   # accession_number, cik, company, form, filing_date, period_of_report
    "fiscal":     {...},   # fiscal_year, fiscal_period, quarter_label
    "datapoints": {...},   # values for each key in DATA_PRODUCT_SCHEMA
    "extraction_errors": {...},
    "has_xbrl_financials": bool,
}
```

## edgartools API Reference

Always call `edgar.set_identity("name@email.com")` first (SEC policy).

```python
from edgar import Company, get_filings, get_current_filings, download_filings

# Company-scoped
company  = Company("MSFT")
filings  = company.get_filings(form=["10-K", "10-Q"], year=[2022, 2023])
filing   = filings.latest()          # most recent; returns Filing not Filings
report   = filing.obj()              # TenK | TenQ typed object
fins     = report.financials         # preferred XBRL-typed path
fins     = Financials.extract(filing)  # fallback

# Statements
fins.income_statement().to_dataframe()
fins.balance_sheet().to_dataframe()
fins.cashflow_statement().to_dataframe()

# TTM
company.get_ttm_revenue()                          # TTMMetric
company.income_statement(period='ttm')             # period: 'annual'|'quarterly'|'ttm'

# get_filings() date/year params are CALENDAR year (when filed), not fiscal year
filings = company.get_filings(filing_date="2020-01-01:2024-12-31")
filings = get_filings(year=range(2018, 2025), form="10-K")  # all filers
```

**Key edgartools source locations** (`/mnt/c/code/playground/edgartools`):

| Area | Location |
|------|----------|
| Company / Entity | `edgar/entity/core.py` |
| Financials facade | `edgar/financials.py` |
| XBRL statements | `edgar/xbrl/statements.py` |
| TTM calculations | `edgar/ttm/` (see `USAGE.md`) |
| Typed reports (TenK/TenQ) | `edgar/company_reports/` |
| Local storage / caching | `edgar/storage/_local.py` |

## Exchange Rates

`data_getters/exchange_rates.py` fetches EUR-based rates from Frankfurter API (ECB). Output: `data/exchange_rates/frankfurter_ecb/{sample,historical}/{currency}.json`.
