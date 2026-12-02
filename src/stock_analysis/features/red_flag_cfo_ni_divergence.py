from __future__ import annotations

import polars as pl


def add_cfo_ni_divergence_trend(basics: pl.DataFrame) -> pl.DataFrame:
    """Add `cfo_ni_divergence_count_8q` and `cfo_ni_divergence_flag`.

    Counts how many of the trailing 8 quarters reported net income greater than
    operating cash flow:

        rolling_sum(net_income > operating_cash_flow, window=8)

    A persistent pattern (>= 6 of 8 quarters) is a red flag for earnings quality
    (accounting income not backed by cash).

    Financial companies have a null count and flag.
    Requires: `net_income`, `operating_cash_flow`, `is_financial`.
    """
    quarterly_divergence = (pl.col("net_income") > pl.col("operating_cash_flow")).cast(pl.Int8)
    cfo_ni_divergence_count_8q = quarterly_divergence.rolling_sum(window_size=8).over(
        "cik"
    )
    in_scope = ~pl.col("is_financial")
    return basics.with_columns(
        pl.when(in_scope).then(cfo_ni_divergence_count_8q).alias("cfo_ni_divergence_count_8q"),
        pl.when(in_scope)
        .then((cfo_ni_divergence_count_8q >= 6).fill_null(False))
        .alias("cfo_ni_divergence_flag"),
    )
