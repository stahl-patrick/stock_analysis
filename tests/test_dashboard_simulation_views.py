from __future__ import annotations

import json
import os
from datetime import date, datetime, timezone
from pathlib import Path

import polars as pl
import pytest

from stock_analysis.dashboard.simulation_views import (
    action_markers,
    allocation_on,
    holdings_on,
    list_simulation_runs,
    point_selection,
    selection_window,
    summary_with_benchmark_difference,
    trade_log,
    value_comparison,
    window_change,
)


def _portfolio_values() -> pl.DataFrame:
    rows = [
        ("quality_v1", "new_hold", date(2020, 1, 2), 100.0, 90.0),
        ("quality_v1", "new_hold", date(2020, 1, 3), 120.0, 90.0),
        ("quality_v1", "add_hold", date(2020, 1, 3), 999.0, 999.0),
        ("control", "ivv_monthly", date(2020, 1, 2), 95.0, 90.0),
        ("control", "ivv_monthly", date(2020, 1, 3), 110.0, 90.0),
        ("control", "cash", date(2020, 1, 3), 90.0, 90.0),
    ]
    return pl.DataFrame(
        rows,
        schema=["strategy_key", "policy", "date", "total_value", "cumulative_contributions"],
        orient="row",
    )


def test_value_comparison_long_format_with_benchmark_and_contributions() -> None:
    result = value_comparison(_portfolio_values(), "quality_v1", "new_hold")

    assert result.columns == ["date", "series", "value"]
    assert result.height == 6
    for series, expected in {
        "Selected run": [100.0, 120.0],
        "IVV monthly": [95.0, 110.0],
        "Contributions": [90.0, 90.0],
    }.items():
        assert result.filter(pl.col("series") == series).sort("date")["value"].to_list() == expected


def test_summary_difference_is_relative_to_ivv_monthly_and_sorted() -> None:
    summary = pl.DataFrame(
        {
            "strategy_key": ["control", "control", "quality_v1"],
            "policy": ["cash", "ivv_monthly", "new_hold"],
            "ending_value": [90.0, 150.0, 130.0],
        }
    )

    result = summary_with_benchmark_difference(summary)

    assert result["policy"].to_list() == ["ivv_monthly", "new_hold", "cash"]
    assert result["difference_vs_ivv_monthly"].to_list() == [0.0, -20.0, -60.0]


def test_holdings_on_uses_exact_valuation_date_and_sorts_by_weight() -> None:
    positions = pl.DataFrame(
        {
            "strategy_key": ["s"] * 6,
            "policy": ["p"] * 4 + ["other"] * 2,
            "date": [date(2020, 1, 2)] * 2 + [date(2020, 1, 6)] * 2 + [date(2020, 1, 6)] * 2,
            "ticker": ["AAA", "BBB", "AAA", "BBB", "ZZZ", "YYY"],
            "shares": [1.0] * 6,
            "close": [10.0] * 6,
            "value": [10.0] * 6,
            "weight": [0.6, 0.4, 0.2, 0.8, 0.9, 0.1],
        }
    )

    assert holdings_on(positions, "s", "p", date(2020, 1, 2))["ticker"].to_list() == ["AAA", "BBB"]
    assert holdings_on(positions, "s", "p", date(2020, 1, 6))["ticker"].to_list() == ["BBB", "AAA"]
    # An all-cash valuation day must not show an earlier day's positions.
    assert holdings_on(positions, "s", "p", date(2020, 1, 5)).is_empty()


def test_selection_window_reads_epoch_ms_bounds_and_clamps_to_run() -> None:
    first, last = date(2020, 1, 1), date(2020, 12, 31)
    ms = lambda day: int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp() * 1000)  # noqa: E731

    assert selection_window({}, first, last) == (first, last)
    assert selection_window({"window": {}}, first, last) == (first, last)
    assert selection_window(
        {"window": {"date": [ms(date(2020, 6, 30)), ms(date(2020, 3, 1))]}}, first, last
    ) == (date(2020, 3, 1), date(2020, 6, 30))
    assert selection_window(
        {"window": {"date": [ms(date(2019, 6, 1)), ms(date(2021, 6, 1))]}}, first, last
    ) == (first, last)
    # Local midnight east of UTC (here UTC+2) arrives as 22:00 UTC on the previous day.
    two_hours_ms = 2 * 3600 * 1000
    assert selection_window(
        {"window": {"date": [ms(date(2020, 3, 1)) - two_hours_ms, ms(date(2020, 4, 1)) - two_hours_ms]}},
        first,
        last,
    ) == (date(2020, 3, 1), date(2020, 4, 1))


def test_window_change_separates_contributions_from_market_gain() -> None:
    values = pl.DataFrame(
        {
            "strategy_key": ["s"] * 3,
            "policy": ["p"] * 3,
            "date": [date(2020, 1, 2), date(2020, 2, 3), date(2020, 3, 2)],
            "total_value": [1_000.0, 2_300.0, 3_100.0],
            "cumulative_contributions": [1_000.0, 2_000.0, 3_000.0],
        }
    )

    change = window_change(values, "s", "p", date(2020, 1, 15), date(2020, 3, 31))

    assert change == {
        "start_date": date(2020, 2, 3),
        "end_date": date(2020, 3, 2),
        "start_value": 2_300.0,
        "end_value": 3_100.0,
        "contributions": 1_000.0,
        "market_gain": -200.0,
    }
    assert window_change(values, "s", "p", date(2021, 1, 1), date(2021, 2, 1)) is None


def test_allocation_on_lists_every_holding_then_cash_on_latest_valuation() -> None:
    values = pl.DataFrame(
        {
            "strategy_key": ["s", "s"],
            "policy": ["p", "p"],
            "date": [date(2020, 1, 2), date(2020, 1, 6)],
            "cash": [50.0, 100.0],
        }
    )
    positions = pl.DataFrame(
        {
            "strategy_key": ["s"] * 4,
            "policy": ["p"] * 4,
            "date": [date(2020, 1, 2)] + [date(2020, 1, 6)] * 3,
            "ticker": ["OLD", "AAA", "BBB", "CCC"],
            "shares": [1.0] * 4,
            "close": [1.0] * 4,
            "value": [999.0, 500.0, 300.0, 100.0],
            "weight": [0.0] * 4,
        }
    )

    result = allocation_on(positions, values, "s", "p", date(2020, 1, 31))

    assert result["date"].unique().to_list() == [date(2020, 1, 6)]
    assert result["label"].to_list() == ["AAA", "BBB", "CCC", "Cash"]
    assert result["value"].to_list() == [500.0, 300.0, 100.0, 100.0]
    assert result["weight"].to_list() == [0.5, 0.3, 0.1, 0.1]
    assert allocation_on(positions, values, "s", "p", date(2019, 12, 31)).is_empty()


def test_point_selection_reads_picked_values_and_tolerates_missing_state() -> None:
    state = {"selection": {"holding": [{"label": "AAA"}, {"label": "Other"}]}}

    assert point_selection(state, "holding", "label") == ["AAA", "Other"]
    assert point_selection(None, "holding", "label") == []
    assert point_selection({"selection": {}}, "holding", "label") == []


def test_action_markers_places_filled_orders_on_latest_value_for_tickers() -> None:
    values = pl.DataFrame(
        {
            "strategy_key": ["s"] * 2,
            "policy": ["p"] * 2,
            "date": [date(2020, 1, 2), date(2020, 1, 6)],
            "total_value": [100.0, 120.0],
        }
    )
    orders = pl.DataFrame(
        {
            "strategy_key": ["s"] * 3,
            "policy": ["p"] * 3,
            "execution_date": [date(2020, 1, 3), date(2020, 1, 6), None],
            "decision_date": [date(2020, 1, 2), date(2020, 1, 3), date(2020, 1, 3)],
            "ticker": ["AAA", "BBB", "AAA"],
            "side": ["buy", "sell", "buy"],
            "status": ["filled", "filled", "cancelled"],
            "quantity": [1.0] * 3,
            "price": [1.0] * 3,
            "gross_amount": [1.0] * 3,
            "fee": [0.0] * 3,
            "reason": ["r"] * 3,
        }
    )

    all_markers = action_markers(orders, values, "s", "p")
    assert all_markers.select("date", "ticker", "value").rows() == [
        (date(2020, 1, 3), "AAA", 100.0),
        (date(2020, 1, 6), "BBB", 120.0),
    ]
    assert action_markers(orders, values, "s", "p", ["BBB"])["ticker"].to_list() == ["BBB"]


def test_trade_log_limits_to_window_using_decision_date_when_unexecuted() -> None:
    orders = pl.DataFrame(
        {
            "strategy_key": ["s"] * 3,
            "policy": ["p"] * 3,
            "execution_date": [date(2020, 1, 3), None, date(2020, 3, 2)],
            "decision_date": [date(2020, 1, 2), date(2020, 2, 3), date(2020, 2, 28)],
            "ticker": ["AAA", "BBB", "CCC"],
            "side": ["buy", "buy", "sell"],
            "status": ["filled", "cancelled", "filled"],
            "quantity": [1.0] * 3,
            "price": [1.0] * 3,
            "gross_amount": [1.0] * 3,
            "fee": [0.0] * 3,
            "reason": ["r"] * 3,
        }
    )

    result = trade_log(orders, "s", "p", start=date(2020, 2, 1), end=date(2020, 2, 29))

    assert result["ticker"].to_list() == ["BBB"]
    assert trade_log(orders, "s", "p", tickers=["AAA", "CCC"])["ticker"].to_list() == ["AAA", "CCC"]


def test_list_simulation_runs_ignores_folders_without_summary_latest_first(tmp_path: Path) -> None:
    for name, mtime in (("old", 1_000_000), ("new", 2_000_000)):
        run = tmp_path / name
        run.mkdir()
        summary = run / "summary.parquet"
        pl.DataFrame({"a": [1]}).write_parquet(summary)
        os.utime(summary, (mtime, mtime))
    (tmp_path / "incomplete").mkdir()
    (tmp_path / "stray.txt").write_text("x")

    assert list_simulation_runs(tmp_path) == ["new", "old"]
    assert list_simulation_runs(tmp_path / "missing") == []


@pytest.mark.parametrize("has_benchmark", [True, False])
def test_simulation_overview_and_deep_dive_follow_saved_scenarios(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, has_benchmark: bool,
) -> None:
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    app_dir = Path(__file__).resolve().parents[1] / "app"
    monkeypatch.syspath_prepend(str(app_dir))
    import _data

    monkeypatch.setattr(_data, "DATA_DIR", tmp_path)
    run_dir = tmp_path / "backtest" / "runs" / "example"
    run_dir.mkdir(parents=True)
    summary = pl.DataFrame({
        "strategy_key": ["quality_v1", "quality_v1", "control", "control"],
        "policy": ["add_hold", "new_hold", "ivv_monthly", "cash"],
        "ending_value": [100.0, 120.0, 110.0, 90.0],
    }).with_columns(
        pl.lit(90.0).alias("total_contributions"),
        *(pl.lit(0.0).alias(field) for field in (
            "money_weighted_return", "time_weighted_return_annualized", "max_drawdown",
            "average_cash_share", "total_fees",
        )),
        pl.lit(1).alias("buy_orders"),
        pl.lit(0).alias("sell_orders"),
    )
    values = _portfolio_values().with_columns(pl.lit(0.0).alias("cash"))
    if not has_benchmark:
        summary = summary.filter(pl.col("policy") != "ivv_monthly")
        values = values.filter(pl.col("policy") != "ivv_monthly")
    summary.write_parquet(run_dir / "summary.parquet")
    values.write_parquet(run_dir / "portfolio_values.parquet")

    app = AppTest.from_file(str(app_dir / "pages" / "5_Portfolio_simulation.py")).run()

    assert not app.exception
    options = ["quality_v1 / new_hold", "quality_v1 / add_hold"]
    assert any("**Quality v1**" in option for option in app.radio[0].options)
    assert any("Ranks profitable" in option for option in app.radio[0].options)
    assert any("**New / hold**" in option for option in app.radio[1].options)
    assert any("Use monthly cash" in option for option in app.radio[1].options)
    assert any("Choose what identifies companies" in caption.value for caption in app.caption)
    assert any("Durably profitable" in markdown.value for markdown in app.markdown)
    assert app.metric[0].value == "$120.00"
    chart = json.loads(app.get("vega_lite_chart")[0].proto.spec)
    if has_benchmark:
        assert chart["layer"][0]["encoding"]["x"]["field"] == "difference_vs_ivv_monthly"
        assert chart["layer"][0]["encoding"]["y"]["sort"] == options
        assert any("**1 of 2**" in caption.value for caption in app.caption)
    else:
        assert chart["encoding"]["x"]["field"] == "ending_value"
        assert any("without a benchmark" in info.value for info in app.info)

    app.radio[1].set_value(
        next(option for option in app.radio[1].options if "Add / hold" in option)
    ).run()

    assert not app.exception
    assert app.header[-1].value == "Deep dive: quality_v1 / add_hold"
    assert app.metric[0].value == "$100.00"
