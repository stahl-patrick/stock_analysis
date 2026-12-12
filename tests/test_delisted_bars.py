from __future__ import annotations

import importlib
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from stock_analysis.market_data.add_daily_market_features import add_daily_market_features
from stock_analysis.market_data.alpaca_daily_bars import _BAR_SCHEMA
from stock_analysis.market_data.backfill_delisted_bars import (
    backfill_delisted_bars,
    identify_missing_delisted_intervals,
)
from stock_analysis.market_data.build_security_master import SECURITY_MASTER_SCHEMA

backfill_mod = importlib.import_module("stock_analysis.market_data.backfill_delisted_bars")


def _master_row(
    cik: str,
    ticker: str,
    *,
    valid_from: date | None = None,
    valid_to: date | None = None,
    status: str = "delisted",
    symbol_reused: bool = False,
    mapping_confidence: str = "verified_chain",
) -> dict[str, Any]:
    return {
        "cik": cik,
        "ticker": ticker,
        "company_ticker": ticker,
        "cusip": None,
        "valid_from": valid_from,
        "valid_to": valid_to,
        "status": status,
        "end_action_type": "cash_merger" if status == "delisted" else None,
        "end_action_id": "a1" if status == "delisted" else None,
        "successor_ticker": None,
        "symbol_reused": symbol_reused,
        "mapping_source": "sec_companies",
        "mapping_confidence": mapping_confidence,
    }


def _bar_rows(
    rows: list[tuple[str, date, float]],
    *,
    source: str = "alpaca_sip",
    adjustment: str = "raw",
) -> pl.DataFrame:
    return pl.DataFrame(
        [
            {
                "ticker": t,
                "trade_date": d,
                "open": c,
                "high": c,
                "low": c,
                "close": c,
                "volume": 1000.0,
                "source": source,
                "adjustment": adjustment,
                "is_adjusted": adjustment == "all",
            }
            for t, d, c in rows
        ],
        schema=_BAR_SCHEMA,
    )


def test_identify_missing_delisted_intervals_clamps_dates_and_skips_covered_and_ambiguous() -> None:
    master = pl.DataFrame(
        [
            # Delisted before start_date -> dropped (fetch_start > fetch_end)
            _master_row("0000000001", "PRE2016", valid_to=date(2015, 12, 31)),
            # Delisted in 2019, no existing bars -> included, clamped to [2016-01-01, 2019-06-01]
            _master_row("0000000002", "DEL1", valid_to=date(2019, 6, 1)),
            # Already covered active ticker -> skipped
            _master_row("0000000003", "ACT1", status="active", mapping_confidence="sec_current_ticker"),
            # Ambiguous symbol -> excluded
            _master_row("0000000004", "AMB1", mapping_confidence="ambiguous", symbol_reused=True),
            # Reused symbol: Company B (2021+) already covered, Company A (<=2019) missing -> A included!
            _master_row("0000000005", "REUSE", valid_to=date(2019, 5, 1), symbol_reused=True),
            _master_row("0000000006", "REUSE", valid_from=date(2021, 1, 15), status="active", symbol_reused=True),
        ],
        schema=SECURITY_MASTER_SCHEMA,
    )
    existing = _bar_rows([
        ("ACT1", date(2024, 1, 5), 100.0),
        ("REUSE", date(2024, 1, 5), 50.0),
    ])

    missing = identify_missing_delisted_intervals(
        master, existing, start_date="2016-01-01", end_date="2025-12-31"
    )
    assert missing.select("cik", "ticker", "fetch_start", "fetch_end").to_dicts() == [
        {
            "cik": "0000000005",
            "ticker": "REUSE",
            "fetch_start": date(2016, 1, 1),
            "fetch_end": date(2019, 5, 1),
        },
        {
            "cik": "0000000002",
            "ticker": "DEL1",
            "fetch_start": date(2016, 1, 1),
            "fetch_end": date(2019, 6, 1),
        },
    ]


def test_backfill_delisted_bars_adds_clamped_historical_raw_bars_and_preserves_existing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    daily_path = tmp_path / "daily_prices.parquet"
    existing_raw = _bar_rows([("ACT1", date(2024, 1, 5), 100.0)], adjustment="raw").with_columns(
        pl.lit("0000000001").alias("cik"),
        pl.lit("ACT1").alias("company_ticker"),
        pl.lit("STOCK").alias("instrument_type"),
        pl.lit("matched_exact").alias("mapping_status"),
        pl.lit(True).alias("is_primary_series"),
        pl.lit("company_primary_ticker").alias("primary_selection_reason"),
    )
    existing_all = _bar_rows([("ACT1", date(2024, 1, 5), 98.0)], adjustment="all").with_columns(
        pl.lit("0000000001").alias("cik"),
        pl.lit("ACT1").alias("company_ticker"),
        pl.lit("STOCK").alias("instrument_type"),
        pl.lit("matched_exact").alias("mapping_status"),
        pl.lit(True).alias("is_primary_series"),
        pl.lit("company_primary_ticker").alias("primary_selection_reason"),
    )
    add_daily_market_features(pl.concat([existing_raw, existing_all])).write_parquet(daily_path)

    master = pl.DataFrame(
        [
            _master_row("0000000001", "ACT1", status="active", mapping_confidence="sec_current_ticker"),
            _master_row("0000000002", "DEL1", valid_to=date(2019, 6, 1)),
            _master_row("0000000003", "REUSE", valid_to=date(2019, 5, 1), symbol_reused=True),
            _master_row("0000000004", "NOBAR", valid_to=date(2020, 1, 10)),
        ],
        schema=SECURITY_MASTER_SCHEMA,
    )

    calls: list[dict[str, Any]] = []

    def fake_backfill(
        existing: pl.DataFrame,
        *,
        tickers: list[str],
        start_date: str,
        end_date: str,
        adjusted: bool,
        **kwargs: Any,
    ) -> pl.DataFrame:
        calls.append({"tickers": tickers, "start_date": start_date, "end_date": end_date, "adjusted": adjusted})
        assert adjusted is False
        return _bar_rows([
            ("DEL1", date(2019, 5, 31), 25.0),
            ("DEL1", date(2019, 6, 10), 26.0),   # after DEL1 valid_to -> must be clamped out
            ("REUSE", date(2019, 4, 30), 14.0),
            ("REUSE", date(2021, 2, 1), 80.0),   # after REUSE valid_to -> must be clamped out
        ])

    monkeypatch.setattr(backfill_mod, "backfill_alpaca_daily_bars", fake_backfill)

    summary = backfill_delisted_bars(
        daily_path, master, start_date="2016-01-01", end_date="2025-12-31"
    )
    assert summary == {
        "candidate_intervals": 3,
        "candidate_tickers": 3,
        "fetched_rows": 2,
        "fetched_tickers": 2,
        "tickers_without_bars": ["NOBAR"],
        "updated": True,
    }
    assert len(calls) == 1

    result = pl.read_parquet(daily_path)
    # Existing active raw + all rows are completely preserved.
    act = result.filter(pl.col("ticker") == "ACT1").sort("adjustment")
    assert act["adjustment"].to_list() == ["all", "raw"]
    assert act["is_primary_series"].to_list() == [True, True]
    assert act["cik"].to_list() == ["0000000001", "0000000001"]
    assert act["close"].to_list() == [98.0, 100.0]

    # Newly added DEL1 bar is clamped to valid_to and annotated.
    del1 = result.filter(pl.col("ticker") == "DEL1")
    assert del1.height == 1
    assert del1["trade_date"].to_list() == [date(2019, 5, 31)]
    assert del1["cik"].to_list() == ["0000000002"]
    assert del1["mapping_status"].to_list() == ["security_master_historical"]
    assert del1["is_primary_series"].to_list() == [False]
    assert del1["dollar_volume"].to_list() == [25000.0]

    # Newly added REUSE bar has cik=None because symbol_reused=True, and post-valid_to bar was clamped out.
    reuse = result.filter(pl.col("ticker") == "REUSE")
    assert reuse.height == 1
    assert reuse["trade_date"].to_list() == [date(2019, 4, 30)]
    assert reuse["cik"].to_list() == [None]
    assert reuse["is_primary_series"].to_list() == [False]


def test_backfill_delisted_bars_noop_does_not_rewrite_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    daily_path = tmp_path / "daily_prices.parquet"
    _bar_rows([("ACT1", date(2024, 1, 5), 100.0)]).write_parquet(daily_path)
    mtime_before = daily_path.stat().st_mtime_ns

    master = pl.DataFrame(
        [_master_row("0000000001", "ACT1", status="active", mapping_confidence="sec_current_ticker")],
        schema=SECURITY_MASTER_SCHEMA,
    )

    def fail_if_called(*args: Any, **kwargs: Any) -> pl.DataFrame:
        raise AssertionError("backfill_alpaca_daily_bars should not be called when nothing is missing")

    monkeypatch.setattr(backfill_mod, "backfill_alpaca_daily_bars", fail_if_called)

    summary = backfill_delisted_bars(daily_path, master, start_date="2016-01-01", end_date="2025-12-31")
    assert summary["updated"] is False
    assert summary["candidate_intervals"] == 0
    assert daily_path.stat().st_mtime_ns == mtime_before
