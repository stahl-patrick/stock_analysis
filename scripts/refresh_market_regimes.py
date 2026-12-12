"""Build and publish the daily market-regime table from daily_prices.parquet.

Computes the R1 market-trend indicator (benchmark close > MA200) on one selected
source/adjustment basis and writes data/modelled/market_data/market_regimes.parquet.

Usage:
    .venv/bin/python scripts/refresh_market_regimes.py
    .venv/bin/python scripts/refresh_market_regimes.py --benchmark IVV --source alpaca_sip --adjustment all
"""
from __future__ import annotations

import argparse
import logging
from pathlib import Path
from typing import Any

import polars as pl

from _common import PROJECT_ROOT, configure_logging, write_parquet_atomic
from stock_analysis.market_data.build_market_regimes import build_market_regimes

logger = logging.getLogger(__name__)


def refresh_market_regimes(
    *,
    benchmark_ticker: str = "IVV",
    source: str = "alpaca_sip",
    adjustment: str = "all",
    project_root: Path = PROJECT_ROOT,
) -> dict[str, Any]:
    """Build market_regimes.parquet from daily_prices.parquet for one benchmark series."""
    market_data = project_root / "data" / "modelled" / "market_data"
    prices_path = market_data / "daily_prices.parquet"
    scan = pl.scan_parquet(prices_path)
    schema_names = set(scan.collect_schema().names())
    columns = ["ticker", "trade_date", "close", "source", "adjustment"]
    if "moving_average_200d" in schema_names:
        columns.append("moving_average_200d")

    prices = (
        scan.filter(
            (pl.col("ticker") == benchmark_ticker)
            & (pl.col("source") == source)
            & (pl.col("adjustment") == adjustment)
        )
        .select(columns)
        .collect()
    )

    regimes = build_market_regimes(
        prices,
        benchmark_ticker=benchmark_ticker,
        source=source,
        adjustment=adjustment,
    )
    output_path = market_data / "market_regimes.parquet"
    write_parquet_atomic(regimes, output_path)

    min_date = regimes["observation_date"].min()
    max_date = regimes["observation_date"].max()
    summary = {
        "benchmark_ticker": benchmark_ticker,
        "source": source,
        "adjustment": adjustment,
        "rows": regimes.height,
        "first_date": min_date.isoformat() if min_date is not None else None,
        "last_date": max_date.isoformat() if max_date is not None else None,
        "r1_on": int((regimes["regime"] == "r1_on").sum()),
        "r1_off": int((regimes["regime"] == "r1_off").sum()),
        "r1_null": int(regimes["regime"].null_count()),
    }
    logger.info("Market regimes refreshed: %s", summary)
    return summary


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build market_regimes.parquet from daily_prices.parquet."
    )
    parser.add_argument(
        "--benchmark",
        dest="benchmark_ticker",
        default="IVV",
        help="Benchmark ticker symbol (default: IVV).",
    )
    parser.add_argument(
        "--source",
        default="alpaca_sip",
        help="daily_prices source (default: alpaca_sip).",
    )
    parser.add_argument(
        "--adjustment",
        default="all",
        help="daily_prices adjustment basis (default: all).",
    )
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    configure_logging(args.verbose)
    refresh_market_regimes(
        benchmark_ticker=args.benchmark_ticker,
        source=args.source,
        adjustment=args.adjustment,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
