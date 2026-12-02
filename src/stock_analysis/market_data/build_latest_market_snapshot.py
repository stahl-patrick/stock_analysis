from __future__ import annotations

from datetime import date

import polars as pl


def build_latest_market_snapshot(
    fundamentals: pl.DataFrame,
    daily_market_features: pl.DataFrame,
    *,
    allow_mixed_series: bool = False,
    reference_date: date | None = None,
) -> pl.DataFrame:
    """Build one current screening row per company from latest prices and fundamentals."""
    fundamental_required = {
        "cik",
        "period_end",
        "common_shares_outstanding",
        "fcf_ttm",
    }
    market_required = {
        "cik",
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

    if daily_market_features.select(pl.struct("cik", "trade_date").is_duplicated().any()).item():
        raise ValueError("daily_market_features must contain one row per (cik, trade_date)")
    for column in ("source", "adjustment"):
        if not allow_mixed_series and column in daily_market_features.columns and (
            daily_market_features[column].null_count() or daily_market_features[column].n_unique() > 1
        ):
            raise ValueError("select one source and adjustment basis before building a snapshot")
    provenance = [column for column in ("ticker", "source", "adjustment", "technical_adjustment") if column in daily_market_features.columns]
    latest_date = daily_market_features["trade_date"].max()
    if reference_date is not None and latest_date is not None and reference_date < latest_date:
        raise ValueError("reference_date cannot precede the latest market observation")
    reference_date = reference_date or latest_date
    latest_fundamentals = fundamentals.sort(["cik", "period_end"]).unique(
        subset=["cik"],
        keep="last",
        maintain_order=True,
    )
    latest_market = daily_market_features.sort(["cik", "trade_date"]).unique(
        subset=["cik"],
        keep="last",
        maintain_order=True,
    )
    joined = latest_fundamentals.join(
        latest_market.select(
            "cik",
            "trade_date",
            "close",
            "median_dollar_volume_63d",
            "moving_average_200d",
            "above_moving_average_200d",
            "momentum_12_1_price_return",
            *provenance,
        ),
        on="cik",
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
        pl.lit(reference_date, dtype=pl.Date).alias("market_data_reference_date"),
        (pl.col("trade_date") < pl.lit(reference_date, dtype=pl.Date)).alias("market_data_is_stale"),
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
        "market_data_reference_date",
        "market_data_is_stale",
        *provenance,
    )
