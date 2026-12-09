from __future__ import annotations

from datetime import date
from typing import Any

import polars as pl
import pytest

from stock_analysis.simulation.summarize_simulation import summarize_simulation

VALUE_SCHEMA = {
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
LEDGER_SCHEMA = {
    "policy": pl.String,
    "date": pl.Date,
    "type": pl.String,
    "instrument_id": pl.String,
    "amount": pl.Float64,
    "cash_after": pl.Float64,
    "note": pl.String,
}
ORDER_SCHEMA = {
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
VALUE_DEFAULTS: dict[str, Any] = {
    "cash": 0.0,
    "positions_value": 0.0,
    "holding_count": 0,
    "max_weight": 0.0,
    "stale_count": 0,
    "unresolved_count": 0,
}
ORDER_DEFAULTS: dict[str, Any] = {
    "instrument_id": "X",
    "ticker": "X",
    "quantity": 1.0,
    "price": 1.0,
    "gross_amount": 0.0,
    "fee": 0.0,
    "cash_effect": 0.0,
    "reason": "",
    "retries": 0,
}


def _values(rows: list[dict[str, Any]]) -> pl.DataFrame:
    return pl.DataFrame([{**VALUE_DEFAULTS, **row} for row in rows], schema=VALUE_SCHEMA)


def _ledger(rows: list[dict[str, Any]]) -> pl.DataFrame:
    return pl.DataFrame(rows, schema=LEDGER_SCHEMA)


def _orders(rows: list[dict[str, Any]]) -> pl.DataFrame:
    full_rows = [
        {**ORDER_DEFAULTS, "decision_date": row["execution_date"], **row} for row in rows
    ]
    return pl.DataFrame(full_rows, schema=ORDER_SCHEMA)


def _summary_for(values: pl.DataFrame) -> dict[str, Any]:
    empty_ledger = _ledger([])
    empty_orders = _orders([])
    result = summarize_simulation(values, empty_ledger, empty_orders)
    assert result.height == 1
    return result.row(0, named=True)


def test_money_weighted_return_annualizes_single_contribution_with_day_count() -> None:
    values = _values(
        [
            {"policy": "P", "date": date(2020, 1, 1), "total_value": 1000.0, "cumulative_contributions": 1000.0},
            {"policy": "P", "date": date(2021, 1, 1), "total_value": 1100.0, "cumulative_contributions": 1000.0},
        ]
    )

    row = _summary_for(values)

    days = (date(2021, 1, 1) - date(2020, 1, 1)).days
    expected = 1.1 ** (365.25 / days) - 1
    assert row["money_weighted_return"] == pytest.approx(expected, abs=1e-9)


def test_time_weighted_return_ignores_contributions() -> None:
    values = _values(
        [
            {"policy": "P", "date": date(2020, 1, 1), "total_value": 1000.0, "cumulative_contributions": 1000.0},
            {"policy": "P", "date": date(2020, 1, 2), "total_value": 2000.0, "cumulative_contributions": 2000.0},
            {"policy": "P", "date": date(2020, 1, 3), "total_value": 2000.0, "cumulative_contributions": 2000.0},
        ]
    )

    row = _summary_for(values)

    assert row["time_weighted_return_annualized"] == pytest.approx(0.0, abs=1e-12)
    assert row["max_drawdown"] == pytest.approx(0.0, abs=1e-12)


def test_max_drawdown_tracks_peak_to_trough_of_time_weighted_index() -> None:
    values = _values(
        [
            {"policy": "P", "date": date(2020, 1, 1), "total_value": 1000.0, "cumulative_contributions": 1000.0},
            {"policy": "P", "date": date(2020, 1, 2), "total_value": 900.0, "cumulative_contributions": 1000.0},
            {"policy": "P", "date": date(2020, 1, 3), "total_value": 990.0, "cumulative_contributions": 1000.0},
        ]
    )

    row = _summary_for(values)

    assert row["max_drawdown"] == pytest.approx(-0.10, abs=1e-9)


def test_summary_counts_fees_dividends_and_turnover_per_policy() -> None:
    values = _values(
        [
            {"policy": "A", "date": date(2020, 1, 1), "cash": 1000.0, "total_value": 1000.0, "cumulative_contributions": 1000.0, "holding_count": 0},
            {"policy": "A", "date": date(2020, 1, 2), "cash": 200.0, "positions_value": 900.0, "total_value": 1100.0, "cumulative_contributions": 1000.0, "holding_count": 2, "max_weight": 0.6, "stale_count": 1, "unresolved_count": 0},
            {"policy": "A", "date": date(2020, 1, 3), "cash": 300.0, "positions_value": 850.0, "total_value": 1150.0, "cumulative_contributions": 1000.0, "holding_count": 3, "max_weight": 0.5, "stale_count": 0, "unresolved_count": 1},
            {"policy": "B", "date": date(2020, 1, 1), "cash": 500.0, "total_value": 500.0, "cumulative_contributions": 500.0},
            {"policy": "B", "date": date(2020, 1, 2), "cash": 500.0, "total_value": 500.0, "cumulative_contributions": 500.0},
        ]
    )
    ledger = _ledger(
        [
            {"policy": "A", "date": date(2020, 1, 1), "type": "contribution", "amount": 1000.0},
            {"policy": "A", "date": date(2020, 1, 2), "type": "dividend", "amount": 10.0},
            {"policy": "B", "date": date(2020, 1, 1), "type": "contribution", "amount": 500.0},
        ]
    )
    orders = _orders(
        [
            {"policy": "A", "execution_date": date(2020, 1, 2), "side": "buy", "status": "filled", "gross_amount": 900.0, "fee": 1.5},
            {"policy": "A", "execution_date": date(2020, 1, 3), "side": "sell", "status": "filled", "gross_amount": 500.0, "fee": 2.0},
            {"policy": "A", "execution_date": date(2020, 1, 3), "side": "buy", "status": "cancelled", "gross_amount": 300.0, "fee": 0.0},
            {"policy": "A", "execution_date": date(2020, 1, 3), "side": "delisting", "status": "filled", "gross_amount": 0.0, "fee": 0.5},
            {"policy": "B", "execution_date": date(2020, 1, 2), "side": "sell", "status": "cancelled", "gross_amount": 500.0, "fee": 0.0},
        ]
    )

    result = summarize_simulation(values, ledger, orders)

    assert result["policy"].to_list() == ["A", "B"]
    a = result.row(0, named=True)
    b = result.row(1, named=True)
    mean_total = (1000.0 + 1100.0 + 1150.0) / 3
    assert a["total_contributions"] == pytest.approx(1000.0)
    assert a["ending_value"] == pytest.approx(1150.0)
    assert a["gain"] == pytest.approx(150.0)
    assert a["total_fees"] == pytest.approx(4.0)
    assert a["dividends"] == pytest.approx(10.0)
    assert (a["buy_orders"], a["sell_orders"], a["cancelled_orders"]) == (1, 1, 1)
    assert a["turnover"] == pytest.approx(500.0 / mean_total)
    assert a["max_holdings"] == 3
    assert a["max_weight"] == pytest.approx(0.6)
    assert a["ending_unresolved"] == 1
    assert a["stale_valuation_days"] == 1
    assert a["average_cash_share"] == pytest.approx((1.0 + 200 / 1100 + 300 / 1150) / 3)

    assert b["total_fees"] == pytest.approx(0.0)
    assert b["dividends"] == pytest.approx(0.0)
    assert (b["buy_orders"], b["sell_orders"], b["cancelled_orders"]) == (0, 0, 1)
    assert b["turnover"] == pytest.approx(0.0)


def test_money_weighted_return_is_null_without_sign_change() -> None:
    values = _values(
        [
            {"policy": "ZERO_END", "date": date(2020, 1, 1), "total_value": 1000.0, "cumulative_contributions": 1000.0},
            {"policy": "ZERO_END", "date": date(2021, 1, 1), "total_value": 0.0, "cumulative_contributions": 1000.0},
            {"policy": "NO_FLOWS", "date": date(2020, 1, 1), "total_value": 1000.0, "cumulative_contributions": 0.0},
            {"policy": "NO_FLOWS", "date": date(2021, 1, 1), "total_value": 1100.0, "cumulative_contributions": 0.0},
        ]
    )

    result = summarize_simulation(values, _ledger([]), _orders([]))

    assert result["money_weighted_return"].to_list() == [None, None]
