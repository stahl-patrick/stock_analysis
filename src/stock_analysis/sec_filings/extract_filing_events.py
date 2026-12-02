from __future__ import annotations

from typing import Any

TRACKED_8K_ITEMS: dict[str, tuple[str, bool]] = {
    "4.01": ("auditor_change", True),
    "4.02": ("non_reliance_restatement", True),
    "5.02": ("leadership_change", False),
    "2.02": ("earnings_release", False),
}

LATE_FILING_FORMS = frozenset({"NT 10-K", "NT 10-K/A", "NT 10-Q", "NT 10-Q/A"})
EVENT_FORMS = ["8-K", "8-K/A", "NT 10-K", "NT 10-Q"]


def _unwrap(submission_or_filing: Any) -> tuple[Any, str | None]:
    filing = getattr(submission_or_filing, "filing", submission_or_filing)
    ticker = getattr(submission_or_filing, "company_ticker", None)
    return filing, ticker


def _accession(filing: Any) -> str:
    return str(getattr(filing, "accession_number", None) or getattr(filing, "accession_no"))


def _parse_items(raw_items: Any) -> list[str]:
    if raw_items is None:
        return []
    if isinstance(raw_items, str):
        parts = raw_items.split(",")
    elif isinstance(raw_items, (list, tuple, set)):
        parts = [str(part) for part in raw_items]
    else:
        parts = [str(raw_items)]
    return [item.strip() for item in parts if item and item.strip()]


def extract_filing_events(submission_or_filing: Any) -> list[dict[str, Any]]:
    """Extract tracked forensic and corporate events from one 8-K or NT 10-K/Q filing.

    Pure function over one filing (no IO, no filing selection, mappable). Reads only
    submission metadata (`form`, `items`, dates, accession) — no HTML/XBRL parsing.

    Returns `[]` when the filing has no tracked events.
    """
    filing, ticker = _unwrap(submission_or_filing)
    form = str(getattr(filing, "form", "") or "").strip()
    if not form:
        return []

    issuer_cik = str(getattr(filing, "cik", "") or "").zfill(10)
    filing_date = getattr(filing, "filing_date", None)
    report_date = getattr(filing, "report_date", None) or getattr(filing, "period_of_report", None)
    accession_number = _accession(filing)
    items = _parse_items(getattr(filing, "items", None))
    all_items = ",".join(items) if items else None

    base = {
        "issuer_cik": issuer_cik,
        "issuer_ticker": ticker,
        "form": form,
        "filing_date": str(filing_date) if filing_date else None,
        "report_date": str(report_date) if report_date else None,
        "accession_number": accession_number,
        "all_items": all_items,
    }

    if form in LATE_FILING_FORMS:
        return [
            {
                **base,
                "event_type": "late_filing",
                "item_code": None,
                "is_forensic_flag": True,
            }
        ]

    if not form.startswith("8-K"):
        return []

    rows: list[dict[str, Any]] = []
    seen_codes: set[str] = set()
    for code in items:
        if code in TRACKED_8K_ITEMS and code not in seen_codes:
            seen_codes.add(code)
            event_type, is_forensic_flag = TRACKED_8K_ITEMS[code]
            rows.append(
                {
                    **base,
                    "event_type": event_type,
                    "item_code": code,
                    "is_forensic_flag": is_forensic_flag,
                }
            )
    return rows
