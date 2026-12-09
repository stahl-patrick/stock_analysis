from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


NumericFact = float | int | None


@dataclass(frozen=True)
class CompanyFacts:
    submission_number: str
    cik: str
    company_name: str
    company_ticker: str | None
    form: str
    filing_date: str | None
    period_of_report: str | None
    is_amendment: bool
    fiscal_year: str | None
    fiscal_period: str | None
    fiscal_quarter: str | None
    fiscal_year_end_month: Any | None
    fiscal_year_end_day: Any | None
    facts: dict[str, NumericFact]
    extraction_errors: dict[str, str]
    has_xbrl_financials: bool
    extracted_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    shares_source: str | None = None

    def as_flat_record(self) -> dict[str, Any]:
        record: dict[str, Any] = {
            "submission_number": self.submission_number,
            "accession_number": self.submission_number,
            "cik": self.cik,
            "company_name": self.company_name,
            "company_ticker": self.company_ticker,
            "form": self.form,
            "filing_date": self.filing_date,
            "period_of_report": self.period_of_report,
            "is_amendment": self.is_amendment,
            "fiscal_year": self.fiscal_year,
            "fiscal_period": self.fiscal_period,
            "fiscal_quarter": self.fiscal_quarter,
            "fiscal_year_end_month": self.fiscal_year_end_month,
            "fiscal_year_end_day": self.fiscal_year_end_day,
            "has_xbrl_financials": self.has_xbrl_financials,
            "shares_source": self.shares_source,
            "extracted_at": self.extracted_at,
            "extraction_errors_json": json.dumps(self.extraction_errors, ensure_ascii=False, sort_keys=True),
        }
        record.update(self.facts)
        return record