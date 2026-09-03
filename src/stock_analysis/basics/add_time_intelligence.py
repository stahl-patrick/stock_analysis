from __future__ import annotations

import polars as pl


def add_time_intelligence(df: pl.DataFrame) -> pl.DataFrame:
    """Add `calendar_quarter`, `fiscal_period`, and `calendar_period` columns.

    `calendar_quarter` anchors on `period_end` shifted back 15 days so a period
    ending a day or two into the next month (e.g. 2023-04-01) is credited to
    the quarter it actually covers, making quarters comparable across
    companies with different fiscal year ends.

    `fiscal_period`/`calendar_period` are `YYYYQQ` labels for chart axes, built
    from the fiscal and calendar-anchored year/quarter respectively.

    Requires `period_end`, `fiscal_year`, and `fiscal_quarter` columns.
    """
    calendar_anchor = pl.col("period_end").dt.offset_by("-15d")

    return df.with_columns(
        calendar_anchor.dt.quarter().cast(pl.Int8).alias("calendar_quarter")
    ).with_columns(
        (
            pl.col("fiscal_year") + pl.col("fiscal_quarter").cast(pl.Utf8).str.zfill(2)
        ).alias("fiscal_period"),
        (
            pl.col("period_end").dt.offset_by("-15d").dt.year().cast(pl.Utf8)
            + pl.col("calendar_quarter").cast(pl.Utf8).str.zfill(2)
        ).alias("calendar_period"),
    )
