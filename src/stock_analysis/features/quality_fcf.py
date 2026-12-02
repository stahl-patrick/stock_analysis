from __future__ import annotations

import polars as pl

from stock_analysis.features.add_trailing_twelve_months import ttm_expr
from stock_analysis.features.safe_ratio import safe_ratio


def add_fcf(basics: pl.DataFrame) -> pl.DataFrame:
    """Add `fcf`, `fcf_ttm`, `fcf_margin`, `fcf_margin_trend`: free cash flow quality signals.

    Free cash flow is operating cash flow less capital expenditure:

        fcf = operating_cash_flow - capex                       (discrete quarter)
        fcf_ttm = TTM_operating_cash_flow - TTM_capex
        fcf_margin = fcf_ttm / TTM_revenue
        fcf_margin_trend = fcf_margin[t] - fcf_margin[t-4]       (YoY change, percentage points as a ratio)

    FCF Yield (FCF / market cap) is intentionally NOT computed here — this project
    has no stock-price/market-cap data source yet. `fcf_margin` and
    `fcf_margin_trend` are used instead. See PROJECT_INFO.md for the TODO once a
    price data source is added.

    Requires `basics` to have `operating_cash_flow`, `capex`, and `revenue`.
    """
    fcf = pl.col("operating_cash_flow") - pl.col("capex")
    fcf_ttm = ttm_expr("operating_cash_flow") - ttm_expr("capex")
    revenue_ttm = ttm_expr("revenue")
    fcf_margin = safe_ratio(fcf_ttm, revenue_ttm)
    fcf_margin_trend = fcf_margin - fcf_margin.shift(4).over("cik")
    return basics.with_columns(
        fcf.alias("fcf"),
        fcf_ttm.alias("fcf_ttm"),
        fcf_margin.alias("fcf_margin"),
        fcf_margin_trend.alias("fcf_margin_trend"),
    )
