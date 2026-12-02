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

# The gate flags the sector-sensitive feature functions need on the compute frame.
GATE_FLAG_COLUMNS = ["is_financial", "is_utility", "is_physical_goods"]


def sic_to_sector(sic: int | None) -> str:
    """Map a single SIC code to its coarse sector bucket (plain-Python reference).

    Used by the tests as the independent oracle; the Polars expressions below must agree.
    """
    if sic is None:
        return "unknown"
    for low, high, name in _SECTOR_BUCKETS:
        if low <= sic <= high:
            return name
    return "unknown"


def _sector_expr(sic: pl.Expr) -> pl.Expr:
    sector = pl.when(sic.is_null()).then(pl.lit("unknown"))
    for low, high, name in _SECTOR_BUCKETS:
        sector = sector.when((sic >= low) & (sic <= high)).then(pl.lit(name))
    return sector.otherwise(pl.lit("unknown"))


def _flag_exprs(sic: pl.Expr) -> list[pl.Expr]:
    return [
        ((sic >= 6000) & (sic <= 6999)).fill_null(False).alias("is_financial"),
        ((sic >= 4900) & (sic <= 4999)).fill_null(False).alias("is_utility"),
        (((sic >= 2000) & (sic <= 3999)) | ((sic >= 5000) & (sic <= 5999)))
        .fill_null(False)
        .alias("is_physical_goods"),
    ]


def add_sector_classification(companies: pl.DataFrame) -> pl.DataFrame:
    """Add `sector` + the gate flags to the company dimension (a frame with `sic`).

    This is where sector classification lives — the `companies` dimension is the single
    source of truth. `sector` is a coarse SIC-division bucket; the flags drive the
    sector-sensitive red-flag features:

    - `is_financial`  (SIC 6000-6999): excluded from Altman Z, Sloan, CFO/NI, DSO, and Beneish.
    - `is_utility`    (SIC 4900-4999): regulated leverage/capex marker.
    - `is_physical_goods` (SIC 2000-3999 or 5000-5999): gates inventory-vs-revenue divergence.
    """
    sic = pl.col("sic").cast(pl.Int64)
    return companies.with_columns(_sector_expr(sic).alias("sector"), *_flag_exprs(sic))


def add_company_sector(basics: pl.DataFrame, companies: pl.DataFrame) -> pl.DataFrame:
    """Attach the sector gate flags to `basics` (left-join on `cik`) for feature gating.

    Only the flags (`GATE_FLAG_COLUMNS`) are attached — the descriptive `sector`/`sic`
    live on the `companies` dimension, not duplicated onto every fact row. Additive and
    never drops rows: a `cik` with no dimension match (or a null/invalid SIC) gets all
    flags `False`.

    Requires: `cik` on `basics`; `cik`, `sic` on `companies`.
    """
    flags = (
        add_sector_classification(companies.select("cik", pl.col("sic")))
        .select("cik", *GATE_FLAG_COLUMNS)
        .unique(subset=["cik"], keep="first")
    )
    return basics.join(flags, on="cik", how="left").with_columns(
        pl.col(flag).fill_null(False) for flag in GATE_FLAG_COLUMNS
    )
