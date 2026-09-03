from __future__ import annotations

import polars as pl

from stock_analysis.features.add_trailing_twelve_months import ttm_expr


def add_revenue_trend_rolling_12_months(basics: pl.DataFrame) -> pl.DataFrame:
    """Add `revenue_trend_rolling_12_months`: YoY growth of trailing-twelve-month revenue.

    Compares TTM revenue to its value four quarters ago (same fiscal quarter, prior year):

        TTM_rev[t] / TTM_rev[t-4] - 1

    `basics` must already have `revenue` normalized to a discrete quarterly value.
    """
    revenue_ttm = ttm_expr("revenue")
    return basics.with_columns(
        (revenue_ttm / revenue_ttm.shift(4).over("company_ticker") - 1).alias(
            "revenue_trend_rolling_12_months"
        )
    )
