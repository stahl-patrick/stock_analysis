from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Sequence

import polars as pl

from stock_analysis.sec_filings.harmonize_insider_transactions import (
    HARMONIZED_INSIDER_SCHEMA,
    normalize_insider_frame,
)

_TRANSACTION_TYPE_BY_CODE: dict[str, str] = {
    "P": "Purchase",
    "S": "Sale",
    "A": "Award",
    "M": "Exercise",
    "F": "Tax Withholding",
    "G": "Gift",
    "C": "Conversion",
    "D": "Disposition to Issuer",
    "J": "Other",
    "I": "Discretionary",
    "K": "Equity Swap",
    "L": "Small Acquisition",
    "W": "Will or Laws of Descent",
    "Z": "Voting Trust",
    "U": "Tender of Shares",
    "X": "Exercise (In-the-Money)",
    "E": "Expiration",
    "H": "Expiration/Cancellation",
    "O": "Exercise (Out-of-the-Money)",
}


def _read_tsv_from_zip(zf: zipfile.ZipFile, member_name: str) -> pl.DataFrame | None:
    if member_name not in zf.namelist():
        return None
    raw = zf.read(member_name)
    if not raw.strip():
        return None
    return pl.read_csv(
        io.BytesIO(raw),
        separator="\t",
        quote_char=None,
        infer_schema=False,
        truncate_ragged_lines=True,
        null_values=[""],
    )


def _parse_sec_date(column: str) -> pl.Expr:
    cleaned = pl.col(column).str.strip_chars()
    return (
        pl.coalesce(
            [
                cleaned.str.to_date("%d-%b-%Y", strict=False),
                cleaned.str.to_date("%Y-%m-%d", strict=False),
            ]
        )
        .dt.to_string("%Y-%m-%d")
    )


def _pad_cik(column: str) -> pl.Expr:
    cleaned = pl.col(column).str.strip_chars().str.replace(r"\.0$", "")
    return (
        pl.when(cleaned.is_not_null() & (cleaned != ""))
        .then(cleaned.str.zfill(10))
        .otherwise(pl.lit(None, dtype=pl.String))
    )


def _prepare_submissions(submissions: pl.DataFrame, forms: Sequence[str], issuer_ciks: set[str] | None) -> pl.DataFrame:
    has_10b5_1 = "AFF10B5ONE" in submissions.columns
    is_10b5_1_expr = (
        pl.when(pl.col("AFF10B5ONE").str.strip_chars() == "1")
        .then(pl.lit(True))
        .when(pl.col("AFF10B5ONE").str.strip_chars() == "0")
        .then(pl.lit(False))
        .otherwise(pl.lit(None, dtype=pl.Boolean))
        if has_10b5_1
        else pl.lit(None, dtype=pl.Boolean)
    )
    prepared = submissions.select(
        pl.col("ACCESSION_NUMBER").str.strip_chars().alias("accession_number"),
        _pad_cik("ISSUERCIK").alias("issuer_cik"),
        pl.col("ISSUERNAME").str.strip_chars().alias("issuer_name"),
        pl.col("ISSUERTRADINGSYMBOL").str.strip_chars().alias("issuer_ticker"),
        pl.col("DOCUMENT_TYPE").str.strip_chars().alias("form"),
        _parse_sec_date("FILING_DATE").alias("filing_date"),
        _parse_sec_date("PERIOD_OF_REPORT").alias("reporting_date"),
        is_10b5_1_expr.alias("is_10b5_1_plan"),
    )
    if forms:
        prepared = prepared.filter(pl.col("form").is_in(list(forms)))
    if issuer_ciks is not None:
        normalized_ciks = {str(cik).strip().zfill(10) for cik in issuer_ciks}
        prepared = prepared.filter(pl.col("issuer_cik").is_in(list(normalized_ciks)))
    return prepared.unique(subset=["accession_number"], keep="first")


def _prepare_reporting_owners(owners: pl.DataFrame | None) -> pl.DataFrame:
    if owners is None or owners.is_empty():
        return pl.DataFrame(
            schema={
                "accession_number": pl.String,
                "insider_cik": pl.String,
                "insider_name": pl.String,
                "insider_position": pl.String,
            }
        )
    # Deterministic single primary owner per filing so joint filers do not multiply rows.
    title = pl.col("RPTOWNER_TITLE").str.strip_chars()
    relationship = pl.col("RPTOWNER_RELATIONSHIP").str.strip_chars()
    return (
        owners.select(
            pl.col("ACCESSION_NUMBER").str.strip_chars().alias("accession_number"),
            _pad_cik("RPTOWNERCIK").alias("insider_cik"),
            pl.col("RPTOWNERNAME").str.strip_chars().alias("insider_name"),
            pl.when(title.is_not_null() & (title != ""))
            .then(title)
            .otherwise(relationship)
            .alias("insider_position"),
        )
        .sort(["accession_number", "insider_cik", "insider_name"], nulls_last=True)
        .group_by("accession_number", maintain_order=False)
        .first()
    )


def _prepare_transactions(
    transactions: pl.DataFrame | None,
    *,
    is_derivative: bool,
) -> pl.DataFrame | None:
    if transactions is None or transactions.is_empty():
        return None
    shares_expr = pl.col("TRANS_SHARES").str.strip_chars().cast(pl.Float64, strict=False)
    price_expr = pl.col("TRANS_PRICEPERSHARE").str.strip_chars().cast(pl.Float64, strict=False)
    total_value_expr = (
        pl.col("TRANS_TOTAL_VALUE").str.strip_chars().cast(pl.Float64, strict=False)
        if "TRANS_TOTAL_VALUE" in transactions.columns
        else pl.lit(None, dtype=pl.Float64)
    )
    code_expr = pl.col("TRANS_CODE").str.strip_chars()
    return transactions.select(
        pl.col("ACCESSION_NUMBER").str.strip_chars().alias("accession_number"),
        code_expr.alias("transaction_code"),
        code_expr.replace_strict(
            _TRANSACTION_TYPE_BY_CODE,
            default=code_expr,
            return_dtype=pl.String,
        ).alias("transaction_type"),
        (code_expr == "P").fill_null(False).alias("is_open_market_purchase"),
        pl.lit(is_derivative).alias("is_derivative"),
        pl.col("SECURITY_TITLE").str.strip_chars().alias("security_title"),
        shares_expr.alias("shares"),
        price_expr.alias("price_per_share"),
        pl.coalesce([shares_expr * price_expr, total_value_expr]).alias("value"),
        _parse_sec_date("TRANS_DATE").alias("line_transaction_date"),
    )


def extract_form345_bulk(
    zip_path: Path,
    *,
    forms: Sequence[str] = ("4", "4/A"),
    include_derivatives: bool = True,
    issuer_ciks: set[str] | None = None,
) -> pl.DataFrame:
    """Extract harmonized insider transactions from one SEC quarterly `form345` ZIP archive.

    Pure Polars transform over a single local ZIP (no network IO). Produces the canonical
    `HARMONIZED_INSIDER_SCHEMA` with `data_source='sec_form345_bulk'`.
    """
    with zipfile.ZipFile(zip_path) as zf:
        raw_submissions = _read_tsv_from_zip(zf, "SUBMISSION.tsv")
        if raw_submissions is None or raw_submissions.is_empty():
            return pl.DataFrame(schema=HARMONIZED_INSIDER_SCHEMA)

        submissions = _prepare_submissions(raw_submissions, forms=forms, issuer_ciks=issuer_ciks)
        if submissions.is_empty():
            return pl.DataFrame(schema=HARMONIZED_INSIDER_SCHEMA)

        owners = _prepare_reporting_owners(_read_tsv_from_zip(zf, "REPORTINGOWNER.tsv"))

        tx_frames: list[pl.DataFrame] = []
        nonderiv = _prepare_transactions(
            _read_tsv_from_zip(zf, "NONDERIV_TRANS.tsv"),
            is_derivative=False,
        )
        if nonderiv is not None:
            tx_frames.append(nonderiv)
        if include_derivatives:
            deriv = _prepare_transactions(
                _read_tsv_from_zip(zf, "DERIV_TRANS.tsv"),
                is_derivative=True,
            )
            if deriv is not None:
                tx_frames.append(deriv)

        if not tx_frames:
            return pl.DataFrame(schema=HARMONIZED_INSIDER_SCHEMA)

        all_tx = pl.concat(tx_frames, how="vertical")

    joined = (
        all_tx.join(submissions, on="accession_number", how="inner")
        .join(owners, on="accession_number", how="left")
        .with_columns(
            pl.coalesce([pl.col("line_transaction_date"), pl.col("reporting_date")]).alias(
                "transaction_date"
            ),
            pl.lit("sec_form345_bulk").alias("data_source"),
        )
    )
    return normalize_insider_frame(joined, default_source="sec_form345_bulk")
