from __future__ import annotations

from typing import Any


def _unwrap(submission_or_filing: Any) -> Any:
    """Accept a `Submission` (with `.filing`) or a raw `Filing`."""
    return getattr(submission_or_filing, "filing", submission_or_filing)


def _accession(filing: Any) -> str:
    return str(getattr(filing, "accession_number", None) or getattr(filing, "accession_no"))


def extract_beneficial_owners(submission_or_filing: Any) -> list[dict[str, Any]]:
    """Extract one row per reporting person from a single Schedule 13D/13G filing.

    Pure function over one filing (no IO, no filing selection, mappable). Uses edgartools'
    `Schedule13D`/`Schedule13G` via `filing.obj()`. 13D signals activist intent; 13G is a
    passive/large-holder report — captured in `is_activist` (True for 13D).

    Caveat: share/percent numerics are only populated for filings with structured XML data
    (SEC's post-2024 13D/G modernization, filed as `SCHEDULE 13D`/`SCHEDULE 13G`). Older
    `SC 13D`/`SC 13G` filings parse to identity-only rows (issuer + holder name, None
    numerics); `has_structured_data` flags which is which.

    Returns `[]` for a filing with no reporting persons.
    """
    filing = _unwrap(submission_or_filing)
    try:
        schedule = filing.obj()
    except Exception:
        return []
    if schedule is None:
        return []

    issuer = getattr(schedule, "issuer_info", None)
    security = getattr(schedule, "security_info", None)
    cusip = (getattr(issuer, "cusip", None) or getattr(security, "cusip", None)) or None
    issuer_cik = str(getattr(issuer, "cik", "") or "").zfill(10)

    form = getattr(filing, "form", "") or ""
    is_activist = form.startswith(("SCHEDULE 13D", "SC 13D"))
    has_structured_data = bool(getattr(schedule, "has_structured_data", False))
    event_date = getattr(schedule, "event_date", None) or getattr(schedule, "date_of_event", None)
    filing_date = getattr(filing, "filing_date", None)
    accession_number = _accession(filing)

    rows: list[dict[str, Any]] = []
    for person in getattr(schedule, "reporting_persons", None) or []:
        rows.append(
            {
                "issuer_cik": issuer_cik,
                "issuer_name": getattr(issuer, "name", None),
                "cusip": cusip,
                "holder_name": getattr(person, "name", None),
                "holder_cik": getattr(person, "cik", None) or None,
                "percent_of_class": getattr(person, "percent_of_class", None),
                "shares": getattr(person, "aggregate_amount", None),
                "type_of_reporting_person": getattr(person, "type_of_reporting_person", None) or None,
                "is_activist": is_activist,
                "is_amendment": bool(getattr(schedule, "is_amendment", False)),
                "has_structured_data": has_structured_data,
                "event_date": str(event_date) if event_date else None,
                "filing_date": str(filing_date) if filing_date else None,
                "accession_number": accession_number,
                "form": form,
            }
        )
    return rows
