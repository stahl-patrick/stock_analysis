"""
Integration test for MSFT company facts extraction.

This test verifies that the extraction logic correctly handles real SEC filings.
The test data comes from 4 MSFT filings from 2025 (3 10-Qs and 1 10-K) that were
manually verified to produce correct values.

If this test fails, there is a regression in the extraction logic.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from edgar import Company, set_identity, use_local_storage

from stock_analysis.sec_filings.extract_company_facts import extract_company_facts


# Expected values manually verified on 2026-06-16
MSFT_EXPECTED_FACTS = [
    {
        "accession_number": "0001193125-25-256321",
        "form": "10-Q",
        "period_of_report": "2025-09-30",
        "fiscal_period": "Q1",
        "fiscal_quarter": "1",
        "facts": {
            "revenue": 77673000000.0,
            "net_income": 27747000000.0,
            "total_assets": 636351000000.0,
            "total_liabilities": 273275000000.0,
            "stockholders_equity": 363076000000.0,
            "operating_cash_flow": 45057000000.0,
        },
    },
    {
        "accession_number": "0000950170-25-100235",
        "form": "10-K",
        "period_of_report": "2025-06-30",
        "fiscal_period": "FY",
        "fiscal_quarter": "4",
        "facts": {
            "revenue": 281724000000.0,
            "net_income": 101832000000.0,
            "total_assets": 619003000000.0,
            "total_liabilities": 275524000000.0,
            "stockholders_equity": 343479000000.0,
            "operating_cash_flow": 136162000000.0,
        },
    },
    {
        "accession_number": "0000950170-25-061046",
        "form": "10-Q",
        "period_of_report": "2025-03-31",
        "fiscal_period": "Q3",
        "fiscal_quarter": "3",
        "facts": {
            "revenue": 70066000000.0,
            "net_income": 25824000000.0,
            "total_assets": 562624000000.0,
            "total_liabilities": 240733000000.0,
            "stockholders_equity": 321891000000.0,
            "operating_cash_flow": 37044000000.0,
        },
    },
    {
        "accession_number": "0000950170-25-010491",
        "form": "10-Q",
        "period_of_report": "2024-12-31",
        "fiscal_period": "Q2",
        "fiscal_quarter": "2",
        "facts": {
            "revenue": 69632000000.0,
            "net_income": 24108000000.0,
            "total_assets": 533898000000.0,
            "total_liabilities": 231203000000.0,
            "stockholders_equity": 302695000000.0,
            "operating_cash_flow": 22291000000.0,
        },
    },
]


@pytest.fixture(scope="module")
def setup_edgar():
    """Configure edgar for testing."""
    set_identity("test@example.com")
    local_storage_path = Path("~/data/edgar").expanduser()
    if local_storage_path.exists():
        use_local_storage(local_storage_path, allow_network_fallback=True)


@pytest.mark.parametrize("expected", MSFT_EXPECTED_FACTS)
def test_msft_company_facts_extraction(setup_edgar, expected):
    """
    Test that extraction produces correct values for known MSFT filings.

    This is a regression test. If values change, either:
    1. There's a bug in the extraction logic (fiscal_period handling, concept
       mapping, period matching, span selection)
    2. The SEC corrected the filing (rare)
    3. MSFT amended the filing (check for /A forms)
    """
    # Get the specific filing by accession number
    company = Company("MSFT")
    filings = company.get_filings(form=expected["form"], filing_date="2025-01-01:2025-12-31")
    filing = next((f for f in filings if f.accession_number == expected["accession_number"]), None)

    assert filing is not None, f"Filing {expected['accession_number']} not found"

    # Extract company facts
    company_facts = extract_company_facts(filing)

    # Verify metadata
    assert company_facts.form == expected["form"]
    assert company_facts.period_of_report == expected["period_of_report"]
    assert company_facts.fiscal_period == expected["fiscal_period"]
    assert company_facts.fiscal_quarter == expected["fiscal_quarter"]

    # Verify no extraction errors for the original core facts. Extended facts
    # added later (e.g. sga_expense, goodwill_impairment) are best-effort: not
    # every filer tags them, so they may legitimately have extraction errors.
    core_errors = {
        fact_name: reason
        for fact_name, reason in company_facts.extraction_errors.items()
        if fact_name in expected["facts"]
    }
    assert not core_errors, (
        f"Extraction errors for {expected['accession_number']}: {core_errors}"
    )

    # Verify fact values
    for fact_name, expected_value in expected["facts"].items():
        actual_value = company_facts.facts.get(fact_name)
        assert actual_value == expected_value, (
            f"Mismatch in {fact_name} for {expected['accession_number']}: "
            f"expected {expected_value}, got {actual_value}"
        )


def test_msft_10k_uses_fy_not_q4():
    """
    Regression test: 10-K filings must use fiscal_period='FY', not 'Q4'.

    This was a bug fixed on 2026-06-16 where 10-K facts were filtered by
    fiscal_period='Q4' but annual facts are tagged 'FY', causing all-None
    extraction.
    """
    set_identity("test@example.com")
    company = Company("MSFT")
    filings = company.get_filings(form="10-K", filing_date="2025-01-01:2025-12-31")
    filing = filings.latest()

    company_facts = extract_company_facts(filing)

    assert company_facts.fiscal_period == "FY", "10-K must use fiscal_period='FY'"
    assert company_facts.fiscal_quarter == "4", "10-K fiscal_quarter must be '4' for easier grouping"
    assert company_facts.facts["revenue"] is not None, "10-K revenue must not be None"
    assert company_facts.facts["net_income"] is not None, "10-K net_income must not be None"


def test_msft_10q_balance_sheet_not_none():
    """
    Regression test: 10-Q instant facts (assets/liabilities) must not be None.

    This was a bug fixed on 2026-06-16 where instant (balance sheet) facts
    were filtered by fiscal_period, but instant facts have no fiscal_period
    value, causing None results.
    """
    set_identity("test@example.com")
    company = Company("MSFT")
    filings = company.get_filings(form="10-Q", filing_date="2025-01-01:2025-12-31")
    filing = filings.latest()

    company_facts = extract_company_facts(filing)

    assert company_facts.facts["total_assets"] is not None, "10-Q total_assets must not be None"
    assert company_facts.facts["total_liabilities"] is not None, "10-Q total_liabilities must not be None"
    assert company_facts.facts["stockholders_equity"] is not None, "10-Q stockholders_equity must not be None"
