from __future__ import annotations

import polars as pl


def align_market_features_to_fundamentals(
    fundamentals: pl.DataFrame,
    daily_market_features: pl.DataFrame,
) -> pl.DataFrame:
    """As-of join market features to filing rows and calculate market cap/FCF yield."""
    fundamental_required = {
        "cik",
        "company_ticker",
        "filing_date",
        "period_end",
        "common_shares_outstanding",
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

    market_columns = [
        "cik",
        "company_ticker",
        "trade_date",
        "close",
        "median_dollar_volume_63d",
        "moving_average_200d",
        "above_moving_average_200d",
        "momentum_12_1_price_return",
    ]
    market = daily_market_features.select(market_columns).sort(
        ["cik", "company_ticker", "trade_date"]
    )
    aligned = fundamentals.sort(["cik", "company_ticker", "filing_date"]).join_asof(
        market,
        left_on="filing_date",
        right_on="trade_date",
        by=["cik", "company_ticker"],
        strategy="backward",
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
