from __future__ import annotations

import polars as pl

from stock_analysis.features.add_trailing_twelve_months import ttm_expr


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
    (score < 1.1). Note this project does not yet exclude financial-sector
    companies or distinguish manufacturers (which would use the classic
    market-cap-based Z) — both require an industry/SIC classification join this
    project doesn't have wired into `basics` yet; documented as a TODO, not
    handled here.

    Requires: `total_current_assets`, `total_current_liabilities`, `total_assets`,
    `retained_earnings`, `operating_income`, `stockholders_equity`, `total_liabilities`.
    """
    working_capital = pl.col("total_current_assets") - pl.col("total_current_liabilities")
    total_assets = pl.col("total_assets")
    ebit_ttm = ttm_expr("operating_income")
    altman_z_double_prime_score = (
        6.56 * (working_capital / total_assets)
        + 3.26 * (pl.col("retained_earnings") / total_assets)
        + 6.72 * (ebit_ttm / total_assets)
        + 1.05 * (pl.col("stockholders_equity") / pl.col("total_liabilities"))
    )
    return basics.with_columns(
        altman_z_double_prime_score.alias("altman_z_double_prime_score"),
        (altman_z_double_prime_score < 1.1).fill_null(False).alias("altman_z_score_flag"),
    )
