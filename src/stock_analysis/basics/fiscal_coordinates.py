from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from datetime import date, timedelta

import polars as pl

# 52/53-week filers close a period a few days either side of a month boundary. Shifting
# the period end back 15 days anchors it in the month the period substantively covers,
# so those filers line up with calendar-month filers.
ANCHOR_DAYS = 15


def anchor_period_end(period_end: date) -> date:
    return period_end - timedelta(days=ANCHOR_DAYS)


def anchor_expr(column: str = "period_end") -> pl.Expr:
    return pl.col(column).dt.offset_by(f"-{ANCHOR_DAYS}d")


def derive_fiscal_year_end_month(period_ends: Iterable[date | None]) -> int:
    """Most common anchored month among a company's fiscal-year-end period ends.

    Falls back to December when a company has no fiscal-year period to learn from.
    """
    months = Counter(anchor_period_end(p).month for p in period_ends if p is not None)
    return months.most_common(1)[0][0] if months else 12


def derive_fiscal_coordinates(period_end: date, fiscal_year_end_month: int) -> tuple[int, int]:
    """Fiscal `(year, quarter)` for a period end, given the fiscal year-end month.

    The single definition of fiscal coordinates for both pipelines: the bulk extractor
    calls it per row, and `add_fiscal_coordinates` reproduces it as Polars expressions
    (the tests assert the two agree). Coordinates are always derived from `period_end`
    because filer-supplied fiscal tags are missing or wrong on many older filings, which
    silently corrupts the per-fiscal-year quarter normalization downstream.
    """
    anchor = anchor_period_end(period_end)
    months_after_year_end = (anchor.month - fiscal_year_end_month) % 12 or 12
    fiscal_quarter = (months_after_year_end - 1) // 3 + 1
    fiscal_year = anchor.year + int(
        fiscal_year_end_month != 12 and anchor.month > fiscal_year_end_month
    )
    return fiscal_year, fiscal_quarter


def add_fiscal_coordinates(basics: pl.DataFrame) -> pl.DataFrame:
    """Add/replace `fiscal_year` and `fiscal_quarter`, derived from `period_end`.

    Each company's fiscal year-end month is the most common anchored month of its 10-K
    period ends; companies with no 10-K fall back to December.

    Requires `cik`, `period_end` (a Date), and `form`.
    """
    anchor_month = anchor_expr().dt.month()
    fiscal_year_end_months = (
        basics.filter(pl.col("form").str.starts_with("10-K"))
        .select("cik", anchor_month.alias("fiscal_year_end_month"))
        .group_by("cik", "fiscal_year_end_month")
        .len()
        .sort(["cik", "len", "fiscal_year_end_month"], descending=[False, True, False])
        .unique(subset=["cik"], keep="first", maintain_order=True)
        .select("cik", "fiscal_year_end_month")
    )

    fye_month = pl.col("fiscal_year_end_month")
    # Polars `%` keeps the sign of the dividend, so shift negatives (and the exact
    # year end, 0) into the 1-12 range that `derive_fiscal_coordinates` works with.
    raw_months_after = (anchor_month - fye_month) % 12
    months_after_year_end = (
        pl.when(raw_months_after <= 0).then(raw_months_after + 12).otherwise(raw_months_after)
    )

    return (
        basics.join(fiscal_year_end_months, on="cik", how="left")
        .with_columns(fye_month.fill_null(12))
        .with_columns(
            (
                anchor_expr().dt.year()
                + ((fye_month != 12) & (anchor_month > fye_month)).cast(pl.Int32)
            )
            .cast(pl.Int32)
            .alias("fiscal_year"),
            (((months_after_year_end - 1) // 3) + 1).cast(pl.Int8).alias("fiscal_quarter"),
        )
        .drop("fiscal_year_end_month")
    )
