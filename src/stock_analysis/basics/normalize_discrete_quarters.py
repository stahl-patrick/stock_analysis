from __future__ import annotations

import polars as pl


def normalize_discrete_quarters(
    df: pl.DataFrame,
    discrete_10q_metrics: list[str],
    cumulative_10q_metrics: list[str],
) -> pl.DataFrame:
    """Normalize flow (period-sum) metrics to a single discrete quarter.

    Both rules exist because a 10-K only reports the full fiscal year total
    (there is no discrete Q4 tag to read):

    - `discrete_10q_metrics`: assumed already discrete in every 10-Q. The 10-K
      row is corrected to a discrete Q4 by subtracting the fiscal year's
      Q1-Q3: `Q4 = FY - (Q1 + Q2 + Q3)`.
    - `cumulative_10q_metrics`: 10-Q values may be cumulative year-to-date for
      some filers. Each fiscal year is classified as YTD (non-decreasing 10-Q
      sequence) or discrete; YTD years derive Q4 as `FY - 9mo YTD`, discrete
      years use the same `FY - (Q1+Q2+Q3)` rule as `discrete_10q_metrics`.

    Requires `company_ticker`, `fiscal_year`, `fiscal_quarter`, `form`, and
    `period_end` columns. Balance-sheet (point-in-time) metrics need no
    normalization and should not be passed here.
    """
    q_form = pl.col("form").str.starts_with("10-Q")
    k_form = pl.col("form").str.starts_with("10-K")

    q1_q3 = (
        df.filter(q_form)
        .group_by("company_ticker", "fiscal_year")
        .agg([pl.col(m).sum().alias(f"{m}_q13") for m in discrete_10q_metrics])
    )

    normalized = (
        df.join(q1_q3, on=["company_ticker", "fiscal_year"], how="left")
        .with_columns(
            [
                pl.when(k_form)
                .then(pl.col(m) - pl.col(f"{m}_q13").fill_null(0))
                .otherwise(pl.col(m))
                .alias(m)
                for m in discrete_10q_metrics
            ]
        )
        .drop([f"{m}_q13" for m in discrete_10q_metrics])
    )

    ytd_flags = (
        df.filter(q_form)
        .sort("company_ticker", "fiscal_year", "fiscal_quarter")
        .group_by("company_ticker", "fiscal_year", maintain_order=True)
        .agg(
            [
                (pl.col(m).diff().drop_nulls() >= 0).all().alias(f"{m}_is_ytd")
                for m in cumulative_10q_metrics
            ]
        )
    )

    normalized = normalized.join(
        ytd_flags, on=["company_ticker", "fiscal_year"], how="left"
    ).sort("company_ticker", "fiscal_year", "fiscal_quarter")

    for m in cumulative_10q_metrics:
        prev_in_year = pl.col(m).shift(1).over(["company_ticker", "fiscal_year"])
        sum_q13 = (
            pl.when(q_form)
            .then(pl.col(m))
            .otherwise(0.0)
            .sum()
            .over(["company_ticker", "fiscal_year"])
        )
        is_ytd = pl.col(f"{m}_is_ytd").fill_null(True)
        normalized = normalized.with_columns(
            pl.when(is_ytd)
            .then(pl.col(m) - prev_in_year.fill_null(0.0))  # YTD -> discrete
            .otherwise(pl.when(k_form).then(pl.col(m) - sum_q13).otherwise(pl.col(m)))
            .alias(m)
        )

    return normalized.drop([f"{m}_is_ytd" for m in cumulative_10q_metrics]).sort(
        "company_ticker", "period_end"
    )
