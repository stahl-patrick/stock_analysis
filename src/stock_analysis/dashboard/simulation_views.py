"""Pure Polars helpers for the portfolio-simulation dashboard page (saved runs only)."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import polars as pl

CONTROL_STRATEGY = "control"
BENCHMARK_POLICY = "ivv_monthly"

SELECTED_SERIES = "Selected run"
BENCHMARK_SERIES = "IVV monthly"
CONTRIBUTIONS_SERIES = "Contributions"
CASH_LABEL = "Cash"


def list_simulation_runs(runs_root: Path) -> list[str]:
    """Experiment folders that contain summary.parquet, most recently written first."""
    if not runs_root.is_dir():
        return []
    runs = [
        (path.name, (path / "summary.parquet").stat().st_mtime)
        for path in runs_root.iterdir()
        if path.is_dir() and (path / "summary.parquet").is_file()
    ]
    runs.sort(key=lambda run: (run[1], run[0]), reverse=True)
    return [name for name, _ in runs]


def _series(portfolio_values: pl.DataFrame, strategy_key: str, policy: str) -> pl.DataFrame:
    return portfolio_values.filter(
        (pl.col("strategy_key") == strategy_key) & (pl.col("policy") == policy)
    ).sort("date")


def value_comparison(
    portfolio_values: pl.DataFrame, strategy_key: str, policy: str
) -> pl.DataFrame:
    """Long format (date, series, value): selected run, IVV monthly control, contributions."""
    selected = _series(portfolio_values, strategy_key, policy)
    benchmark = _series(portfolio_values, CONTROL_STRATEGY, BENCHMARK_POLICY)
    return pl.concat(
        [
            selected.select("date", pl.lit(SELECTED_SERIES).alias("series"), pl.col("total_value").alias("value")),
            benchmark.select("date", pl.lit(BENCHMARK_SERIES).alias("series"), pl.col("total_value").alias("value")),
            selected.select(
                "date",
                pl.lit(CONTRIBUTIONS_SERIES).alias("series"),
                pl.col("cumulative_contributions").alias("value"),
            ),
        ]
    )


def cash_share_series(
    portfolio_values: pl.DataFrame, strategy_key: str, policy: str
) -> pl.DataFrame:
    """Date and cash / total value for one run; zero total value gives a null share."""
    return _series(portfolio_values, strategy_key, policy).select(
        "date",
        pl.when(pl.col("total_value") > 0)
        .then(pl.col("cash") / pl.col("total_value"))
        .otherwise(None)
        .alias("cash_share"),
    )


def summary_with_benchmark_difference(summary: pl.DataFrame) -> pl.DataFrame:
    """Add difference_vs_ivv_monthly (ending value minus the IVV control's), best first."""
    benchmark = summary.filter(
        (pl.col("strategy_key") == CONTROL_STRATEGY) & (pl.col("policy") == BENCHMARK_POLICY)
    )["ending_value"]
    benchmark_value = benchmark[0] if len(benchmark) else None
    return summary.with_columns(
        (pl.col("ending_value") - pl.lit(benchmark_value, dtype=pl.Float64)).alias(
            "difference_vs_ivv_monthly"
        )
    ).sort("ending_value", descending=True)


def holdings_on(
    positions: pl.DataFrame, strategy_key: str, policy: str, on_date: date
) -> pl.DataFrame:
    """Holdings on exactly on_date (a valuation date), largest weight first."""
    return (
        positions.filter(
            (pl.col("strategy_key") == strategy_key)
            & (pl.col("policy") == policy)
            & (pl.col("date") == on_date)
        )
        .select("date", "ticker", "shares", "close", "value", "weight")
        .sort("weight", descending=True)
    )


def _to_date(value: Any) -> date:
    if isinstance(value, (int, float)):
        # Round to the nearest day: the browser reports local midnight, which is the previous
        # day in UTC for time zones east of Greenwich.
        return datetime.fromtimestamp(value / 1000 + 43_200, tz=timezone.utc).date()
    return date.fromisoformat(str(value)[:10])


def selection_window(
    selection: Mapping[str, Any], first: date, last: date
) -> tuple[date, date]:
    """Date range of an x-interval chart selection clamped to the run; the full run when empty.

    Vega-Lite reports temporal interval bounds as epoch milliseconds.
    """
    for interval in selection.values():
        bounds = interval.get("date") if isinstance(interval, Mapping) else None
        if bounds and len(bounds) == 2:
            start, end = sorted(_to_date(bound) for bound in bounds)
            start, end = max(start, first), min(end, last)
            if start <= end:
                return start, end
    return first, last


def window_change(
    portfolio_values: pl.DataFrame, strategy_key: str, policy: str, start: date, end: date
) -> dict[str, Any] | None:
    """Value at the first and last valuation in [start, end], contributions added after the
    first valuation, and the market gain (change in value not explained by contributions)."""
    rows = _series(portfolio_values, strategy_key, policy).filter(
        pl.col("date").is_between(start, end)
    )
    if rows.is_empty():
        return None
    first, last = rows.row(0, named=True), rows.row(-1, named=True)
    contributions = last["cumulative_contributions"] - first["cumulative_contributions"]
    return {
        "start_date": first["date"],
        "end_date": last["date"],
        "start_value": first["total_value"],
        "end_value": last["total_value"],
        "contributions": contributions,
        "market_gain": last["total_value"] - first["total_value"] - contributions,
    }


def allocation_on(
    positions: pl.DataFrame,
    portfolio_values: pl.DataFrame,
    strategy_key: str,
    policy: str,
    on_date: date,
) -> pl.DataFrame:
    """Every holding and cash on the latest valuation date on or before on_date, largest holding
    first and cash last. Columns: date, label (ticker or Cash), value, weight."""
    values = _series(portfolio_values, strategy_key, policy).filter(pl.col("date") <= on_date)
    if values.is_empty():
        return pl.DataFrame(
            schema={"date": pl.Date, "label": pl.String, "value": pl.Float64, "weight": pl.Float64}
        )
    valuation = values.row(-1, named=True)
    held = (
        holdings_on(positions, strategy_key, policy, valuation["date"])
        .sort("value", descending=True)
        .select(pl.col("ticker").cast(pl.String).alias("label"), pl.col("value").cast(pl.Float64))
    )
    cash = pl.DataFrame({"label": [CASH_LABEL], "value": [float(valuation["cash"])]})
    return (
        pl.concat([held, cash])
        .filter(pl.col("value") > 0)
        .select(
            pl.lit(valuation["date"]).alias("date"),
            "label",
            "value",
            (pl.col("value") / pl.col("value").sum()).alias("weight"),
        )
    )


def point_selection(state: Any, param: str, field: str) -> list[Any]:
    """Values of `field` picked in a chart's point selection `param`.

    `state` is the chart's Streamlit selection state (`st.session_state[key]`), or None before the
    chart has been rendered.
    """
    if not isinstance(state, Mapping):
        return []
    points = (state.get("selection") or {}).get(param) or []
    return [point[field] for point in points if isinstance(point, Mapping) and field in point]


def action_markers(
    orders: pl.DataFrame,
    portfolio_values: pl.DataFrame,
    strategy_key: str,
    policy: str,
    tickers: list[str] | None = None,
) -> pl.DataFrame:
    """Filled orders of one run placed on its value line: date, value (run total that day or the
    latest before it), ticker, side, gross_amount, reason."""
    filled = trade_log(orders, strategy_key, policy, tickers=tickers).filter(
        pl.col("status") == "filled"
    )
    run_values = _series(portfolio_values, strategy_key, policy).select(
        "date", pl.col("total_value").alias("value")
    )
    return (
        filled.select(
            pl.col("execution_date").alias("date"), "ticker", "side", "gross_amount", "reason"
        )
        .sort("date")
        .join_asof(run_values, on="date", strategy="backward")
    )


def trade_log(
    orders: pl.DataFrame,
    strategy_key: str,
    policy: str,
    sides: list[str] | None = None,
    start: date | None = None,
    end: date | None = None,
    tickers: list[str] | None = None,
) -> pl.DataFrame:
    """Orders of one run in execution order, optionally limited to sides, tickers and an
    execution-date window (the decision date when an order never executed)."""
    rows = orders.filter((pl.col("strategy_key") == strategy_key) & (pl.col("policy") == policy))
    if sides is not None:
        rows = rows.filter(pl.col("side").is_in(sides))
    if tickers is not None:
        rows = rows.filter(pl.col("ticker").is_in(tickers))
    order_date = pl.coalesce("execution_date", "decision_date")
    if start is not None:
        rows = rows.filter(order_date >= start)
    if end is not None:
        rows = rows.filter(order_date <= end)
    return rows.select(
        "execution_date",
        "decision_date",
        "ticker",
        "side",
        "status",
        "quantity",
        "price",
        "gross_amount",
        "fee",
        "reason",
    ).sort("execution_date", "decision_date", "ticker", nulls_last=True)


def limitation_notes(manifest: dict[str, Any]) -> list[str]:
    """Plain-language limitations for the flags a run's manifest records as not controlled."""
    notes: list[str] = []
    if not manifest.get("survivorship_controlled", False):
        notes.append("current company universe — survivorship is not controlled")
    if not manifest.get("restatement_controlled", False):
        notes.append("fundamentals are restated values")
    if not manifest.get("point_in_time_safe", False):
        notes.append("not point-in-time safe")
    if manifest.get("pre_tax", True):
        notes.append("pre-tax")
    if manifest.get("zero_slippage", True):
        notes.append("zero slippage")
    if not manifest.get("settlement_delay", False):
        notes.append("no settlement delay")
    return notes
