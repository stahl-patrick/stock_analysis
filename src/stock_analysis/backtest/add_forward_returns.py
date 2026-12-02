from __future__ import annotations

import calendar
from datetime import date, timedelta

import polars as pl

from stock_analysis.market_data.build_company_daily_prices import filter_company_daily_prices
from stock_analysis.market_data.select_daily_price_series import select_daily_price_series


def _add_months(value: date, months: int) -> date:
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    return date(year, month, min(value.day, calendar.monthrange(year, month)[1]))


def _benchmark_returns(
    dates: pl.DataFrame,
    daily_prices: pl.DataFrame,
    benchmark_ticker: str,
    maximum_price_age_days: int,
) -> pl.DataFrame:
    benchmark = (
        daily_prices.filter(pl.col("ticker") == benchmark_ticker)
        .select("trade_date", "close")
        .sort("trade_date")
    )
    if benchmark.is_empty():
        return dates.select("strategy_date", "horizon_months").unique().with_columns(
            pl.lit(None, dtype=pl.Float64).alias("benchmark_return")
        )
    entries = dates.select("strategy_date").unique().sort("strategy_date").join_asof(
        benchmark.rename(
            {"trade_date": "benchmark_entry_date", "close": "benchmark_entry_close"}
        ),
        left_on="strategy_date",
        right_on="benchmark_entry_date",
        strategy="backward",
    )
    exits = dates.select("strategy_date", "horizon_months", "target_date").unique().sort(
        "target_date"
    ).join_asof(
        benchmark.rename(
            {"trade_date": "benchmark_exit_date", "close": "benchmark_exit_close"}
        ),
        left_on="target_date",
        right_on="benchmark_exit_date",
        strategy="backward",
    )
    return (
        exits.join(entries, on="strategy_date", how="left")
        .with_columns(
            pl.when(
                (pl.col("strategy_date") - pl.col("benchmark_entry_date"))
                <= timedelta(days=maximum_price_age_days)
            )
            .then(pl.col("benchmark_entry_close"))
            .otherwise(None)
            .alias("benchmark_entry_close"),
            pl.when(
                (pl.col("target_date") - pl.col("benchmark_exit_date"))
                <= timedelta(days=maximum_price_age_days)
            )
            .then(pl.col("benchmark_exit_close"))
            .otherwise(None)
            .alias("benchmark_exit_close"),
        )
        .with_columns(
            pl.when(
                (pl.col("benchmark_entry_close") > 0)
                & pl.col("benchmark_exit_close").is_not_null()
            )
            .then(
                pl.col("benchmark_exit_close") / pl.col("benchmark_entry_close") - 1
            )
            .otherwise(None)
            .alias("benchmark_return")
        )
        .select("strategy_date", "horizon_months", "benchmark_return")
    )


def add_forward_returns(
    strategy_scores: pl.DataFrame,
    daily_prices: pl.DataFrame,
    *,
    source: str,
    adjustment: str,
    horizons: tuple[int, ...] = (3, 6, 12),
    benchmark_ticker: str = "IVV",
    maximum_price_age_days: int = 7,
) -> pl.DataFrame:
    """Add long-form forward price returns using stale-aware as-of exits."""
    required_scores = {"cik", "strategy_date", "close"}
    required_prices = {"cik", "trade_date", "close", "ticker"}
    missing_scores = required_scores - set(strategy_scores.columns)
    missing_prices = required_prices - set(daily_prices.columns)
    if missing_scores:
        raise ValueError(
            f"strategy_scores is missing required columns: {sorted(missing_scores)}"
        )
    if missing_prices:
        raise ValueError(f"daily_prices is missing required columns: {sorted(missing_prices)}")

    daily_prices = select_daily_price_series(daily_prices, source, adjustment)
    for column, expected in (("source", source), ("adjustment", adjustment)):
        if column in strategy_scores.columns and strategy_scores.filter(
            pl.col(column).is_null() | (pl.col(column) != expected)
        ).height:
            raise ValueError(f"strategy_scores {column} does not match selected prices")
    company_prices = (
        filter_company_daily_prices(daily_prices)
        .select("cik", "trade_date", "close")
        .sort(["cik", "trade_date"])
    )
    if company_prices.select(pl.struct("cik", "trade_date").is_duplicated().any()).item():
        raise ValueError("daily_prices must contain one company row per (cik, trade_date)")

    outputs: list[pl.DataFrame] = []
    for horizon in horizons:
        targets = strategy_scores.with_row_index("_row_id").with_columns(
            pl.col("strategy_date")
            .map_elements(
                lambda value: _add_months(value, horizon),
                return_dtype=pl.Date,
            )
            .alias("target_date"),
            pl.lit(horizon).alias("horizon_months"),
        )
        aligned = targets.sort(["cik", "target_date"]).join_asof(
            company_prices.rename(
                {"trade_date": "exit_trade_date", "close": "exit_close"}
            ),
            left_on="target_date",
            right_on="exit_trade_date",
            by="cik",
            strategy="backward",
            check_sortedness=False,
        ).with_columns(
            pl.when(
                (pl.col("target_date") - pl.col("exit_trade_date"))
                <= timedelta(days=maximum_price_age_days)
            )
            .then(pl.col("exit_close"))
            .otherwise(None)
            .alias("exit_close")
        )
        outputs.append(
            aligned.with_columns(
                pl.when((pl.col("close") > 0) & pl.col("exit_close").is_not_null())
                .then(pl.col("exit_close") / pl.col("close") - 1)
                .otherwise(None)
                .alias("forward_return"),
            ).with_columns(pl.col("forward_return").is_null().alias("missing_return"))
        )

    result = pl.concat(outputs, how="diagonal_relaxed")
    benchmark = _benchmark_returns(
        result.select("strategy_date", "horizon_months", "target_date"),
        daily_prices,
        benchmark_ticker,
        maximum_price_age_days,
    )
    result = result.join(
        benchmark,
        on=["strategy_date", "horizon_months"],
        how="left",
    )
    eligible = (
        pl.col("strategy_eligible")
        if "strategy_eligible" in result.columns
        else pl.lit(True)
    )
    group_columns = [
        column
        for column in ("strategy", "strategy_date", "horizon_months")
        if column in result.columns
    ]
    return result.with_columns(
        pl.when(eligible)
        .then(pl.col("forward_return"))
        .otherwise(None)
        .mean()
        .over(group_columns)
        .alias("eligible_universe_return")
    ).drop("_row_id")
