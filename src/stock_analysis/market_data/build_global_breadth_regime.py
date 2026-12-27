from __future__ import annotations

import polars as pl

from stock_analysis.market_data.select_daily_price_series import select_daily_price_series

GLOBAL_BREADTH_INDICATOR = "global_regime_breadth"
# Frozen region set (v1): Europe, Japan, South Korea, Taiwan, emerging markets, China, Brazil.
GLOBAL_BREADTH_TICKERS: tuple[str, ...] = ("VGK", "EWJ", "EWY", "EWT", "EEM", "FXI", "EWZ")
GLOBAL_BREADTH_LABELS = ("global_breadth_weak", "global_breadth_mixed", "global_breadth_strong")


def build_global_breadth_regime(
    daily_prices: pl.DataFrame,
    *,
    tickers: tuple[str, ...] = GLOBAL_BREADTH_TICKERS,
    source: str = "alpaca_sip",
    adjustment: str = "all",
    weak_below: float = 0.30,
    strong_from: float = 0.70,
) -> pl.DataFrame:
    """Daily share of regional index ETFs whose close is above their own 200-session MA.

    The share is null unless every ticker has a known MA200 state on that date, so warm-up
    and missing bars are never counted as "below". Labels: `global_breadth_weak` when the
    share is below `weak_below`, `global_breadth_strong` from `strong_from`, otherwise
    `global_breadth_mixed`.
    """
    if not 0.0 < weak_below < strong_from <= 1.0:
        raise ValueError("thresholds must satisfy 0 < weak_below < strong_from <= 1")
    selected = select_daily_price_series(daily_prices, source=source, adjustment=adjustment)
    regional = selected.filter(pl.col("ticker").is_in(tickers))
    missing = sorted(set(tickers) - set(regional["ticker"].unique().to_list()))
    if missing:
        raise ValueError(f"No daily prices for global breadth tickers: {missing}")

    ma200 = (
        pl.col("moving_average_200d").cast(pl.Float64)
        if "moving_average_200d" in regional.columns
        else pl.col("close").cast(pl.Float64).rolling_mean(window_size=200).over("ticker")
    )
    above = (
        regional.sort("ticker", "trade_date")
        .with_columns(ma200.alias("_ma200"))
        .with_columns(
            pl.when(pl.col("close").is_not_null() & (pl.col("_ma200") > 0))
            .then(pl.col("close").cast(pl.Float64) > pl.col("_ma200"))
            .alias("_above")
        )
    )
    known_all = pl.col("_known") == len(tickers)
    share = pl.when(known_all).then(pl.col("_above_count") / len(tickers))
    return (
        above.group_by("trade_date")
        .agg(
            pl.col("_above").is_not_null().sum().alias("_known"),
            pl.col("_above").cast(pl.Int32).sum().alias("_above_count"),
        )
        .select(
            pl.col("trade_date").cast(pl.Date).alias("observation_date"),
            pl.when(known_all).then(pl.col("_above_count")).cast(pl.Int32).alias("global_breadth_above_count"),
            share.cast(pl.Float64).alias("global_breadth_share"),
            pl.when(share.is_null())
            .then(pl.lit(None, dtype=pl.String))
            .when(share < weak_below)
            .then(pl.lit("global_breadth_weak"))
            .when(share >= strong_from)
            .then(pl.lit("global_breadth_strong"))
            .otherwise(pl.lit("global_breadth_mixed"))
            .alias(GLOBAL_BREADTH_INDICATOR),
            pl.lit(source, dtype=pl.String).alias("global_breadth_source"),
            pl.lit(adjustment, dtype=pl.String).alias("global_breadth_adjustment"),
        )
        .sort("observation_date")
    )


def global_breadth_to_long_regimes(breadth: pl.DataFrame) -> pl.DataFrame:
    """Convert wide global breadth rows into long-format `market_regimes` rows."""
    return breadth.select(
        pl.col("observation_date"),
        pl.lit(GLOBAL_BREADTH_INDICATOR, dtype=pl.String).alias("indicator"),
        pl.lit(None, dtype=pl.String).alias("benchmark_ticker"),
        pl.lit(None, dtype=pl.Float64).alias("benchmark_close"),
        pl.lit(None, dtype=pl.Float64).alias("benchmark_ma200"),
        pl.col("global_breadth_share").alias("indicator_value"),
        pl.when(pl.col(GLOBAL_BREADTH_INDICATOR).is_not_null())
        .then(pl.col(GLOBAL_BREADTH_INDICATOR) != "global_breadth_weak")
        .alias("is_on"),
        pl.col(GLOBAL_BREADTH_INDICATOR).alias("regime"),
        pl.col("global_breadth_source").alias("source"),
        pl.col("global_breadth_adjustment").alias("adjustment"),
    )
