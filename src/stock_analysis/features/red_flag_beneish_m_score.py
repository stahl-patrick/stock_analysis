from __future__ import annotations

import polars as pl

from stock_analysis.features.add_trailing_twelve_months import ttm_expr
from stock_analysis.features.safe_ratio import safe_ratio


def add_beneish_m_score(basics: pl.DataFrame) -> pl.DataFrame:
    """Add `beneish_m_score` and `beneish_m_score_flag`.

    The 8-variable Beneish (1999) earnings-manipulation model, built from
    trailing-twelve-month (TTM) flow aggregates and point-in-time balance-sheet
    values compared year-over-year:

        M = -4.84 + 0.920*DSRI + 0.528*GMI + 0.404*AQI + 0.892*SGI
            + 0.115*DEPI - 0.172*SGAI + 4.679*TATA - 0.327*LVGI

    An M-Score above -1.78 flags elevated earnings-manipulation risk. Note that
    `sga_expense` is null for many filers (e.g. companies that don't tag combined
    SG&A separately), which will null the whole score for those company-periods —
    this is expected/documented, not a bug.

    Financial companies have a null score and flag.
    Requires: `revenue`, `cost_of_revenue`, `sga_expense`, `depreciation_and_amortization`,
    `operating_cash_flow`, `net_income`, `accounts_receivable`, `total_current_assets`,
    `property_plant_equipment`, `total_assets`, `total_current_liabilities`, `long_term_debt`,
    `is_financial`.
    """
    sales_ttm = ttm_expr("revenue")
    sales_ttm_prior = sales_ttm.shift(4).over("cik")
    cogs_ttm = ttm_expr("cost_of_revenue")
    cogs_ttm_prior = cogs_ttm.shift(4).over("cik")
    sga_ttm = ttm_expr("sga_expense")
    sga_ttm_prior = sga_ttm.shift(4).over("cik")
    dep_ttm = ttm_expr("depreciation_and_amortization")
    dep_ttm_prior = dep_ttm.shift(4).over("cik")
    cfo_ttm = ttm_expr("operating_cash_flow")
    ni_ttm = ttm_expr("net_income")

    receivables = pl.col("accounts_receivable")
    receivables_prior = receivables.shift(4).over("cik")
    current_assets = pl.col("total_current_assets")
    current_assets_prior = current_assets.shift(4).over("cik")
    ppe = pl.col("property_plant_equipment")
    ppe_prior = ppe.shift(4).over("cik")
    total_assets = pl.col("total_assets")
    total_assets_prior = total_assets.shift(4).over("cik")
    current_liabilities = pl.col("total_current_liabilities")
    current_liabilities_prior = current_liabilities.shift(4).over("cik")
    long_term_debt = pl.col("long_term_debt")
    long_term_debt_prior = long_term_debt.shift(4).over("cik")

    # DSRI: Days' Sales in Receivables Index
    dsri = safe_ratio(safe_ratio(receivables, sales_ttm), safe_ratio(receivables_prior, sales_ttm_prior))

    # GMI: Gross Margin Index (prior margin / current margin; >1 = margin deteriorated)
    gross_margin = safe_ratio(sales_ttm - cogs_ttm, sales_ttm)
    gross_margin_prior = safe_ratio(sales_ttm_prior - cogs_ttm_prior, sales_ttm_prior)
    gmi = safe_ratio(gross_margin_prior, gross_margin)

    # AQI: Asset Quality Index (approximated using current assets + PP&E only; no
    # short-term investments column is available in `basics`, a documented simplification)
    aqi_t = 1 - safe_ratio(current_assets + ppe, total_assets)
    aqi_prior = 1 - safe_ratio(current_assets_prior + ppe_prior, total_assets_prior)
    aqi = safe_ratio(aqi_t, aqi_prior)

    # SGI: Sales Growth Index
    sgi = safe_ratio(sales_ttm, sales_ttm_prior)

    # DEPI: Depreciation Index (prior depreciation rate / current depreciation rate)
    dep_rate_t = safe_ratio(dep_ttm, dep_ttm + ppe)
    dep_rate_prior = safe_ratio(dep_ttm_prior, dep_ttm_prior + ppe_prior)
    depi = safe_ratio(dep_rate_prior, dep_rate_t)

    # SGAI: SG&A Index
    sgai_t = safe_ratio(sga_ttm, sales_ttm)
    sgai_prior = safe_ratio(sga_ttm_prior, sales_ttm_prior)
    sgai = safe_ratio(sgai_t, sgai_prior)

    # LVGI: Leverage Index
    lvgi_t = safe_ratio(current_liabilities + long_term_debt, total_assets)
    lvgi_prior = safe_ratio(current_liabilities_prior + long_term_debt_prior, total_assets_prior)
    lvgi = safe_ratio(lvgi_t, lvgi_prior)

    # TATA: Total Accruals to Total Assets
    tata = safe_ratio(ni_ttm - cfo_ttm, total_assets)

    beneish_m_score = (
        -4.84 + 0.920 * dsri + 0.528 * gmi + 0.404 * aqi + 0.892 * sgi
        + 0.115 * depi - 0.172 * sgai + 4.679 * tata - 0.327 * lvgi
    )
    in_scope = ~pl.col("is_financial")
    return basics.with_columns(
        pl.when(in_scope).then(beneish_m_score).alias("beneish_m_score"),
        pl.when(in_scope)
        .then((beneish_m_score > -1.78).fill_null(False))
        .alias("beneish_m_score_flag"),
    )
