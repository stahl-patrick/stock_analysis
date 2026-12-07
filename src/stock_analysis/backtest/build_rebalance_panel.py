from __future__ import annotations

from datetime import date, timedelta

import polars as pl

from stock_analysis.features.category_lynch import (
    STALWART_MINIMUM_MARKET_CAP,
    add_rebalance_lynch_category,
)
from stock_analysis.watchlist.score_watchlist_strategies import QUALITY_WEIGHTS


def _quarter_ends(start: date, end: date) -> list[date]:
    results: list[date] = []
    year = start.year
    for current_year in range(year, end.year + 1):
        for month, day in ((3, 31), (6, 30), (9, 30), (12, 31)):
            value = date(current_year, month, day)
            if start <= value <= end:
                results.append(value)
    return results


def build_rebalance_panel(
    features: pl.DataFrame,
    company_daily_prices: pl.DataFrame,
    *,
    rebalance_dates: list[date] | None = None,
    start_date: date = date(2010, 3, 31),
    maximum_filing_age_days: int = 180,
    maximum_price_age_days: int = 7,
    minimum_price: float = 5.0,
    minimum_market_cap: float = 300_000_000.0,
    minimum_median_dollar_volume: float = 1_000_000.0,
    stalwart_minimum_market_cap: float = STALWART_MINIMUM_MARKET_CAP,
) -> pl.DataFrame:
    """Align filing/price dates for retrospective research on a selected company series.

    When `features` carries `lynch_fundamental_category`, adds `lynch_category` and
    `lynch_reason` using the rebalance-date market cap for the stalwart size rule.
    """
    required_features = {
        "cik",
        "sector",
        "period_end",
        "filing_date",
        "common_shares_outstanding",
        "fcf_ttm",
        *QUALITY_WEIGHTS,
    }
    required_prices = {
        "cik",
        "trade_date",
        "close",
        "median_dollar_volume_63d",
        "momentum_12_1_price_return",
    }
    missing_features = required_features - set(features.columns)
    missing_prices = required_prices - set(company_daily_prices.columns)
    if missing_features:
        raise ValueError(f"features is missing required columns: {sorted(missing_features)}")
    if missing_prices:
        raise ValueError(
            f"company_daily_prices is missing required columns: {sorted(missing_prices)}"
        )
    if company_daily_prices.select(
        pl.struct("cik", "trade_date").is_duplicated().any()
    ).item():
        raise ValueError("company_daily_prices must contain one row per (cik, trade_date)")
    for column in ("source", "adjustment"):
        if column in company_daily_prices.columns and (
            company_daily_prices[column].null_count() or company_daily_prices[column].n_unique() != 1
        ):
            raise ValueError("select one source and adjustment basis before building the panel")

    if rebalance_dates is None:
        last_price_date = company_daily_prices["trade_date"].max()
        if last_price_date is None:
            return pl.DataFrame()
        if not isinstance(last_price_date, date):
            raise ValueError("company_daily_prices.trade_date must contain dates")
        rebalance_dates = _quarter_ends(start_date, last_price_date)

    market_columns = [
        "cik",
        "trade_date",
        "close",
        "median_dollar_volume_63d",
        *[
            column
            for column in (
                "ticker",
                "source",
                "adjustment",
                "moving_average_200d",
                "above_moving_average_200d",
                "momentum_12_1_price_return",
            )
            if column in company_daily_prices.columns
        ],
    ]
    panels: list[pl.DataFrame] = []
    for rebalance_date in rebalance_dates:
        latest_features = (
            features.filter(
                (pl.col("filing_date") <= rebalance_date)
                & (pl.col("filing_date") >= rebalance_date - timedelta(days=maximum_filing_age_days))
            )
            .sort(["cik", "filing_date", "period_end"])
            .unique(subset=["cik"], keep="last", maintain_order=True)
        )
        latest_prices = (
            company_daily_prices.filter(
                (pl.col("trade_date") <= rebalance_date)
                & (pl.col("trade_date") >= rebalance_date - timedelta(days=maximum_price_age_days))
            )
            .select(market_columns)
            .sort(["cik", "trade_date"])
            .unique(subset=["cik"], keep="last", maintain_order=True)
        )
        if latest_features.is_empty() or latest_prices.is_empty():
            continue
        market_cap = pl.col("close") * pl.col("common_shares_outstanding")
        panel = (
            latest_features.join(latest_prices, on="cik", how="inner")
            .with_columns(
                pl.lit(rebalance_date).alias("strategy_date"),
                market_cap.alias("market_cap"),
                pl.when(market_cap > 0)
                .then(pl.col("fcf_ttm") / market_cap)
                .otherwise(None)
                .alias("fcf_yield"),
            )
            .filter(
                (pl.col("close") >= minimum_price)
                & (pl.col("market_cap") >= minimum_market_cap)
                & (
                    pl.col("median_dollar_volume_63d")
                    >= minimum_median_dollar_volume
                )
            )
        )
        if "lynch_fundamental_category" in panel.columns:
            panel = add_rebalance_lynch_category(
                panel, stalwart_minimum_market_cap=stalwart_minimum_market_cap
            )
        panels.append(panel)
    return pl.concat(panels, how="diagonal_relaxed") if panels else pl.DataFrame()
