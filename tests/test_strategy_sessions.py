from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta

import numpy as np
import polars as pl
import pytest

from stock_analysis.backtest import add_strategy_scores, build_rebalance_panel
from stock_analysis.strategies import (
    CANNIBAL_V1,
    GROWTH_V1,
    MOMENTUM_V1,
    QUALITY_V1,
    QVM_TREND_V1,
    QVM_V1,
    STRATEGY_DEFINITIONS,
    SWING_V1,
    SWING_V2,
    VALUE_FSCORE_V1,
    add_strategy_state,
    score_strategy_sessions,
)
from stock_analysis.watchlist.score_watchlist_strategies import QUALITY_WEIGHTS

D = date(2024, 9, 30)


def _features(rows: list[dict[str, object]]) -> pl.DataFrame:
    defaults: dict[str, object] = {
        "sector": "A",
        "period_end": date(2024, 3, 31),
        "filing_date": date(2024, 5, 1),
        "common_shares_outstanding": 100.0,
        "fcf_ttm": 100.0,
        "gross_profitability": 0.5,
        "fcf_margin": 0.5,
        "piotroski_f_score": 5.0,
        "roa_ttm": 0.5,
        "revenue_acceleration": 0.5,
        "sloan_accruals_flag": False,
    }
    return pl.DataFrame(
        [{**defaults, **row} for row in rows],
        schema_overrides={column: pl.Float64 for column in (*QUALITY_WEIGHTS, "fcf_ttm")},
    )


def _prices(rows: list[dict[str, object]]) -> tuple[pl.DataFrame, pl.DataFrame]:
    defaults: dict[str, object] = {
        "source": "alpaca_sip",
        "median_dollar_volume_63d": 2_000_000.0,
        "momentum_12_1_price_return": 0.1,
        "above_moving_average_200d": True,
    }
    adjusted = pl.DataFrame(
        [{**defaults, "adjustment": "all", **row} for row in rows],
        schema_overrides={"close": pl.Float64, "momentum_12_1_price_return": pl.Float64},
    )
    raw = adjusted.with_columns(pl.lit("raw").alias("adjustment"))
    if any("raw_close" in row for row in rows):
        raw = raw.with_columns(pl.col("raw_close").alias("close"))
    return adjusted.drop("raw_close", strict=False), raw.drop("raw_close", strict=False)


def _sessions(cik: str, closes: list[float], first: date = D - timedelta(days=4)) -> list[dict[str, object]]:
    return [
        {"cik": cik, "ticker": f"T{cik}", "trade_date": first + timedelta(days=i), "close": close}
        for i, close in enumerate(closes)
    ]


@pytest.mark.parametrize("definition", [QUALITY_V1, QVM_V1], ids=lambda d: d.strategy_id)
def test_session_scores_match_quarter_end_panel(definition) -> None:
    definition = replace(definition, minimum_market_cap=0.0)
    features = _features(
        [
            {"cik": "1", "fcf_ttm": 100.0, "gross_profitability": 0.9, "roa_ttm": 0.3},
            {"cik": "2", "fcf_ttm": 50.0, "gross_profitability": 0.4, "piotroski_f_score": 8.0},
            {"cik": "3", "sector": "B", "fcf_ttm": 80.0, "fcf_margin": 0.9},
            {"cik": "4", "sector": "B", "fcf_ttm": 20.0, "roa_ttm": 0.1},
        ]
    )
    adjusted_rows: list[dict[str, object]] = []
    raw_closes = {"1": 16.0, "2": 10.0, "3": 12.0, "4": 8.0}
    for cik, raw_close in raw_closes.items():
        for row in _sessions(cik, [raw_close] * 5):
            # A later 4:1 split: adjusted history is a quarter of the raw close.
            adjusted_rows.append(
                {
                    **row,
                    "close": raw_close / 4,
                    "raw_close": raw_close,
                    "momentum_12_1_price_return": 0.05 * int(cik),
                }
            )
    adjusted, raw = _prices(adjusted_rows)
    assert adjusted["close"].to_list() != raw["close"].to_list()

    sessions = score_strategy_sessions(definition, features, adjusted, raw)
    expected = add_strategy_scores(
        build_rebalance_panel(
            features,
            adjusted,
            raw_company_daily_prices=raw,
            rebalance_dates=[D],
            minimum_market_cap=0.0,
        )
    ).filter(pl.col("strategy") == definition.strategy_id)

    actual = sessions.filter(pl.col("as_of_date") == D).sort("cik")
    expected = expected.sort("cik")
    assert actual["cik"].to_list() == expected["cik"].to_list() == ["1", "2", "3", "4"]
    for actual_column, expected_column in (
        ("strategy_score", "watchlist_score"),
        ("market_cap", "market_cap"),
        ("fcf_yield", "fcf_yield"),
    ):
        assert actual[actual_column].to_list() == pytest.approx(expected[expected_column].to_list())
    assert actual["market_cap"].to_list() == [1600.0, 1000.0, 1200.0, 800.0]
    assert actual["close"].to_list() == [4.0, 2.5, 3.0, 2.0]
    assert actual.columns[:4] == ["strategy_id", "version", "as_of_date", "cik"]


def test_filings_are_used_from_their_filing_date_and_expire() -> None:
    definition = replace(QUALITY_V1, minimum_market_cap=0.0)
    old_filing = date(2024, 5, 1)
    new_filing = date(2024, 9, 10)
    features = _features(
        [
            {"cik": "1", "period_end": date(2024, 3, 31), "filing_date": old_filing},
            {
                "cik": "1",
                "period_end": date(2024, 6, 30),
                "filing_date": new_filing,
                "fcf_ttm": 500.0,
            },
            {"cik": "2", "period_end": date(2024, 3, 31), "filing_date": old_filing},
        ]
    )
    dates = [
        new_filing - timedelta(days=1),
        new_filing,
        old_filing + timedelta(days=180),
        old_filing + timedelta(days=181),
    ]
    rows = [
        {"cik": cik, "ticker": f"T{cik}", "trade_date": d, "close": 10.0}
        for cik in ("1", "2")
        for d in dates
    ]
    adjusted, raw = _prices(rows)

    result = score_strategy_sessions(definition, features, adjusted, raw)
    by_key = {(r["cik"], r["as_of_date"]): r for r in result.iter_rows(named=True)}

    before = by_key[("1", new_filing - timedelta(days=1))]
    assert (before["filing_date"], before["period_end"], before["fcf_ttm"]) == (
        old_filing,
        date(2024, 3, 31),
        100.0,
    )
    on_filing_day = by_key[("1", new_filing)]
    assert (on_filing_day["filing_date"], on_filing_day["fcf_ttm"]) == (new_filing, 500.0)
    assert ("2", old_filing + timedelta(days=180)) in by_key
    assert ("2", old_filing + timedelta(days=181)) not in by_key
    assert ("1", old_filing + timedelta(days=181)) in by_key


def test_opportunity_quantile_ignores_sessions_without_fcf_yield_and_uses_prestart_history() -> None:
    definition = replace(
        QUALITY_V1,
        minimum_market_cap=0.0,
        opportunity_lookback_sessions=4,
        opportunity_minimum_history_sessions=3,
    )
    first = date(2024, 6, 3)
    closes = [10.0, 10.0, 5.0, 6.0, 8.0, 10.0, 20.0]
    # No filing exists for the first session, so its FCF yield is null and must not count.
    features = _features([{"cik": "1", "filing_date": first + timedelta(days=1)}])
    adjusted, raw = _prices(_sessions("1", closes, first))
    start = first + timedelta(days=4)

    full = score_strategy_sessions(definition, features, adjusted, raw)
    assert full["fcf_yield_history_sessions"].to_list() == [1, 2, 3, 4, 4, 4]
    yields = [1.0 / close for close in closes]
    expected = [float(np.quantile(yields[max(i - 3, 1) : i + 1], 0.8)) for i in (3, 4, 5, 6)]
    assert full["fcf_yield_p80_3y"].to_list()[:2] == [None, None]
    assert full["fcf_yield_p80_3y"].to_list()[2:] == pytest.approx(expected)

    from_start = score_strategy_sessions(definition, features, adjusted, raw, start_date=start)
    assert from_start["as_of_date"].min() == start
    assert from_start["fcf_yield_p80_3y"].to_list() == pytest.approx(expected[1:])
    assert from_start["fcf_yield_history_sessions"].to_list() == [4, 4, 4]


def test_score_percentile_ranks_only_eligible_rows_across_sectors() -> None:
    definition = replace(QUALITY_V1, minimum_market_cap=0.0)
    features = _features(
        [
            {"cik": "1", "sector": "A"},
            {
                "cik": "2",
                "sector": "A",
                "gross_profitability": 0.1,
                "fcf_margin": 0.1,
                "piotroski_f_score": 1.0,
                "roa_ttm": 0.1,
                "revenue_acceleration": 0.1,
            },
            {"cik": "3", "sector": "B", "gross_profitability": 0.2, "fcf_margin": 0.2},
            {
                "cik": "4",
                "sector": "B",
                "gross_profitability": 0.9,
                "fcf_margin": 0.9,
                "piotroski_f_score": None,
                "roa_ttm": None,
                "revenue_acceleration": None,
            },
        ]
    )
    rows = [row for cik in ("1", "2", "3", "4") for row in _sessions(cik, [10.0], D)]
    adjusted, raw = _prices(rows)

    result = score_strategy_sessions(definition, features, adjusted, raw).sort("cik")

    assert result["strategy_eligible"].to_list() == [True, True, True, False]
    assert result["strategy_score"].to_list()[:3] == pytest.approx([1.0, 0.5, 0.75])
    assert result["score_percentile"].to_list() == pytest.approx([1.0, 1 / 3, 2 / 3, None])


def test_definitions_with_unimplemented_weights_or_ids_are_rejected() -> None:
    features = _features([{"cik": "1"}])
    adjusted, raw = _prices(_sessions("1", [10.0], D))
    changed_quality = replace(QUALITY_V1, quality_weights={**QUALITY_WEIGHTS, "roa_ttm": 0.3})
    changed_blocks = replace(
        QVM_V1, block_weights={"quality_score": 0.4, "value_score": 0.3, "momentum_score": 0.3}
    )
    for definition in (changed_quality, changed_blocks):
        with pytest.raises(NotImplementedError):
            score_strategy_sessions(definition, features, adjusted, raw)
    with pytest.raises(ValueError, match="strategy_id"):
        score_strategy_sessions(replace(QUALITY_V1, strategy_id="other"), features, adjusted, raw)


def test_growth_scores_gates_and_severe_only_veto() -> None:
    definition = replace(GROWTH_V1, minimum_market_cap=0.0)
    growth_defaults = {
        "revenue_trend_rolling_12_months": 0.30,
        "fcf_margin_trend": 0.01,
        "operating_cash_flow_ttm": 100.0,
        "beneish_m_score_flag": False,
        "altman_z_score_flag": False,
        "cfo_ni_divergence_flag": False,
    }
    features = _features(
        [
            {**growth_defaults, "cik": "1", "revenue_trend_rolling_12_months": 0.50},
            {**growth_defaults, "cik": "2", "revenue_trend_rolling_12_months": 0.05},
            {**growth_defaults, "cik": "3", "operating_cash_flow_ttm": -5.0},
            {**growth_defaults, "cik": "4", "sloan_accruals_flag": True},
            {**growth_defaults, "cik": "5", "beneish_m_score_flag": True},
            {**growth_defaults, "cik": "6", "fcf_margin_trend": None, "gross_profitability": None},
        ]
    )
    rows = [row for cik in "123456" for row in _sessions(cik, [10.0], D)]
    adjusted, raw = _prices(rows)
    adjusted = adjusted.with_columns(
        pl.when(pl.col("cik") == "4").then(None).otherwise(pl.col("momentum_12_1_price_return"))
        .alias("momentum_12_1_price_return")
    )

    result = score_strategy_sessions(definition, features, adjusted, raw).sort("cik")

    assert result["entry_gate"].to_list() == [True, False, False, True, True, True]
    # Minor flags are ignored; only the severe flags veto.
    assert result["forensic_veto"].to_list() == [False, False, False, False, True, False]
    assert result["red_flags"].to_list() == ["", "", "", "", "beneish_m_score_flag", ""]
    # Eligibility needs momentum and >= 3 of the 4 fundamental inputs.
    assert result["strategy_eligible"].to_list() == [True, True, True, False, True, False]
    # cik 1 has the highest revenue growth; other inputs tie (average rank / non-null count).
    assert result["revenue_trend_rolling_12_months_percentile"][0] == 1.0
    assert result["strategy_score"][0] == pytest.approx(
        0.35 * 1.0 + 0.30 * 3 / 5 + 0.15 * 3 / 5 + 0.10 * 3.5 / 6 + 0.10 * 3 / 5
    )
    assert result["score_percentile"][0] == 1.0


def _regimes(rows: list[tuple[date, str]]) -> pl.DataFrame:
    return pl.DataFrame(
        [
            {"observation_date": d, "indicator": "benchmark_above_ma200", "regime": regime}
            for d, regime in rows
        ]
    )


def test_qvm_trend_requires_and_applies_r1_market_brake() -> None:
    definition = replace(QVM_TREND_V1, minimum_market_cap=0.0)
    features = _features(
        [
            {"cik": "1", "fcf_ttm": 100.0, "gross_profitability": 0.9},
            {"cik": "2", "fcf_ttm": 50.0, "gross_profitability": 0.2},
        ]
    )
    d1, d2 = D, D + timedelta(days=1)
    rows = [
        {"cik": cik, "ticker": f"T{cik}", "trade_date": d, "close": 10.0}
        for cik in ("1", "2")
        for d in (d1, d2)
    ]
    adjusted, raw = _prices(rows)

    with pytest.raises(ValueError, match="market_regimes"):
        score_strategy_sessions(definition, features, adjusted, raw)

    # R1 is attached strictly before trade_date: d1 sees (d1 - 1) = above_ma200, d2 sees d1 = below_ma200.
    regimes = _regimes([(d1 - timedelta(days=1), "above_ma200"), (d1, "below_ma200")])
    result = score_strategy_sessions(definition, features, adjusted, raw, market_regimes=regimes)
    qvm_baseline = score_strategy_sessions(
        replace(QVM_V1, minimum_market_cap=0.0), features, adjusted, raw
    )

    day1 = result.filter(pl.col("as_of_date") == d1).sort("cik")
    day2 = result.filter(pl.col("as_of_date") == d2).sort("cik")
    assert day1["entry_gate"].to_list() == [True, True]
    assert day2["entry_gate"].to_list() == [False, False]
    assert day1["strategy_score"].to_list() == pytest.approx(
        qvm_baseline.filter(pl.col("as_of_date") == d1).sort("cik")["strategy_score"].to_list()
    )


def test_momentum_sector_quality_ma50_gates_and_below_ma50_exit() -> None:
    definition = replace(
        MOMENTUM_V1,
        minimum_market_cap=0.0,
        minimum_median_dollar_volume=0.0,
        enter_percentile=0.50,
        exit_percentile=0.20,
    )
    first = date(2024, 6, 1)
    n_days = 66  # indices 0..65; day 64 has valid 63d ret/vol, day 65 tests below_ma50 exit
    eval_day = first + timedelta(days=64)
    exit_day = first + timedelta(days=65)

    # Helper to build a smooth upward series with small alternating noise so vol_63d > 0.
    def _series(start_p: float, end_p: float, *, spike_last: float | None = None, drop_exit: float | None = None) -> list[float]:
        prices = [
            start_p + (end_p - start_p) * (i / 64.0) + (0.05 if i % 2 == 0 else -0.05)
            for i in range(65)
        ]
        if spike_last is not None:
            prices[-1] = spike_last
        prices.append(drop_exit if drop_exit is not None else prices[-1] * 1.005)
        return prices

    # 4 sectors: S1 (best), S2 (2nd), S3 (3rd), S4 (4th, excluded by top_sector_count=3).
    # cik 1 (S1, high quality, passes all gates on eval_day, drops below MA50 on exit_day)
    # cik 2 (S1, low quality -> blocked by minimum_quality_percentile=0.50)
    # cik 3 (S2, overextended > 20% above MA20 -> blocked by max_extension_above_ma20)
    # cik 4 (S3, minor red flag only -> still passes, no veto)
    # cik 5 (S4, 4th sector -> blocked by top_sector_count=3, plus severe red flag veto)
    series_by_cik = {
        "1": _series(10.0, 15.0, drop_exit=10.0),
        "2": _series(10.0, 14.5),
        "3": _series(10.0, 13.0, spike_last=20.0),
        "4": _series(10.0, 12.0),
        "5": _series(10.0, 11.0),
    }
    severe_defaults = {
        "beneish_m_score_flag": False,
        "altman_z_score_flag": False,
        "cfo_ni_divergence_flag": False,
    }
    features = _features(
        [
            {
                **severe_defaults,
                "cik": "1",
                "sector": "S1",
                "gross_profitability": 0.9,
                "fcf_margin": 0.9,
                "piotroski_f_score": 9.0,
                "roa_ttm": 0.9,
                "revenue_acceleration": 0.9,
            },
            {
                **severe_defaults,
                "cik": "2",
                "sector": "S1",
                "gross_profitability": 0.05,
                "fcf_margin": 0.05,
                "piotroski_f_score": 1.0,
                "roa_ttm": 0.05,
                "revenue_acceleration": 0.05,
            },
            {**severe_defaults, "cik": "3", "sector": "S2"},
            {**severe_defaults, "cik": "4", "sector": "S3", "sloan_accruals_flag": True},
            {**severe_defaults, "cik": "5", "sector": "S4", "beneish_m_score_flag": True},
        ]
    )
    price_rows: list[dict[str, object]] = []
    for cik, closes in series_by_cik.items():
        for i, close in enumerate(closes):
            price_rows.append(
                {
                    "cik": cik,
                    "ticker": f"T{cik}",
                    "trade_date": first + timedelta(days=i),
                    "close": close,
                    "moving_average_200d": 9.0,
                }
            )
    adjusted, raw = _prices(price_rows)
    regimes = _regimes([(first, "above_ma200")])

    result = score_strategy_sessions(
        definition,
        features,
        adjusted,
        raw,
        start_date=eval_day,
        end_date=exit_day,
        market_regimes=regimes,
    )
    day_eval = result.filter(pl.col("as_of_date") == eval_day).sort("cik")
    # Strategy score is strictly ret_63d / vol_63d (not blended with quality_score).
    expected_scores = [
        r["ret_63d"] / r["vol_63d"] for r in day_eval.iter_rows(named=True)
    ]
    assert day_eval["strategy_score"].to_list() == pytest.approx(expected_scores)
    assert day_eval["entry_gate"].to_list() == [True, False, False, True, False]
    assert day_eval["forensic_veto"].to_list() == [False, False, False, False, True]
    assert day_eval["below_ma50"].to_list() == [False, False, False, False, False]

    # On exit_day, cik 1 closes at 10.0 (below its ~13.0 MA50) -> below_ma50 triggers exit.
    state = add_strategy_state(definition, result)
    cik1_state = state.filter(pl.col("cik") == "1").sort("as_of_date")
    assert cik1_state["thesis_active"].to_list() == [True, False]
    assert cik1_state["below_ma50"].to_list() == [False, True]
    assert cik1_state["exit_confirmed"].to_list() == [False, True]


def test_swing_pullback_and_reversal_gate() -> None:
    definition = replace(
        SWING_V1,
        minimum_market_cap=0.0,
        minimum_median_dollar_volume=0.0,
    )
    first = date(2024, 6, 1)
    eval_day = first + timedelta(days=64)

    # Base uptrend reaching 20.0 on day 60, then pulling back 5-10% (18.0..19.0) while > MA50 (~15).
    base = [10.0 + 10.0 * (i / 60.0) + (0.04 if i % 2 == 0 else -0.04) for i in range(61)]
    # cik 1: pulls back to 18.2 on day 63, then reverses to 18.8 (> prior_high 18.4) -> 6% pullback, passes!
    c1 = [*base, 19.2, 18.6, 18.2, 18.8]
    # cik 2: pulls back to 18.8 (6% pullback) but lower than prior_high (19.0) and below MA10 -> no reversal!
    c2 = [*base, 19.6, 19.3, 19.0, 18.8]
    # cik 3: shallow 2% pullback (19.6) -> outside [0.05, 0.10]!
    c3 = [*base, 19.8, 19.7, 19.5, 19.6]

    severe_defaults = {
        "beneish_m_score_flag": False,
        "altman_z_score_flag": False,
        "cfo_ni_divergence_flag": False,
    }
    features = _features(
        [
            {**severe_defaults, "cik": "1"},
            {**severe_defaults, "cik": "2"},
            {**severe_defaults, "cik": "3"},
        ]
    )
    price_rows = []
    for cik, closes in (("1", c1), ("2", c2), ("3", c3)):
        for i, close in enumerate(closes):
            price_rows.append(
                {
                    "cik": cik,
                    "ticker": f"T{cik}",
                    "trade_date": first + timedelta(days=i),
                    "close": close,
                    "high": close + 0.1,
                    "moving_average_200d": 9.0,
                }
            )
    adjusted, raw = _prices(price_rows)

    on_result = score_strategy_sessions(
        definition,
        features,
        adjusted,
        raw,
        start_date=eval_day,
        end_date=eval_day,
        market_regimes=_regimes([(first, "above_ma200")]),
    ).sort("cik")
    assert on_result["entry_gate"].to_list() == [True, False, False]
    assert on_result["pullback_from_20d_high"][0] == pytest.approx((20.14 - 18.8) / 20.14)

    off_result = score_strategy_sessions(
        definition,
        features,
        adjusted,
        raw,
        start_date=eval_day,
        end_date=eval_day,
        market_regimes=_regimes([(first, "below_ma200")]),
    ).sort("cik")
    assert off_result["entry_gate"].to_list() == [False, False, False]


def test_swing_v2_stricter_gates_reject_loose_v1_signals() -> None:
    assert STRATEGY_DEFINITIONS["swing@v2"] is SWING_V2
    assert SWING_V2.minimum_quality_percentile == 0.70
    assert SWING_V2.top_sector_count == 3
    with pytest.raises(ValueError, match="max_atr_pct"):
        replace(SWING_V2, max_atr_pct=0.0)

    v1 = replace(SWING_V1, minimum_market_cap=0.0, minimum_median_dollar_volume=0.0)
    v2 = replace(
        SWING_V2,
        minimum_market_cap=0.0,
        minimum_median_dollar_volume=0.0,
        minimum_quality_percentile=0.50,
    )
    first = date(2024, 6, 1)
    eval_day = first + timedelta(days=64)

    fast_base = [
        10.0 + 9.0 * (i / 54.0) + (0.02 if i % 2 == 0 else -0.02) for i in range(55)
    ]
    slow_base = [
        16.5 + 2.5 * (i / 54.0) + (0.02 if i % 2 == 0 else -0.02) for i in range(55)
    ]
    clean_tail = [20.0, 19.4, 18.8, 18.4, 18.2, 18.1, 18.0, 18.0, 18.1, 18.8]
    below_ma10_tail = [20.0, 19.9, 19.8, 19.6, 19.4, 19.0, 18.6, 18.3, 18.2, 18.6]

    # All 6 companies pass swing@v1; only cik 1 passes all swing@v2 gates:
    # 1: clean setup
    # 2: fails relative strength (ret_63d < benchmark_ret_63d)
    # 3: fails volume contraction (_vol_5d >= _vol_20d)
    # 4: fails strict reversal (close > prior_high but close <= MA10)
    # 5: fails strict reversal (intraday low < MA50 * 0.98)
    # 6: fails ATR% cap (_atr_14 / close > 0.04)
    closes_by_cik = {
        "1": [*fast_base, *clean_tail],
        "2": [*slow_base, *clean_tail],
        "3": [*fast_base, *clean_tail],
        "4": [*fast_base, *below_ma10_tail],
        "5": [*fast_base, *clean_tail],
        "6": [*fast_base, *clean_tail],
    }

    severe_defaults = {
        "beneish_m_score_flag": False,
        "altman_z_score_flag": False,
        "cfo_ni_divergence_flag": False,
    }
    features = _features([{**severe_defaults, "cik": cik} for cik in "123456"])

    price_rows: list[dict[str, object]] = []
    for cik, closes in closes_by_cik.items():
        for i, close in enumerate(closes):
            low = close - 0.1
            if cik == "5" and i == 64:
                low = 15.0
            elif cik == "6" and i >= 50:
                low = close - 1.2
            volume = 1000.0 if i < 60 else (2000.0 if cik == "3" else 500.0)
            price_rows.append(
                {
                    "cik": cik,
                    "ticker": f"T{cik}",
                    "trade_date": first + timedelta(days=i),
                    "close": close,
                    "high": close + 0.1,
                    "low": low,
                    "volume": volume,
                    "moving_average_200d": 9.0,
                }
            )
    adjusted, raw = _prices(price_rows)

    # Benchmark gains ~30% over 63 sessions (observed strictly before eval_day).
    regimes = pl.DataFrame(
        [
            {
                "observation_date": first + timedelta(days=i),
                "indicator": "benchmark_above_ma200",
                "regime": "above_ma200",
                "benchmark_close": 100.0 + 30.0 * (i / 63.0),
            }
            for i in range(65)
        ]
    )

    v1_result = score_strategy_sessions(
        v1,
        features,
        adjusted,
        raw,
        start_date=eval_day,
        end_date=eval_day,
        market_regimes=regimes,
    ).sort("cik")
    assert v1_result["entry_gate"].to_list() == [True, True, True, True, True, True]

    v2_result = score_strategy_sessions(
        v2,
        features,
        adjusted,
        raw,
        start_date=eval_day,
        end_date=eval_day,
        market_regimes=regimes,
    ).sort("cik")
    assert v2_result["entry_gate"].to_list() == [True, False, False, False, False, False]


def test_value_fscore_scores_and_gates() -> None:
    definition = replace(VALUE_FSCORE_V1, minimum_market_cap=0.0)
    severe_defaults = {
        "beneish_m_score_flag": False,
        "altman_z_score_flag": False,
        "cfo_ni_divergence_flag": False,
    }
    features = _features(
        [
            {**severe_defaults, "cik": "1", "fcf_ttm": 200.0, "piotroski_f_score": 8.0},
            {**severe_defaults, "cik": "2", "fcf_ttm": 100.0, "piotroski_f_score": 6.0},
            {**severe_defaults, "cik": "3", "fcf_ttm": -50.0, "piotroski_f_score": 9.0},
            {**severe_defaults, "cik": "4", "fcf_ttm": 150.0, "piotroski_f_score": None},
            {
                **severe_defaults,
                "cik": "5",
                "fcf_ttm": 120.0,
                "piotroski_f_score": 7.0,
                "altman_z_score_flag": True,
            },
        ]
    )
    rows = [row for cik in "12345" for row in _sessions(cik, [10.0], D)]
    adjusted, raw = _prices(rows)

    result = score_strategy_sessions(definition, features, adjusted, raw).sort("cik")

    assert result["strategy_eligible"].to_list() == [True, True, True, False, True]
    assert result["entry_gate"].to_list() == [True, False, False, False, True]
    assert result["forensic_veto"].to_list() == [False, False, False, False, True]
    # cik 1 has highest fcf_yield (5/5 = 1.0) and 2nd highest f_score (3/4 = 0.75).
    assert result["strategy_score"][0] == pytest.approx(0.60 * 1.0 + 0.40 * 0.75)


def test_cannibal_scores_and_gates() -> None:
    definition = replace(CANNIBAL_V1, minimum_market_cap=0.0)
    severe_defaults = {
        "beneish_m_score_flag": False,
        "altman_z_score_flag": False,
        "cfo_ni_divergence_flag": False,
    }
    # net_share_issuance > 0 means buybacks (falling share count); < 0 means dilution.
    features = _features(
        [
            {**severe_defaults, "cik": "1", "fcf_ttm": 200.0, "net_share_issuance": 0.08},
            {**severe_defaults, "cik": "2", "fcf_ttm": 100.0, "net_share_issuance": 0.01},
            {**severe_defaults, "cik": "3", "fcf_ttm": -20.0, "net_share_issuance": 0.05},
            {**severe_defaults, "cik": "4", "fcf_ttm": 150.0, "net_share_issuance": None},
            {
                **severe_defaults,
                "cik": "5",
                "fcf_ttm": 120.0,
                "net_share_issuance": 0.04,
                "cfo_ni_divergence_flag": True,
            },
            {**severe_defaults, "cik": "6", "fcf_ttm": 180.0, "net_share_issuance": -0.05},
        ]
    )
    rows = [row for cik in "123456" for row in _sessions(cik, [10.0], D)]
    adjusted, raw = _prices(rows)

    result = score_strategy_sessions(definition, features, adjusted, raw).sort("cik")

    assert result["strategy_eligible"].to_list() == [True, True, True, False, True, True]
    assert result["entry_gate"].to_list() == [True, False, False, False, True, False]
    assert result["forensic_veto"].to_list() == [False, False, False, False, True, False]
    # cik 1 has highest buyback (0.08 -> 5/5 = 1.0) and highest fcf_yield (6/6 = 1.0).
    assert result["strategy_score"][0] == pytest.approx(1.0)
    # cik 6 (diluter, -0.05) ranks lowest on buybacks despite strong FCF yield.
    assert result["strategy_score"][5] < result["strategy_score"][0]
