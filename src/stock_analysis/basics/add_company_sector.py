from __future__ import annotations

import polars as pl

# SIC division ranges (inclusive), collapsed to coarse sector buckets. A company's
# SIC code is assigned by the SEC; the ranges are the standard SIC divisions. Codes
# outside these ranges (including the invalid 0) and missing/unmatched CIKs fall
# through to "unknown".
_SECTOR_BUCKETS: list[tuple[int, int, str]] = [
    (100, 999, "agriculture"),
    (1000, 1499, "mining"),
    (1500, 1799, "construction"),
    (2000, 3999, "manufacturing"),
    (4000, 4999, "transportation_utilities"),
    (5000, 5199, "wholesale"),
    (5200, 5999, "retail"),
    (6000, 6799, "finance"),
    (7000, 8999, "services"),
    (9100, 9999, "public_admin"),
]


def sic_to_sector(sic: int | None) -> str:
    """Map a single SIC code to its coarse sector bucket (plain-Python reference).

    Used by the tests as the independent oracle; the Polars expression in
    `add_company_sector` must agree with it.
    """
    if sic is None:
        return "unknown"
    for low, high, name in _SECTOR_BUCKETS:
        if low <= sic <= high:
            return name
    return "unknown"


def add_company_sector(basics: pl.DataFrame, companies: pl.DataFrame) -> pl.DataFrame:
    """Left-join the company dimension on `cik` and add sector classification.

    Attaches the company's `sic`/`sic_description` and derives a coarse `sector`
    label plus three gate flags used by the sector-sensitive red-flag features:

    - `is_financial`  (SIC 6000-6999): financials' balance-sheet structure breaks
      the accrual/distress models (e.g. Altman Z), so they are excluded there.
    - `is_utility`    (SIC 4900-4999): regulated capital structure; marked so
      leverage/capex ratios can be treated separately.
    - `is_physical_goods` (SIC 2000-3999 or 5000-5999): manufacturing/wholesale/
      retail, i.e. companies for which inventory-vs-revenue divergence is meaningful.

    Purely additive and never drops rows: a `cik` with no company-dimension match
    (or a null/invalid SIC) gets `sector = "unknown"` and all flags `False`. Takes
    the `companies` frame as an argument (the caller loads
    `data/modelled/companies/companies.parquet`) so this function does no IO and stays
    trivially testable.

    Requires: `cik` on `basics`; `cik`, `sic`, `sic_description` on `companies`.
    """
    dimension = (
        companies.select(
            pl.col("cik"),
            pl.col("sic").cast(pl.Int64),
            pl.col("sic_description"),
        )
        .unique(subset=["cik"], keep="first")
    )

    enriched = basics.join(dimension, on="cik", how="left")

    sic = pl.col("sic")
    sector = pl.when(sic.is_null()).then(pl.lit("unknown"))
    for low, high, name in _SECTOR_BUCKETS:
        sector = sector.when((sic >= low) & (sic <= high)).then(pl.lit(name))
    sector = sector.otherwise(pl.lit("unknown"))

    return enriched.with_columns(
        sector.alias("sector"),
        ((sic >= 6000) & (sic <= 6999)).fill_null(False).alias("is_financial"),
        ((sic >= 4900) & (sic <= 4999)).fill_null(False).alias("is_utility"),
        (((sic >= 2000) & (sic <= 3999)) | ((sic >= 5000) & (sic <= 5999)))
        .fill_null(False)
        .alias("is_physical_goods"),
    )
