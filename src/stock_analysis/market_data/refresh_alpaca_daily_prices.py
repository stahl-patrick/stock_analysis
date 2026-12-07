from __future__ import annotations

import logging
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import polars as pl

from stock_analysis.market_data.add_daily_market_features import add_daily_market_features
from stock_analysis.market_data.alpaca_daily_bars import _BAR_SCHEMA, backfill_alpaca_daily_bars
from stock_analysis.market_data.write_daily_prices import sink_daily_prices_by_company

logger = logging.getLogger(__name__)

SOURCE = "alpaca_sip"
# IEX was the provisional single-exchange feed; SIP replaces it.
_REPLACED_SOURCES = ("alpaca_iex",)


def refresh_alpaca_daily_prices(
    daily_prices_path: Path,
    universe: pl.DataFrame,
    *,
    start_date: str,
    end_date: str,
    chunk_size: int = 300,
    requests_per_minute: int = 180,
    symbols_per_request: int = 100,
) -> dict[str, Any]:
    """Fetch Alpaca SIP raw and all-adjusted daily bars for `universe` into daily_prices.

    `universe` comes from `build_alpaca_price_universe`. Each ticker resumes from its own
    latest bar (see `backfill_alpaca_daily_bars`); new tickers start at `start_date`.
    Tickers are processed in groups of `chunk_size` (fetch, annotate, rolling features,
    write a part file) so memory stays bounded; features are per series, so grouping
    does not change them. Rows from other sources (e.g. ad-hoc Stooq history) are kept,
    as are SIP rows of tickers no longer in the universe (not updated, and no longer a
    primary series). IEX rows are dropped. The file is replaced only after every group succeeds.
    """
    if chunk_size < 1 or requests_per_minute < 1:
        raise ValueError("chunk_size and requests_per_minute must be positive")
    date.fromisoformat(start_date)
    tickers = universe["ticker"].to_list()
    if len(tickers) != len(set(tickers)):
        raise ValueError("universe must contain each ticker once")
    annotations = universe.select(
        "ticker",
        "cik",
        "company_ticker",
        "instrument_type",
        pl.when(pl.col("cik").is_not_null()).then(pl.lit("matched_exact")).otherwise(pl.lit("excluded_non_stock")).alias("mapping_status"),
        (pl.col("instrument_type") == "STOCK").alias("is_primary_series"),
        pl.when(pl.col("instrument_type") == "STOCK").then(pl.lit("company_primary_ticker")).alias("primary_selection_reason"),
    )
    existing = pl.scan_parquet(daily_prices_path) if daily_prices_path.exists() else None
    options = {
        "end_date": end_date,
        "start_date": start_date,
        "source": SOURCE,
        "feed": "sip",
        "min_request_interval": 60.0 / requests_per_minute,
        "symbols_per_request": symbols_per_request,
    }

    daily_prices_path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=daily_prices_path.parent) as temporary:
        stage = Path(temporary)
        parts: list[Path] = []
        for index in range(0, len(tickers), chunk_size):
            chunk = tickers[index:index + chunk_size]
            history = (
                existing.filter((pl.col("source") == SOURCE) & pl.col("ticker").is_in(chunk))
                .select(list(_BAR_SCHEMA))
                .collect()
                if existing is not None
                else pl.DataFrame(schema=_BAR_SCHEMA)
            )
            bars = pl.concat([
                backfill_alpaca_daily_bars(
                    history.filter(pl.col("adjustment") == basis), tickers=chunk,
                    adjusted=basis == "all", **options,
                ).select(list(_BAR_SCHEMA))
                for basis in ("raw", "all")
            ])
            part = stage / f"part_{index:06d}.parquet"
            add_daily_market_features(
                bars.join(annotations, on="ticker", how="left", validate="m:1")
            ).write_parquet(part)
            parts.append(part)
            logger.info("Alpaca SIP prices: %d of %d tickers", min(index + chunk_size, len(tickers)), len(tickers))

        frames = [pl.scan_parquet(parts)] if parts else []
        if existing is not None:
            retained = existing.filter(
                ~pl.col("source").is_in(_REPLACED_SOURCES)
                & ~((pl.col("source") == SOURCE) & pl.col("ticker").is_in(tickers))
            )
            # A ticker that left the universe (e.g. after a ticker change) keeps its history
            # but is no longer its company's primary series.
            left = pl.col("source") == SOURCE
            columns = set(retained.collect_schema().names())
            primary = pl.col("is_primary_series") if "is_primary_series" in columns else pl.lit(None, dtype=pl.Boolean)
            reason = (
                pl.col("primary_selection_reason") if "primary_selection_reason" in columns
                else pl.lit(None, dtype=pl.String)
            )
            frames.insert(0, retained.with_columns(
                pl.when(left).then(False).otherwise(primary).alias("is_primary_series"),
                pl.when(left).then(None).otherwise(reason).alias("primary_selection_reason"),
            ))
        staged = stage / "daily_prices.parquet"
        sink_daily_prices_by_company(pl.concat(frames, how="diagonal_relaxed"), staged)
        summary = (
            pl.scan_parquet(staged)
            .filter(pl.col("source") == SOURCE)
            .group_by("adjustment")
            .agg(
                pl.len().alias("rows"),
                pl.col("ticker").n_unique().alias("tickers"),
                pl.col("trade_date").min().alias("first_date"),
                pl.col("trade_date").max().alias("last_date"),
            )
            .sort("adjustment")
            .collect()
        )
        priced = set(
            pl.scan_parquet(parts).filter(pl.col("adjustment") == "raw").select("ticker").unique().collect()["ticker"]
        ) if parts else set()
        staged.replace(daily_prices_path)

    result = {
        "universe_tickers": len(tickers),
        "series": summary.to_dicts(),
        "tickers_without_bars": sorted(set(tickers) - priced),
    }
    logger.info("Alpaca SIP daily prices refreshed: %s", result)
    return result
