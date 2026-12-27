from __future__ import annotations

import math

import polars as pl

from stock_analysis.market_data.select_daily_price_series import (
    select_daily_price_series,
)

MARKET_STRUCTURE_INDICATOR = "market_structure_regime"
VOLATILITY_VS_MEDIAN_INDICATOR = "volatility_vs_1y_median"

MARKET_STRUCTURE_REGIME_LABELS = (
    "low_vol_bull",
    "high_vol_bull",
    "low_vol_bear",
    "high_vol_bear",
)
VOLATILITY_VS_MEDIAN_LABELS = ("high_volatility", "low_volatility")

_LONG_REGIME_COLUMNS = (
    "observation_date",
    "indicator",
    "benchmark_ticker",
    "benchmark_close",
    "benchmark_ma200",
    "indicator_value",
    "is_on",
    "regime",
    "source",
    "adjustment",
)


def _prepare_vix_lookup(vix_series: pl.DataFrame) -> pl.DataFrame:
    """Normalize a VIX DataFrame for backward as-of join onto trading dates."""
    if "value" not in vix_series.columns:
        raise ValueError("vix_series is missing required column: 'value'")

    if "available_date" in vix_series.columns:
        date_col = "available_date"
    elif "observation_date" in vix_series.columns:
        date_col = "observation_date"
    else:
        raise ValueError(
            "vix_series must contain either 'available_date' or 'observation_date'"
        )

    sort_cols = ["_vix_join_date"]
    select_exprs = [
        pl.col(date_col).cast(pl.Date).alias("_vix_join_date"),
        pl.col(date_col).cast(pl.Date).alias("vix_available_date"),
        pl.col("value").cast(pl.Float64).alias("vix_close"),
    ]
    if date_col == "available_date" and "observation_date" in vix_series.columns:
        select_exprs.append(
            pl.col("observation_date").cast(pl.Date).alias("_vix_obs_date")
        )
        sort_cols.append("_vix_obs_date")

    return (
        vix_series.select(select_exprs)
        .filter(
            pl.col("_vix_join_date").is_not_null()
            & pl.col("vix_close").is_not_null()
            & pl.col("vix_close").is_finite()
        )
        .sort(sort_cols)
        .unique(subset=["_vix_join_date"], keep="last", maintain_order=True)
        .select("_vix_join_date", "vix_available_date", "vix_close")
    )


def build_market_structure_regime(
    daily_prices: pl.DataFrame,
    *,
    vix_series: pl.DataFrame | None = None,
    benchmark_ticker: str = "IVV",
    source: str = "alpaca_sip",
    adjustment: str = "all",
    vol_median_window: int = 252,
    realized_vol_window: int = 21,
) -> pl.DataFrame:
    """Build daily Layer B fast market structure (`Trend x Volatility`) regimes."""
    if "close" not in daily_prices.columns:
        raise ValueError("daily_prices is missing required columns: ['close']")
    if vol_median_window < 1:
        raise ValueError(f"vol_median_window must be >= 1, got {vol_median_window}")
    if realized_vol_window < 2:
        raise ValueError(
            f"realized_vol_window must be >= 2, got {realized_vol_window}"
        )

    selected = select_daily_price_series(
        daily_prices, source=source, adjustment=adjustment
    )
    benchmark = selected.filter(pl.col("ticker") == benchmark_ticker).sort("trade_date")
    if benchmark.is_empty():
        raise ValueError(
            f"No daily prices for benchmark_ticker={benchmark_ticker!r}, "
            f"source={source!r}, adjustment={adjustment!r}"
        )

    if "moving_average_200d" in benchmark.columns:
        ma200_expr = pl.col("moving_average_200d").cast(pl.Float64)
    else:
        ma200_expr = pl.col("close").cast(pl.Float64).rolling_mean(window_size=200)

    prepared = benchmark.select(
        pl.col("trade_date").cast(pl.Date).alias("observation_date"),
        pl.col("ticker").cast(pl.String).alias("benchmark_ticker"),
        pl.col("close").cast(pl.Float64).alias("benchmark_close"),
        ma200_expr.alias("benchmark_ma200"),
        pl.col("source").cast(pl.String).alias("source"),
        pl.col("adjustment").cast(pl.String).alias("adjustment"),
    ).sort("observation_date")

    valid_ma200 = (
        pl.col("benchmark_close").is_not_null()
        & pl.col("benchmark_ma200").is_not_null()
        & (pl.col("benchmark_ma200") > 0)
    )
    realized_vol_scale = math.sqrt(252.0) * 100.0

    with_trend_and_rv = prepared.with_columns(
        pl.when(valid_ma200)
        .then(pl.col("benchmark_close") > pl.col("benchmark_ma200"))
        .otherwise(pl.lit(None, dtype=pl.Boolean))
        .alias("trend_is_bull"),
        (
            pl.col("benchmark_close")
            .pct_change()
            .rolling_std(
                window_size=realized_vol_window,
                min_samples=realized_vol_window,
            )
            * realized_vol_scale
        ).alias("realized_vol_21d"),
    )

    if vix_series is not None:
        vix_lookup = _prepare_vix_lookup(vix_series)
        with_vol = with_trend_and_rv.join_asof(
            vix_lookup,
            left_on="observation_date",
            right_on="_vix_join_date",
            strategy="backward",
        ).with_columns(
            pl.col("vix_close").alias("volatility_value"),
            pl.col("vix_close")
            .rolling_median(
                window_size=vol_median_window,
                min_samples=vol_median_window,
            )
            .alias("volatility_median_252d"),
            pl.lit("vix_fred", dtype=pl.String).alias("volatility_source"),
        )
    else:
        with_vol = with_trend_and_rv.with_columns(
            pl.lit(None, dtype=pl.Float64).alias("vix_close"),
            pl.lit(None, dtype=pl.Date).alias("vix_available_date"),
            pl.col("realized_vol_21d").alias("volatility_value"),
            pl.col("realized_vol_21d")
            .rolling_median(
                window_size=vol_median_window,
                min_samples=vol_median_window,
            )
            .alias("volatility_median_252d"),
            pl.lit("ivv_realized_21d", dtype=pl.String).alias("volatility_source"),
        )

    valid_vol = (
        pl.col("volatility_value").is_not_null()
        & pl.col("volatility_median_252d").is_not_null()
    )

    return (
        with_vol.with_columns(
            pl.when(valid_vol)
            .then(pl.col("volatility_value") > pl.col("volatility_median_252d"))
            .otherwise(pl.lit(None, dtype=pl.Boolean))
            .alias("is_high_vol")
        )
        .with_columns(
            pl.when(pl.col("is_high_vol") == True)  # noqa: E712
            .then(pl.lit("high_volatility", dtype=pl.String))
            .when(pl.col("is_high_vol") == False)  # noqa: E712
            .then(pl.lit("low_volatility", dtype=pl.String))
            .otherwise(pl.lit(None, dtype=pl.String))
            .alias(VOLATILITY_VS_MEDIAN_INDICATOR),
            pl.when(
                (pl.col("trend_is_bull") == True)  # noqa: E712
                & (pl.col("is_high_vol") == False)  # noqa: E712
            )
            .then(pl.lit("low_vol_bull", dtype=pl.String))
            .when(
                (pl.col("trend_is_bull") == True)  # noqa: E712
                & (pl.col("is_high_vol") == True)  # noqa: E712
            )
            .then(pl.lit("high_vol_bull", dtype=pl.String))
            .when(
                (pl.col("trend_is_bull") == False)  # noqa: E712
                & (pl.col("is_high_vol") == False)  # noqa: E712
            )
            .then(pl.lit("low_vol_bear", dtype=pl.String))
            .when(
                (pl.col("trend_is_bull") == False)  # noqa: E712
                & (pl.col("is_high_vol") == True)  # noqa: E712
            )
            .then(pl.lit("high_vol_bear", dtype=pl.String))
            .otherwise(pl.lit(None, dtype=pl.String))
            .alias(MARKET_STRUCTURE_INDICATOR),
        )
        .select(
            "observation_date",
            "benchmark_ticker",
            "benchmark_close",
            "benchmark_ma200",
            "trend_is_bull",
            "realized_vol_21d",
            "vix_close",
            "vix_available_date",
            "volatility_value",
            "volatility_median_252d",
            "volatility_source",
            "is_high_vol",
            VOLATILITY_VS_MEDIAN_INDICATOR,
            MARKET_STRUCTURE_INDICATOR,
            "source",
            "adjustment",
        )
        .sort("observation_date")
    )


def market_structure_to_long_regimes(structure_df: pl.DataFrame) -> pl.DataFrame:
    """Convert wide market-structure output into long-format `market_regimes` rows."""
    required = {
        "observation_date",
        "benchmark_ticker",
        "benchmark_close",
        "benchmark_ma200",
        "trend_is_bull",
        "volatility_value",
        "volatility_median_252d",
        "is_high_vol",
        VOLATILITY_VS_MEDIAN_INDICATOR,
        MARKET_STRUCTURE_INDICATOR,
        "source",
        "adjustment",
    }
    missing = required - set(structure_df.columns)
    if missing:
        raise ValueError(
            f"structure_df is missing required columns: {sorted(missing)}"
        )

    valid_vol_ratio = (
        pl.col("volatility_value").is_not_null()
        & pl.col("volatility_median_252d").is_not_null()
        & (pl.col("volatility_median_252d") > 0)
    )
    vol_rows = structure_df.select(
        pl.col("observation_date").cast(pl.Date),
        pl.lit(VOLATILITY_VS_MEDIAN_INDICATOR, dtype=pl.String).alias("indicator"),
        pl.col("benchmark_ticker").cast(pl.String),
        pl.col("benchmark_close").cast(pl.Float64),
        pl.col("benchmark_ma200").cast(pl.Float64),
        pl.when(valid_vol_ratio)
        .then(pl.col("volatility_value") / pl.col("volatility_median_252d") - 1.0)
        .otherwise(pl.lit(None, dtype=pl.Float64))
        .alias("indicator_value"),
        pl.col("is_high_vol").cast(pl.Boolean).alias("is_on"),
        pl.col(VOLATILITY_VS_MEDIAN_INDICATOR).cast(pl.String).alias("regime"),
        pl.col("source").cast(pl.String),
        pl.col("adjustment").cast(pl.String),
    )

    valid_ma200_ratio = (
        pl.col("benchmark_close").is_not_null()
        & pl.col("benchmark_ma200").is_not_null()
        & (pl.col("benchmark_ma200") > 0)
    )
    both_axes_known = (
        pl.col("trend_is_bull").is_not_null() & pl.col("is_high_vol").is_not_null()
    )
    structure_rows = structure_df.select(
        pl.col("observation_date").cast(pl.Date),
        pl.lit(MARKET_STRUCTURE_INDICATOR, dtype=pl.String).alias("indicator"),
        pl.col("benchmark_ticker").cast(pl.String),
        pl.col("benchmark_close").cast(pl.Float64),
        pl.col("benchmark_ma200").cast(pl.Float64),
        pl.when(valid_ma200_ratio)
        .then(pl.col("benchmark_close") / pl.col("benchmark_ma200") - 1.0)
        .otherwise(pl.lit(None, dtype=pl.Float64))
        .alias("indicator_value"),
        pl.when(both_axes_known)
        .then(pl.col("trend_is_bull") & (~pl.col("is_high_vol")))
        .otherwise(pl.lit(None, dtype=pl.Boolean))
        .alias("is_on"),
        pl.col(MARKET_STRUCTURE_INDICATOR).cast(pl.String).alias("regime"),
        pl.col("source").cast(pl.String),
        pl.col("adjustment").cast(pl.String),
    )

    return (
        pl.concat([vol_rows, structure_rows], how="vertical")
        .select(*_LONG_REGIME_COLUMNS)
        .sort(["indicator", "observation_date"])
    )
