from __future__ import annotations

from datetime import date, timedelta

import polars as pl

from stock_analysis.backtest.build_rebalance_panel import _single_basis
from stock_analysis.market_data.build_market_regimes import (
    BENCHMARK_MA200_INDICATOR,
    attach_rebalance_regimes,
)
from stock_analysis.strategies.strategy_definitions import StrategyDefinition
from stock_analysis.watchlist.score_watchlist_strategies import (
    QUALITY_WEIGHTS,
    QVM_BLOCK_WEIGHTS,
    _percentile_rank,
    add_strategy_scores,
)

_MOMENTUM = "momentum_12_1_price_return"
_SUPPORTED_STRATEGIES = (
    "quality",
    "qvm",
    "qvm_trend",
    "growth",
    "momentum",
    "swing",
    "value_fscore",
    "cannibal",
)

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
_TECHNICAL_OUTPUT_COLUMNS = [
    "ret_63d",
    "vol_63d",
    "pullback_from_20d_high",
    "below_ma50",
    "entry_gate",
]
_FACTOR_OUTPUT_COLUMNS = ["piotroski_f_score", "net_share_issuance", "entry_gate"]
_OPTIONAL_OUTPUT_COLUMNS = [BENCHMARK_MA200_INDICATOR, "entry_gate"]


def _red_flag_expressions(
    columns: set[str], red_flag_columns: tuple[str, ...]
) -> list[pl.Expr]:
    flag_expressions = [
        pl.when(pl.col(flag).fill_null(False))
        .then(pl.lit(flag))
        .otherwise(pl.lit(None, dtype=pl.String))
        for flag in red_flag_columns
        if flag in columns
    ]
    active_flags = (
        pl.concat_list(flag_expressions).list.drop_nulls()
        if flag_expressions
        else pl.lit([], dtype=pl.List(pl.String))
    )
    return [
        active_flags.list.join(", ").alias("red_flags"),
        active_flags.list.len().alias("red_flag_count"),
        (active_flags.list.len() > 0).alias("forensic_veto"),
    ]


def _add_technical_indicators(company_daily_prices: pl.DataFrame) -> pl.DataFrame:
    """Compute adjusted-price technicals per company before date/liquidity filtering."""
    high_expr = (
        pl.col("high").cast(pl.Float64)
        if "high" in company_daily_prices.columns
        else pl.col("close").cast(pl.Float64)
    )
    low_expr = (
        pl.col("low").cast(pl.Float64)
        if "low" in company_daily_prices.columns
        else pl.col("close").cast(pl.Float64)
    )
    has_volume = "volume" in company_daily_prices.columns
    vol_5d_expr = (
        pl.col("volume").cast(pl.Float64).rolling_mean(window_size=5).over("cik")
        if has_volume
        else pl.lit(None, dtype=pl.Float64)
    )
    vol_20d_expr = (
        pl.col("volume").cast(pl.Float64).rolling_mean(window_size=20).over("cik")
        if has_volume
        else pl.lit(None, dtype=pl.Float64)
    )
    return (
        company_daily_prices.sort("cik", "trade_date")
        .with_columns(
            pl.col("close").shift(1).over("cik").alias("_prev_close"),
            high_expr.alias("_high_source"),
            low_expr.alias("_low"),
        )
        .with_columns(
            (pl.col("close") / pl.col("_prev_close") - 1.0).alias("_daily_ret"),
            pl.max_horizontal(
                pl.col("_high_source") - pl.col("_low"),
                (pl.col("_high_source") - pl.col("_prev_close")).abs(),
                (pl.col("_low") - pl.col("_prev_close")).abs(),
            ).alias("_true_range"),
        )
        .with_columns(
            pl.col("close").rolling_mean(window_size=10).over("cik").alias("_ma10"),
            pl.col("close").rolling_mean(window_size=20).over("cik").alias("_ma20"),
            pl.col("close").rolling_mean(window_size=50).over("cik").alias("_ma50"),
            (pl.col("close") / pl.col("close").shift(63).over("cik") - 1.0).alias("ret_63d"),
            pl.col("_daily_ret").rolling_std(window_size=63).over("cik").alias("vol_63d"),
            pl.col("_high_source").rolling_max(window_size=20).over("cik").alias("_high_20d"),
            pl.col("_high_source").shift(1).over("cik").alias("_prior_high"),
            pl.col("_true_range").rolling_mean(window_size=14).over("cik").alias("_atr_14"),
            vol_5d_expr.alias("_vol_5d"),
            vol_20d_expr.alias("_vol_20d"),
        )
        .drop("_daily_ret", "_high_source", "_prev_close", "_true_range")
    )


def _attach_benchmark_ret_63d(
    sessions: pl.DataFrame, market_regimes: pl.DataFrame
) -> pl.DataFrame:
    """Attach benchmark 63-session return observed strictly before trade_date."""
    selected = (
        market_regimes.filter(pl.col("indicator") == BENCHMARK_MA200_INDICATOR)
        if "indicator" in market_regimes.columns
        else market_regimes
    )
    lookup = (
        selected.select(
            pl.col("observation_date").cast(pl.Date).alias("_bench_obs_date"),
            pl.col("benchmark_close").cast(pl.Float64),
        )
        .filter(pl.col("_bench_obs_date").is_not_null())
        .sort("_bench_obs_date")
        .with_columns(
            (pl.col("benchmark_close") / pl.col("benchmark_close").shift(63) - 1.0).alias(
                "_benchmark_ret_63d"
            )
        )
        .select("_bench_obs_date", "_benchmark_ret_63d")
    )
    if sessions.is_empty():
        return sessions.with_columns(pl.lit(None, dtype=pl.Float64).alias("_benchmark_ret_63d"))
    return (
        sessions.with_row_index("_bench_row_order")
        .with_columns(
            (pl.col("trade_date").cast(pl.Date) - pl.duration(days=1)).alias("_bench_lookup_date")
        )
        .sort("_bench_lookup_date")
        .join_asof(
            lookup,
            left_on="_bench_lookup_date",
            right_on="_bench_obs_date",
            strategy="backward",
        )
        .sort("_bench_row_order")
        .drop("_bench_row_order", "_bench_lookup_date", "_bench_obs_date")
    )


def _add_momentum_or_swing_scores(
    definition: StrategyDefinition, frame: pl.DataFrame
) -> pl.DataFrame:
    """Score S11 momentum or S12 swing using vol-adjusted 63d momentum and hard gates."""
    scored = (
        add_strategy_scores(frame)
        .filter(pl.col("strategy") == "quality")
        .with_columns(
            pl.when(pl.col("strategy_eligible"))
            .then(pl.col("quality_score"))
            .alias("_eligible_quality_score"),
            pl.when(
                pl.col("ret_63d").is_not_null()
                & pl.col("vol_63d").is_not_null()
                & (pl.col("vol_63d") > 0)
            )
            .then(pl.col("ret_63d") / pl.col("vol_63d"))
            .otherwise(pl.lit(None, dtype=pl.Float64))
            .alias("_vol_adj_momentum"),
            pl.when(pl.col("_high_20d").is_not_null() & (pl.col("_high_20d") > 0))
            .then((pl.col("_high_20d") - pl.col("close")) / pl.col("_high_20d"))
            .otherwise(pl.lit(None, dtype=pl.Float64))
            .alias("pullback_from_20d_high"),
        )
        .with_columns(
            (
                pl.col("_eligible_quality_score").rank("average").over("strategy_date")
                / pl.col("_eligible_quality_score").count().over("strategy_date")
            ).alias("_quality_percentile")
        )
    )

    if definition.top_sector_count is not None:
        sector_ranks = (
            scored.group_by("strategy_date", "sector")
            .agg(pl.col("ret_63d").mean().alias("_sector_ret_63d"))
            .with_columns(
                pl.col("_sector_ret_63d")
                .rank(method="min", descending=True)
                .over("strategy_date")
                .alias("_sector_rank")
            )
        )
        scored = scored.join(sector_ranks, on=["strategy_date", "sector"], how="left")

    entry_gate = pl.lit(True)
    if definition.top_sector_count is not None:
        entry_gate = (
            entry_gate
            & (pl.col("_sector_rank") <= definition.top_sector_count)
            & (pl.col("_sector_ret_63d") > 0)
        )
    if definition.minimum_quality_percentile is not None:
        entry_gate = entry_gate & (
            pl.col("_quality_percentile") >= definition.minimum_quality_percentile
        )
    if definition.require_above_ma50:
        ma50_gt_ma200 = (
            pl.col("_ma50") > pl.col("moving_average_200d")
            if "moving_average_200d" in scored.columns
            else pl.col("above_moving_average_200d").fill_null(False)
        )
        entry_gate = entry_gate & (pl.col("close") > pl.col("_ma50")) & ma50_gt_ma200
    if definition.max_extension_above_ma20 is not None:
        entry_gate = entry_gate & (
            pl.col("close") <= pl.col("_ma20") * (1.0 + definition.max_extension_above_ma20)
        )
    if definition.swing_pullback_min is not None and definition.swing_pullback_max is not None:
        if definition.require_strict_reversal:
            reversal_close = (
                (pl.col("close") > pl.col("_prior_high"))
                & (pl.col("close") > pl.col("_ma10"))
                & (pl.col("_low") >= pl.col("_ma50") * 0.98)
            )
        else:
            reversal_close = (pl.col("close") > pl.col("_prior_high")) | (
                pl.col("close") > pl.col("_ma10")
            )
        entry_gate = (
            entry_gate
            & (pl.col("pullback_from_20d_high") >= definition.swing_pullback_min)
            & (pl.col("pullback_from_20d_high") <= definition.swing_pullback_max)
            & reversal_close
        )
    if definition.require_relative_strength and "_benchmark_ret_63d" in scored.columns:
        entry_gate = entry_gate & (pl.col("ret_63d") > pl.col("_benchmark_ret_63d"))
    if definition.require_volume_contraction and "volume" in scored.columns:
        entry_gate = entry_gate & (pl.col("_vol_5d") < pl.col("_vol_20d"))
    if definition.max_atr_pct is not None:
        entry_gate = (
            entry_gate
            & (pl.col("close") > 0)
            & ((pl.col("_atr_14") / pl.col("close")) <= definition.max_atr_pct)
        )
    if definition.require_market_regime_on and BENCHMARK_MA200_INDICATOR in scored.columns:
        entry_gate = entry_gate & (pl.col(BENCHMARK_MA200_INDICATOR) == "above_ma200")

    return scored.with_columns(
        pl.lit(definition.strategy_id).alias("strategy"),
        pl.col("_vol_adj_momentum").alias("watchlist_score"),
        pl.col("_vol_adj_momentum").alias("momentum_score"),
        pl.col("_vol_adj_momentum").is_not_null().alias("strategy_eligible"),
        (pl.col("close") < pl.col("_ma50")).fill_null(False).alias("below_ma50"),
        entry_gate.fill_null(False).alias("entry_gate"),
        *_red_flag_expressions(set(scored.columns), definition.red_flag_columns),
    )


def _add_value_fscore_scores(
    definition: StrategyDefinition, frame: pl.DataFrame
) -> pl.DataFrame:
    """Score Factor #15/#19: 60% FCF yield percentile + 40% Piotroski F-score percentile."""
    scored = frame.with_columns(pl.col("sector").fill_null("Unknown")).with_columns(
        _percentile_rank("fcf_yield").alias("fcf_yield_percentile"),
        _percentile_rank("piotroski_f_score").alias("piotroski_f_score_percentile"),
    )
    entry_gate = pl.col("fcf_yield") > 0
    if definition.minimum_piotroski_f_score is not None:
        entry_gate = entry_gate & (
            pl.col("piotroski_f_score") >= definition.minimum_piotroski_f_score
        )
    if definition.require_market_regime_on and BENCHMARK_MA200_INDICATOR in scored.columns:
        entry_gate = entry_gate & (pl.col(BENCHMARK_MA200_INDICATOR) == "above_ma200")
    return scored.with_columns(
        pl.lit(definition.strategy_id).alias("strategy"),
        (
            0.60 * pl.col("fcf_yield_percentile")
            + 0.40 * pl.col("piotroski_f_score_percentile")
        ).alias("watchlist_score"),
        (pl.col("fcf_yield").is_not_null() & pl.col("piotroski_f_score").is_not_null()).alias(
            "strategy_eligible"
        ),
        entry_gate.fill_null(False).alias("entry_gate"),
        *_red_flag_expressions(set(scored.columns), definition.red_flag_columns),
    )


def _add_cannibal_scores(definition: StrategyDefinition, frame: pl.DataFrame) -> pl.DataFrame:
    """Score Factor #7: 50% net_share_issuance percentile (positive = buybacks) + 50% FCF yield percentile."""
    scored = (
        frame.with_columns(pl.col("sector").fill_null("Unknown"))
        .with_columns(
            _percentile_rank("net_share_issuance").alias("net_buyback_percentile"),
            _percentile_rank("fcf_yield").alias("fcf_yield_percentile"),
        )
    )
    entry_gate = pl.col("fcf_yield") > 0
    if definition.minimum_net_share_issuance is not None:
        entry_gate = entry_gate & (
            pl.col("net_share_issuance") >= definition.minimum_net_share_issuance
        )
    if definition.require_market_regime_on and BENCHMARK_MA200_INDICATOR in scored.columns:
        entry_gate = entry_gate & (pl.col(BENCHMARK_MA200_INDICATOR) == "above_ma200")
    return scored.with_columns(
        pl.lit(definition.strategy_id).alias("strategy"),
        (
            0.50 * pl.col("net_buyback_percentile")
            + 0.50 * pl.col("fcf_yield_percentile")
        ).alias("watchlist_score"),
        (pl.col("net_share_issuance").is_not_null() & pl.col("fcf_yield").is_not_null()).alias(
            "strategy_eligible"
        ),
        entry_gate.fill_null(False).alias("entry_gate"),
        *_red_flag_expressions(set(scored.columns), definition.red_flag_columns),
    )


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
    if definition.require_market_regime_on and BENCHMARK_MA200_INDICATOR in scored.columns:
        entry_gate = entry_gate & (pl.col(BENCHMARK_MA200_INDICATOR) == "above_ma200")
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
    market_regimes: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """Score one strategy version on every session of each company, as known that session.

    This is LIMITED retrospective research: the company universe is today's and the bulk
    fundamentals are restated. Price floor, market cap, FCF yield and liquidity use the raw
    close of the session; returns, momentum and the 200-day trend flag come from the adjusted
    series of the same source. Gated definitions add an `entry_gate` column.
    """
    if definition.strategy_id not in _SUPPORTED_STRATEGIES:
        raise ValueError(f"Unknown strategy_id: {definition.strategy_id!r}")
    if definition.require_market_regime_on and market_regimes is None:
        raise ValueError("market_regimes is required when require_market_regime_on is True")

    is_growth = definition.strategy_id == "growth"
    is_technical = definition.strategy_id in ("momentum", "swing")
    is_value_fscore = definition.strategy_id == "value_fscore"
    is_cannibal = definition.strategy_id == "cannibal"
    uses_quality_scores = definition.strategy_id in (
        "quality",
        "qvm",
        "qvm_trend",
        "momentum",
        "swing",
    )

    required_features = {
        "cik",
        "sector",
        "period_end",
        "filing_date",
        "common_shares_outstanding",
        "fcf_ttm",
    }
    if is_growth:
        required_features |= _growth_required_features(definition)
    elif uses_quality_scores:
        required_features |= set(QUALITY_WEIGHTS)
    elif is_value_fscore:
        required_features.add("piotroski_f_score")
    elif is_cannibal:
        required_features.add("net_share_issuance")

    missing = required_features - set(features.columns)
    if missing:
        raise ValueError(f"features is missing required columns: {sorted(missing)}")

    required_adjusted = {"cik", "trade_date", "close"}
    if definition.strategy_id in ("quality", "qvm", "qvm_trend", "growth"):
        required_adjusted.add(_MOMENTUM)
    if definition.require_above_moving_average_200d or (
        definition.require_above_ma50
        and "moving_average_200d" not in company_daily_prices.columns
    ):
        required_adjusted.add("above_moving_average_200d")

    source, _ = _validate_prices(company_daily_prices, "company_daily_prices", required_adjusted)
    raw_source, raw_adjustment = _validate_prices(
        raw_company_daily_prices,
        "raw_company_daily_prices",
        {"cik", "trade_date", "close", "median_dollar_volume_63d"},
    )
    if raw_adjustment != "raw" or raw_source != source:
        raise ValueError("raw_company_daily_prices must be the selected source on the raw basis")
    if uses_quality_scores and (
        dict(definition.quality_weights) != QUALITY_WEIGHTS
        or (
            definition.block_weights is not None
            and dict(definition.block_weights) != QVM_BLOCK_WEIGHTS
        )
    ):
        raise NotImplementedError(
            "add_strategy_scores only implements the v1 quality and block weights"
        )

    adjusted_prices = (
        _add_technical_indicators(company_daily_prices) if is_technical else company_daily_prices
    )
    adjusted_candidates = (
        "close",
        "low",
        "volume",
        "momentum_12_1_price_return",
        "above_moving_average_200d",
        "moving_average_200d",
        *(
            (
                "_ma10",
                "_ma20",
                "_ma50",
                "ret_63d",
                "vol_63d",
                "_high_20d",
                "_prior_high",
                "_low",
                "_atr_14",
                "_vol_5d",
                "_vol_20d",
            )
            if is_technical
            else ()
        ),
    )
    adjusted_columns = [
        column for column in adjusted_candidates if column in adjusted_prices.columns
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
            adjusted_prices.select("cik", "trade_date", *adjusted_columns),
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

    if market_regimes is not None:
        sessions = attach_rebalance_regimes(
            sessions,
            market_regimes,
            date_column="trade_date",
            indicator=BENCHMARK_MA200_INDICATOR,
        )
        if definition.require_relative_strength and "benchmark_close" in market_regimes.columns:
            sessions = _attach_benchmark_ret_63d(sessions, market_regimes)

    sessions_with_date = sessions.with_columns(pl.col("trade_date").alias("strategy_date"))
    if is_growth:
        scored_base = _add_growth_scores(definition, sessions_with_date)
    elif is_technical:
        scored_base = _add_momentum_or_swing_scores(definition, sessions_with_date)
    elif is_value_fscore:
        scored_base = _add_value_fscore_scores(definition, sessions_with_date)
    elif is_cannibal:
        scored_base = _add_cannibal_scores(definition, sessions_with_date)
    else:
        base_strategy = "qvm" if definition.strategy_id == "qvm_trend" else definition.strategy_id
        scored_base = add_strategy_scores(sessions_with_date).filter(
            pl.col("strategy") == base_strategy
        )
        if definition.require_market_regime_on and BENCHMARK_MA200_INDICATOR in scored_base.columns:
            scored_base = scored_base.with_columns(
                (pl.col(BENCHMARK_MA200_INDICATOR) == "above_ma200")
                .fill_null(False)
                .alias("entry_gate")
            )

    scored = (
        scored_base.with_columns(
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
        if column.endswith("_percentile")
        and column != "score_percentile"
        and not column.startswith("_")
    ]
    extra_columns = (
        _GROWTH_OUTPUT_COLUMNS
        if is_growth
        else _TECHNICAL_OUTPUT_COLUMNS
        if is_technical
        else _FACTOR_OUTPUT_COLUMNS
        if (is_value_fscore or is_cannibal)
        else []
    )
    output_columns = list(dict.fromkeys([*_OUTPUT_COLUMNS, *extra_columns, *_OPTIONAL_OUTPUT_COLUMNS]))
    columns = [column for column in output_columns if column in scored.columns]
    return scored.select(*columns, *percentile_columns).sort("as_of_date", "cik")
