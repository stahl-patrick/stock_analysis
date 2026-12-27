from __future__ import annotations

import polars as pl

MACRO_REGIME_INDICATOR = "macro_regime"
CREDIT_SPREAD_STRESS_INDICATOR = "credit_spread_stress"
RATE_DIRECTION_10Y_INDICATOR = "rate_direction_10y"
FED_LIQUIDITY_INDICATOR = "fed_net_liquidity_direction"

VALID_MACRO_REGIMES: frozenset[str] = frozenset(
    {"goldilocks", "reflation", "tightening", "crisis"}
)

_FIRST_RELEASE_SCHEMA: dict[str, pl.DataType] = {
    "observation_date": pl.Date,
    "available_date": pl.Date,
    "value": pl.Float64,
}

_LONG_REGIME_SCHEMA: dict[str, pl.DataType] = {
    "observation_date": pl.Date,
    "indicator": pl.String,
    "benchmark_ticker": pl.String,
    "benchmark_close": pl.Float64,
    "benchmark_ma200": pl.Float64,
    "indicator_value": pl.Float64,
    "is_on": pl.Boolean,
    "regime": pl.String,
    "source": pl.String,
    "adjustment": pl.String,
}


def extract_first_release_series(df: pl.DataFrame) -> pl.DataFrame:
    """Extract point-in-time first public releases from a raw FRED/ALFRED frame.

    For each ``observation_date``, keeps the earliest ``available_date`` (or
    ``realtime_start``) with a non-null ``value`` so future revisions cannot leak
    backward. Returns rows sorted by ``(available_date, observation_date)`` with
    unique ``available_date`` (keeping the latest ``observation_date`` if two
    observations were first released on the same day).
    """
    required_base = {"observation_date", "value"}
    missing_base = required_base - set(df.columns)
    if missing_base:
        raise ValueError(
            f"FRED/ALFRED DataFrame is missing required columns: {sorted(missing_base)}"
        )

    if "available_date" in df.columns:
        avail_col = "available_date"
    elif "realtime_start" in df.columns:
        avail_col = "realtime_start"
    else:
        raise ValueError(
            "FRED/ALFRED DataFrame must contain 'available_date' or 'realtime_start'."
        )

    if df.is_empty():
        return pl.DataFrame(schema=_FIRST_RELEASE_SCHEMA)

    cleaned = (
        df.select(
            pl.col("observation_date").cast(pl.Date).alias("observation_date"),
            pl.col(avail_col).cast(pl.Date).alias("available_date"),
            pl.col("value").cast(pl.Float64).alias("value"),
        )
        .filter(
            pl.col("observation_date").is_not_null()
            & pl.col("available_date").is_not_null()
            & pl.col("value").is_not_null()
        )
    )
    if cleaned.is_empty():
        return pl.DataFrame(schema=_FIRST_RELEASE_SCHEMA)

    return (
        cleaned.sort(["observation_date", "available_date"])
        .unique(subset=["observation_date"], keep="first", maintain_order=True)
        .sort(["available_date", "observation_date"])
        .unique(subset=["available_date"], keep="last", maintain_order=True)
        .sort(["available_date", "observation_date"])
    )


def _normalize_trading_dates(trading_dates: pl.Series | pl.DataFrame) -> pl.DataFrame:
    if isinstance(trading_dates, pl.Series):
        frame = pl.DataFrame({"observation_date": trading_dates})
    elif isinstance(trading_dates, pl.DataFrame):
        if "observation_date" in trading_dates.columns:
            frame = trading_dates.select("observation_date")
        elif trading_dates.width == 1:
            frame = trading_dates.rename({trading_dates.columns[0]: "observation_date"})
        else:
            raise ValueError(
                "trading_dates DataFrame must contain an 'observation_date' column."
            )
    else:
        raise TypeError("trading_dates must be a Polars Series or DataFrame.")

    return (
        frame.select(pl.col("observation_date").cast(pl.Date).alias("observation_date"))
        .filter(pl.col("observation_date").is_not_null())
        .unique(subset=["observation_date"])
        .sort("observation_date")
    )


def _prepare_series_for_asof(df: pl.DataFrame | None) -> pl.DataFrame:
    if df is None or df.is_empty():
        return pl.DataFrame(schema=_FIRST_RELEASE_SCHEMA)
    if "available_date" in df.columns or "realtime_start" in df.columns:
        return extract_first_release_series(df)
    if "observation_date" not in df.columns or "value" not in df.columns:
        raise ValueError(
            "FRED series DataFrame must contain 'observation_date' and 'value'."
        )
    return extract_first_release_series(
        df.with_columns(pl.col("observation_date").alias("available_date"))
    )


def _join_asof_value(
    calendar: pl.DataFrame,
    raw_df: pl.DataFrame | None,
    *,
    value_alias: str,
) -> pl.DataFrame:
    prepared = _prepare_series_for_asof(raw_df)
    if prepared.is_empty():
        return calendar.with_columns(pl.lit(None, dtype=pl.Float64).alias(value_alias))

    lookup = prepared.select(
        pl.col("available_date").alias("_asof_available_date"),
        pl.col("value").alias(value_alias),
    ).sort("_asof_available_date")

    return calendar.join_asof(
        lookup,
        left_on="observation_date",
        right_on="_asof_available_date",
        strategy="backward",
    ).drop("_asof_available_date")


def _join_asof_monthly_yoy(
    calendar: pl.DataFrame,
    raw_df: pl.DataFrame | None,
    *,
    value_alias: str,
    yoy_alias: str,
    yoy_change_6m_alias: str,
    available_date_alias: str,
) -> pl.DataFrame:
    prepared = _prepare_series_for_asof(raw_df)
    if prepared.is_empty():
        return calendar.with_columns(
            pl.lit(None, dtype=pl.Float64).alias(value_alias),
            pl.lit(None, dtype=pl.Float64).alias(yoy_alias),
            pl.lit(None, dtype=pl.Float64).alias(yoy_change_6m_alias),
            pl.lit(None, dtype=pl.Date).alias(available_date_alias),
        )

    prev_12m = pl.col("value").shift(12)
    monthly = (
        prepared.with_columns(
            pl.when(prev_12m.is_not_null() & (prev_12m != 0.0))
            .then((pl.col("value") / prev_12m - 1.0) * 100.0)
            .otherwise(pl.lit(None, dtype=pl.Float64))
            .alias(yoy_alias)
        )
        .with_columns(
            (pl.col(yoy_alias) - pl.col(yoy_alias).shift(6)).alias(yoy_change_6m_alias)
        )
        .select(
            pl.col("available_date").alias("_asof_available_date"),
            pl.col("value").alias(value_alias),
            pl.col(yoy_alias),
            pl.col(yoy_change_6m_alias),
            pl.col("available_date").alias(available_date_alias),
        )
        .sort("_asof_available_date")
    )

    return calendar.join_asof(
        monthly,
        left_on="observation_date",
        right_on="_asof_available_date",
        strategy="backward",
    ).drop("_asof_available_date")


def _join_asof_cfnai(
    calendar: pl.DataFrame,
    raw_df: pl.DataFrame | None,
) -> pl.DataFrame:
    prepared = _prepare_series_for_asof(raw_df)
    if prepared.is_empty():
        return calendar.with_columns(
            pl.lit(None, dtype=pl.Float64).alias("cfnai"),
            pl.lit(None, dtype=pl.Float64).alias("cfnai_ma3"),
            pl.lit(None, dtype=pl.Date).alias("cfnai_available_date"),
        )

    monthly = (
        prepared.with_columns(
            pl.col("value")
            .rolling_mean(window_size=3, min_samples=3)
            .alias("cfnai_ma3")
        )
        .select(
            pl.col("available_date").alias("_asof_available_date"),
            pl.col("value").alias("cfnai"),
            pl.col("cfnai_ma3"),
            pl.col("available_date").alias("cfnai_available_date"),
        )
        .sort("_asof_available_date")
    )

    return calendar.join_asof(
        monthly,
        left_on="observation_date",
        right_on="_asof_available_date",
        strategy="backward",
    ).drop("_asof_available_date")


def _join_asof_value_with_trailing_median(
    calendar: pl.DataFrame,
    raw_df: pl.DataFrame | None,
    *,
    value_alias: str,
    median_alias: str,
    median_window: int,
) -> pl.DataFrame:
    """Compute a strictly trailing rolling median on full FRED history, then backward-join."""
    if raw_df is None or raw_df.is_empty():
        return calendar.with_columns(
            pl.lit(None, dtype=pl.Float64).alias(value_alias),
            pl.lit(None, dtype=pl.Float64).alias(median_alias),
        )

    prepared = extract_first_release_series(raw_df)
    if prepared.is_empty():
        return calendar.with_columns(
            pl.lit(None, dtype=pl.Float64).alias(value_alias),
            pl.lit(None, dtype=pl.Float64).alias(median_alias),
        )

    lookup = (
        prepared.with_columns(
            pl.col("value")
            .rolling_median(window_size=median_window, min_samples=median_window)
            .alias(median_alias)
        )
        .select(
            pl.col("available_date").alias("_asof_available_date"),
            pl.col("value").alias(value_alias),
            pl.col(median_alias),
        )
        .sort("_asof_available_date")
    )
    return calendar.join_asof(
        lookup,
        left_on="observation_date",
        right_on="_asof_available_date",
        strategy="backward",
    ).drop("_asof_available_date")


def build_macro_regime(
    trading_dates: pl.Series | pl.DataFrame,
    fred_series: dict[str, pl.DataFrame],
    *,
    credit_median_window: int = 756,
    rate_change_window: int = 126,
    liquidity_change_window: int = 126,
    crisis_hy_oas_threshold: float = 5.0,
    crisis_baa10y_threshold: float = 3.0,
    crisis_cfnai_threshold: float = -0.7,
    sticky_cpi_threshold: float = 3.0,
) -> pl.DataFrame:
    """Build daily Layer A slow macro & liquidity regime classifications."""
    if credit_median_window < 1:
        raise ValueError("credit_median_window must be >= 1.")
    if rate_change_window < 1:
        raise ValueError("rate_change_window must be >= 1.")
    if liquidity_change_window < 1:
        raise ValueError("liquidity_change_window must be >= 1.")

    df = _normalize_trading_dates(trading_dates)

    # Pillar 1: Liquidity (WALCL, WTREGEN in Millions USD; RRPONTSYD in Billions USD)
    df = _join_asof_value(df, fred_series.get("WALCL"), value_alias="walcl")
    df = _join_asof_value(df, fred_series.get("WTREGEN"), value_alias="wtregen")
    df = _join_asof_value(df, fred_series.get("RRPONTSYD"), value_alias="rrpontsyd")

    # Pillar 2: Cost of Capital (Interest Rates)
    df = _join_asof_value(df, fred_series.get("DGS10"), value_alias="dgs10")
    df = _join_asof_value(df, fred_series.get("DFII10"), value_alias="dfii10")
    df = _join_asof_value(df, fred_series.get("T10Y2Y"), value_alias="t10y2y")

    # Pillar 3: Economy (ALFRED point-in-time monthly + daily breakeven inflation)
    df = _join_asof_monthly_yoy(
        df,
        fred_series.get("INDPRO"),
        value_alias="indpro",
        yoy_alias="indpro_yoy",
        yoy_change_6m_alias="indpro_yoy_change_6m",
        available_date_alias="indpro_available_date",
    )
    df = _join_asof_cfnai(df, fred_series.get("CFNAI"))
    df = _join_asof_monthly_yoy(
        df,
        fred_series.get("CPIAUCSL"),
        value_alias="cpiaucsl",
        yoy_alias="cpi_yoy",
        yoy_change_6m_alias="cpi_yoy_change_6m",
        available_date_alias="cpi_available_date",
    )
    df = _join_asof_value(df, fred_series.get("T10YIE"), value_alias="t10yie")

    # Pillar 4: Credit Stress (BAA10Y full history + BAMLH0A0HYM2 when available)
    df = _join_asof_value_with_trailing_median(
        df,
        fred_series.get("BAA10Y"),
        value_alias="baa10y",
        median_alias="baa10y_median_756d",
        median_window=credit_median_window,
    )
    df = _join_asof_value(df, fred_series.get("BAMLH0A0HYM2"), value_alias="hy_oas")

    # Derived pillar features (strictly trailing)
    df = df.with_columns(
        pl.when(pl.col("walcl").is_not_null() & pl.col("wtregen").is_not_null())
        .then(
            pl.col("walcl")
            - pl.col("wtregen")
            - pl.col("rrpontsyd").fill_null(0.0) * 1000.0
        )
        .otherwise(pl.lit(None, dtype=pl.Float64))
        .alias("net_liquidity"),
        (pl.col("dgs10") - pl.col("dgs10").shift(rate_change_window)).alias(
            "dgs10_change_126d"
        ),
        (pl.col("dfii10") - pl.col("dfii10").shift(rate_change_window)).alias(
            "dfii10_change_126d"
        ),
        (pl.col("t10yie") - pl.col("t10yie").shift(rate_change_window)).alias(
            "t10yie_change_126d"
        ),
        pl.col("hy_oas")
        .rolling_median(
            window_size=credit_median_window,
            min_samples=credit_median_window,
        )
        .alias("hy_oas_median_756d"),
    )

    prev_net_liq = pl.col("net_liquidity").shift(liquidity_change_window)
    df = df.with_columns(
        pl.when(
            pl.col("net_liquidity").is_not_null()
            & prev_net_liq.is_not_null()
            & (prev_net_liq != 0.0)
        )
        .then((pl.col("net_liquidity") / prev_net_liq - 1.0) * 100.0)
        .otherwise(pl.lit(None, dtype=pl.Float64))
        .alias("net_liquidity_change_126d_pct"),
    )

    # Pillar boolean flags (preserving warm-up nulls)
    df = df.with_columns(
        (pl.col("net_liquidity_change_126d_pct") > 0.0).alias("liquidity_expanding"),
        (pl.col("dgs10_change_126d") > 0.0).alias("rates_rising"),
        pl.when(pl.col("cfnai_ma3").is_not_null())
        .then(pl.col("cfnai_ma3") >= 0.0)
        .when(pl.col("indpro_yoy").is_not_null())
        .then(pl.col("indpro_yoy") > 0.0)
        .otherwise(pl.lit(None, dtype=pl.Boolean))
        .alias("growth_expanding"),
        pl.when(pl.col("cfnai_ma3").is_not_null())
        .then(pl.col("cfnai_ma3") < crisis_cfnai_threshold)
        .when(pl.col("indpro_yoy").is_not_null())
        .then(pl.lit(False, dtype=pl.Boolean))
        .otherwise(pl.lit(None, dtype=pl.Boolean))
        .alias("growth_crisis"),
        pl.when(
            pl.col("cpi_yoy").is_not_null()
            & pl.col("cpi_yoy_change_6m").is_not_null()
        )
        .then(
            (pl.col("cpi_yoy_change_6m") > 0.0)
            | (pl.col("cpi_yoy") >= sticky_cpi_threshold)
        )
        .when(pl.col("t10yie_change_126d").is_not_null())
        .then(pl.col("t10yie_change_126d") > 0.0)
        .otherwise(pl.lit(None, dtype=pl.Boolean))
        .alias("inflation_rising_or_sticky"),
        pl.when(pl.col("hy_oas").is_not_null() & pl.col("hy_oas_median_756d").is_not_null())
        .then(pl.col("hy_oas") > pl.col("hy_oas_median_756d"))
        .when(pl.col("baa10y").is_not_null() & pl.col("baa10y_median_756d").is_not_null())
        .then(pl.col("baa10y") > pl.col("baa10y_median_756d"))
        .otherwise(pl.lit(None, dtype=pl.Boolean))
        .alias("hy_oas_stress"),
    )

    # Pillar regime labels + deterministic 4-bucket Layer A classification
    has_required_layer_a = (
        pl.col("growth_expanding").is_not_null()
        & pl.col("inflation_rising_or_sticky").is_not_null()
        & pl.col("rates_rising").is_not_null()
        & pl.col("hy_oas_stress").is_not_null()
    )
    is_crisis = (
        (pl.col("hy_oas") >= crisis_hy_oas_threshold).fill_null(False)
        | (pl.col("baa10y") >= crisis_baa10y_threshold).fill_null(False)
        | (pl.col("hy_oas_stress") & pl.col("growth_crisis").fill_null(False))
    )
    liquidity_contracting = pl.col("liquidity_expanding").eq(False).fill_null(False)
    liquidity_is_expanding = pl.col("liquidity_expanding").eq(True).fill_null(False)

    return df.with_columns(
        pl.when(pl.col("liquidity_expanding") == True)  # noqa: E712
        .then(pl.lit("liquidity_expanding", dtype=pl.String))
        .when(pl.col("liquidity_expanding") == False)  # noqa: E712
        .then(pl.lit("liquidity_contracting", dtype=pl.String))
        .otherwise(pl.lit(None, dtype=pl.String))
        .alias(FED_LIQUIDITY_INDICATOR),
        pl.when(pl.col("rates_rising") == True)  # noqa: E712
        .then(pl.lit("rates_rising", dtype=pl.String))
        .when(pl.col("rates_rising") == False)  # noqa: E712
        .then(pl.lit("rates_falling", dtype=pl.String))
        .otherwise(pl.lit(None, dtype=pl.String))
        .alias(RATE_DIRECTION_10Y_INDICATOR),
        pl.when(pl.col("hy_oas_stress") == True)  # noqa: E712
        .then(pl.lit("credit_stressed", dtype=pl.String))
        .when(pl.col("hy_oas_stress") == False)  # noqa: E712
        .then(pl.lit("credit_calm", dtype=pl.String))
        .otherwise(pl.lit(None, dtype=pl.String))
        .alias(CREDIT_SPREAD_STRESS_INDICATOR),
        pl.when(~has_required_layer_a)
        .then(pl.lit(None, dtype=pl.String))
        .when(is_crisis)
        .then(pl.lit("crisis", dtype=pl.String))
        .when(
            (~pl.col("growth_expanding"))
            & (
                pl.col("inflation_rising_or_sticky")
                | pl.col("rates_rising")
                | pl.col("hy_oas_stress")
                | liquidity_contracting
            )
        )
        .then(pl.lit("tightening", dtype=pl.String))
        .when(
            pl.col("growth_expanding")
            & pl.col("inflation_rising_or_sticky")
            & pl.col("rates_rising")
        )
        .then(pl.lit("reflation", dtype=pl.String))
        .when(pl.col("growth_expanding"))
        .then(pl.lit("goldilocks", dtype=pl.String))
        .when(liquidity_is_expanding)
        .then(pl.lit("goldilocks", dtype=pl.String))
        .otherwise(pl.lit("tightening", dtype=pl.String))
        .alias(MACRO_REGIME_INDICATOR),
    ).sort("observation_date")


def macro_regime_to_long_regimes(
    macro_df: pl.DataFrame,
    *,
    source: str = "fred",
    adjustment: str = "none",
) -> pl.DataFrame:
    """Convert wide macro regime output into ``market_regimes.parquet`` long format."""
    required = {
        "observation_date",
        "hy_oas",
        "hy_oas_median_756d",
        "hy_oas_stress",
        CREDIT_SPREAD_STRESS_INDICATOR,
        "dgs10_change_126d",
        "rates_rising",
        RATE_DIRECTION_10Y_INDICATOR,
        "net_liquidity_change_126d_pct",
        "liquidity_expanding",
        FED_LIQUIDITY_INDICATOR,
        MACRO_REGIME_INDICATOR,
    }
    missing = required - set(macro_df.columns)
    if missing:
        raise ValueError(f"macro_df is missing required columns: {sorted(missing)}")

    if macro_df.is_empty():
        return pl.DataFrame(schema=_LONG_REGIME_SCHEMA)

    def _project(
        indicator: str,
        indicator_value_expr: pl.Expr,
        is_on_expr: pl.Expr,
        regime_expr: pl.Expr,
    ) -> pl.DataFrame:
        return macro_df.select(
            pl.col("observation_date").cast(pl.Date).alias("observation_date"),
            pl.lit(indicator, dtype=pl.String).alias("indicator"),
            pl.lit(None, dtype=pl.String).alias("benchmark_ticker"),
            pl.lit(None, dtype=pl.Float64).alias("benchmark_close"),
            pl.lit(None, dtype=pl.Float64).alias("benchmark_ma200"),
            indicator_value_expr.cast(pl.Float64).alias("indicator_value"),
            is_on_expr.cast(pl.Boolean).alias("is_on"),
            regime_expr.cast(pl.String).alias("regime"),
            pl.lit(source, dtype=pl.String).alias("source"),
            pl.lit(adjustment, dtype=pl.String).alias("adjustment"),
        )

    macro_is_on = (
        pl.when(pl.col(MACRO_REGIME_INDICATOR).is_not_null())
        .then(pl.col(MACRO_REGIME_INDICATOR).is_in(["goldilocks", "reflation"]))
        .otherwise(pl.lit(None, dtype=pl.Boolean))
    )

    credit_value_expr = (
        pl.coalesce(
            pl.col("hy_oas") - pl.col("hy_oas_median_756d"),
            pl.col("baa10y") - pl.col("baa10y_median_756d"),
        )
        if {"baa10y", "baa10y_median_756d"}.issubset(macro_df.columns)
        else (pl.col("hy_oas") - pl.col("hy_oas_median_756d"))
    )

    frames = [
        _project(
            CREDIT_SPREAD_STRESS_INDICATOR,
            credit_value_expr,
            pl.col("hy_oas_stress"),
            pl.col(CREDIT_SPREAD_STRESS_INDICATOR),
        ),
        _project(
            RATE_DIRECTION_10Y_INDICATOR,
            pl.col("dgs10_change_126d"),
            pl.col("rates_rising"),
            pl.col(RATE_DIRECTION_10Y_INDICATOR),
        ),
        _project(
            FED_LIQUIDITY_INDICATOR,
            pl.col("net_liquidity_change_126d_pct"),
            pl.col("liquidity_expanding"),
            pl.col(FED_LIQUIDITY_INDICATOR),
        ),
        _project(
            MACRO_REGIME_INDICATOR,
            pl.col("hy_oas"),
            macro_is_on,
            pl.col(MACRO_REGIME_INDICATOR),
        ),
    ]

    return pl.concat(frames, how="vertical").sort(["indicator", "observation_date"])
