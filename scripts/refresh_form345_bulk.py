"""Download (optional) and model SEC quarterly Form 3/4/5 bulk ZIP archives into a
harmonized `insider_transactions_harmonized.parquet` dataset that merges seamlessly with
the live Form 4 hot track (`insider_transactions.parquet`).

Usage:
    .venv/bin/python scripts/refresh_form345_bulk.py --download --start-year 2016
    .venv/bin/python scripts/refresh_form345_bulk.py --start-year 2024 --universe-only
"""
from __future__ import annotations

import argparse
import logging
from pathlib import Path
from typing import Any

import polars as pl

from _common import (
    PROJECT_ROOT,
    configure_logging,
    get_sec_identity,
    load_project_env,
    write_parquet_atomic,
)
from stock_analysis.sec_filings.download_form345_bulk import download_form345_bulk
from stock_analysis.sec_filings.extract_form345_bulk import extract_form345_bulk
from stock_analysis.sec_filings.harmonize_insider_transactions import (
    HARMONIZED_INSIDER_SCHEMA,
    harmonize_insider_transactions,
)

logger = logging.getLogger(__name__)


def _load_universe_ciks(project_root: Path) -> set[str]:
    basics_path = project_root / "data" / "modelled" / "basics" / "bulk_company_basics.parquet"
    if not basics_path.exists():
        raise FileNotFoundError(
            f"--universe-only requires {basics_path}; run refresh_fundamentals.py first."
        )
    ciks = (
        pl.scan_parquet(basics_path)
        .select("cik")
        .unique()
        .collect()["cik"]
        .to_list()
    )
    return {str(cik).zfill(10) for cik in ciks if cik}


def refresh_form345_bulk(
    *,
    project_root: Path = PROJECT_ROOT,
    raw_dir: Path | None = None,
    output_path: Path | None = None,
    hot_path: Path | None = None,
    download: bool = False,
    overwrite: bool = False,
    start_year: int = 2016,
    end_year: int | None = None,
    end_quarter: int | None = None,
    include_derivatives: bool = True,
    universe_only: bool = False,
    merge_hot: bool = True,
) -> dict[str, Any]:
    raw_root = raw_dir or (project_root / "data" / "raw" / "sec_form345")
    target_path = output_path or (
        project_root
        / "data"
        / "modelled"
        / "insider_transactions"
        / "insider_transactions_harmonized.parquet"
    )
    hot_file = hot_path or (
        project_root
        / "data"
        / "modelled"
        / "insider_transactions"
        / "insider_transactions.parquet"
    )

    if download:
        identity = get_sec_identity()
        zip_paths = download_form345_bulk(
            raw_root,
            identity=identity,
            start_year=start_year,
            end_year=end_year,
            end_quarter=end_quarter,
            overwrite=overwrite,
        )
    else:
        zip_paths = sorted(raw_root.glob("*_form345.zip"))

    issuer_ciks = _load_universe_ciks(project_root) if universe_only else None

    bulk_frames: list[pl.DataFrame] = []
    for zip_path in zip_paths:
        frame = extract_form345_bulk(
            zip_path,
            include_derivatives=include_derivatives,
            issuer_ciks=issuer_ciks,
        )
        if not frame.is_empty():
            bulk_frames.append(frame)
        logger.info("Extracted %d rows from %s", frame.height, zip_path.name)

    bulk_df = (
        pl.concat(bulk_frames, how="vertical")
        if bulk_frames
        else pl.DataFrame(schema=HARMONIZED_INSIDER_SCHEMA)
    )

    hot_df: pl.DataFrame | None = None
    if merge_hot and hot_file.exists():
        hot_df = pl.read_parquet(hot_file)
        if issuer_ciks is not None and "issuer_cik" in hot_df.columns:
            hot_df = hot_df.filter(pl.col("issuer_cik").is_in(list(issuer_ciks)))

    harmonized = harmonize_insider_transactions(bulk=bulk_df, hot=hot_df, prefer="bulk")
    write_parquet_atomic(harmonized, target_path)

    source_counts = (
        dict(harmonized.group_by("data_source").len().iter_rows())
        if not harmonized.is_empty()
        else {}
    )
    logger.info(
        "Wrote %d harmonized insider rows to %s (%s)",
        harmonized.height,
        target_path,
        source_counts,
    )
    return {
        "zip_files_processed": len(zip_paths),
        "bulk_rows": bulk_df.height,
        "hot_rows_input": 0 if hot_df is None else hot_df.height,
        "harmonized_rows": harmonized.height,
        "source_counts": source_counts,
        "output_path": str(target_path),
    }


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true", help="Download missing quarterly ZIPs from SEC.")
    parser.add_argument("--overwrite", action="store_true", help="Re-download existing quarterly ZIPs.")
    parser.add_argument("--start-year", type=int, default=2016)
    parser.add_argument("--end-year", type=int, default=None)
    parser.add_argument("--end-quarter", type=int, default=None)
    parser.add_argument(
        "--non-derivatives-only",
        action="store_true",
        help="Exclude DERIV_TRANS.tsv rows to keep the dataset smaller.",
    )
    parser.add_argument(
        "--universe-only",
        action="store_true",
        help="Filter rows to CIKs present in bulk_company_basics.parquet.",
    )
    parser.add_argument(
        "--no-hot-merge",
        action="store_true",
        help="Do not merge live watchlist insider_transactions.parquet.",
    )
    parser.add_argument("--verbose", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    configure_logging(args.verbose)
    load_project_env()
    refresh_form345_bulk(
        download=args.download,
        overwrite=args.overwrite,
        start_year=args.start_year,
        end_year=args.end_year,
        end_quarter=args.end_quarter,
        include_derivatives=not args.non_derivatives_only,
        universe_only=args.universe_only,
        merge_hot=not args.no_hot_merge,
    )


if __name__ == "__main__":
    main()
