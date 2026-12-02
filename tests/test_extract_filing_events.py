from __future__ import annotations

from dataclasses import dataclass

from stock_analysis.sec_filings.extract_filing_events import extract_filing_events
from stock_analysis.sec_filings.get_submissions import Submission


@dataclass
class _Filing:
    cik: int
    form: str
    filing_date: str
    report_date: str | None
    accession_no: str
    items: str | list[str] | None = None


def test_extracts_tracked_8k_items_and_forensic_flags() -> None:
    filing = _Filing(
        cik=789019,
        form="8-K",
        filing_date="2026-08-15",
        report_date="2026-08-14",
        accession_no="0000789019-26-000200",
        items="4.02, 5.02, 9.01",
    )
    rows = extract_filing_events(Submission(filing=filing, company_ticker="MSFT"))
    assert len(rows) == 2
    by_code = {row["item_code"]: row for row in rows}
    assert by_code["4.02"]["event_type"] == "non_reliance_restatement"
    assert by_code["4.02"]["is_forensic_flag"] is True
    assert by_code["5.02"]["event_type"] == "leadership_change"
    assert by_code["5.02"]["is_forensic_flag"] is False
    assert by_code["4.02"]["issuer_cik"] == "0000789019"
    assert by_code["4.02"]["issuer_ticker"] == "MSFT"
    assert by_code["4.02"]["all_items"] == "4.02,5.02,9.01"


def test_extracts_late_filing_nt_forms_as_forensic_flag() -> None:
    filing = _Filing(
        cik=320193,
        form="NT 10-K",
        filing_date="2026-11-01",
        report_date="2026-09-26",
        accession_no="0000320193-26-000101",
        items=None,
    )
    rows = extract_filing_events(filing)
    assert len(rows) == 1
    assert rows[0]["event_type"] == "late_filing"
    assert rows[0]["item_code"] is None
    assert rows[0]["is_forensic_flag"] is True


def test_ignores_untracked_items_and_other_forms() -> None:
    routine_8k = _Filing(
        cik=789019,
        form="8-K",
        filing_date="2026-09-02",
        report_date="2026-09-02",
        accession_no="0000789019-26-000201",
        items=["7.01", "9.01"],
    )
    ten_k = _Filing(
        cik=789019,
        form="10-K",
        filing_date="2026-07-29",
        report_date="2026-06-30",
        accession_no="0000789019-26-000150",
        items="4.02",
    )
    assert extract_filing_events(routine_8k) == []
    assert extract_filing_events(ten_k) == []
