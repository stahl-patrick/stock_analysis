from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import polars as pl

from stock_analysis.sec_filings.extract_bulk_company_basics import extract_bulk_company_basics

_CONCEPTS = {
    "revenue": "Revenues",
    "net_income": "NetIncomeLoss",
    "operating_income": "OperatingIncomeLoss",
    "operating_cash_flow": "NetCashProvidedByUsedInOperatingActivities",
}


def _fact(start: str, end: str, value: float, accession: str, fy: int, fp: str, form: str, filed: str) -> dict:
    return {
        "start": start, "end": end, "val": value, "accn": accession,
        "fy": fy, "fp": fp, "form": form, "filed": filed,
    }


def _facts(metric: str) -> list[dict]:
    q1, q2, q3 = ("2023-01-01", "2023-03-31"), ("2023-04-01", "2023-06-30"), ("2023-07-01", "2023-09-30")
    facts = [
        _fact(*q2, 110, "A2", 2023, "Q2", "10-Q", "2023-08-04"),
        _fact("2023-01-01", "2023-06-30", 210, "A2", 2023, "Q2", "10-Q", "2023-08-04"),
        _fact(*q3, 120, "A3", 2023, "Q3", "10-Q", "2023-11-03"),
        _fact("2023-01-01", "2023-09-30", 330, "A3", 2023, "Q3", "10-Q", "2023-11-03"),
        _fact("2023-01-01", "2023-12-31", 460, "A4", 2023, "FY", "10-K", "2024-02-20"),
        _fact("2024-01-01", "2024-03-31", 140, "A5", 2024, "Q1", "10-Q", "2024-05-03"),
        # Next year's 10-Q repeats Q1 2023 as a restated comparative column.
        _fact(*q1, 105, "A5", 2024, "Q1", "10-Q", "2024-05-03"),
        # A fact filed before its own period end is a data error, never the first report.
        _fact("2024-01-01", "2024-03-31", 140, "BAD", 2024, "Q1", "10-Q", "2024-03-01"),
        _fact("2024-04-01", "2024-06-30", 150, "A6", 2024, "Q2", "10-Q", "2024-08-02"),
        _fact(*q2, 112, "A6", 2024, "Q2", "10-Q", "2024-08-02"),
    ]
    if metric != "operating_cash_flow":
        # Operating cash flow was not tagged in the original Q1 2023 10-Q.
        facts.append(_fact(*q1, 100, "A1", 2023, "Q1", "10-Q", "2023-05-05"))
    return facts


def test_bulk_basics_filing_date_is_first_report_of_the_quarter(tmp_path: Path) -> None:
    payload = {
        "cik": 1234567,
        "facts": {
            "us-gaap": {
                concept: {"label": concept, "units": {"USD": _facts(metric)}}
                for metric, concept in _CONCEPTS.items()
            }
        },
    }
    source_directory = tmp_path / "companyfacts"
    source_directory.mkdir()
    (source_directory / "CIK0001234567.json").write_text(json.dumps(payload))

    summary = extract_bulk_company_basics(
        source_directory, tmp_path / "basics.parquet", publicly_traded_only=False
    )
    rows = {
        row["period_end"]: row
        for row in pl.read_parquet(summary.output_path)
        .select("period_end", "filing_date", "submission_number", "form", "revenue")
        .to_dicts()
    }

    def provenance(period_end: date) -> tuple:
        row = rows[period_end]
        return row["filing_date"], row["submission_number"], row["form"]

    # A later comparative restates the value but not when the quarter was first reported.
    assert provenance(date(2023, 6, 30)) == (date(2023, 8, 4), "A2", "10-Q")
    assert rows[date(2023, 6, 30)]["revenue"] == 112
    assert provenance(date(2023, 9, 30)) == (date(2023, 11, 3), "A3", "10-Q")
    # Q4 is derived from the 10-K and first known when the 10-K was filed.
    assert provenance(date(2023, 12, 31)) == (date(2024, 2, 20), "A4", "10-K")
    assert provenance(date(2024, 3, 31)) == (date(2024, 5, 3), "A5", "10-Q")
    # Available only once all mandatory flow metrics were reported; the value stays the
    # latest (restated) one.
    assert provenance(date(2023, 3, 31)) == (date(2024, 5, 3), "A5", "10-Q")
    assert rows[date(2023, 3, 31)]["revenue"] == 105


def test_bulk_basics_derive_a_quarter_across_a_retagged_concept(tmp_path: Path) -> None:
    """A filer that moves a line to another synonym tag mid-year keeps its quarter, but
    a tag that reports a different amount for the same period is never combined."""
    def series(concept_ytd: str, concept_fy: str, extra: dict | None = None) -> dict:
        facts = {
            concept_ytd: [
                _fact("2023-01-01", "2023-03-31", 100, "Q1", 2023, "Q1", "10-Q", "2023-05-05"),
                _fact("2023-01-01", "2023-06-30", 210, "Q2", 2023, "Q2", "10-Q", "2023-08-04"),
                _fact("2023-01-01", "2023-09-30", 330, "Q3", 2023, "Q3", "10-Q", "2023-11-03"),
                _fact("2024-01-01", "2024-03-31", 140, "Q5", 2024, "Q1", "10-Q", "2024-05-03"),
            ],
        }
        facts.setdefault(concept_fy, []).append(
            _fact("2023-01-01", "2023-12-31", 460, "K", 2023, "FY", "10-K", "2024-02-20")
        )
        for concept, records in (extra or {}).items():
            facts.setdefault(concept, []).extend(records)
        return {c: {"label": c, "units": {"USD": r}} for c, r in facts.items()}

    revenue = series(
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
    )
    # A different measure (Revenues) for overlapping periods must not be treated as an alias.
    conflicting = {"Revenues": [_fact("2023-01-01", "2023-03-31", 150, "Q1", 2023, "Q1", "10-Q", "2023-05-05")]}
    payload = {"cik": 7654321, "facts": {"us-gaap": {
        **revenue,
        **series("NetIncomeLoss", "NetIncomeLoss"),
        **series("OperatingIncomeLoss", "OperatingIncomeLoss"),
        **series("NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByUsedInOperatingActivities"),
    }}}
    source_directory = tmp_path / "companyfacts"
    source_directory.mkdir()
    (source_directory / "CIK0007654321.json").write_text(json.dumps(payload))
    summary = extract_bulk_company_basics(source_directory, tmp_path / "basics.parquet", publicly_traded_only=False)
    revenue_by_period = dict(pl.read_parquet(summary.output_path).select("period_end", "revenue").iter_rows())
    assert revenue_by_period[date(2023, 12, 31)] == 130

    # Tags that disagreed years earlier (e.g. while there were discontinued operations)
    # can still be aliases around the missing quarter.
    old_disagreement = {
        "RevenueFromContractWithCustomerExcludingAssessedTax": [_fact("2019-01-01", "2019-03-31", 50, "O1", 2019, "Q1", "10-Q", "2019-05-05")],
        "RevenueFromContractWithCustomerIncludingAssessedTax": [_fact("2019-01-01", "2019-03-31", 60, "O2", 2019, "Q1", "10-Q", "2019-05-05")],
    }
    for concept, records in old_disagreement.items():
        payload["facts"]["us-gaap"][concept]["units"]["USD"].extend(records)
    (source_directory / "CIK0007654321.json").write_text(json.dumps(payload))
    summary = extract_bulk_company_basics(source_directory, tmp_path / "basics1.parquet", publicly_traded_only=False)
    revenue_by_period = dict(pl.read_parquet(summary.output_path).select("period_end", "revenue").iter_rows())
    assert revenue_by_period[date(2023, 12, 31)] == 130

    # A tag restated around the gap (e.g. after a spin-off) signals a changed basis, so
    # combining it with another tag could mix measures: the gap stays unfilled.
    restated = _fact("2023-01-01", "2023-06-30", 190, "R", 2024, "Q2", "10-Q", "2024-08-02")
    payload["facts"]["us-gaap"]["RevenueFromContractWithCustomerExcludingAssessedTax"]["units"]["USD"].append(restated)
    (source_directory / "CIK0007654321.json").write_text(json.dumps(payload))
    summary = extract_bulk_company_basics(source_directory, tmp_path / "basics_r.parquet", publicly_traded_only=False)
    assert summary.skip_reasons == {"non_contiguous_common_quarters": 1}
    payload["facts"]["us-gaap"]["RevenueFromContractWithCustomerExcludingAssessedTax"]["units"]["USD"].remove(restated)

    payload["facts"]["us-gaap"].update(
        {c: {"label": c, "units": {"USD": r}} for c, r in conflicting.items()}
    )
    (source_directory / "CIK0007654321.json").write_text(json.dumps(payload))
    summary = extract_bulk_company_basics(source_directory, tmp_path / "basics2.parquet", publicly_traded_only=False)
    assert summary.skip_reasons == {"non_contiguous_common_quarters": 1}


def test_bulk_basics_keep_the_latest_contiguous_run_after_a_gap(tmp_path: Path) -> None:
    quarters = [  # Q2 2022 is missing for every metric
        ("2022-01-01", "2022-03-31", "2022-05-05"),
        ("2022-07-01", "2022-09-30", "2022-11-04"),
        ("2022-10-01", "2022-12-31", "2023-02-20"),
        ("2023-01-01", "2023-03-31", "2023-05-05"),
        ("2023-04-01", "2023-06-30", "2023-08-04"),
    ]
    facts = [_fact(start, end, 100 + i, f"A{i}", 2022, "Q1", "10-Q", filed) for i, (start, end, filed) in enumerate(quarters)]
    payload = {"cik": 1111111, "facts": {"us-gaap": {
        concept: {"label": concept, "units": {"USD": facts}} for concept in _CONCEPTS.values()
    }}}
    source_directory = tmp_path / "companyfacts"
    source_directory.mkdir()
    (source_directory / "CIK0001111111.json").write_text(json.dumps(payload))

    summary = extract_bulk_company_basics(source_directory, tmp_path / "basics.parquet", publicly_traded_only=False)

    assert summary.companies_written == 1
    assert pl.read_parquet(summary.output_path)["period_end"].to_list() == [
        date(2022, 9, 30), date(2022, 12, 31), date(2023, 3, 31), date(2023, 6, 30),
    ]


def test_bulk_basics_resolve_share_count_fallbacks_in_order(tmp_path: Path) -> None:
    quarters = [
        ("2023-01-01", "2023-03-31", "2023-05-05", "Q1", "A1"),
        ("2023-04-01", "2023-06-30", "2023-08-04", "Q2", "A2"),
        ("2023-07-01", "2023-09-30", "2023-11-03", "Q3", "A3"),
        ("2023-10-01", "2023-12-31", "2024-02-20", "FY", "A4"),
        ("2024-01-01", "2024-03-31", "2024-05-03", "Q1", "A5"),
    ]
    facts = {
        concept: [
            _fact(start, end, 100 + i, accession, 2023, period, "10-K" if period == "FY" else "10-Q", filed)
            for i, (start, end, filed, period, accession) in enumerate(quarters)
        ]
        for concept in _CONCEPTS.values()
    }
    facts["CommonStockSharesOutstanding"] = [
        {
            "end": "2023-03-31", "val": shares, "accn": "A1", "fy": 2023,
            "fp": "Q1", "form": "10-Q", "filed": "2023-05-05",
        }
        for shares in (40_000_000, 50_000_000)
    ]
    facts["EntityCommonStockSharesOutstanding"] = [
        {
            "end": "2023-08-05", "val": shares, "accn": "A2", "fy": 2023,
            "fp": "Q2", "form": "10-Q", "filed": "2023-08-04",
        }
        for shares in (100_000_000, 150_000_000)
    ]
    facts["WeightedAverageNumberOfDilutedSharesOutstanding"] = [
        {
            "start": "2023-10-01", "end": "2023-12-31", "val": 220_000_000,
            "accn": "A4", "fy": 2023, "fp": "FY", "form": "10-K", "filed": "2024-02-20",
        }
    ]
    payload = {
        "cik": 7654321,
        "facts": {
            "us-gaap": {
                concept: {"label": concept, "units": {
                    "shares" if "Shares" in concept or concept == "CommonStockSharesOutstanding"
                    else "USD": records
                }}
                for concept, records in facts.items()
                if concept != "EntityCommonStockSharesOutstanding"
            },
            "dei": {
                "EntityCommonStockSharesOutstanding": {
                    "label": "EntityCommonStockSharesOutstanding",
                    "units": {"shares": facts["EntityCommonStockSharesOutstanding"]},
                }
            },
        },
    }
    source_directory = tmp_path / "companyfacts"
    source_directory.mkdir()
    (source_directory / "CIK0007654321.json").write_text(json.dumps(payload))

    summary = extract_bulk_company_basics(
        source_directory, tmp_path / "basics.parquet", publicly_traded_only=False
    )
    rows = pl.read_parquet(summary.output_path).select(
        "period_end", "common_shares_outstanding", "shares_source"
    ).to_dicts()

    assert rows == [
        {
            "period_end": date(2023, 3, 31),
            "common_shares_outstanding": 90_000_000,
            "shares_source": "us-gaap:CommonStockSharesOutstanding",
        },
        {
            "period_end": date(2023, 6, 30),
            "common_shares_outstanding": 250_000_000,
            "shares_source": "dei:EntityCommonStockSharesOutstanding",
        },
        {
            "period_end": date(2023, 9, 30),
            "common_shares_outstanding": 250_000_000,
            "shares_source": "carry_forward",
        },
        {
            "period_end": date(2023, 12, 31),
            "common_shares_outstanding": 220_000_000,
            "shares_source": (
                "weighted_average_diluted:us-gaap:WeightedAverageNumberOfDilutedSharesOutstanding"
            ),
        },
        {
            "period_end": date(2024, 3, 31),
            "common_shares_outstanding": None,
            "shares_source": None,
        },
    ]
