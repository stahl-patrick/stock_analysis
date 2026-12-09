from __future__ import annotations

from datetime import date, timedelta

import polars as pl

from stock_analysis.backtest.build_rebalance_panel import _single_basis
from stock_analysis.strategies.strategy_definitions import StrategyDefinition
from stock_analysis.watchlist.score_watchlist_strategies import (
    QUALITY_WEIGHTS,
    QVM_BLOCK_WEIGHTS,
    _percentile_rank,
    add_strategy_scores,
)

_MOMENTUM = "momentum_12_1_price_return"

_OUTPUT_COLUMNS = [
    "strategy_id",
    "version",
    "as_of_date",
    "cik",
    "ticker",
    "sector",
    "filing_date",
    "period_end",
    "close",
    "raw_close",
    "market_cap",
    "fcf_ttm",
    "fcf_yield",
    "fcf_yield_p80_3y",
    "fcf_yield_history_sessions",
    "momentum_12_1_price_return",
    "above_moving_average_200d",
    "strategy_score",
    "strategy_eligible",
    "score_percentile",
    "quality_score",
    "value_score",
    "momentum_score",
    "forensic_veto",
    "red_flags",
    "red_flag_count",
]
_GROWTH_OUTPUT_COLUMNS = ["revenue_trend_rolling_12_months", "operating_cash_flow_ttm", "entry_gate"]


def _growth_required_features(definition: StrategyDefinition) -> set[str]:
    required = {
        *(column for column in definition.growth_weights or {} if column != _MOMENTUM),
        *definition.red_flag_columns,
    }
    if definition.minimum_revenue_growth is not None:
        required.add("revenue_trend_rolling_12_months")
    if definition.require_positive_operating_cash_flow:
        required.add("operating_cash_flow_ttm")
    return required


def _add_growth_scores(definition: StrategyDefinition, frame: pl.DataFrame) -> pl.DataFrame:
    """Score S10 growth: weighted sector/date percentile ranks, red flags and entry gates."""
    weights = dict(definition.growth_weights or {})
    fundamentals = [column for column in weights if column != _MOMENTUM]
    scored = frame.with_columns(pl.col("sector").fill_null("Unknown"))
    scored = scored.with_columns(
        *[_percentile_rank(column).alias(f"{column}_percentile") for column in weights]
    )
    active_flags = pl.concat_list(
        [
            pl.when(pl.col(flag).fill_null(False))
            .then(pl.lit(flag))
            .otherwise(pl.lit(None, dtype=pl.String))
            for flag in definition.red_flag_columns
        ]
    ).list.drop_nulls()
    entry_gate = pl.lit(True)
    if definition.minimum_revenue_growth is not None:
        entry_gate = entry_gate & (
            pl.col("revenue_trend_rolling_12_months") >= definition.minimum_revenue_growth
        )
    if definition.require_positive_operating_cash_flow:
        entry_gate = entry_gate & (pl.col("operating_cash_flow_ttm") > 0)
    fundamental_count = pl.sum_horizontal(
        [pl.col(column).is_not_null().cast(pl.Int8) for column in fundamentals]
    )
    return scored.with_columns(
        pl.lit(definition.strategy_id).alias("strategy"),
        pl.sum_horizontal(
            [pl.col(f"{column}_percentile") * weight for column, weight in weights.items()]
        ).alias("watchlist_score"),
        (
            (fundamental_count >= definition.minimum_quality_inputs)
            & pl.col(_MOMENTUM).is_not_null()
        ).alias("strategy_eligible"),
        active_flags.list.join(", ").alias("red_flags"),
        active_flags.list.len().alias("red_flag_count"),
        (active_flags.list.len() > 0).alias("forensic_veto"),
        entry_gate.fill_null(False).alias("entry_gate"),
    )


def _validate_prices(
    prices: pl.DataFrame, name: str, required: set[str]
) -> tuple[str | None, str | None]:
    missing = required - set(prices.columns)
    if missing:
        raise ValueError(f"{name} is missing required columns: {sorted(missing)}")
    if prices.select(pl.struct("cik", "trade_date").is_duplicated().any()).item():
        raise ValueError(f"{name} must contain one row per (cik, trade_date)")
    return _single_basis(prices)


def score_strategy_sessions(
    definition: StrategyDefinition,
    features: pl.DataFrame,
    company_daily_prices: pl.DataFrame,
    raw_company_daily_prices: pl.DataFrame,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
) -> pl.DataFrame:
    """Score one strategy version on every session of each company, as known that session.

    This is LIMITED retrospective research: the company universe is today's and the bulk
    fundamentals are restated. Price floor, market cap, FCF yield and liquidity use the raw
    close of the session; returns, momentum and the 200-day trend flag come from the adjusted
    series of the same source. `growth` definitions add an `entry_gate` column.
    """
    if definition.strategy_id not in ("quality", "qvm", "growth"):
        raise ValueError(f"Unknown strategy_id: {definition.strategy_id!r}")
    is_growth = definition.strategy_id == "growth"
    required_features = {
        "cik",
        "sector",
        "period_end",
        "filing_date",
        "common_shares_outstanding",
        "fcf_ttm",
        *(_growth_required_features(definition) if is_growth else QUALITY_WEIGHTS),
    }
    missing = required_features - set(features.columns)
    if missing:
        raise ValueError(f"features is missing required columns: {sorted(missing)}")
    required_adjusted = {"cik", "trade_date", "close", _MOMENTUM}
    if definition.require_above_moving_average_200d:
        required_adjusted.add("above_moving_average_200d")
    source, _ = _validate_prices(company_daily_prices, "company_daily_prices", required_adjusted)
    raw_source, raw_adjustment = _validate_prices(
        raw_company_daily_prices,
        "raw_company_daily_prices",
        {"cik", "trade_date", "close", "median_dollar_volume_63d"},
    )
    if raw_adjustment != "raw" or raw_source != source:
        raise ValueError("raw_company_daily_prices must be the selected source on the raw basis")
    if not is_growth and (
        dict(definition.quality_weights) != QUALITY_WEIGHTS
        or (
            definition.block_weights is not None
            and dict(definition.block_weights) != QVM_BLOCK_WEIGHTS
        )
    ):
        raise NotImplementedError(
            "add_strategy_scores only implements the v1 quality and block weights"
        )

    adjusted_columns = [
        column
        for column in ("close", "momentum_12_1_price_return", "above_moving_average_200d")
        if column in company_daily_prices.columns
    ]
    sessions = (
        raw_company_daily_prices.select(
            "cik",
            "trade_date",
            *[column for column in ("ticker",) if column in raw_company_daily_prices.columns],
            pl.col("close").alias("raw_close"),
            pl.col("median_dollar_volume_63d").alias("raw_median_dollar_volume_63d"),
        )
        .join(
            company_daily_prices.select("cik", "trade_date", *adjusted_columns),
            on=["cik", "trade_date"],
            how="left",
        )
        .sort("cik", "trade_date")
    )

    latest_features = (
        features.sort("cik", "filing_date", "period_end")
        .unique(subset=["cik", "filing_date"], keep="last", maintain_order=True)
        .sort("cik", "filing_date")
    )
    sessions = sessions.join_asof(
        latest_features,
        left_on="trade_date",
        right_on="filing_date",
        by="cik",
        strategy="backward",
        tolerance=timedelta(days=definition.maximum_filing_age_days),
    )

    market_cap = pl.col("raw_close") * pl.col("common_shares_outstanding")
    sessions = sessions.with_columns(
        market_cap.alias("market_cap"),
        pl.when(market_cap > 0)
        .then(pl.col("fcf_ttm") / market_cap)
        .otherwise(None)
        .alias("fcf_yield"),
        pl.int_range(pl.len()).over("cik").alias("_session_index"),
    )

    window = f"{definition.opportunity_lookback_sessions}i"
    history = (
        sessions.filter(pl.col("fcf_yield").is_not_null())
        .select(
            "cik",
            "trade_date",
            pl.col("fcf_yield")
            .rolling_quantile_by(
                "_session_index",
                window_size=window,
                quantile=definition.opportunity_fcf_yield_quantile,
                interpolation="linear",
                min_samples=definition.opportunity_minimum_history_sessions,
            )
            .over("cik")
            .alias("fcf_yield_p80_3y"),
            pl.col("fcf_yield")
            .is_not_null()
            .cast(pl.UInt32)
            .rolling_sum_by("_session_index", window_size=window, min_samples=1)
            .over("cik")
            .alias("fcf_yield_history_sessions"),
        )
    )
    sessions = sessions.join(history, on=["cik", "trade_date"], how="left")

    if start_date is not None:
        sessions = sessions.filter(pl.col("trade_date") >= start_date)
    if end_date is not None:
        sessions = sessions.filter(pl.col("trade_date") <= end_date)
    sessions = sessions.filter(
        pl.col("filing_date").is_not_null()
        & (pl.col("raw_close") >= definition.minimum_price)
        & (pl.col("market_cap") >= definition.minimum_market_cap)
        & (pl.col("raw_median_dollar_volume_63d") >= definition.minimum_median_dollar_volume)
    )

    scored = (
        (
            _add_growth_scores(definition, sessions.with_columns(pl.col("trade_date").alias("strategy_date")))
            if is_growth
            else add_strategy_scores(
                sessions.with_columns(pl.col("trade_date").alias("strategy_date"))
            ).filter(pl.col("strategy") == definition.strategy_id)
        )
        .with_columns(
            pl.lit(definition.strategy_id).alias("strategy_id"),
            pl.lit(definition.version).alias("version"),
            pl.col("trade_date").alias("as_of_date"),
            pl.col("watchlist_score").alias("strategy_score"),
            pl.when(pl.col("strategy_eligible"))
            .then(pl.col("watchlist_score"))
            .alias("_eligible_score"),
        )
        .with_columns(
            (
                pl.col("_eligible_score").rank("average").over("as_of_date")
                / pl.col("_eligible_score").count().over("as_of_date")
            ).alias("score_percentile")
        )
    )
    percentile_columns = [
        column
        for column in scored.columns
        if column.endswith("_percentile") and column != "score_percentile"
    ]
    output_columns = [*_OUTPUT_COLUMNS, *(_GROWTH_OUTPUT_COLUMNS if is_growth else [])]
    columns = [column for column in output_columns if column in scored.columns]
    return scored.select(*columns, *percentile_columns).sort("as_of_date", "cik")
