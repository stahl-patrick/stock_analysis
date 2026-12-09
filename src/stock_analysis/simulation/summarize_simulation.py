from __future__ import annotations

from datetime import date
from typing import Any

import polars as pl

DAYS_PER_YEAR = 365.25
XIRR_LOW = -0.99
XIRR_HIGH = 10.0
XIRR_TOLERANCE = 1e-12

OUTPUT_COLUMNS = [
    "policy",
    "start_date",
    "end_date",
    "years",
    "total_contributions",
    "ending_value",
    "gain",
    "money_weighted_return",
    "time_weighted_return_annualized",
    "max_drawdown",
    "average_cash_share",
    "total_fees",
    "dividends",
    "buy_orders",
    "sell_orders",
    "cancelled_orders",
    "turnover",
    "max_holdings",
    "max_weight",
    "ending_unresolved",
    "stale_valuation_days",
]
ACTIVITY_COLUMNS = [
    "total_fees",
    "dividends",
    "sell_proceeds",
    "buy_orders",
    "sell_orders",
    "cancelled_orders",
]
COUNT_COLUMNS = [
    "buy_orders",
    "sell_orders",
    "cancelled_orders",
    "max_holdings",
    "ending_unresolved",
    "stale_valuation_days",
]
RETURN_SCHEMA = {
    "policy": pl.String,
    "start_date": pl.Date,
    "end_date": pl.Date,
    "years": pl.Float64,
    "money_weighted_return": pl.Float64,
    "time_weighted_return_annualized": pl.Float64,
    "max_drawdown": pl.Float64,
}


def summarize_simulation(
    portfolio_values: pl.DataFrame,
    cash_ledger: pl.DataFrame,
    orders: pl.DataFrame,
) -> pl.DataFrame:
    """Return one performance and activity summary row per simulation policy."""
    # Daily contribution = change in cumulative contributions (first day: the cumulative amount).
    values = (
        portfolio_values.with_columns(pl.col("date").cast(pl.Date))
        .sort("policy", "date")
        .with_columns(
            contribution=pl.col("cumulative_contributions")
            .diff()
            .fill_null(pl.col("cumulative_contributions"))
            .over("policy")
        )
    )
    series = values.group_by("policy", maintain_order=True).agg(
        pl.col("date"), pl.col("total_value"), pl.col("contribution")
    )
    returns = pl.DataFrame(
        [_return_metrics(row) for row in series.iter_rows(named=True)],
        schema=RETURN_SCHEMA,
    )

    value_stats = values.group_by("policy").agg(
        total_contributions=pl.col("cumulative_contributions").sort_by("date").last(),
        ending_value=pl.col("total_value").sort_by("date").last(),
        mean_total_value=pl.col("total_value").mean(),
        average_cash_share=pl.when(pl.col("total_value") > 0)
        .then(pl.col("cash") / pl.col("total_value"))
        .mean(),
        max_holdings=pl.col("holding_count").max(),
        max_weight=pl.col("max_weight").max(),
        ending_unresolved=pl.col("unresolved_count").sort_by("date").last(),
        stale_valuation_days=(pl.col("stale_count") > 0).sum(),
    )

    filled = pl.col("status") == "filled"
    sell = pl.col("side") == "sell"
    order_stats = orders.group_by("policy").agg(
        total_fees=pl.col("fee").cast(pl.Float64).filter(filled).sum(),
        buy_orders=(filled & (pl.col("side") == "buy")).sum(),
        sell_orders=(filled & sell).sum(),
        cancelled_orders=(pl.col("status") == "cancelled").sum(),
        sell_proceeds=pl.col("gross_amount").cast(pl.Float64).filter(filled & sell).sum(),
    )

    dividends = cash_ledger.group_by("policy").agg(
        dividends=pl.col("amount")
        .cast(pl.Float64)
        .filter(pl.col("type") == "dividend")
        .sum()
    )

    return (
        returns.join(value_stats, on="policy", how="left")
        .join(order_stats, on="policy", how="left")
        .join(dividends, on="policy", how="left")
        .with_columns(pl.col(ACTIVITY_COLUMNS).fill_null(0))
        .with_columns(
            pl.col(COUNT_COLUMNS).cast(pl.Int64),
            gain=pl.col("ending_value") - pl.col("total_contributions"),
            turnover=pl.when(pl.col("mean_total_value") > 0)
            .then(pl.col("sell_proceeds") / pl.col("mean_total_value"))
            .when(pl.col("sell_proceeds") == 0)
            .then(0.0),
        )
        .select(OUTPUT_COLUMNS)
    )


def _return_metrics(row: dict[str, Any]) -> dict[str, Any]:
    dates: list[date] = row["date"]
    totals: list[float] = row["total_value"]
    contributions: list[float] = row["contribution"]
    start, end = dates[0], dates[-1]
    years = (end - start).days / DAYS_PER_YEAR
    twr, max_drawdown = _time_weighted(totals, contributions, years)
    return {
        "policy": row["policy"],
        "start_date": start,
        "end_date": end,
        "years": years,
        "money_weighted_return": _money_weighted_return(dates, totals, contributions),
        "time_weighted_return_annualized": twr,
        "max_drawdown": max_drawdown,
    }


def _money_weighted_return(
    dates: list[date], totals: list[float], contributions: list[float]
) -> float | None:
    flows = [(day, -amount) for day, amount in zip(dates, contributions) if amount != 0]
    if not flows:
        return None
    flows.append((dates[-1], totals[-1]))
    start = dates[0]
    times = [(day - start).days / DAYS_PER_YEAR for day, _ in flows]
    amounts = [amount for _, amount in flows]

    def npv(rate: float) -> float:
        return sum(amount / (1 + rate) ** t for amount, t in zip(amounts, times))

    low, high = XIRR_LOW, XIRR_HIGH
    npv_low = npv(low)
    if npv_low * npv(high) > 0:
        return None
    while high - low > XIRR_TOLERANCE:
        mid = (low + high) / 2
        npv_mid = npv(mid)
        if npv_low * npv_mid <= 0:
            high = mid
        else:
            low, npv_low = mid, npv_mid
    return (low + high) / 2


def _time_weighted(
    totals: list[float], contributions: list[float], years: float
) -> tuple[float | None, float]:
    index = 1.0
    peak = 1.0
    max_drawdown = 0.0
    valid_days = 0
    for previous, current, contribution in zip(totals, totals[1:], contributions[1:]):
        if previous <= 0:
            continue
        index *= (current - contribution) / previous
        valid_days += 1
        peak = max(peak, index)
        max_drawdown = min(max_drawdown, index / peak - 1)
    if valid_days < 2 or years <= 0:
        return None, max_drawdown
    return max(index, 0.0) ** (1 / years) - 1, max_drawdown
