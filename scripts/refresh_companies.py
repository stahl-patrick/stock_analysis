"""Rebuild the company dimension table (`data/modelled/companies/companies.parquet`).

Usage:
    conda run -n stock-analysis python scripts/refresh_companies.py
    conda run -n stock-analysis python scripts/refresh_companies.py --download
"""
from __future__ import annotations

import argparse
import logging
from pathlib import Path
from typing import Any

import polars as pl
from edgar.reference import get_company_dataset
from edgar.storage import download_submissions

from _common import (
    PROJECT_ROOT,
    configure_logging,
    get_edgar_storage_path,
    get_sec_identity,
    load_project_env,
    write_parquet_atomic,
)
from stock_analysis.basics.add_company_sector import add_sector_classification
from stock_analysis.sec_filings.configure_edgar_storage import configure_edgar_storage

logger = logging.getLogger(__name__)


def refresh_companies(
    *,
    download: bool = False,
    storage_path: Path | None = None,
    output_path: Path | None = None,
    project_root: Path = PROJECT_ROOT,
) -> dict[str, Any]:
    """Rebuild `companies.parquet` from local SEC submissions metadata."""
    load_project_env(project_root)
    edgar_path = get_edgar_storage_path(storage_path)
    configure_edgar_storage(identity=get_sec_identity(), local_storage_path=edgar_path)

    if download:
        logger.info("Downloading SEC bulk submissions archive into %s", edgar_path)
        download_submissions()

    logger.info("Building company dimension from %s", edgar_path / "submissions")
    companies_arrow = get_company_dataset(rebuild=True)
    companies = add_sector_classification(pl.from_arrow(companies_arrow))

    target = output_path or (project_root / "data" / "modelled" / "companies" / "companies.parquet")
    write_parquet_atomic(companies, target, compression="zstd")
    logger.info("Wrote %d companies to %s", companies.height, target)
    return {
        "rows": companies.height,
        "columns": companies.width,
        "output_path": str(target),
        "downloaded": download,
    }


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Rebuild companies.parquet dimension.")
    parser.add_argument(
        "--download",
        action="store_true",
        help="Download fresh SEC bulk submissions.zip before rebuilding.",
    )
    parser.add_argument("--storage-path", type=Path, default=None, help="Edgar local storage root.")
    parser.add_argument("--output", type=Path, default=None, help="Output parquet path.")
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    configure_logging(args.verbose)
    refresh_companies(
        download=args.download,
        storage_path=args.storage_path,
        output_path=args.output,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
