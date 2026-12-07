"""Unit tests for the Schedule 13D/13G beneficial-owner extractor.

Fakes mimic edgartools' `Schedule13D`/`Schedule13G` surface (`issuer_info`,
`reporting_persons`, `has_structured_data`). Deterministic and offline; the live API was
verified separately.
"""
from __future__ import annotations

from dataclasses import dataclass

from stock_analysis.sec_filings.extract_beneficial_owners import extract_beneficial_owners


@dataclass
class _Issuer:
    cik: str
    name: str
    cusip: str


@dataclass
class _Person:
    name: str
    cik: str
    percent_of_class: float
    aggregate_amount: int
    type_of_reporting_person: str


class _Schedule:
    def __init__(self, issuer, persons, has_structured_data, event_date, is_amendment):
        self.issuer_info = issuer
        self.security_info = None
        self.reporting_persons = persons
        self.has_structured_data = has_structured_data
        self.event_date = event_date
        self.is_amendment = is_amendment


class _Filing:
    def __init__(self, schedule, form):
        self.cik = 320193
        self.filing_date = "2025-02-14"
        self.accession_no = "0000000000-25-000001"
        self.form = form
        self._schedule = schedule

    def obj(self):
        return self._schedule


def test_activist_flag_and_fields_for_structured_13d():
    schedule = _Schedule(
        _Issuer(cik="0000320193", name="APPLE INC", cusip="037833100"),
        [_Person("ACTIVIST FUND LP", "0001111111", 6.5, 1000000, "PN")],
        has_structured_data=True,
        event_date="2025-02-10",
        is_amendment=False,
    )
    rows = extract_beneficial_owners(_Filing(schedule, "SC 13D"))
    assert len(rows) == 1
    r = rows[0]
    assert r["is_activist"] is True  # 13D
    assert r["issuer_cik"] == "0000320193"
    assert r["cusip"] == "037833100"
    assert r["holder_name"] == "ACTIVIST FUND LP"
    assert r["percent_of_class"] == 6.5
    assert r["shares"] == 1000000
    assert r["has_structured_data"] is True
    assert r["event_date"] == "2025-02-10"


def test_passive_13g_sets_is_activist_false():
    schedule = _Schedule(
        _Issuer(cik="0000320193", name="APPLE INC", cusip="037833100"),
        [_Person("VANGUARD GROUP INC", "0000102909", 8.1, 1230000000, "IA")],
        has_structured_data=True,
        event_date="2025-01-31",
        is_amendment=True,
    )
    rows = extract_beneficial_owners(_Filing(schedule, "SC 13G/A"))
    assert rows[0]["is_activist"] is False  # 13G
    assert rows[0]["is_amendment"] is True


def test_activist_flag_uses_post_2024_form_names():
    schedule = _Schedule(
        _Issuer(cik="0000320193", name="APPLE INC", cusip="037833100"),
        [_Person("ACTIVIST FUND LP", "0001111111", 6.5, 1000000, "PN")],
        has_structured_data=True,
        event_date="2025-02-10",
        is_amendment=True,
    )
    assert extract_beneficial_owners(_Filing(schedule, "SCHEDULE 13D/A"))[0]["is_activist"] is True
    assert extract_beneficial_owners(_Filing(schedule, "SCHEDULE 13G"))[0]["is_activist"] is False


def test_identity_only_older_filing_degrades_gracefully():
    """An unstructured (pre-2025) filing yields identity rows with zero/None numerics."""
    schedule = _Schedule(
        _Issuer(cik="0000320193", name="APPLE INC", cusip=""),
        [_Person("BERKSHIRE HATHAWAY INC", "0001067983", 0.0, 0, "")],
        has_structured_data=False,
        event_date=None,
        is_amendment=True,
    )
    rows = extract_beneficial_owners(_Filing(schedule, "SC 13G/A"))
    r = rows[0]
    assert r["has_structured_data"] is False
    assert r["holder_name"] == "BERKSHIRE HATHAWAY INC"
    assert r["percent_of_class"] == 0.0
    assert r["cusip"] is None  # empty string normalized to None
    assert r["type_of_reporting_person"] is None


def test_unparseable_or_none_obj_returns_empty_list():
    class _BrokenFiling:
        def obj(self):
            raise ValueError("missing XML")

    class _NoneFiling:
        def obj(self):
            return None

    assert extract_beneficial_owners(_BrokenFiling()) == []
    assert extract_beneficial_owners(_NoneFiling()) == []

