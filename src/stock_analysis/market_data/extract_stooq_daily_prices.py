from __future__ import annotations

import io
import json
import re
import zipfile
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import polars as pl
import pyarrow as pa
import pyarrow.parquet as pq


_MEMBER_PATTERN = re.compile(
    r"^data/daily/us/(?P<exchange>nasdaq|nyse|nysemkt) "
    r"(?P<instrument_type>stocks|etfs)/.+/(?P<filename>[^/]+\.us\.txt)$",
    re.IGNORECASE,
)
_RAW_COLUMNS = [
    "<TICKER>",
    "<PER>",
    "<DATE>",
    "<TIME>",
    "<OPEN>",
    "<HIGH>",
    "<LOW>",
    "<CLOSE>",
    "<VOL>",
    "<OPENINT>",
]
_OUTPUT_SCHEMA = pa.schema(
    [
        ("stooq_symbol", pa.string()),
        ("ticker", pa.string()),
        ("trade_date", pa.date32()),
        ("exchange", pa.string()),
        ("instrument_type", pa.string()),
        ("open", pa.float64()),
        ("high", pa.float64()),
        ("low", pa.float64()),
        ("close", pa.float64()),
        ("volume", pa.int64()),
        ("provider", pa.string()),
        ("source_acquired_at", pa.string()),
    ]
)


@dataclass(frozen=True)
class StooqExtractionSummary:
    archive_members: int
    price_files: int
    symbols_written: int
    rows_written: int
    invalid_rows: int
    skipped_files: int
    skip_reasons: dict[str, int]
    minimum_trade_date: str | None
    maximum_trade_date: str | None
    output_path: str
    summary_path: str


def _normalize_exchange(value: str) -> str:
    return {
        "nasdaq": "NASDAQ",
        "nyse": "NYSE",
        "nysemkt": "NYSE_AMERICAN",
    }[value.lower()]


def _parse_member(
    archive: zipfile.ZipFile,
    member: str,
    source_acquired_at: str,
) -> tuple[pl.DataFrame, int]:
    match = _MEMBER_PATTERN.match(member)
    if match is None:
        raise ValueError(f"Unsupported Stooq member path: {member}")

    with archive.open(member) as source:
        payload = source.read()
    if not payload:
        raise ValueError("empty_file")

    raw = pl.read_csv(
        io.BytesIO(payload),
        schema_overrides={
            "<TICKER>": pl.String,
            "<PER>": pl.String,
            "<DATE>": pl.String,
            "<TIME>": pl.String,
            "<OPEN>": pl.Float64,
            "<HIGH>": pl.Float64,
            "<LOW>": pl.Float64,
            "<CLOSE>": pl.Float64,
            "<VOL>": pl.Int64,
            "<OPENINT>": pl.Int64,
        },
    )
    if raw.columns != _RAW_COLUMNS:
        raise ValueError(f"unexpected_columns:{raw.columns}")

    normalized = raw.with_columns(
        pl.col("<DATE>").str.strptime(pl.Date, "%Y%m%d", strict=False).alias("_trade_date")
    )
    valid = (
        (pl.col("<PER>") == "D")
        & pl.col("_trade_date").is_not_null()
        & (pl.col("<OPEN>") > 0)
        & (pl.col("<HIGH>") > 0)
        & (pl.col("<LOW>") > 0)
        & (pl.col("<CLOSE>") > 0)
        & (pl.col("<VOL>") >= 0)
        & (pl.col("<HIGH>") >= pl.col("<LOW>"))
        & (pl.col("<HIGH>") >= pl.col("<OPEN>"))
        & (pl.col("<HIGH>") >= pl.col("<CLOSE>"))
        & (pl.col("<LOW>") <= pl.col("<OPEN>"))
        & (pl.col("<LOW>") <= pl.col("<CLOSE>"))
    )
    invalid_rows = normalized.filter(~valid).height
    normalized = normalized.filter(valid)
    if normalized.is_empty():
        raise ValueError("no_valid_rows")

    duplicate_counts = normalized.group_by(["<TICKER>", "_trade_date"]).len().filter(
        pl.col("len") > 1
    )
    if duplicate_counts.height:
        unique_rows = normalized.unique()
        remaining_conflicts = unique_rows.group_by(["<TICKER>", "_trade_date"]).len().filter(
            pl.col("len") > 1
        )
        if remaining_conflicts.height:
            raise ValueError("conflicting_duplicate_bars")
        normalized = unique_rows

    exchange = _normalize_exchange(match.group("exchange"))
    instrument_type = match.group("instrument_type").removesuffix("s").upper()
    output = normalized.select(
        pl.col("<TICKER>").str.to_uppercase().alias("stooq_symbol"),
        pl.col("<TICKER>")
        .str.to_uppercase()
        .str.strip_suffix(".US")
        .alias("ticker"),
        pl.col("_trade_date").alias("trade_date"),
        pl.lit(exchange).alias("exchange"),
        pl.lit(instrument_type).alias("instrument_type"),
        pl.col("<OPEN>").alias("open"),
        pl.col("<HIGH>").alias("high"),
        pl.col("<LOW>").alias("low"),
        pl.col("<CLOSE>").alias("close"),
        pl.col("<VOL>").alias("volume"),
        pl.lit("STOOQ").alias("provider"),
        pl.lit(source_acquired_at).alias("source_acquired_at"),
    )
    return output, invalid_rows


def _write_summary(path: Path, summary: StooqExtractionSummary) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    temporary_path.write_text(
        json.dumps(asdict(summary), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    temporary_path.replace(path)


def extract_stooq_daily_prices(
    archive_path: Path,
    output_path: Path,
    *,
    source_acquired_at: str | None = None,
    diagnostics_path: Path | None = None,
) -> StooqExtractionSummary:
    """Stream Stooq US daily files from a bulk ZIP into normalized Parquet."""
    archive_path = archive_path.expanduser().resolve()
    output_path = output_path.expanduser().resolve()
    if not zipfile.is_zipfile(archive_path):
        raise ValueError(f"Not a valid Stooq ZIP archive: {archive_path}")

    acquired_at = source_acquired_at or datetime.now(timezone.utc).isoformat()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_output = output_path.with_suffix(output_path.suffix + ".tmp")
    diagnostics_dir = (
        diagnostics_path.expanduser().resolve()
        if diagnostics_path is not None
        else output_path.parent
    )
    summary_path = diagnostics_dir / f"{output_path.stem}_summary.json"

    skip_reasons: Counter[str] = Counter()
    seen_symbols: dict[str, str] = {}
    price_files = 0
    symbols_written = 0
    rows_written = 0
    invalid_rows = 0
    minimum_date = None
    maximum_date = None

    try:
        with zipfile.ZipFile(archive_path) as archive, pq.ParquetWriter(
            temporary_output,
            _OUTPUT_SCHEMA,
            compression="zstd",
        ) as writer:
            all_members = archive.namelist()
            price_members = [
                member for member in all_members if _MEMBER_PATTERN.match(member) is not None
            ]
            if not price_members:
                raise ValueError("Stooq ZIP contains no supported US daily price files")

            for member in sorted(price_members):
                price_files += 1
                try:
                    frame, member_invalid_rows = _parse_member(
                        archive,
                        member,
                        acquired_at,
                    )
                    symbol = frame["stooq_symbol"][0]
                    previous_member = seen_symbols.get(symbol)
                    if previous_member is not None:
                        raise ValueError(
                            f"duplicate_symbol_file:{symbol}:{previous_member}:{member}"
                        )
                    seen_symbols[symbol] = member
                except (OSError, UnicodeError, pl.exceptions.PolarsError, ValueError) as error:
                    reason = str(error).split(":", maxsplit=1)[0] or type(error).__name__
                    skip_reasons[reason] += 1
                    continue

                invalid_rows += member_invalid_rows
                symbols_written += 1
                rows_written += frame.height
                member_min = frame["trade_date"].min()
                member_max = frame["trade_date"].max()
                minimum_date = member_min if minimum_date is None else min(minimum_date, member_min)
                maximum_date = member_max if maximum_date is None else max(maximum_date, member_max)
                writer.write_table(frame.to_arrow().cast(_OUTPUT_SCHEMA))

        if rows_written == 0:
            raise ValueError("No valid Stooq daily price rows were extracted")
        temporary_output.replace(output_path)
    finally:
        temporary_output.unlink(missing_ok=True)

    summary = StooqExtractionSummary(
        archive_members=len(all_members),
        price_files=price_files,
        symbols_written=symbols_written,
        rows_written=rows_written,
        invalid_rows=invalid_rows,
        skipped_files=sum(skip_reasons.values()),
        skip_reasons=dict(sorted(skip_reasons.items())),
        minimum_trade_date=minimum_date.isoformat() if minimum_date is not None else None,
        maximum_trade_date=maximum_date.isoformat() if maximum_date is not None else None,
        output_path=str(output_path),
        summary_path=str(summary_path),
    )
    _write_summary(summary_path, summary)
    return summary
