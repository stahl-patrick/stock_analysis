from __future__ import annotations

import io
import re
import zipfile
from datetime import date
from pathlib import Path

import polars as pl


_MEMBER_PATTERN = re.compile(
    r"^data/daily/us/(?P<exchange>nasdaq|nyse|nysemkt) "
    r"(?P<instrument_type>stocks|etfs)/.+\.us\.txt$",
    re.IGNORECASE,
)
_EXCHANGES = {"nasdaq": "NASDAQ", "nyse": "NYSE", "nysemkt": "NYSE_AMERICAN"}
_COLUMN_TYPES = {
    "<TICKER>": pl.String,
    "<PER>": pl.String,
    "<DATE>": pl.String,
    "<TIME>": pl.String,
    "<OPEN>": pl.Float64,
    "<HIGH>": pl.Float64,
    "<LOW>": pl.Float64,
    "<CLOSE>": pl.Float64,
    "<VOL>": pl.Float64,
    "<OPENINT>": pl.Float64,
}


def normalize_stooq_daily_bars(
    prices: pl.DataFrame, *, adjustment: str = "unknown"
) -> pl.DataFrame:
    """Convert legacy Stooq daily rows to the project-neutral daily-bar schema."""
    required = {"ticker", "trade_date", "open", "high", "low", "close", "volume"}
    missing = required - set(prices.columns)
    if missing:
        raise ValueError(f"stooq prices are missing required columns: {sorted(missing)}")

    if adjustment not in {"unknown", "raw", "all", "split", "dividend", "spin-off"}:
        raise ValueError(f"unsupported adjustment basis: {adjustment!r}")
    trade_date = (
        pl.col("trade_date").str.to_date()
        if prices.schema["trade_date"] == pl.String
        else pl.col("trade_date").cast(pl.Date)
    )
    return (
        prices.with_columns(
            pl.col("ticker").str.to_uppercase().alias("ticker"),
            trade_date.alias("trade_date"),
            pl.col("open").cast(pl.Float64).alias("open"),
            pl.col("high").cast(pl.Float64).alias("high"),
            pl.col("low").cast(pl.Float64).alias("low"),
            pl.col("close").cast(pl.Float64).alias("close"),
            pl.col("volume").cast(pl.Float64).alias("volume"),
        )
        .with_columns(
            pl.lit("stooq").alias("source"),
            pl.lit(adjustment).alias("adjustment"),
            pl.lit(None if adjustment == "unknown" else adjustment != "raw", dtype=pl.Boolean)
            .alias("is_adjusted"),
        )
    )


def extract_stooq_daily_prices(
    archive_path: Path,
    output_path: Path,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
) -> Path:
    """Read the US daily price files out of the Stooq bulk ZIP into one Parquet file.

    `start_date`/`end_date` (inclusive) drop rows outside a window while reading, which
    keeps memory proportional to the window rather than the whole archive.
    """
    in_window = pl.lit(True)
    if start_date is not None:
        in_window &= pl.col("trade_date") >= start_date
    if end_date is not None:
        in_window &= pl.col("trade_date") <= end_date
    frames: list[pl.DataFrame] = []
    with zipfile.ZipFile(archive_path) as archive:
        for member in sorted(archive.namelist()):
            match = _MEMBER_PATTERN.match(member)
            if match is None:
                continue
            payload = archive.read(member)
            if not payload.strip():
                continue
            # Convert each member to compact typed columns at once; holding the raw CSV
            # text of the whole archive needs several times more memory.
            frames.append(
                pl.read_csv(io.BytesIO(payload), schema_overrides=_COLUMN_TYPES)
                .filter(pl.col("<PER>") == "D")
                .select(
                    pl.col("<TICKER>").str.to_uppercase().alias("stooq_symbol"),
                    pl.col("<TICKER>").str.to_uppercase().str.strip_suffix(".US").alias("ticker"),
                    pl.col("<DATE>").str.strptime(pl.Date, "%Y%m%d").alias("trade_date"),
                    pl.lit(_EXCHANGES[match.group("exchange").lower()]).alias("exchange"),
                    pl.lit(match.group("instrument_type")[:-1].upper()).alias("instrument_type"),
                    pl.col("<OPEN>").alias("open"),
                    pl.col("<HIGH>").alias("high"),
                    pl.col("<LOW>").alias("low"),
                    pl.col("<CLOSE>").alias("close"),
                    pl.col("<VOL>").alias("volume"),
                )
                .filter(in_window)
            )

    if not frames:
        raise ValueError("Stooq archive contains no supported daily members")
    prices = pl.concat(frames)

    prices = normalize_stooq_daily_bars(prices)
    if prices.select(pl.struct("ticker", "trade_date", "source", "adjustment").is_duplicated().any()).item():
        raise ValueError("Stooq archive contains duplicate daily observations")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = output_path.with_suffix(".parquet.tmp")
    try:
        prices.write_parquet(temporary_path)
        temporary_path.replace(output_path)
    finally:
        temporary_path.unlink(missing_ok=True)
    return output_path
