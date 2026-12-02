from __future__ import annotations

from typing import overload

import polars as pl


@overload
def add_daily_market_features(daily_prices: pl.DataFrame) -> pl.DataFrame: ...


@overload
def add_daily_market_features(daily_prices: pl.LazyFrame) -> pl.LazyFrame: ...


def add_daily_market_features(daily_prices: pl.DataFrame | pl.LazyFrame) -> pl.DataFrame | pl.LazyFrame:
    """Add rolling liquidity, trend, and momentum features to daily prices."""
    series = ["ticker", "source", "adjustment"]
    required = {*series, "trade_date", "close", "volume"}
    missing = required - set(daily_prices.collect_schema().names())
    if missing:
        raise ValueError(f"daily_prices is missing required columns: {sorted(missing)}")

    if daily_prices.lazy().select(
        pl.len() != pl.struct(*series, "trade_date").n_unique()
    ).collect(engine="streaming").item():
        raise ValueError("daily prices contain duplicate series/date rows")
    sorted_prices = daily_prices.sort([*series, "trade_date"])
    dollar_volume = pl.col("close") * pl.col("volume")
    return sorted_prices.with_columns(dollar_volume.alias("dollar_volume")).with_columns(
        pl.col("dollar_volume")
        .rolling_median(window_size=63)
        .over(series)
        .alias("median_dollar_volume_63d"),
        pl.col("close")
        .rolling_mean(window_size=200)
        .over(series)
        .alias("moving_average_200d"),
        (
            pl.col("close").shift(21).over(series)
            / pl.col("close").shift(252).over(series)
            - 1
        ).alias("momentum_12_1_price_return"),
    ).with_columns(
        pl.when(pl.col("moving_average_200d").is_not_null())
        .then(pl.col("close") > pl.col("moving_average_200d"))
        .otherwise(None)
        .alias("above_moving_average_200d")
    )
