from __future__ import annotations

import polars as pl

from stock_analysis.features.add_trailing_twelve_months import avg4_expr, ttm_expr
from stock_analysis.features.safe_ratio import safe_ratio


def add_piotroski_f_score(basics: pl.DataFrame) -> pl.DataFrame:
    """Add `piotroski_f_score`: TTM-based, quarterly-updated adaptation of the Piotroski F-Score.

    Sum of 9 binary components (1 if met, 0 otherwise; missing data counts as
    "not met" so the score is always defined, 0-9):

    Profitability:
        1. `roa_ttm > 0`
        2. `ocf_ttm > 0`
        3. `roa_ttm` improving YoY

    Leverage, liquidity, funding:
        4. `ocf_ttm > net_income_ttm` (earnings quality: cash flow exceeds accounting income)
        5. leverage (`long_term_debt / total_assets`) not increasing YoY
        6. current ratio improving YoY
        7. no net new share issuance YoY (`common_shares_outstanding` not increasing)

    Operating efficiency:
        8. TTM gross margin improving YoY
        9. TTM asset turnover improving YoY

    The traditional Piotroski F-Score is computed annually; this version uses
    trailing-twelve-month figures so it can be recomputed every quarter.

    Requires `basics` to have `revenue`, `net_income`, `operating_cash_flow`,
    `cost_of_revenue`, `total_assets`, `long_term_debt`, `total_current_assets`,
    `total_current_liabilities`, `common_shares_outstanding`.
    """
    revenue_ttm = ttm_expr("revenue")
    net_income_ttm = ttm_expr("net_income")
    ocf_ttm = ttm_expr("operating_cash_flow")
    cost_of_revenue_ttm = ttm_expr("cost_of_revenue")
    avg_total_assets = avg4_expr("total_assets")

    roa_ttm = safe_ratio(net_income_ttm, avg_total_assets)
    leverage = safe_ratio(pl.col("long_term_debt"), pl.col("total_assets"))
    current_ratio = safe_ratio(pl.col("total_current_assets"), pl.col("total_current_liabilities"))
    gross_margin_ttm = safe_ratio(revenue_ttm - cost_of_revenue_ttm, revenue_ttm)
    asset_turnover_ttm = safe_ratio(revenue_ttm, avg_total_assets)
    shares = pl.col("common_shares_outstanding")

    profitability = (roa_ttm > 0).fill_null(False).cast(pl.Int8)
    positive_ocf = (ocf_ttm > 0).fill_null(False).cast(pl.Int8)
    roa_improving = (
        (roa_ttm > roa_ttm.shift(4).over("cik")).fill_null(False).cast(pl.Int8)
    )
    earnings_quality = (ocf_ttm > net_income_ttm).fill_null(False).cast(pl.Int8)
    leverage_not_increasing = (
        (leverage <= leverage.shift(4).over("cik")).fill_null(False).cast(pl.Int8)
    )
    liquidity_improving = (
        (current_ratio > current_ratio.shift(4).over("cik"))
        .fill_null(False)
        .cast(pl.Int8)
    )
    no_new_shares = (
        (shares <= shares.shift(4).over("cik")).fill_null(False).cast(pl.Int8)
    )
    gross_margin_improving = (
        (gross_margin_ttm > gross_margin_ttm.shift(4).over("cik"))
        .fill_null(False)
        .cast(pl.Int8)
    )
    asset_turnover_improving = (
        (asset_turnover_ttm > asset_turnover_ttm.shift(4).over("cik"))
        .fill_null(False)
        .cast(pl.Int8)
    )

    piotroski_f_score = (
        profitability
        + positive_ocf
        + roa_improving
        + earnings_quality
        + leverage_not_increasing
        + liquidity_improving
        + no_new_shares
        + gross_margin_improving
        + asset_turnover_improving
    )
    return basics.with_columns(piotroski_f_score.alias("piotroski_f_score"))
