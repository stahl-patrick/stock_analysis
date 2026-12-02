# Tests

Integration and unit tests for the stock_analysis package.

## Running Tests

Set up the project environment as described in [the project README](../README.md).
The following command excludes tests requiring network access or an existing SEC cache:

```bash
.venv/bin/python -m pytest --ignore=tests/test_extraction_integration.py --ignore=tests/test_bulk_company_basics.py
```

Run individual tests with `.venv/bin/python -m pytest tests/<test_file>.py` after checking
their requirements and effects. The full suite includes the tests described below.

## Test Files

### `test_extraction_integration.py`

Integration tests for company facts extraction using real SEC filings.
These tests currently set a placeholder SEC identity in code; replace it with a valid SEC
identity before allowing network requests.

**Key tests:**
- `test_msft_company_facts_extraction` - Parametrized test that verifies extraction produces correct values for 4 known MSFT filings (3 10-Qs and 1 10-K from 2025). These values were manually verified and serve as regression guards.
- `test_msft_10k_uses_fy_not_q4` - Regression test for bug where 10-K filings incorrectly used `fiscal_period='Q4'` instead of `'FY'`
- `test_msft_10q_balance_sheet_not_none` - Regression test for bug where instant (balance sheet) facts returned None due to incorrect fiscal_period filtering

**If these tests fail:**
1. Check if there's a regression in the extraction logic (most likely)
2. Check if the SEC corrected the filing (rare)
3. Check if MSFT amended the filing (look for `/A` forms)

## Test Data

The test fixtures use real MSFT filings:
- `0001193125-25-256321` - 10-Q for period 2025-09-30 (Q1 FY2026)
- `0000950170-25-100235` - 10-K for period 2025-06-30 (FY2025)
- `0000950170-25-061046` - 10-Q for period 2025-03-31 (Q3 FY2025)
- `0000950170-25-010491` - 10-Q for period 2024-12-31 (Q2 FY2025)

These filings are fetched from SEC or local storage during test runs (network access required if not cached).

### `test_bulk_company_basics.py`

These tests read the MSFT Company Facts file and ticker reference under
`~/data/edgar/`; they require that cache to exist. Their output is written to pytest's
temporary directories.
