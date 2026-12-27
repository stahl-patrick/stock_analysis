from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

import polars as pl

from stock_analysis.simulation.summarize_simulation import summarize_simulation

_TOLERANCE = 1e-6

_ORDER_SCHEMA: dict[str, Any] = {
    "policy": pl.String,
    "decision_date": pl.Date,
    "execution_date": pl.Date,
    "instrument_id": pl.String,
    "ticker": pl.String,
    "side": pl.String,
    "status": pl.String,
    "quantity": pl.Float64,
    "price": pl.Float64,
    "gross_amount": pl.Float64,
    "fee": pl.Float64,
    "cash_effect": pl.Float64,
    "reason": pl.String,
    "retries": pl.Int64,
}
_LEDGER_SCHEMA: dict[str, Any] = {
    "policy": pl.String,
    "date": pl.Date,
    "type": pl.String,
    "instrument_id": pl.String,
    "amount": pl.Float64,
    "cash_after": pl.Float64,
    "note": pl.String,
}
_VALUE_SCHEMA: dict[str, Any] = {
    "policy": pl.String,
    "date": pl.Date,
    "cash": pl.Float64,
    "positions_value": pl.Float64,
    "total_value": pl.Float64,
    "cumulative_contributions": pl.Float64,
    "holding_count": pl.Int64,
    "max_weight": pl.Float64,
    "stale_count": pl.Int64,
    "unresolved_count": pl.Int64,
}


@dataclass
class _SwingSignal:
    decision_date: date
    cik: str
    ticker: str | None
    sector: str | None
    atr: float


@dataclass
class _SwingPosition:
    cik: str
    ticker: str | None
    sector: str | None
    shares: float
    entry_exec_price: float
    entry_cost: float
    stop_price: float
    target_price: float
    last_close: float
    holding_sessions: int = 0


@dataclass
class _DipBuyOrder:
    decision_date: date
    instrument_id: str
    ticker: str | None
    budget: float
    reason: str


@dataclass
class _DipSellOrder:
    decision_date: date
    instrument_id: str
    ticker: str | None
    reason: str
    retries: int = 0


@dataclass
class _DipPosition:
    instrument_id: str
    ticker: str | None
    shares: float
    last_close: float


def simulate_swing_sleeve(
    strategy_state: pl.DataFrame,
    daily_prices: pl.DataFrame,
    benchmark_dates: list[date],
    *,
    start_date: date,
    end_date: date,
    monthly_contribution: float = 1_000.0,
    order_fee: float = 1.0,
    slippage_bps: float = 10.0,
    min_trade_amount: float = 500.0,
    target_position_weight: float = 0.20,
    max_holdings: int = 5,
    max_per_sector: int = 2,
    atr_window: int = 14,
    stop_atr_multiple: float = 2.0,
    target_r_multiple: float = 2.0,
    time_stop_sessions: int = 20,
    policy_name: str = "swing_sleeve",
) -> dict[str, Any]:
    """Simulate an opportunistic swing sleeve with monthly cash contributions and no forced buying."""
    sessions = sorted({d for d in benchmark_dates if start_date <= d <= end_date})
    if not sessions:
        return _empty_result(
            policy_name,
            extra_summary={"trades_closed": pl.Int64, "win_rate": pl.Float64},
        )

    contribution_dates = _first_session_per_month(sessions)
    prices_with_atr = _compute_atr(daily_prices, atr_window=atr_window)
    prices_by_date = _index_prices_by_date(
        prices_with_atr.filter(pl.col("trade_date").is_between(start_date, end_date)),
        id_col="cik",
    )
    state_by_date = _partition_state_by_date(strategy_state, start_date, end_date)

    cash = 0.0
    cumulative_contributions = 0.0
    open_positions: dict[str, _SwingPosition] = {}
    pending_entries: list[_SwingSignal] = []

    order_rows: list[dict[str, Any]] = []
    ledger_rows: list[dict[str, Any]] = []
    value_rows: list[dict[str, Any]] = []
    trades_closed = 0
    trades_won = 0

    for session in sessions:
        day_prices = prices_by_date.get(session, {})

        if session in contribution_dates:
            cash += monthly_contribution
            cumulative_contributions += monthly_contribution
            _append_ledger(ledger_rows, session, "contribution", None, monthly_contribution, cash)

        # 1. Execute exits on open positions using session OHLC (conservative precedence).
        cash, closed_now, won_now = _execute_swing_exits(
            open_positions=open_positions,
            day_prices=day_prices,
            session=session,
            cash=cash,
            slippage_bps=slippage_bps,
            order_fee=order_fee,
            time_stop_sessions=time_stop_sessions,
            order_rows=order_rows,
            ledger_rows=ledger_rows,
        )
        trades_closed += closed_now
        trades_won += won_now

        # 2. Execute pending entries queued from the prior session.
        cash = _execute_swing_entries(
            pending_entries=pending_entries,
            open_positions=open_positions,
            day_prices=day_prices,
            session=session,
            cash=cash,
            extra_equity=0.0,
            order_fee=order_fee,
            slippage_bps=slippage_bps,
            min_trade_amount=min_trade_amount,
            target_position_weight=target_position_weight,
            max_holdings=max_holdings,
            max_per_sector=max_per_sector,
            stop_atr_multiple=stop_atr_multiple,
            target_r_multiple=target_r_multiple,
            order_rows=order_rows,
            ledger_rows=ledger_rows,
        )
        pending_entries = []

        # 3. Queue new signals from strategy_state on session d.
        pending_entries = _queue_swing_signals(
            day_state=state_by_date.get(session),
            day_prices=day_prices,
            open_positions=open_positions,
            session=session,
            max_holdings=max_holdings,
            max_per_sector=max_per_sector,
        )

        # 4. Mark-to-market.
        positions_value, max_weight, stale_count = _mark_swing_positions(
            open_positions, day_prices, cash
        )
        total_value = cash + positions_value
        assert cash >= -_TOLERANCE, f"negative cash on {session}: {cash}"
        value_rows.append(
            {
                "date": session,
                "cash": cash,
                "positions_value": positions_value,
                "total_value": total_value,
                "cumulative_contributions": cumulative_contributions,
                "holding_count": len(open_positions),
                "max_weight": max_weight,
                "stale_count": stale_count,
                "unresolved_count": 0,
            }
        )

    portfolio_values = _build_frame(value_rows, _VALUE_SCHEMA, policy_name)
    orders = _build_frame(order_rows, _ORDER_SCHEMA, policy_name)
    cash_ledger = _build_frame(ledger_rows, _LEDGER_SCHEMA, policy_name)
    win_rate = trades_won / trades_closed if trades_closed > 0 else None
    summary = summarize_simulation(portfolio_values, cash_ledger, orders).with_columns(
        pl.lit(trades_closed).cast(pl.Int64).alias("trades_closed"),
        pl.lit(win_rate).cast(pl.Float64).alias("win_rate"),
    )
    return {
        "summary": summary,
        "portfolio_values": portfolio_values,
        "orders": orders,
        "cash_ledger": cash_ledger,
    }


def simulate_dip_ladder(
    benchmark_prices: pl.DataFrame,
    *,
    start_date: date,
    end_date: date,
    target_mode: str = "ivv",
    strategy_state: pl.DataFrame | None = None,
    strategy_prices: pl.DataFrame | None = None,
    delistings: pl.DataFrame | None = None,
    monthly_contribution: float = 1_000.0,
    order_fee: float = 1.0,
    slippage_bps: float = 10.0,
    tiers: tuple[tuple[float, float], ...] = ((-0.10, 0.25), (-0.15, 0.35), (-0.20, 0.40)),
    cooldown_sessions: int = 15,
    min_buy_amount: float = 500.0,
    max_holdings: int = 20,
    top_n_per_tranche: int = 3,
    policy_name: str = "dip_ladder",
) -> dict[str, Any]:
    """Simulate a drawdown-triggered dip-buying ladder into IVV or strategy stocks."""
    if target_mode not in ("ivv", "strategy"):
        raise ValueError(f"Unsupported target_mode: {target_mode!r}")
    if target_mode == "strategy" and (strategy_state is None or strategy_prices is None):
        raise ValueError("strategy_state and strategy_prices are required for target_mode='strategy'")

    bench = _prepare_benchmark(benchmark_prices)
    in_range_bench = bench.filter(pl.col("trade_date").is_between(start_date, end_date))
    sessions = in_range_bench.get_column("trade_date").unique().sort().to_list()
    if not sessions:
        return _empty_result(policy_name, extra_summary={"tranche_buys": pl.Int64})

    contribution_dates = _first_session_per_month(sessions)
    bench_by_date = {row["trade_date"]: row for row in in_range_bench.iter_rows(named=True)}

    if target_mode == "strategy":
        assert strategy_prices is not None
        id_col = "cik" if "cik" in strategy_prices.columns else "instrument_id"
        prices_by_date = _index_prices_by_date(
            strategy_prices.filter(pl.col("trade_date").is_between(start_date, end_date)),
            id_col=id_col,
        )
        state_by_date = _partition_state_by_date(strategy_state, start_date, end_date)
    else:
        prices_by_date = {
            d: {"IVV": {**row, "ticker": row.get("ticker", "IVV")}}
            for d, row in bench_by_date.items()
        }
        state_by_date = {}

    delisting_by_id = _index_delistings(delistings)

    cash = 0.0
    cumulative_contributions = 0.0
    holdings: dict[str, _DipPosition] = {}
    unresolved: set[str] = set()
    pending_sells: list[_DipSellOrder] = []
    pending_buys: list[_DipBuyOrder] = []

    order_rows: list[dict[str, Any]] = []
    ledger_rows: list[dict[str, Any]] = []
    value_rows: list[dict[str, Any]] = []
    tranche_buys = 0
    last_buy_session_idx: int | None = None

    for idx, session in enumerate(sessions):
        day_prices = prices_by_date.get(session, {})

        if session in contribution_dates:
            cash += monthly_contribution
            cumulative_contributions += monthly_contribution
            _append_ledger(ledger_rows, session, "contribution", None, monthly_contribution, cash)

        # 1. Execute pending sells (e.g. exit_veto).
        cash, pending_sells = _execute_dip_sells(
            pending_sells=pending_sells,
            holdings=holdings,
            unresolved=unresolved,
            day_prices=day_prices,
            session=session,
            cash=cash,
            slippage_bps=slippage_bps,
            order_fee=order_fee,
            order_rows=order_rows,
            ledger_rows=ledger_rows,
        )

        # 2. Execute pending dip tranche buys queued from prior session's close.
        cash, filled_count = _execute_dip_buys(
            pending_buys=pending_buys,
            holdings=holdings,
            day_prices=day_prices,
            session=session,
            cash=cash,
            slippage_bps=slippage_bps,
            order_fee=order_fee,
            order_rows=order_rows,
            ledger_rows=ledger_rows,
        )
        pending_buys = []
        if filled_count > 0:
            tranche_buys += 1
            last_buy_session_idx = idx

        # 3. Settle delistings.
        cash = _settle_dip_delistings(
            holdings=holdings,
            unresolved=unresolved,
            day_prices=day_prices,
            delisting_by_id=delisting_by_id,
            session=session,
            cash=cash,
            order_rows=order_rows,
            ledger_rows=ledger_rows,
        )

        # 4. Mark-to-market.
        positions_value, max_weight, stale_count = _mark_dip_positions(holdings, day_prices, cash)
        total_value = cash + positions_value
        assert cash >= -_TOLERANCE, f"negative cash on {session}: {cash}"
        value_rows.append(
            {
                "date": session,
                "cash": cash,
                "positions_value": positions_value,
                "total_value": total_value,
                "cumulative_contributions": cumulative_contributions,
                "holding_count": len(holdings),
                "max_weight": max_weight,
                "stale_count": stale_count,
                "unresolved_count": len(unresolved),
            }
        )

        # 5. Decide next-session orders strictly from session d close data.
        day_state = state_by_date.get(session)
        if target_mode == "strategy":
            pending_sells.extend(
                _queue_dip_exit_vetoes(day_state, holdings, pending_sells, session)
            )

        sessions_since_last = (
            cooldown_sessions if last_buy_session_idx is None else idx - last_buy_session_idx
        )
        bench_row = bench_by_date[session]
        pending_buys = _queue_dip_tranche(
            dd_252d=bench_row["dd_252d"],
            tiers=tiers,
            sessions_since_last=sessions_since_last,
            cooldown_sessions=cooldown_sessions,
            cash=cash,
            min_buy_amount=min_buy_amount,
            order_fee=order_fee,
            target_mode=target_mode,
            day_state=day_state,
            holdings=holdings,
            pending_sells=pending_sells,
            max_holdings=max_holdings,
            top_n_per_tranche=top_n_per_tranche,
            session=session,
        )

    portfolio_values = _build_frame(value_rows, _VALUE_SCHEMA, policy_name)
    orders = _build_frame(order_rows, _ORDER_SCHEMA, policy_name)
    cash_ledger = _build_frame(ledger_rows, _LEDGER_SCHEMA, policy_name)
    summary = summarize_simulation(portfolio_values, cash_ledger, orders).with_columns(
        pl.lit(tranche_buys).cast(pl.Int64).alias("tranche_buys")
    )
    return {
        "summary": summary,
        "portfolio_values": portfolio_values,
        "orders": orders,
        "cash_ledger": cash_ledger,
    }


def simulate_combined_opportunistic_sleeve(
    swing_strategy_state: pl.DataFrame,
    daily_prices: pl.DataFrame,
    benchmark_prices: pl.DataFrame,
    *,
    start_date: date,
    end_date: date,
    dip_strategy_state: pl.DataFrame | None = None,
    dip_target_mode: str = "ivv",
    delistings: pl.DataFrame | None = None,
    market_regimes: pl.DataFrame | None = None,
    monthly_contribution: float = 1_000.0,
    order_fee: float = 1.0,
    slippage_bps: float = 10.0,
    min_trade_amount: float = 500.0,
    target_position_weight: float = 0.20,
    max_swing_holdings: int = 5,
    max_per_sector: int = 2,
    atr_window: int = 14,
    stop_atr_multiple: float = 2.0,
    target_r_multiple: float = 2.0,
    time_stop_sessions: int = 20,
    tiers: tuple[tuple[float, float], ...] = ((-0.10, 0.25), (-0.15, 0.35), (-0.20, 0.40)),
    cooldown_sessions: int = 15,
    min_buy_amount: float = 500.0,
    max_dip_holdings: int = 20,
    top_n_per_tranche: int = 3,
    policy_name: str = "combined_opportunistic",
) -> dict[str, Any]:
    """Simulate swing (active when benchmark is above MA200) and dip-ladder (active on IVV drawdowns) sharing one cash pool."""
    if dip_target_mode not in ("ivv", "strategy"):
        raise ValueError(f"Unsupported dip_target_mode: {dip_target_mode!r}")
    if dip_target_mode == "strategy" and dip_strategy_state is None:
        raise ValueError("dip_strategy_state is required for dip_target_mode='strategy'")

    bench = _prepare_benchmark(benchmark_prices)
    in_range_bench = bench.filter(pl.col("trade_date").is_between(start_date, end_date))
    sessions = in_range_bench.get_column("trade_date").unique().sort().to_list()
    if not sessions:
        return _empty_result(
            policy_name,
            extra_summary={"swing_trades": pl.Int64, "dip_tranches": pl.Int64},
        )

    contribution_dates = _first_session_per_month(sessions)
    bench_by_date = {row["trade_date"]: row for row in in_range_bench.iter_rows(named=True)}
    above_ma200_by_date = _resolve_above_ma200_by_date(
        bench=bench,
        market_regimes=market_regimes,
        swing_strategy_state=swing_strategy_state,
    )

    prices_with_atr = _compute_atr(daily_prices, atr_window=atr_window)
    stock_prices_by_date = _index_prices_by_date(
        prices_with_atr.filter(pl.col("trade_date").is_between(start_date, end_date)),
        id_col="cik",
    )
    swing_state_by_date = _partition_state_by_date(swing_strategy_state, start_date, end_date)
    dip_state_by_date = _partition_state_by_date(dip_strategy_state, start_date, end_date)
    delisting_by_id = _index_delistings(delistings)

    cash = 0.0
    cumulative_contributions = 0.0
    swing_positions: dict[str, _SwingPosition] = {}
    dip_positions: dict[str, _DipPosition] = {}
    unresolved: set[str] = set()
    pending_swing_entries: list[_SwingSignal] = []
    pending_dip_sells: list[_DipSellOrder] = []
    pending_dip_buys: list[_DipBuyOrder] = []

    order_rows: list[dict[str, Any]] = []
    ledger_rows: list[dict[str, Any]] = []
    value_rows: list[dict[str, Any]] = []
    swing_trades = 0
    dip_tranches = 0
    last_dip_buy_idx: int | None = None

    for idx, session in enumerate(sessions):
        day_stock_prices = stock_prices_by_date.get(session, {})
        bench_row = bench_by_date[session]
        day_dip_prices = (
            day_stock_prices
            if dip_target_mode == "strategy"
            else {"IVV": {**bench_row, "ticker": bench_row.get("ticker", "IVV")}}
        )

        if session in contribution_dates:
            cash += monthly_contribution
            cumulative_contributions += monthly_contribution
            _append_ledger(ledger_rows, session, "contribution", None, monthly_contribution, cash)

        # 1. Execute swing exits (proceeds return immediately to shared cash pool).
        cash, closed_now, _ = _execute_swing_exits(
            open_positions=swing_positions,
            day_prices=day_stock_prices,
            session=session,
            cash=cash,
            slippage_bps=slippage_bps,
            order_fee=order_fee,
            time_stop_sessions=time_stop_sessions,
            order_rows=order_rows,
            ledger_rows=ledger_rows,
        )
        swing_trades += closed_now

        # 2. Execute pending dip exit-veto sells.
        cash, pending_dip_sells = _execute_dip_sells(
            pending_sells=pending_dip_sells,
            holdings=dip_positions,
            unresolved=unresolved,
            day_prices=day_dip_prices,
            session=session,
            cash=cash,
            slippage_bps=slippage_bps,
            order_fee=order_fee,
            order_rows=order_rows,
            ledger_rows=ledger_rows,
        )

        # 3. Execute pending dip tranche buys (tagged as dip positions, held through recovery).
        cash, filled_dip = _execute_dip_buys(
            pending_buys=pending_dip_buys,
            holdings=dip_positions,
            day_prices=day_dip_prices,
            session=session,
            cash=cash,
            slippage_bps=slippage_bps,
            order_fee=order_fee,
            order_rows=order_rows,
            ledger_rows=ledger_rows,
        )
        pending_dip_buys = []
        if filled_dip > 0:
            dip_tranches += 1
            last_dip_buy_idx = idx

        # 4. Execute pending swing entries using shared cash pool and total portfolio equity.
        dip_equity_open = _estimate_dip_equity_at_open(dip_positions, day_dip_prices)
        cash = _execute_swing_entries(
            pending_entries=pending_swing_entries,
            open_positions=swing_positions,
            day_prices=day_stock_prices,
            session=session,
            cash=cash,
            extra_equity=dip_equity_open,
            order_fee=order_fee,
            slippage_bps=slippage_bps,
            min_trade_amount=min_trade_amount,
            target_position_weight=target_position_weight,
            max_holdings=max_swing_holdings,
            max_per_sector=max_per_sector,
            stop_atr_multiple=stop_atr_multiple,
            target_r_multiple=target_r_multiple,
            order_rows=order_rows,
            ledger_rows=ledger_rows,
        )
        pending_swing_entries = []

        # 5. Settle delistings on dip positions (and swing positions if any).
        cash = _settle_dip_delistings(
            holdings=dip_positions,
            unresolved=unresolved,
            day_prices=day_dip_prices,
            delisting_by_id=delisting_by_id,
            session=session,
            cash=cash,
            order_rows=order_rows,
            ledger_rows=ledger_rows,
        )
        cash, delisted_swings = _settle_swing_delistings(
            open_positions=swing_positions,
            unresolved=unresolved,
            day_prices=day_stock_prices,
            delisting_by_id=delisting_by_id,
            session=session,
            cash=cash,
            order_rows=order_rows,
            ledger_rows=ledger_rows,
        )
        swing_trades += delisted_swings

        # 6. Mark-to-market combined book.
        positions_value, holding_count, max_weight, stale_count = _mark_combined_positions(
            swing_positions=swing_positions,
            dip_positions=dip_positions,
            day_stock_prices=day_stock_prices,
            day_dip_prices=day_dip_prices,
            cash=cash,
        )
        total_value = cash + positions_value
        assert cash >= -_TOLERANCE, f"negative cash on {session}: {cash}"
        value_rows.append(
            {
                "date": session,
                "cash": cash,
                "positions_value": positions_value,
                "total_value": total_value,
                "cumulative_contributions": cumulative_contributions,
                "holding_count": holding_count,
                "max_weight": max_weight,
                "stale_count": stale_count,
                "unresolved_count": len(unresolved),
            }
        )

        # 7. Queue next-session orders strictly from session d close.
        day_dip_state = dip_state_by_date.get(session)
        if dip_target_mode == "strategy":
            pending_dip_sells.extend(
                _queue_dip_exit_vetoes(day_dip_state, dip_positions, pending_dip_sells, session)
            )

        sessions_since_last = (
            cooldown_sessions if last_dip_buy_idx is None else idx - last_dip_buy_idx
        )
        pending_dip_buys = _queue_dip_tranche(
            dd_252d=bench_row["dd_252d"],
            tiers=tiers,
            sessions_since_last=sessions_since_last,
            cooldown_sessions=cooldown_sessions,
            cash=cash,
            min_buy_amount=min_buy_amount,
            order_fee=order_fee,
            target_mode=dip_target_mode,
            day_state=day_dip_state,
            holdings=dip_positions,
            pending_sells=pending_dip_sells,
            max_holdings=max_dip_holdings,
            top_n_per_tranche=top_n_per_tranche,
            session=session,
        )

        if above_ma200_by_date.get(session, False):
            pending_swing_entries = _queue_swing_signals(
                day_state=swing_state_by_date.get(session),
                day_prices=day_stock_prices,
                open_positions=swing_positions,
                session=session,
                max_holdings=max_swing_holdings,
                max_per_sector=max_per_sector,
            )

    portfolio_values = _build_frame(value_rows, _VALUE_SCHEMA, policy_name)
    orders = _build_frame(order_rows, _ORDER_SCHEMA, policy_name)
    cash_ledger = _build_frame(ledger_rows, _LEDGER_SCHEMA, policy_name)
    summary = summarize_simulation(portfolio_values, cash_ledger, orders).with_columns(
        pl.lit(swing_trades).cast(pl.Int64).alias("swing_trades"),
        pl.lit(dip_tranches).cast(pl.Int64).alias("dip_tranches"),
    )
    return {
        "summary": summary,
        "portfolio_values": portfolio_values,
        "orders": orders,
        "cash_ledger": cash_ledger,
    }


def _first_session_per_month(sessions: list[date]) -> set[date]:
    return set(
        pl.Series("trade_date", sessions, dtype=pl.Date)
        .to_frame()
        .group_by(
            pl.col("trade_date").dt.year().alias("year"),
            pl.col("trade_date").dt.month().alias("month"),
        )
        .agg(pl.col("trade_date").min())
        .get_column("trade_date")
        .to_list()
    )


def _compute_atr(daily_prices: pl.DataFrame, *, atr_window: int) -> pl.DataFrame:
    if daily_prices.is_empty():
        return daily_prices.with_columns(pl.lit(None, dtype=pl.Float64).alias("atr"))
    prev_close = pl.col("close").cast(pl.Float64).shift(1).over("cik")
    high = pl.col("high").cast(pl.Float64)
    low = pl.col("low").cast(pl.Float64)
    true_range = pl.max_horizontal(
        high - low,
        (high - prev_close).abs(),
        (low - prev_close).abs(),
    )
    return (
        daily_prices.with_columns(pl.col("trade_date").cast(pl.Date))
        .sort("cik", "trade_date")
        .with_columns(
            true_range.rolling_mean(window_size=atr_window, min_samples=atr_window)
            .over("cik")
            .alias("atr")
        )
    )


def _prepare_benchmark(benchmark_prices: pl.DataFrame) -> pl.DataFrame:
    close = pl.col("close").cast(pl.Float64)
    high_252d = close.rolling_max(window_size=252, min_samples=20)
    return (
        benchmark_prices.with_columns(pl.col("trade_date").cast(pl.Date))
        .sort("trade_date")
        .with_columns(
            high_252d.alias("high_252d"),
            (close / high_252d - 1.0).alias("dd_252d"),
        )
    )


def _resolve_above_ma200_by_date(
    *,
    bench: pl.DataFrame,
    market_regimes: pl.DataFrame | None,
    swing_strategy_state: pl.DataFrame,
) -> dict[date, bool]:
    if market_regimes is not None and not market_regimes.is_empty():
        date_col = next(
            (c for c in ("observation_date", "trade_date", "as_of_date") if c in market_regimes.columns),
            None,
        )
        if date_col is None:
            raise ValueError("market_regimes must contain observation_date, trade_date, or as_of_date")
        filtered = (
            market_regimes.filter(pl.col("indicator") == "benchmark_above_ma200")
            if "indicator" in market_regimes.columns
            else market_regimes
        )
        if "is_on" in filtered.columns:
            flag_expr = pl.col("is_on").fill_null(False)
        elif "above_ma200" in filtered.columns:
            flag_expr = pl.col("above_ma200").fill_null(False)
        elif "regime" in filtered.columns:
            flag_expr = (pl.col("regime") == "above_ma200").fill_null(False)
        else:
            raise ValueError("market_regimes must contain is_on, above_ma200, or regime")
        frame = filtered.select(
            pl.col(date_col).cast(pl.Date).alias("d"), flag_expr.alias("above_ma200")
        )
        return {row["d"]: bool(row["above_ma200"]) for row in frame.iter_rows(named=True)}

    if "above_ma200" in bench.columns:
        return {
            row["trade_date"]: bool(row["above_ma200"])
            for row in bench.select("trade_date", pl.col("above_ma200").fill_null(False)).iter_rows(named=True)
        }

    if "above_ma200" in swing_strategy_state.columns and not swing_strategy_state.is_empty():
        grouped = swing_strategy_state.group_by(pl.col("as_of_date").cast(pl.Date).alias("d")).agg(
            pl.col("above_ma200").fill_null(False).any().alias("above_ma200")
        )
        return {row["d"]: bool(row["above_ma200"]) for row in grouped.iter_rows(named=True)}

    ma200 = pl.col("close").cast(pl.Float64).rolling_mean(window_size=200, min_samples=20)
    derived = bench.select(
        "trade_date",
        (pl.col("close").cast(pl.Float64) > ma200).fill_null(False).alias("above_ma200"),
    )
    return {row["trade_date"]: bool(row["above_ma200"]) for row in derived.iter_rows(named=True)}


def _index_prices_by_date(
    prices: pl.DataFrame, *, id_col: str
) -> dict[date, dict[str, dict[str, Any]]]:
    if prices.is_empty():
        return {}
    by_date: dict[date, dict[str, dict[str, Any]]] = {}
    for key, frame in prices.partition_by("trade_date", as_dict=True).items():
        by_date[key[0]] = {str(row[id_col]): row for row in frame.iter_rows(named=True)}
    return by_date


def _partition_state_by_date(
    state: pl.DataFrame | None, start_date: date, end_date: date
) -> dict[date, pl.DataFrame]:
    if state is None or state.is_empty():
        return {}
    filtered = state.with_columns(pl.col("as_of_date").cast(pl.Date)).filter(
        pl.col("as_of_date").is_between(start_date, end_date)
    )
    if filtered.is_empty():
        return {}
    return {
        key[0]: part for key, part in filtered.partition_by("as_of_date", as_dict=True).items()
    }


def _index_delistings(delistings: pl.DataFrame | None) -> dict[str, dict[str, Any]]:
    if delistings is None or delistings.is_empty():
        return {}
    id_col = "instrument_id" if "instrument_id" in delistings.columns else "cik"
    return {str(row[id_col]): row for row in delistings.iter_rows(named=True)}


def _execute_swing_exits(
    *,
    open_positions: dict[str, _SwingPosition],
    day_prices: dict[str, dict[str, Any]],
    session: date,
    cash: float,
    slippage_bps: float,
    order_fee: float,
    time_stop_sessions: int,
    order_rows: list[dict[str, Any]],
    ledger_rows: list[dict[str, Any]],
) -> tuple[float, int, int]:
    closed = 0
    won = 0
    exit_mult = 1.0 - slippage_bps / 10_000.0
    for cik in list(open_positions):
        pos = open_positions[cik]
        pos.holding_sessions += 1
        row = day_prices.get(cik)
        if row is None:
            continue
        open_p, high_p, low_p, close_p = row.get("open"), row.get("high"), row.get("low"), row.get("close")
        if open_p is None or high_p is None or low_p is None or close_p is None:
            continue

        reason: str | None = None
        raw_exit: float | None = None
        if float(open_p) <= pos.stop_price:
            reason = "stop_gap"
            raw_exit = float(open_p)
        elif float(low_p) <= pos.stop_price:
            reason = "stop_loss"
            raw_exit = pos.stop_price
        elif float(high_p) >= pos.target_price:
            reason = "target"
            raw_exit = pos.target_price
        elif pos.holding_sessions >= time_stop_sessions:
            reason = "time_stop"
            raw_exit = float(close_p)

        if reason is None or raw_exit is None:
            continue

        exec_price = raw_exit * exit_mult
        gross = pos.shares * exec_price
        proceeds = gross - order_fee
        cash += proceeds
        closed += 1
        if proceeds > pos.entry_cost:
            won += 1

        _append_order(
            order_rows,
            decision_date=session,
            execution_date=session,
            instrument_id=cik,
            ticker=pos.ticker,
            side="sell",
            status="filled",
            quantity=pos.shares,
            price=exec_price,
            gross_amount=gross,
            fee=order_fee,
            cash_effect=proceeds,
            reason=reason,
        )
        _append_ledger(ledger_rows, session, "sell", cik, proceeds, cash, note=reason)
        del open_positions[cik]
    return cash, closed, won


def _execute_swing_entries(
    *,
    pending_entries: list[_SwingSignal],
    open_positions: dict[str, _SwingPosition],
    day_prices: dict[str, dict[str, Any]],
    session: date,
    cash: float,
    extra_equity: float,
    order_fee: float,
    slippage_bps: float,
    min_trade_amount: float,
    target_position_weight: float,
    max_holdings: int,
    max_per_sector: int,
    stop_atr_multiple: float,
    target_r_multiple: float,
    order_rows: list[dict[str, Any]],
    ledger_rows: list[dict[str, Any]],
) -> float:
    entry_mult = 1.0 + slippage_bps / 10_000.0
    for sig in pending_entries:
        if len(open_positions) >= max_holdings:
            break
        if cash < min_trade_amount + order_fee:
            break
        if sig.cik in open_positions:
            continue
        if sig.sector is not None:
            sector_count = sum(1 for p in open_positions.values() if p.sector == sig.sector)
            if sector_count >= max_per_sector:
                continue

        row = day_prices.get(sig.cik)
        if row is None or row.get("open") is None or float(row["open"]) <= 0:
            continue

        swing_equity = sum(
            p.shares * float(day_prices[p.cik]["open"])
            if p.cik in day_prices and day_prices[p.cik].get("open") is not None
            else p.shares * p.last_close
            for p in open_positions.values()
        )
        portfolio_equity = cash + swing_equity + extra_equity
        raw_budget = max(min_trade_amount, target_position_weight * portfolio_equity)
        budget = min(cash - order_fee, raw_budget)
        if budget < min_trade_amount:
            continue

        raw_open = float(row["open"])
        exec_price = raw_open * entry_mult
        shares = budget / exec_price
        gross = shares * exec_price
        entry_cost = gross + order_fee
        cash -= entry_cost

        stop_price = raw_open - stop_atr_multiple * sig.atr
        target_price = raw_open + target_r_multiple * stop_atr_multiple * sig.atr
        ticker = sig.ticker or row.get("ticker")
        open_positions[sig.cik] = _SwingPosition(
            cik=sig.cik,
            ticker=ticker,
            sector=sig.sector,
            shares=shares,
            entry_exec_price=exec_price,
            entry_cost=entry_cost,
            stop_price=stop_price,
            target_price=target_price,
            last_close=raw_open,
            holding_sessions=0,
        )
        _append_order(
            order_rows,
            decision_date=sig.decision_date,
            execution_date=session,
            instrument_id=sig.cik,
            ticker=ticker,
            side="buy",
            status="filled",
            quantity=shares,
            price=exec_price,
            gross_amount=gross,
            fee=order_fee,
            cash_effect=-entry_cost,
            reason="swing_entry",
        )
        _append_ledger(ledger_rows, session, "buy", sig.cik, -entry_cost, cash, note="swing_entry")
    return cash


def _queue_swing_signals(
    *,
    day_state: pl.DataFrame | None,
    day_prices: dict[str, dict[str, Any]],
    open_positions: dict[str, _SwingPosition],
    session: date,
    max_holdings: int,
    max_per_sector: int,
) -> list[_SwingSignal]:
    slots = max_holdings - len(open_positions)
    if slots <= 0 or day_state is None or day_state.is_empty():
        return []
    if "qualifies_enter" not in day_state.columns:
        return []

    qualifying = day_state.filter(pl.col("qualifies_enter").fill_null(False))
    if qualifying.is_empty():
        return []

    has_score = "score_percentile" in qualifying.columns
    if has_score:
        qualifying = qualifying.sort(
            ["score_percentile", "cik"], descending=[True, False], nulls_last=True
        )
    else:
        qualifying = qualifying.sort("cik")

    sector_counts: dict[str, int] = {}
    for pos in open_positions.values():
        if pos.sector is not None:
            sector_counts[pos.sector] = sector_counts.get(pos.sector, 0) + 1

    queued: list[_SwingSignal] = []
    for row in qualifying.iter_rows(named=True):
        if len(queued) >= slots:
            break
        cik = str(row["cik"])
        if cik in open_positions:
            continue
        price_row = day_prices.get(cik)
        if price_row is None:
            continue
        atr = price_row.get("atr")
        if atr is None or float(atr) <= 0:
            continue
        sector = row.get("sector")
        if sector is not None and sector_counts.get(sector, 0) >= max_per_sector:
            continue
        if sector is not None:
            sector_counts[sector] = sector_counts.get(sector, 0) + 1
        queued.append(
            _SwingSignal(
                decision_date=session,
                cik=cik,
                ticker=row.get("ticker"),
                sector=sector,
                atr=float(atr),
            )
        )
    return queued


def _execute_dip_sells(
    *,
    pending_sells: list[_DipSellOrder],
    holdings: dict[str, _DipPosition],
    unresolved: set[str],
    day_prices: dict[str, dict[str, Any]],
    session: date,
    cash: float,
    slippage_bps: float,
    order_fee: float,
    order_rows: list[dict[str, Any]],
    ledger_rows: list[dict[str, Any]],
) -> tuple[float, list[_DipSellOrder]]:
    still_pending: list[_DipSellOrder] = []
    exit_mult = 1.0 - slippage_bps / 10_000.0
    for order in pending_sells:
        pos = holdings.get(order.instrument_id)
        if pos is None:
            _append_order(
                order_rows,
                decision_date=order.decision_date,
                execution_date=None,
                instrument_id=order.instrument_id,
                ticker=order.ticker,
                side="sell",
                status="cancelled",
                quantity=0.0,
                price=None,
                gross_amount=0.0,
                fee=0.0,
                cash_effect=0.0,
                reason="not_held",
                retries=order.retries,
            )
            continue
        row = day_prices.get(order.instrument_id)
        if row is None or row.get("open") is None or float(row["open"]) <= 0:
            order.retries += 1
            still_pending.append(order)
            continue

        exec_price = float(row["open"]) * exit_mult
        gross = pos.shares * exec_price
        proceeds = gross - order_fee
        cash += proceeds
        del holdings[order.instrument_id]
        unresolved.discard(order.instrument_id)
        _append_order(
            order_rows,
            decision_date=order.decision_date,
            execution_date=session,
            instrument_id=order.instrument_id,
            ticker=pos.ticker,
            side="sell",
            status="filled",
            quantity=pos.shares,
            price=exec_price,
            gross_amount=gross,
            fee=order_fee,
            cash_effect=proceeds,
            reason=order.reason,
            retries=order.retries,
        )
        _append_ledger(ledger_rows, session, "sell", order.instrument_id, proceeds, cash, note=order.reason)
    return cash, still_pending


def _execute_dip_buys(
    *,
    pending_buys: list[_DipBuyOrder],
    holdings: dict[str, _DipPosition],
    day_prices: dict[str, dict[str, Any]],
    session: date,
    cash: float,
    slippage_bps: float,
    order_fee: float,
    order_rows: list[dict[str, Any]],
    ledger_rows: list[dict[str, Any]],
) -> tuple[float, int]:
    filled_count = 0
    entry_mult = 1.0 + slippage_bps / 10_000.0
    for order in pending_buys:
        row = day_prices.get(order.instrument_id)
        if row is None or row.get("open") is None or float(row["open"]) <= 0:
            _append_order(
                order_rows,
                decision_date=order.decision_date,
                execution_date=None,
                instrument_id=order.instrument_id,
                ticker=order.ticker,
                side="buy",
                status="cancelled",
                quantity=0.0,
                price=None,
                gross_amount=0.0,
                fee=0.0,
                cash_effect=0.0,
                reason="no_price",
            )
            continue

        budget = min(order.budget, cash - order_fee)
        if budget <= 0:
            _append_order(
                order_rows,
                decision_date=order.decision_date,
                execution_date=None,
                instrument_id=order.instrument_id,
                ticker=order.ticker,
                side="buy",
                status="cancelled",
                quantity=0.0,
                price=None,
                gross_amount=0.0,
                fee=0.0,
                cash_effect=0.0,
                reason="unaffordable",
            )
            continue

        raw_open = float(row["open"])
        exec_price = raw_open * entry_mult
        shares = budget / exec_price
        gross = shares * exec_price
        cost = gross + order_fee
        cash -= cost
        ticker = order.ticker or row.get("ticker")
        existing = holdings.get(order.instrument_id)
        if existing is None:
            holdings[order.instrument_id] = _DipPosition(
                instrument_id=order.instrument_id,
                ticker=ticker,
                shares=shares,
                last_close=raw_open,
            )
        else:
            existing.shares += shares
            if ticker is not None:
                existing.ticker = ticker

        filled_count += 1
        _append_order(
            order_rows,
            decision_date=order.decision_date,
            execution_date=session,
            instrument_id=order.instrument_id,
            ticker=ticker,
            side="buy",
            status="filled",
            quantity=shares,
            price=exec_price,
            gross_amount=gross,
            fee=order_fee,
            cash_effect=-cost,
            reason=order.reason,
        )
        _append_ledger(
            ledger_rows, session, "buy", order.instrument_id, -cost, cash, note=order.reason
        )
    return cash, filled_count


def _queue_dip_exit_vetoes(
    day_state: pl.DataFrame | None,
    holdings: dict[str, _DipPosition],
    pending_sells: list[_DipSellOrder],
    session: date,
) -> list[_DipSellOrder]:
    if day_state is None or day_state.is_empty() or "exit_veto" not in day_state.columns:
        return []
    already_selling = {o.instrument_id for o in pending_sells}
    vetoed = day_state.filter(pl.col("exit_veto").fill_null(False))
    if vetoed.is_empty():
        return []
    orders: list[_DipSellOrder] = []
    for row in vetoed.iter_rows(named=True):
        cik = str(row["cik"])
        if cik in holdings and cik not in already_selling:
            orders.append(
                _DipSellOrder(
                    decision_date=session,
                    instrument_id=cik,
                    ticker=holdings[cik].ticker,
                    reason="dip_exit_veto",
                )
            )
    return orders


def _queue_dip_tranche(
    *,
    dd_252d: float | None,
    tiers: tuple[tuple[float, float], ...],
    sessions_since_last: int,
    cooldown_sessions: int,
    cash: float,
    min_buy_amount: float,
    order_fee: float,
    target_mode: str,
    day_state: pl.DataFrame | None,
    holdings: dict[str, _DipPosition],
    pending_sells: list[_DipSellOrder],
    max_holdings: int,
    top_n_per_tranche: int,
    session: date,
) -> list[_DipBuyOrder]:
    if dd_252d is None or sessions_since_last < cooldown_sessions:
        return []
    if cash < min_buy_amount + order_fee:
        return []

    matching = [(th, frac) for th, frac in tiers if dd_252d <= th]
    if not matching:
        return []

    threshold, deploy_fraction = min(matching, key=lambda pair: pair[0])
    budget = min(cash - order_fee, max(min_buy_amount, cash * deploy_fraction))
    reason = f"dip_tier_{threshold:.2f}"

    if target_mode == "ivv":
        return [
            _DipBuyOrder(
                decision_date=session,
                instrument_id="IVV",
                ticker="IVV",
                budget=budget,
                reason=reason,
            )
        ]

    if day_state is None or day_state.is_empty():
        return []

    candidates = day_state
    if "buyable" in candidates.columns:
        candidates = candidates.filter(pl.col("buyable").fill_null(False))
    elif "qualifies_enter" in candidates.columns:
        candidates = candidates.filter(pl.col("qualifies_enter").fill_null(False))
    if "exit_veto" in candidates.columns:
        candidates = candidates.filter(~pl.col("exit_veto").fill_null(False))
    if candidates.is_empty():
        return []

    # Sort preferring opportunity_active == True first, then score_percentile descending.
    sort_cols: list[str] = []
    descending: list[bool] = []
    if "opportunity_active" in candidates.columns:
        candidates = candidates.with_columns(
            pl.col("opportunity_active").fill_null(False).alias("_opp_rank")
        )
        sort_cols.append("_opp_rank")
        descending.append(True)
    if "score_percentile" in candidates.columns:
        sort_cols.append("score_percentile")
        descending.append(True)
    sort_cols.append("cik")
    descending.append(False)
    sorted_rows = list(
        candidates.sort(sort_cols, descending=descending, nulls_last=True).iter_rows(named=True)
    )

    selling_ids = {o.instrument_id for o in pending_sells}
    held_ids = set(holdings) - selling_ids
    new_slots = max(0, max_holdings - len(held_ids))

    new_rows = [r for r in sorted_rows if str(r["cik"]) not in held_ids]
    held_rows = [r for r in sorted_rows if str(r["cik"]) in held_ids]

    selected = new_rows[: min(top_n_per_tranche, new_slots)]
    if len(selected) < top_n_per_tranche:
        selected.extend(held_rows[: top_n_per_tranche - len(selected)])
    if not selected:
        return []

    per_name_min = min_buy_amount / top_n_per_tranche
    while selected:
        spendable = min(budget, cash - len(selected) * order_fee)
        if spendable > 0 and (spendable / len(selected)) >= per_name_min - _TOLERANCE:
            break
        selected.pop()
    if not selected:
        return []

    per_order_budget = min(budget, cash - len(selected) * order_fee) / len(selected)
    return [
        _DipBuyOrder(
            decision_date=session,
            instrument_id=str(row["cik"]),
            ticker=row.get("ticker"),
            budget=per_order_budget,
            reason=reason,
        )
        for row in selected
    ]


def _settle_dip_delistings(
    *,
    holdings: dict[str, _DipPosition],
    unresolved: set[str],
    day_prices: dict[str, dict[str, Any]],
    delisting_by_id: dict[str, dict[str, Any]],
    session: date,
    cash: float,
    order_rows: list[dict[str, Any]],
    ledger_rows: list[dict[str, Any]],
) -> float:
    for instrument_id in list(holdings):
        delisting = delisting_by_id.get(instrument_id)
        if instrument_id in day_prices or delisting is None or delisting["end_date"] > session:
            continue
        value = delisting["delisting_value"]
        if value is None:
            unresolved.add(instrument_id)
            continue
        pos = holdings.pop(instrument_id)
        unresolved.discard(instrument_id)
        gross = pos.shares * float(value)
        cash += gross
        _append_ledger(ledger_rows, session, "delisting", instrument_id, gross, cash)
        _append_order(
            order_rows,
            decision_date=session,
            execution_date=session,
            instrument_id=instrument_id,
            ticker=pos.ticker,
            side="delisting",
            status="filled",
            quantity=pos.shares,
            price=float(value),
            gross_amount=gross,
            fee=0.0,
            cash_effect=gross,
            reason="delisting_value",
        )
    return cash


def _settle_swing_delistings(
    *,
    open_positions: dict[str, _SwingPosition],
    unresolved: set[str],
    day_prices: dict[str, dict[str, Any]],
    delisting_by_id: dict[str, dict[str, Any]],
    session: date,
    cash: float,
    order_rows: list[dict[str, Any]],
    ledger_rows: list[dict[str, Any]],
) -> tuple[float, int]:
    closed = 0
    for cik in list(open_positions):
        delisting = delisting_by_id.get(cik)
        if cik in day_prices or delisting is None or delisting["end_date"] > session:
            continue
        value = delisting["delisting_value"]
        if value is None:
            unresolved.add(cik)
            continue
        pos = open_positions.pop(cik)
        unresolved.discard(cik)
        gross = pos.shares * float(value)
        cash += gross
        closed += 1
        _append_ledger(ledger_rows, session, "delisting", cik, gross, cash)
        _append_order(
            order_rows,
            decision_date=session,
            execution_date=session,
            instrument_id=cik,
            ticker=pos.ticker,
            side="delisting",
            status="filled",
            quantity=pos.shares,
            price=float(value),
            gross_amount=gross,
            fee=0.0,
            cash_effect=gross,
            reason="delisting_value",
        )
    return cash, closed


def _mark_swing_positions(
    open_positions: dict[str, _SwingPosition],
    day_prices: dict[str, dict[str, Any]],
    cash: float,
) -> tuple[float, float, int]:
    values: list[float] = []
    stale_count = 0
    for pos in open_positions.values():
        row = day_prices.get(pos.cik)
        if row is not None and row.get("close") is not None:
            pos.last_close = float(row["close"])
        else:
            stale_count += 1
        values.append(pos.shares * pos.last_close)
    positions_value = sum(values)
    total = cash + positions_value
    max_weight = max((v / total for v in values), default=0.0) if total > 0 else 0.0
    return positions_value, max_weight, stale_count


def _mark_dip_positions(
    holdings: dict[str, _DipPosition],
    day_prices: dict[str, dict[str, Any]],
    cash: float,
) -> tuple[float, float, int]:
    values: list[float] = []
    stale_count = 0
    for pos in holdings.values():
        row = day_prices.get(pos.instrument_id)
        if row is not None and row.get("close") is not None:
            pos.last_close = float(row["close"])
        else:
            stale_count += 1
        values.append(pos.shares * pos.last_close)
    positions_value = sum(values)
    total = cash + positions_value
    max_weight = max((v / total for v in values), default=0.0) if total > 0 else 0.0
    return positions_value, max_weight, stale_count


def _estimate_dip_equity_at_open(
    dip_positions: dict[str, _DipPosition], day_dip_prices: dict[str, dict[str, Any]]
) -> float:
    total = 0.0
    for pos in dip_positions.values():
        row = day_dip_prices.get(pos.instrument_id)
        price = float(row["open"]) if row is not None and row.get("open") is not None else pos.last_close
        total += pos.shares * price
    return total


def _mark_combined_positions(
    *,
    swing_positions: dict[str, _SwingPosition],
    dip_positions: dict[str, _DipPosition],
    day_stock_prices: dict[str, dict[str, Any]],
    day_dip_prices: dict[str, dict[str, Any]],
    cash: float,
) -> tuple[float, int, float, int]:
    by_instrument: dict[str, float] = {}
    stale_count = 0
    for pos in swing_positions.values():
        row = day_stock_prices.get(pos.cik)
        if row is not None and row.get("close") is not None:
            pos.last_close = float(row["close"])
        else:
            stale_count += 1
        by_instrument[pos.cik] = by_instrument.get(pos.cik, 0.0) + pos.shares * pos.last_close

    for pos in dip_positions.values():
        row = day_dip_prices.get(pos.instrument_id)
        if row is not None and row.get("close") is not None:
            pos.last_close = float(row["close"])
        else:
            stale_count += 1
        by_instrument[pos.instrument_id] = (
            by_instrument.get(pos.instrument_id, 0.0) + pos.shares * pos.last_close
        )

    positions_value = sum(by_instrument.values())
    total = cash + positions_value
    max_weight = max((v / total for v in by_instrument.values()), default=0.0) if total > 0 else 0.0
    return positions_value, len(by_instrument), max_weight, stale_count


def _append_order(
    order_rows: list[dict[str, Any]],
    *,
    decision_date: date,
    execution_date: date | None,
    instrument_id: str,
    ticker: str | None,
    side: str,
    status: str,
    quantity: float,
    price: float | None,
    gross_amount: float,
    fee: float,
    cash_effect: float,
    reason: str | None,
    retries: int = 0,
) -> None:
    order_rows.append(
        {
            "decision_date": decision_date,
            "execution_date": execution_date,
            "instrument_id": instrument_id,
            "ticker": ticker,
            "side": side,
            "status": status,
            "quantity": quantity,
            "price": price,
            "gross_amount": gross_amount,
            "fee": fee,
            "cash_effect": cash_effect,
            "reason": reason,
            "retries": retries,
        }
    )


def _append_ledger(
    ledger_rows: list[dict[str, Any]],
    session: date,
    kind: str,
    instrument_id: str | None,
    amount: float,
    cash_after: float,
    note: str | None = None,
) -> None:
    ledger_rows.append(
        {
            "date": session,
            "type": kind,
            "instrument_id": instrument_id,
            "amount": amount,
            "cash_after": cash_after,
            "note": note,
        }
    )


def _build_frame(rows: list[dict[str, Any]], schema: dict[str, Any], policy_name: str) -> pl.DataFrame:
    return pl.DataFrame([{"policy": policy_name, **row} for row in rows], schema=schema)


def _empty_result(policy_name: str, *, extra_summary: dict[str, Any]) -> dict[str, Any]:
    portfolio_values = _build_frame([], _VALUE_SCHEMA, policy_name)
    orders = _build_frame([], _ORDER_SCHEMA, policy_name)
    cash_ledger = _build_frame([], _LEDGER_SCHEMA, policy_name)
    summary = summarize_simulation(portfolio_values, cash_ledger, orders).with_columns(
        [pl.lit(None, dtype=dtype).alias(col) for col, dtype in extra_summary.items()]
    )
    return {
        "summary": summary,
        "portfolio_values": portfolio_values,
        "orders": orders,
        "cash_ledger": cash_ledger,
    }
