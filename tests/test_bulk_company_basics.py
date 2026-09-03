from __future__ import annotations

import json
from pathlib import Path

import polars as pl
import pytest

from stock_analysis.features.add_trailing_twelve_months import add_trailing_twelve_months
from stock_analysis.sec_filings.extract_bulk_company_basics import extract_bulk_company_basics


def test_bulk_company_basics_matches_known_msft_values(tmp_path: Path) -> None:
    source_path = Path("~/data/edgar/companyfacts/CIK0000789019.json").expanduser()
    source_directory = tmp_path / "companyfacts"
    source_directory.mkdir()
    source_payload = json.loads(source_path.read_text())
    source_payload.pop("cik", None)
    (source_directory / source_path.name).write_text(json.dumps(source_payload))
    (source_directory / "CIK9999999999.json").write_text("not valid JSON")

    output_path = tmp_path / "basics.parquet"
    summary = extract_bulk_company_basics(
        company_facts_path=source_directory,
        output_path=output_path,
        ticker_reference_path=Path("~/data/edgar/reference/company_tickers.json").expanduser(),
    )

    basics = pl.read_parquet(output_path)
    target = basics.filter(pl.col("period_end") == pl.date(2025, 9, 30)).to_dicts()[0]

    # Matches the manually-verified fixture in tests/test_extraction_integration.py.
    assert target["cik"] == "0000789019"
    assert target["company_ticker"] == "MSFT"
    assert target["form"] == "10-Q"
    assert target["submission_number"] == "0001193125-25-256321"
    assert target["revenue"] == 77_673_000_000.0
    assert target["net_income"] == 27_747_000_000.0
    assert target["total_assets"] == 636_351_000_000.0
    assert target["total_liabilities"] == 273_275_000_000.0
    assert target["stockholders_equity"] == 363_076_000_000.0

    assert summary.source_files == 2
    assert summary.companies_written == 1
    assert summary.companies_skipped == 1
    assert summary.skip_reasons == {"not_publicly_traded": 1}
    assert summary.rows_written == basics.height

    summary_payload = json.loads(Path(summary.summary_path).read_text())
    assert summary_payload["rows_written"] == basics.height
    assert Path(summary.concept_inventory_path).exists()


def test_bulk_basics_feed_the_shared_feature_functions(tmp_path: Path) -> None:
    """The bulk `basics` output must work directly with the same
    src/stock_analysis/features/ functions the per-submission pipeline uses.
    """
    source_path = Path("~/data/edgar/companyfacts/CIK0000789019.json").expanduser()
    source_directory = tmp_path / "companyfacts"
    source_directory.mkdir()
    source_payload = json.loads(source_path.read_text())
    source_payload.pop("cik", None)
    (source_directory / source_path.name).write_text(json.dumps(source_payload))

    output_path = tmp_path / "basics.parquet"
    extract_bulk_company_basics(
        company_facts_path=source_directory,
        output_path=output_path,
        ticker_reference_path=Path("~/data/edgar/reference/company_tickers.json").expanduser(),
    )

    basics = pl.read_parquet(output_path)
    features = add_trailing_twelve_months(basics, ["revenue"])
    fy2025_q4 = features.filter(pl.col("period_end") == pl.date(2025, 6, 30)).to_dicts()[0]

    assert fy2025_q4["revenue_ttm"] == pytest.approx(281_724_000_000.0)


def test_diagnostics_path_keeps_output_dir_data_only(tmp_path: Path) -> None:
    """Concept inventory + summary are diagnostics, not part of the basics data
    model, and must land under diagnostics_path rather than next to output_path.
    """
    source_path = Path("~/data/edgar/companyfacts/CIK0000789019.json").expanduser()
    source_directory = tmp_path / "companyfacts"
    source_directory.mkdir()
    source_payload = json.loads(source_path.read_text())
    source_payload.pop("cik", None)
    (source_directory / source_path.name).write_text(json.dumps(source_payload))

    output_path = tmp_path / "modelled" / "basics" / "bulk_company_basics.parquet"
    diagnostics_path = tmp_path / "temp"
    summary = extract_bulk_company_basics(
        company_facts_path=source_directory,
        output_path=output_path,
        ticker_reference_path=Path("~/data/edgar/reference/company_tickers.json").expanduser(),
        diagnostics_path=diagnostics_path,
    )

    assert sorted(p.name for p in output_path.parent.iterdir()) == [output_path.name]
    assert Path(summary.concept_inventory_path).parent == diagnostics_path
    assert Path(summary.summary_path).parent == diagnostics_path
    assert Path(summary.concept_inventory_path).exists()
    assert Path(summary.summary_path).exists()