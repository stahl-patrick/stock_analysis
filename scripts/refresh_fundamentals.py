"""Refresh bulk SEC fundamentals and compute Track A quality + Track B red-flag tables.

Usage:
    conda run -n stock-analysis python scripts/refresh_fundamentals.py
    conda run -n stock-analysis python scripts/refresh_fundamentals.py --download --workers 4
    conda run -n stock-analysis python scripts/refresh_fundamentals.py --cik 0000789019 --cik 0000320193
"""
from __future__ import annotations

import argparse
import logging
from pathlib import Path
from typing import Any, Sequence

import polars as pl
from edgar.storage import download_edgar_data

from _common import (
    PROJECT_ROOT,
    configure_logging,
    get_edgar_storage_path,
    get_sec_identity,
    load_project_env,
    write_parquet_atomic,
)
from stock_analysis.basics.add_company_sector import add_company_sector
from stock_analysis.features import (
    REQUIRED_TTM_COLUMNS,
    add_all_features,
    split_feature_tables,
)
from stock_analysis.sec_filings.configure_edgar_storage import configure_edgar_storage
from stock_analysis.sec_filings.extract_bulk_company_basics import extract_bulk_company_basics
from stock_analysis.sec_filings.refresh_company_facts import refresh_company_facts

logger = logging.getLogger(__name__)


def refresh_fundamentals(
    *,
    download: bool = False,
    ciks: Sequence[str] = (),
    workers: int = 4,
    storage_path: Path | None = None,
    project_root: Path = PROJECT_ROOT,
) -> dict[str, Any]:
    """Refresh local SEC Company Facts (optional) and rebuild basics/quality/red-flag parquets."""
    load_project_env(project_root)
    edgar_path = get_edgar_storage_path(storage_path)

    if download or ciks:
        configure_edgar_storage(identity=get_sec_identity(), local_storage_path=edgar_path)

    if download:
        logger.info("Downloading SEC bulk companyfacts.zip and reference tables into %s", edgar_path)
        download_edgar_data(submissions=False, facts=True, reference=True)

    refreshed_ciks: list[str] = []
    for cik in ciks:
        written = refresh_company_facts(cik, edgar_path)
        refreshed_ciks.append(written.stem.removeprefix("CIK"))
        logger.info("Refreshed company facts for %s", written.name)

    modelled = project_root / "data" / "modelled"
    companies_path = modelled / "companies" / "companies.parquet"
    if not companies_path.exists():
        raise FileNotFoundError(
            f"Company dimension not found at {companies_path}. Run scripts/refresh_companies.py first."
        )

    basics_path = modelled / "basics" / "bulk_company_basics.parquet"
    quality_path = modelled / "quality_features" / "bulk_features.parquet"
    red_flags_path = modelled / "red_flags" / "bulk_features.parquet"
    diagnostics_path = project_root / "temp"

    logger.info("Extracting bulk basics from %s with workers=%d", edgar_path / "companyfacts", workers)
    summary = extract_bulk_company_basics(
        company_facts_path=edgar_path / "companyfacts",
        output_path=basics_path,
        ticker_reference_path=edgar_path / "reference" / "company_tickers.json",
        diagnostics_path=diagnostics_path,
        workers=workers,
    )

    companies = pl.read_parquet(companies_path)
    basics = add_company_sector(pl.read_parquet(basics_path), companies)
    write_parquet_atomic(basics, basics_path)

    logger.info("Computing Track A quality features and Track B red flags")
    features = add_all_features(basics).drop_nulls(subset=REQUIRED_TTM_COLUMNS)
    quality, red_flags = split_feature_tables(features)
    write_parquet_atomic(quality, quality_path)
    write_parquet_atomic(red_flags, red_flags_path)

    logger.info(
        "Wrote basics=%d, quality=%d, red_flags=%d rows (%d companies)",
        basics.height,
        quality.height,
        red_flags.height,
        summary.companies_written,
    )
    return {
        "downloaded_bulk": download,
        "refreshed_ciks": refreshed_ciks,
        "companies_written": summary.companies_written,
        "companies_skipped": summary.companies_skipped,
        "basics_rows": basics.height,
        "quality_rows": quality.height,
        "red_flags_rows": red_flags.height,
        "basics_path": str(basics_path),
        "quality_path": str(quality_path),
        "red_flags_path": str(red_flags_path),
    }


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Refresh bulk SEC fundamentals and features.")
    parser.add_argument(
        "--download",
        action="store_true",
        help="Download fresh SEC companyfacts.zip and ticker reference before extracting.",
    )
    parser.add_argument(
        "--cik",
        action="append",
        default=[],
        help="Refresh individual CIK(s) via the live SEC companyfacts endpoint (repeatable).",
    )
    parser.add_argument("--workers", type=int, default=4, help="Parallel extraction worker count.")
    parser.add_argument("--storage-path", type=Path, default=None, help="Edgar local storage root.")
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    configure_logging(args.verbose)
    refresh_fundamentals(
        download=args.download,
        ciks=args.cik,
        workers=args.workers,
        storage_path=args.storage_path,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
