from __future__ import annotations

from datetime import date, timedelta

import polars as pl
import pytest

from stock_analysis.market_data.build_macro_regime import (
    MACRO_REGIME_INDICATOR,
    CREDIT_SPREAD_STRESS_INDICATOR,
    RATE_DIRECTION_10Y_INDICATOR,
    FED_LIQUIDITY_INDICATOR,
    VALID_MACRO_REGIMES,
    build_macro_regime,
    extract_first_release_series,
    macro_regime_to_long_regimes,
)
from stock_analysis.market_data.build_market_regimes import attach_rebalance_regimes


def _weekdays(start: date, count: int) -> list[date]:
    days: list[date] = []
    current = start
    while len(days) < count:
        if current.weekday() < 5:
            days.append(current)
        current += timedelta(days=1)
    return days


def _daily_series(
    dates: list[date],
    values: list[float | None],
) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "observation_date": dates,
            "available_date": dates,
            "value": values,
        },
        schema={
            "observation_date": pl.Date,
            "available_date": pl.Date,
            "value": pl.Float64,
        },
    )


def _monthly_alfred_series(
    start_year: int,
    start_month: int,
    values: list[float],
    *,
    release_lag_days: int = 15,
) -> pl.DataFrame:
    obs_dates: list[date] = []
    avail_dates: list[date] = []
    year, month = start_year, start_month
    for _ in values:
        obs = date(year, month, 1)
        next_year = year + (1 if month == 12 else 0)
        next_month = 1 if month == 12 else month + 1
        avail = date(next_year, next_month, 1) + timedelta(days=release_lag_days - 1)
        obs_dates.append(obs)
        avail_dates.append(avail)
        year, month = next_year, next_month
    return pl.DataFrame(
        {
            "observation_date": obs_dates,
            "available_date": avail_dates,
            "value": values,
        },
        schema={
            "observation_date": pl.Date,
            "available_date": pl.Date,
            "value": pl.Float64,
        },
    )


def test_extract_first_release_series_keeps_earliest_release_and_drops_revisions() -> None:
    raw = pl.DataFrame(
        {
            "observation_date": [
                date(2020, 1, 1),  # null early row should be ignored
                date(2020, 1, 1),  # first valid release
                date(2020, 1, 1),  # later revision (must be ignored)
                date(2020, 2, 1),  # first release
                date(2020, 3, 1),  # released on same day as 2020-02-01 (newer obs wins)
            ],
            "available_date": [
                date(2020, 2, 10),
                date(2020, 2, 15),
                date(2020, 3, 15),
                date(2020, 3, 20),
                date(2020, 3, 20),
            ],
            "value": [None, 100.0, 112.5, 101.0, 103.5],
        }
    )

    result = extract_first_release_series(raw)

    assert result.columns == ["observation_date", "available_date", "value"]
    assert result["observation_date"].to_list() == [
        date(2020, 1, 1),
        date(2020, 3, 1),
    ]
    assert result["available_date"].to_list() == [
        date(2020, 2, 15),
        date(2020, 3, 20),
    ]
    assert result["value"].to_list() == pytest.approx([100.0, 103.5])


def test_extract_first_release_series_supports_realtime_start_column() -> None:
    raw = pl.DataFrame(
        {
            "observation_date": [date(2021, 1, 1), date(2021, 1, 1)],
            "realtime_start": [date(2021, 3, 10), date(2021, 2, 12)],
            "value": [205.0, 200.0],
        }
    )

    result = extract_first_release_series(raw)

    assert result.height == 1
    assert result["available_date"][0] == date(2021, 2, 12)
    assert result["value"][0] == pytest.approx(200.0)


def test_build_macro_regime_produces_all_four_layer_a_buckets() -> None:
    # 1,400 weekdays (~5.4 years) so default 756d credit median warms up cleanly,
    # leaving ~644 days across Goldilocks, Reflation, Tightening, and Crisis.
    dates = _weekdays(date(2018, 1, 2), 1400)
    n = len(dates)

    # Phase boundaries (indices into `dates`):
    #   0..799:   warm-up + Goldilocks (755..799)
    #   800..999: Reflation (rising rates, sticky/rising CPI, positive growth, calm credit)
    #   1000..1199: Tightening (contracting growth, elevated rates/inflation, HY OAS < 5.0)
    #   1200..1399: Crisis (HY OAS >= 5.0, and also deep negative CFNAI)
    walcl = [6_000_000.0 + i * 500.0 for i in range(n)]
    wtregen = [400_000.0] * n
    rrp = [100.0] * n
    dgs10: list[float | None] = []
    dfii10: list[float | None] = []
    t10y2y: list[float | None] = []
    hy_oas: list[float | None] = []

    for i in range(n):
        if i < 800:
            # Falling rates, calm credit
            dgs10.append(3.0 - 0.001 * i)
            dfii10.append(1.0 - 0.0005 * i)
            t10y2y.append(0.8)
            hy_oas.append(3.2 if i < 755 else 3.0)
        elif i < 1000:
            # Rising rates, calm credit (below trailing median 3.2)
            dgs10.append(2.2 + 0.01 * (i - 800))
            dfii10.append(0.6 + 0.005 * (i - 800))
            t10y2y.append(1.2)
            hy_oas.append(2.9)
        elif i < 1200:
            # Tightening: rates stay elevated/rising, HY OAS modestly above median (< 5.0)
            dgs10.append(4.2 + 0.002 * (i - 1000))
            dfii10.append(1.6 + 0.001 * (i - 1000))
            t10y2y.append(-0.3)
            hy_oas.append(3.8)
            walcl[i] = walcl[999] - (i - 1000) * 1500.0
        else:
            # Crisis: HY OAS spikes above 5.0%
            dgs10.append(3.5 - 0.005 * (i - 1200))
            dfii10.append(1.2 - 0.002 * (i - 1200))
            t10y2y.append(-0.6)
            hy_oas.append(6.5)
            walcl[i] = walcl[1199] - (i - 1200) * 1000.0

    # Monthly series from 2016-01 through 2023-12 (96 months)
    # Calendar dates for phase transitions:
    #   dates[755] ~= 2020-11-24 (Goldilocks)
    #   dates[800] ~= 2021-01-26 (Reflation)
    #   dates[1000] ~= 2021-11-02 (Tightening)
    #   dates[1200] ~= 2022-08-09 (Crisis)
    cfnai_vals: list[float] = []
    cpi_vals: list[float] = []
    indpro_vals: list[float] = []

    cpi_level = 240.0
    indpro_level = 100.0
    year, month = 2016, 1
    for _ in range(96):
        obs = date(year, month, 1)
        if obs < date(2021, 1, 1):
            # Goldilocks: positive growth, benign ~1.8% YoY inflation (decelerating)
            cfnai_vals.append(0.35)
            cpi_level *= 1.0012
            indpro_level *= 1.002
        elif obs < date(2021, 10, 1):
            # Reflation: strong growth, accelerating/sticky >3% YoY inflation
            cfnai_vals.append(0.50)
            cpi_level *= 1.006
            indpro_level *= 1.003
        elif obs < date(2022, 8, 1):
            # Tightening: mildly negative growth (not crisis < -0.7), sticky inflation
            cfnai_vals.append(-0.25)
            cpi_level *= 1.005
            indpro_level *= 0.998
        else:
            # Crisis: deep contraction
            cfnai_vals.append(-1.20)
            cpi_level *= 1.001
            indpro_level *= 0.992

        cpi_vals.append(cpi_level)
        indpro_vals.append(indpro_level)
        year = year + (1 if month == 12 else 0)
        month = 1 if month == 12 else month + 1

    fred_series = {
        "WALCL": _daily_series(dates, walcl),
        "WTREGEN": _daily_series(dates, wtregen),
        "RRPONTSYD": _daily_series(dates, rrp),
        "DGS10": _daily_series(dates, dgs10),
        "DFII10": _daily_series(dates, dfii10),
        "T10Y2Y": _daily_series(dates, t10y2y),
        "BAMLH0A0HYM2": _daily_series(dates, hy_oas),
        "CFNAI": _monthly_alfred_series(2016, 1, cfnai_vals),
        "CPIAUCSL": _monthly_alfred_series(2016, 1, cpi_vals),
        "INDPRO": _monthly_alfred_series(2016, 1, indpro_vals),
    }

    macro = build_macro_regime(pl.Series("observation_date", dates), fred_series)

    assert macro.height == n
    observed_regimes = set(
        macro.filter(pl.col(MACRO_REGIME_INDICATOR).is_not_null())[MACRO_REGIME_INDICATOR].to_list()
    )
    assert observed_regimes == VALID_MACRO_REGIMES

    # Spot-check each phase well after transition lag
    assert macro[MACRO_REGIME_INDICATOR][780] == "goldilocks"
    assert macro[MACRO_REGIME_INDICATOR][950] == "reflation"
    assert macro[MACRO_REGIME_INDICATOR][1150] == "tightening"
    assert macro[MACRO_REGIME_INDICATOR][1350] == "crisis"

    # Verify Pillar 1 RRPONTSYD scaling (Billions -> Millions USD)
    assert macro["net_liquidity"][0] == pytest.approx(
        6_000_000.0 - 400_000.0 - 100.0 * 1000.0
    )


def test_crisis_triggered_by_credit_stress_and_growth_crisis_below_hy_threshold() -> None:
    dates = _weekdays(date(2022, 1, 3), 25)
    fred_series = {
        "DGS10": _daily_series(dates, [3.0] * 25),
        "BAMLH0A0HYM2": _daily_series(dates, [3.0] * 20 + [4.2] * 5),
        "T10YIE": _daily_series(dates, [2.0] * 25),
        "CFNAI": _monthly_alfred_series(2021, 9, [-0.9, -0.9, -0.9, -0.9, -0.9]),
    }

    macro = build_macro_regime(
        pl.DataFrame({"observation_date": dates}),
        fred_series,
        credit_median_window=5,
        rate_change_window=5,
        liquidity_change_window=5,
    )

    # Last rows have hy_oas=4.2 (< 5.0 threshold) > median 3.0 -> hy_oas_stress=True
    # and cfnai_ma3=-0.9 < -0.7 -> growth_crisis=True => crisis.
    assert macro["hy_oas_stress"][20] is True
    assert macro["growth_crisis"][20] is True
    assert macro[MACRO_REGIME_INDICATOR][20] == "crisis"


def test_soft_patch_fallback_depends_on_liquidity_expanding() -> None:
    dates = _weekdays(date(2022, 1, 3), 20)
    base_series = {
        "DGS10": _daily_series(dates, [3.0 - 0.01 * i for i in range(20)]),
        "BAMLH0A0HYM2": _daily_series(dates, [3.5] * 10 + [3.0] * 10),
        "T10YIE": _daily_series(dates, [2.2 - 0.01 * i for i in range(20)]),
        "CFNAI": _monthly_alfred_series(2021, 9, [-0.2, -0.2, -0.2, -0.2, -0.2]),
    }

    # With expanding liquidity -> soft patch classified as goldilocks
    expanding = dict(base_series)
    expanding["WALCL"] = _daily_series(dates, [6_000_000.0 + 10_000.0 * i for i in range(20)])
    expanding["WTREGEN"] = _daily_series(dates, [400_000.0] * 20)
    macro_expanding = build_macro_regime(
        pl.Series("observation_date", dates),
        expanding,
        credit_median_window=5,
        rate_change_window=5,
        liquidity_change_window=5,
    )
    assert macro_expanding["growth_expanding"][15] is False
    assert macro_expanding["liquidity_expanding"][15] is True
    assert macro_expanding[MACRO_REGIME_INDICATOR][15] == "goldilocks"

    # Without liquidity data (null) -> soft patch falls back to tightening
    macro_no_liq = build_macro_regime(
        pl.Series("observation_date", dates),
        base_series,
        credit_median_window=5,
        rate_change_window=5,
        liquidity_change_window=5,
    )
    assert macro_no_liq["liquidity_expanding"][15] is None
    assert macro_no_liq[MACRO_REGIME_INDICATOR][15] == "tightening"


def test_credit_median_is_strictly_trailing_no_future_leakage() -> None:
    base_dates = _weekdays(date(2020, 1, 2), 60)
    extended_dates = _weekdays(date(2020, 1, 2), 120)

    base_hy = [3.0 + (i % 5) * 0.1 for i in range(60)]
    extended_hy = base_hy + [25.0] * 60  # Extreme future credit spike

    base_series = {
        "DGS10": _daily_series(base_dates, [2.5 + 0.01 * i for i in range(60)]),
        "BAMLH0A0HYM2": _daily_series(base_dates, base_hy),
        "T10YIE": _daily_series(base_dates, [2.0] * 60),
        "CFNAI": _monthly_alfred_series(2019, 9, [0.2] * 12),
    }
    extended_series = {
        "DGS10": _daily_series(extended_dates, [2.5 + 0.01 * i for i in range(120)]),
        "BAMLH0A0HYM2": _daily_series(extended_dates, extended_hy),
        "T10YIE": _daily_series(extended_dates, [2.0] * 120),
        "CFNAI": _monthly_alfred_series(2019, 9, [0.2] * 15),
    }

    base_macro = build_macro_regime(
        pl.Series("observation_date", base_dates),
        base_series,
        credit_median_window=20,
        rate_change_window=10,
        liquidity_change_window=10,
    )
    extended_macro = build_macro_regime(
        pl.Series("observation_date", extended_dates),
        extended_series,
        credit_median_window=20,
        rate_change_window=10,
        liquidity_change_window=10,
    ).head(60)

    for col in [
        "hy_oas_median_756d",
        "hy_oas_stress",
        CREDIT_SPREAD_STRESS_INDICATOR,
        MACRO_REGIME_INDICATOR,
    ]:
        assert extended_macro[col].to_list() == base_macro[col].to_list()


def test_warmup_nulls_and_missing_optional_series_are_preserved() -> None:
    dates = _weekdays(date(2021, 1, 4), 25)
    fred_series = {
        "WALCL": _daily_series(dates, [7_000_000.0 + 1000.0 * i for i in range(25)]),
        "WTREGEN": _daily_series(dates, [500_000.0] * 25),
        # RRPONTSYD intentionally omitted (pre-2013 null treated as 0.0)
        "DGS10": _daily_series(dates, [1.5 + 0.02 * i for i in range(25)]),
        "BAMLH0A0HYM2": _daily_series(dates, [3.2] * 25),
        "T10YIE": _daily_series(dates, [2.1 + 0.01 * i for i in range(25)]),
        # CFNAI and CPIAUCSL omitted -> fallback to INDPRO and T10YIE
        "INDPRO": _monthly_alfred_series(2019, 1, [100.0 + i * 0.5 for i in range(30)]),
    }

    macro = build_macro_regime(
        pl.Series("observation_date", dates),
        fred_series,
        credit_median_window=10,
        rate_change_window=6,
        liquidity_change_window=6,
    )

    # First 6 rows (0..5) must have null for 6-day shifts
    assert macro["net_liquidity_change_126d_pct"].slice(0, 6).null_count() == 6
    assert macro["liquidity_expanding"].slice(0, 6).null_count() == 6
    assert macro[FED_LIQUIDITY_INDICATOR].slice(0, 6).null_count() == 6
    assert macro["dgs10_change_126d"].slice(0, 6).null_count() == 6
    assert macro["rates_rising"].slice(0, 6).null_count() == 6
    assert macro[RATE_DIRECTION_10Y_INDICATOR].slice(0, 6).null_count() == 6

    # First 9 rows (0..8) must have null for 10-day trailing credit median
    assert macro["hy_oas_median_756d"].slice(0, 9).null_count() == 9
    assert macro["hy_oas_stress"].slice(0, 9).null_count() == 9
    assert macro[CREDIT_SPREAD_STRESS_INDICATOR].slice(0, 9).null_count() == 9
    assert macro[MACRO_REGIME_INDICATOR].slice(0, 9).null_count() == 9

    # Row 9 onward has all required signals via INDPRO + T10YIE fallbacks
    assert macro["net_liquidity"][0] == pytest.approx(6_500_000.0)
    assert macro["growth_expanding"][9] is True
    assert macro["growth_crisis"][9] is False
    assert macro["inflation_rising_or_sticky"][9] is True
    assert macro[MACRO_REGIME_INDICATOR][9] == "reflation"

    # Empty fred_series produces valid all-null columns without raising
    empty_macro = build_macro_regime(pl.Series("observation_date", dates), {})
    assert empty_macro.height == len(dates)
    assert empty_macro[MACRO_REGIME_INDICATOR].null_count() == len(dates)
    assert empty_macro["net_liquidity"].null_count() == len(dates)


def test_macro_regime_to_long_regimes_schema_and_uniqueness() -> None:
    dates = _weekdays(date(2022, 1, 3), 20)
    fred_series = {
        "WALCL": _daily_series(dates, [7_000_000.0 + 1000.0 * i for i in range(20)]),
        "WTREGEN": _daily_series(dates, [500_000.0] * 20),
        "RRPONTSYD": _daily_series(dates, [200.0] * 20),
        "DGS10": _daily_series(dates, [2.0 - 0.02 * i for i in range(20)]),
        "BAMLH0A0HYM2": _daily_series(dates, [3.0] * 15 + [6.0] * 5),
        "T10YIE": _daily_series(dates, [2.0 - 0.01 * i for i in range(20)]),
        "CFNAI": _monthly_alfred_series(2021, 9, [0.3] * 6),
    }

    macro = build_macro_regime(
        pl.Series("observation_date", dates),
        fred_series,
        credit_median_window=5,
        rate_change_window=5,
        liquidity_change_window=5,
    )
    long_df = macro_regime_to_long_regimes(macro)

    assert long_df.columns == [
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
    assert long_df.schema == {
        "observation_date": pl.Date,
        "indicator": pl.String,
        "benchmark_ticker": pl.String,
        "benchmark_close": pl.Float64,
        "benchmark_ma200": pl.Float64,
        "indicator_value": pl.Float64,
        "is_on": pl.Boolean,
        "regime": pl.String,
        "source": pl.String,
        "adjustment": pl.String,
    }
    assert long_df.height == 4 * len(dates)
    assert not long_df.select(["indicator", "observation_date"]).is_duplicated().any()
    assert set(long_df["indicator"].unique().to_list()) == {
        CREDIT_SPREAD_STRESS_INDICATOR,
        RATE_DIRECTION_10Y_INDICATOR,
        FED_LIQUIDITY_INDICATOR,
        MACRO_REGIME_INDICATOR,
    }
    assert long_df["benchmark_ticker"].null_count() == long_df.height
    assert long_df["benchmark_close"].null_count() == long_df.height
    assert long_df["benchmark_ma200"].null_count() == long_df.height
    assert long_df["source"].unique().to_list() == ["fred"]
    assert long_df["adjustment"].unique().to_list() == ["none"]

    layer_a_rows = long_df.filter(pl.col("indicator") == MACRO_REGIME_INDICATOR).sort(
        "observation_date"
    )
    # Warm-up null preserved in is_on
    assert layer_a_rows["regime"][0] is None
    assert layer_a_rows["is_on"][0] is None
    # Goldilocks -> is_on=True; Crisis -> is_on=False
    assert layer_a_rows["regime"][10] == "goldilocks"
    assert layer_a_rows["is_on"][10] is True
    assert layer_a_rows["indicator_value"][10] == pytest.approx(3.0)
    assert layer_a_rows["regime"][18] == "crisis"
    assert layer_a_rows["is_on"][18] is False
    assert layer_a_rows["indicator_value"][18] == pytest.approx(6.0)

    # Compatible with attach_rebalance_regimes from build_market_regimes.py
    rebalances = pl.DataFrame({"strategy_date": [dates[11], dates[19]]})
    attached = attach_rebalance_regimes(
        rebalances, long_df, indicator=MACRO_REGIME_INDICATOR
    )
    assert attached[MACRO_REGIME_INDICATOR].to_list() == ["goldilocks", "crisis"]
