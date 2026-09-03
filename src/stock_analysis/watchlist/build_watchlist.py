from __future__ import annotations

import polars as pl

# Track A quality signals the placeholder score ranks on. All are "higher is better".
QUALITY_SCORE_COLUMNS = [
    "gross_profitability",
    "fcf_margin",
    "piotroski_f_score",
    "roa_ttm",
    "revenue_acceleration",
]

# Track B red-flag columns surfaced (not scored) so the dashboard can raise them.
RED_FLAG_COLUMNS = [
    "sloan_accruals_flag",
    "cfo_ni_divergence_flag",
    "dso_trend_flag",
    "beneish_m_score_flag",
    "altman_z_score_flag",
    "goodwill_impairment_flag_3y",
    "inventory_revenue_divergence_flag",
]

MARKET_FILTER_COLUMNS = [
    "close",
    "market_cap",
    "median_dollar_volume_63d",
]

MARKET_OUTPUT_COLUMNS = [
    "trade_date",
    "close",
    "market_cap",
    "market_cap_shares_date",
    "fcf_yield",
    "median_dollar_volume_63d",
    "moving_average_200d",
    "above_moving_average_200d",
    "momentum_12_1_price_return",
]

_PLACEHOLDER_REASON = "composite_quality_score (placeholder — see watchlist scoring TODO)"


def _percentile_rank(column: str) -> pl.Expr:
    """Cross-sectional percentile rank in (0, 1]; nulls are neutral."""
    return (pl.col(column).rank() / pl.col(column).count()).fill_null(0.5)


def _compute_watchlist_score(latest: pl.DataFrame) -> pl.DataFrame:
    """Compute the placeholder quality-only composite score."""
    present = [column for column in QUALITY_SCORE_COLUMNS if column in latest.columns]
    score = pl.mean_horizontal([_percentile_rank(column) for column in present])
    return latest.with_columns(score.alias("watchlist_score"))


def _apply_market_filters(
    latest: pl.DataFrame,
    *,
    minimum_price: float,
    minimum_market_cap: float,
    minimum_median_dollar_volume: float,
) -> pl.DataFrame:
    present = [column for column in MARKET_FILTER_COLUMNS if column in latest.columns]
    if not present:
        return latest
    if len(present) != len(MARKET_FILTER_COLUMNS):
        missing = sorted(set(MARKET_FILTER_COLUMNS) - set(present))
        raise ValueError(f"market screening columns are incomplete; missing: {missing}")
    return latest.filter(
        (pl.col("close") >= minimum_price)
        & (pl.col("market_cap") >= minimum_market_cap)
        & (pl.col("median_dollar_volume_63d") >= minimum_median_dollar_volume)
    )


def build_watchlist(
    quality_features: pl.DataFrame,
    red_flags: pl.DataFrame,
    companies: pl.DataFrame,
    top_n: int = 100,
    *,
    market_features: pl.DataFrame | None = None,
    minimum_price: float = 5.0,
    minimum_market_cap: float = 300_000_000.0,
    minimum_median_dollar_volume: float = 1_000_000.0,
) -> pl.DataFrame:
    """Select the top companies from the star-schema fact tables.

    Quality and red-flag facts are required. ``top_n`` remains the fourth positional
    argument for compatibility. When the optional current market snapshot is supplied,
    the latest rows must pass the price, market-cap, and liquidity floors before ranking.
    """
    latest = (
        quality_features.sort(["cik", "period_end"])
        .unique(subset=["cik"], keep="last", maintain_order=True)
        .join(red_flags, on=["cik", "period_end"], how="left")
    )
    if market_features is not None:
        if market_features["cik"].n_unique() != market_features.height:
            raise ValueError("market_features must contain at most one current row per cik")
        latest = latest.join(market_features, on="cik", how="left")

    dimension = companies.select(
        "cik",
        pl.col("name").alias("company_name"),
        "sector",
        pl.col("tickers").str.split("|").list.first().alias("company_ticker"),
    ).unique(subset=["cik"], keep="first")
    latest = latest.join(dimension, on="cik", how="left")
    latest = _apply_market_filters(
        latest,
        minimum_price=minimum_price,
        minimum_market_cap=minimum_market_cap,
        minimum_median_dollar_volume=minimum_median_dollar_volume,
    )

    scored = _compute_watchlist_score(latest).with_columns(
        pl.col("watchlist_score")
        .rank(method="ordinal", descending=True)
        .cast(pl.Int64)
        .alias("score_rank")
    )
    active_flags = pl.concat_list(
        [
            pl.when(pl.col(flag).fill_null(False))
            .then(pl.lit(flag))
            .otherwise(pl.lit(None, dtype=pl.Utf8))
            for flag in RED_FLAG_COLUMNS
            if flag in scored.columns
        ]
    ).list.drop_nulls()

    selected = (
        scored.filter(pl.col("score_rank") <= top_n)
        .with_columns(
            pl.lit(_PLACEHOLDER_REASON).alias("reason"),
            active_flags.list.join(", ").alias("red_flags"),
            active_flags.list.len().alias("red_flag_count"),
        )
        .rename({"period_end": "asof_period_end", "filing_date": "event_date"})
        .sort("score_rank")
    )

    return selected.select(
        "cik",
        "company_ticker",
        "company_name",
        "sector",
        "watchlist_score",
        "score_rank",
        "reason",
        "red_flags",
        "red_flag_count",
        *[column for column in QUALITY_SCORE_COLUMNS if column in selected.columns],
        *[column for column in MARKET_OUTPUT_COLUMNS if column in selected.columns],
        "asof_period_end",
        "event_date",
    )
