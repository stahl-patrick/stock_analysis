"""Refresh market snapshot (optional), publish Quality/QVM watchlists, and extract
watchlist ownership (Form 4, 13D/13G) + forensic filing events (NT 10-K/Q, 8-K items).

Usage:
    .venv/bin/python scripts/refresh_watchlist.py
    .venv/bin/python scripts/refresh_watchlist.py --refresh-market --alpaca
    .venv/bin/python scripts/refresh_watchlist.py --skip-ownership --skip-events
"""
from __future__ import annotations

import argparse
import logging
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import polars as pl

from _common import (
    PROJECT_ROOT,
    configure_logging,
    get_edgar_storage_path,
    get_sec_identity,
    load_project_env,
    write_parquet_atomic,
)
from stock_analysis.market_data.build_alpaca_price_universe import build_alpaca_price_universe
from stock_analysis.market_data.refresh_alpaca_daily_prices import refresh_alpaca_daily_prices
from stock_analysis.market_data.refresh_market_models import refresh_market_models
from stock_analysis.sec_filings.configure_edgar_storage import configure_edgar_storage
from stock_analysis.sec_filings.extract_beneficial_owners import extract_beneficial_owners
from stock_analysis.sec_filings.extract_filing_events import (
    EVENT_FORMS,
    extract_filing_events,
)
from stock_analysis.sec_filings.extract_insider_transactions import extract_insider_transactions
from stock_analysis.sec_filings.get_submissions import get_submissions
from stock_analysis.sec_filings.refresh_submission_index import refresh_submission_index
from stock_analysis.watchlist.build_watchlist import build_watchlist

logger = logging.getLogger(__name__)

# Alpaca's SIP history begins in 2016; earlier history can be backfilled ad hoc from Stooq.
PRICE_START_DATE = "2016-01-01"

_INSIDER_FORMS = ["4"]
# SEC renamed the forms with the structured-XML mandate (Dec 2024); keep both for older filings.
_HOLDER_FORMS = [
    "SCHEDULE 13D", "SCHEDULE 13D/A", "SCHEDULE 13G", "SCHEDULE 13G/A",
    "SC 13D", "SC 13D/A", "SC 13G", "SC 13G/A",
]


def _refresh_market_outputs(
    *,
    project_root: Path,
    use_alpaca: bool,
    price_start_date: str = PRICE_START_DATE,
    alpaca_requests_per_minute: int = 180,
) -> dict[str, Any]:
    """Optionally fetch Alpaca SIP prices for all companies, then rebuild market models."""
    modelled = project_root / "data" / "modelled"
    daily_prices_path = modelled / "market_data" / "daily_prices.parquet"
    summary: dict[str, Any] = {}
    if use_alpaca:
        companies = pl.read_parquet(modelled / "companies" / "companies.parquet")
        ciks = (
            pl.scan_parquet(modelled / "basics" / "bulk_company_basics.parquet")
            .select("cik").unique().collect()["cik"].to_list()
        )
        universe = build_alpaca_price_universe(companies, ciks)
        end_date = (datetime.now(ZoneInfo("America/New_York")).date() - timedelta(days=1)).isoformat()
        logger.info(
            "Fetching Alpaca SIP daily bars for %d tickers (%s..%s)", universe.height, price_start_date, end_date
        )
        summary["prices"] = refresh_alpaca_daily_prices(
            daily_prices_path,
            universe,
            start_date=price_start_date,
            end_date=end_date,
            requests_per_minute=alpaca_requests_per_minute,
        )
    if not daily_prices_path.exists():
        raise FileNotFoundError(f"No market prices at {daily_prices_path}; run with --alpaca first.")
    summary["models"] = refresh_market_models(project_root)
    return summary


def _watchlist_diff(previous: pl.DataFrame | None, current: pl.DataFrame) -> dict[str, Any]:
    if previous is None or previous.is_empty():
        return {
            "added": [],
            "removed": [],
            "had_previous": False,
        }
    prev_keys = set(previous.select("strategy", "cik", "company_ticker").iter_rows())
    curr_keys = set(current.select("strategy", "cik", "company_ticker").iter_rows())
    added = sorted(
        ({"strategy": s, "cik": c, "ticker": t} for s, c, t in (curr_keys - prev_keys)),
        key=lambda x: (x["strategy"], x["ticker"] or x["cik"]),
    )
    removed = sorted(
        ({"strategy": s, "cik": c, "ticker": t} for s, c, t in (prev_keys - curr_keys)),
        key=lambda x: (x["strategy"], x["ticker"] or x["cik"]),
    )
    return {
        "added": added,
        "removed": removed,
        "had_previous": True,
    }


def refresh_watchlist(
    *,
    refresh_market: bool = False,
    use_alpaca: bool = False,
    skip_ownership: bool = False,
    skip_events: bool = False,
    top_n: int = 100,
    ownership_top_n: int = 25,
    lookback_days: int = 365,
    price_start_date: str = PRICE_START_DATE,
    alpaca_requests_per_minute: int = 180,
    storage_path: Path | None = None,
    project_root: Path = PROJECT_ROOT,
) -> dict[str, Any]:
    """Build watchlist.parquet and optionally refresh market snapshot, ownership, and filing events."""
    if alpaca_requests_per_minute < 1:
        raise ValueError("alpaca_requests_per_minute must be at least 1")
    load_project_env(project_root)
    modelled = project_root / "data" / "modelled"

    quality_path = modelled / "quality_features" / "bulk_features.parquet"
    red_flags_path = modelled / "red_flags" / "bulk_features.parquet"
    latest_market_path = modelled / "market_features" / "latest.parquet"
    companies_path = modelled / "companies" / "companies.parquet"
    watchlist_path = modelled / "watchlist" / "watchlist.parquet"

    previous_watchlist = pl.read_parquet(watchlist_path) if watchlist_path.exists() else None

    market_summary: dict[str, Any] | None = None
    if refresh_market or use_alpaca:
        logger.info("Refreshing market data outputs")
        market_summary = _refresh_market_outputs(
            project_root=project_root,
            use_alpaca=use_alpaca,
            price_start_date=price_start_date,
            alpaca_requests_per_minute=alpaca_requests_per_minute,
        )
    latest_market = pl.read_parquet(latest_market_path) if latest_market_path.exists() else None
    watchlist = build_watchlist(
        pl.read_parquet(quality_path),
        pl.read_parquet(red_flags_path),
        pl.read_parquet(companies_path),
        top_n=top_n,
        market_features=latest_market,
    ).with_columns(pl.lit(datetime.now(timezone.utc).date()).alias("flagged_at"))

    write_parquet_atomic(watchlist, watchlist_path)
    diff = _watchlist_diff(previous_watchlist, watchlist)
    logger.info(
        "Wrote %d watchlist rows (%d distinct companies; +%d / -%d vs prior)",
        watchlist.height,
        watchlist["cik"].n_unique(),
        len(diff["added"]),
        len(diff["removed"]),
    )

    ownership_summary: dict[str, Any] | None = None
    events_summary: dict[str, Any] | None = None
    if not skip_ownership or not skip_events:
        edgar_path = get_edgar_storage_path(storage_path)
        configure_edgar_storage(identity=get_sec_identity(), local_storage_path=edgar_path)

        targets = (
            watchlist.sort("score_rank")
            .unique(subset=["cik"], keep="first", maintain_order=True)
            .head(ownership_top_n)
            .select("cik", "company_ticker")
            .iter_rows()
        )
        target_list = [(cik, ticker) for cik, ticker in targets if ticker]
        today = date.today()
        filing_range = f"{(today - timedelta(days=lookback_days)).isoformat()}:{today.isoformat()}"

        for cik, ticker in target_list:
            try:
                refresh_submission_index(cik, edgar_path)
            except Exception as exc:
                logger.warning("Failed to refresh submission index for %s (%s): %s", ticker, cik, exc)

        tickers = [ticker for _, ticker in target_list]
        if not skip_ownership and tickers:
            insider_rows: list[dict[str, Any]] = []
            for submission in get_submissions(
                tickers=tickers, forms=_INSIDER_FORMS, filing_date=filing_range
            ):
                insider_rows.extend(extract_insider_transactions(submission))
            holder_rows: list[dict[str, Any]] = []
            for submission in get_submissions(
                tickers=tickers, forms=_HOLDER_FORMS, filing_date=filing_range
            ):
                holder_rows.extend(extract_beneficial_owners(submission))

            insider_path = modelled / "insider_transactions" / "insider_transactions.parquet"
            holders_path = modelled / "beneficial_owners" / "beneficial_owners.parquet"
            if insider_rows:
                write_parquet_atomic(pl.DataFrame(insider_rows), insider_path)
            if holder_rows:
                write_parquet_atomic(pl.DataFrame(holder_rows), holders_path)
            ownership_summary = {
                "companies_checked": len(tickers),
                "insider_rows": len(insider_rows),
                "beneficial_owner_rows": len(holder_rows),
            }
            logger.info(
                "Ownership refresh complete: %d insider rows, %d beneficial owner rows",
                len(insider_rows),
                len(holder_rows),
            )

        if not skip_events and tickers:
            event_rows: list[dict[str, Any]] = []
            for submission in get_submissions(
                tickers=tickers, forms=EVENT_FORMS, filing_date=filing_range
            ):
                event_rows.extend(extract_filing_events(submission))

            events_path = modelled / "filing_events" / "filing_events.parquet"
            if event_rows:
                write_parquet_atomic(pl.DataFrame(event_rows), events_path)
            forensic_events = [row for row in event_rows if row.get("is_forensic_flag")]
            events_summary = {
                "companies_checked": len(tickers),
                "event_rows": len(event_rows),
                "forensic_flag_events": forensic_events[:25],
                "forensic_flag_count": len(forensic_events),
            }
            logger.info(
                "Filing events refresh complete: %d tracked events (%d forensic flags)",
                len(event_rows),
                len(forensic_events),
            )

    return {
        "watchlist_rows": watchlist.height,
        "distinct_companies": watchlist["cik"].n_unique(),
        "watchlist_path": str(watchlist_path),
        "diff": diff,
        "market": market_summary,
        "ownership": ownership_summary,
        "filing_events": events_summary,
    }


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Refresh market snapshot, Quality/QVM watchlist, ownership, and filing events."
    )
    parser.add_argument("--refresh-market", action="store_true", help="Rebuild market models from daily_prices.")
    parser.add_argument("--alpaca", action="store_true", help="Fetch Alpaca SIP daily bars for all companies, then rebuild market models.")
    parser.add_argument("--price-start", dest="price_start_date", default=PRICE_START_DATE, help="First date for tickers without price history.")
    parser.add_argument(
        "--alpaca-requests-per-minute", type=int, default=180,
        help="Proactive Alpaca request pacing; the Basic plan allows 200/min.",
    )
    parser.add_argument("--skip-ownership", action="store_true", help="Skip Form 4 and 13D/13G extraction.")
    parser.add_argument("--skip-events", action="store_true", help="Skip 8-K and NT 10-K/Q forensic event extraction.")
    parser.add_argument("--top-n", type=int, default=100, help="Top N companies per strategy.")
    parser.add_argument("--ownership-top-n", type=int, default=25, help="Distinct watchlist companies to scan for ownership/events.")
    parser.add_argument("--lookback-days", type=int, default=365, help="Filing lookback window in days.")
    parser.add_argument("--storage-path", type=Path, default=None, help="Edgar local storage root.")
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    configure_logging(args.verbose)
    refresh_watchlist(
        refresh_market=args.refresh_market,
        use_alpaca=args.alpaca,
        price_start_date=args.price_start_date,
        alpaca_requests_per_minute=args.alpaca_requests_per_minute,
        skip_ownership=args.skip_ownership,
        skip_events=args.skip_events,
        top_n=args.top_n,
        ownership_top_n=args.ownership_top_n,
        lookback_days=args.lookback_days,
        storage_path=args.storage_path,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
