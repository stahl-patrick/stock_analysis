from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import date
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from stock_analysis.market_data.fetch_fred_series import (
    DEFAULT_FRED_SERIES,
    FRED_OBSERVATIONS_URL,
    FRED_RAW_SCHEMA,
    FRED_SERIES_BY_ID,
    FredSeriesSpec,
    fetch_and_save_fred_series,
    fetch_fred_series,
    load_fred_raw_series,
)


def _mock_response(
    status_code: int = 200,
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> MagicMock:
    response = MagicMock()
    response.status_code = status_code
    response.headers = headers or {}
    response.json.return_value = payload if payload is not None else {}
    return response


def test_default_fred_series_specs() -> None:
    expected_ids = (
        "WALCL",
        "WTREGEN",
        "RRPONTSYD",
        "DGS10",
        "DFII10",
        "T10Y2Y",
        "INDPRO",
        "CFNAI",
        "CPIAUCSL",
        "T10YIE",
        "BAA10Y",
        "BAMLH0A0HYM2",
        "VIXCLS",
    )
    assert tuple(spec.series_id for spec in DEFAULT_FRED_SERIES) == expected_ids
    assert all(isinstance(spec, FredSeriesSpec) for spec in DEFAULT_FRED_SERIES)
    assert FRED_SERIES_BY_ID["RRPONTSYD"].unit_scale == 1000.0
    assert {spec.series_id for spec in DEFAULT_FRED_SERIES if spec.use_alfred} == {
        "INDPRO",
        "CFNAI",
        "CPIAUCSL",
    }
    assert {spec.pillar for spec in DEFAULT_FRED_SERIES} == {
        "liquidity",
        "rates",
        "economy",
        "credit",
    }

    with pytest.raises(FrozenInstanceError):
        DEFAULT_FRED_SERIES[0].unit_scale = 2.0  # type: ignore[misc]


def test_fetch_fred_series_daily_non_alfred_preserves_nulls_and_schema() -> None:
    session = MagicMock()
    session.get.return_value = _mock_response(
        status_code=200,
        payload={
            "observations": [
                {
                    "realtime_start": "2024-01-10",
                    "realtime_end": "9999-12-31",
                    "date": "2024-01-03",
                    "value": "4.25",
                },
                {
                    "realtime_start": "2024-01-10",
                    "realtime_end": "9999-12-31",
                    "date": "2024-01-01",
                    "value": ".",
                },
                {
                    "realtime_start": "2024-01-10",
                    "realtime_end": "9999-12-31",
                    "date": "2024-01-02",
                    "value": "",
                },
                {
                    "realtime_start": "",
                    "realtime_end": "9999-12-31",
                    "date": "2024-01-04",
                    "value": "0.0",
                },
            ]
        },
    )

    df = fetch_fred_series(
        "DGS10",
        api_key="test-key",
        observation_start="2024-01-01",
        use_alfred=False,
        session=session,
    )

    session.get.assert_called_once_with(
        FRED_OBSERVATIONS_URL,
        params={
            "series_id": "DGS10",
            "api_key": "test-key",
            "file_type": "json",
            "observation_start": "2024-01-01",
        },
        timeout=30.0,
    )

    assert dict(df.schema) == FRED_RAW_SCHEMA
    assert df.columns == list(FRED_RAW_SCHEMA.keys())
    assert df["series_id"].to_list() == ["DGS10"] * 4
    assert df["observation_date"].to_list() == [
        date(2024, 1, 1),
        date(2024, 1, 2),
        date(2024, 1, 3),
        date(2024, 1, 4),
    ]
    assert df["realtime_start"].to_list() == [
        date(2024, 1, 10),
        date(2024, 1, 10),
        date(2024, 1, 10),
        date(2024, 1, 4),
    ]
    assert df["realtime_end"].to_list() == [date(9999, 12, 31)] * 4
    assert df["available_date"].to_list() == df["observation_date"].to_list()
    assert df["value"].to_list() == [None, None, 4.25, 0.0]
    assert df["is_alfred_vintage"].to_list() == [False] * 4
    assert df["source"].to_list() == ["fred"] * 4
    assert df["retrieved_at"].null_count() == 0


def test_fetch_fred_series_alfred_vintages() -> None:
    session = MagicMock()
    session.get.return_value = _mock_response(
        status_code=200,
        payload={
            "observations": [
                {
                    "realtime_start": "2024-03-15",
                    "realtime_end": "9999-12-31",
                    "date": "2024-01-01",
                    "value": "103.5",
                },
                {
                    "realtime_start": "2024-02-15",
                    "realtime_end": "2024-03-14",
                    "date": "2024-01-01",
                    "value": "102.9",
                },
                {
                    "realtime_start": "2024-03-15",
                    "realtime_end": "9999-12-31",
                    "date": "2024-02-01",
                    "value": ".",
                },
            ]
        },
    )

    df = fetch_fred_series(
        "INDPRO",
        api_key="test-key",
        observation_start="2024-01-01",
        use_alfred=True,
        session=session,
    )

    session.get.assert_called_once_with(
        FRED_OBSERVATIONS_URL,
        params={
            "series_id": "INDPRO",
            "api_key": "test-key",
            "file_type": "json",
            "observation_start": "2024-01-01",
            "realtime_start": "2024-01-01",
            "realtime_end": "9999-12-31",
        },
        timeout=30.0,
    )

    assert dict(df.schema) == FRED_RAW_SCHEMA
    assert df["observation_date"].to_list() == [
        date(2024, 1, 1),
        date(2024, 1, 1),
        date(2024, 2, 1),
    ]
    assert df["realtime_start"].to_list() == [
        date(2024, 2, 15),
        date(2024, 3, 15),
        date(2024, 3, 15),
    ]
    assert df["realtime_end"].to_list() == [
        date(2024, 3, 14),
        date(9999, 12, 31),
        date(9999, 12, 31),
    ]
    assert df["available_date"].to_list() == df["realtime_start"].to_list()
    assert df["value"].to_list() == [102.9, 103.5, None]
    assert df["is_alfred_vintage"].to_list() == [True] * 3
    assert df["source"].to_list() == ["alfred"] * 3


def test_fetch_fred_series_empty_observations_returns_exact_schema() -> None:
    session = MagicMock()
    session.get.return_value = _mock_response(status_code=200, payload={"observations": []})

    df = fetch_fred_series("VIXCLS", api_key="test-key", session=session)
    assert df.is_empty()
    assert dict(df.schema) == FRED_RAW_SCHEMA


def test_fetch_fred_series_retries_on_429_and_5xx(monkeypatch: pytest.MonkeyPatch) -> None:
    sleep_calls: list[float] = []
    monkeypatch.setattr(
        "stock_analysis.market_data.fetch_fred_series.time.sleep",
        sleep_calls.append,
    )

    session = MagicMock()
    session.get.side_effect = [
        _mock_response(status_code=429, headers={"Retry-After": "0.25"}),
        _mock_response(status_code=503),
        _mock_response(
            status_code=200,
            payload={
                "observations": [
                    {
                        "realtime_start": "2024-01-05",
                        "realtime_end": "9999-12-31",
                        "date": "2024-01-05",
                        "value": "13.2",
                    }
                ]
            },
        ),
    ]

    df = fetch_fred_series("VIXCLS", api_key="secret-api-key", session=session, max_retries=3)

    assert session.get.call_count == 3
    assert sleep_calls == [0.25, 2.0]
    assert df["value"].to_list() == [13.2]


def test_fetch_fred_series_exhausted_429_does_not_leak_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "stock_analysis.market_data.fetch_fred_series.time.sleep",
        lambda _: None,
    )
    secret = "super-secret-fred-key-123"
    session = MagicMock()
    session.get.return_value = _mock_response(status_code=429)

    with pytest.raises(RuntimeError, match="HTTP 429") as exc_info:
        fetch_fred_series("VIXCLS", api_key=secret, session=session, max_retries=2)

    assert session.get.call_count == 3
    assert secret not in str(exc_info.value)


def test_fetch_fred_series_missing_api_key_raises() -> None:
    with pytest.raises(ValueError, match="FRED API key"):
        fetch_fred_series("DGS10", api_key="   ")


def test_fetch_and_save_fred_series_missing_api_key_raises(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="FRED API key"):
        fetch_and_save_fred_series(tmp_path / "fred", api_key="  ", series_specs=())


def test_fetch_and_save_and_load_round_trip(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    sleep_calls: list[float] = []
    monkeypatch.setattr(
        "stock_analysis.market_data.fetch_fred_series.time.sleep",
        sleep_calls.append,
    )

    session = MagicMock()
    session.get.side_effect = [
        _mock_response(
            status_code=200,
            payload={
                "observations": [
                    {
                        "realtime_start": "2024-01-03",
                        "realtime_end": "9999-12-31",
                        "date": "2024-01-03",
                        "value": "7681200.0",
                    }
                ]
            },
        ),
        _mock_response(
            status_code=200,
            payload={
                "observations": [
                    {
                        "realtime_start": "2024-02-15",
                        "realtime_end": "2024-03-14",
                        "date": "2024-01-01",
                        "value": "102.5",
                    },
                    {
                        "realtime_start": "2024-03-15",
                        "realtime_end": "9999-12-31",
                        "date": "2024-01-01",
                        "value": "103.1",
                    },
                ]
            },
        ),
    ]

    specs = (FRED_SERIES_BY_ID["WALCL"], FRED_SERIES_BY_ID["INDPRO"])
    raw_dir = tmp_path / "raw" / "fred"

    saved = fetch_and_save_fred_series(
        raw_dir,
        api_key="test-secret-key",
        series_specs=specs,
        observation_start="2024-01-01",
        pause_seconds=0.5,
        session=session,
    )

    assert set(saved.keys()) == {"WALCL", "INDPRO"}
    assert sleep_calls == [0.5]
    assert sorted(p.name for p in raw_dir.iterdir()) == ["INDPRO.parquet", "WALCL.parquet"]

    loaded_all = load_fred_raw_series(raw_dir)
    assert set(loaded_all.keys()) == {"WALCL", "INDPRO"}
    assert loaded_all["WALCL"].equals(saved["WALCL"])
    assert loaded_all["INDPRO"].equals(saved["INDPRO"])
    assert loaded_all["WALCL"]["is_alfred_vintage"].to_list() == [False]
    assert loaded_all["INDPRO"]["is_alfred_vintage"].to_list() == [True, True]

    subset = load_fred_raw_series(raw_dir, series_ids=["INDPRO", "MISSING"])
    assert list(subset.keys()) == ["INDPRO"]
    assert subset["INDPRO"].equals(saved["INDPRO"])

    assert load_fred_raw_series(tmp_path / "nonexistent") == {}
