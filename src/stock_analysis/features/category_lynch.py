from __future__ import annotations

import polars as pl

from stock_analysis.features.add_trailing_twelve_months import ttm_expr
from stock_analysis.features.safe_ratio import safe_ratio

FAST_GROWER_MINIMUM_EPS_GROWTH = 0.20
FAST_GROWER_MINIMUM_REVENUE_GROWTH = 0.15
STALWART_MINIMUM_EPS_GROWTH = 0.08
STALWART_MAXIMUM_ROA_CV = 0.5
STALWART_MINIMUM_MARKET_CAP = 10_000_000_000.0

GROWTH_YEARS = 3
GROWTH_LAG_QUARTERS = 4 * GROWTH_YEARS
PROFITABLE_WINDOW_QUARTERS = 12
# A 3-year TTM-to-TTM comparison spans 16 quarters: the earlier TTM window starts 15
# quarters before the current period.
REQUIRED_CONTIGUOUS_QUARTERS = GROWTH_LAG_QUARTERS + 4
MAXIMUM_QUARTER_GAP_DAYS = 100

LYNCH_CATEGORIES = ("fast_grower", "stalwart", "unclassified")


def _annualized_growth(current: pl.Expr, previous: pl.Expr) -> pl.Expr:
    ratio = safe_ratio(current, previous)
    return pl.when((current > 0) & (previous > 0)).then(ratio ** (1 / GROWTH_YEARS) - 1)


def classify_lynch_category(basics: pl.DataFrame) -> pl.DataFrame:
    """Add Peter Lynch fundamental categories (fast growers and stalwarts only).

        eps_ttm = TTM net_income / common_shares_outstanding        (period-end shares)
        eps_growth_3y = (eps_ttm[t] / eps_ttm[t-12]) ** (1/3) - 1  (both must be > 0)
        revenue_growth_3y = same on TTM revenue
        positive_net_income_quarters_12q = quarters with net_income > 0 in the last 12
        roa_cv_12q = std / mean of quarterly net_income / total_assets over 12 quarters

    fast_grower: eps_growth_3y >= 20% and revenue_growth_3y >= 15%.
    stalwart: 8% <= eps_growth_3y < 20%, all 12 quarters profitable and roa_cv_12q <= 0.5.
    The stalwart >= $10B market cap rule is applied at each rebalance date by
    `build_rebalance_panel`, so this column is the fundamental candidate only.

    Utilities, companies without 16 contiguous quarters (gaps above 100 days) and
    rows with missing or non-positive earnings stay `unclassified`; every row
    carries a `lynch_fundamental_reason`. Rows are never dropped.

    Requires `cik`, `period_end`, `net_income`, `revenue`, `total_assets`,
    `common_shares_outstanding`; `is_utility` is used when present.
    """
    gap_days = pl.col("period_end").diff().dt.total_days().over("cik")
    contiguous = (
        gap_days.rolling_max(window_size=REQUIRED_CONTIGUOUS_QUARTERS - 1).over("cik")
        <= MAXIMUM_QUARTER_GAP_DAYS
    ).fill_null(False)

    eps_ttm = safe_ratio(ttm_expr("net_income"), pl.col("common_shares_outstanding"))
    revenue_ttm = ttm_expr("revenue")
    quarterly_roa = safe_ratio(pl.col("net_income"), pl.col("total_assets"))
    positive_quarters = (
        (pl.col("net_income") > 0)
        .cast(pl.Int32)
        .rolling_sum(window_size=PROFITABLE_WINDOW_QUARTERS)
        .over("cik")
    )
    roa_cv = safe_ratio(
        quarterly_roa.rolling_std(window_size=PROFITABLE_WINDOW_QUARTERS).over("cik"),
        quarterly_roa.rolling_mean(window_size=PROFITABLE_WINDOW_QUARTERS).over("cik"),
    )

    enriched = basics.with_columns(
        eps_ttm.alias("eps_ttm"),
        revenue_ttm.alias("_lynch_revenue_ttm"),
        positive_quarters.alias("positive_net_income_quarters_12q"),
        roa_cv.alias("roa_cv_12q"),
        contiguous.alias("_lynch_contiguous"),
    ).with_columns(
        _annualized_growth(
            pl.col("eps_ttm"), pl.col("eps_ttm").shift(GROWTH_LAG_QUARTERS).over("cik")
        ).alias("eps_growth_3y"),
        _annualized_growth(
            pl.col("_lynch_revenue_ttm"),
            pl.col("_lynch_revenue_ttm").shift(GROWTH_LAG_QUARTERS).over("cik"),
        ).alias("revenue_growth_3y"),
        pl.col("eps_ttm").shift(GROWTH_LAG_QUARTERS).over("cik").alias("_lynch_eps_ttm_3y_ago"),
    )

    is_utility = (
        pl.col("is_utility").fill_null(False) if "is_utility" in basics.columns else pl.lit(False)
    )
    eps_growth = pl.col("eps_growth_3y")
    reason = (
        pl.when(is_utility).then(pl.lit("utility_excluded"))
        .when(~pl.col("_lynch_contiguous")).then(pl.lit("insufficient_history"))
        .when(pl.col("eps_ttm").is_null() | pl.col("_lynch_eps_ttm_3y_ago").is_null())
        .then(pl.lit("missing_inputs"))
        .when(eps_growth.is_null()).then(pl.lit("nonpositive_earnings"))
        .when(eps_growth >= FAST_GROWER_MINIMUM_EPS_GROWTH).then(
            pl.when(pl.col("revenue_growth_3y").is_null()).then(pl.lit("missing_revenue_growth"))
            .when(pl.col("revenue_growth_3y") >= FAST_GROWER_MINIMUM_REVENUE_GROWTH)
            .then(pl.lit("fast_grower"))
            .otherwise(pl.lit("revenue_growth_below_fast_grower"))
        )
        .when(eps_growth >= STALWART_MINIMUM_EPS_GROWTH).then(
            pl.when(
                pl.col("positive_net_income_quarters_12q").is_null()
                | pl.col("roa_cv_12q").is_null()
            ).then(pl.lit("missing_inputs"))
            .when(pl.col("positive_net_income_quarters_12q") < PROFITABLE_WINDOW_QUARTERS)
            .then(pl.lit("not_profitable_12q"))
            .when(pl.col("roa_cv_12q") > STALWART_MAXIMUM_ROA_CV).then(pl.lit("unstable_roa"))
            .otherwise(pl.lit("stalwart_fundamentals"))
        )
        .otherwise(pl.lit("eps_growth_below_stalwart"))
    )
    return (
        enriched.with_columns(reason.alias("lynch_fundamental_reason"))
        .with_columns(
            pl.when(pl.col("lynch_fundamental_reason") == "fast_grower")
            .then(pl.lit("fast_grower"))
            .when(pl.col("lynch_fundamental_reason") == "stalwart_fundamentals")
            .then(pl.lit("stalwart"))
            .otherwise(pl.lit("unclassified"))
            .alias("lynch_fundamental_category")
        )
        .drop("_lynch_revenue_ttm", "_lynch_contiguous", "_lynch_eps_ttm_3y_ago")
    )


def add_rebalance_lynch_category(
    panel: pl.DataFrame,
    *,
    stalwart_minimum_market_cap: float = STALWART_MINIMUM_MARKET_CAP,
) -> pl.DataFrame:
    """Finalize `lynch_category`/`lynch_reason` with the rebalance-date market cap."""
    small_stalwart = (pl.col("lynch_fundamental_category") == "stalwart") & ~(
        pl.col("market_cap") >= stalwart_minimum_market_cap
    ).fill_null(False)
    return panel.with_columns(
        pl.when(small_stalwart).then(pl.lit("unclassified"))
        .otherwise(pl.col("lynch_fundamental_category"))
        .alias("lynch_category"),
        pl.when(small_stalwart).then(pl.lit("below_stalwart_market_cap"))
        .when(pl.col("lynch_fundamental_reason") == "stalwart_fundamentals")
        .then(pl.lit("stalwart"))
        .otherwise(pl.col("lynch_fundamental_reason"))
        .alias("lynch_reason"),
    )
