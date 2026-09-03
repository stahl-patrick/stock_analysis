from __future__ import annotations

import polars as pl


def ttm_expr(metric: str, group: str = "company_ticker") -> pl.Expr:
    """Rolling 4-quarter sum of a discrete flow metric, per company."""
    return pl.col(metric).rolling_sum(window_size=4).over(group)


def avg4_expr(metric: str, group: str = "company_ticker") -> pl.Expr:
    """Rolling 4-quarter average of a point-in-time (instant) metric, per company.

    Used as the denominator of TTM-based ratios (e.g. ROA, Gross Profitability)
    so a flow metric's trailing-year sum is compared to a matching trailing-year
    average balance rather than a single quarter-end snapshot.
    """
    return pl.col(metric).rolling_mean(window_size=4).over(group)


def add_trailing_twelve_months(basics: pl.DataFrame, metrics: list[str]) -> pl.DataFrame:
    """Add a `{metric}_ttm` column for each flow metric in `metrics`.

    `basics` must already have each metric normalized to a discrete quarterly value.
    The first three quarters of each company are `null` (insufficient history).
    """
    return basics.with_columns(
        [ttm_expr(metric).alias(f"{metric}_ttm") for metric in metrics]
    )
