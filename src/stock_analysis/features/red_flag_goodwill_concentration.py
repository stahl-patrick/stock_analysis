from __future__ import annotations

import polars as pl

from stock_analysis.features.safe_ratio import safe_ratio


def add_goodwill_concentration(basics: pl.DataFrame) -> pl.DataFrame:
    """Add `goodwill_concentration`, `goodwill_impairment_trailing_3y`, `goodwill_impairment_flag_3y`.

    `goodwill_concentration` is goodwill as a share of total assets (higher = more
    downside risk from a future impairment):

        goodwill / total_assets

    `goodwill_impairment_trailing_3y` sums any impairment charges over the trailing
    12 quarters (3 years):

        rolling_sum(goodwill_impairment, window=12)

    and the flag marks whether any impairment occurred in that window.

    Requires: `goodwill`, `total_assets`, `goodwill_impairment`.
    """
    goodwill_concentration = safe_ratio(pl.col("goodwill"), pl.col("total_assets"))
    goodwill_impairment_trailing_3y = pl.col("goodwill_impairment").rolling_sum(
        window_size=12
    ).over("cik")
    return basics.with_columns(
        goodwill_concentration.alias("goodwill_concentration"),
        goodwill_impairment_trailing_3y.alias("goodwill_impairment_trailing_3y"),
        (goodwill_impairment_trailing_3y.fill_null(0.0) > 0)
        .fill_null(False)
        .alias("goodwill_impairment_flag_3y"),
    )
