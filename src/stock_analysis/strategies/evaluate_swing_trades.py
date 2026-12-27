from __future__ import annotations

from bisect import bisect_right
from collections.abc import Mapping
from datetime import date
import math
from typing import Any

import polars as pl

_REQUIRED_PRICE_COLUMNS = {"cik", "trade_date", "open", "high", "low", "close"}
_REQUIRED_STATE_COLUMNS = {"as_of_date", "cik"}

_SUMMARY_SCHEMA: dict[str, pl.DataType] = {
    "timeframe": pl.String,
    "trade_count": pl.Int64,
    "win_rate": pl.Float64,
    "mean_net_return": pl.Float64,
    "median_net_return": pl.Float64,
    "mean_r_multiple": pl.Float64,
    "profit_factor": pl.Float64,
    "stop_rate": pl.Float64,
    "target_rate": pl.Float64,
    "time_stop_rate": pl.Float64,
    "mean_holding_sessions": pl.Float64,
}


def evaluate_swing_trades(
    strategy_state: pl.DataFrame,
    daily_prices: pl.DataFrame,
    *,
    timeframes: Mapping[str, tuple[date, date]] | None = None,
    atr_window: int = 14,
    stop_atr_multiple: float = 1.5,
    target_r_multiple: float = 2.0,
    time_stop_sessions: int = 15,
    slippage_bps: float = 10.0,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Evaluate tactical swing trades for S12 (`swing@v1`) signals against daily OHLC bars.

    Computes per-company ATR(`atr_window`) from `daily_prices`, enters qualifying signals at the
    next trading session's open with slippage, enforces non-overlapping trades per `cik`, and
    simulates conservative stop/target/time-stop exits across optional evaluation timeframes.
    """
    signal_col = _validate_inputs(
        strategy_state=strategy_state,
        daily_prices=daily_prices,
        timeframes=timeframes,
        atr_window=atr_window,
        stop_atr_multiple=stop_atr_multiple,
        target_r_multiple=target_r_multiple,
        time_stop_sessions=time_stop_sessions,
        slippage_bps=slippage_bps,
    )

    ma200_dtype = (
        strategy_state.schema["benchmark_above_ma200"]
        if "benchmark_above_ma200" in strategy_state.columns
        else pl.String
    )
    trades_schema = _trades_schema(ma200_dtype)

    if timeframes is None:
        eval_windows: list[tuple[str, date | None, date | None]] = [("all", None, None)]
        include_all_summary = False
    else:
        eval_windows = [
            (name, start, end) for name, (start, end) in timeframes.items()
        ]
        include_all_summary = len(eval_windows) > 1 and "all" not in timeframes

    signals_df = _extract_signals(strategy_state, signal_col)
    if signals_df.is_empty() or daily_prices.is_empty() or not eval_windows:
        empty_trades = pl.DataFrame(schema=trades_schema)
        summary = _build_summary(
            empty_trades,
            timeframe_names=[name for name, _, _ in eval_windows],
            include_all_summary=include_all_summary,
        )
        return empty_trades, summary

    active_ciks = signals_df.select("cik").unique()
    prices_with_atr = _compute_atr(
        daily_prices.join(active_ciks, on="cik", how="semi"),
        atr_window=atr_window,
    )

    price_series_by_cik = _index_price_series(prices_with_atr)
    signals_by_cik = _index_signals(signals_df)

    slippage_rate = slippage_bps / 10_000.0
    trade_rows: list[dict[str, Any]] = []

    for tf_name, start_date, end_date in eval_windows:
        for cik, cik_signals in signals_by_cik.items():
            series = price_series_by_cik.get(cik)
            if series is None:
                continue
            trade_rows.extend(
                _simulate_cik_trades(
                    timeframe=tf_name,
                    cik=cik,
                    signals=cik_signals,
                    series=series,
                    start_date=start_date,
                    end_date=end_date,
                    stop_atr_multiple=stop_atr_multiple,
                    target_r_multiple=target_r_multiple,
                    time_stop_sessions=time_stop_sessions,
                    slippage_rate=slippage_rate,
                )
            )

    trades = (
        pl.DataFrame(trade_rows, schema=trades_schema)
        if trade_rows
        else pl.DataFrame(schema=trades_schema)
    )
    summary = _build_summary(
        trades,
        timeframe_names=[name for name, _, _ in eval_windows],
        include_all_summary=include_all_summary,
    )
    return trades, summary


def _validate_inputs(
    *,
    strategy_state: pl.DataFrame,
    daily_prices: pl.DataFrame,
    timeframes: Mapping[str, tuple[date, date]] | None,
    atr_window: int,
    stop_atr_multiple: float,
    target_r_multiple: float,
    time_stop_sessions: int,
    slippage_bps: float,
) -> str:
    missing_state = _REQUIRED_STATE_COLUMNS - set(strategy_state.columns)
    if missing_state:
        raise ValueError(
            f"strategy_state is missing required columns: {sorted(missing_state)}"
        )

    if "qualifies_enter" in strategy_state.columns:
        signal_col = "qualifies_enter"
    elif "buyable" in strategy_state.columns:
        signal_col = "buyable"
    else:
        raise ValueError(
            "strategy_state must contain either 'qualifies_enter' or 'buyable'"
        )

    missing_prices = _REQUIRED_PRICE_COLUMNS - set(daily_prices.columns)
    if missing_prices:
        raise ValueError(
            f"daily_prices is missing required columns: {sorted(missing_prices)}"
        )

    if (
        not daily_prices.is_empty()
        and daily_prices.select(
            pl.struct("cik", "trade_date").is_duplicated().any()
        ).item()
    ):
        raise ValueError("daily_prices must contain one row per (cik, trade_date)")

    if (
        not strategy_state.is_empty()
        and strategy_state.select(
            pl.struct("cik", "as_of_date").is_duplicated().any()
        ).item()
    ):
        raise ValueError("strategy_state must contain one row per (cik, as_of_date)")

    if atr_window <= 0:
        raise ValueError("atr_window must be positive")
    if stop_atr_multiple <= 0:
        raise ValueError("stop_atr_multiple must be positive")
    if target_r_multiple <= 0:
        raise ValueError("target_r_multiple must be positive")
    if time_stop_sessions <= 0:
        raise ValueError("time_stop_sessions must be positive")
    if slippage_bps < 0:
        raise ValueError("slippage_bps must be non-negative")

    if timeframes is not None:
        for name, (start, end) in timeframes.items():
            if start > end:
                raise ValueError(
                    f"timeframe {name!r} has start date {start} after end date {end}"
                )

    return signal_col


def _trades_schema(r1_dtype: pl.DataType) -> dict[str, pl.DataType]:
    return {
        "timeframe": pl.String,
        "cik": pl.String,
        "ticker": pl.String,
        "signal_date": pl.Date,
        "entry_date": pl.Date,
        "entry_price": pl.Float64,
        "stop_price": pl.Float64,
        "target_price": pl.Float64,
        "atr_14": pl.Float64,
        "exit_date": pl.Date,
        "exit_price": pl.Float64,
        "exit_reason": pl.String,
        "holding_sessions": pl.Int64,
        "gross_return": pl.Float64,
        "net_return": pl.Float64,
        "r_multiple": pl.Float64,
        "benchmark_above_ma200": r1_dtype,
    }


def _extract_signals(strategy_state: pl.DataFrame, signal_col: str) -> pl.DataFrame:
    ticker_expr = (
        pl.col("ticker").cast(pl.String)
        if "ticker" in strategy_state.columns
        else pl.lit(None, dtype=pl.String).alias("ticker")
    )
    r1_expr = (
        pl.col("benchmark_above_ma200")
        if "benchmark_above_ma200" in strategy_state.columns
        else pl.lit(None, dtype=pl.String).alias("benchmark_above_ma200")
    )
    return (
        strategy_state.filter(pl.col(signal_col).fill_null(False))
        .select(
            pl.col("cik").cast(pl.String),
            pl.col("as_of_date").cast(pl.Date).alias("signal_date"),
            ticker_expr,
            r1_expr,
        )
        .sort(["cik", "signal_date"])
    )


def _compute_atr(daily_prices: pl.DataFrame, *, atr_window: int) -> pl.DataFrame:
    sorted_prices = daily_prices.select(
        pl.col("cik").cast(pl.String),
        pl.col("trade_date").cast(pl.Date),
        pl.col("open").cast(pl.Float64),
        pl.col("high").cast(pl.Float64),
        pl.col("low").cast(pl.Float64),
        pl.col("close").cast(pl.Float64),
    ).sort(["cik", "trade_date"])

    prev_close = pl.col("close").shift(1).over("cik")
    true_range = pl.max_horizontal(
        pl.col("high") - pl.col("low"),
        (pl.col("high") - prev_close).abs(),
        (pl.col("low") - prev_close).abs(),
    )
    return sorted_prices.with_columns(
        true_range.rolling_mean(window_size=atr_window).over("cik").alias("atr_14")
    )


def _index_price_series(
    prices_with_atr: pl.DataFrame,
) -> dict[str, tuple[list[date], dict[date, int], list[float | None], list[float | None], list[float | None], list[float | None], list[float | None]]]:
    indexed: dict[
        str,
        tuple[
            list[date],
            dict[date, int],
            list[float | None],
            list[float | None],
            list[float | None],
            list[float | None],
            list[float | None],
        ],
    ] = {}
    for (cik,), group in prices_with_atr.group_by("cik", maintain_order=True):
        dates = group["trade_date"].to_list()
        date_to_idx = {d: i for i, d in enumerate(dates)}
        indexed[str(cik)] = (
            dates,
            date_to_idx,
            group["open"].to_list(),
            group["high"].to_list(),
            group["low"].to_list(),
            group["close"].to_list(),
            group["atr_14"].to_list(),
        )
    return indexed


def _index_signals(
    signals_df: pl.DataFrame,
) -> dict[str, list[tuple[date, str | None, Any]]]:
    indexed: dict[str, list[tuple[date, str | None, Any]]] = {}
    for (cik,), group in signals_df.group_by("cik", maintain_order=True):
        indexed[str(cik)] = list(
            zip(
                group["signal_date"].to_list(),
                group["ticker"].to_list(),
                group["benchmark_above_ma200"].to_list(),
                strict=True,
            )
        )
    return indexed


def _is_valid_positive(value: float | None) -> bool:
    return value is not None and not math.isnan(value) and value > 0.0


def _is_valid_number(value: float | None) -> bool:
    return value is not None and not math.isnan(value)


def _simulate_cik_trades(
    *,
    timeframe: str,
    cik: str,
    signals: list[tuple[date, str | None, Any]],
    series: tuple[
        list[date],
        dict[date, int],
        list[float | None],
        list[float | None],
        list[float | None],
        list[float | None],
        list[float | None],
    ],
    start_date: date | None,
    end_date: date | None,
    stop_atr_multiple: float,
    target_r_multiple: float,
    time_stop_sessions: int,
    slippage_rate: float,
) -> list[dict[str, Any]]:
    dates, date_to_idx, opens, highs, lows, closes, atrs = series
    n_bars = len(dates)
    trades: list[dict[str, Any]] = []
    last_exit_date: date | None = None

    for signal_date, ticker, benchmark_above_ma200 in signals:
        if start_date is not None and signal_date < start_date:
            continue
        if end_date is not None and signal_date > end_date:
            break
        if last_exit_date is not None and signal_date < last_exit_date:
            continue

        sig_idx = date_to_idx.get(signal_date)
        if sig_idx is None:
            continue
        atr_14 = atrs[sig_idx]
        if not _is_valid_positive(atr_14):
            continue
        assert atr_14 is not None

        entry_idx = bisect_right(dates, signal_date)
        if entry_idx >= n_bars:
            continue
        entry_date = dates[entry_idx]
        if end_date is not None and entry_date > end_date:
            continue
        if last_exit_date is not None and entry_date <= last_exit_date:
            continue

        raw_entry_open = opens[entry_idx]
        if not _is_valid_positive(raw_entry_open):
            continue
        assert raw_entry_open is not None

        entry_price = raw_entry_open * (1.0 + slippage_rate)
        risk_per_share = stop_atr_multiple * atr_14
        stop_price = raw_entry_open - risk_per_share
        target_price = raw_entry_open + target_r_multiple * risk_per_share

        exit_date: date | None = None
        raw_exit_price: float | None = None
        exit_reason: str | None = None
        holding_sessions = 0
        last_valid_idx: int | None = None

        max_idx = min(n_bars, entry_idx + time_stop_sessions)
        for idx in range(entry_idx, max_idx):
            bar_date = dates[idx]
            if end_date is not None and bar_date > end_date:
                break

            bar_open = opens[idx]
            bar_high = highs[idx]
            bar_low = lows[idx]
            bar_close = closes[idx]
            if not (
                _is_valid_number(bar_open)
                and _is_valid_number(bar_high)
                and _is_valid_number(bar_low)
                and _is_valid_number(bar_close)
            ):
                continue
            assert (
                bar_open is not None
                and bar_high is not None
                and bar_low is not None
                and bar_close is not None
            )

            holding_sessions += 1
            last_valid_idx = idx

            if bar_open <= stop_price:
                exit_date = bar_date
                raw_exit_price = bar_open
                exit_reason = "stop_gap"
                break
            if bar_low <= stop_price:
                exit_date = bar_date
                raw_exit_price = stop_price
                exit_reason = "stop_loss"
                break
            if bar_high >= target_price:
                exit_date = bar_date
                raw_exit_price = target_price
                exit_reason = "target_2r"
                break
            if holding_sessions >= time_stop_sessions:
                exit_date = bar_date
                raw_exit_price = bar_close
                exit_reason = "time_stop"
                break

        if exit_reason is None:
            if last_valid_idx is None:
                continue
            exit_date = dates[last_valid_idx]
            raw_exit_price = closes[last_valid_idx]
            if not _is_valid_number(raw_exit_price):
                continue
            exit_reason = "end_of_window"

        assert exit_date is not None and raw_exit_price is not None
        net_exit_price = raw_exit_price * (1.0 - slippage_rate)
        gross_return = raw_exit_price / raw_entry_open - 1.0
        net_return = net_exit_price / entry_price - 1.0
        r_multiple = (net_exit_price - entry_price) / risk_per_share

        last_exit_date = exit_date
        trades.append(
            {
                "timeframe": timeframe,
                "cik": cik,
                "ticker": ticker,
                "signal_date": signal_date,
                "entry_date": entry_date,
                "entry_price": entry_price,
                "stop_price": stop_price,
                "target_price": target_price,
                "atr_14": atr_14,
                "exit_date": exit_date,
                "exit_price": net_exit_price,
                "exit_reason": exit_reason,
                "holding_sessions": holding_sessions,
                "gross_return": gross_return,
                "net_return": net_return,
                "r_multiple": r_multiple,
                "benchmark_above_ma200": benchmark_above_ma200,
            }
        )

    return trades


def _summarize_slice(trades_slice: pl.DataFrame, timeframe_label: str) -> dict[str, Any]:
    trade_count = trades_slice.height
    if trade_count == 0:
        return {
            "timeframe": timeframe_label,
            "trade_count": 0,
            "win_rate": None,
            "mean_net_return": None,
            "median_net_return": None,
            "mean_r_multiple": None,
            "profit_factor": None,
            "stop_rate": None,
            "target_rate": None,
            "time_stop_rate": None,
            "mean_holding_sessions": None,
        }

    row = trades_slice.select(
        (pl.col("net_return") > 0).mean().cast(pl.Float64).alias("win_rate"),
        pl.col("net_return").mean().cast(pl.Float64).alias("mean_net_return"),
        pl.col("net_return").median().cast(pl.Float64).alias("median_net_return"),
        pl.col("r_multiple").mean().cast(pl.Float64).alias("mean_r_multiple"),
        pl.col("net_return")
        .filter(pl.col("net_return") > 0)
        .sum()
        .cast(pl.Float64)
        .alias("_pos_sum"),
        pl.col("net_return")
        .filter(pl.col("net_return") < 0)
        .sum()
        .cast(pl.Float64)
        .alias("_neg_sum"),
        pl.col("exit_reason")
        .is_in(["stop_loss", "stop_gap"])
        .mean()
        .cast(pl.Float64)
        .alias("stop_rate"),
        (pl.col("exit_reason") == "target_2r")
        .mean()
        .cast(pl.Float64)
        .alias("target_rate"),
        (pl.col("exit_reason") == "time_stop")
        .mean()
        .cast(pl.Float64)
        .alias("time_stop_rate"),
        pl.col("holding_sessions")
        .mean()
        .cast(pl.Float64)
        .alias("mean_holding_sessions"),
    ).row(0, named=True)

    pos_sum = row["_pos_sum"] or 0.0
    neg_sum = row["_neg_sum"] or 0.0
    profit_factor = (pos_sum / abs(neg_sum)) if neg_sum < 0.0 else None

    return {
        "timeframe": timeframe_label,
        "trade_count": trade_count,
        "win_rate": row["win_rate"],
        "mean_net_return": row["mean_net_return"],
        "median_net_return": row["median_net_return"],
        "mean_r_multiple": row["mean_r_multiple"],
        "profit_factor": profit_factor,
        "stop_rate": row["stop_rate"],
        "target_rate": row["target_rate"],
        "time_stop_rate": row["time_stop_rate"],
        "mean_holding_sessions": row["mean_holding_sessions"],
    }


def _build_summary(
    trades: pl.DataFrame,
    *,
    timeframe_names: list[str],
    include_all_summary: bool,
) -> pl.DataFrame:
    if not timeframe_names:
        return pl.DataFrame(schema=_SUMMARY_SCHEMA)

    rows = [
        _summarize_slice(trades.filter(pl.col("timeframe") == name), name)
        for name in timeframe_names
    ]
    if include_all_summary:
        rows.append(_summarize_slice(trades, "all"))
    return pl.DataFrame(rows, schema=_SUMMARY_SCHEMA)
