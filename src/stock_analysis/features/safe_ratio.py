from __future__ import annotations

import polars as pl


def safe_ratio(numerator: pl.Expr, denominator: pl.Expr) -> pl.Expr:
    """Return null for undefined or nonfinite ratios, preserving finite signed values."""
    valid_denominator = pl.when(denominator.is_finite() & (denominator != 0)).then(denominator)
    ratio = numerator / valid_denominator
    return pl.when(numerator.is_finite() & ratio.is_finite()).then(ratio)