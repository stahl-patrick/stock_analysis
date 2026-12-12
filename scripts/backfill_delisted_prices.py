"""Build the dated security master and optionally backfill raw SIP bars for delisted tickers.

Always builds and publishes `data/modelled/market_data/security_master.parquet` and reports
coverage and missing delisted/historical intervals. Defaults to dry-run (offline); pass
`--fetch` to download missing raw SIP bars from Alpaca and rebuild `total_return.parquet`
and `listing_history.parquet` so newly priced delisted tickers receive `delisting_return`.

Usage:
    .venv/bin/python scripts/backfill_delisted_prices.py
    .venv/bin/python scripts/backfill_delisted_prices.py --fetch
    .venv/bin/python scripts/backfill_delisted_prices.py --fetch --start 2016-01-01
"""
from __future__ import annotations

import argparse
import logging
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import polars as pl

from _common import PROJECT_ROOT, configure_logging, load_project_env, write_parquet_atomic
from stock_analysis.market_data.alpaca_daily_bars import _BAR_SCHEMA
from stock_analysis.market_data.backfill_delisted_bars import (
    SOURCE,
    backfill_delisted_bars,
    identify_missing_delisted_intervals,
)
from stock_analysis.market_data.build_listing_history import build_listing_history
from stock_analysis.market_data.build_security_master import build_security_master
from stock_analysis.market_data.build_total_return_series import build_total_return_series
from stock_analysis.market_data.fetch_alpaca_corporate_actions import CORPORATE_ACTION_SCHEMA

logger = logging.getLogger(__name__)


def run_backfill_delisted_prices(
    *,
    fetch: bool = False,
    start_date: str = "2016-01-01",
    end_date: str | None = None,
    chunk_size: int = 300,
    requests_per_minute: int = 180,
    project_root: Path = PROJECT_ROOT,
) -> dict[str, Any]:
    """Build security_master.parquet and optionally backfill missing raw SIP bars."""
    modelled = project_root / "data" / "modelled"
    market_data = modelled / "market_data"
    companies_path = modelled / "companies" / "companies.parquet"
    basics_path = modelled / "basics" / "bulk_company_basics.parquet"
    actions_path = market_data / "corporate_actions.parquet"
    listing_history_path = market_data / "listing_history.parquet"
    daily_prices_path = market_data / "daily_prices.parquet"
    security_master_path = market_data / "security_master.parquet"

    end = end_date or (
        datetime.now(ZoneInfo("America/New_York")).date() - timedelta(days=1)
    ).isoformat()

    companies = pl.read_parquet(companies_path)
    ciks = (
        pl.scan_parquet(basics_path).select("cik").unique().collect()["cik"].to_list()
        if basics_path.exists()
        else None
    )
    corporate_actions = (
        pl.read_parquet(actions_path)
        if actions_path.exists()
        else pl.DataFrame(schema=CORPORATE_ACTION_SCHEMA)
    )
    listing_history = (
        pl.read_parquet(listing_history_path) if listing_history_path.exists() else None
    )

    security_master = build_security_master(
        companies,
        corporate_actions,
        ciks=ciks,
        listing_history=listing_history,
    )
    write_parquet_atomic(security_master, security_master_path)

    existing = (
        pl.scan_parquet(daily_prices_path)
        if daily_prices_path.exists()
        else pl.DataFrame(schema=_BAR_SCHEMA)
    )
    missing_intervals = identify_missing_delisted_intervals(
        security_master,
        existing,
        source=SOURCE,
        start_date=start_date,
        end_date=end,
    )

    summary: dict[str, Any] = {
        "dry_run": not fetch,
        "start_date": start_date,
        "end_date": end,
        "security_master_rows": security_master.height,
        "security_master_status": {
            row["status"]: row["len"]
            for row in security_master.group_by("status").len().sort("status").to_dicts()
        },
        "security_master_confidence": {
            row["mapping_confidence"]: row["len"]
            for row in security_master.group_by("mapping_confidence")
            .len()
            .sort("mapping_confidence")
            .to_dicts()
        },
        "symbol_reused_rows": int(security_master["symbol_reused"].sum()),
        "missing_intervals": missing_intervals.height,
        "missing_tickers": missing_intervals["ticker"].n_unique()
        if not missing_intervals.is_empty()
        else 0,
    }

    if not fetch:
        logger.info("Dry-run complete (pass --fetch to download Alpaca SIP bars): %s", summary)
        return summary

    load_project_env(project_root)
    backfill_summary = backfill_delisted_bars(
        daily_prices_path,
        security_master,
        start_date=start_date,
        end_date=end,
        chunk_size=chunk_size,
        requests_per_minute=requests_per_minute,
    )
    summary["backfill"] = backfill_summary

    if daily_prices_path.exists() and not corporate_actions.is_empty():
        raw_prices = (
            pl.scan_parquet(daily_prices_path)
            .filter((pl.col("source") == SOURCE) & (pl.col("adjustment") == "raw"))
            .select("ticker", "trade_date", "close", "source", "adjustment")
            .collect()
        )
        if not raw_prices.is_empty():
            total_return = build_total_return_series(raw_prices, corporate_actions)
            updated_listing_history = build_listing_history(
                raw_prices, corporate_actions, as_of=date.fromisoformat(end)
            )
            write_parquet_atomic(total_return, market_data / "total_return.parquet")
            write_parquet_atomic(updated_listing_history, listing_history_path)

            # Refresh security_master with the updated listing_history statuses.
            security_master = build_security_master(
                companies,
                corporate_actions,
                ciks=ciks,
                listing_history=updated_listing_history,
            )
            write_parquet_atomic(security_master, security_master_path)

            delisted_with_return = int(
                updated_listing_history.filter(
                    (pl.col("status") == "delisted") & pl.col("delisting_return").is_not_null()
                ).height
            )
            summary["total_return_rows"] = total_return.height
            summary["delisted_with_return"] = delisted_with_return

    logger.info("Delisted price backfill finished: %s", summary)
    return summary


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build security_master.parquet and optionally backfill delisted SIP raw bars."
    )
    parser.add_argument(
        "--fetch",
        action="store_true",
        help="Fetch missing raw SIP bars from Alpaca and rebuild total_return/listing_history.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Build security_master.parquet and report missing intervals without calling Alpaca (default).",
    )
    parser.add_argument(
        "--start",
        dest="start_date",
        default="2016-01-01",
        help="Earliest date to backfill (default: 2016-01-01).",
    )
    parser.add_argument(
        "--end",
        dest="end_date",
        default=None,
        help="Last completed NY trade date (default: yesterday, New York).",
    )
    parser.add_argument(
        "--chunk-size",
        type=int,
        default=300,
        help="Intervals processed per backfill chunk (default: 300).",
    )
    parser.add_argument(
        "--requests-per-minute",
        type=int,
        default=180,
        help="Proactive Alpaca request pacing (default: 180).",
    )
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    configure_logging(args.verbose)
    run_backfill_delisted_prices(
        fetch=args.fetch and not args.dry_run,
        start_date=args.start_date,
        end_date=args.end_date,
        chunk_size=args.chunk_size,
        requests_per_minute=args.requests_per_minute,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
