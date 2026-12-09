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


def _single_basis(prices: pl.DataFrame) -> tuple[str | None, str | None]:
    values: list[str | None] = []
    for column in ("source", "adjustment"):
        if column not in prices.columns:
            values.append(None)
            continue
        if prices[column].null_count() or prices[column].n_unique() != 1:
            raise ValueError("select one source and adjustment basis before building the panel")
        values.append(prices[column][0])
    return values[0], values[1]


def build_rebalance_panel(
    features: pl.DataFrame,
    company_daily_prices: pl.DataFrame,
    *,
    raw_company_daily_prices: pl.DataFrame | None = None,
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

    `close` stays on the selected basis and is the entry price for forward returns. When
    the selected basis is adjusted, `raw_company_daily_prices` (the same source on the
    `raw` basis) is required: adjusted history embeds later splits and dividends, so the
    price floor, market cap, FCF yield, and liquidity use the raw close of the same date
    (`raw_close`) instead.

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
    source, adjustment = _single_basis(company_daily_prices)
    raw_prices: pl.DataFrame | None = None
    if raw_company_daily_prices is not None:
        missing_raw = {"cik", "trade_date", "close", "median_dollar_volume_63d"} - set(
            raw_company_daily_prices.columns
        )
        if missing_raw:
            raise ValueError(
                f"raw_company_daily_prices is missing required columns: {sorted(missing_raw)}"
            )
        raw_source, raw_adjustment = _single_basis(raw_company_daily_prices)
        if raw_adjustment != "raw" or raw_source != source:
            raise ValueError("raw_company_daily_prices must be the selected source on the raw basis")
        if raw_company_daily_prices.select(
            pl.struct("cik", "trade_date").is_duplicated().any()
        ).item():
            raise ValueError("raw_company_daily_prices must contain one row per (cik, trade_date)")
        raw_prices = raw_company_daily_prices.select(
            "cik",
            "trade_date",
            pl.col("close").alias("raw_close"),
            pl.col("median_dollar_volume_63d").alias("raw_median_dollar_volume_63d"),
        )
    elif adjustment not in (None, "raw", "unknown"):
        raise ValueError(
            "adjusted prices embed later splits and dividends; pass raw_company_daily_prices "
            "for the price floor, market cap, and FCF yield"
        )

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
        if raw_prices is not None:
            latest_prices = latest_prices.join(raw_prices, on=["cik", "trade_date"], how="left")
            level_close = pl.col("raw_close")
            liquidity = pl.col("raw_median_dollar_volume_63d")
        else:
            level_close = pl.col("close")
            liquidity = pl.col("median_dollar_volume_63d")
        market_cap = level_close * pl.col("common_shares_outstanding")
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
                (level_close >= minimum_price)
                & (pl.col("market_cap") >= minimum_market_cap)
                & (liquidity >= minimum_median_dollar_volume)
            )
        )
        if "lynch_fundamental_category" in panel.columns:
            panel = add_rebalance_lynch_category(
                panel, stalwart_minimum_market_cap=stalwart_minimum_market_cap
            )
        panels.append(panel)
    return pl.concat(panels, how="diagonal_relaxed") if panels else pl.DataFrame()
