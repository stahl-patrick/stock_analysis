from __future__ import annotations

import polars as pl

from stock_analysis.features.add_trailing_twelve_months import avg4_expr, ttm_expr
from stock_analysis.features.safe_ratio import safe_ratio


def add_gross_profitability(basics: pl.DataFrame) -> pl.DataFrame:
    """Add `gross_profitability`: Novy-Marx (2013) gross profitability.

    Trailing-twelve-month gross profit divided by the trailing 4-quarter average
    of total assets:

        (TTM_revenue - TTM_cost_of_revenue) / avg4(total_assets)

    Requires `basics` to have `revenue`, `cost_of_revenue`, and `total_assets`.
    """
    gross_profit_ttm = ttm_expr("revenue") - ttm_expr("cost_of_revenue")
    avg_total_assets = avg4_expr("total_assets")
    return basics.with_columns(
        safe_ratio(gross_profit_ttm, avg_total_assets).alias("gross_profitability")
    )
