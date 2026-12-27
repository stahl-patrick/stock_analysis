from __future__ import annotations

import importlib.util
from datetime import date, timedelta
from pathlib import Path

import polars as pl
import pytest

from stock_analysis.backtest.evaluate_strategies import evaluate_strategies
from stock_analysis.market_data.build_global_breadth_regime import (
    GLOBAL_BREADTH_INDICATOR,
    GLOBAL_BREADTH_TICKERS,
    build_global_breadth_regime,
    global_breadth_to_long_regimes,
)
from stock_analysis.market_data.build_macro_regime import (
    MACRO_REGIME_INDICATOR,
    CREDIT_SPREAD_STRESS_INDICATOR,
    RATE_DIRECTION_10Y_INDICATOR,
    FED_LIQUIDITY_INDICATOR,
)
from stock_analysis.market_data.build_market_regimes import (
    BENCHMARK_MA200_INDICATOR,
    attach_rebalance_regimes,
    build_all_market_regimes,
    build_market_regimes,
)
from stock_analysis.market_data.build_market_structure_regime import (
    MARKET_STRUCTURE_INDICATOR,
    VOLATILITY_VS_MEDIAN_INDICATOR,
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
    assert regimes["indicator"].to_list() == [BENCHMARK_MA200_INDICATOR] * 5
    assert regimes["benchmark_ticker"].to_list() == ["IVV"] * 5
    assert regimes["is_on"].to_list() == [None, False, None, True, False]
    assert regimes["regime"].to_list() == [None, "below_ma200", None, "above_ma200", "below_ma200"]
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
    # Row 199: 200th observation, close=100, ma200=100 -> close > ma200 is False -> below_ma200
    assert regimes["is_on"][199] is False
    assert regimes["regime"][199] == "below_ma200"
    # Row 200: close=120 > ma200=100.1 -> above_ma200
    assert regimes["is_on"][200] is True
    assert regimes["regime"][200] == "above_ma200"
    # Row 201: close=80 < ma200=100.0 -> below_ma200
    assert regimes["is_on"][201] is False
    assert regimes["regime"][201] == "below_ma200"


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
            "indicator": [BENCHMARK_MA200_INDICATOR] * 3,
            "regime": ["below_ma200", "above_ma200", "above_ma200"],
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
    assert attached[BENCHMARK_MA200_INDICATOR].to_list() == ["above_ma200", "below_ma200", None, "above_ma200"]
    assert attached[f"{BENCHMARK_MA200_INDICATOR}_observation_date"].to_list() == [
        date(2024, 3, 29),
        date(2024, 3, 28),
        None,
        date(2024, 6, 28),
    ]


def test_attach_rebalance_regimes_rejects_duplicate_observation_dates() -> None:
    regimes = pl.DataFrame(
        {
            "observation_date": [date(2024, 3, 28), date(2024, 3, 28)],
            "indicator": [BENCHMARK_MA200_INDICATOR, BENCHMARK_MA200_INDICATOR],
            "regime": ["above_ma200", "below_ma200"],
        }
    )
    frame = pl.DataFrame({"strategy_date": [date(2024, 3, 31)]})

    with pytest.raises(ValueError, match="duplicate observation_date"):
        attach_rebalance_regimes(frame, regimes)


def _load_refresh_script(monkeypatch: pytest.MonkeyPatch):
    script_path = (
        Path(__file__).resolve().parent.parent / "scripts" / "refresh_market_regimes.py"
    )
    monkeypatch.syspath_prepend(str(script_path.parent))
    spec = importlib.util.spec_from_file_location("refresh_market_regimes", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _minimal_fred_series(dates: list[date]) -> dict[str, pl.DataFrame]:
    def _daily(val: float) -> pl.DataFrame:
        return pl.DataFrame(
            {
                "observation_date": dates,
                "available_date": dates,
                "value": [val] * len(dates),
            }
        )

    return {
        "VIXCLS": _daily(16.0),
        "WALCL": _daily(8_000_000.0),
        "WTREGEN": _daily(500_000.0),
        "RRPONTSYD": _daily(200.0),
        "DGS10": _daily(4.0),
        "DFII10": _daily(1.5),
        "T10Y2Y": _daily(0.5),
        "INDPRO": _daily(102.0),
        "CFNAI": _daily(0.2),
        "CPIAUCSL": _daily(300.0),
        "T10YIE": _daily(2.2),
        "BAMLH0A0HYM2": _daily(3.5),
    }


def test_build_all_market_regimes_without_fred_builds_r1_and_layer_b() -> None:
    prices = _benchmark_prices_with_ma200()
    long_regimes, daily_wide = build_all_market_regimes(prices)

    assert long_regimes.columns == [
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
    assert set(long_regimes["indicator"].unique().to_list()) == {
        BENCHMARK_MA200_INDICATOR,
        VOLATILITY_VS_MEDIAN_INDICATOR,
        MARKET_STRUCTURE_INDICATOR,
    }
    assert long_regimes.height == 15
    assert daily_wide.height == 5
    assert "benchmark_above_ma200" in daily_wide.columns
    assert "benchmark_ma200_spread" in daily_wide.columns
    assert "market_structure_regime" in daily_wide.columns
    assert MACRO_REGIME_INDICATOR not in daily_wide.columns
    assert daily_wide["volatility_source"].unique().to_list() == ["ivv_realized_21d"]

    # Empty dict behaves identically to None
    long_empty, wide_empty = build_all_market_regimes(prices, fred_series={})
    assert long_empty.equals(long_regimes)
    assert wide_empty.equals(daily_wide)


def _regional_prices(above_by_date: dict[date, int | None]) -> pl.DataFrame:
    """Each date sets how many regions close above MA200 (None: one region still in warm-up)."""
    rows = []
    for day, above in above_by_date.items():
        for index, ticker in enumerate(GLOBAL_BREADTH_TICKERS):
            ma200 = None if above is None and index == 0 else 100.0
            close = 110.0 if above is not None and index < above else 90.0
            rows.append((ticker, day, close, ma200))
    return pl.DataFrame(
        rows, schema=["ticker", "trade_date", "close", "moving_average_200d"], orient="row"
    ).with_columns(source=pl.lit("alpaca_sip"), adjustment=pl.lit("all"))


def test_global_breadth_needs_every_region_and_applies_thresholds() -> None:
    days = [date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4), date(2024, 1, 5)]
    breadth = build_global_breadth_regime(_regional_prices(dict(zip(days, [None, 2, 3, 5]))))

    assert breadth["global_breadth_above_count"].to_list() == [None, 2, 3, 5]
    assert breadth[GLOBAL_BREADTH_INDICATOR].to_list() == [
        None, "global_breadth_weak", "global_breadth_mixed", "global_breadth_strong",
    ]
    long = global_breadth_to_long_regimes(breadth)
    assert long["is_on"].to_list() == [None, False, True, True]


def test_build_all_market_regimes_adds_global_breadth_when_regions_are_priced() -> None:
    prices = pl.concat(
        [
            _benchmark_prices_with_ma200(),
            _regional_prices({date(2024, 1, 5): 4, date(2024, 1, 8): 1}),
        ],
        how="diagonal_relaxed",
    )
    long_regimes, daily_wide = build_all_market_regimes(prices)

    assert GLOBAL_BREADTH_INDICATOR in long_regimes["indicator"].to_list()
    by_date = dict(daily_wide.select("observation_date", GLOBAL_BREADTH_INDICATOR).iter_rows())
    assert by_date[date(2024, 1, 2)] is None
    assert by_date[date(2024, 1, 5)] == "global_breadth_mixed"
    assert by_date[date(2024, 1, 8)] == "global_breadth_weak"


def test_build_all_market_regimes_with_fred_builds_r1_layer_b_and_layer_a() -> None:
    prices = _benchmark_prices_with_ma200()
    dates = sorted(
        prices.filter(pl.col("ticker") == "IVV")["trade_date"].to_list()
    )
    fred_series = _minimal_fred_series(dates)

    long_regimes, daily_wide = build_all_market_regimes(
        prices, fred_series=fred_series
    )

    assert long_regimes.columns == [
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
    expected_indicators = {
        BENCHMARK_MA200_INDICATOR,
        VOLATILITY_VS_MEDIAN_INDICATOR,
        MARKET_STRUCTURE_INDICATOR,
        CREDIT_SPREAD_STRESS_INDICATOR,
        RATE_DIRECTION_10Y_INDICATOR,
        FED_LIQUIDITY_INDICATOR,
        MACRO_REGIME_INDICATOR,
    }
    assert set(long_regimes["indicator"].unique().to_list()) == expected_indicators
    assert long_regimes.height == 5 * len(expected_indicators)
    assert long_regimes.equals(long_regimes.sort(["indicator", "observation_date"]))

    assert daily_wide.height == 5
    assert daily_wide["observation_date"].to_list() == dates
    assert daily_wide["volatility_source"].unique().to_list() == ["vix_fred"]
    assert daily_wide["vix_close"].to_list() == [16.0] * 5
    assert MARKET_STRUCTURE_INDICATOR in daily_wide.columns
    assert MACRO_REGIME_INDICATOR in daily_wide.columns
    assert "benchmark_above_ma200" in daily_wide.columns
    assert "benchmark_ma200_spread" in daily_wide.columns


def test_refresh_market_regimes_script_writes_long_and_wide_parquets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    market_data = tmp_path / "data" / "modelled" / "market_data"
    market_data.mkdir(parents=True)
    _benchmark_prices_with_ma200().write_parquet(market_data / "daily_prices.parquet")

    module = _load_refresh_script(monkeypatch)
    summary = module.refresh_market_regimes(project_root=tmp_path)

    long_output = market_data / "market_regimes.parquet"
    wide_output = market_data / "market_regime_daily.parquet"
    assert long_output.exists()
    assert wide_output.exists()

    written_long = pl.read_parquet(long_output)
    written_wide = pl.read_parquet(wide_output)
    assert written_long.height == 15
    assert written_wide.height == 5
    assert summary["above_ma200"] == 1
    assert summary["below_ma200"] == 2
    assert summary["ma200_null"] == 2
    assert summary["daily_rows"] == 5
    assert summary["latest_benchmark_above_ma200"] == "below_ma200"
    assert summary["latest_macro_regime"] is None


def test_refresh_market_regimes_reuses_cached_fred_and_respects_skip_fred(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    market_data = tmp_path / "data" / "modelled" / "market_data"
    market_data.mkdir(parents=True)
    prices = _benchmark_prices_with_ma200()
    prices.write_parquet(market_data / "daily_prices.parquet")

    fred_dir = tmp_path / "data" / "raw" / "fred"
    fred_dir.mkdir(parents=True)
    dates = sorted(prices.filter(pl.col("ticker") == "IVV")["trade_date"].to_list())
    for series_id, df in _minimal_fred_series(dates).items():
        df.write_parquet(fred_dir / f"{series_id}.parquet")

    module = _load_refresh_script(monkeypatch)

    # Default reuses cached FRED parquet files -> includes Layer A
    summary_cached = module.refresh_market_regimes(project_root=tmp_path)
    assert MACRO_REGIME_INDICATOR in summary_cached["indicators"]
    wide_cached = pl.read_parquet(market_data / "market_regime_daily.parquet")
    assert MACRO_REGIME_INDICATOR in wide_cached.columns
    assert wide_cached["volatility_source"].unique().to_list() == ["vix_fred"]

    # --skip-fred ignores cached FRED files
    summary_skipped = module.refresh_market_regimes(
        project_root=tmp_path, skip_fred=True
    )
    assert MACRO_REGIME_INDICATOR not in summary_skipped["indicators"]
    wide_skipped = pl.read_parquet(market_data / "market_regime_daily.parquet")
    assert MACRO_REGIME_INDICATOR not in wide_skipped.columns
    assert wide_skipped["volatility_source"].unique().to_list() == ["ivv_realized_21d"]

    # --fetch-fred without FRED_API_KEY fails fast
    with pytest.raises(RuntimeError, match="FRED_API_KEY"):
        module.refresh_market_regimes(project_root=tmp_path, fetch_fred=True)


def test_evaluate_strategies_emits_independent_layer_a_and_layer_b_slices() -> None:
    forward_returns = pl.DataFrame(
        {
            "sample": ["all"] * 8,
            "strategy": ["quality", "quality", "qvm", "qvm"] * 2,
            "strategy_date": [
                date(2024, 3, 31),
                date(2024, 3, 31),
                date(2024, 3, 31),
                date(2024, 3, 31),
                date(2024, 6, 30),
                date(2024, 6, 30),
                date(2024, 6, 30),
                date(2024, 6, 30),
            ],
            "horizon_months": [3] * 8,
            "cik": ["0001", "0002", "0001", "0002"] * 2,
            "watchlist_score": [90.0, 40.0, 95.0, 35.0, 85.0, 45.0, 80.0, 50.0],
            "forward_return": [0.10, 0.02, 0.14, 0.01, -0.02, -0.08, -0.05, -0.09],
            "eligible_universe_return": [0.06, 0.06, 0.06, 0.06, -0.05, -0.05, -0.05, -0.05],
            "benchmark_return": [0.05, 0.05, 0.05, 0.05, -0.04, -0.04, -0.04, -0.04],
            "forensic_veto": [False, True, False, False, False, False, False, True],
            "above_moving_average_200d": [True] * 8,
            "strategy_eligible": [True] * 8,
        }
    )

    # Include a same-day observation on 2024-03-31 that MUST NOT be used (strictly < strategy_date)
    regimes = pl.DataFrame(
        {
            "observation_date": [
                date(2024, 3, 29),
                date(2024, 3, 31),
                date(2024, 6, 28),
                date(2024, 3, 29),
                date(2024, 3, 31),
                date(2024, 6, 28),
                date(2024, 3, 29),
                date(2024, 3, 31),
                date(2024, 6, 28),
            ],
            "indicator": [
                BENCHMARK_MA200_INDICATOR,
                BENCHMARK_MA200_INDICATOR,
                BENCHMARK_MA200_INDICATOR,
                MARKET_STRUCTURE_INDICATOR,
                MARKET_STRUCTURE_INDICATOR,
                MARKET_STRUCTURE_INDICATOR,
                MACRO_REGIME_INDICATOR,
                MACRO_REGIME_INDICATOR,
                MACRO_REGIME_INDICATOR,
            ],
            "regime": [
                "above_ma200",
                "below_ma200",
                "below_ma200",
                "low_vol_bull",
                "high_vol_bear",
                "high_vol_bear",
                "goldilocks",
                "crisis",
                "tightening",
            ],
        }
    )

    portfolio, evaluation = evaluate_strategies(
        forward_returns, top_n=1, market_regimes=regimes
    )

    # Strictly < strategy_date: 2024-03-31 must pick 2024-03-29, not 2024-03-31
    q1 = portfolio.filter(
        (pl.col("strategy") == "quality")
        & (pl.col("variant") == "vetoed")
        & (pl.col("strategy_date") == date(2024, 3, 31))
    )
    assert q1[BENCHMARK_MA200_INDICATOR].item() == "above_ma200"
    assert q1[MARKET_STRUCTURE_INDICATOR].item() == "low_vol_bull"
    assert q1[MACRO_REGIME_INDICATOR].item() == "goldilocks"
    assert q1[f"{MARKET_STRUCTURE_INDICATOR}_observation_date"].item() == date(2024, 3, 29)
    assert q1[f"{MACRO_REGIME_INDICATOR}_observation_date"].item() == date(2024, 3, 29)

    subperiods = set(evaluation["subperiod"].to_list())
    assert {
        "all",
        "2022-present",
        "regime:above_ma200",
        "regime:below_ma200",
        "regime:market_structure:low_vol_bull",
        "regime:market_structure:high_vol_bear",
        "regime:macro:goldilocks",
        "regime:macro:tightening",
    }.issubset(subperiods)
    # Same-day 2024-03-31 "crisis" must never leak into evaluation slices
    assert "regime:macro:crisis" not in subperiods
    # Never crossed into combined Layer A x Layer B cells
    assert not any(
        "layer_a" in sp and "layer_b" in sp for sp in subperiods
    )

    # Paired QVM - Quality spread is populated for Layer B and Layer A slices
    goldilocks_row = evaluation.filter(
        (pl.col("strategy") == "qvm")
        & (pl.col("variant") == "vetoed")
        & (pl.col("subperiod") == "regime:macro:goldilocks")
    )
    assert goldilocks_row["quarter_count"].item() == 1
    assert goldilocks_row["paired_qvm_minus_quality_return"].item() == pytest.approx(0.04)

    high_vol_bear_row = evaluation.filter(
        (pl.col("strategy") == "qvm")
        & (pl.col("variant") == "vetoed")
        & (pl.col("subperiod") == "regime:market_structure:high_vol_bear")
    )
    assert high_vol_bear_row["quarter_count"].item() == 1
    assert high_vol_bear_row["paired_qvm_minus_quality_return"].item() == pytest.approx(-0.03)
