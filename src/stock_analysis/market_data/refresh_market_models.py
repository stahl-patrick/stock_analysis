from __future__ import annotations

import logging
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import polars as pl

from stock_analysis.market_data.align_market_features_to_fundamentals import (
    align_market_features_to_fundamentals,
)
from stock_analysis.market_data.build_latest_market_snapshot import build_latest_market_snapshot
from stock_analysis.market_data.select_preferred_market_prices import select_preferred_market_prices

logger = logging.getLogger(__name__)

# Calendar days between a filing date and the price used to value it.
MAXIMUM_PRICE_AGE_DAYS = 10
COMPANIES_PER_GROUP = 500


def refresh_market_models(project_root: Path) -> dict[str, Any]:
    """Rebuild selected company prices and market facts from daily_prices.

    Alpaca SIP is the price source: raw bars for close and liquidity, all-adjusted bars
    for the moving average and momentum. Optional ad-hoc Stooq history (see
    `scripts/backfill_stooq_history.py`) fills dates before a company's first SIP bar.
    """
    modelled = project_root / "data" / "modelled"
    market_dir = modelled / "market_data"
    canonical_path = market_dir / "daily_prices.parquet"
    selected_path = market_dir / "selected_company_prices.parquet"
    quarterly_path = modelled / "market_features" / "bulk_features.parquet"
    latest_path = modelled / "market_features" / "latest.parquet"

    prices = pl.scan_parquet(canonical_path)
    sip = prices.filter(
        (pl.col("source") == "alpaca_sip")
        & pl.col("adjustment").is_in(["raw", "all"])
        & (pl.col("instrument_type") == "STOCK")
        & pl.col("is_primary_series")
        & pl.col("cik").is_not_null()
    )
    primary = sip.select("cik", "ticker").unique().collect(engine="streaming")
    if primary.is_empty():
        raise ValueError("daily_prices has no mapped Alpaca SIP stock prices; refresh prices first")
    if primary["cik"].n_unique() != primary.height:
        raise ValueError("Alpaca SIP prices map more than one ticker to a company")

    quality = pl.read_parquet(modelled / "quality_features" / "bulk_features.parquet")
    basics = pl.read_parquet(modelled / "basics" / "bulk_company_basics.parquet").select(
        "cik", "period_end", "common_shares_outstanding"
    )
    fundamentals = quality.join(basics, on=["cik", "period_end"], how="left", validate="1:1")
    market_dir.mkdir(parents=True, exist_ok=True)
    quarterly_path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=market_dir) as temporary:
        stage = Path(temporary)
        invalid_raw = (
            sip.filter(
                (pl.col("adjustment") == "raw")
                & (pl.col("close").is_null() | ~pl.col("close").is_finite() | (pl.col("close") <= 0))
            )
            .select(pl.len()).collect(engine="streaming").item()
        )
        if invalid_raw:
            raise ValueError(f"Alpaca SIP prices contain {invalid_raw} invalid raw closes")
        invalid_adjusted_tickers = (
            sip.filter(
                (pl.col("adjustment") == "all")
                & (pl.col("close").is_null() | ~pl.col("close").is_finite() | (pl.col("close") <= 0))
            )
            .select("ticker").unique().collect(engine="streaming")["ticker"].sort().to_list()
        )
        if invalid_adjusted_tickers:
            logger.warning(
                "Adjusted SIP prices are invalid for %d tickers; their technical indicators "
                "will be null: %s", len(invalid_adjusted_tickers), ", ".join(invalid_adjusted_tickers)
            )
        sip_latest = sip.filter(pl.col("adjustment") == "raw").select(
            pl.col("trade_date").max()
        ).collect(engine="streaming").item()

        # Selection joins each company's raw and adjusted series; doing it for all companies
        # at once needed ~3.8 GiB, so companies are processed in groups (results identical).
        ciks = primary["cik"].sort().to_list()
        parts: list[Path] = []
        for index in range(0, len(ciks), COMPANIES_PER_GROUP):
            group = ciks[index:index + COMPANIES_PER_GROUP]
            part = stage / f"selected_{index:06d}.parquet"
            select_preferred_market_prices(
                prices.filter(pl.col("cik").is_in(group)),
                sip.filter(pl.col("cik").is_in(group)),
                primary.filter(pl.col("cik").is_in(group)),
            ).sink_parquet(part, engine="streaming")
            parts.append(part)
        # Companies with only ad-hoc Stooq history keep it as history.
        stooq_only = select_preferred_market_prices(
            prices.filter(~pl.col("cik").is_in(ciks)), sip.filter(pl.lit(False)), primary.clear()
        )
        stooq_part = stage / "selected_stooq_only.parquet"
        stooq_only.sink_parquet(stooq_part, engine="streaming")
        staged_prices = stage / "selected_company_prices.parquet"
        pl.scan_parquet([*parts, stooq_part]).sink_parquet(staged_prices, engine="streaming")
        selected = pl.scan_parquet(staged_prices)
        by_company = selected.group_by("cik").agg(
            pl.len().alias("rows"),
            pl.col("trade_date").n_unique().alias("dates"),
        ).collect(engine="streaming")
        if by_company.filter(pl.col("rows") != pl.col("dates")).height:
            raise ValueError("Selected prices contain duplicate company/date keys")
        by_ticker = selected.group_by("ticker").agg(
            pl.len().alias("rows"),
            pl.col("trade_date").n_unique().alias("dates"),
        ).collect(engine="streaming")
        if by_ticker.filter(pl.col("rows") != pl.col("dates")).height:
            raise ValueError("Selected prices contain duplicate ticker/date keys")
        stats = selected.group_by("source").agg(
            pl.len().alias("rows"), pl.col("cik").n_unique().alias("companies")
        ).collect(engine="streaming")
        max_date = selected.select(pl.col("trade_date").max()).collect(engine="streaming").item()
        if max_date is None:
            raise ValueError("No selected market prices are available")
        reference_date = max(max_date, sip_latest)
        market_columns = [
            "cik", "ticker", "trade_date", "close", "source", "adjustment",
            "technical_adjustment", "median_dollar_volume_63d", "moving_average_200d",
            "above_moving_average_200d", "momentum_12_1_price_return",
        ]
        # Only prices within MAXIMUM_PRICE_AGE_DAYS before a filing can value it, so stream
        # just those rows (a semi-join on company and calendar date) instead of collecting
        # the whole table. Stooq history ends in 2015; the age limit also keeps later
        # filings of a company without SIP prices from using its last Stooq close.
        filing_windows = (
            fundamentals.select("cik", "filing_date")
            .unique()
            .with_columns(
                pl.date_ranges(
                    pl.col("filing_date") - pl.duration(days=MAXIMUM_PRICE_AGE_DAYS),
                    pl.col("filing_date"),
                ).alias("trade_date")
            )
            .explode("trade_date")
            .select("cik", "trade_date")
            .unique()
        )
        market_near_filings = (
            selected.join(filing_windows.lazy(), on=["cik", "trade_date"], how="semi")
            .select(market_columns)
            .collect(engine="streaming")
        )
        quarterly = align_market_features_to_fundamentals(
            fundamentals, market_near_filings, allow_mixed_series=True,
            maximum_price_age_days=MAXIMUM_PRICE_AGE_DAYS,
        ).select(
            "cik", "period_end", "ticker", "source", "adjustment", "technical_adjustment",
            "trade_date", "close", "market_cap", "market_cap_shares_date", "fcf_yield",
            "median_dollar_volume_63d", "moving_average_200d", "above_moving_average_200d",
            "momentum_12_1_price_return", "market_data_point_in_time_safe",
        )
        # Current screening uses Alpaca only: ad-hoc Stooq history ends at its archive date.
        # The last SIP row per company is computed by a streamed aggregation.
        latest_prices = (
            selected.filter(
                (pl.col("source") == "alpaca_sip")
                & pl.col("cik").is_in(fundamentals["cik"].unique().to_list())
            )
            .select(market_columns)
            .group_by("cik")
            .agg(pl.all().sort_by("trade_date").last())
            .collect(engine="streaming")
        )
        latest = build_latest_market_snapshot(
            fundamentals, latest_prices, allow_mixed_series=True, reference_date=reference_date,
        )
        staged_quarterly = stage / "bulk_features.parquet"
        staged_latest = stage / "latest.parquet"
        quarterly.write_parquet(staged_quarterly)
        latest.write_parquet(staged_latest)
        staged_prices.replace(selected_path)
        staged_quarterly.replace(quarterly_path)
        staged_latest.replace(latest_path)

    logger.info(
        "Market models: %s; reference date %s; %d stale and %d missing company prices",
        stats.to_dicts(), reference_date,
        latest["market_data_is_stale"].fill_null(False).sum(),
        latest["trade_date"].null_count(),
    )
    return {
        "sources": stats.to_dicts(),
        "reference_date": str(reference_date),
        "quarterly_rows": quarterly.height,
        "latest_rows": latest.height,
        "stale_latest_rows": latest["market_data_is_stale"].fill_null(False).sum(),
        "invalid_adjusted_tickers": invalid_adjusted_tickers,
        "selected_prices_path": str(selected_path),
    }
