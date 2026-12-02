from __future__ import annotations

import json
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import polars as pl

from stock_analysis.market_data.add_daily_market_features import add_daily_market_features
from stock_analysis.market_data.align_market_features_to_fundamentals import (
    align_market_features_to_fundamentals,
)
from stock_analysis.market_data.build_latest_market_snapshot import build_latest_market_snapshot
from stock_analysis.market_data.select_preferred_market_prices import (
    _PRICE_COLUMNS,
    select_preferred_market_prices,
)

logger = logging.getLogger(__name__)


def _latest_sip_snapshot(root: Path) -> Path | None:
    if not root.exists():
        return None
    candidates: list[tuple[str, Path]] = []
    for folder in root.iterdir():
        if not folder.is_dir():
            continue
        report_path = folder / "validation.json"
        if not report_path.exists():
            raise ValueError(f"SIP snapshot has no validation report: {folder}")
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if report["basis_summary_mismatch_count"] != 0:
            raise ValueError(f"SIP snapshot has mismatched adjustment coverage: {folder}")
        for basis in ("raw", "all"):
            if len(list(folder.glob(f"*_{basis}.parquet"))) != report["bases"][basis]["batch_files"]:
                raise ValueError(f"SIP snapshot has incomplete {basis} batches: {folder}")
        candidates.append((report["end"], folder))
    if not candidates:
        return None
    candidates.sort()
    if len(candidates) > 1 and candidates[-1][0] == candidates[-2][0]:
        raise ValueError("Multiple SIP snapshots have the same latest end date")
    return candidates[-1][1]


def refresh_preferred_market_models(project_root: Path) -> dict[str, Any]:
    """Rebuild selected company prices and market facts from existing local observations."""
    modelled = project_root / "data" / "modelled"
    market_dir = modelled / "market_data"
    canonical_path = market_dir / "daily_prices.parquet"
    selected_path = market_dir / "selected_company_prices.parquet"
    quarterly_path = modelled / "market_features" / "bulk_features.parquet"
    latest_path = modelled / "market_features" / "latest.parquet"
    sip_dir = _latest_sip_snapshot(project_root / "data" / "raw" / "alpaca_sip")

    stooq = pl.scan_parquet(canonical_path)
    primary = (
        stooq.filter(
            (pl.col("source") == "stooq")
            & (pl.col("adjustment") == "unknown")
            & (pl.col("instrument_type") == "STOCK")
            & pl.col("is_primary_series")
            & pl.col("cik").is_not_null()
        )
        .select("cik", "ticker").unique().collect(engine="streaming")
    )
    if primary.is_empty():
        raise ValueError("No classified primary Stooq stock series are available")
    if primary["cik"].n_unique() != primary.height:
        raise ValueError("Existing primary security mapping has multiple tickers per company")

    quality = pl.read_parquet(modelled / "quality_features" / "bulk_features.parquet")
    basics = pl.read_parquet(modelled / "basics" / "bulk_company_basics.parquet").select(
        "cik", "period_end", "common_shares_outstanding"
    )
    fundamentals = quality.join(basics, on=["cik", "period_end"], how="left", validate="1:1")
    market_dir.mkdir(parents=True, exist_ok=True)
    quarterly_path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=market_dir) as temporary:
        stage = Path(temporary)
        invalid_adjusted_tickers: list[str] = []
        if sip_dir is not None:
            sip_files = sorted(sip_dir.glob("*_raw.parquet")) + sorted(sip_dir.glob("*_all.parquet"))
            sip = pl.scan_parquet(sip_files)
            symbols = primary.select(
                pl.col("ticker").str.to_uppercase().str.replace_all(r"[^A-Z0-9]", "").alias("_symbol")
            ).unique()
            sip_filtered = (
                sip.with_columns(
                    pl.col("ticker").str.to_uppercase().str.replace_all(r"[^A-Z0-9]", "").alias("_symbol")
                )
                .join(symbols.lazy(), on="_symbol", how="semi")
                .drop("_symbol")
            )
            sip_stage = stage / "sip_features.parquet"
            add_daily_market_features(sip_filtered).sink_parquet(sip_stage, engine="streaming")
            invalid_raw = (
                pl.scan_parquet(sip_stage)
                .filter(
                    (pl.col("adjustment") == "raw")
                    & (pl.col("close").is_null() | ~pl.col("close").is_finite() | (pl.col("close") <= 0))
                )
                .select(pl.len()).collect(engine="streaming").item()
            )
            if invalid_raw:
                raise ValueError(f"SIP snapshot contains {invalid_raw} invalid raw closes")
            invalid_adjusted_tickers = (
                pl.scan_parquet(sip_stage)
                .filter(
                    (pl.col("adjustment") == "all")
                    & (pl.col("close").is_null() | ~pl.col("close").is_finite() | (pl.col("close") <= 0))
                )
                .select("ticker").unique().collect(engine="streaming")["ticker"].sort().to_list()
            )
            if invalid_adjusted_tickers:
                logger.warning(
                    "Adjusted SIP prices are invalid for %d tickers; their SIP technical indicators "
                    "will be null: %s", len(invalid_adjusted_tickers), ", ".join(invalid_adjusted_tickers)
                )
            preferred = select_preferred_market_prices(stooq, pl.scan_parquet(sip_stage), primary)
            sip_latest = sip.filter(pl.col("adjustment") == "raw").select(
                pl.col("trade_date").max()
            ).collect(engine="streaming").item()
        else:
            from stock_analysis.market_data.select_daily_price_series import excluded_price_series

            preferred = stooq.filter(
                (pl.col("source") == "stooq")
                & (pl.col("adjustment") == "unknown")
                & (pl.col("instrument_type") == "STOCK")
                & pl.col("is_primary_series")
                & pl.col("cik").is_not_null()
                & ~excluded_price_series()
            ).with_columns(pl.lit("unknown").alias("technical_adjustment")).select(_PRICE_COLUMNS)
            sip_latest = None

        staged_prices = stage / "selected_company_prices.parquet"
        preferred.sink_parquet(staged_prices, engine="streaming")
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
        if sip_dir is not None and "alpaca_sip" not in stats["source"].to_list():
            raise ValueError("The SIP snapshot contains no mapped primary stock prices")
        max_date = selected.select(pl.col("trade_date").max()).collect(engine="streaming").item()
        if max_date is None:
            raise ValueError("No selected market prices are available")
        reference_date = max(max_date, sip_latest) if sip_latest is not None else max_date
        market = (
            selected.filter(pl.col("cik").is_in(fundamentals["cik"].unique().to_list()))
            .select(
                "cik", "ticker", "trade_date", "close", "source", "adjustment",
                "technical_adjustment", "median_dollar_volume_63d", "moving_average_200d",
                "above_moving_average_200d", "momentum_12_1_price_return",
            )
            .collect(engine="streaming")
        )
        quarterly = align_market_features_to_fundamentals(
            fundamentals, market, allow_mixed_series=True
        ).select(
            "cik", "period_end", "ticker", "source", "adjustment", "technical_adjustment",
            "trade_date", "close", "market_cap", "market_cap_shares_date", "fcf_yield",
            "median_dollar_volume_63d", "moving_average_200d", "above_moving_average_200d",
            "momentum_12_1_price_return", "market_data_point_in_time_safe",
        )
        latest = build_latest_market_snapshot(
            fundamentals, market, allow_mixed_series=True, reference_date=reference_date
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
        "sip_snapshot": str(sip_dir) if sip_dir else None,
        "sources": stats.to_dicts(),
        "reference_date": str(reference_date),
        "quarterly_rows": quarterly.height,
        "latest_rows": latest.height,
        "stale_latest_rows": latest["market_data_is_stale"].fill_null(False).sum(),
        "invalid_adjusted_tickers": invalid_adjusted_tickers,
        "selected_prices_path": str(selected_path),
    }
