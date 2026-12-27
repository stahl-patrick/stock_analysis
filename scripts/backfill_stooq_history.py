"""Ad-hoc: backfill daily prices before Alpaca's SIP history from a Stooq bulk archive.

Alpaca SIP is the regular price source (from 2016). This one-off step reads a manually
downloaded Stooq `d_us_txt.zip` with the existing Stooq parser and security bridge, keeps
mapped primary stock series of companies with fundamentals (plus benchmark ETFs) within a
date window, and stores them in daily_prices as source `stooq`, adjustment `unknown`.
Market models use these rows only for dates before a company's first SIP bar. Rerunning
replaces all earlier Stooq rows; `--benchmarks-only` replaces only the benchmark ETF rows
and keeps existing Stooq stock history.

Usage:
    .venv/bin/python scripts/backfill_stooq_history.py --archive data/raw/stooq/d_us_txt.zip
    .venv/bin/python scripts/backfill_stooq_history.py --archive data/raw/stooq/d_us_txt.zip --benchmarks-only
"""
from __future__ import annotations

import argparse
import logging
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import polars as pl

from _common import PROJECT_ROOT, configure_logging
from stock_analysis.market_data.add_daily_market_features import add_daily_market_features
from stock_analysis.market_data.build_alpaca_price_universe import BENCHMARK_TICKERS
from stock_analysis.market_data.build_daily_prices import build_daily_prices
from stock_analysis.market_data.build_stooq_security_bridge import canonicalize_ticker
from stock_analysis.market_data.extract_stooq_daily_prices import extract_stooq_daily_prices
from stock_analysis.market_data.write_daily_prices import sink_daily_prices_by_company

logger = logging.getLogger(__name__)


def backfill_stooq_history(
    archive_path: Path,
    *,
    start_date: str = "2007-01-01",
    end_date: str = "2015-12-31",
    benchmarks_only: bool = False,
    project_root: Path = PROJECT_ROOT,
) -> dict[str, Any]:
    """Replace the Stooq rows in daily_prices with the archive's history in a date window.

    With `benchmarks_only`, only the Stooq rows of `BENCHMARK_TICKERS` are replaced.
    """
    start, end = date.fromisoformat(start_date), date.fromisoformat(end_date)
    if start > end:
        raise ValueError("start_date must not be after end_date")
    modelled = project_root / "data" / "modelled"
    daily_prices_path = modelled / "market_data" / "daily_prices.parquet"
    companies = pl.read_parquet(modelled / "companies" / "companies.parquet")
    ciks = (
        pl.scan_parquet(modelled / "basics" / "bulk_company_basics.parquet")
        .select("cik").unique().collect()["cik"].to_list()
    )
    daily_prices_path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=daily_prices_path.parent) as temporary:
        stage = Path(temporary)
        extracted = stage / "stooq.parquet"
        logger.info("Extracting %s", archive_path)
        extract_stooq_daily_prices(archive_path, extracted, start_date=start, end_date=end)
        # Only SEC tickers of companies with fundamentals (and benchmarks) can end up in the
        # output, so mapping just those rows gives the same result with far less memory.
        candidates = (
            []
            if benchmarks_only
            else companies.filter(pl.col("cik").is_in(ciks))
            .select(pl.col("tickers").str.split("|").explode())
            .drop_nulls()
            .to_series()
            .to_list()
        )
        symbols = {canonicalize_ticker(ticker) for ticker in [*candidates, *BENCHMARK_TICKERS]}
        bars = pl.read_parquet(extracted).filter(
            pl.col("ticker").str.to_uppercase().str.replace_all(r"[^A-Z0-9]", "").is_in(symbols)
        )
        securities = bars.select("ticker", "exchange", "instrument_type").unique()
        annotated = build_daily_prices(bars, companies, securities)
        benchmark = pl.col("ticker").is_in(BENCHMARK_TICKERS)
        keep = benchmark if benchmarks_only else (pl.col("is_primary_series") & pl.col("cik").is_in(ciks)) | benchmark
        history = add_daily_market_features(annotated.filter(keep))
        frames = [history.lazy()]
        if daily_prices_path.exists():
            replaced = pl.col("source") == "stooq"
            if benchmarks_only:
                replaced = replaced & benchmark
            frames.insert(0, pl.scan_parquet(daily_prices_path).filter(~replaced))
        staged = stage / "daily_prices.parquet"
        sink_daily_prices_by_company(pl.concat(frames, how="diagonal_relaxed"), staged)
        staged.replace(daily_prices_path)

    summary = {
        "archive": str(archive_path),
        "start_date": start_date,
        "end_date": end_date,
        "benchmarks_only": benchmarks_only,
        "rows": history.height,
        "benchmark_tickers": sorted(history.filter(benchmark)["ticker"].unique().to_list()),
        "companies": history["cik"].drop_nulls().n_unique(),
        "first_date": str(history["trade_date"].min()),
        "last_date": str(history["trade_date"].max()),
    }
    logger.info("Stooq history backfilled: %s", summary)
    return summary


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Ad-hoc: backfill pre-SIP daily prices from a Stooq archive.")
    parser.add_argument("--archive", type=Path, default=PROJECT_ROOT / "data" / "raw" / "stooq" / "d_us_txt.zip")
    parser.add_argument("--start", dest="start_date", default="2007-01-01", help="First trade date to keep.")
    parser.add_argument("--end", dest="end_date", default="2015-12-31", help="Last trade date to keep.")
    parser.add_argument(
        "--benchmarks-only", action="store_true",
        help="Replace only the benchmark ETF Stooq rows; keep existing Stooq stock history.",
    )
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    configure_logging(args.verbose)
    backfill_stooq_history(
        args.archive, start_date=args.start_date, end_date=args.end_date, benchmarks_only=args.benchmarks_only
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
