from __future__ import annotations

import polars as pl

from stock_analysis.features.add_trailing_twelve_months import ttm_expr
from stock_analysis.features.safe_ratio import safe_ratio

KEYS = ["cik", "period_end"]

MARKET_COLUMNS = [
    "trade_date",
    "close",
    "market_cap",
    "fcf_yield",
    "median_dollar_volume_63d",
    "moving_average_200d",
    "above_moving_average_200d",
    "momentum_12_1_price_return",
    "source",
    "adjustment",
]

# TTM values whose year-over-year change is added as `{column}_yoy`.
YOY_COLUMNS = ["revenue_ttm", "net_income_ttm", "operating_cash_flow_ttm", "fcf_ttm"]

# A prior-year period must end within this many days of `period_end - 365 days`
# (52/53-week fiscal calendars move the period end by a few days).
PRIOR_YEAR_TOLERANCE_DAYS = 20


def _positive_ratio(numerator: str, denominator: str) -> pl.Expr:
    # Leverage against zero or negative equity is not a meaningful ratio.
    return safe_ratio(
        pl.col(numerator), pl.when(pl.col(denominator) > 0).then(pl.col(denominator))
    )


def build_company_timeseries(
    cik: str,
    basics: pl.DataFrame,
    quality: pl.DataFrame,
    red_flags: pl.DataFrame,
    market_quarterly: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """One row per `period_end` for one company: basics, features, market context, derived ratios.

    `basics` is the spine; quality, red-flag and market rows are left-joined on
    `(cik, period_end)` and must be unique on that key (the joins are validated 1:1), so a
    period is never duplicated. Quality/red-flag columns are null for the first quarters
    those tables drop. Market columns keep their names except `source`/`adjustment`, which
    become `market_source`/`market_adjustment`.

    Derived TTM columns (all divisions use `safe_ratio`: zero, null or nonfinite operands
    give null, never a fake value):

        cost_of_revenue_ttm   rolling 4-row sum of discrete cost_of_revenue
        gross_profit_ttm      revenue_ttm - cost_of_revenue_ttm
        gross_margin_ttm      gross_profit_ttm / revenue_ttm
        operating_margin_ttm  operating_income_ttm / revenue_ttm
        net_margin_ttm        net_income_ttm / revenue_ttm
        current_ratio         total_current_assets / total_current_liabilities
        liabilities_to_equity total_liabilities / stockholders_equity  (null if equity <= 0)
        debt_to_equity        long_term_debt / stockholders_equity     (null if equity <= 0)

    `period_end_prior_year` is the company's period ending nearest to `period_end - 365 days`
    (within PRIOR_YEAR_TOLERANCE_DAYS), matched by date so missing quarters cannot shift
    the comparison. `{column}_yoy` = (current - prior) / |prior| for YOY_COLUMNS; the
    absolute denominator keeps the sign meaningful when the prior value was negative.
    """
    company = basics.filter(pl.col("cik") == cik).sort("period_end")
    company = company.with_columns(ttm_expr("cost_of_revenue").alias("cost_of_revenue_ttm"))

    features = quality.filter(pl.col("cik") == cik).drop("filing_date", strict=False)
    flags = red_flags.filter(pl.col("cik") == cik)
    frame = company.join(features, on=KEYS, how="left", validate="1:1").join(
        flags, on=KEYS, how="left", validate="1:1"
    )
    if market_quarterly is not None:
        market = market_quarterly.filter(pl.col("cik") == cik).select(
            *KEYS,
            *[column for column in MARKET_COLUMNS if column in market_quarterly.columns],
        )
        frame = frame.join(
            market.rename(
                {"source": "market_source", "adjustment": "market_adjustment"}, strict=False
            ),
            on=KEYS,
            how="left",
            validate="1:1",
        )

    frame = frame.with_columns(
        (pl.col("revenue_ttm") - pl.col("cost_of_revenue_ttm")).alias("gross_profit_ttm"),
    ).with_columns(
        safe_ratio(pl.col("gross_profit_ttm"), pl.col("revenue_ttm")).alias("gross_margin_ttm"),
        safe_ratio(pl.col("operating_income_ttm"), pl.col("revenue_ttm")).alias(
            "operating_margin_ttm"
        ),
        safe_ratio(pl.col("net_income_ttm"), pl.col("revenue_ttm")).alias("net_margin_ttm"),
        safe_ratio(pl.col("total_current_assets"), pl.col("total_current_liabilities")).alias(
            "current_ratio"
        ),
        _positive_ratio("total_liabilities", "stockholders_equity").alias(
            "liabilities_to_equity"
        ),
        _positive_ratio("long_term_debt", "stockholders_equity").alias("debt_to_equity"),
    )

    prior = frame.select(
        pl.col("period_end").alias("period_end_prior_year"),
        *[pl.col(column).alias(f"{column}_prior") for column in YOY_COLUMNS],
    )
    frame = (
        frame.with_columns((pl.col("period_end") - pl.duration(days=365)).alias("_target"))
        .sort("_target")
        .join_asof(
            prior.sort("period_end_prior_year"),
            left_on="_target",
            right_on="period_end_prior_year",
            strategy="nearest",
            tolerance=f"{PRIOR_YEAR_TOLERANCE_DAYS}d",
            check_sortedness=False,
        )
        .with_columns(
            safe_ratio(
                pl.col(column) - pl.col(f"{column}_prior"), pl.col(f"{column}_prior").abs()
            ).alias(f"{column}_yoy")
            for column in YOY_COLUMNS
        )
        .drop("_target", *[f"{column}_prior" for column in YOY_COLUMNS])
    )
    return frame.sort("period_end")
