from __future__ import annotations

import json
from datetime import date, datetime
from email.message import Message
from io import BytesIO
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
    assert result["source"].to_list() == ["alpaca_sip"]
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

    def fetch(tickers: list[str], start_date: str, end_date: str, **kwargs: Any) -> pl.DataFrame:
        calls.append((tickers, start_date, end_date, kwargs))
        return pl.concat([_bars(ticker, start_date) for ticker in tickers])

    monkeypatch.setattr(alpaca, "fetch_alpaca_daily_bars", fetch)
    result = backfill_alpaca_daily_bars(
        existing, tickers=[" aapl ", "msft", "AAPL"], end_date="2024-01-12", source="alpaca",
        feed="sip", timeout=7, max_retries=1, min_request_interval=0.25,
    )
    assert [(ticker, start, end) for ticker, start, end, _ in calls] == [
        (["MSFT"], "2024-01-02", "2024-01-12"), (["AAPL"], "2024-01-05", "2024-01-12"),
    ]
    assert all(options == {"adjusted": True, "source": "alpaca", "feed": "sip", "timeout": 7, "max_retries": 1, "min_request_interval": 0.25, "symbols_per_request": 100} for *_, options in calls)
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

    def fetch(tickers: list[str], start_date: str, end_date: str, **kwargs: Any) -> pl.DataFrame:
        calls.append((tickers, start_date, end_date))
        return pl.concat([_bars(ticker, start_date) for ticker in tickers])

    monkeypatch.setattr(alpaca, "fetch_alpaca_daily_bars", fetch)
    result = backfill_alpaca_daily_bars(
        pl.DataFrame(), tickers="AAPL", start_date="2024-01-02", end_date="2024-01-12",
    )
    assert calls == [(["AAPL"], "2024-01-02", "2024-01-12")]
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
        assert query["feed"] == ["sip"]
        assert query["adjustment"] == ["all"]
        assert query["start"] == ["2024-01-02T00:00:00-05:00"]
        assert query["end"] == ["2024-01-03T23:59:59.999999-05:00"]
        assert urlsplit(request.full_url).path == "/v2/stocks/bars"
        assert query["symbols"] == ["BRK/B"]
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


def test_fetch_reports_alpaca_error_and_request_context_without_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_urlopen(request: Any, **kwargs: Any) -> _Response:
        body = json.dumps({
            "code": 40310000,
            "message": f"subscription does not allow recent SIP data; test-key test-secret {request.full_url}",
        }).encode()
        raise HTTPError(request.full_url, 403, "Forbidden", Message(), BytesIO(body))

    monkeypatch.setattr(alpaca, "urlopen", fake_urlopen)
    with pytest.raises(alpaca.AlpacaRequestError) as error:
        fetch_alpaca_daily_bars(["AAPL", "MSFT"], "2024-01-02", "2024-01-03")
    message = str(error.value)
    assert error.value.status == 403
    assert "endpoint=/v2/stocks/bars" in message
    assert "feed=sip" in message and "adjustment=raw" in message
    assert "start=2024-01-02T00:00:00-05:00" in message
    assert "end=2024-01-03T23:59:59.999999-05:00" in message
    assert "symbols=2" in message and "paginated=False" in message
    assert "code=40310000" in message and "subscription does not allow recent SIP data" in message
    assert "test-key" not in message and "test-secret" not in message
    assert "symbols=AAPL" not in message


def test_fetch_redacts_page_tokens_in_provider_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_urlopen(request: Any, **kwargs: Any) -> _Response:
        query = parse_qs(urlsplit(request.full_url).query)
        if "page_token" not in query:
            return _Response({"bars": [], "next_page_token": "private-token"})
        body = b'{"message": "invalid private-token"}'
        raise HTTPError(request.full_url, 403, "Forbidden", Message(), BytesIO(body))

    monkeypatch.setattr(alpaca, "urlopen", fake_urlopen)
    with pytest.raises(alpaca.AlpacaRequestError) as error:
        fetch_alpaca_daily_bars("AAPL", "2024-01-02", "2024-01-03")
    assert "paginated=True" in str(error.value)
    assert "private-token" not in str(error.value)


@pytest.mark.parametrize("body", [b"not json", b"x" * 4097, b'{"detail": "unknown"}'])
def test_fetch_handles_unusable_error_response_without_logging_raw_body(
    monkeypatch: pytest.MonkeyPatch, body: bytes,
) -> None:
    def fake_urlopen(request: Any, **kwargs: Any) -> _Response:
        raise HTTPError(request.full_url, 403, "Forbidden", Message(), BytesIO(body))

    monkeypatch.setattr(alpaca, "urlopen", fake_urlopen)
    with pytest.raises(alpaca.AlpacaRequestError, match="HTTP 403") as error:
        fetch_alpaca_daily_bars("AAPL", "2024-01-02", "2024-01-03")
    assert "response " in str(error.value)
    assert "unknown" not in str(error.value)


def test_fetch_recovers_after_rate_limit_and_honors_sip_feed(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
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
    assert "rate limited" in caplog.text and "retry 1/3 in 1.0 seconds" in caplog.text


def test_fetch_clamps_recent_sip_end_timestamp_past_15_minute_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed_ends: list[str] = []

    def fake_urlopen(request: Any, **kwargs: Any) -> _Response:
        observed_ends.append(parse_qs(urlsplit(request.full_url).query)["end"][0])
        return _Response({"bars": []})

    monkeypatch.setattr(alpaca, "urlopen", fake_urlopen)
    monkeypatch.setattr(
        alpaca,
        "_market_now",
        lambda: datetime(2026, 12, 8, 0, 7, 56, 123456, tzinfo=ZoneInfo("America/New_York")),
    )

    fetch_alpaca_daily_bars("AAPL", "2026-12-07", "2026-12-07", feed="sip")
    fetch_alpaca_daily_bars("AAPL", "2026-12-07", "2026-12-07", feed="iex")
    fetch_alpaca_daily_bars("AAPL", "2026-12-05", "2026-12-06", feed="sip")

    assert observed_ends == [
        "2026-12-07T23:51:56-05:00",
        "2026-12-07T23:59:59.999999-05:00",
        "2026-12-06T23:59:59.999999-05:00",
    ]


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


def test_fetch_batches_symbols_and_isolates_a_rejected_symbol(monkeypatch: pytest.MonkeyPatch) -> None:
    requested: list[list[str]] = []

    def fake_urlopen(request: Any, **kwargs: Any) -> _Response:
        symbols = parse_qs(urlsplit(request.full_url).query)["symbols"][0].split(",")
        requested.append(symbols)
        if "BAD" in symbols:
            raise HTTPError(request.full_url, 400, "invalid symbol", Message(), None)
        return _Response({"bars": {symbol: [_payload(symbol)] for symbol in symbols if symbol != "OTC"}})

    monkeypatch.setattr(alpaca, "urlopen", fake_urlopen)
    result = fetch_alpaca_daily_bars(
        ["AAA", "BAD", "OTC", "DDD", "EEE"], "2024-01-02", "2024-01-03", symbols_per_request=4,
    )
    assert requested == [["AAA", "BAD", "OTC", "DDD"], ["AAA", "BAD"], ["AAA"], ["BAD"], ["OTC", "DDD"], ["EEE"]]
    assert result["ticker"].to_list() == ["AAA", "DDD", "EEE"]


def test_backfill_refetches_adjusted_history_when_the_provider_rebased_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    existing = pl.concat([
        _bars("AAPL", "2024-01-02", source="alpaca_sip"), _bars("AAPL", "2024-01-03", source="alpaca_sip"),
        _bars("MSFT", "2024-01-03", source="alpaca_sip"),
    ])
    calls: list[tuple[list[str], str]] = []

    def fetch(tickers: list[str], start_date: str, end_date: str, **kwargs: Any) -> pl.DataFrame:
        calls.append((tickers, start_date))
        days = ["2024-01-02", "2024-01-03", "2024-01-04"] if start_date == "2024-01-02" else ["2024-01-03", "2024-01-04"]
        # AAPL split: its adjusted overlap close changes from 11 to 5.5; MSFT is unchanged.
        return pl.concat([
            _bars(ticker, day, source="alpaca_sip").with_columns(
                pl.lit(5.5 if ticker == "AAPL" else 11.0).alias("close")
            )
            for ticker in tickers for day in days
        ])

    monkeypatch.setattr(alpaca, "fetch_alpaca_daily_bars", fetch)
    result = backfill_alpaca_daily_bars(existing, tickers=["AAPL", "MSFT"], end_date="2024-01-04")

    assert calls == [(["AAPL", "MSFT"], "2024-01-03"), (["AAPL"], "2024-01-02")]
    aapl = result.filter(pl.col("ticker") == "AAPL")
    assert aapl["close"].to_list() == [5.5, 5.5, 5.5]
    assert result.filter(pl.col("ticker") == "MSFT")["close"].to_list() == [11.0, 11.0]


def test_price_universe_maps_primary_sec_tickers_to_alpaca_symbols() -> None:
    from stock_analysis.market_data.build_alpaca_price_universe import build_alpaca_price_universe

    companies = pl.DataFrame({
        "cik": ["1", "2", "3", "4", "5"],
        "tickers": ["BRK-B|BRK-A", "OTCX", None, "DUP", "DUP"],
        "exchanges": ["NYSE|NYSE", "OTC", None, "NYSE", "NASDAQ"],
    })
    universe = build_alpaca_price_universe(
        companies, ciks=["0000000001", "0000000002", "0000000004", "0000000005"], benchmark_tickers=("IVV",)
    )
    assert universe.rows() == [
        ("BRK.B", "0000000001", "BRK-B", "STOCK"),
        ("IVV", None, None, "ETF"),
    ]


def test_refresh_alpaca_daily_prices_groups_tickers_keeps_other_sources_and_drops_iex(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import stock_analysis.market_data.refresh_alpaca_daily_prices as refresh

    path = tmp_path / "daily_prices.parquet"
    pl.concat([
        _bars("AAA", "2024-01-02", source="alpaca_sip"),
        _bars("GONE", "2024-01-02", source="alpaca_sip"),
        _bars("AAA", "2024-01-02", source="alpaca_iex"),
        _bars("AAA", "2015-01-02", source="stooq").with_columns(pl.lit("unknown").alias("adjustment")),
    ], how="diagonal_relaxed").write_parquet(path)
    groups: list[tuple[list[str], str, int]] = []

    def backfill(history: pl.DataFrame, *, tickers: list[str], adjusted: bool, **kwargs: Any) -> pl.DataFrame:
        groups.append((tickers, "all" if adjusted else "raw", history.height))
        return pl.concat(
            [history, *[_bars(ticker, "2024-01-03", adjusted=adjusted, source="alpaca_sip") for ticker in tickers]],
            how="diagonal_relaxed",
        )

    monkeypatch.setattr(refresh, "backfill_alpaca_daily_bars", backfill)
    universe = pl.DataFrame({
        "ticker": ["AAA", "BBB", "IVV"], "cik": ["0000000001", "0000000002", None],
        "company_ticker": ["AAA", "BBB", None], "instrument_type": ["STOCK", "STOCK", "ETF"],
    })
    summary = refresh.refresh_alpaca_daily_prices(
        path, universe, start_date="2016-01-01", end_date="2024-01-03", chunk_size=2,
    )

    assert groups == [
        (["AAA", "BBB"], "raw", 0), (["AAA", "BBB"], "all", 1), (["IVV"], "raw", 0), (["IVV"], "all", 0),
    ]
    prices = pl.read_parquet(path)
    assert sorted(prices["source"].unique()) == ["alpaca_sip", "stooq"]
    sip = prices.filter(pl.col("source") == "alpaca_sip")
    assert sorted(sip["ticker"].unique()) == ["AAA", "BBB", "GONE", "IVV"]
    # A ticker that left the universe keeps its history but no longer counts as primary.
    assert sip.filter(pl.col("ticker") == "GONE")["is_primary_series"].to_list() == [False]
    assert sip.filter(pl.col("ticker") == "AAA").height == 3
    ivv = sip.filter(pl.col("ticker") == "IVV")
    assert ivv["is_primary_series"].unique().to_list() == [False]
    assert ivv["cik"].null_count() == ivv.height
    assert sip.filter(pl.col("ticker") == "BBB")["primary_selection_reason"].unique().to_list() == ["company_primary_ticker"]
    assert "moving_average_200d" in prices.columns
    assert summary["tickers_without_bars"] == []


def test_sink_daily_prices_by_company_orders_rows_in_company_ranges(tmp_path: Path) -> None:
    from stock_analysis.market_data.write_daily_prices import sink_daily_prices_by_company

    frame = pl.DataFrame({
        "cik": ["0000000005", None, "0000000001", "0000000003", "0000000001", "0000000004", "0000000002"],
        "ticker": ["EEE", "IVV", "AAA", "CCC", "AAA", "DDD", "BBB"],
        "adjustment": ["raw", "all", "all", "raw", "all", "raw", "raw"],
        "trade_date": [date(2024, 1, d) for d in (2, 2, 3, 2, 2, 2, 2)],
    })
    path = tmp_path / "daily_prices.parquet"

    sink_daily_prices_by_company(frame.lazy(), path, groups=2)

    written = pl.read_parquet(path)
    assert written.select("cik", "trade_date").rows() == [
        ("0000000001", date(2024, 1, 2)), ("0000000001", date(2024, 1, 3)), ("0000000002", date(2024, 1, 2)),
        ("0000000003", date(2024, 1, 2)), ("0000000004", date(2024, 1, 2)), ("0000000005", date(2024, 1, 2)),
        (None, date(2024, 1, 2)),
    ]
    assert list(tmp_path.iterdir()) == [path]
