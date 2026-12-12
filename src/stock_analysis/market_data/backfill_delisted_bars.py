from __future__ import annotations

import logging
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import polars as pl

from stock_analysis.market_data.add_daily_market_features import add_daily_market_features
from stock_analysis.market_data.alpaca_daily_bars import _BAR_KEYS, _BAR_SCHEMA, backfill_alpaca_daily_bars
from stock_analysis.market_data.write_daily_prices import sink_daily_prices_by_company

logger = logging.getLogger(__name__)

SOURCE = "alpaca_sip"

MISSING_INTERVAL_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.String,
    "ticker": pl.String,
    "company_ticker": pl.String,
    "status": pl.String,
    "symbol_reused": pl.Boolean,
    "valid_from": pl.Date,
    "valid_to": pl.Date,
    "fetch_start": pl.Date,
    "fetch_end": pl.Date,
}


def identify_missing_delisted_intervals(
    security_master: pl.DataFrame,
    existing_prices: pl.LazyFrame | pl.DataFrame,
    *,
    source: str = SOURCE,
    start_date: str = "2016-01-01",
    end_date: str,
) -> pl.DataFrame:
    """Identify non-ambiguous security-master intervals lacking raw bars in `existing_prices`.

    Clamps each interval to `[max(start_date, valid_from), min(end_date, valid_to)]` and
    drops intervals where `fetch_start > fetch_end`. Coverage rule: an interval is
    considered already covered when `existing_prices` contains at least one `raw` bar for
    that `ticker` and `source` within `[fetch_start, fetch_end]`. All non-ambiguous
    intervals with zero raw bars in their bounded window are returned (including delisted,
    renamed, inactive_unknown, and uncovered active intervals, as well as pre-reuse
    historical intervals on reused tickers).
    """
    start = date.fromisoformat(start_date)
    end = date.fromisoformat(end_date)
    if start > end:
        raise ValueError("start_date must not be after end_date")

    candidates = (
        security_master.filter(pl.col("mapping_confidence") != "ambiguous")
        .with_columns(
            pl.when(pl.col("valid_from").is_not_null() & (pl.col("valid_from") > pl.lit(start)))
            .then(pl.col("valid_from"))
            .otherwise(pl.lit(start))
            .alias("fetch_start"),
            pl.when(pl.col("valid_to").is_not_null() & (pl.col("valid_to") < pl.lit(end)))
            .then(pl.col("valid_to"))
            .otherwise(pl.lit(end))
            .alias("fetch_end"),
        )
        .filter(pl.col("fetch_start") <= pl.col("fetch_end"))
        .select(list(MISSING_INTERVAL_SCHEMA))
    )
    if candidates.is_empty():
        return pl.DataFrame(schema=MISSING_INTERVAL_SCHEMA)

    existing_lazy = existing_prices.lazy() if isinstance(existing_prices, pl.DataFrame) else existing_prices
    schema_names = set(existing_lazy.collect_schema().names())
    if {"ticker", "trade_date", "source", "adjustment"}.issubset(schema_names):
        candidate_tickers = candidates["ticker"].unique().to_list()
        existing_raw = (
            existing_lazy.filter(
                (pl.col("source") == source)
                & (pl.col("adjustment") == "raw")
                & pl.col("ticker").is_in(candidate_tickers)
            )
            .select(
                pl.col("ticker").cast(pl.String),
                pl.col("trade_date").cast(pl.Date),
            )
            .collect()
        )
    else:
        existing_raw = pl.DataFrame(schema={"ticker": pl.String, "trade_date": pl.Date})

    if existing_raw.is_empty():
        return candidates.sort(["fetch_start", "fetch_end", "ticker", "cik"])

    indexed = candidates.with_row_index("_interval_id")
    covered_ids = (
        indexed.select("_interval_id", "ticker", "fetch_start", "fetch_end")
        .join(existing_raw, on="ticker", how="inner")
        .filter(pl.col("trade_date").is_between(pl.col("fetch_start"), pl.col("fetch_end")))
        .select("_interval_id")
        .unique()
    )
    return (
        indexed.join(covered_ids, on="_interval_id", how="anti")
        .drop("_interval_id")
        .sort(["fetch_start", "fetch_end", "ticker", "cik"])
    )


def backfill_delisted_bars(
    daily_prices_path: Path,
    security_master: pl.DataFrame,
    *,
    start_date: str = "2016-01-01",
    end_date: str,
    chunk_size: int = 300,
    requests_per_minute: int = 180,
    symbols_per_request: int = 100,
) -> dict[str, Any]:
    """Backfill missing historical `raw` SIP bars for security-master intervals.

    Fetches bounded `raw` SIP bars in chunks via `backfill_alpaca_daily_bars`, clamps
    returned bars to each interval's `[fetch_start, fetch_end]` so post-`valid_to` bars
    from a reused symbol are never attributed to a prior company, annotates new bars with
    `mapping_status = "security_master_historical"` and `is_primary_series = False`
    (leaving `cik` null on `symbol_reused` tickers so `select_security_master_prices`
    resolves CIK by date), computes rolling features, and merges only new
    `(ticker, trade_date, source, adjustment)` rows into `daily_prices_path` atomically.
    Existing active/primary rows are preserved unchanged.
    """
    if chunk_size < 1 or requests_per_minute < 1 or symbols_per_request < 1:
        raise ValueError("chunk_size, requests_per_minute, and symbols_per_request must be positive")
    date.fromisoformat(start_date)
    date.fromisoformat(end_date)

    existing = pl.scan_parquet(daily_prices_path) if daily_prices_path.exists() else None
    intervals = identify_missing_delisted_intervals(
        security_master,
        existing if existing is not None else pl.DataFrame(schema=_BAR_SCHEMA),
        source=SOURCE,
        start_date=start_date,
        end_date=end_date,
    )
    if intervals.is_empty():
        summary = {
            "candidate_intervals": 0,
            "candidate_tickers": 0,
            "fetched_rows": 0,
            "fetched_tickers": 0,
            "tickers_without_bars": [],
            "updated": False,
        }
        logger.info("No missing delisted/historical intervals to backfill")
        return summary

    candidate_tickers = sorted(intervals["ticker"].unique().to_list())
    options = {
        "adjusted": False,
        "source": SOURCE,
        "feed": "sip",
        "min_request_interval": 60.0 / requests_per_minute,
        "symbols_per_request": symbols_per_request,
    }

    daily_prices_path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=daily_prices_path.parent) as temporary:
        stage = Path(temporary)
        parts: list[Path] = []
        fetched_tickers_set: set[str] = set()
        total_new_rows = 0

        for index in range(0, intervals.height, chunk_size):
            chunk = intervals.slice(index, chunk_size)
            chunk_tickers = sorted(chunk["ticker"].unique().to_list())
            chunk_start = chunk["fetch_start"].min().isoformat()
            chunk_end = chunk["fetch_end"].max().isoformat()

            raw_bars = backfill_alpaca_daily_bars(
                pl.DataFrame(schema=_BAR_SCHEMA),
                tickers=chunk_tickers,
                start_date=chunk_start,
                end_date=chunk_end,
                **options,
            ).select(list(_BAR_SCHEMA))

            if raw_bars.is_empty():
                continue

            # Clamp bars to each interval's exact [fetch_start, fetch_end] and annotate.
            clamped = (
                raw_bars.join(
                    chunk.select(
                        "ticker",
                        "cik",
                        "company_ticker",
                        "symbol_reused",
                        "fetch_start",
                        "fetch_end",
                    ),
                    on="ticker",
                    how="inner",
                )
                .filter(pl.col("trade_date").is_between(pl.col("fetch_start"), pl.col("fetch_end")))
                .with_columns(
                    pl.when(pl.col("symbol_reused"))
                    .then(pl.lit(None, dtype=pl.String))
                    .otherwise(pl.col("cik"))
                    .alias("cik"),
                    pl.when(pl.col("symbol_reused"))
                    .then(pl.lit(None, dtype=pl.String))
                    .otherwise(pl.col("company_ticker"))
                    .alias("company_ticker"),
                    pl.lit("STOCK").alias("instrument_type"),
                    pl.lit("security_master_historical").alias("mapping_status"),
                    pl.lit(False).alias("is_primary_series"),
                    pl.lit(None, dtype=pl.String).alias("primary_selection_reason"),
                )
                .drop("symbol_reused", "fetch_start", "fetch_end")
                .unique(subset=_BAR_KEYS, keep="first")
            )

            if existing is not None and not clamped.is_empty():
                existing_keys = (
                    existing.filter(
                        (pl.col("source") == SOURCE)
                        & (pl.col("adjustment") == "raw")
                        & pl.col("ticker").is_in(chunk_tickers)
                    )
                    .select(_BAR_KEYS)
                    .collect()
                )
                if not existing_keys.is_empty():
                    clamped = clamped.join(existing_keys, on=_BAR_KEYS, how="anti")

            if clamped.is_empty():
                continue

            part = stage / f"part_{index:06d}.parquet"
            add_daily_market_features(clamped).write_parquet(part)
            parts.append(part)
            fetched_tickers_set.update(clamped["ticker"].unique().to_list())
            total_new_rows += clamped.height
            logger.info(
                "Delisted SIP backfill: %d of %d intervals (%d new rows so far)",
                min(index + chunk_size, intervals.height),
                intervals.height,
                total_new_rows,
            )

        if not parts:
            summary = {
                "candidate_intervals": intervals.height,
                "candidate_tickers": len(candidate_tickers),
                "fetched_rows": 0,
                "fetched_tickers": 0,
                "tickers_without_bars": candidate_tickers,
                "updated": False,
            }
            logger.info("Delisted SIP backfill fetched no new bars: %s", summary)
            return summary

        frames: list[pl.LazyFrame] = []
        if existing is not None:
            frames.append(existing)
        frames.append(pl.scan_parquet(parts))

        staged = stage / "daily_prices.parquet"
        sink_daily_prices_by_company(pl.concat(frames, how="diagonal_relaxed"), staged)
        staged.replace(daily_prices_path)

    summary = {
        "candidate_intervals": intervals.height,
        "candidate_tickers": len(candidate_tickers),
        "fetched_rows": total_new_rows,
        "fetched_tickers": len(fetched_tickers_set),
        "tickers_without_bars": sorted(set(candidate_tickers) - fetched_tickers_set),
        "updated": True,
    }
    logger.info("Delisted SIP backfill complete: %s", summary)
    return summary
