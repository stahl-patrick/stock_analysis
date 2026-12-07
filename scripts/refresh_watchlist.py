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
from tempfile import TemporaryDirectory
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
from stock_analysis.market_data import (
    add_daily_market_features,
    align_market_features_to_fundamentals,
    build_daily_prices,
    build_latest_market_snapshot,
    extract_stooq_daily_prices,
    filter_company_daily_prices,
    select_daily_price_series,
)
from stock_analysis.market_data.alpaca_daily_bars import backfill_alpaca_daily_bars
from stock_analysis.market_data.refresh_preferred_market_models import refresh_preferred_market_models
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

_INSIDER_FORMS = ["4"]
# SEC renamed the forms with the structured-XML mandate (Dec 2024); keep both for older filings.
_HOLDER_FORMS = [
    "SCHEDULE 13D", "SCHEDULE 13D/A", "SCHEDULE 13G", "SCHEDULE 13G/A",
    "SC 13D", "SC 13D/A", "SC 13G", "SC 13G/A",
]


def _refresh_market_outputs(
    *,
    project_root: Path,
    refresh_stooq: bool,
    use_alpaca: bool,
    alpaca_tickers: list[str] | None,
    source: str,
    adjustment: str,
    alpaca_source: str,
    alpaca_feed: str,
    alpaca_requests_per_minute: int = 180,
) -> dict[str, Any]:
    modelled = project_root / "data" / "modelled"
    raw_archive_path = project_root / "data" / "raw" / "stooq" / "d_us_txt.zip"
    daily_prices_path = modelled / "market_data" / "daily_prices.parquet"
    companies_path = modelled / "companies" / "companies.parquet"
    basics_path = modelled / "basics" / "bulk_company_basics.parquet"
    quality_path = modelled / "quality_features" / "bulk_features.parquet"
    market_features_path = modelled / "market_features" / "bulk_features.parquet"
    latest_market_path = modelled / "market_features" / "latest.parquet"

    companies = pl.read_parquet(companies_path)
    has_existing = daily_prices_path.exists()
    if has_existing:
        existing_schema = pl.scan_parquet(daily_prices_path).collect_schema()
        if "adjustment" not in existing_schema:
            raise ValueError(
                "Migrate legacy daily_prices explicitly before refreshing; do not infer raw Stooq prices."
            )

    if (refresh_stooq or not has_existing) and raw_archive_path.exists():
        logger.info("Extracting Stooq archive %s", raw_archive_path)
        daily_prices_path.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=daily_prices_path.parent) as staging_dir:
            staged_path = Path(staging_dir) / "stooq.parquet"
            extract_stooq_daily_prices(raw_archive_path, staged_path)
            stooq_bars = pl.read_parquet(staged_path)
        securities = stooq_bars.select("ticker", "exchange", "instrument_type").unique()
        enriched_stooq = add_daily_market_features(build_daily_prices(stooq_bars, companies, securities))
        if has_existing:
            retained = pl.scan_parquet(daily_prices_path).filter(pl.col("source") != "stooq")
            tmp_path = daily_prices_path.with_suffix(".parquet.tmp")
            try:
                pl.concat([retained, enriched_stooq.lazy()], how="diagonal_relaxed").sink_parquet(tmp_path)
                tmp_path.replace(daily_prices_path)
            finally:
                tmp_path.unlink(missing_ok=True)
        else:
            write_parquet_atomic(enriched_stooq, daily_prices_path)
            has_existing = True

    alpaca_fetched_tickers = 0
    alpaca_failed_tickers: list[str] = []
    if use_alpaca:
        end_date = (datetime.now(ZoneInfo("America/New_York")).date() - timedelta(days=1)).isoformat()
        tickers = list(dict.fromkeys(t.strip().upper() for t in (alpaca_tickers or []) if t and t.strip()))
        if tickers:
            logger.info(
                "Fetching Alpaca daily bars (%s) for %d watchlist tickers through %s",
                alpaca_feed,
                len(tickers),
                end_date,
            )
            existing_alpaca = (
                pl.scan_parquet(daily_prices_path)
                .filter(pl.col("source") == alpaca_source)
                .collect()
                if has_existing
                else pl.DataFrame()
            )
            fetched_frames: list[pl.DataFrame] = []
            fetched_ticker_set: set[str] = set()
            for ticker in tickers:
                ticker_ok = False
                existing_one = (
                    existing_alpaca.filter(pl.col("ticker") == ticker)
                    if not existing_alpaca.is_empty()
                    else pl.DataFrame()
                )
                for adjusted in (False, True):
                    try:
                        updated_one = backfill_alpaca_daily_bars(
                            existing_one,
                            tickers=[ticker],
                            start_date="2020-01-01",
                            end_date=end_date,
                            adjusted=adjusted,
                            source=alpaca_source,
                            feed=alpaca_feed,
                            min_request_interval=60.0 / alpaca_requests_per_minute,
                        )
                        if not updated_one.is_empty():
                            fetched_frames.append(updated_one)
                            ticker_ok = True
                    except Exception as exc:
                        logger.warning("Alpaca fetch failed for %s (adjusted=%s): %s", ticker, adjusted, exc)
                if ticker_ok:
                    alpaca_fetched_tickers += 1
                    fetched_ticker_set.add(ticker)
                else:
                    alpaca_failed_tickers.append(ticker)

            if fetched_frames:
                alpaca_bars = (
                    pl.concat(fetched_frames, how="diagonal_relaxed")
                    .unique(subset=["ticker", "trade_date", "source", "adjustment"], keep="last")
                )
                alpaca_securities: pl.DataFrame | None = None
                if has_existing:
                    alpaca_securities = (
                        pl.scan_parquet(daily_prices_path)
                        .filter(
                            (pl.col("source") != alpaca_source)
                            & pl.col("ticker").is_in(sorted(fetched_ticker_set))
                        )
                        .select("ticker", "exchange", "instrument_type")
                        .unique(subset=["ticker"], keep="first")
                        .collect()
                    )
                if alpaca_securities is None or alpaca_securities.is_empty():
                    alpaca_securities = pl.DataFrame(
                        {
                            "ticker": sorted(fetched_ticker_set),
                            "exchange": [None] * len(fetched_ticker_set),
                            "instrument_type": ["stock"] * len(fetched_ticker_set),
                        },
                        schema={"ticker": pl.String, "exchange": pl.String, "instrument_type": pl.String},
                    )
                enriched_alpaca = add_daily_market_features(
                    build_daily_prices(alpaca_bars, companies, alpaca_securities)
                )
                if has_existing:
                    existing_cols = list(pl.scan_parquet(daily_prices_path).collect_schema().names())
                    for col in existing_cols:
                        if col not in enriched_alpaca.columns:
                            enriched_alpaca = enriched_alpaca.with_columns(
                                pl.lit(None, dtype=pl.String).alias(col)
                            )
                    retained = pl.scan_parquet(daily_prices_path).filter(
                        ~(
                            (pl.col("source") == alpaca_source)
                            & pl.col("ticker").is_in(sorted(fetched_ticker_set))
                        )
                    )
                    tmp_path = daily_prices_path.with_suffix(".parquet.tmp")
                    try:
                        pl.concat(
                            [retained, enriched_alpaca.select(existing_cols).lazy()],
                            how="diagonal_relaxed",
                        ).sink_parquet(tmp_path)
                        tmp_path.replace(daily_prices_path)
                    finally:
                        tmp_path.unlink(missing_ok=True)
                else:
                    write_parquet_atomic(enriched_alpaca, daily_prices_path)
                    has_existing = True

    if not has_existing:
        raise FileNotFoundError(
            f"No market price observations found in {daily_prices_path} or {raw_archive_path}."
        )

    if source == "preferred":
        if use_alpaca:
            logger.warning(
                "The --alpaca fetch updates IEX watchlist bars, not the SIP snapshot used by "
                "preferred market models."
            )
        return refresh_preferred_market_models(project_root)

    needed_cols = [
        "cik",
        "ticker",
        "source",
        "adjustment",
        "trade_date",
        "close",
        "median_dollar_volume_63d",
        "moving_average_200d",
        "above_moving_average_200d",
        "momentum_12_1_price_return",
        "instrument_type",
        "mapping_status",
        "is_primary_series",
    ]
    selected_prices = (
        pl.scan_parquet(daily_prices_path)
        .filter(
            (pl.col("source") == source)
            & (pl.col("adjustment") == adjustment)
            & (pl.col("is_primary_series") == True)
        )
        .select(needed_cols)
        .collect()
    )
    company_prices = filter_company_daily_prices(
        select_daily_price_series(selected_prices, source, adjustment)
    )

    quality_features = pl.read_parquet(quality_path)
    basics = pl.read_parquet(basics_path).select("cik", "period_end", "common_shares_outstanding")
    quarterly_inputs = quality_features.join(basics, on=["cik", "period_end"], how="left", validate="1:1")
    aligned = align_market_features_to_fundamentals(quarterly_inputs, company_prices)
    market_features = aligned.select(
        "cik",
        "period_end",
        "ticker",
        "source",
        "adjustment",
        "trade_date",
        "close",
        "market_cap",
        "market_cap_shares_date",
        "fcf_yield",
        "median_dollar_volume_63d",
        "moving_average_200d",
        "above_moving_average_200d",
        "momentum_12_1_price_return",
        "market_data_point_in_time_safe",
    )
    latest_market = build_latest_market_snapshot(quarterly_inputs, company_prices)
    write_parquet_atomic(market_features, market_features_path)
    write_parquet_atomic(latest_market, latest_market_path)

    stats = (
        pl.scan_parquet(daily_prices_path)
        .select(
            pl.len().alias("total_rows"),
            (pl.col("source") == alpaca_source).sum().alias("alpaca_rows"),
        )
        .collect()
        .row(0, named=True)
    )
    latest_date = latest_market["trade_date"].max() if not latest_market.is_empty() else None
    return {
        "daily_prices_rows": int(stats["total_rows"]),
        "market_features_rows": market_features.height,
        "latest_market_rows": latest_market.height,
        "latest_trade_date": str(latest_date) if latest_date is not None else None,
        "source": source,
        "adjustment": adjustment,
        "alpaca_fetched_tickers": alpaca_fetched_tickers,
        "alpaca_failed_tickers": alpaca_failed_tickers,
        "alpaca_rows": int(stats["alpaca_rows"]),
    }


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
    refresh_stooq: bool = False,
    use_alpaca: bool = False,
    skip_ownership: bool = False,
    skip_events: bool = False,
    top_n: int = 100,
    ownership_top_n: int = 25,
    lookback_days: int = 365,
    source: str = "preferred",
    adjustment: str = "unknown",
    alpaca_source: str = "alpaca_iex",
    alpaca_feed: str = "iex",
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
    latest_market = pl.read_parquet(latest_market_path) if latest_market_path.exists() else None

    watchlist = build_watchlist(
        pl.read_parquet(quality_path),
        pl.read_parquet(red_flags_path),
        pl.read_parquet(companies_path),
        top_n=top_n,
        market_features=latest_market,
    ).with_columns(pl.lit(datetime.now(timezone.utc).date()).alias("flagged_at"))

    market_summary: dict[str, Any] | None = None
    if refresh_market or use_alpaca or refresh_stooq:
        logger.info("Refreshing market data outputs")
        watchlist_tickers = (
            watchlist["company_ticker"].drop_nulls().unique().to_list()
            if "company_ticker" in watchlist.columns
            else []
        )
        market_summary = _refresh_market_outputs(
            project_root=project_root,
            refresh_stooq=refresh_stooq,
            use_alpaca=use_alpaca,
            alpaca_tickers=watchlist_tickers,
            source=source,
            adjustment=adjustment,
            alpaca_source=alpaca_source,
            alpaca_feed=alpaca_feed,
            alpaca_requests_per_minute=alpaca_requests_per_minute,
        )
        # Re-run watchlist with the freshly built latest_market snapshot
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
    parser.add_argument("--refresh-market", action="store_true", help="Rebuild daily_prices and market_features.")
    parser.add_argument("--refresh-stooq", action="store_true", help="Re-extract the local Stooq d_us_txt.zip archive.")
    parser.add_argument("--alpaca", action="store_true", help="Fetch incremental daily bars from Alpaca for watchlist tickers.")
    parser.add_argument(
        "--alpaca-requests-per-minute", type=int, default=180,
        help="Proactive Alpaca request pacing; the Basic plan allows 200/min.",
    )
    parser.add_argument("--skip-ownership", action="store_true", help="Skip Form 4 and 13D/13G extraction.")
    parser.add_argument("--skip-events", action="store_true", help="Skip 8-K and NT 10-K/Q forensic event extraction.")
    parser.add_argument("--top-n", type=int, default=100, help="Top N companies per strategy.")
    parser.add_argument("--ownership-top-n", type=int, default=25, help="Distinct watchlist companies to scan for ownership/events.")
    parser.add_argument("--lookback-days", type=int, default=365, help="Filing lookback window in days.")
    parser.add_argument("--source", default="preferred", help="Use preferred SIP/Stooq prices or select a specific provider.")
    parser.add_argument("--adjustment", default="unknown", help="Daily price adjustment basis to select.")
    parser.add_argument("--storage-path", type=Path, default=None, help="Edgar local storage root.")
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    configure_logging(args.verbose)
    refresh_watchlist(
        refresh_market=args.refresh_market,
        refresh_stooq=args.refresh_stooq,
        use_alpaca=args.alpaca,
        alpaca_requests_per_minute=args.alpaca_requests_per_minute,
        skip_ownership=args.skip_ownership,
        skip_events=args.skip_events,
        top_n=args.top_n,
        ownership_top_n=args.ownership_top_n,
        lookback_days=args.lookback_days,
        source=args.source,
        adjustment=args.adjustment,
        storage_path=args.storage_path,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
