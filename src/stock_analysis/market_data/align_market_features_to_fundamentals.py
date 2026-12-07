from __future__ import annotations

import polars as pl


def align_market_features_to_fundamentals(
    fundamentals: pl.DataFrame,
    daily_market_features: pl.DataFrame,
    *,
    allow_mixed_series: bool = False,
    maximum_price_age_days: int | None = None,
) -> pl.DataFrame:
    """As-of join market features to filing rows and calculate market cap/FCF yield.

    With `maximum_price_age_days`, a filing whose latest price on or before its filing date
    is older than that gets no market values rather than a stale price.
    """
    fundamental_required = {
        "cik",
        "filing_date",
        "period_end",
        "common_shares_outstanding",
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

    for column in ("source", "adjustment"):
        if not allow_mixed_series and column in daily_market_features.columns and (
            daily_market_features[column].null_count() or daily_market_features[column].n_unique() > 1
        ):
            raise ValueError("select one source and adjustment basis before aligning prices")
    market_columns = [
        "cik",
        "trade_date",
        "close",
        "median_dollar_volume_63d",
        "moving_average_200d",
        "above_moving_average_200d",
        "momentum_12_1_price_return",
        *[column for column in ("ticker", "source", "adjustment", "technical_adjustment") if column in daily_market_features.columns],
    ]
    market = daily_market_features.select(market_columns).sort(["cik", "trade_date"])
    if market.select(pl.struct("cik", "trade_date").is_duplicated().any()).item():
        raise ValueError("daily_market_features must contain one row per (cik, trade_date)")
    aligned = fundamentals.sort(["cik", "filing_date"]).join_asof(
        market,
        left_on="filing_date",
        right_on="trade_date",
        by="cik",
        strategy="backward",
        tolerance=f"{maximum_price_age_days}d" if maximum_price_age_days is not None else None,
        check_sortedness=False,
    )

    market_cap = pl.col("close") * pl.col("common_shares_outstanding")
    expressions = [
        market_cap.alias("market_cap"),
        pl.col("period_end").alias("market_cap_shares_date"),
        pl.lit(False).alias("market_data_point_in_time_safe"),
    ]
    if "fcf_ttm" in aligned.columns:
        expressions.append(
            pl.when(market_cap > 0)
            .then(pl.col("fcf_ttm") / market_cap)
            .otherwise(None)
            .alias("fcf_yield")
        )
    return aligned.with_columns(*expressions)
