"""Unit tests for the Form 4 insider-transaction extractor.

Uses lightweight fakes that mimic the edgartools `Form4.get_ownership_summary()` API
surface, so the test is deterministic and offline — it validates this project's mapping,
not edgartools' parser (the real API was verified separately against live filings).
"""
from __future__ import annotations

from dataclasses import dataclass

from stock_analysis.sec_filings.extract_insider_transactions import (
    extract_insider_transactions,
)


@dataclass
class _Txn:
    code: str
    transaction_type: str
    is_10b5_1_plan: bool
    is_derivative: bool
    security_title: str
    shares_numeric: float | None
    price_numeric: float | None
    value_numeric: float | None


@dataclass
class _Summary:
    issuer_name: str
    issuer_ticker: str
    insider_name: str
    position: str
    reporting_date: str
    transactions: list


class _Form4:
    def __init__(self, summary):
        self._summary = summary

    def get_ownership_summary(self):
        return self._summary


class _Filing:
    def __init__(self, summary):
        self.cik = 789019
        self.filing_date = "2026-09-02"
        self.accession_no = "0000789019-26-000161"
        self.form = "4"
        self._form4 = _Form4(summary)

    def obj(self):
        return self._form4


def _filing_with(transactions):
    return _Filing(
        _Summary(
            issuer_name="MICROSOFT CORP",
            issuer_ticker="MSFT",
            insider_name="Satya Nadella",
            position="Chief Executive Officer",
            reporting_date="2026-09-01",
            transactions=transactions,
        )
    )


def test_one_row_per_transaction_with_metadata():
    filing = _filing_with(
        [
            _Txn("P", "purchase", False, False, "Common Stock", 100.0, 400.0, 40000.0),
            _Txn("S", "sale", True, False, "Common Stock", 50.0, 410.0, 20500.0),
        ]
    )
    rows = extract_insider_transactions(filing)
    assert len(rows) == 2
    r0 = rows[0]
    assert r0["issuer_cik"] == "0000789019"  # zero-padded to 10
    assert r0["issuer_ticker"] == "MSFT"
    assert r0["insider_name"] == "Satya Nadella"
    assert r0["transaction_date"] == "2026-09-01"  # reporting_date
    assert r0["filing_date"] == "2026-09-02"
    assert r0["accession_number"] == "0000789019-26-000161"
    assert r0["shares"] == 100.0 and r0["value"] == 40000.0


def test_open_market_purchase_flag_matches_code_p():
    filing = _filing_with(
        [
            _Txn("P", "purchase", False, False, "Common Stock", 1.0, 1.0, 1.0),
            _Txn("S", "sale", False, False, "Common Stock", 1.0, 1.0, 1.0),
            _Txn("A", "award", False, False, "Common Stock", 1.0, None, None),
        ]
    )
    rows = extract_insider_transactions(filing)
    flags = {r["transaction_code"]: r["is_open_market_purchase"] for r in rows}
    assert flags == {"P": True, "S": False, "A": False}


def test_empty_transactions_returns_empty_list():
    assert extract_insider_transactions(_filing_with([])) == []


def test_unparseable_or_none_obj_returns_empty_list():
    class _BrokenFiling:
        def obj(self):
            raise ValueError("missing XML")

    class _NoneFiling:
        def obj(self):
            return None

    assert extract_insider_transactions(_BrokenFiling()) == []
    assert extract_insider_transactions(_NoneFiling()) == []

