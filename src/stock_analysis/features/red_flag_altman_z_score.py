from __future__ import annotations

import polars as pl

from stock_analysis.features.add_trailing_twelve_months import ttm_expr
from stock_analysis.features.safe_ratio import safe_ratio


def add_altman_z_score(basics: pl.DataFrame) -> pl.DataFrame:
    """Add `altman_z_double_prime_score` and `altman_z_score_flag`.

    Computes Z'' (Altman Z-double-prime), the book-value variant that does not
    require market capitalization (this project has no stock-price data source
    yet — see PROJECT_INFO.md TODO):

        6.56 * (working_capital / total_assets)
        + 3.26 * (retained_earnings / total_assets)
        + 6.72 * (TTM_operating_income / total_assets)
        + 1.05 * (stockholders_equity / total_liabilities)

    Standard Z'' interpretation zones: below 1.1 = distress zone, 1.1-2.6 = grey
    zone, above 2.6 = safe zone. `altman_z_score_flag` marks the distress zone
    (score < 1.1). Financial-sector companies (`is_financial`, SIC 6000-6999) are
    excluded — their balance-sheet structure breaks the working-capital and
    leverage assumptions the model is built on — so both the score and the flag
    are null for them. Manufacturers still use this Z'' book-value variant rather
    than the classic market-cap-based Z (this project has no stock-price source
    yet), which remains a documented TODO.

    Requires: `total_current_assets`, `total_current_liabilities`, `total_assets`,
    `retained_earnings`, `operating_income`, `stockholders_equity`,
    `total_liabilities`, `is_financial` (from `add_company_sector`).
    """
    working_capital = pl.col("total_current_assets") - pl.col("total_current_liabilities")
    total_assets = pl.col("total_assets")
    ebit_ttm = ttm_expr("operating_income")
    altman_z_double_prime_score = (
        6.56 * safe_ratio(working_capital, total_assets)
        + 3.26 * safe_ratio(pl.col("retained_earnings"), total_assets)
        + 6.72 * safe_ratio(ebit_ttm, total_assets)
        + 1.05 * safe_ratio(pl.col("stockholders_equity"), pl.col("total_liabilities"))
    )
    # Exclude financials: their score is not comparable, so leave it undefined.
    in_scope = ~pl.col("is_financial")
    score = pl.when(in_scope).then(altman_z_double_prime_score).otherwise(None)
    return basics.with_columns(
        score.alias("altman_z_double_prime_score"),
        pl.when(in_scope)
        .then((altman_z_double_prime_score < 1.1).fill_null(False))
        .otherwise(None)
        .alias("altman_z_score_flag"),
    )
