from __future__ import annotations

import json
import zipfile
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path

import polars as pl
import pytest
from polars.testing import assert_frame_equal

from stock_analysis.market_data.add_daily_market_features import add_daily_market_features
from stock_analysis.market_data.align_market_features_to_fundamentals import (
    align_market_features_to_fundamentals,
)
from stock_analysis.market_data.build_stooq_security_bridge import build_stooq_security_bridge
from stock_analysis.market_data.build_latest_market_snapshot import build_latest_market_snapshot
from stock_analysis.market_data.build_company_daily_prices import build_company_daily_prices
from stock_analysis.market_data.build_company_daily_prices import filter_company_daily_prices
from stock_analysis.market_data.build_daily_prices import build_daily_prices
from stock_analysis.market_data.select_daily_price_series import select_daily_price_series
from stock_analysis.market_data.select_preferred_market_prices import select_preferred_market_prices
from stock_analysis.market_data.refresh_preferred_market_models import refresh_preferred_market_models
from stock_analysis.market_data.extract_stooq_daily_prices import extract_stooq_daily_prices


HEADER = "<TICKER>,<PER>,<DATE>,<TIME>,<OPEN>,<HIGH>,<LOW>,<CLOSE>,<VOL>,<OPENINT>\n"


def _write_stooq_zip(path: Path, members: dict[str, str]) -> None:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in members.items():
            archive.writestr(name, content)


def test_extract_stooq_daily_prices_normalizes_us_daily_members(tmp_path: Path) -> None:
    archive_path = tmp_path / "d_us_txt.zip"
    output_path = tmp_path / "market_data" / "daily_prices.parquet"
    _write_stooq_zip(
        archive_path,
        {
            "data/daily/us/nasdaq stocks/1/aapl.us.txt": (
                HEADER
                + "AAPL.US,D,20240102,000000,10,12,9,11,100,0\n"
                + "AAPL.US,D,20240103,000000,11,13,10,12,110,0\n"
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

    assert extract_stooq_daily_prices(archive_path, output_path) == output_path

    prices = pl.read_parquet(output_path).sort(["stooq_symbol", "trade_date"])
    assert prices.height == 4
    assert prices["stooq_symbol"].to_list() == ["AAPL.US", "AAPL.US", "BRK-B.US", "SPY.US"]
    assert prices["ticker"].to_list() == ["AAPL", "AAPL", "BRK-B", "SPY"]
    assert prices["exchange"].to_list() == ["NASDAQ", "NASDAQ", "NYSE", "NYSE"]
    assert prices["instrument_type"].to_list() == ["STOCK", "STOCK", "STOCK", "ETF"]
    assert prices["trade_date"].min() == date(2024, 1, 2)
    assert prices["close"].to_list() == [11.0, 12.0, 21.0, 31.0]
    assert prices.schema["trade_date"] == pl.Date
    assert prices["source"].unique().to_list() == ["stooq"]
    assert prices["adjustment"].unique().to_list() == ["unknown"]
    assert prices["is_adjusted"].null_count() == 4


def test_extract_stooq_daily_prices_keeps_only_daily_bars(tmp_path: Path) -> None:
    archive_path = tmp_path / "d_us_txt.zip"
    output_path = tmp_path / "daily_prices.parquet"
    _write_stooq_zip(
        archive_path,
        {
            "data/daily/us/nasdaq stocks/1/aapl.us.txt": (
                HEADER
                + "AAPL.US,D,20240102,000000,10,12,9,11,100,0\n"
                + "AAPL.US,W,20240105,000000,10,13,9,12,500,0\n"
            ),
            "data/daily/us/nyse stocks/1/empty.us.txt": "",
        },
    )

    extract_stooq_daily_prices(archive_path, output_path)

    prices = pl.read_parquet(output_path)
    assert prices["trade_date"].to_list() == [date(2024, 1, 2)]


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
            "ticker": ["TEST"] * len(closes),
            "source": ["stooq"] * len(closes),
            "adjustment": ["unknown"] * len(closes),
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


def test_unified_daily_prices_preserves_observations_and_isolates_windows(tmp_path: Path) -> None:
    rows = []
    for ticker, instrument_type in [("AAA", "STOCK"), ("AAB", "STOCK"), ("IVV", "ETF"), ("NONE", "STOCK")]:
        for source, adjustment, close in [("stooq", "unknown", 10.0), ("alpaca", "raw", 100.0), ("alpaca", "all", 20.0)]:
            for offset in range(253):
                rows.append({
                    "ticker": ticker, "trade_date": date(2024, 1, 1) + timedelta(days=offset),
                    "source": source, "adjustment": adjustment,
                    "open": close, "high": close, "low": close, "close": close, "volume": 10.0,
                    "exchange": "NYSE", "instrument_type": instrument_type,
                })
    companies = pl.DataFrame({"cik": ["1"], "tickers": ['["AAA", "AAB"]'], "exchanges": ['["NYSE", "NYSE"]']})
    bars = pl.DataFrame(rows).with_columns(pl.col("trade_date").cast(pl.String))
    unified = add_daily_market_features(build_daily_prices(bars, companies))
    assert unified.height == bars.height
    assert unified.schema["trade_date"] == pl.Date
    assert unified.filter(pl.col("ticker") == "IVV")["cik"].null_count() == 759
    assert unified.filter(pl.col("ticker") == "NONE")["mapping_status"].unique().to_list() == ["unmatched"]
    assert unified.filter(pl.col("ticker") == "AAB")["cik"].unique().to_list() == ["0000000001"]
    assert not unified.filter(pl.col("ticker") != "AAA")["is_primary_series"].any()
    assert unified.filter(pl.col("ticker") == "AAA")["is_primary_series"].all()
    assert unified.filter(pl.col("source") == "stooq")["is_adjusted"].null_count() == 1012
    for source, adjustment, expected in [("stooq", "unknown", 10.0), ("alpaca", "raw", 100.0), ("alpaca", "all", 20.0)]:
        selected = select_daily_price_series(unified, source, adjustment)
        company = filter_company_daily_prices(selected)
        assert company.height == 253
        assert company["moving_average_200d"][198] is None
        assert company["moving_average_200d"][199] == expected
        assert company["median_dollar_volume_63d"][62] == expected * 10
        assert company["momentum_12_1_price_return"][252] == 0.0
    with pytest.raises(ValueError, match="select one source"):
        filter_company_daily_prices(unified)
    with pytest.raises(ValueError, match="No daily prices"):
        select_daily_price_series(unified, "stooq", "raw")
    path = tmp_path / "daily_prices.parquet"
    unified.write_parquet(path)
    assert pl.read_parquet(path).equals(unified)


def test_build_daily_prices_unknown_classification_and_explicit_reference() -> None:
    bars = pl.DataFrame({
        "ticker": ["AAA", "IVV"], "trade_date": [date(2024, 1, 2)] * 2,
        "source": ["alpaca"] * 2, "adjustment": ["raw"] * 2,
        "open": [10.0] * 2, "high": [10.0] * 2, "low": [10.0] * 2,
        "close": [10.0] * 2, "volume": [10.0] * 2,
    })
    companies = pl.DataFrame({"cik": ["1"], "tickers": ['["AAA"]'], "exchanges": ['["NYSE"]']})
    unknown = build_daily_prices(bars, companies)
    assert unknown["instrument_type"].to_list() == ["UNKNOWN", "UNKNOWN"]
    assert unknown["cik"].null_count() == 2
    securities = pl.DataFrame({"ticker": ["AAA", "IVV"], "instrument_type": ["STOCK", "ETF"], "exchange": ["NYSE"] * 2})
    result = build_daily_prices(bars, companies, securities)
    assert result["cik"].to_list() == ["0000000001", None]
    assert result["is_primary_series"].to_list() == [True, False]
    assert_frame_equal(build_daily_prices(unknown, companies, securities), result, check_column_order=False)
    with pytest.raises(ValueError, match="duplicate"):
        build_daily_prices(pl.concat([bars, bars]), companies)
    with pytest.raises(ValueError, match="duplicate"):
        select_daily_price_series(pl.concat([result, result]), "alpaca", "raw")
    with pytest.raises(ValueError, match="missing required"):
        filter_company_daily_prices(result.drop("is_primary_series"))


def test_series_selection_does_not_fill_missing_dates_from_other_provider() -> None:
    prices = pl.DataFrame({
        "ticker": ["AAA", "AAA"], "trade_date": [date(2024, 1, 2), date(2024, 1, 3)],
        "source": ["stooq", "alpaca"], "adjustment": ["unknown", "raw"],
    })
    assert select_daily_price_series(prices, "stooq", "unknown")["trade_date"].to_list() == [date(2024, 1, 2)]


def test_preferred_prices_use_sip_after_boundary_and_adjusted_technical_values() -> None:
    def row(ticker, day, source, adjustment, close, *, cik=None, momentum=0.1):
        return {
            "cik": cik, "ticker": ticker, "trade_date": date(2024, 1, day),
            "source": source, "adjustment": adjustment,
            "is_adjusted": None if adjustment == "unknown" else adjustment == "all",
            "instrument_type": "STOCK", "is_primary_series": True,
            "open": close, "high": close, "low": close, "close": close, "volume": 100.0,
            "dollar_volume": close * 100, "median_dollar_volume_63d": close * 100,
            "moving_average_200d": close, "above_moving_average_200d": True,
            "momentum_12_1_price_return": momentum,
        }

    stooq = pl.DataFrame([
        *[row("BRK-B", d, "stooq", "unknown", 10.0, cik="1") for d in (1, 2, 3, 4)],
        row("BBB", 1, "stooq", "unknown", 20.0, cik="2"),
        row("CCC", 1, "stooq", "unknown", 30.0, cik="3"),
    ])
    sip = pl.DataFrame([
        *[row("BRK.B", d, "alpaca_sip", "raw", 40.0, momentum=0.9) for d in (2, 4)],
        *[row("BRK.B", d, "alpaca_sip", "all", 35.0, momentum=0.2) for d in (2, 4)],
        row("BBB", 2, "alpaca_sip", "raw", 50.0),
        row("BBB", 2, "alpaca_sip", "all", -1.0),
    ]).drop("cik")
    primary = stooq.select("ticker", "cik").unique()
    result = select_preferred_market_prices(stooq.lazy(), sip.lazy(), primary).collect()
    brk = result.filter(pl.col("cik") == "1").sort("trade_date")
    assert brk["trade_date"].to_list() == [date(2024, 1, 1), date(2024, 1, 2), date(2024, 1, 4)]
    assert brk["source"].to_list() == ["stooq", "alpaca_sip", "alpaca_sip"]
    assert brk["close"].to_list() == [10.0, 40.0, 40.0]
    assert brk["momentum_12_1_price_return"].to_list() == [0.1, 0.2, 0.2]
    assert brk["technical_adjustment"].to_list() == ["unknown", "all", "all"]
    bbb = result.filter((pl.col("cik") == "2") & (pl.col("source") == "alpaca_sip"))
    assert bbb["close"].item() == 50.0
    assert bbb["momentum_12_1_price_return"].item() is None
    assert bbb["technical_adjustment"].item() is None
    assert result.filter(pl.col("cik") == "3")["source"].to_list() == ["stooq"]


def test_latest_snapshot_flags_prices_older_than_market_reference() -> None:
    fundamentals = pl.DataFrame({
        "cik": ["1", "2", "3"], "period_end": [date(2023, 12, 31)] * 3,
        "common_shares_outstanding": [100.0] * 3, "fcf_ttm": [50.0] * 3,
    })
    market = pl.DataFrame({
        "cik": ["1", "2"], "trade_date": [date(2024, 1, 5), date(2024, 1, 4)],
        "close": [10.0, 11.0], "median_dollar_volume_63d": [1.0, 1.0],
        "moving_average_200d": [9.0, 9.0], "above_moving_average_200d": [True, True],
        "momentum_12_1_price_return": [0.1, 0.1],
        "source": ["alpaca_sip", "stooq"], "adjustment": ["raw", "unknown"],
    })
    result = build_latest_market_snapshot(
        fundamentals, market, allow_mixed_series=True, reference_date=date(2024, 1, 5)
    ).sort("cik")
    assert result["market_data_is_stale"].to_list() == [False, True, None]
    assert result["market_data_reference_date"].to_list() == [date(2024, 1, 5)] * 3
    with pytest.raises(ValueError, match="select one source"):
        build_latest_market_snapshot(fundamentals, market)


def test_refresh_preferred_market_models_rebuilds_local_outputs(tmp_path: Path) -> None:
    modelled = tmp_path / "data/modelled"
    market_dir = modelled / "market_data"
    market_dir.mkdir(parents=True)
    companies = pl.DataFrame({
        "cik": ["0000000001", "0000000002"],
        "tickers": ["AAA", "BBB"], "exchanges": ["NYSE", "NYSE"],
    })
    bars = pl.DataFrame([
        {
            "ticker": ticker, "trade_date": date(2024, 1, 1), "source": "stooq",
            "adjustment": "unknown", "instrument_type": "STOCK", "exchange": "NYSE",
            "open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0, "volume": 100.0,
        }
        for ticker in ("AAA", "BBB")
    ])
    canonical = add_daily_market_features(build_daily_prices(bars, companies))
    canonical.write_parquet(market_dir / "daily_prices.parquet")
    for folder in ("quality_features", "basics"):
        (modelled / folder).mkdir()
    quality = pl.DataFrame({
        "cik": ["0000000001", "0000000002"],
        "period_end": [date(2023, 12, 31)] * 2,
        "filing_date": [date(2024, 1, 3)] * 2, "fcf_ttm": [50.0] * 2,
    })
    quality.write_parquet(modelled / "quality_features/bulk_features.parquet")
    quality.select("cik", "period_end").with_columns(
        pl.lit(100.0).alias("common_shares_outstanding")
    ).write_parquet(modelled / "basics/bulk_company_basics.parquet")
    sip_dir = tmp_path / "data/raw/alpaca_sip/test"
    sip_dir.mkdir(parents=True)
    for basis in ("raw", "all"):
        pl.DataFrame({
            "ticker": ["AAA", "AAA", "ZZZ"], "trade_date": [date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)],
            "source": ["alpaca_sip"] * 3, "adjustment": [basis] * 3,
            "is_adjusted": [basis == "all"] * 3, "open": [20.0] * 3,
            "high": [20.0] * 3, "low": [20.0] * 3, "close": [20.0] * 3,
            "volume": [100.0] * 3,
        }).write_parquet(sip_dir / f"00000_{basis}.parquet")
    (sip_dir / "validation.json").write_text(json.dumps({
        "end": "2024-01-03", "basis_summary_mismatch_count": 0,
        "bases": {"raw": {"batch_files": 1}, "all": {"batch_files": 1}},
    }))
    summary = refresh_preferred_market_models(tmp_path)
    prices = pl.read_parquet(market_dir / "selected_company_prices.parquet")
    assert prices.filter(pl.col("cik") == "0000000001").sort("trade_date")["source"].to_list() == [
        "stooq", "alpaca_sip", "alpaca_sip"
    ]
    latest = pl.read_parquet(modelled / "market_features/latest.parquet").sort("cik")
    assert latest["market_cap"].to_list() == [2000.0, 1000.0]
    assert latest["market_data_is_stale"].to_list() == [True, True]
    assert summary["reference_date"] == "2024-01-04"
    original = (market_dir / "selected_company_prices.parquet").read_bytes()
    raw_path = sip_dir / "00000_raw.parquet"
    pl.read_parquet(raw_path).with_columns(pl.lit(-1.0).alias("close")).write_parquet(raw_path)
    with pytest.raises(ValueError, match="invalid raw closes"):
        refresh_preferred_market_models(tmp_path)
    assert (market_dir / "selected_company_prices.parquet").read_bytes() == original


def test_refresh_notebook_publishes_only_canonical_daily_table(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import stock_analysis.market_data.alpaca_daily_bars as alpaca

    notebook_path = Path(__file__).resolve().parents[1] / "notebooks" / "refresh_stooq_market_data.ipynb"
    notebook = json.loads(notebook_path.read_text())
    namespace = {}
    monkeypatch.chdir(tmp_path)
    exec("".join(notebook["cells"][1]["source"]), namespace)
    assert namespace["run_alpaca_acquisition"] is False

    def forbidden_fetch(*args: object, **kwargs: object) -> pl.DataFrame:
        raise AssertionError("network acquisition must remain disabled")

    monkeypatch.setattr(alpaca, "fetch_alpaca_daily_bars", forbidden_fetch)
    archive_path = namespace["raw_archive_path"]
    archive_path.parent.mkdir(parents=True)
    _write_stooq_zip(archive_path, {
        "data/daily/us/nyse stocks/1/aaa.us.txt": HEADER + "AAA.US,D,20240102,000000,10,12,9,11,100,0\n",
        "data/daily/us/nyse etfs/1/ivv.us.txt": HEADER + "IVV.US,D,20240102,000000,20,22,19,21,100,0\n",
    })
    companies = pl.DataFrame({"cik": ["0000000001"], "tickers": ['["AAA"]'], "exchanges": ['["NYSE"]']})
    basics = pl.DataFrame({"cik": ["0000000001"], "period_end": [date(2023, 12, 31)], "common_shares_outstanding": [100.0]})
    quality = basics.select("cik", "period_end").with_columns(
        pl.lit(date(2024, 1, 3)).alias("filing_date"), pl.lit(50.0).alias("fcf_ttm")
    )
    for name, frame in [("companies_path", companies), ("basics_path", basics), ("quality_features_path", quality)]:
        namespace[name].parent.mkdir(parents=True, exist_ok=True)
        frame.write_parquet(namespace[name])
    for cell in notebook["cells"][2:]:
        exec("".join(cell["source"]), namespace)
    first = pl.read_parquet(namespace["daily_prices_path"])
    assert first.height == 2
    assert first["instrument_type"].to_list() == ["STOCK", "ETF"]
    assert set(first.columns) >= {"dollar_volume", "moving_average_200d", "adjustment", "is_primary_series"}
    assert {path.name for path in namespace["daily_prices_path"].parent.iterdir()} == {
        "daily_prices.parquet", "selected_company_prices.parquet"
    }
    assert pl.read_parquet(namespace["latest_market_path"])["market_cap"].to_list() == [1100.0]
    assert pl.read_parquet(namespace["market_features_path"])["adjustment"].to_list() == ["unknown"]
    alternative = first.with_columns(pl.lit("alpaca_iex").alias("source"), pl.lit("raw").alias("adjustment"), pl.lit(False).alias("is_adjusted"))
    pl.concat([first, alternative]).write_parquet(namespace["daily_prices_path"])
    for cell in notebook["cells"][2:]:
        exec("".join(cell["source"]), namespace)
    second = pl.read_parquet(namespace["daily_prices_path"])
    assert second.height == 4
    assert_frame_equal(select_daily_price_series(second, "stooq", "unknown"), first, check_column_order=False)
    assert select_daily_price_series(second, "alpaca_iex", "raw").height == 2

    requests = []

    def fake_fetch(ticker: str, start_date: str, end_date: str, **kwargs: object) -> pl.DataFrame:
        requests.append((ticker, start_date, end_date, kwargs["adjusted"], kwargs["feed"]))
        return alpaca.normalize_alpaca_daily_bars(
            {"symbol": ticker, "bars": [{"t": "2024-01-02T00:00:00Z", "o": 20.0, "h": 22.0, "l": 19.0, "c": 21.0, "v": 100.0}]},
            source=str(kwargs["source"]), is_adjusted=bool(kwargs["adjusted"]),
        )

    namespace["run_alpaca_acquisition"] = True
    monkeypatch.setattr(alpaca, "fetch_alpaca_daily_bars", fake_fetch)
    for cell in notebook["cells"][2:]:
        exec("".join(cell["source"]), namespace)
    optional = pl.read_parquet(namespace["daily_prices_path"])
    assert {request[3] for request in requests} == {False, True}
    assert {request[4] for request in requests} == {"iex"}
    assert select_daily_price_series(optional, "alpaca_iex", "all")["ticker"].to_list() == ["IVV", "MSFT"]
    assert select_daily_price_series(optional, "stooq", "unknown").height == 2


def test_build_company_daily_prices_prefers_primary_ticker_then_liquidity() -> None:
    market = pl.DataFrame(
        {
            "stooq_symbol": ["AAA.US", "AAB.US", "BBB.US", "BBC.US"],
            "ticker": ["AAA", "AAB", "BBB", "BBC"],
            "instrument_type": ["STOCK"] * 4,
            "cik": ["0000000001", "0000000001", "0000000002", "0000000002"],
            "mapping_status": ["matched_exact"] * 4,
            "trade_date": [date(2024, 1, 2)] * 4,
            "dollar_volume": [10.0, 100.0, 20.0, 30.0],
            "close": [1.0, 2.0, 3.0, 4.0],
        }
    )
    companies = pl.DataFrame(
        {
            "cik": ["1", "2"],
            "tickers": [json.dumps(["AAA", "AAB"]), json.dumps(["MISSING"])],
        }
    )

    result = build_company_daily_prices(market, companies).sort("cik")

    assert result["stooq_symbol"].to_list() == ["AAA.US", "BBC.US"]
    assert result["primary_selection_reason"].to_list() == [
        "company_primary_ticker",
        "highest_trailing_252d_dollar_volume",
    ]


def test_build_company_daily_prices_matches_primary_ticker_punctuation() -> None:
    market = pl.DataFrame(
        {
            "stooq_symbol": ["BRK-B.US", "BRK-A.US"],
            "ticker": ["BRK-B", "BRK-A"],
            "instrument_type": ["STOCK", "STOCK"],
            "cik": ["0001067983", "0001067983"],
            "mapping_status": ["matched_exact", "matched_exact"],
            "trade_date": [date(2024, 1, 2), date(2024, 1, 2)],
            "dollar_volume": [10.0, 100.0],
        }
    )
    companies = pl.DataFrame(
        {"cik": ["1067983"], "tickers": [json.dumps(["BRK.B", "BRK.A"])]}
    )

    result = build_company_daily_prices(market, companies)

    assert result["stooq_symbol"].to_list() == ["BRK-B.US"]
    assert result["primary_selection_reason"].to_list() == ["company_primary_ticker"]


def test_build_company_daily_prices_uses_lexical_symbol_for_liquidity_tie() -> None:
    market = pl.DataFrame(
        {
            "stooq_symbol": ["ZZZ.US", "AAA.US"],
            "ticker": ["ZZZ", "AAA"],
            "instrument_type": ["STOCK", "STOCK"],
            "cik": ["0000000001", "0000000001"],
            "mapping_status": ["matched_exact", "matched_exact"],
            "trade_date": [date(2024, 1, 2), date(2024, 1, 2)],
            "dollar_volume": [100.0, 100.0],
        }
    )
    companies = pl.DataFrame({"cik": ["1"], "tickers": [json.dumps(["MISSING"])]})

    result = build_company_daily_prices(market, companies)

    assert result["stooq_symbol"].to_list() == ["AAA.US"]


def test_build_company_daily_prices_rejects_duplicate_company_dates() -> None:
    market = pl.DataFrame(
        {
            "stooq_symbol": ["AAA.US", "AAA.US"],
            "ticker": ["AAA", "AAA"],
            "instrument_type": ["STOCK", "STOCK"],
            "cik": ["0000000001", "0000000001"],
            "mapping_status": ["matched_exact", "matched_exact"],
            "trade_date": [date(2024, 1, 2), date(2024, 1, 2)],
            "dollar_volume": [100.0, 100.0],
        }
    )
    companies = pl.DataFrame({"cik": ["1"], "tickers": [json.dumps(["AAA"])]})

    with pytest.raises(ValueError, match=r"duplicate \(cik, trade_date\)"):
        build_company_daily_prices(market, companies)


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


def test_align_market_features_does_not_require_matching_company_ticker() -> None:
    fundamentals = pl.DataFrame(
        {
            "cik": ["0000000001"],
            "company_ticker": ["SECONDARY"],
            "filing_date": [date(2024, 1, 3)],
            "period_end": [date(2023, 12, 31)],
            "common_shares_outstanding": [100.0],
        }
    )
    market = pl.DataFrame(
        {
            "cik": ["0000000001"],
            "company_ticker": ["PRIMARY"],
            "trade_date": [date(2024, 1, 2)],
            "close": [10.0],
            "median_dollar_volume_63d": [1_000_000.0],
            "moving_average_200d": [9.0],
            "above_moving_average_200d": [True],
            "momentum_12_1_price_return": [0.1],
        }
    )

    result = align_market_features_to_fundamentals(fundamentals, market)

    assert result["close"].to_list() == [10.0]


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
