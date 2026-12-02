from __future__ import annotations

import polars as pl
from stock_analysis.market_data.select_daily_price_series import excluded_price_series


_PRICE_COLUMNS = [
    "cik", "ticker", "trade_date", "open", "high", "low", "close", "volume",
    "source", "adjustment", "is_adjusted", "dollar_volume",
    "median_dollar_volume_63d", "moving_average_200d",
    "above_moving_average_200d", "momentum_12_1_price_return",
    "technical_adjustment",
]


def select_preferred_market_prices(
    stooq: pl.LazyFrame,
    sip: pl.LazyFrame,
    primary_symbols: pl.DataFrame,
) -> pl.LazyFrame:
    """Select precomputed SIP series and retain pre-SIP Stooq history."""
    keys = primary_symbols.select(
        pl.col("ticker").str.to_uppercase().str.replace_all(r"[^A-Z0-9]", "").alias("_symbol"),
        "cik",
    ).unique()
    if keys.group_by("_symbol").agg(pl.col("cik").n_unique().alias("count")).filter(
        pl.col("count") > 1
    ).height:
        raise ValueError("Primary symbols have ambiguous company mappings")

    stooq_company = stooq.filter(
        (pl.col("source") == "stooq")
        & (pl.col("adjustment") == "unknown")
        & (pl.col("instrument_type") == "STOCK")
        & pl.col("is_primary_series")
        & pl.col("cik").is_not_null()
        & ~excluded_price_series()
    ).with_columns(pl.lit("unknown").alias("technical_adjustment"))

    mapped_sip = (
        sip.with_columns(
            pl.col("ticker").str.to_uppercase().str.replace_all(r"[^A-Z0-9]", "").alias("_symbol")
        )
        .join(keys.lazy(), on="_symbol", how="inner")
        .drop("_symbol")
        .filter((pl.col("source") == "alpaca_sip") & pl.col("adjustment").is_in(["raw", "all"]))
    )
    invalid_adjusted = mapped_sip.filter(
        (pl.col("adjustment") == "all")
        & (pl.col("close").is_null() | ~pl.col("close").is_finite() | (pl.col("close") <= 0))
    ).select("ticker").unique().with_columns(pl.lit(True).alias("_invalid_adjusted"))
    adjusted = (
        mapped_sip.filter(pl.col("adjustment") == "all")
        .join(invalid_adjusted, on="ticker", how="left")
        .select(
            "ticker", "trade_date",
            *[
                pl.when(pl.col("_invalid_adjusted").is_null())
                .then(pl.col(column))
                .otherwise(None)
                .alias(column)
                for column in (
                    "moving_average_200d", "above_moving_average_200d",
                    "momentum_12_1_price_return",
                )
            ],
            pl.when(pl.col("_invalid_adjusted").is_null())
            .then(pl.lit("all")).otherwise(None).alias("technical_adjustment"),
        )
    )
    raw = (
        mapped_sip.filter(pl.col("adjustment") == "raw")
        .drop("moving_average_200d", "above_moving_average_200d", "momentum_12_1_price_return")
        .join(adjusted, on=["ticker", "trade_date"], how="left", validate="1:1")
    )
    first_sip = raw.group_by("cik").agg(pl.col("trade_date").min().alias("_first_sip"))
    earlier_stooq = (
        stooq_company.join(first_sip, on="cik", how="left")
        .filter(pl.col("_first_sip").is_null() | (pl.col("trade_date") < pl.col("_first_sip")))
        .select(_PRICE_COLUMNS)
    )
    return pl.concat([earlier_stooq, raw.select(_PRICE_COLUMNS)], how="vertical_relaxed")
