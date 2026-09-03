from __future__ import annotations

import polars as pl


def add_daily_market_features(daily_prices: pl.DataFrame) -> pl.DataFrame:
    """Add rolling liquidity, trend, and momentum features to daily prices."""
    required = {"stooq_symbol", "trade_date", "close", "volume"}
    missing = required - set(daily_prices.columns)
    if missing:
        raise ValueError(f"daily_prices is missing required columns: {sorted(missing)}")

    sorted_prices = daily_prices.sort(["stooq_symbol", "trade_date"])
    dollar_volume = pl.col("close") * pl.col("volume")
    return sorted_prices.with_columns(dollar_volume.alias("dollar_volume")).with_columns(
        pl.col("dollar_volume")
        .rolling_median(window_size=63)
        .over("stooq_symbol")
        .alias("median_dollar_volume_63d"),
        pl.col("close")
        .rolling_mean(window_size=200)
        .over("stooq_symbol")
        .alias("moving_average_200d"),
        (
            pl.col("close").shift(21).over("stooq_symbol")
            / pl.col("close").shift(252).over("stooq_symbol")
            - 1
        ).alias("momentum_12_1_price_return"),
    ).with_columns(
        pl.when(pl.col("moving_average_200d").is_not_null())
        .then(pl.col("close") > pl.col("moving_average_200d"))
        .otherwise(None)
        .alias("above_moving_average_200d")
    )
