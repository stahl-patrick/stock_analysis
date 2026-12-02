from __future__ import annotations

import polars as pl

from stock_analysis.features.add_trailing_twelve_months import ttm_expr
from stock_analysis.features.safe_ratio import safe_ratio


def add_revenue_acceleration(basics: pl.DataFrame) -> pl.DataFrame:
    """Add `revenue_acceleration` and `revenue_acceleration_gated`.

        revenue_growth_ttm = TTM_revenue[t] / TTM_revenue[t-4] - 1
        revenue_acceleration = revenue_growth_ttm[t] - revenue_growth_ttm[t-1]   (change in YoY growth vs prior quarter)

    `revenue_acceleration_gated` is only non-null when TTM gross margin is stable
    or rising YoY (`gross_margin_ttm[t] >= gross_margin_ttm[t-4]`), otherwise it is
    null. The idea is that revenue acceleration driven by margin-destructive
    discounting is a weaker quality signal.

    Requires `basics` to have `revenue` and `cost_of_revenue`.
    """
    revenue_ttm = ttm_expr("revenue")
    revenue_growth_ttm = safe_ratio(revenue_ttm, revenue_ttm.shift(4).over("cik")) - 1
    revenue_acceleration = revenue_growth_ttm - revenue_growth_ttm.shift(1).over(
        "cik"
    )
    cost_of_revenue_ttm = ttm_expr("cost_of_revenue")
    gross_margin_ttm = safe_ratio(revenue_ttm - cost_of_revenue_ttm, revenue_ttm)
    gross_margin_stable_or_rising = gross_margin_ttm >= gross_margin_ttm.shift(4).over(
        "cik"
    )
    revenue_acceleration_gated = pl.when(gross_margin_stable_or_rising).then(
        revenue_acceleration
    ).otherwise(None)
    return basics.with_columns(
        revenue_acceleration.alias("revenue_acceleration"),
        revenue_acceleration_gated.alias("revenue_acceleration_gated"),
    )
