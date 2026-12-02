from __future__ import annotations

import polars as pl

from stock_analysis.features.add_trailing_twelve_months import ttm_expr
from stock_analysis.features.safe_ratio import safe_ratio


def add_dso_trend(basics: pl.DataFrame) -> pl.DataFrame:
    """Add `dso`, `dso_trend`, `dso_trend_flag`.

    Days Sales Outstanding computed against trailing-twelve-month revenue (annualized):

        dso = accounts_receivable / TTM_revenue * 365
        dso_trend = dso[t] - dso[t-4]

    Rising DSO while revenue growth is flat or decelerating (<= 5% YoY, a tunable
    threshold) can indicate channel-stuffing or weakening collections rather than
    genuine demand growth.

    Financial companies have null metrics and flag.
    Requires: `accounts_receivable`, `revenue`, `is_financial`.
    """
    revenue_ttm = ttm_expr("revenue")
    dso = safe_ratio(pl.col("accounts_receivable"), revenue_ttm) * 365
    dso_trend = dso - dso.shift(4).over("cik")
    revenue_growth_ttm = safe_ratio(revenue_ttm, revenue_ttm.shift(4).over("cik")) - 1
    dso_trend_flag = ((dso_trend > 0) & (revenue_growth_ttm <= 0.05)).fill_null(False)
    in_scope = ~pl.col("is_financial")
    return basics.with_columns(
        pl.when(in_scope).then(dso).alias("dso"),
        pl.when(in_scope).then(dso_trend).alias("dso_trend"),
        pl.when(in_scope).then(dso_trend_flag).alias("dso_trend_flag"),
    )
