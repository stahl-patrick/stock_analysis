from __future__ import annotations

from datetime import timedelta

import polars as pl

_OFFICER_POSITION_PATTERN = (
    r"(?i)\b(ceo|cfo|coo|cto|cio|cmo|chief|president|officer|vp|vice president|evp|svp|treasurer|controller)\b"
)


def _apply_cooldown(signals: pl.DataFrame, cooldown_days: int) -> pl.DataFrame:
    """Keep the first trigger per `(issuer_cik)` and suppress repeats within `cooldown_days`."""
    if signals.is_empty() or cooldown_days <= 0:
        return signals
    ordered = signals.sort(["issuer_cik", "signal_date"])
    keep_indices: list[int] = []
    last_cik: str | None = None
    last_date = None
    delta = timedelta(days=cooldown_days)
    for idx, (cik, sig_date) in enumerate(
        zip(ordered["issuer_cik"].to_list(), ordered["signal_date"].to_list())
    ):
        if cik != last_cik or last_date is None or (sig_date - last_date) > delta:
            keep_indices.append(idx)
            last_cik = cik
            last_date = sig_date
    return ordered[keep_indices]


def detect_insider_clusters(
    transactions: pl.DataFrame,
    *,
    min_distinct_insiders: int = 3,
    window_days: int = 30,
    min_cluster_value: float = 100_000.0,
    require_officer: bool = False,
    cooldown_days: int = 30,
) -> pl.DataFrame:
    """Detect point-in-time Form 4 open-market insider purchase clusters by `filing_date`.

    Filters to non-derivative open-market purchases (`transaction_code == 'P'`,
    `is_derivative == False`) excluding known 10b5-1 scheduled buys (`is_10b5_1_plan != True`).
    Rolling windows are anchored on `filing_date` (the first date the market can observe the
    trade) and deduplicated per `issuer_cik` using `cooldown_days`.
    """
    if transactions.is_empty():
        return pl.DataFrame(
            schema={
                "issuer_cik": pl.String,
                "signal_date": pl.Date,
                "distinct_insiders": pl.UInt32,
                "officer_insiders": pl.UInt32,
                "cluster_value": pl.Float64,
                "cluster_trades": pl.UInt32,
            }
        )

    insider_key = pl.coalesce(
        [
            pl.col("insider_cik") if "insider_cik" in transactions.columns else pl.lit(None, dtype=pl.String),
            pl.col("insider_name").str.strip_chars().str.to_uppercase(),
        ]
    )
    filing_date_col = (
        pl.col("filing_date").str.to_date("%Y-%m-%d", strict=False)
        if transactions.schema["filing_date"] != pl.Date
        else pl.col("filing_date")
    )
    is_10b5_1_col = (
        pl.col("is_10b5_1_plan").fill_null(False)
        if "is_10b5_1_plan" in transactions.columns
        else pl.lit(False)
    )
    is_officer = (
        pl.col("insider_position")
        .fill_null("")
        .str.contains(_OFFICER_POSITION_PATTERN)
    )

    clean_buys = (
        transactions.with_columns(
            filing_date_col.alias("_filing_date"),
            insider_key.alias("_insider_key"),
            is_officer.alias("_is_officer"),
            pl.col("value").cast(pl.Float64, strict=False).alias("_value"),
        )
        .filter(
            (pl.col("transaction_code") == "P")
            & (~pl.col("is_derivative").fill_null(False))
            & (~is_10b5_1_col)
            & pl.col("issuer_cik").is_not_null()
            & pl.col("_filing_date").is_not_null()
            & pl.col("_insider_key").is_not_null()
            & (pl.col("_value").fill_null(0.0) > 0.0)
        )
        .select(
            "issuer_cik",
            pl.col("_filing_date").alias("signal_date"),
            "_insider_key",
            "_is_officer",
            "_value",
        )
        .sort(["issuer_cik", "signal_date"])
    )

    if clean_buys.is_empty():
        return pl.DataFrame(
            schema={
                "issuer_cik": pl.String,
                "signal_date": pl.Date,
                "distinct_insiders": pl.UInt32,
                "officer_insiders": pl.UInt32,
                "cluster_value": pl.Float64,
                "cluster_trades": pl.UInt32,
            }
        )

    rolled = (
        clean_buys.rolling(
            index_column="signal_date",
            period=f"{window_days}d",
            group_by="issuer_cik",
            closed="both",
        )
        .agg(
            pl.col("_insider_key").n_unique().alias("distinct_insiders"),
            pl.col("_insider_key")
            .filter(pl.col("_is_officer"))
            .n_unique()
            .alias("officer_insiders"),
            pl.col("_value").sum().alias("cluster_value"),
            pl.len().alias("cluster_trades"),
        )
        # Collapse multiple trades filed on the same day for the same issuer to one day-end snapshot.
        .group_by(["issuer_cik", "signal_date"], maintain_order=False)
        .agg(
            pl.col("distinct_insiders").max(),
            pl.col("officer_insiders").max(),
            pl.col("cluster_value").max(),
            pl.col("cluster_trades").max(),
        )
        .filter(
            (pl.col("distinct_insiders") >= min_distinct_insiders)
            & (pl.col("cluster_value") >= min_cluster_value)
            & (pl.col("officer_insiders") >= 1 if require_officer else pl.lit(True))
        )
    )

    return _apply_cooldown(rolled, cooldown_days=cooldown_days)
