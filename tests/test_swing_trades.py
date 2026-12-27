from __future__ import annotations

from datetime import date, timedelta

import polars as pl
import pytest

from stock_analysis.strategies.evaluate_swing_trades import evaluate_swing_trades


def _trading_dates(start: date, count: int) -> list[date]:
    days: list[date] = []
    current = start
    while len(days) < count:
        if current.weekday() < 5:
            days.append(current)
        current += timedelta(days=1)
    return days


def _build_ohlc(
    cik: str,
    dates: list[date],
    *,
    overrides: dict[int, tuple[float, float, float, float]] | None = None,
    base_price: float = 100.0,
    half_range: float = 1.0,
) -> pl.DataFrame:
    """Build daily OHLC bars with constant True Range = 2 * half_range unless overridden."""
    override_map = overrides or {}
    rows = []
    for idx, d in enumerate(dates):
        o, h, l, c = override_map.get(
            idx,
            (base_price, base_price + half_range, base_price - half_range, base_price),
        )
        rows.append(
            {
                "cik": cik,
                "trade_date": d,
                "open": o,
                "high": h,
                "low": l,
                "close": c,
            }
        )
    return pl.DataFrame(rows)


def test_target_hit_2r_and_zero_slippage() -> None:
    dates = _trading_dates(date(2024, 1, 2), 20)
    # 14 warm-up bars (indices 0..13) -> atr_14 == 2.0 on index 13.
    # Signal on index 13 -> enter on index 14 at open=100.0.
    # risk_per_share = 1.5 * 2.0 = 3.0 -> stop = 97.0, target = 106.0.
    prices = _build_ohlc(
        "0000000001",
        dates,
        overrides={
            14: (100.0, 102.0, 99.0, 101.5),
            15: (101.5, 106.5, 101.0, 105.0),
        },
    )
    state = pl.DataFrame(
        {
            "cik": ["0000000001"],
            "ticker": ["AAA"],
            "as_of_date": [dates[13]],
            "qualifies_enter": [True],
            "benchmark_above_ma200": ["above_ma200"],
        }
    )

    trades, summary = evaluate_swing_trades(state, prices, slippage_bps=0.0)

    assert trades.height == 1
    row = trades.row(0, named=True)
    assert row["timeframe"] == "all"
    assert row["ticker"] == "AAA"
    assert row["signal_date"] == dates[13]
    assert row["entry_date"] == dates[14]
    assert row["exit_date"] == dates[15]
    assert row["atr_14"] == pytest.approx(2.0)
    assert row["stop_price"] == pytest.approx(97.0)
    assert row["target_price"] == pytest.approx(106.0)
    assert row["exit_price"] == pytest.approx(106.0)
    assert row["exit_reason"] == "target_2r"
    assert row["holding_sessions"] == 2
    assert row["gross_return"] == pytest.approx(0.06)
    assert row["net_return"] == pytest.approx(0.06)
    assert row["r_multiple"] == pytest.approx(2.0)
    assert row["benchmark_above_ma200"] == "above_ma200"

    assert summary.height == 1
    s = summary.row(0, named=True)
    assert s["trade_count"] == 1
    assert s["win_rate"] == pytest.approx(1.0)
    assert s["target_rate"] == pytest.approx(1.0)
    assert s["stop_rate"] == pytest.approx(0.0)
    assert s["profit_factor"] is None


def test_intraday_stop_loss_checked_before_target_on_same_bar() -> None:
    dates = _trading_dates(date(2024, 1, 2), 20)
    # On session 2 (index 15), bar hits BOTH stop (low=96.0 <= 97.0) and target (high=108.0 >= 106.0).
    # Conservative rule must exit at stop_price (97.0) with exit_reason="stop_loss".
    prices = _build_ohlc(
        "0000000001",
        dates,
        overrides={
            14: (100.0, 101.0, 99.0, 100.5),
            15: (100.5, 108.0, 96.0, 107.0),
        },
    )
    state = pl.DataFrame(
        {
            "cik": ["0000000001"],
            "as_of_date": [dates[13]],
            "buyable": [True],
        }
    )

    trades, _ = evaluate_swing_trades(state, prices, slippage_bps=0.0)

    assert trades.height == 1
    row = trades.row(0, named=True)
    assert row["exit_reason"] == "stop_loss"
    assert row["exit_date"] == dates[15]
    assert row["exit_price"] == pytest.approx(97.0)
    assert row["r_multiple"] == pytest.approx(-1.0)
    assert row["ticker"] is None
    assert row["benchmark_above_ma200"] is None


def test_gap_through_stop_fills_at_open_worse_than_stop() -> None:
    dates = _trading_dates(date(2024, 1, 2), 20)
    # Stop is 97.0; session 2 opens at 92.0 (gap through stop) -> filled at 92.0.
    prices = _build_ohlc(
        "0000000001",
        dates,
        overrides={
            14: (100.0, 101.0, 99.0, 100.0),
            15: (92.0, 95.0, 91.0, 94.0),
        },
    )
    state = pl.DataFrame(
        {
            "cik": ["0000000001"],
            "as_of_date": [dates[13]],
            "qualifies_enter": [True],
        }
    )

    trades, summary = evaluate_swing_trades(state, prices, slippage_bps=0.0)

    assert trades.height == 1
    row = trades.row(0, named=True)
    assert row["exit_reason"] == "stop_gap"
    assert row["exit_date"] == dates[15]
    assert row["exit_price"] == pytest.approx(92.0)
    assert row["gross_return"] == pytest.approx(-0.08)
    assert row["r_multiple"] == pytest.approx(-8.0 / 3.0)
    assert summary.row(0, named=True)["stop_rate"] == pytest.approx(1.0)


def test_time_stop_at_15_sessions() -> None:
    dates = _trading_dates(date(2024, 1, 2), 35)
    # Signal on index 13 -> entry on index 14 (session 1) -> session 15 is index 28.
    prices = _build_ohlc(
        "0000000001",
        dates,
        overrides={
            28: (100.5, 101.5, 99.5, 102.0),
        },
    )
    state = pl.DataFrame(
        {
            "cik": ["0000000001"],
            "as_of_date": [dates[13]],
            "qualifies_enter": [True],
        }
    )

    trades, summary = evaluate_swing_trades(
        state, prices, time_stop_sessions=15, slippage_bps=0.0
    )

    assert trades.height == 1
    row = trades.row(0, named=True)
    assert row["exit_reason"] == "time_stop"
    assert row["holding_sessions"] == 15
    assert row["entry_date"] == dates[14]
    assert row["exit_date"] == dates[28]
    assert row["exit_price"] == pytest.approx(102.0)
    assert summary.row(0, named=True)["time_stop_rate"] == pytest.approx(1.0)


def test_no_overlapping_trades_for_same_cik() -> None:
    dates = _trading_dates(date(2024, 1, 2), 30)
    # Trade 1: signal index 13 -> enter index 14 -> hits target on index 17.
    # Signals on indices 14, 15, 16 must be ignored while Trade 1 is open.
    # Signal on index 17 (exit_date of Trade 1) enters on index 18 (strictly after exit_date).
    prices = _build_ohlc(
        "0000000001",
        dates,
        overrides={
            17: (100.0, 107.0, 99.5, 100.0),
            19: (100.0, 110.0, 99.5, 105.0),
        },
    )
    state = pl.DataFrame(
        {
            "cik": ["0000000001"] * 5,
            "as_of_date": [dates[13], dates[14], dates[15], dates[16], dates[17]],
            "qualifies_enter": [True, True, True, True, True],
        }
    )

    trades, _ = evaluate_swing_trades(state, prices, slippage_bps=0.0)

    assert trades.height == 2
    assert trades["signal_date"].to_list() == [dates[13], dates[17]]
    assert trades["entry_date"].to_list() == [dates[14], dates[18]]
    assert trades["exit_date"].to_list() == [dates[17], dates[19]]
    # Verify strict non-overlap: second entry is strictly after first exit.
    assert trades["entry_date"][1] > trades["exit_date"][0]


def test_slippage_reduces_net_return_vs_gross_return() -> None:
    dates = _trading_dates(date(2024, 1, 2), 20)
    prices = _build_ohlc(
        "0000000001",
        dates,
        overrides={
            14: (100.0, 107.0, 99.0, 106.0),
        },
    )
    state = pl.DataFrame(
        {
            "cik": ["0000000001"],
            "as_of_date": [dates[13]],
            "qualifies_enter": [True],
        }
    )

    trades, _ = evaluate_swing_trades(state, prices, slippage_bps=10.0)

    row = trades.row(0, named=True)
    expected_entry = 100.0 * 1.001
    expected_exit = 106.0 * 0.999
    expected_gross = 106.0 / 100.0 - 1.0
    expected_net = expected_exit / expected_entry - 1.0
    expected_r = (expected_exit - expected_entry) / 3.0

    assert row["entry_price"] == pytest.approx(expected_entry)
    assert row["exit_price"] == pytest.approx(expected_exit)
    assert row["gross_return"] == pytest.approx(expected_gross)
    assert row["net_return"] == pytest.approx(expected_net)
    assert row["net_return"] < row["gross_return"]
    assert row["r_multiple"] == pytest.approx(expected_r)


def test_multi_timeframe_summary_aggregation_and_window_clamping() -> None:
    dates = _trading_dates(date(2024, 1, 2), 45)
    # Timeframe 1 ("tf_win"): signal on index 13 -> enters index 14 -> hits target on index 15 (+6%).
    # Timeframe 2 ("tf_loss"): signal on index 20 -> enters index 21 -> hits stop on index 22 (-3%).
    # Timeframe 3 ("tf_clamped"): signal on index 30 -> enters index 31 -> window ends on index 32 -> end_of_window.
    prices = _build_ohlc(
        "0000000001",
        dates,
        overrides={
            15: (101.0, 107.0, 100.5, 106.0),
            22: (99.0, 100.0, 90.0, 91.0),
            32: (100.0, 101.0, 99.0, 101.0),
        },
    )
    state = pl.DataFrame(
        {
            "cik": ["0000000001"] * 3,
            "as_of_date": [dates[13], dates[20], dates[30]],
            "qualifies_enter": [True, True, True],
            "buyable": [False, False, False],  # verifies qualifies_enter is preferred
        }
    )
    timeframes = {
        "tf_win": (dates[13], dates[18]),
        "tf_loss": (dates[19], dates[25]),
        "tf_clamped": (dates[29], dates[32]),
    }

    trades, summary = evaluate_swing_trades(
        state, prices, timeframes=timeframes, slippage_bps=0.0
    )

    assert trades.height == 3
    assert trades["timeframe"].to_list() == ["tf_win", "tf_loss", "tf_clamped"]
    assert trades["exit_reason"].to_list() == ["target_2r", "stop_loss", "end_of_window"]
    assert trades.filter(pl.col("timeframe") == "tf_clamped")["exit_date"][0] == dates[32]

    assert summary["timeframe"].to_list() == ["tf_win", "tf_loss", "tf_clamped", "all"]
    all_row = summary.filter(pl.col("timeframe") == "all").row(0, named=True)
    assert all_row["trade_count"] == 3
    assert all_row["win_rate"] == pytest.approx(2.0 / 3.0)
    assert all_row["target_rate"] == pytest.approx(1.0 / 3.0)
    assert all_row["stop_rate"] == pytest.approx(1.0 / 3.0)
    assert all_row["time_stop_rate"] == pytest.approx(0.0)
    assert all_row["mean_holding_sessions"] == pytest.approx(2.0)

    # Check profit factor: sum(positive returns) / abs(sum(negative returns))
    pos_sum = trades.filter(pl.col("net_return") > 0)["net_return"].sum()
    neg_sum = trades.filter(pl.col("net_return") < 0)["net_return"].sum()
    assert all_row["profit_factor"] == pytest.approx(pos_sum / abs(neg_sum))


def test_validation_errors_on_missing_columns_and_duplicates() -> None:
    dates = _trading_dates(date(2024, 1, 2), 5)
    valid_prices = _build_ohlc("0000000001", dates)
    valid_state = pl.DataFrame(
        {"cik": ["0000000001"], "as_of_date": [dates[0]], "qualifies_enter": [True]}
    )

    with pytest.raises(ValueError, match="daily_prices is missing required columns"):
        evaluate_swing_trades(valid_state, valid_prices.drop("high"))

    with pytest.raises(ValueError, match="one row per \\(cik, trade_date\\)"):
        evaluate_swing_trades(
            valid_state, pl.concat([valid_prices, valid_prices.head(1)])
        )

    with pytest.raises(ValueError, match="qualifies_enter.*buyable"):
        evaluate_swing_trades(valid_state.drop("qualifies_enter"), valid_prices)
