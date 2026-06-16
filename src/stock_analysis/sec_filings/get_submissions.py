from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

from edgar import Company, get_current_filings


@dataclass(frozen=True)
class Submission:
    filing: Any
    company_ticker: str | None = None

    @property
    def submission_number(self) -> str:
        accession_number = getattr(self.filing, "accession_number", None) or getattr(self.filing, "accession_no")
        return str(accession_number)


def get_submissions(
    *,
    forms: str | Sequence[str],
    tickers: str | Sequence[str] | None = None,
    filing_date: str | None = None,
    latest: bool = False,
    current: bool = False,
    current_page_size: int | None = 40,
) -> list[Submission]:
    form_list = _as_list(forms)

    if current:
        return _get_current_submissions(form_list=form_list, page_size=current_page_size)

    ticker_list = _as_list(tickers)
    if not ticker_list:
        raise ValueError("tickers is required unless current=True")

    submissions: list[Submission] = []
    for ticker in ticker_list:
        company = Company(ticker)
        filings = company.get_filings(form=form_list, filing_date=filing_date)
        selected = filings.latest() if latest else filings
        submissions.extend(
            Submission(filing=filing, company_ticker=str(ticker).upper())
            for filing in _as_filing_list(selected)
        )

    return submissions


def _get_current_submissions(form_list: list[str], page_size: int | None) -> list[Submission]:
    submissions: list[Submission] = []
    for form in form_list:
        filings = get_current_filings(form=form, page_size=page_size)
        submissions.extend(Submission(filing=filing) for filing in _as_filing_list(filings))
    return submissions


def _as_list(value: str | Sequence[str] | None) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return list(value)


def _as_filing_list(filings: Any) -> list[Any]:
    if filings is None:
        return []
    if isinstance(filings, list):
        return filings
    try:
        return list(filings)
    except TypeError:
        return [filings]