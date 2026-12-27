from __future__ import annotations

from datetime import date, timedelta

import polars as pl
import pytest

from stock_analysis.simulation.simulate_opportunistic import (
    simulate_combined_opportunistic_sleeve,
    simulate_dip_ladder,
    simulate_swing_sleeve,
)


def _weekdays(start: date, count: int) -> list[date]:
    days: list[date] = []
    current = start
    while len(days) < count:
        if current.weekday() < 5:
            days.append(current)
        current += timedelta(days=1)
    return days


def _flat_stock_prices(
    cik: str,
    dates: list[date],
    *,
    price: float = 100.0,
    spread: float = 2.0,
    overrides: dict[date, tuple[float, float, float, float]] | None = None,
) -> pl.DataFrame:
    overrides = overrides or {}
    rows = []
    for d in dates:
        if d in overrides:
            o, h, l, c = overrides[d]
        else:
            o, h, l, c = price, price + spread / 2.0, price - spread / 2.0, price
        rows.append(
            {
                "cik": cik,
                "trade_date": d,
                "open": float(o),
                "high": float(h),
                "low": float(l),
                "close": float(c),
            }
        )
    return pl.DataFrame(rows)


def test_swing_sleeve_no_signals_stays_100_percent_cash() -> None:
    dates = _weekdays(date(2024, 1, 2), 45)
    prices = _flat_stock_prices("0000000001", dates)
    state = pl.DataFrame(
        {
            "as_of_date": dates,
            "cik": ["0000000001"] * len(dates),
            "qualifies_enter": [False] * len(dates),
            "score_percentile": [0.90] * len(dates),
            "sector": ["Tech"] * len(dates),
            "ticker": ["AAA"] * len(dates),
        }
    )

    result = simulate_swing_sleeve(
        state,
        prices,
        dates,
        start_date=dates[0],
        end_date=dates[-1],
        monthly_contribution=1_000.0,
    )

    summary = result["summary"].row(0, named=True)
    # Jan, Feb, Mar 2024 => 3 monthly contributions
    assert summary["total_contributions"] == pytest.approx(3_000.0)
    assert summary["ending_value"] == pytest.approx(3_000.0)
    assert summary["average_cash_share"] == pytest.approx(1.0)
    assert summary["buy_orders"] == 0
    assert summary["sell_orders"] == 0
    assert summary["trades_closed"] == 0
    assert summary["win_rate"] is None
    assert result["orders"].is_empty()


def test_swing_sleeve_buys_exits_at_target_and_redeploys_proceeds() -> None:
    dates = _weekdays(date(2024, 1, 2), 30)
    # Warm up 14 sessions so ATR(14) = 2.0 is valid on dates[13].
    # Signal on dates[14] -> buy on dates[15] open = 100.0.
    # stop = 100 - 2*2 = 96, target = 100 + 2*2*2 = 108.
    # On dates[16], high hits 110 (>= 108) -> target exit at 108, proceeds credited to cash.
    # Second signal on dates[16] for stock B -> buy on dates[17] using redeployed proceeds.
    overrides_a = {
        dates[16]: (102.0, 110.0, 101.0, 109.0),
    }
    prices = pl.concat(
        [
            _flat_stock_prices("0000000001", dates, price=100.0, spread=2.0, overrides=overrides_a),
            _flat_stock_prices("0000000002", dates, price=50.0, spread=2.0),
        ]
    )
    state = pl.DataFrame(
        {
            "as_of_date": [dates[14], dates[16]],
            "cik": ["0000000001", "0000000002"],
            "qualifies_enter": [True, True],
            "score_percentile": [0.95, 0.90],
            "sector": ["Tech", "Health"],
            "ticker": ["AAA", "BBB"],
        }
    )

    result = simulate_swing_sleeve(
        state,
        prices,
        dates,
        start_date=dates[0],
        end_date=dates[-1],
        monthly_contribution=1_000.0,
        order_fee=1.0,
        slippage_bps=0.0,
        min_trade_amount=900.0,
        target_position_weight=0.90,
        atr_window=14,
        stop_atr_multiple=2.0,
        target_r_multiple=2.0,
    )

    orders = result["orders"]
    summary = result["summary"].row(0, named=True)
    assert summary["buy_orders"] == 2
    assert summary["sell_orders"] == 1
    assert summary["trades_closed"] == 1
    assert summary["win_rate"] == pytest.approx(1.0)

    buy_a = orders.filter((pl.col("instrument_id") == "0000000001") & (pl.col("side") == "buy")).row(
        0, named=True
    )
    sell_a = orders.filter(
        (pl.col("instrument_id") == "0000000001") & (pl.col("side") == "sell")
    ).row(0, named=True)
    buy_b = orders.filter((pl.col("instrument_id") == "0000000002") & (pl.col("side") == "buy")).row(
        0, named=True
    )

    assert buy_a["execution_date"] == dates[15]
    assert sell_a["execution_date"] == dates[16]
    assert sell_a["reason"] == "target"
    assert sell_a["price"] == pytest.approx(108.0)
    assert buy_b["execution_date"] == dates[17]
    # Redeployed proceeds from A's profitable exit exceed initial 1000 * 0.90 budget
    assert buy_b["gross_amount"] > buy_a["gross_amount"]


def test_swing_sleeve_respects_max_holdings_and_max_per_sector() -> None:
    dates = _weekdays(date(2024, 1, 2), 25)
    ciks = ["0000000001", "0000000002", "0000000003", "0000000004", "0000000005"]
    prices = pl.concat([_flat_stock_prices(cik, dates, price=100.0, spread=2.0) for cik in ciks])

    # 3 Tech stocks (highest scores) + 2 Health stocks; max_per_sector=2, max_holdings=3
    state = pl.DataFrame(
        {
            "as_of_date": [dates[14]] * 5,
            "cik": ciks,
            "qualifies_enter": [True] * 5,
            "score_percentile": [0.99, 0.98, 0.97, 0.95, 0.90],
            "sector": ["Tech", "Tech", "Tech", "Health", "Health"],
            "ticker": ["T1", "T2", "T3", "H1", "H2"],
        }
    )

    result = simulate_swing_sleeve(
        state,
        prices,
        dates,
        start_date=dates[0],
        end_date=dates[-1],
        monthly_contribution=5_000.0,
        min_trade_amount=500.0,
        target_position_weight=0.20,
        max_holdings=3,
        max_per_sector=2,
    )

    filled_buys = result["orders"].filter(pl.col("side") == "buy")
    bought_ciks = set(filled_buys.get_column("instrument_id").to_list())
    assert len(bought_ciks) == 3
    # T3 (3rd Tech stock) must be skipped in favor of H1 due to max_per_sector=2
    assert bought_ciks == {"0000000001", "0000000002", "0000000004"}


def test_swing_sleeve_conservative_exit_precedence_and_time_stop() -> None:
    dates = _weekdays(date(2024, 1, 2), 25)
    # ATR(14) = 2.0 -> stop = 96, target = 108 on entry at 100 (dates[15]).
    # CIK 1: dates[16] opens at 95 (<= 96) and rallies to 112 -> stop_gap at open (95).
    # CIK 2: dates[16] opens at 100, low=95 (<= 96), high=112 (>= 108) -> stop_loss at 96.
    # CIK 3: stays flat -> time_stop on dates[18] (holding_sessions == 3).
    prices = pl.concat(
        [
            _flat_stock_prices(
                "0000000001", dates, price=100.0, spread=2.0, overrides={dates[16]: (95.0, 112.0, 94.0, 110.0)}
            ),
            _flat_stock_prices(
                "0000000002", dates, price=100.0, spread=2.0, overrides={dates[16]: (100.0, 112.0, 95.0, 110.0)}
            ),
            _flat_stock_prices("0000000003", dates, price=100.0, spread=2.0),
        ]
    )
    state = pl.DataFrame(
        {
            "as_of_date": [dates[14]] * 3,
            "cik": ["0000000001", "0000000002", "0000000003"],
            "qualifies_enter": [True] * 3,
            "score_percentile": [0.99, 0.98, 0.97],
            "sector": ["A", "B", "C"],
        }
    )

    result = simulate_swing_sleeve(
        state,
        prices,
        dates,
        start_date=dates[0],
        end_date=dates[-1],
        monthly_contribution=3_000.0,
        slippage_bps=0.0,
        time_stop_sessions=3,
    )

    sells = {
        row["instrument_id"]: row
        for row in result["orders"].filter(pl.col("side") == "sell").iter_rows(named=True)
    }
    assert sells["0000000001"]["reason"] == "stop_gap"
    assert sells["0000000001"]["price"] == pytest.approx(95.0)
    assert sells["0000000002"]["reason"] == "stop_loss"
    assert sells["0000000002"]["price"] == pytest.approx(96.0)
    assert sells["0000000003"]["reason"] == "time_stop"
    assert sells["0000000003"]["execution_date"] == dates[18]


def test_dip_ladder_stays_cash_when_no_10pct_drawdown() -> None:
    dates = _weekdays(date(2024, 1, 2), 50)
    # Mild -5% pullback only, never reaches -10%
    closes = [100.0 + i * 0.2 if i < 30 else 101.0 for i in range(len(dates))]
    bench = pl.DataFrame(
        {"trade_date": dates, "open": closes, "close": closes}
    )

    result = simulate_dip_ladder(
        bench,
        start_date=dates[0],
        end_date=dates[-1],
        target_mode="ivv",
        monthly_contribution=1_000.0,
    )

    summary = result["summary"].row(0, named=True)
    assert summary["tranche_buys"] == 0
    assert summary["buy_orders"] == 0
    assert summary["average_cash_share"] == pytest.approx(1.0)
    assert summary["ending_value"] == pytest.approx(summary["total_contributions"])


def test_dip_ladder_triggers_tiers_and_respects_cooldown() -> None:
    dates = _weekdays(date(2024, 1, 2), 65)
    # 25 sessions at 100.0 (warms up 20-day min_samples for high_252d = 100.0).
    # Sessions 25..39: -11% dip (89.0) -> triggers -10% tier on session 25 close, buys on session 26 open.
    # Cooldown of 15 sessions blocks further buys until session 26 + 15 = 41.
    # Sessions 40..55: -16% dip (84.0) -> triggers -15% tier on session 41 close, buys on session 42 open.
    # Sessions 56..64: recovery to 105.0.
    closes = []
    for i in range(len(dates)):
        if i < 25:
            closes.append(100.0)
        elif i < 40:
            closes.append(89.0)
        elif i < 56:
            closes.append(84.0)
        else:
            closes.append(105.0)
    bench = pl.DataFrame({"trade_date": dates, "open": closes, "close": closes})

    result = simulate_dip_ladder(
        bench,
        start_date=dates[0],
        end_date=dates[-1],
        target_mode="ivv",
        monthly_contribution=1_000.0,
        order_fee=1.0,
        slippage_bps=0.0,
        cooldown_sessions=15,
        min_buy_amount=500.0,
    )

    summary = result["summary"].row(0, named=True)
    orders = result["orders"]
    assert summary["tranche_buys"] == 2
    assert orders.height == 2

    first_buy = orders.row(0, named=True)
    second_buy = orders.row(1, named=True)
    assert first_buy["decision_date"] == dates[25]
    assert first_buy["execution_date"] == dates[26]
    assert first_buy["reason"] == "dip_tier_-0.10"
    assert second_buy["decision_date"] == dates[41]
    assert second_buy["execution_date"] == dates[42]
    assert second_buy["reason"] == "dip_tier_-0.15"
    # Recovery lifted ending value above total contributions
    assert summary["ending_value"] > summary["total_contributions"]


def test_dip_ladder_strategy_mode_prefers_opportunity_active_and_exits_on_veto() -> None:
    dates = _weekdays(date(2024, 1, 2), 45)
    closes = [100.0 if i < 25 else (88.0 if i < 35 else 102.0) for i in range(len(dates))]
    bench = pl.DataFrame({"trade_date": dates, "open": closes, "close": closes})

    ciks = ["0000000001", "0000000002", "0000000003"]
    stock_prices = pl.concat([_flat_stock_prices(c, dates, price=50.0) for c in ciks])

    # On dip decision date dates[25]:
    # CIK 1 has lower score (0.80) but opportunity_active=True -> must be picked before CIK 2 & 3!
    # CIK 2 has highest score (0.98) and opportunity_active=False -> picked 2nd (top_n_per_tranche=2).
    # CIK 3 has score (0.95) and opportunity_active=False -> not picked.
    # On dates[32]: CIK 1 gets exit_veto=True -> sold on dates[33] open.
    state_rows = []
    for d in dates:
        state_rows.extend(
            [
                {
                    "as_of_date": d,
                    "cik": "0000000001",
                    "ticker": "OPP",
                    "buyable": True,
                    "opportunity_active": True,
                    "score_percentile": 0.80,
                    "exit_veto": d == dates[32],
                },
                {
                    "as_of_date": d,
                    "cik": "0000000002",
                    "ticker": "TOP",
                    "buyable": True,
                    "opportunity_active": False,
                    "score_percentile": 0.98,
                    "exit_veto": False,
                },
                {
                    "as_of_date": d,
                    "cik": "0000000003",
                    "ticker": "MID",
                    "buyable": True,
                    "opportunity_active": False,
                    "score_percentile": 0.95,
                    "exit_veto": False,
                },
            ]
        )
    state = pl.DataFrame(state_rows)

    result = simulate_dip_ladder(
        bench,
        start_date=dates[0],
        end_date=dates[-1],
        target_mode="strategy",
        strategy_state=state,
        strategy_prices=stock_prices,
        monthly_contribution=1_000.0,
        top_n_per_tranche=2,
        min_buy_amount=500.0,
    )

    orders = result["orders"]
    buys = orders.filter(pl.col("side") == "buy")
    sells = orders.filter(pl.col("side") == "sell")

    assert set(buys.get_column("instrument_id").to_list()) == {"0000000001", "0000000002"}
    assert sells.height == 1
    assert sells.row(0, named=True)["instrument_id"] == "0000000001"
    assert sells.row(0, named=True)["execution_date"] == dates[33]
    assert sells.row(0, named=True)["reason"] == "dip_exit_veto"


def test_combined_opportunistic_sleeve_runs_swing_in_bull_and_dip_in_crash() -> None:
    dates = _weekdays(date(2024, 1, 2), 55)
    # Bull phase (sessions 0..29): IVV steady at 100.0, above_ma200=True.
    # Crash phase (sessions 30..44): IVV drops -15% to 85.0, above_ma200=False.
    # Recovery phase (sessions 45..54): IVV rebounds to 105.0, above_ma200=True.
    bench_closes = [100.0 if i < 30 else (85.0 if i < 45 else 105.0) for i in range(len(dates))]
    r1_flags = [i < 30 or i >= 45 for i in range(len(dates))]
    bench = pl.DataFrame(
        {"trade_date": dates, "open": bench_closes, "close": bench_closes, "above_ma200": r1_flags}
    )

    # Stock A triggers swing entry on dates[14] (above_ma200=True) -> buys on dates[15], hits target on dates[16].
    # Stock B has qualifies_enter=True on dates[31] (above_ma200=False) -> must NOT enter swing!
    stock_prices = pl.concat(
        [
            _flat_stock_prices(
                "0000000001",
                dates,
                price=100.0,
                spread=2.0,
                overrides={dates[16]: (102.0, 110.0, 101.0, 109.0)},
            ),
            _flat_stock_prices("0000000002", dates, price=50.0, spread=2.0),
        ]
    )
    swing_state = pl.DataFrame(
        {
            "as_of_date": [dates[14], dates[31]],
            "cik": ["0000000001", "0000000002"],
            "qualifies_enter": [True, True],
            "score_percentile": [0.95, 0.99],
            "sector": ["Tech", "Health"],
            "ticker": ["AAA", "BBB"],
        }
    )

    result = simulate_combined_opportunistic_sleeve(
        swing_state,
        stock_prices,
        bench,
        start_date=dates[0],
        end_date=dates[-1],
        dip_target_mode="ivv",
        monthly_contribution=1_000.0,
        order_fee=1.0,
        slippage_bps=0.0,
        min_trade_amount=500.0,
        min_buy_amount=500.0,
    )

    summary = result["summary"].row(0, named=True)
    orders = result["orders"]

    assert summary["swing_trades"] == 1
    assert summary["dip_tranches"] >= 1
    # Stock B signal during above_ma200=False must not have been traded
    assert "0000000002" not in set(orders.get_column("instrument_id").to_list())
    # IVV dip position was bought during crash and held (never sold by swing stops)
    ivv_orders = orders.filter(pl.col("instrument_id") == "IVV")
    assert ivv_orders.filter(pl.col("side") == "buy").height >= 1
    assert ivv_orders.filter(pl.col("side") == "sell").height == 0
    # Single shared monthly contribution pool (Jan, Feb, Mar 2024 => $3,000)
    assert summary["total_contributions"] == pytest.approx(3_000.0)
