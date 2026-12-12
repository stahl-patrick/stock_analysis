from __future__ import annotations

from typing import Literal

import polars as pl

DATA_SOURCE_BULK = "sec_form345_bulk"
DATA_SOURCE_HOT = "edgar_form4_hot"

# Canonical harmonized insider-transaction schema shared by the historical bulk SEC Form 3/4/5
# pipeline and the live watchlist Form 4 hot track (`extract_insider_transactions`).
HARMONIZED_INSIDER_SCHEMA: dict[str, pl.DataType] = {
    "issuer_cik": pl.String,
    "issuer_name": pl.String,
    "issuer_ticker": pl.String,
    "insider_cik": pl.String,
    "insider_name": pl.String,
    "insider_position": pl.String,
    "transaction_code": pl.String,
    "transaction_type": pl.String,
    "is_open_market_purchase": pl.Boolean,
    "is_10b5_1_plan": pl.Boolean,
    "is_derivative": pl.Boolean,
    "security_title": pl.String,
    "shares": pl.Float64,
    "price_per_share": pl.Float64,
    "value": pl.Float64,
    "transaction_date": pl.String,
    "filing_date": pl.String,
    "accession_number": pl.String,
    "form": pl.String,
    "data_source": pl.String,
}


def normalize_insider_frame(
    frame: pl.DataFrame | None,
    *,
    default_source: str,
) -> pl.DataFrame:
    """Project an insider-transaction frame onto `HARMONIZED_INSIDER_SCHEMA`."""
    if frame is None or frame.is_empty():
        return pl.DataFrame(schema=HARMONIZED_INSIDER_SCHEMA)

    expressions: list[pl.Expr] = []
    for column, dtype in HARMONIZED_INSIDER_SCHEMA.items():
        if column in frame.columns:
            expr = pl.col(column).cast(dtype, strict=False)
            if column == "data_source":
                expr = expr.fill_null(default_source)
            elif column == "issuer_cik":
                expr = (
                    pl.when(expr.is_not_null() & (expr.str.strip_chars() != ""))
                    .then(expr.str.strip_chars().str.zfill(10))
                    .otherwise(pl.lit(None, dtype=pl.String))
                )
            elif column == "is_open_market_purchase":
                expr = expr.fill_null(False)
            elif column == "is_derivative":
                expr = expr.fill_null(False)
            expressions.append(expr.alias(column))
        elif column == "data_source":
            expressions.append(pl.lit(default_source, dtype=pl.String).alias(column))
        elif column == "is_open_market_purchase" and "transaction_code" in frame.columns:
            expressions.append(
                (pl.col("transaction_code") == "P").fill_null(False).alias(column)
            )
        else:
            expressions.append(pl.lit(None, dtype=dtype).alias(column))

    return frame.select(expressions)


def harmonize_insider_transactions(
    *,
    bulk: pl.DataFrame | None = None,
    hot: pl.DataFrame | None = None,
    prefer: Literal["bulk", "hot"] = "bulk",
) -> pl.DataFrame:
    """Unify historical bulk Form 3/4/5 transactions and live hot-track Form 4 transactions.

    Reconciles overlapping filings at the `accession_number` grain so a filing present in both
    sources is never double-counted. By default (`prefer='bulk'`), bulk rows win on overlapping
    accessions because SEC bulk TSVs preserve per-line `transaction_date` and `insider_cik`,
    while hot-track rows supply recent filings not yet published in a quarterly bulk archive.
    """
    if prefer not in ("bulk", "hot"):
        raise ValueError(f"prefer must be 'bulk' or 'hot', got {prefer!r}")

    bulk_norm = normalize_insider_frame(bulk, default_source=DATA_SOURCE_BULK)
    hot_norm = normalize_insider_frame(hot, default_source=DATA_SOURCE_HOT)

    if bulk_norm.is_empty() and hot_norm.is_empty():
        return pl.DataFrame(schema=HARMONIZED_INSIDER_SCHEMA)
    if bulk_norm.is_empty():
        combined = hot_norm
    elif hot_norm.is_empty():
        combined = bulk_norm
    else:
        primary, secondary = (
            (bulk_norm, hot_norm) if prefer == "bulk" else (hot_norm, bulk_norm)
        )
        primary_accessions = primary.select("accession_number").drop_nulls().unique()
        secondary_only = secondary.join(
            primary_accessions,
            on="accession_number",
            how="anti",
        )
        combined = pl.concat([primary, secondary_only], how="vertical")

    return combined.sort(
        ["filing_date", "issuer_cik", "accession_number", "transaction_date", "transaction_code"],
        nulls_last=True,
    )
