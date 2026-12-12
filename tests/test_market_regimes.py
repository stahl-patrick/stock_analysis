from __future__ import annotations

import importlib.util
from datetime import date, timedelta
from pathlib import Path

import polars as pl
import pytest

from stock_analysis.market_data.build_market_regimes import (
    R1_INDICATOR,
    attach_rebalance_regimes,
    build_market_regimes,
)


def _benchmark_prices_with_ma200() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "ticker": ["IVV", "IVV", "IVV", "IVV", "IVV", "AAPL"],
            "trade_date": [
                date(2024, 1, 5),
                date(2024, 1, 2),
                date(2024, 1, 3),
                date(2024, 1, 4),
                date(2024, 1, 8),
                date(2024, 1, 5),
            ],
            "close": [110.0, 100.0, 95.0, 100.0, 90.0, 180.0],
            "moving_average_200d": [100.0, None, 100.0, 0.0, 100.0, 170.0],
            "source": ["alpaca_sip"] * 6,
            "adjustment": ["all"] * 6,
        }
    )


def test_build_market_regimes_uses_existing_ma200_and_preserves_nulls() -> None:
    regimes = build_market_regimes(_benchmark_prices_with_ma200())

    assert regimes.columns == [
        "observation_date",
        "indicator",
        "benchmark_ticker",
        "benchmark_close",
        "benchmark_ma200",
        "indicator_value",
        "is_on",
        "regime",
        "source",
        "adjustment",
    ]
    assert regimes["observation_date"].to_list() == [
        date(2024, 1, 2),
        date(2024, 1, 3),
        date(2024, 1, 4),
        date(2024, 1, 5),
        date(2024, 1, 8),
    ]
    assert regimes["indicator"].to_list() == [R1_INDICATOR] * 5
    assert regimes["benchmark_ticker"].to_list() == ["IVV"] * 5
    assert regimes["is_on"].to_list() == [None, False, None, True, False]
    assert regimes["regime"].to_list() == [None, "r1_off", None, "r1_on", "r1_off"]
    assert regimes["indicator_value"].to_list() == pytest.approx(
        [None, -0.05, None, 0.10, -0.10]
    )


def test_build_market_regimes_computes_200d_rolling_mean_when_absent() -> None:
    start = date(2023, 1, 1)
    dates = [start + timedelta(days=i) for i in range(202)]
    closes = [100.0] * 199 + [100.0, 120.0, 80.0]
    prices = pl.DataFrame(
        {
            "ticker": ["IVV"] * 202,
            "trade_date": dates,
            "close": closes,
            "source": ["alpaca_sip"] * 202,
            "adjustment": ["all"] * 202,
        }
    )

    regimes = build_market_regimes(prices)

    assert regimes.height == 202
    assert regimes["benchmark_ma200"].slice(0, 199).null_count() == 199
    assert regimes["is_on"].slice(0, 199).null_count() == 199
    assert regimes["regime"].slice(0, 199).null_count() == 199
    # Row 199: 200th observation, close=100, ma200=100 -> close > ma200 is False -> r1_off
    assert regimes["is_on"][199] is False
    assert regimes["regime"][199] == "r1_off"
    # Row 200: close=120 > ma200=100.1 -> r1_on
    assert regimes["is_on"][200] is True
    assert regimes["regime"][200] == "r1_on"
    # Row 201: close=80 < ma200=100.0 -> r1_off
    assert regimes["is_on"][201] is False
    assert regimes["regime"][201] == "r1_off"


def test_build_market_regimes_raises_when_benchmark_missing() -> None:
    prices = _benchmark_prices_with_ma200().filter(pl.col("ticker") != "IVV")
    with pytest.raises(ValueError, match="benchmark_ticker='IVV'"):
        build_market_regimes(prices)


def test_attach_rebalance_regimes_is_strictly_before_and_preserves_order() -> None:
    regimes = pl.DataFrame(
        {
            "observation_date": [
                date(2024, 3, 28),
                date(2024, 3, 29),
                date(2024, 6, 28),
            ],
            "indicator": [R1_INDICATOR] * 3,
            "regime": ["r1_off", "r1_on", "r1_on"],
        }
    )
    frame = pl.DataFrame(
        {
            "id": ["later", "same_day_as_obs", "before_first", "after_all"],
            "strategy_date": [
                date(2024, 3, 31),
                date(2024, 3, 29),
                date(2024, 3, 28),
                date(2024, 6, 30),
            ],
        }
    )

    attached = attach_rebalance_regimes(frame, regimes)

    assert attached["id"].to_list() == [
        "later",
        "same_day_as_obs",
        "before_first",
        "after_all",
    ]
    assert attached[R1_INDICATOR].to_list() == ["r1_on", "r1_off", None, "r1_on"]
    assert attached[f"{R1_INDICATOR}_observation_date"].to_list() == [
        date(2024, 3, 29),
        date(2024, 3, 28),
        None,
        date(2024, 6, 28),
    ]


def test_attach_rebalance_regimes_rejects_duplicate_observation_dates() -> None:
    regimes = pl.DataFrame(
        {
            "observation_date": [date(2024, 3, 28), date(2024, 3, 28)],
            "indicator": [R1_INDICATOR, R1_INDICATOR],
            "regime": ["r1_on", "r1_off"],
        }
    )
    frame = pl.DataFrame({"strategy_date": [date(2024, 3, 31)]})

    with pytest.raises(ValueError, match="duplicate observation_date"):
        attach_rebalance_regimes(frame, regimes)


def test_refresh_market_regimes_script_writes_parquet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    market_data = tmp_path / "data" / "modelled" / "market_data"
    market_data.mkdir(parents=True)
    _benchmark_prices_with_ma200().write_parquet(market_data / "daily_prices.parquet")

    script_path = Path(__file__).resolve().parent.parent / "scripts" / "refresh_market_regimes.py"
    monkeypatch.syspath_prepend(str(script_path.parent))
    spec = importlib.util.spec_from_file_location("refresh_market_regimes", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    summary = module.refresh_market_regimes(project_root=tmp_path)

    output = market_data / "market_regimes.parquet"
    assert output.exists()
    written = pl.read_parquet(output)
    assert written.height == 5
    assert summary["r1_on"] == 1
    assert summary["r1_off"] == 2
    assert summary["r1_null"] == 2
