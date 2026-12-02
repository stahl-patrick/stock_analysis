from __future__ import annotations

from typing import Any


def _unwrap(submission_or_filing: Any) -> tuple[Any, str | None]:
    """Accept a `Submission` (with `.filing`/`.company_ticker`) or a raw `Filing`."""
    filing = getattr(submission_or_filing, "filing", submission_or_filing)
    ticker = getattr(submission_or_filing, "company_ticker", None)
    return filing, ticker


def _accession(filing: Any) -> str:
    return str(getattr(filing, "accession_number", None) or getattr(filing, "accession_no"))


def extract_insider_transactions(submission_or_filing: Any) -> list[dict[str, Any]]:
    """Extract one row per reported transaction from a single Form 4 (insider) filing.

    Pure function over one filing (same contract as `extract_company_facts`: no IO, no
    filing selection, safe to map over many). Uses edgartools'
    `Form4.get_ownership_summary()`.

    `transaction_date` is the filing's `reporting_date`. Form 4 must be filed within two
    business days of the transaction, so for the common single-date filing this equals the
    transaction date; multi-date filings collapse to the report date (a known simplification
    — the summary API does not expose per-line dates). `is_open_market_purchase` marks
    transaction code 'P'; all codes are kept so sells/awards/exercises remain available.

    Returns `[]` for a filing with no parsed transactions.
    """
    filing, ticker = _unwrap(submission_or_filing)
    try:
        form4 = filing.obj()
    except Exception:
        return []
    if form4 is None:
        return []
    summary = form4.get_ownership_summary()
    if summary is None:
        return []

    issuer_cik = str(getattr(filing, "cik", "") or "").zfill(10)
    reporting_date = getattr(summary, "reporting_date", None)
    filing_date = getattr(filing, "filing_date", None)
    accession_number = _accession(filing)
    form = getattr(filing, "form", None)

    rows: list[dict[str, Any]] = []
    for transaction in summary.transactions:
        rows.append(
            {
                "issuer_cik": issuer_cik,
                "issuer_name": summary.issuer_name,
                "issuer_ticker": summary.issuer_ticker or ticker,
                "insider_name": summary.insider_name,
                "insider_position": summary.position,
                "transaction_code": transaction.code,
                "transaction_type": transaction.transaction_type,
                "is_open_market_purchase": transaction.code == "P",
                "is_10b5_1_plan": bool(transaction.is_10b5_1_plan),
                "is_derivative": bool(transaction.is_derivative),
                "security_title": transaction.security_title,
                "shares": transaction.shares_numeric,
                "price_per_share": transaction.price_numeric,
                "value": transaction.value_numeric,
                "transaction_date": str(reporting_date) if reporting_date else None,
                "filing_date": str(filing_date) if filing_date else None,
                "accession_number": accession_number,
                "form": form,
            }
        )
    return rows
