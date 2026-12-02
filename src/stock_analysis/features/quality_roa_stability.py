from __future__ import annotations

import polars as pl

from stock_analysis.features.add_trailing_twelve_months import avg4_expr, ttm_expr
from stock_analysis.features.safe_ratio import safe_ratio


def add_roa_stability(basics: pl.DataFrame) -> pl.DataFrame:
    """Add `roa_ttm` and `roa_volatility_12q`: profitability level and stability.

        roa_ttm = TTM_net_income / avg4(total_assets)
        quarterly_roa = net_income / total_assets                 (single-quarter ratio, not TTM)
        roa_volatility_12q = rolling_std(quarterly_roa, window_size=12)

    Lower `roa_volatility_12q` combined with higher `roa_ttm` is the desired
    quality signal: stable, high profitability.

    Requires `basics` to have `net_income` and `total_assets`.
    """
    roa_ttm = safe_ratio(ttm_expr("net_income"), avg4_expr("total_assets"))
    quarterly_roa = safe_ratio(pl.col("net_income"), pl.col("total_assets"))
    roa_volatility_12q = quarterly_roa.rolling_std(window_size=12).over("cik")
    return basics.with_columns(
        roa_ttm.alias("roa_ttm"),
        roa_volatility_12q.alias("roa_volatility_12q"),
    )
