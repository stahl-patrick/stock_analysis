from __future__ import annotations

import polars as pl


def build_latest_market_snapshot(
    fundamentals: pl.DataFrame,
    daily_market_features: pl.DataFrame,
) -> pl.DataFrame:
    """Build one current screening row per company from latest prices and fundamentals."""
    fundamental_required = {
        "cik",
        "company_ticker",
        "period_end",
        "common_shares_outstanding",
        "fcf_ttm",
    }
    market_required = {
        "cik",
        "company_ticker",
        "trade_date",
        "close",
        "median_dollar_volume_63d",
        "moving_average_200d",
        "above_moving_average_200d",
        "momentum_12_1_price_return",
    }
    missing_fundamentals = fundamental_required - set(fundamentals.columns)
    missing_market = market_required - set(daily_market_features.columns)
    if missing_fundamentals:
        raise ValueError(
            f"fundamentals is missing required columns: {sorted(missing_fundamentals)}"
        )
    if missing_market:
        raise ValueError(
            f"daily_market_features is missing required columns: {sorted(missing_market)}"
        )

    latest_fundamentals = fundamentals.sort(["cik", "period_end"]).unique(
        subset=["cik"],
        keep="last",
        maintain_order=True,
    )
    latest_market = daily_market_features.sort(
        ["cik", "company_ticker", "trade_date"]
    ).unique(
        subset=["cik", "company_ticker"],
        keep="last",
        maintain_order=True,
    )
    joined = latest_fundamentals.join(
        latest_market.select(
            "cik",
            "company_ticker",
            "trade_date",
            "close",
            "median_dollar_volume_63d",
            "moving_average_200d",
            "above_moving_average_200d",
            "momentum_12_1_price_return",
        ),
        on=["cik", "company_ticker"],
        how="left",
    )
    market_cap = pl.col("close") * pl.col("common_shares_outstanding")
    return joined.with_columns(
        market_cap.alias("market_cap"),
        pl.when(market_cap > 0)
        .then(pl.col("fcf_ttm") / market_cap)
        .otherwise(None)
        .alias("fcf_yield"),
        pl.col("period_end").alias("market_cap_shares_date"),
        pl.lit(False).alias("market_data_point_in_time_safe"),
    ).select(
        "cik",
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
