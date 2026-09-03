from __future__ import annotations

import polars as pl

from stock_analysis.features.add_trailing_twelve_months import avg4_expr, ttm_expr


def add_sloan_accruals(basics: pl.DataFrame) -> pl.DataFrame:
    """Add `sloan_accruals` and `sloan_accruals_flag`: the Sloan (1996) accruals anomaly.

    High accruals (earnings driven by non-cash accounting items rather than cash flow)
    predict lower future returns / weaker earnings quality:

        (TTM_net_income - TTM_operating_cash_flow) / avg4(total_assets)

    `sloan_accruals_flag` marks |sloan_accruals| > 0.10 (10% of average assets), the
    conventional flag threshold.

    Requires: `net_income`, `operating_cash_flow`, `total_assets`.
    """
    accruals_ttm = ttm_expr("net_income") - ttm_expr("operating_cash_flow")
    sloan_accruals = accruals_ttm / avg4_expr("total_assets")
    return basics.with_columns(
        sloan_accruals.alias("sloan_accruals"),
        (sloan_accruals.abs() > 0.10).fill_null(False).alias("sloan_accruals_flag"),
    )
