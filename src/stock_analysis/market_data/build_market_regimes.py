from __future__ import annotations

import polars as pl

from stock_analysis.market_data.build_global_breadth_regime import (
    GLOBAL_BREADTH_TICKERS,
    build_global_breadth_regime,
    global_breadth_to_long_regimes,
)
from stock_analysis.market_data.build_macro_regime import (
    build_macro_regime,
    macro_regime_to_long_regimes,
)
from stock_analysis.market_data.build_market_structure_regime import (
    build_market_structure_regime,
    market_structure_to_long_regimes,
)
from stock_analysis.market_data.select_daily_price_series import select_daily_price_series

BENCHMARK_MA200_INDICATOR = "benchmark_above_ma200"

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


def build_market_regimes(
    daily_prices: pl.DataFrame,
    *,
    benchmark_ticker: str = "IVV",
    source: str = "alpaca_sip",
    adjustment: str = "all",
) -> pl.DataFrame:
    """Build daily benchmark-vs-MA200 regime rows (`benchmark close > MA200`)."""
    if "close" not in daily_prices.columns:
        raise ValueError("daily_prices is missing required columns: ['close']")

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
        pl.lit(BENCHMARK_MA200_INDICATOR, dtype=pl.String).alias("indicator"),
        pl.col("ticker").cast(pl.String).alias("benchmark_ticker"),
        pl.col("close").cast(pl.Float64).alias("benchmark_close"),
        ma200_expr.alias("benchmark_ma200"),
        pl.col("source").cast(pl.String).alias("source"),
        pl.col("adjustment").cast(pl.String).alias("adjustment"),
    )

    valid_ma200 = (
        pl.col("benchmark_close").is_not_null()
        & pl.col("benchmark_ma200").is_not_null()
        & (pl.col("benchmark_ma200") > 0)
    )

    return (
        prepared.with_columns(
            pl.when(valid_ma200)
            .then(pl.col("benchmark_close") / pl.col("benchmark_ma200") - 1.0)
            .otherwise(pl.lit(None, dtype=pl.Float64))
            .alias("indicator_value"),
            pl.when(valid_ma200)
            .then(pl.col("benchmark_close") > pl.col("benchmark_ma200"))
            .otherwise(pl.lit(None, dtype=pl.Boolean))
            .alias("is_on"),
        )
        .with_columns(
            pl.when(pl.col("is_on") == True)  # noqa: E712
            .then(pl.lit("above_ma200", dtype=pl.String))
            .when(pl.col("is_on") == False)  # noqa: E712
            .then(pl.lit("below_ma200", dtype=pl.String))
            .otherwise(pl.lit(None, dtype=pl.String))
            .alias("regime")
        )
        .select(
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
        .sort("observation_date")
    )


def attach_rebalance_regimes(
    frame: pl.DataFrame,
    regimes: pl.DataFrame,
    *,
    date_column: str = "strategy_date",
    indicator: str = BENCHMARK_MA200_INDICATOR,
) -> pl.DataFrame:
    """Attach the latest regime observation strictly before `date_column`."""
    if date_column not in frame.columns:
        raise ValueError(f"frame is missing required date column: {date_column!r}")

    required_regime_columns = {"observation_date", "indicator", "regime"}
    missing = required_regime_columns - set(regimes.columns)
    if missing:
        raise ValueError(f"regimes is missing required columns: {sorted(missing)}")

    selected = regimes.filter(pl.col("indicator") == indicator)
    if selected.select(pl.col("observation_date").is_duplicated().any()).item():
        raise ValueError(
            f"regimes contains duplicate observation_date rows for indicator={indicator!r}"
        )

    obs_date_column = f"{indicator}_observation_date"
    base = frame.drop([indicator, obs_date_column], strict=False)
    if base.is_empty():
        return base.with_columns(
            pl.lit(None, dtype=pl.String).alias(indicator),
            pl.lit(None, dtype=pl.Date).alias(obs_date_column),
        )

    lookup_regimes = (
        selected.select(
            pl.col("observation_date").cast(pl.Date).alias("_regime_obs_date"),
            pl.col("regime").cast(pl.String).alias(indicator),
            pl.col("observation_date").cast(pl.Date).alias(obs_date_column),
        )
        .filter(pl.col("_regime_obs_date").is_not_null())
        .sort("_regime_obs_date")
    )

    indexed = base.with_row_index("_regime_row_order").with_columns(
        (pl.col(date_column).cast(pl.Date) - pl.duration(days=1)).alias(
            "_regime_lookup_date"
        )
    )

    non_null = indexed.filter(pl.col("_regime_lookup_date").is_not_null()).sort(
        "_regime_lookup_date"
    )
    joined_non_null = non_null.join_asof(
        lookup_regimes,
        left_on="_regime_lookup_date",
        right_on="_regime_obs_date",
        strategy="backward",
    ).drop("_regime_obs_date")

    null_rows = indexed.filter(pl.col("_regime_lookup_date").is_null())
    if null_rows.is_empty():
        combined = joined_non_null
    else:
        combined = pl.concat(
            [
                joined_non_null,
                null_rows.with_columns(
                    pl.lit(None, dtype=pl.String).alias(indicator),
                    pl.lit(None, dtype=pl.Date).alias(obs_date_column),
                ),
            ],
            how="vertical",
        )

    return (
        combined.sort("_regime_row_order")
        .drop(["_regime_row_order", "_regime_lookup_date"])
    )


def build_all_market_regimes(
    daily_prices: pl.DataFrame,
    *,
    fred_series: dict[str, pl.DataFrame] | None = None,
    benchmark_ticker: str = "IVV",
    source: str = "alpaca_sip",
    adjustment: str = "all",
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Build unified benchmark-vs-MA200, market-structure, optional global breadth and macro regimes.

    Global breadth is built when `daily_prices` holds every `GLOBAL_BREADTH_TICKERS` series
    for the selected source and adjustment.
    """
    ma200_regime = build_market_regimes(
        daily_prices,
        benchmark_ticker=benchmark_ticker,
        source=source,
        adjustment=adjustment,
    )
    vix_series = fred_series.get("VIXCLS") if fred_series else None
    market_structure = build_market_structure_regime(
        daily_prices,
        vix_series=vix_series,
        benchmark_ticker=benchmark_ticker,
        source=source,
        adjustment=adjustment,
    )
    macro = (
        build_macro_regime(ma200_regime["observation_date"], fred_series)
        if fred_series
        else None
    )
    priced = set(
        daily_prices.filter((pl.col("source") == source) & (pl.col("adjustment") == adjustment))[
            "ticker"
        ].unique().to_list()
    )
    breadth = (
        build_global_breadth_regime(daily_prices, source=source, adjustment=adjustment)
        if set(GLOBAL_BREADTH_TICKERS) <= priced
        else None
    )

    long_parts = [ma200_regime, market_structure_to_long_regimes(market_structure)]
    if breadth is not None:
        long_parts.append(global_breadth_to_long_regimes(breadth))
    if macro is not None:
        long_parts.append(macro_regime_to_long_regimes(macro))

    long_regimes = (
        pl.concat(long_parts, how="vertical")
        .select(*_LONG_REGIME_COLUMNS)
        .sort(["indicator", "observation_date"])
    )

    ma200_wide = ma200_regime.select(
        pl.col("observation_date"),
        pl.col("regime").alias(BENCHMARK_MA200_INDICATOR),
        pl.col("indicator_value").alias("benchmark_ma200_spread"),
    )
    daily_wide = ma200_wide.join(market_structure, on="observation_date", how="left")
    if breadth is not None:
        daily_wide = daily_wide.join(breadth, on="observation_date", how="left")
    if macro is not None:
        daily_wide = daily_wide.join(macro, on="observation_date", how="left")
    daily_wide = daily_wide.sort("observation_date")

    return long_regimes, daily_wide
