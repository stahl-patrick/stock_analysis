from __future__ import annotations

import polars as pl

from stock_analysis.features.add_trailing_twelve_months import ttm_expr
from stock_analysis.features.safe_ratio import safe_ratio


def add_rule_of_40(basics: pl.DataFrame) -> pl.DataFrame:
    """Add `rule_of_40`: TTM revenue growth (%) plus TTM operating margin (%).

    A company is considered healthy when this score is at least 40:

        (TTM_rev[t] / TTM_rev[t-4] - 1) * 100 + (TTM_operating_income[t] / TTM_rev[t]) * 100

    `basics` must already have `revenue` and `operating_income` normalized to discrete
    quarterly values.
    """
    revenue_ttm = ttm_expr("revenue")
    operating_income_ttm = ttm_expr("operating_income")
    revenue_growth = (safe_ratio(revenue_ttm, revenue_ttm.shift(4).over("cik")) - 1) * 100
    operating_margin = safe_ratio(operating_income_ttm, revenue_ttm) * 100
    return basics.with_columns((revenue_growth + operating_margin).alias("rule_of_40"))
