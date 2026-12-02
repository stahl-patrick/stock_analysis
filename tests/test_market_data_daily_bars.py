from __future__ import annotations

import json
from datetime import date, datetime
from email.message import Message
from typing import Any, Self
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

import polars as pl
import pytest
from polars.testing import assert_frame_equal

import stock_analysis.market_data.alpaca_daily_bars as alpaca
from stock_analysis.market_data.alpaca_daily_bars import (
    backfill_alpaca_daily_bars,
    fetch_alpaca_daily_bars,
    get_latest_trade_date,
    normalize_alpaca_daily_bars,
)
from stock_analysis.market_data.extract_stooq_daily_prices import (
    normalize_stooq_daily_bars,
)
from stock_analysis.market_data.select_daily_price_series import select_daily_price_series


def test_snyr_exclusion_is_stooq_only_and_preserves_input() -> None:
    prices = pl.DataFrame({
        "ticker": ["SNYR", "AAA", "SNYR"],
        "trade_date": [date(2025, 9, 12)] * 3,
        "source": ["stooq", "stooq", "alpaca_iex"],
        "adjustment": ["unknown", "unknown", "raw"],
    })
    assert select_daily_price_series(prices, "stooq", "unknown")["ticker"].to_list() == ["AAA"]
    assert select_daily_price_series(prices, "alpaca_iex", "raw")["ticker"].to_list() == ["SNYR"]
    assert prices.height == 3


@pytest.fixture(autouse=True)
def block_live_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    def blocked(*args: Any, **kwargs: Any) -> None:
        pytest.fail("A test attempted a live Alpaca request")

    monkeypatch.setattr(alpaca, "urlopen", blocked)
    monkeypatch.setattr(alpaca, "_get_alpaca_credentials", lambda: ("test-key", "test-secret"))


def _payload(ticker: str = "AAPL", day: str = "2024-01-02") -> dict[str, Any]:
    return {
        "symbol": ticker, "t": f"{day}T05:00:00Z",
        "o": 10, "h": 12, "l": 9, "c": 11, "v": 100,
    }


def _bars(
    ticker: str = "AAPL", day: str = "2024-01-02", *,
    adjusted: bool = True, source: str = "alpaca",
) -> pl.DataFrame:
    return normalize_alpaca_daily_bars(_payload(ticker, day), source=source, is_adjusted=adjusted)


class _Response:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> bool:
        return False

    def read(self) -> bytes:
        return json.dumps(self.payload).encode()


def test_normalize_alpaca_daily_bars_adds_source_and_adjustment_metadata() -> None:
    raw_bars = [
        {
            "symbol": "aapl",
            "t": "2024-01-02T00:00:00Z",
            "o": 100.0,
            "h": 110.0,
            "l": 95.0,
            "c": 108.5,
            "v": 1200,
        },
        {
            "symbol": "msft",
            "t": "2024-01-02T00:00:00Z",
            "o": 200.0,
            "h": 205.0,
            "l": 198.0,
            "c": 203.0,
            "v": 950,
        },
    ]

    result = normalize_alpaca_daily_bars(raw_bars, source="alpaca", is_adjusted=False)

    assert result.columns == [
        "ticker",
        "trade_date",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "source",
        "adjustment",
        "is_adjusted",
    ]
    assert set(result["ticker"].to_list()) == {"AAPL", "MSFT"}
    assert result["trade_date"].to_list() == [date(2024, 1, 2)] * 2
    assert result.schema["trade_date"] == pl.Date
    assert result["adjustment"].to_list() == ["raw", "raw"]
    assert set(result["source"].unique().to_list()) == {"alpaca"}
    assert set(result["is_adjusted"].unique().to_list()) == {False}


def test_normalize_alpaca_daily_bars_accepts_nested_response_payload() -> None:
    raw_payload = {
        "bars": [
            {
                "t": "2024-01-04T00:00:00Z",
                "o": 50.0,
                "h": 52.0,
                "l": 49.0,
                "c": 51.5,
                "v": 700,
            }
        ],
        "symbol": "nvda",
    }

    result = normalize_alpaca_daily_bars(raw_payload, source="alpaca", is_adjusted=True)

    assert result["ticker"].to_list() == ["NVDA"]
    assert result["trade_date"].to_list() == [date(2024, 1, 4)]
    assert result["adjustment"].to_list() == ["all"]
    assert result["is_adjusted"].to_list() == [True]
    assert result["source"].to_list() == ["alpaca"]
    assert result["close"].to_list() == [51.5]
    assert isinstance(result, pl.DataFrame)


def test_normalize_stooq_daily_bars_uses_provider_neutral_contract() -> None:
    source = pl.DataFrame(
        {
            "stooq_symbol": ["AAPL.US", "MSFT.US"],
            "ticker": ["AAPL", "MSFT"],
            "trade_date": ["2024-01-02", "2024-01-03"],
            "open": [100.0, 200.0],
            "high": [110.0, 210.0],
            "low": [95.0, 195.0],
            "close": [108.5, 205.0],
            "volume": [1200.0, 850.0],
        }
    )

    result = normalize_stooq_daily_bars(source)

    assert set(result.columns) == {
        "stooq_symbol",
        "ticker",
        "trade_date",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "source",
        "adjustment",
        "is_adjusted",
    }
    assert result["ticker"].to_list() == ["AAPL", "MSFT"]
    assert result["source"].to_list() == ["stooq", "stooq"]
    assert result["adjustment"].to_list() == ["unknown", "unknown"]
    assert result["is_adjusted"].to_list() == [None, None]
    assert result.schema["trade_date"] == pl.Date
    assert result["close"].to_list() == [108.5, 205.0]


def test_fetch_alpaca_daily_bars_normalizes_api_response(monkeypatch) -> None:
    class DummyResponse:
        def __init__(self, payload: dict) -> None:
            self.payload = payload

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def read(self):
            import json

            return json.dumps(self.payload).encode()

    def fake_urlopen(request, *args, **kwargs):
        return DummyResponse({
            "bars": [
                {
                    "t": "2024-01-02T00:00:00Z",
                    "o": 1.0,
                    "h": 2.0,
                    "l": 0.5,
                    "c": 1.5,
                    "v": 800,
                }
            ]
        })

    monkeypatch.setattr("stock_analysis.market_data.alpaca_daily_bars.urlopen", fake_urlopen)
    monkeypatch.setattr(
        "stock_analysis.market_data.alpaca_daily_bars._get_alpaca_credentials",
        lambda: ("key", "secret"),
    )

    result = fetch_alpaca_daily_bars(["AAPL"], "2024-01-01", "2024-01-03", adjusted=True)

    assert result["ticker"].to_list() == ["AAPL"]
    assert result["source"].to_list() == ["alpaca"]
    assert result["is_adjusted"].to_list() == [True]
    assert result["close"].to_list() == [1.5]


def test_backfill_alpaca_daily_bars_appends_new_rows_without_duplicates() -> None:
    existing = pl.DataFrame(
        {
            "ticker": ["AAPL"],
            "trade_date": ["2024-01-01"],
            "open": [10.0],
            "high": [11.0],
            "low": [9.0],
            "close": [10.5],
            "volume": [250.0],
            "source": ["stooq"],
            "is_adjusted": [False],
        }
    )

    new_rows = pl.DataFrame(
        {
            "ticker": ["AAPL", "AAPL"],
            "trade_date": ["2024-01-02", "2024-01-03"],
            "open": [11.0, 12.0],
            "high": [12.0, 13.0],
            "low": [10.5, 11.5],
            "close": [11.5, 12.5],
            "volume": [500.0, 600.0],
            "source": ["alpaca", "alpaca"],
            "is_adjusted": [True, True],
        }
    )

    result = backfill_alpaca_daily_bars(existing, tickers=["AAPL"], start_date="2024-01-02", end_date="2024-01-03", new_rows=new_rows)

    assert result["trade_date"].to_list() == [date(2024, 1, day) for day in (1, 2, 3)]
    assert result["source"].to_list() == ["stooq", "alpaca", "alpaca"]
    assert result["close"].to_list() == [10.5, 11.5, 12.5]


def test_get_latest_trade_date_uses_latest_persisted_row() -> None:
    rows = pl.DataFrame(
        {
            "ticker": ["AAPL", "AAPL", "MSFT"],
            "trade_date": ["2024-01-01", "2024-01-03", "2024-01-02"],
            "source": ["stooq", "alpaca", "stooq"],
            "is_adjusted": [False, True, False],
        }
    )

    assert get_latest_trade_date(rows, tickers=["AAPL"]) == "2024-01-03"
    assert get_latest_trade_date(rows, tickers=["MSFT"]) == "2024-01-02"


def test_backfill_preserves_metadata_and_distinct_observations() -> None:
    payload = {
        "symbol": "AAPL", "t": "2024-01-02T05:00:00Z",
        "o": 10, "h": 12, "l": 9, "c": 11, "v": 100,
    }
    existing = normalize_alpaca_daily_bars(
        payload, source="alpaca", is_adjusted=False,
    ).with_columns(pl.lit("0000320193").alias("cik"))
    adjusted = normalize_alpaca_daily_bars(
        payload, source="alpaca", is_adjusted=True,
    )

    result = backfill_alpaca_daily_bars(existing, new_rows=adjusted)

    assert result.height == 2
    assert result.schema["trade_date"] == pl.Date
    assert set(result["adjustment"]) == {"raw", "all"}
    assert result.filter(pl.col("adjustment") == "raw")["cik"].item() == "0000320193"
    assert result["trade_date"].to_list() == [date(2024, 1, 2)] * 2


def test_upsert_preserves_extra_columns_on_overlap_and_is_idempotent() -> None:
    existing = _bars().with_columns(
        pl.lit("0000320193").alias("cik"),
        pl.lit("STOCK").alias("instrument_type"),
        pl.lit(True).alias("is_primary_series"),
    )
    incoming = pl.concat([_bars(), _bars(day="2024-01-03")]).with_columns(
        pl.lit(11.5).alias("close"), pl.lit("verified").alias("quality"),
    )
    result = backfill_alpaca_daily_bars(existing, new_rows=incoming)
    assert result["close"].to_list() == [11.5, 11.5]
    assert result["cik"].to_list() == ["0000320193", None]
    assert result["instrument_type"].to_list() == ["STOCK", None]
    assert result["is_primary_series"].to_list() == [True, None]
    assert result["quality"].to_list() == ["verified", "verified"]
    assert_frame_equal(result, backfill_alpaca_daily_bars(result, new_rows=incoming))


def test_upsert_keeps_provider_and_adjustment_observations_separate() -> None:
    existing = pl.concat([_bars(adjusted=False), _bars(source="other"), _bars()])
    incoming = _bars().with_columns(pl.lit(12.0).alias("close"))
    result = backfill_alpaca_daily_bars(existing, new_rows=incoming)
    assert result.height == 3
    assert result.filter(pl.col("adjustment") == "raw")["close"].item() == 11
    assert result.filter(pl.col("source") == "other")["close"].item() == 11
    assert result.filter((pl.col("source") == "alpaca") & (pl.col("adjustment") == "all"))["close"].item() == 12


@pytest.mark.parametrize("flag, expected", [(False, "raw"), (True, "all"), (None, None)])
def test_legacy_adjustment_inference_requires_explicit_boolean(
    flag: bool | None, expected: str | None,
) -> None:
    existing = _bars().drop("adjustment").with_columns(
        pl.lit(flag, dtype=pl.Boolean).alias("is_adjusted"),
    )
    result = backfill_alpaca_daily_bars(existing, new_rows=pl.DataFrame())
    assert result["adjustment"].item() == expected
    assert result["is_adjusted"].item() == flag


@pytest.mark.parametrize("label", ["split", "unknown", None])
def test_explicit_adjustment_is_not_overwritten_by_legacy_boolean(label: str | None) -> None:
    existing = _bars().with_columns(pl.lit(label, dtype=pl.String).alias("adjustment"))
    result = backfill_alpaca_daily_bars(existing, new_rows=pl.DataFrame())
    assert result["adjustment"].item() == label


def test_missing_adjustment_metadata_is_not_assumed_raw() -> None:
    existing = _bars().drop("adjustment", "is_adjusted")
    result = backfill_alpaca_daily_bars(existing, new_rows=_bars(adjusted=False))
    assert result.height == 2
    unknown = result.filter(pl.col("adjustment").is_null())
    assert unknown["is_adjusted"].item() is None


def test_backfill_watermarks_are_independent_by_ticker_provider_and_adjustment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    existing = pl.concat([
        _bars(day="2024-01-05"), _bars("MSFT", "2024-01-02"),
        _bars("MSFT", "2024-01-09", adjusted=False),
        _bars("MSFT", "2024-01-10", source="other"),
    ])
    calls: list[tuple[str, str, str, dict[str, Any]]] = []

    def fetch(tickers: str, start_date: str, end_date: str, **kwargs: Any) -> pl.DataFrame:
        calls.append((tickers, start_date, end_date, kwargs))
        return _bars(tickers, start_date)

    monkeypatch.setattr(alpaca, "fetch_alpaca_daily_bars", fetch)
    result = backfill_alpaca_daily_bars(
        existing, tickers=[" aapl ", "msft", "AAPL"], end_date="2024-01-12",
        feed="sip", timeout=7, max_retries=1, min_request_interval=0.25,
    )
    assert [(ticker, start, end) for ticker, start, end, _ in calls] == [
        ("AAPL", "2024-01-05", "2024-01-12"), ("MSFT", "2024-01-02", "2024-01-12"),
    ]
    assert all(options == {"adjusted": True, "source": "alpaca", "feed": "sip", "timeout": 7, "max_retries": 1, "min_request_interval": 0.25} for *_, options in calls)
    assert_frame_equal(result, existing.sort(["ticker", "trade_date", "source", "adjustment"]))


@pytest.mark.parametrize("history", ["empty", "other_source", "raw", "unknown", "missing_ticker"])
def test_missing_matching_history_requires_explicit_start_before_any_request(history: str) -> None:
    existing = {
        "empty": pl.DataFrame(), "other_source": _bars(source="other"),
        "raw": _bars(adjusted=False),
        "unknown": _bars().with_columns(pl.lit("unknown").alias("adjustment")),
        "missing_ticker": _bars(),
    }[history]
    with pytest.raises(ValueError, match="start_date is required"):
        backfill_alpaca_daily_bars(existing, tickers=["AAPL", "MSFT"], end_date="2024-01-12")


def test_empty_history_uses_explicit_start(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str, str]] = []

    def fetch(tickers: str, start_date: str, end_date: str, **kwargs: Any) -> pl.DataFrame:
        calls.append((tickers, start_date, end_date))
        return _bars(tickers, start_date)

    monkeypatch.setattr(alpaca, "fetch_alpaca_daily_bars", fetch)
    result = backfill_alpaca_daily_bars(
        pl.DataFrame(), tickers="AAPL", start_date="2024-01-02", end_date="2024-01-12",
    )
    assert calls == [("AAPL", "2024-01-02", "2024-01-12")]
    assert result["trade_date"].item() == date(2024, 1, 2)


def test_fetch_requires_explicit_completed_end_and_ordered_dates() -> None:
    today = datetime.now(ZoneInfo("America/New_York")).date().isoformat()
    with pytest.raises(ValueError, match="end_date must explicitly"):
        backfill_alpaca_daily_bars(_bars(), tickers="AAPL")
    with pytest.raises(ValueError, match="must precede"):
        fetch_alpaca_daily_bars("AAPL", "2024-01-01", today)
    with pytest.raises(ValueError, match="must not be after"):
        fetch_alpaca_daily_bars("AAPL", "2024-01-03", "2024-01-02")


def test_fetch_paginates_encodes_parameters_and_passes_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    requests: list[Any] = []
    token = "next+/=&? page"

    def fake_urlopen(request: Any, *, timeout: float) -> _Response:
        requests.append(request)
        assert timeout == 7
        query = parse_qs(urlsplit(request.full_url).query)
        assert query["feed"] == ["iex"]
        assert query["adjustment"] == ["all"]
        assert query["start"] == ["2024-01-02T00:00:00-05:00"]
        assert query["end"] == ["2024-01-03T23:59:59.999999-05:00"]
        assert urlsplit(request.full_url).path.endswith("/BRK%2FB/bars")
        if len(requests) == 1:
            assert "page_token" not in query
            return _Response({"bars": [_payload("BRK/B")], "next_page_token": token})
        assert query["page_token"] == [token]
        return _Response({"bars": [_payload("BRK/B", "2024-01-03")], "next_page_token": None})

    monkeypatch.setattr(alpaca, "urlopen", fake_urlopen)
    result = fetch_alpaca_daily_bars("brk/b", "2024-01-02", "2024-01-03", adjusted=True, timeout=7)
    assert len(requests) == 2
    assert result["trade_date"].to_list() == [date(2024, 1, 2), date(2024, 1, 3)]
    assert result["ticker"].to_list() == ["BRK/B", "BRK/B"]


def test_fetch_rejects_repeated_pagination_token(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def fake_urlopen(request: Any, **kwargs: Any) -> _Response:
        calls.append(request.full_url)
        return _Response({"bars": [], "next_page_token": "repeat"})

    monkeypatch.setattr(alpaca, "urlopen", fake_urlopen)
    with pytest.raises(ValueError, match="repeated page token"):
        fetch_alpaca_daily_bars("AAPL", "2024-01-02", "2024-01-03")
    assert len(calls) == 2


@pytest.mark.parametrize("status, attempts", [(429, 3), (403, 1)])
def test_fetch_retries_are_bounded_and_errors_do_not_expose_secrets(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    status: int, attempts: int,
) -> None:
    calls: list[str] = []
    delays: list[float] = []

    def fake_urlopen(request: Any, **kwargs: Any) -> _Response:
        calls.append(request.full_url)
        headers = Message()
        headers["Retry-After"] = "999"
        raise HTTPError(request.full_url, status, "test-secret", headers, None)

    monkeypatch.setattr(alpaca, "urlopen", fake_urlopen)
    monkeypatch.setattr(alpaca, "sleep", delays.append)
    with pytest.raises(RuntimeError, match=f"HTTP {status}") as error:
        fetch_alpaca_daily_bars("AAPL", "2024-01-02", "2024-01-03", max_retries=2)
    assert len(calls) == attempts
    assert delays == [30.0] * (attempts - 1)
    assert "test-secret" not in str(error.value)
    assert error.value.__suppress_context__
    captured = capsys.readouterr()
    assert not captured.out and not captured.err


def test_fetch_recovers_after_rate_limit_and_honors_sip_feed(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts = 0
    delays: list[float] = []

    def fake_urlopen(request: Any, **kwargs: Any) -> _Response:
        nonlocal attempts
        attempts += 1
        assert parse_qs(urlsplit(request.full_url).query)["feed"] == ["sip"]
        if attempts == 1:
            raise HTTPError(request.full_url, 429, "rate limit", Message(), None)
        return _Response({"bars": [_payload()]})

    monkeypatch.setattr(alpaca, "urlopen", fake_urlopen)
    monkeypatch.setattr(alpaca, "sleep", delays.append)
    result = fetch_alpaca_daily_bars("AAPL", "2024-01-02", "2024-01-03", feed="sip")
    assert attempts == 2
    assert delays == [1.0]
    assert result["close"].item() == 11


def test_fetch_paces_requests_across_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    delays: list[float] = []
    clock = iter([100.0, 100.2, 100.5])
    monkeypatch.setattr(alpaca, "_last_request_at", None)
    monkeypatch.setattr(alpaca, "monotonic", lambda: next(clock))
    monkeypatch.setattr(alpaca, "sleep", delays.append)
    monkeypatch.setattr(alpaca, "urlopen", lambda *args, **kwargs: _Response({"bars": [_payload()]}))

    fetch_alpaca_daily_bars("AAPL", "2024-01-02", "2024-01-03", min_request_interval=0.5)
    fetch_alpaca_daily_bars("AAPL", "2024-01-02", "2024-01-03", min_request_interval=0.5)

    assert delays == [pytest.approx(0.3)]


def test_empty_inputs_and_empty_pages_keep_typed_schema(monkeypatch: pytest.MonkeyPatch) -> None:
    expected = normalize_alpaca_daily_bars([], source="alpaca", is_adjusted=False)
    assert expected.schema["trade_date"] == pl.Date
    assert_frame_equal(fetch_alpaca_daily_bars([], "2024-01-02", "2024-01-03"), expected)
    monkeypatch.setattr(alpaca, "urlopen", lambda *args, **kwargs: _Response({"bars": None}))
    assert_frame_equal(fetch_alpaca_daily_bars("AAPL", "2024-01-02", "2024-01-03"), expected)
    assert_frame_equal(backfill_alpaca_daily_bars(pl.DataFrame(), new_rows=pl.DataFrame()), expected)
