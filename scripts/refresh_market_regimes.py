"""Build and publish unified daily market-regime tables from daily_prices.parquet and FRED.

Computes benchmark close vs MA200, market structure (trend x volatility), global regime
breadth (regional index ETFs above their MA200, when priced), and optional macro & liquidity
(FRED/ALFRED) regimes and writes:
  - data/modelled/market_data/market_regimes.parquet (long format)
  - data/modelled/market_data/market_regime_daily.parquet (wide daily format)

Usage:
    .venv/bin/python scripts/refresh_market_regimes.py
    .venv/bin/python scripts/refresh_market_regimes.py --fetch-fred
    .venv/bin/python scripts/refresh_market_regimes.py --skip-fred
    .venv/bin/python scripts/refresh_market_regimes.py --benchmark IVV --source alpaca_sip --adjustment all
"""
from __future__ import annotations

import argparse
import logging
import os
from pathlib import Path
from typing import Any

import polars as pl

from _common import (
    PROJECT_ROOT,
    configure_logging,
    load_project_env,
    write_parquet_atomic,
)
from stock_analysis.market_data.build_global_breadth_regime import (
    GLOBAL_BREADTH_INDICATOR,
    GLOBAL_BREADTH_TICKERS,
)
from stock_analysis.market_data.build_macro_regime import MACRO_REGIME_INDICATOR
from stock_analysis.market_data.build_market_regimes import (
    BENCHMARK_MA200_INDICATOR,
    build_all_market_regimes,
)
from stock_analysis.market_data.build_market_structure_regime import (
    MARKET_STRUCTURE_INDICATOR,
)
from stock_analysis.market_data.fetch_fred_series import (
    fetch_and_save_fred_series,
    load_fred_raw_series,
)

logger = logging.getLogger(__name__)


def _resolve_fred_series(
    fred_dir: Path,
    *,
    fetch_fred: bool,
    skip_fred: bool,
) -> dict[str, pl.DataFrame] | None:
    if skip_fred:
        return None

    has_cached = fred_dir.exists() and any(fred_dir.glob("*.parquet"))
    api_key = os.getenv("FRED_API_KEY", "").strip()

    if fetch_fred:
        if not api_key:
            raise RuntimeError(
                "FRED_API_KEY must be set in the environment or .env when --fetch-fred is used."
            )
        logger.info("Fetching fresh FRED/ALFRED series into %s", fred_dir)
        return fetch_and_save_fred_series(fred_dir, api_key=api_key)

    if not has_cached and api_key:
        logger.info("No cached FRED series found in %s; fetching from FRED/ALFRED.", fred_dir)
        return fetch_and_save_fred_series(fred_dir, api_key=api_key)

    if has_cached:
        logger.info("Loading cached FRED/ALFRED series from %s", fred_dir)
        return load_fred_raw_series(fred_dir)

    logger.info(
        "No cached FRED series in %s and FRED_API_KEY is unset; building R1 and Layer B only.",
        fred_dir,
    )
    return None


def refresh_market_regimes(
    *,
    benchmark_ticker: str = "IVV",
    source: str = "alpaca_sip",
    adjustment: str = "all",
    fetch_fred: bool = False,
    skip_fred: bool = False,
    project_root: Path = PROJECT_ROOT,
) -> dict[str, Any]:
    """Build market_regimes.parquet and market_regime_daily.parquet."""
    load_project_env(project_root)

    market_data = project_root / "data" / "modelled" / "market_data"
    prices_path = market_data / "daily_prices.parquet"
    scan = pl.scan_parquet(prices_path)
    schema_names = set(scan.collect_schema().names())
    columns = ["ticker", "trade_date", "close", "source", "adjustment"]
    if "moving_average_200d" in schema_names:
        columns.append("moving_average_200d")

    prices = (
        scan.filter(
            pl.col("ticker").is_in([benchmark_ticker, *GLOBAL_BREADTH_TICKERS])
            & (pl.col("source") == source)
            & (pl.col("adjustment") == adjustment)
        )
        .select(columns)
        .collect()
    )

    fred_dir = project_root / "data" / "raw" / "fred"
    fred_series = _resolve_fred_series(
        fred_dir,
        fetch_fred=fetch_fred,
        skip_fred=skip_fred,
    )

    long_regimes, daily_wide = build_all_market_regimes(
        prices,
        fred_series=fred_series,
        benchmark_ticker=benchmark_ticker,
        source=source,
        adjustment=adjustment,
    )
    write_parquet_atomic(long_regimes, market_data / "market_regimes.parquet")
    write_parquet_atomic(daily_wide, market_data / "market_regime_daily.parquet")

    ma200_rows = long_regimes.filter(pl.col("indicator") == BENCHMARK_MA200_INDICATOR)
    min_date = daily_wide["observation_date"].min()
    max_date = daily_wide["observation_date"].max()
    has_rows = daily_wide.height > 0
    latest_ma200 = daily_wide[BENCHMARK_MA200_INDICATOR][-1] if has_rows else None
    latest_market_structure = daily_wide[MARKET_STRUCTURE_INDICATOR][-1] if has_rows else None
    latest_macro = (
        daily_wide[MACRO_REGIME_INDICATOR][-1]
        if has_rows and MACRO_REGIME_INDICATOR in daily_wide.columns
        else None
    )

    summary = {
        "benchmark_ticker": benchmark_ticker,
        "source": source,
        "adjustment": adjustment,
        "rows": long_regimes.height,
        "daily_rows": daily_wide.height,
        "indicators": sorted(long_regimes["indicator"].unique().to_list()),
        "first_date": min_date.isoformat() if min_date is not None else None,
        "last_date": max_date.isoformat() if max_date is not None else None,
        "above_ma200": int((ma200_rows["regime"] == "above_ma200").sum()),
        "below_ma200": int((ma200_rows["regime"] == "below_ma200").sum()),
        "ma200_null": int(ma200_rows["regime"].null_count()),
        "latest_benchmark_above_ma200": latest_ma200,
        "latest_market_structure_regime": latest_market_structure,
        "latest_macro_regime": latest_macro,
        "latest_global_regime_breadth": (
            daily_wide[GLOBAL_BREADTH_INDICATOR][-1]
            if has_rows and GLOBAL_BREADTH_INDICATOR in daily_wide.columns
            else None
        ),
    }
    logger.info("Market regimes refreshed: %s", summary)
    return summary


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build market_regimes.parquet and market_regime_daily.parquet."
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
    fred_group = parser.add_mutually_exclusive_group()
    fred_group.add_argument(
        "--fetch-fred",
        action="store_true",
        help="Fetch fresh FRED/ALFRED series into data/raw/fred/ using FRED_API_KEY.",
    )
    fred_group.add_argument(
        "--skip-fred",
        action="store_true",
        help="Skip loading FRED/ALFRED series even if cached.",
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
        fetch_fred=args.fetch_fred,
        skip_fred=args.skip_fred,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
