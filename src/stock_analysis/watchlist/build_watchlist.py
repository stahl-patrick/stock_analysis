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

_PLACEHOLDER_REASON = "composite_quality_score (placeholder — see watchlist scoring TODO)"


def _percentile_rank(column: str) -> pl.Expr:
    """Cross-sectional percentile rank in (0, 1] for one column; nulls → 0.5 (neutral)
    so a single missing signal neither helps nor sinks a company."""
    return (pl.col(column).rank() / pl.col(column).count()).fill_null(0.5)


def _compute_watchlist_score(latest: pl.DataFrame) -> pl.DataFrame:
    """PLACEHOLDER composite score: the mean of the quality columns' percentile ranks.

    Intentionally a stand-in; defining and backtesting real scorings is a tracked roadmap
    item (docs/roadmap/todos.md). Two-track doctrine holds: only Track A quality signals
    feed the score; Track B red flags are surfaced separately, never blended in.
    """
    present = [c for c in QUALITY_SCORE_COLUMNS if c in latest.columns]
    score = pl.mean_horizontal([_percentile_rank(c) for c in present])
    return latest.with_columns(score.alias("watchlist_score"))


def build_watchlist(
    quality_features: pl.DataFrame,
    red_flags: pl.DataFrame,
    companies: pl.DataFrame,
    top_n: int = 100,
) -> pl.DataFrame:
    """Select the top `top_n` companies into a watchlist from the star-schema fact tables.

    Joins the two track fact tables on `(cik, period_end)` and the `companies` dimension on
    `cik`, takes the latest quarter per company, ranks by a placeholder composite quality
    score, and annotates each row with a `reason`, the triggering `event_date` (filing
    date), and any active Track B red flags. Pure: frames in, one row per selected company out.

    Requires: `quality_features` with `cik`, `period_end`, `filing_date` + the
    `QUALITY_SCORE_COLUMNS`; `red_flags` with `cik`, `period_end` + the `RED_FLAG_COLUMNS`;
    `companies` with `cik`, `company_name`, `sector`, `tickers`.
    """
    latest = (
        quality_features.sort(["cik", "period_end"])
        .unique(subset=["cik"], keep="last", maintain_order=True)
        .join(red_flags, on=["cik", "period_end"], how="left")
    )

    dimension = companies.select(
        "cik",
        pl.col("name").alias("company_name"),
        "sector",
        pl.col("tickers").str.split("|").list.first().alias("company_ticker"),
    ).unique(subset=["cik"], keep="first")
    latest = latest.join(dimension, on="cik", how="left")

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
        *[c for c in QUALITY_SCORE_COLUMNS if c in selected.columns],
        "asof_period_end",
        "event_date",
    )
