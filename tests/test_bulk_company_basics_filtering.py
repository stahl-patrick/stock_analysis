from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import polars as pl

from stock_analysis.sec_filings.extract_bulk_company_basics import extract_bulk_company_basics


_MANDATORY_TAGS = (
    ("Revenues", 1_000.0),
    ("NetIncomeLoss", 100.0),
    ("OperatingIncomeLoss", 150.0),
    ("NetCashProvidedByUsedInOperatingActivities", 120.0),
)


def _make_company_facts(cik: int, year: int) -> dict[str, Any]:
    """Build a minimal synthetic CIK payload with 4 contiguous calendar quarters."""
    quarters = [
        (date(year, 1, 1), date(year, 3, 31), "10-Q", "Q1"),
        (date(year, 4, 1), date(year, 6, 30), "10-Q", "Q2"),
        (date(year, 7, 1), date(year, 9, 30), "10-Q", "Q3"),
        (date(year, 10, 1), date(year, 12, 31), "10-K", "Q4"),
    ]
    us_gaap: dict[str, Any] = {}
    for concept, base_value in _MANDATORY_TAGS:
        records = []
        for idx, (start, end, form, fp) in enumerate(quarters, start=1):
            filed = end + timedelta(days=30)
            records.append(
                {
                    "start": start.isoformat(),
                    "end": end.isoformat(),
                    "filed": filed.isoformat(),
                    "form": form,
                    "accn": f"{cik:010d}-{year % 100:02d}-{idx:06d}",
                    "fy": year,
                    "fp": fp,
                    "val": base_value * idx,
                }
            )
        us_gaap[concept] = {"label": concept, "units": {"USD": records}}
    return {"cik": cik, "entityName": f"Synthetic {cik}", "facts": {"us-gaap": us_gaap}}


def _write_cik(directory: Path, cik: int, year: int) -> None:
    (directory / f"CIK{cik:010d}.json").write_text(json.dumps(_make_company_facts(cik, year)))


def test_default_extracts_unlisted_cik_without_ticker_reference(tmp_path: Path) -> None:
    source_dir = tmp_path / "companyfacts"
    source_dir.mkdir()
    _write_cik(source_dir, 123456, 2022)

    missing_reference = tmp_path / "does_not_exist" / "company_tickers.json"
    output_path = tmp_path / "basics.parquet"
    summary = extract_bulk_company_basics(
        company_facts_path=source_dir,
        output_path=output_path,
        ticker_reference_path=missing_reference,
    )

    assert summary.companies_written == 1
    assert summary.companies_skipped == 0
    assert summary.skip_reasons == {}
    basics = pl.read_parquet(output_path)
    assert basics["cik"].unique().to_list() == ["0000123456"]
    assert basics.height == 4


def test_publicly_traded_only_skips_unlisted_cik(tmp_path: Path) -> None:
    source_dir = tmp_path / "companyfacts"
    source_dir.mkdir()
    _write_cik(source_dir, 111111, 2024)
    _write_cik(source_dir, 222222, 2024)

    reference_path = tmp_path / "company_tickers.json"
    reference_path.write_text(
        json.dumps({"0": {"cik_str": 111111, "ticker": "LIST", "title": "Listed Co"}})
    )

    output_path = tmp_path / "basics.parquet"
    summary = extract_bulk_company_basics(
        company_facts_path=source_dir,
        output_path=output_path,
        ticker_reference_path=reference_path,
        publicly_traded_only=True,
    )

    assert summary.source_files == 2
    assert summary.companies_written == 1
    assert summary.companies_skipped == 1
    assert summary.skip_reasons == {"not_publicly_traded": 1}
    basics = pl.read_parquet(output_path)
    assert basics["cik"].unique().to_list() == ["0000111111"]
