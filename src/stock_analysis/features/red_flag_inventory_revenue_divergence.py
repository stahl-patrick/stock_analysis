from __future__ import annotations

import polars as pl

from stock_analysis.features.add_trailing_twelve_months import ttm_expr
from stock_analysis.features.safe_ratio import safe_ratio


def add_inventory_revenue_divergence(basics: pl.DataFrame) -> pl.DataFrame:
    """Add `inventory_revenue_divergence` and `inventory_revenue_divergence_flag`.

    Inventory growing meaningfully faster than revenue can signal demand weakness
    or channel problems:

        inventory_growth = inventory[t] / inventory[t-4] - 1
        revenue_growth_ttm = TTM_revenue[t] / TTM_revenue[t-4] - 1
        inventory_revenue_divergence = inventory_growth - revenue_growth_ttm

    The flag marks divergence > 0.10 (10 percentage points YoY, tunable). The metric
    is gated to physical-goods companies (`is_physical_goods`, SIC 2000-3999 or
    5000-5999 — manufacturing/wholesale/retail), where inventory carries real demand
    signal; for everyone else both columns are null. This replaces the previous
    proxy of relying on a null `inventory` balance to self-exclude service companies.

    Requires: `inventory`, `revenue`, `is_physical_goods` (from `add_company_sector`).
    """
    inventory_growth = safe_ratio(pl.col("inventory"), pl.col("inventory").shift(4).over("cik")) - 1
    revenue_ttm = ttm_expr("revenue")
    revenue_growth_ttm = safe_ratio(revenue_ttm, revenue_ttm.shift(4).over("cik")) - 1
    inventory_revenue_divergence = inventory_growth - revenue_growth_ttm
    in_scope = pl.col("is_physical_goods")
    return basics.with_columns(
        pl.when(in_scope)
        .then(inventory_revenue_divergence)
        .otherwise(None)
        .alias("inventory_revenue_divergence"),
        pl.when(in_scope)
        .then((inventory_revenue_divergence > 0.10).fill_null(False))
        .otherwise(None)
        .alias("inventory_revenue_divergence_flag"),
    )
