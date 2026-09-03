from __future__ import annotations

import polars as pl

from stock_analysis.features.add_trailing_twelve_months import ttm_expr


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

    Requires: `revenue`, `cost_of_revenue`, `sga_expense`, `depreciation_and_amortization`,
    `operating_cash_flow`, `net_income`, `accounts_receivable`, `total_current_assets`,
    `property_plant_equipment`, `total_assets`, `total_current_liabilities`, `long_term_debt`.
    """
    sales_ttm = ttm_expr("revenue")
    sales_ttm_prior = sales_ttm.shift(4).over("company_ticker")
    cogs_ttm = ttm_expr("cost_of_revenue")
    cogs_ttm_prior = cogs_ttm.shift(4).over("company_ticker")
    sga_ttm = ttm_expr("sga_expense")
    sga_ttm_prior = sga_ttm.shift(4).over("company_ticker")
    dep_ttm = ttm_expr("depreciation_and_amortization")
    dep_ttm_prior = dep_ttm.shift(4).over("company_ticker")
    cfo_ttm = ttm_expr("operating_cash_flow")
    ni_ttm = ttm_expr("net_income")

    receivables = pl.col("accounts_receivable")
    receivables_prior = receivables.shift(4).over("company_ticker")
    current_assets = pl.col("total_current_assets")
    current_assets_prior = current_assets.shift(4).over("company_ticker")
    ppe = pl.col("property_plant_equipment")
    ppe_prior = ppe.shift(4).over("company_ticker")
    total_assets = pl.col("total_assets")
    total_assets_prior = total_assets.shift(4).over("company_ticker")
    current_liabilities = pl.col("total_current_liabilities")
    current_liabilities_prior = current_liabilities.shift(4).over("company_ticker")
    long_term_debt = pl.col("long_term_debt")
    long_term_debt_prior = long_term_debt.shift(4).over("company_ticker")

    # DSRI: Days' Sales in Receivables Index
    dsri = (receivables / sales_ttm) / (receivables_prior / sales_ttm_prior)

    # GMI: Gross Margin Index (prior margin / current margin; >1 = margin deteriorated)
    gross_margin = (sales_ttm - cogs_ttm) / sales_ttm
    gross_margin_prior = (sales_ttm_prior - cogs_ttm_prior) / sales_ttm_prior
    gmi = gross_margin_prior / gross_margin

    # AQI: Asset Quality Index (approximated using current assets + PP&E only; no
    # short-term investments column is available in `basics`, a documented simplification)
    aqi_t = 1 - (current_assets + ppe) / total_assets
    aqi_prior = 1 - (current_assets_prior + ppe_prior) / total_assets_prior
    aqi = aqi_t / aqi_prior

    # SGI: Sales Growth Index
    sgi = sales_ttm / sales_ttm_prior

    # DEPI: Depreciation Index (prior depreciation rate / current depreciation rate)
    dep_rate_t = dep_ttm / (dep_ttm + ppe)
    dep_rate_prior = dep_ttm_prior / (dep_ttm_prior + ppe_prior)
    depi = dep_rate_prior / dep_rate_t

    # SGAI: SG&A Index
    sgai_t = sga_ttm / sales_ttm
    sgai_prior = sga_ttm_prior / sales_ttm_prior
    sgai = sgai_t / sgai_prior

    # LVGI: Leverage Index
    lvgi_t = (current_liabilities + long_term_debt) / total_assets
    lvgi_prior = (current_liabilities_prior + long_term_debt_prior) / total_assets_prior
    lvgi = lvgi_t / lvgi_prior

    # TATA: Total Accruals to Total Assets
    tata = (ni_ttm - cfo_ttm) / total_assets

    beneish_m_score = (
        -4.84 + 0.920 * dsri + 0.528 * gmi + 0.404 * aqi + 0.892 * sgi
        + 0.115 * depi - 0.172 * sgai + 4.679 * tata - 0.327 * lvgi
    )
    return basics.with_columns(
        beneish_m_score.alias("beneish_m_score"),
        (beneish_m_score > -1.78).fill_null(False).alias("beneish_m_score_flag"),
    )
