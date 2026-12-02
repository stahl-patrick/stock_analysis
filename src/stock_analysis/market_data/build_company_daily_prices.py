from __future__ import annotations

import json
from typing import Any

import polars as pl

from stock_analysis.market_data.build_stooq_security_bridge import canonicalize_ticker


def _first_ticker(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, list):
        return str(value[0]) if value else None
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            parsed = value.split("|")
        if isinstance(parsed, list):
            return str(parsed[0]) if parsed else None
        return str(parsed)
    return str(value)


def build_company_daily_prices(
    daily_market_features: pl.DataFrame,
    companies: pl.DataFrame,
) -> pl.DataFrame:
    """Select one deterministic Stooq price series per SEC company."""
    required_market = {
        "stooq_symbol",
        "ticker",
        "instrument_type",
        "cik",
        "mapping_status",
        "trade_date",
        "dollar_volume",
    }
    missing_market = required_market - set(daily_market_features.columns)
    if missing_market:
        raise ValueError(
            f"daily_market_features is missing required columns: {sorted(missing_market)}"
        )
    required_companies = {"cik", "tickers"}
    missing_companies = required_companies - set(companies.columns)
    if missing_companies:
        raise ValueError(f"companies is missing required columns: {sorted(missing_companies)}")

    primary_tickers = {
        str(row["cik"]).zfill(10): (
            canonicalize_ticker(primary_ticker)
            if (primary_ticker := _first_ticker(row["tickers"])) is not None
            else None
        )
        for row in companies.select("cik", "tickers").to_dicts()
    }
    eligible = daily_market_features.filter(
        (pl.col("instrument_type") == "STOCK")
        & pl.col("cik").is_not_null()
        & pl.col("mapping_status").is_in(["matched_exact", "matched_ticker_only"])
    ).sort(["stooq_symbol", "trade_date"])

    liquidity = (
        eligible.group_by("stooq_symbol", maintain_order=True)
        .tail(252)
        .group_by("stooq_symbol")
        .agg(pl.col("dollar_volume").sum().alias("trailing_252d_dollar_volume"))
    )
    candidates = (
        eligible.select("cik", "stooq_symbol", "ticker")
        .unique()
        .join(liquidity, on="stooq_symbol", how="left")
        .with_columns(
            pl.struct("cik", "ticker")
            .map_elements(
                lambda row: canonicalize_ticker(row["ticker"])
                == primary_tickers.get(str(row["cik"])),
                return_dtype=pl.Boolean,
            )
            .alias("is_primary_ticker")
        )
        .sort(
            ["cik", "is_primary_ticker", "trailing_252d_dollar_volume", "stooq_symbol"],
            descending=[False, True, True, False],
            nulls_last=True,
        )
        .unique(subset=["cik"], keep="first", maintain_order=True)
        .with_columns(
            pl.when("is_primary_ticker")
            .then(pl.lit("company_primary_ticker"))
            .otherwise(pl.lit("highest_trailing_252d_dollar_volume"))
            .alias("primary_selection_reason")
        )
        .select("cik", "stooq_symbol", "primary_selection_reason")
    )
    result = eligible.join(candidates, on=["cik", "stooq_symbol"], how="inner").sort(
        ["cik", "trade_date"]
    )
    if result.select(pl.struct("cik", "trade_date").is_duplicated().any()).item():
        raise ValueError("company daily prices contain duplicate (cik, trade_date) rows")
    return result


def filter_company_daily_prices(daily_prices: pl.DataFrame) -> pl.DataFrame:
    """Filter the unified daily_prices table to 1 primary stock series per SEC company."""
    required = {"instrument_type", "is_primary_series", "cik", "trade_date"}
    missing = required - set(daily_prices.columns)
    if missing:
        raise ValueError(f"daily_prices is missing required columns: {sorted(missing)}")
    result = daily_prices.filter(
        (pl.col("instrument_type") == "STOCK")
        & pl.col("is_primary_series")
        & pl.col("cik").is_not_null()
    )
    if result.select(pl.struct("cik", "trade_date").is_duplicated().any()).item():
        raise ValueError("select one source and adjustment basis before filtering company prices")
    return result