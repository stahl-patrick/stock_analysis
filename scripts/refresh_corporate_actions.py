"""Fetch Alpaca corporate actions and publish total-return and listing-history tables.

Dividends, splits and other holder actions are fetched for every ticker with raw bars in
the selected price source; mergers, worthless removals, redemptions and name changes are
fetched market-wide so delisted securities outside today's ticker lists are included.
Requires ALPACA_API_KEY_ID and ALPACA_API_SECRET_KEY.

Usage:
    .venv/bin/python scripts/refresh_corporate_actions.py
    .venv/bin/python scripts/refresh_corporate_actions.py --source alpaca_iex --start 2020-01-01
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
from stock_analysis.market_data.build_listing_history import (
    TERMINAL_ACTION_TYPES,
    build_listing_history,
)
from stock_analysis.market_data.build_total_return_series import build_total_return_series
from stock_analysis.market_data.fetch_alpaca_corporate_actions import (
    CORPORATE_ACTION_SCHEMA,
    fetch_alpaca_corporate_actions,
)

logger = logging.getLogger(__name__)

_HOLDER_ACTION_TYPES = [
    "cash_dividend",
    "capital_gains_distribution",
    "stock_dividend",
    "forward_split",
    "reverse_split",
    "unit_split",
    "spin_off",
    "rights_distribution",
    "reorganization",
]
_MARKET_WIDE_ACTION_TYPES = [*TERMINAL_ACTION_TYPES, "name_change"]


def refresh_corporate_actions(
    *,
    source: str = "alpaca_iex",
    start_date: str | None = None,
    end_date: str | None = None,
    requests_per_minute: int = 180,
    project_root: Path = PROJECT_ROOT,
) -> dict[str, Any]:
    """Upsert corporate_actions.parquet and rebuild total_return/listing_history parquets."""
    if requests_per_minute < 1:
        raise ValueError("requests_per_minute must be at least 1")
    load_project_env(project_root)
    market_data = project_root / "data" / "modelled" / "market_data"
    prices = (
        pl.scan_parquet(market_data / "daily_prices.parquet")
        .filter((pl.col("source") == source) & (pl.col("adjustment") == "raw"))
        .select("ticker", "trade_date", "close", "source", "adjustment")
        .collect()
    )
    if prices.is_empty():
        raise RuntimeError(f"daily_prices.parquet has no raw bars for source {source!r}")
    tickers = prices["ticker"].unique().sort().to_list()
    start = start_date or prices["trade_date"].min().isoformat()
    end = end_date or (datetime.now(ZoneInfo("America/New_York")).date() - timedelta(days=1)).isoformat()
    pacing = {"min_request_interval": 60.0 / requests_per_minute}

    logger.info("Fetching holder actions for %d %s tickers, %s..%s", len(tickers), source, start, end)
    holder = fetch_alpaca_corporate_actions(start, end, symbols=tickers, types=_HOLDER_ACTION_TYPES, **pacing)
    logger.info("Fetching market-wide delisting and rename actions, %s..%s", start, end)
    market_wide = fetch_alpaca_corporate_actions(start, end, types=_MARKET_WIDE_ACTION_TYPES, **pacing)

    actions_path = market_data / "corporate_actions.parquet"
    existing = (
        pl.read_parquet(actions_path) if actions_path.exists() else pl.DataFrame(schema=CORPORATE_ACTION_SCHEMA)
    )
    actions = (
        pl.concat([existing, holder, market_wide], how="vertical")
        .unique(subset=["action_id"], keep="last", maintain_order=True)
        .sort(["process_date", "action_type", "symbol", "action_id"], nulls_last=True)
    )
    total_return = build_total_return_series(prices, actions)
    listing_history = build_listing_history(prices, actions, as_of=date.fromisoformat(end))

    write_parquet_atomic(actions, actions_path)
    write_parquet_atomic(total_return, market_data / "total_return.parquet")
    write_parquet_atomic(listing_history, market_data / "listing_history.parquet")

    summary = {
        "source": source,
        "start_date": start,
        "end_date": end,
        "tickers": len(tickers),
        "corporate_actions": actions.height,
        "fetched_actions": {
            row["action_type"]: row["len"]
            for row in pl.concat([holder, market_wide]).group_by("action_type").len().sort("action_type").to_dicts()
        },
        "total_return_rows": total_return.height,
        "dividend_days": int((total_return["cash_dividend"] > 0).sum()),
        "split_days": int((total_return["split_ratio"] != 1.0).sum()),
        "unhandled_action_days": int((total_return["unhandled_actions"].list.len() > 0).sum()),
        "listing_status": {
            row["status"]: row["len"]
            for row in listing_history.group_by("status").len().sort("status").to_dicts()
        },
    }
    logger.info("Corporate actions refreshed: %s", summary)
    return summary


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Refresh Alpaca corporate actions and total returns.")
    parser.add_argument("--source", default="alpaca_iex", help="daily_prices source whose raw bars are used.")
    parser.add_argument("--start", dest="start_date", default=None, help="First process date (default: first price date).")
    parser.add_argument("--end", dest="end_date", default=None, help="Last completed process date (default: yesterday, New York).")
    parser.add_argument("--requests-per-minute", type=int, default=180, help="Proactive Alpaca request pacing.")
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    configure_logging(args.verbose)
    refresh_corporate_actions(
        source=args.source,
        start_date=args.start_date,
        end_date=args.end_date,
        requests_per_minute=args.requests_per_minute,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
