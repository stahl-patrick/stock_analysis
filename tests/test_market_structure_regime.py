from __future__ import annotations

from datetime import date, timedelta

import polars as pl
import pytest

from stock_analysis.market_data.build_market_structure_regime import (
    MARKET_STRUCTURE_INDICATOR,
    VOLATILITY_VS_MEDIAN_INDICATOR,
    build_market_structure_regime,
    market_structure_to_long_regimes,
)

EXPECTED_WIDE_COLUMNS = [
    "observation_date",
    "benchmark_ticker",
    "benchmark_close",
    "benchmark_ma200",
    "trend_is_bull",
    "realized_vol_21d",
    "vix_close",
    "vix_available_date",
    "volatility_value",
    "volatility_median_252d",
    "volatility_source",
    "is_high_vol",
    "volatility_vs_1y_median",
    "market_structure_regime",
    "source",
    "adjustment",
]

EXPECTED_LONG_COLUMNS = [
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


def _make_daily_prices(
    closes: list[float],
    *,
    start: date = date(2023, 1, 2),
    ma200: list[float | None] | None = None,
    ticker: str = "IVV",
) -> pl.DataFrame:
    dates = [start + timedelta(days=i) for i in range(len(closes))]
    data: dict[str, object] = {
        "ticker": [ticker] * len(closes),
        "trade_date": dates,
        "close": closes,
        "source": ["alpaca_sip"] * len(closes),
        "adjustment": ["all"] * len(closes),
    }
    if ma200 is not None:
        data["moving_average_200d"] = ma200
    return pl.DataFrame(data)


def _make_vix_series(
    values: list[float | None],
    *,
    start: date = date(2023, 1, 2),
    use_available_date: bool = True,
) -> pl.DataFrame:
    dates = [start + timedelta(days=i) for i in range(len(values))]
    col = "available_date" if use_available_date else "observation_date"
    return pl.DataFrame({col: dates, "value": values})


def test_warmup_nulls_for_ma200_and_vol_median_vix_mode() -> None:
    n = 260
    closes = [100.0 + (i % 5) * 0.5 for i in range(n)]
    vix_vals = [15.0 + (i % 3) for i in range(n)]
    prices = _make_daily_prices(closes)
    vix = _make_vix_series(vix_vals)

    result = build_market_structure_regime(prices, vix_series=vix)

    assert result.columns == EXPECTED_WIDE_COLUMNS
    assert result.height == n

    # First 199 sessions (indices 0..198) have null MA200 and trend_is_bull
    assert result["benchmark_ma200"].slice(0, 199).null_count() == 199
    assert result["trend_is_bull"].slice(0, 199).null_count() == 199
    assert result["benchmark_ma200"][199] is not None
    assert result["trend_is_bull"][199] is not None

    # First 251 sessions (indices 0..250) have null 252d vol median, is_high_vol, r4, layer_b
    assert result["volatility_median_252d"].slice(0, 251).null_count() == 251
    assert result["is_high_vol"].slice(0, 251).null_count() == 251
    assert result["volatility_vs_1y_median"].slice(0, 251).null_count() == 251
    assert result["market_structure_regime"].slice(0, 251).null_count() == 251

    # Session 251 (252nd session) has full warm-up for both axes
    assert result["volatility_median_252d"][251] is not None
    assert result["is_high_vol"][251] is not None
    assert result["volatility_vs_1y_median"][251] in {"high_volatility", "low_volatility"}
    assert result["market_structure_regime"][251] in {
        "low_vol_bull",
        "high_vol_bull",
        "low_vol_bear",
        "high_vol_bear",
    }
    assert result["volatility_source"].unique().to_list() == ["vix_fred"]


def test_all_four_layer_b_states_produced_with_vix() -> None:
    # 251 warm-up days + 4 target days covering all 4 quadrants
    warmup_closes = [100.0] * 251
    warmup_ma200 = [100.0] * 251
    warmup_vix = [20.0] * 251

    # 4 target days:
    # 0: close=110 > ma200=100 (bull), vix=15 <= median=20 (low vol) -> low_vol_bull
    # 1: close=110 > ma200=100 (bull), vix=30 > median=20 (high vol) -> high_vol_bull
    # 2: close=90 <= ma200=100 (bear), vix=15 <= median=20 (low vol) -> low_vol_bear
    # 3: close=90 <= ma200=100 (bear), vix=30 > median=20 (high vol) -> high_vol_bear
    closes = warmup_closes + [110.0, 110.0, 90.0, 90.0]
    ma200 = warmup_ma200 + [100.0, 100.0, 100.0, 100.0]
    vix_vals = warmup_vix + [15.0, 30.0, 15.0, 30.0]

    prices = _make_daily_prices(closes, ma200=ma200)
    vix = _make_vix_series(vix_vals, use_available_date=False)

    result = build_market_structure_regime(prices, vix_series=vix)
    tail = result.tail(4)

    assert tail["trend_is_bull"].to_list() == [True, True, False, False]
    assert tail["is_high_vol"].to_list() == [False, True, False, True]
    assert tail["volatility_vs_1y_median"].to_list() == [
        "low_volatility",
        "high_volatility",
        "low_volatility",
        "high_volatility",
    ]
    assert tail["market_structure_regime"].to_list() == [
        "low_vol_bull",
        "high_vol_bull",
        "low_vol_bear",
        "high_vol_bear",
    ]


def test_realized_vol_only_mode_without_vix() -> None:
    # Small windows so we can assert exact warm-up and both vol regimes cleanly
    n = 40
    # Calm alternating moves, then sharp spike in last 5 days
    closes = [100.0 + (0.2 if i % 2 == 0 else -0.2) for i in range(35)] + [
        105.0,
        95.0,
        108.0,
        92.0,
        112.0,
    ]
    ma200 = [100.0] * n
    prices = _make_daily_prices(closes, ma200=ma200)

    result = build_market_structure_regime(
        prices,
        vix_series=None,
        vol_median_window=10,
        realized_vol_window=5,
    )

    assert result["vix_close"].null_count() == n
    assert result["vix_available_date"].null_count() == n
    assert result["volatility_source"].unique().to_list() == ["ivv_realized_21d"]

    # pct_change() is null on index 0; rolling_std(window=5) first non-null at index 5.
    assert result["realized_vol_21d"].slice(0, 5).null_count() == 5
    assert result["realized_vol_21d"][5] is not None
    # rolling_median(window=10) over realized_vol_21d first non-null at index 5 + 9 = 14.
    assert result["volatility_median_252d"].slice(0, 14).null_count() == 14
    assert result["volatility_median_252d"][14] is not None
    assert result["volatility_vs_1y_median"][14] == "low_volatility"
    # Final day has large realized vol spike and close=112 > ma200=100
    assert result["volatility_vs_1y_median"][-1] == "high_volatility"
    assert result["market_structure_regime"][-1] == "high_vol_bull"


def test_strictly_trailing_median_has_no_lookahead_bias() -> None:
    n_base = 260
    closes_base = [100.0 + (i % 4) for i in range(n_base)]
    ma200_base = [100.0] * n_base
    vix_base = [15.0 + (i % 5) for i in range(n_base)]

    base_result = build_market_structure_regime(
        _make_daily_prices(closes_base, ma200=ma200_base),
        vix_series=_make_vix_series(vix_base),
    )

    # Append 200 future sessions with extreme VIX=90.0; past rows must be bit-for-bit identical
    n_future = 200
    closes_ext = closes_base + [80.0] * n_future
    ma200_ext = ma200_base + [100.0] * n_future
    vix_ext = vix_base + [90.0] * n_future

    ext_result = build_market_structure_regime(
        _make_daily_prices(closes_ext, ma200=ma200_ext),
        vix_series=_make_vix_series(vix_ext),
    )

    ext_prefix = ext_result.head(n_base)
    assert ext_prefix["volatility_median_252d"].to_list() == base_result[
        "volatility_median_252d"
    ].to_list()
    assert ext_prefix["is_high_vol"].to_list() == base_result["is_high_vol"].to_list()
    assert ext_prefix["volatility_vs_1y_median"].to_list() == base_result[
        "volatility_vs_1y_median"
    ].to_list()
    assert ext_prefix["market_structure_regime"].to_list() == base_result[
        "market_structure_regime"
    ].to_list()


def test_vix_backward_asof_join_respects_available_date_and_skips_nulls() -> None:
    closes = [105.0] * 6
    ma200 = [100.0] * 6
    prices = _make_daily_prices(closes, ma200=ma200, start=date(2024, 1, 1))
    # VIX available on Jan 2 (value=18), null on Jan 3, value=24 on Jan 5
    vix = pl.DataFrame(
        {
            "available_date": [
                date(2024, 1, 2),
                date(2024, 1, 3),
                date(2024, 1, 5),
            ],
            "value": [18.0, None, 24.0],
        }
    )

    result = build_market_structure_regime(
        prices, vix_series=vix, vol_median_window=3, realized_vol_window=2
    )

    # Jan 1: no prior VIX -> null
    # Jan 2, 3, 4: latest non-null VIX is Jan 2 (18.0)
    # Jan 5, 6: latest non-null VIX is Jan 5 (24.0)
    assert result["vix_close"].to_list() == [None, 18.0, 18.0, 18.0, 24.0, 24.0]
    assert result["vix_available_date"].to_list() == [
        None,
        date(2024, 1, 2),
        date(2024, 1, 2),
        date(2024, 1, 2),
        date(2024, 1, 5),
        date(2024, 1, 5),
    ]
    # First 3 non-null VIX values are indices 1, 2, 3 -> median available starting at index 3
    assert result["volatility_median_252d"].to_list() == [
        None,
        None,
        None,
        18.0,
        18.0,
        24.0,
    ]
    assert result["is_high_vol"].to_list() == [None, None, None, False, True, False]


def test_null_or_nonpositive_ma200_produces_null_trend_and_layer_b() -> None:
    prices = _make_daily_prices(
        [110.0, 110.0, 110.0, 110.0],
        ma200=[None, 0.0, -5.0, 100.0],
    )
    vix = _make_vix_series([20.0, 20.0, 15.0, 15.0])

    result = build_market_structure_regime(
        prices, vix_series=vix, vol_median_window=2, realized_vol_window=2
    )

    assert result["trend_is_bull"].to_list() == [None, None, None, True]
    assert result["market_structure_regime"].to_list() == [
        None,
        None,
        None,
        "low_vol_bull",
    ]


def test_market_structure_to_long_regimes_schema_values_and_uniqueness() -> None:
    closes = [100.0] * 3 + [110.0, 110.0, 90.0, 90.0]
    ma200 = [100.0] * 7
    # Trailing 3-day medians from index 2..6:
    # idx 2: [20, 20, 20] -> med 20 (20 > 20 False)
    # idx 3: [20, 20, 15] -> med 20 (15 > 20 False -> low_vol_bull)
    # idx 4: [20, 15, 30] -> med 20 (30 > 20 True  -> high_vol_bull)
    # idx 5: [15, 30, 15] -> med 15 (15 > 15 False -> low_vol_bear)
    # idx 6: [30, 15, 35] -> med 30 (35 > 30 True  -> high_vol_bear)
    vix_vals = [20.0, 20.0, 20.0, 15.0, 30.0, 15.0, 35.0]

    wide = build_market_structure_regime(
        _make_daily_prices(closes, ma200=ma200),
        vix_series=_make_vix_series(vix_vals),
        vol_median_window=3,
        realized_vol_window=2,
    )
    long_df = market_structure_to_long_regimes(wide)

    assert long_df.columns == EXPECTED_LONG_COLUMNS
    assert long_df.height == wide.height * 2
    assert not long_df.select(
        pl.struct("indicator", "observation_date").is_duplicated().any()
    ).item()

    r4 = long_df.filter(pl.col("indicator") == VOLATILITY_VS_MEDIAN_INDICATOR).sort(
        "observation_date"
    )
    assert r4["is_on"].to_list() == [None, None, False, False, True, False, True]
    assert r4["regime"].to_list() == [
        None,
        None,
        "low_volatility",
        "low_volatility",
        "high_volatility",
        "low_volatility",
        "high_volatility",
    ]
    assert r4["indicator_value"][3] == pytest.approx(15.0 / 20.0 - 1.0)
    assert r4["indicator_value"][4] == pytest.approx(30.0 / 20.0 - 1.0)

    layer_b = long_df.filter(pl.col("indicator") == MARKET_STRUCTURE_INDICATOR).sort(
        "observation_date"
    )
    # Warm-up indices 0, 1 have null is_on and null regime (even though trend_is_bull is False)
    assert layer_b["is_on"].to_list() == [None, None, False, True, False, False, False]
    assert layer_b["regime"].to_list() == [
        None,
        None,
        "low_vol_bear",
        "low_vol_bull",
        "high_vol_bull",
        "low_vol_bear",
        "high_vol_bear",
    ]
    assert layer_b["indicator_value"][3] == pytest.approx(0.10)
    assert layer_b["indicator_value"][5] == pytest.approx(-0.10)
