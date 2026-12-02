from __future__ import annotations

from datetime import date, timedelta
import os
from pathlib import Path
from typing import Any

import polars as pl
import pyarrow.parquet as pq
import pytest
from polars.testing import assert_frame_equal

from stock_analysis.market_data.add_daily_market_features import add_daily_market_features
from stock_analysis.market_data.build_company_daily_prices import filter_company_daily_prices
from stock_analysis.market_data.build_daily_prices import build_daily_prices
from stock_analysis.market_data.extract_stooq_daily_prices import normalize_stooq_daily_bars
from stock_analysis.market_data.migrate_daily_prices import migrate_daily_prices


def _fixture(root: Path) -> tuple[Path, pl.DataFrame]:
    folder = root / "data/modelled/market_data"
    folder.mkdir(parents=True)
    companies = pl.DataFrame({"cik": ["0000000001"], "tickers": ['["ONE", "TWO"]'], "exchanges": ['["NYSE", "NYSE"]']})
    company_path = root / "data/modelled/companies/companies.parquet"
    company_path.parent.mkdir()
    companies.write_parquet(company_path)
    prices = pl.DataFrame([
        {"stooq_symbol": ticker + ".US", "ticker": ticker, "trade_date": date(2023, 1, 1) + timedelta(days=offset),
         "exchange": "NYSE", "instrument_type": kind, "open": 10.0, "high": 12.0,
         "low": 9.0, "close": 11.0, "volume": float(offset + 100)}
        for ticker, kind in [("ONE", "STOCK"), ("TWO", "STOCK"), ("ETF", "ETF"), ("LOST", "STOCK")]
        for offset in range(260)
    ])
    canonical = add_daily_market_features(build_daily_prices(normalize_stooq_daily_bars(prices), companies))
    prices.write_parquet(folder / "daily_prices.parquet")
    canonical.drop("source", "adjustment", "is_adjusted", "is_primary_series", "primary_selection_reason").write_parquet(folder / "daily_market_features.parquet")
    filter_company_daily_prices(canonical).drop("source", "adjustment", "is_adjusted", "is_primary_series").write_parquet(folder / "company_daily_prices.parquet")
    raw = root / "data/raw/stooq/d_us_txt.zip"
    raw.parent.mkdir(parents=True)
    raw.write_bytes(b"untouched raw archive")
    return folder, canonical


def test_migration_exact_retention_backup_and_repeat(tmp_path: Path) -> None:
    folder, expected = _fixture(tmp_path)
    original = (folder / "daily_prices.parquet").read_bytes()
    report = migrate_daily_prices(tmp_path, source="stooq", adjustment="unknown", partitions=3, rebuild_derived=False)
    actual = pl.read_parquet(folder / "daily_prices.parquet")
    assert_frame_equal(actual.select(expected.columns).sort("ticker", "trade_date"), expected.sort("ticker", "trade_date"))
    assert report["rows"] == 1040
    scratch = Path(report["scratch_directory"])
    assert scratch.parent == tmp_path / "temp/market_data_migration"
    assert not scratch.exists()
    assert not (Path(report["manifest"]).parent / "working").exists()
    assert actual["is_adjusted"].null_count() == 1040
    assert not (folder / "company_daily_prices.parquet").exists()
    assert not (folder / "daily_market_features.parquet").exists()
    assert Path(report["inputs"]["data/modelled/market_data/daily_prices.parquet"]["backup"]).read_bytes() == original
    assert (tmp_path / "data/raw/stooq/d_us_txt.zip").read_bytes() == b"untouched raw archive"
    repeat = migrate_daily_prices(tmp_path, source="stooq", adjustment="unknown", partitions=3, rebuild_derived=False)
    assert repeat["status"] == "already_migrated"


def test_migration_enriches_only_missing_unassigned_statuses(tmp_path: Path) -> None:
    folder, expected = _fixture(tmp_path)
    path = folder / "daily_market_features.parquet"
    legacy = pl.read_parquet(path).with_columns(
        pl.when(pl.col("cik").is_null()).then(pl.lit(None, dtype=pl.String))
        .otherwise(pl.col("mapping_status")).alias("mapping_status")
    )
    legacy.write_parquet(path)
    report = migrate_daily_prices(tmp_path, source="stooq", adjustment="unknown", partitions=3, rebuild_derived=False)
    actual = pl.read_parquet(folder / "daily_prices.parquet")
    assert report["mapping_status_enriched_rows"] == 520
    assert_frame_equal(actual.select(expected.columns).sort("ticker", "trade_date"), expected.sort("ticker", "trade_date"))


@pytest.mark.parametrize("failure", ["duplicate", "price", "missing", "mapping", "status", "assigned_status", "primary", "unproven"])
def test_conflicts_stop_before_publication(tmp_path: Path, failure: str) -> None:
    folder, _ = _fixture(tmp_path)
    target = folder / ("daily_prices.parquet" if failure in ["duplicate", "unproven"] else "daily_market_features.parquet")
    frame = pl.read_parquet(target)
    if failure == "duplicate":
        frame = pl.concat([frame, frame.head(1)])
    elif failure == "price":
        frame = frame.with_columns((pl.col("close") + 1).alias("close"))
    elif failure == "missing":
        frame = frame.slice(1)
    elif failure == "mapping":
        frame = frame.with_columns(pl.lit("0000000999").alias("cik"))
    elif failure == "status":
        frame = frame.with_columns(pl.lit("unmatched").alias("mapping_status"))
    elif failure == "assigned_status":
        frame = frame.with_columns(pl.lit(None, dtype=pl.String).alias("mapping_status"))
    elif failure == "primary":
        target = folder / "company_daily_prices.parquet"
        frame = pl.read_parquet(target).slice(1)
    else:
        frame = frame.with_columns(pl.lit("OTHER").alias("stooq_symbol"))
    frame.write_parquet(target)
    originals = {path: path.read_bytes() for path in folder.glob("*.parquet")}
    with pytest.raises(ValueError, match="Migration blocked"):
        migrate_daily_prices(tmp_path, source="stooq", adjustment="unknown", partitions=3, rebuild_derived=False)
    assert all(path.read_bytes() == payload for path, payload in originals.items())


def test_rebuild_derived_keeps_unmapped_fundamentals(tmp_path: Path) -> None:
    folder, _ = _fixture(tmp_path)
    fundamentals = pl.DataFrame({"cik": ["0000000001", "0000000999"], "period_end": [date(2023, 6, 30)] * 2,
        "filing_date": [date(2023, 8, 1)] * 2, "fcf_ttm": [20.0, 30.0], "common_shares_outstanding": [100.0, 200.0]})
    for name, filename, frame in [("basics", "bulk_company_basics", fundamentals.drop("fcf_ttm")),
                                  ("quality_features", "bulk_features", fundamentals.drop("common_shares_outstanding"))]:
        destination = tmp_path / f"data/modelled/{name}"
        destination.mkdir()
        frame.write_parquet(destination / f"{filename}.parquet")
    report = migrate_daily_prices(tmp_path, source="stooq", adjustment="unknown", partitions=3)
    assert report["derived_rows"] == {"quarterly": 2, "latest": 2}
    aligned = pl.read_parquet(folder.parent / "market_features/bulk_features.parquet")
    assert aligned.filter(pl.col("cik") == "0000000001")["market_cap"].item() == 1100.0
    assert aligned.filter(pl.col("cik") == "0000000999")["close"].item() is None


def test_pure_builder_preserves_multiple_bases_and_global_liquidity(tmp_path: Path) -> None:
    folder, canonical = _fixture(tmp_path)
    company_path = folder.parent / "companies/companies.parquet"
    companies = pl.read_parquet(company_path).with_columns(pl.lit('["ABSENT", "ONE", "TWO"]').alias("tickers"))
    companies.write_parquet(company_path)
    bars = canonical.drop("cik", "company_ticker", "mapping_status", "is_primary_series", "primary_selection_reason")
    bars = bars.with_columns(pl.when(pl.col("ticker") == "TWO").then(pl.col("volume") * 10).otherwise(pl.col("volume")).alias("volume"))
    alternate = bars.filter(pl.col("ticker") == "ONE").with_columns(pl.lit("alpaca_iex").alias("source"))
    bars = pl.concat([bars, alternate.with_columns(pl.lit("raw").alias("adjustment")),
                      alternate.with_columns(pl.lit("all").alias("adjustment"))])
    expected = add_daily_market_features(build_daily_prices(bars, companies))
    bars.write_parquet(folder / "daily_prices.parquet")
    (folder / "daily_market_features.parquet").unlink()
    (folder / "company_daily_prices.parquet").unlink()
    report = migrate_daily_prices(tmp_path, source="stooq", adjustment="unknown", partitions=5, rebuild_derived=False)
    actual = pl.read_parquet(folder / "daily_prices.parquet")
    assert report["rows"] == 1560
    assert_frame_equal(actual.select(expected.columns).sort("ticker", "trade_date", "source", "adjustment"),
                       expected.sort("ticker", "trade_date", "source", "adjustment"))
    assert actual.filter(pl.col("is_primary_series"))["ticker"].unique().to_list() == ["TWO"]
    assert actual.filter(pl.col("adjustment") == "raw")["is_adjusted"].unique().to_list() == [False]
    assert actual.filter(pl.col("adjustment") == "all")["is_adjusted"].unique().to_list() == [True]


def test_failed_atomic_publication_keeps_originals(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder, _ = _fixture(tmp_path)
    originals = {path: path.read_bytes() for path in folder.glob("*.parquet")}
    replace = os.replace

    def fail_canonical(source: Path, destination: Path) -> None:
        if Path(source).parent.name == "staged" and Path(destination) == folder / "daily_prices.parquet":
            raise OSError("simulated publication failure")
        replace(source, destination)

    monkeypatch.setattr(os, "replace", fail_canonical)
    with pytest.raises(ValueError, match="simulated publication failure"):
        migrate_daily_prices(tmp_path, source="stooq", adjustment="unknown", partitions=3, rebuild_derived=False)
    assert all(path.read_bytes() == payload for path, payload in originals.items())


def test_persisted_corruption_stops_before_publication(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder, _ = _fixture(tmp_path)
    originals = {path: path.read_bytes() for path in folder.glob("*.parquet")}
    sink = pl.LazyFrame.sink_parquet

    def corrupt_staged(frame: pl.LazyFrame, path: Path, **kwargs: Any) -> None:
        sink(frame, path, **kwargs)
        corrupted = pl.read_parquet(path).with_columns((pl.col("close") + 1).alias("close"))
        pq.write_table(corrupted.to_arrow(), path)

    monkeypatch.setattr(pl.LazyFrame, "sink_parquet", corrupt_staged)
    with pytest.raises(ValueError, match="persisted canonical prices"):
        migrate_daily_prices(tmp_path, source="stooq", adjustment="unknown", rebuild_derived=False)
    assert all(path.read_bytes() == payload for path, payload in originals.items())
    assert list((tmp_path / "temp/market_data_migration").glob("*/staged/daily_prices.parquet"))
    assert not list((tmp_path / "temp/market_data_migration").glob("*/working"))