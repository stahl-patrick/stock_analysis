from __future__ import annotations

import polars as pl

QUALITY_WEIGHTS = {
    "gross_profitability": 0.25,
    "fcf_margin": 0.25,
    "piotroski_f_score": 0.20,
    "roa_ttm": 0.20,
    "revenue_acceleration": 0.10,
}
QVM_BLOCK_WEIGHTS = {
    "quality_score": 0.50,
    "value_score": 0.25,
    "momentum_score": 0.25,
}
RED_FLAG_COLUMNS = [
    "sloan_accruals_flag",
    "cfo_ni_divergence_flag",
    "dso_trend_flag",
    "beneish_m_score_flag",
    "altman_z_score_flag",
    "goodwill_impairment_flag_3y",
    "inventory_revenue_divergence_flag",
]


def _percentile_rank(column: str) -> pl.Expr:
    groups = ["sector", "strategy_date"]
    return (
        pl.col(column).rank(method="average").over(groups)
        / pl.col(column).count().over(groups)
    ).fill_null(0.5)


def add_strategy_scores(frame: pl.DataFrame) -> pl.DataFrame:
    """Add fixed Quality and QVM scores within each sector/date cross-section."""
    required = {"cik", "sector", "strategy_date", *QUALITY_WEIGHTS}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(f"strategy input is missing required columns: {sorted(missing)}")

    scored = frame.with_columns(pl.col("sector").fill_null("Unknown"))
    rank_columns = [*QUALITY_WEIGHTS]
    for optional in ("fcf_yield", "momentum_12_1_price_return"):
        if optional in scored.columns:
            rank_columns.append(optional)
    scored = scored.with_columns(
        *[_percentile_rank(column).alias(f"{column}_percentile") for column in rank_columns]
    )
    quality_score = pl.sum_horizontal(
        [pl.col(f"{column}_percentile") * weight for column, weight in QUALITY_WEIGHTS.items()]
    )
    quality_input_count = pl.sum_horizontal(
        [pl.col(column).is_not_null().cast(pl.Int8) for column in QUALITY_WEIGHTS]
    )
    flag_expressions = [
        pl.when(pl.col(flag).fill_null(False))
        .then(pl.lit(flag))
        .otherwise(pl.lit(None, dtype=pl.String))
        for flag in RED_FLAG_COLUMNS
        if flag in scored.columns
    ]
    active_flags = (
        pl.concat_list(flag_expressions).list.drop_nulls()
        if flag_expressions
        else pl.lit([], dtype=pl.List(pl.String))
    )
    scored = scored.with_columns(
        quality_score.alias("quality_score"),
        quality_input_count.alias("quality_input_count"),
        active_flags.list.join(", ").alias("red_flags"),
        active_flags.list.len().alias("red_flag_count"),
    ).with_columns((pl.col("red_flag_count") > 0).alias("forensic_veto"))

    quality = scored.with_columns(
        pl.lit("quality").alias("strategy"),
        pl.col("quality_score").alias("watchlist_score"),
        (pl.col("quality_input_count") >= 3).alias("strategy_eligible"),
        pl.lit(None, dtype=pl.Float64).alias("value_score"),
        pl.lit(None, dtype=pl.Float64).alias("momentum_score"),
    )

    has_qvm_inputs = {
        "fcf_yield",
        "momentum_12_1_price_return",
    }.issubset(scored.columns)
    if has_qvm_inputs:
        qvm = scored.with_columns(
            pl.col("fcf_yield_percentile").alias("value_score"),
            pl.col("momentum_12_1_price_return_percentile").alias("momentum_score"),
        ).with_columns(
            pl.lit("qvm").alias("strategy"),
            (
                pl.col("quality_score") * QVM_BLOCK_WEIGHTS["quality_score"]
                + pl.col("value_score") * QVM_BLOCK_WEIGHTS["value_score"]
                + pl.col("momentum_score") * QVM_BLOCK_WEIGHTS["momentum_score"]
            ).alias("watchlist_score"),
            (
                (pl.col("quality_input_count") >= 3)
                & pl.col("fcf_yield").is_not_null()
                & pl.col("momentum_12_1_price_return").is_not_null()
            ).alias("strategy_eligible"),
        )
    else:
        qvm = scored.with_columns(
            pl.lit("qvm").alias("strategy"),
            pl.lit(None, dtype=pl.Float64).alias("watchlist_score"),
            pl.lit(False).alias("strategy_eligible"),
            pl.lit(None, dtype=pl.Float64).alias("value_score"),
            pl.lit(None, dtype=pl.Float64).alias("momentum_score"),
        )
    return pl.concat([quality, qvm], how="diagonal_relaxed")