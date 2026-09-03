from __future__ import annotations

import hashlib
import json
import zipfile
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import polars as pl
import pytest

from stock_analysis.market_data.add_daily_market_features import add_daily_market_features
from stock_analysis.market_data.align_market_features_to_fundamentals import (
    align_market_features_to_fundamentals,
)
from stock_analysis.market_data.build_stooq_security_bridge import build_stooq_security_bridge
from stock_analysis.market_data.build_latest_market_snapshot import build_latest_market_snapshot
from stock_analysis.market_data.extract_stooq_daily_prices import extract_stooq_daily_prices
from stock_analysis.market_data.get_stooq_bulk_archive import (
    StooqBrowserDownloadRequiredError,
    get_stooq_bulk_archive,
)


HEADER = "<TICKER>,<PER>,<DATE>,<TIME>,<OPEN>,<HIGH>,<LOW>,<CLOSE>,<VOL>,<OPENINT>\n"


def _write_stooq_zip(path: Path, members: dict[str, str]) -> None:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in members.items():
            archive.writestr(name, content)


def _valid_archive(path: Path) -> None:
    _write_stooq_zip(
        path,
        {
            "data/daily/us/nasdaq stocks/1/aapl.us.txt": (
                HEADER
                + "AAPL.US,D,20240102,000000,10,12,9,11,100,0\n"
                + "AAPL.US,D,20240103,000000,11,13,10,12,110,0\n"
            )
        },
    )


def test_get_stooq_bulk_archive_from_local_file(tmp_path: Path) -> None:
    source = tmp_path / "source.zip"
    output = tmp_path / "raw" / "d_us_txt.zip"
    _valid_archive(source)

    summary = get_stooq_bulk_archive(output, source_path=source)

    assert output.is_file()
    assert summary.byte_size == output.stat().st_size
    assert summary.sha256 == hashlib.sha256(output.read_bytes()).hexdigest()
    manifest = json.loads(Path(summary.manifest_path).read_text())
    assert manifest["source"] == str(source.resolve())
    assert manifest["archive_path"] == str(output.resolve())


class _HtmlResponse:
    headers = type("Headers", (), {"get_content_type": lambda self: "text/html"})()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None


def test_get_stooq_bulk_archive_rejects_browser_challenge(tmp_path: Path) -> None:
    output = tmp_path / "d_us_txt.zip"
    with patch(
        "stock_analysis.market_data.get_stooq_bulk_archive.urllib.request.urlopen",
        return_value=_HtmlResponse(),
    ):
        with pytest.raises(StooqBrowserDownloadRequiredError):
            get_stooq_bulk_archive(output)

    assert not output.exists()
    assert not list(tmp_path.glob("*.tmp"))


def test_extract_stooq_daily_prices_normalizes_and_reports_invalid_rows(
    tmp_path: Path,
) -> None:
    archive_path = tmp_path / "d_us_txt.zip"
    output_path = tmp_path / "daily_prices.parquet"
    _write_stooq_zip(
        archive_path,
        {
            "data/daily/us/nasdaq stocks/1/aapl.us.txt": (
                HEADER
                + "AAPL.US,D,20240102,000000,10,12,9,11,100,0\n"
                + "AAPL.US,D,20240103,000000,10,9,8,11,100,0\n"
            ),
            "data/daily/us/nyse stocks/1/brk-b.us.txt": (
                HEADER + "BRK-B.US,D,20240102,000000,20,22,19,21,200,0\n"
            ),
            "data/daily/us/nyse etfs/1/spy.us.txt": (
                HEADER + "SPY.US,D,20240102,000000,30,32,29,31,300,0\n"
            ),
            "README.txt": "ignored",
        },
    )

    summary = extract_stooq_daily_prices(
        archive_path,
        output_path,
        source_acquired_at="2026-09-03T12:00:00+00:00",
    )
    prices = pl.read_parquet(output_path).sort(["stooq_symbol", "trade_date"])

    assert summary.archive_members == 4
    assert summary.price_files == 3
    assert summary.symbols_written == 3
    assert summary.rows_written == 3
    assert summary.invalid_rows == 1
    assert summary.minimum_trade_date == "2024-01-02"
    assert prices["stooq_symbol"].to_list() == ["AAPL.US", "BRK-B.US", "SPY.US"]
    assert prices["ticker"].to_list() == ["AAPL", "BRK-B", "SPY"]
    assert prices["exchange"].to_list() == ["NASDAQ", "NYSE", "NYSE"]
    assert prices["instrument_type"].to_list() == ["STOCK", "STOCK", "ETF"]


def test_extract_stooq_daily_prices_reports_conflicting_duplicates(tmp_path: Path) -> None:
    archive_path = tmp_path / "d_us_txt.zip"
    output_path = tmp_path / "daily_prices.parquet"
    _write_stooq_zip(
        archive_path,
        {
            "data/daily/us/nasdaq stocks/1/aapl.us.txt": (
                HEADER
                + "AAPL.US,D,20240102,000000,10,12,9,11,100,0\n"
                + "AAPL.US,D,20240102,000000,10,13,9,12,100,0\n"
            ),
            "data/daily/us/nyse stocks/1/ko.us.txt": (
                HEADER + "KO.US,D,20240102,000000,20,22,19,21,200,0\n"
            ),
        },
    )

    summary = extract_stooq_daily_prices(archive_path, output_path)

    assert summary.skip_reasons == {"conflicting_duplicate_bars": 1}
    assert summary.symbols_written == 1
    assert pl.read_parquet(output_path)["stooq_symbol"].to_list() == ["KO.US"]


def test_build_stooq_security_bridge_handles_mapping_outcomes() -> None:
    securities = pl.DataFrame(
        {
            "stooq_symbol": ["AAPL.US", "BRK-B.US", "DUP.US", "SPY.US", "NONE.US"],
            "ticker": ["AAPL", "BRK-B", "DUP", "SPY", "NONE"],
            "exchange": ["NASDAQ", "NYSE", "NYSE", "NYSE", "NASDAQ"],
            "instrument_type": ["STOCK", "STOCK", "STOCK", "ETF", "STOCK"],
        }
    )
    companies = pl.DataFrame(
        {
            "cik": ["320193", "1067983", "1", "2"],
            "tickers": [
                json.dumps(["AAPL"]),
                json.dumps(["BRK-B"]),
                json.dumps(["DUP"]),
                json.dumps(["DUP"]),
            ],
            "exchanges": [
                json.dumps(["Nasdaq"]),
                json.dumps(["NYSE"]),
                json.dumps(["NYSE"]),
                json.dumps(["NYSE"]),
            ],
        }
    )

    bridge = build_stooq_security_bridge(securities, companies)
    by_symbol = {row["stooq_symbol"]: row for row in bridge.to_dicts()}

    assert by_symbol["AAPL.US"]["cik"] == "0000320193"
    assert by_symbol["AAPL.US"]["mapping_status"] == "matched_exact"
    assert by_symbol["BRK-B.US"]["cik"] == "0001067983"
    assert by_symbol["DUP.US"]["mapping_status"] == "ambiguous"
    assert by_symbol["SPY.US"]["mapping_status"] == "excluded_non_stock"
    assert by_symbol["NONE.US"]["mapping_status"] == "unmatched"


def test_add_daily_market_features_uses_complete_trading_windows() -> None:
    start = date(2024, 1, 1)
    closes = [100.0 + index for index in range(253)]
    prices = pl.DataFrame(
        {
            "stooq_symbol": ["TEST.US"] * len(closes),
            "trade_date": [start + timedelta(days=index) for index in range(len(closes))],
            "close": closes,
            "volume": [10] * len(closes),
        }
    )

    result = add_daily_market_features(prices)

    assert result["median_dollar_volume_63d"][61] is None
    assert result["median_dollar_volume_63d"][62] == pytest.approx(1310.0)
    assert result["moving_average_200d"][198] is None
    assert result["moving_average_200d"][199] == pytest.approx(sum(closes[:200]) / 200)
    assert result["momentum_12_1_price_return"][251] is None
    assert result["momentum_12_1_price_return"][252] == pytest.approx(
        closes[252 - 21] / closes[0] - 1
    )
    assert result["above_moving_average_200d"][199]


def test_align_market_features_uses_latest_price_on_or_before_filing_date() -> None:
    fundamentals = pl.DataFrame(
        {
            "cik": ["0000320193", "0000320193"],
            "company_ticker": ["AAPL", "AAPL"],
            "filing_date": [date(2024, 1, 6), date(2024, 1, 8)],
            "period_end": [date(2023, 9, 30), date(2023, 12, 31)],
            "common_shares_outstanding": [100.0, 100.0],
            "fcf_ttm": [500.0, 600.0],
        }
    )
    market = pl.DataFrame(
        {
            "cik": ["0000320193", "0000320193", "0000320193"],
            "company_ticker": ["AAPL", "AAPL", "AAPL"],
            "trade_date": [date(2024, 1, 5), date(2024, 1, 8), date(2024, 1, 9)],
            "close": [10.0, 12.0, 20.0],
            "median_dollar_volume_63d": [1_000_000.0, 1_200_000.0, 2_000_000.0],
            "moving_average_200d": [9.0, 9.5, 10.0],
            "above_moving_average_200d": [True, True, True],
            "momentum_12_1_price_return": [0.1, 0.2, 0.3],
        }
    )

    result = align_market_features_to_fundamentals(fundamentals, market)

    assert result["trade_date"].to_list() == [date(2024, 1, 5), date(2024, 1, 8)]
    assert result["market_cap"].to_list() == pytest.approx([1000.0, 1200.0])
    assert result["market_cap_shares_date"].to_list() == [
        date(2023, 9, 30),
        date(2023, 12, 31),
    ]
    assert result["fcf_yield"].to_list() == pytest.approx([0.5, 0.5])
    assert result["market_data_point_in_time_safe"].to_list() == [False, False]


def test_build_latest_market_snapshot_uses_current_price_and_latest_reported_shares() -> None:
    fundamentals = pl.DataFrame(
        {
            "cik": ["0000320193", "0000320193"],
            "company_ticker": ["AAPL", "AAPL"],
            "period_end": [date(2023, 12, 31), date(2024, 3, 31)],
            "common_shares_outstanding": [110.0, 100.0],
            "fcf_ttm": [400.0, 500.0],
        }
    )
    market = pl.DataFrame(
        {
            "cik": ["0000320193", "0000320193"],
            "company_ticker": ["AAPL", "AAPL"],
            "trade_date": [date(2024, 4, 1), date(2024, 6, 1)],
            "close": [10.0, 20.0],
            "median_dollar_volume_63d": [1_000_000.0, 2_000_000.0],
            "moving_average_200d": [9.0, 15.0],
            "above_moving_average_200d": [True, True],
            "momentum_12_1_price_return": [0.1, 0.2],
        }
    )

    result = build_latest_market_snapshot(fundamentals, market)

    assert result["trade_date"].to_list() == [date(2024, 6, 1)]
    assert result["market_cap"].to_list() == [2000.0]
    assert result["market_cap_shares_date"].to_list() == [date(2024, 3, 31)]
    assert result["fcf_yield"].to_list() == [0.25]
