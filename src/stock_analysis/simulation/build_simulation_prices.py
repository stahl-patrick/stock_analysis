from __future__ import annotations

from datetime import date

import polars as pl

from stock_analysis.market_data.build_company_daily_prices import filter_company_daily_prices
from stock_analysis.market_data.build_security_master import select_security_master_prices

PRICE_COLUMNS = [
    "instrument_id",
    "ticker",
    "trade_date",
    "open",
    "close",
    "split_ratio",
    "cash_dividend",
    "unhandled_actions",
]


def build_simulation_prices(
    raw_daily_prices: pl.DataFrame,
    total_return: pl.DataFrame,
    listing_history: pl.DataFrame,
    *,
    benchmark_ticker: str = "IVV",
    ciks: list[str] | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    security_master: pl.DataFrame | None = None,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Build raw-price simulation rows with corporate actions, plus delisting outcomes.

    `raw_daily_prices` must hold one source on the raw basis. Company instruments are keyed by
    10-digit CIK, the benchmark by its ticker. When `security_master` is provided, company bars
    are resolved through `select_security_master_prices` (dated CIK intervals, including
    delisted and renamed tickers, excluding ambiguous symbol reuse) instead of today's primary
    series filter.
    """
    sources = raw_daily_prices["source"].unique().to_list()
    adjustments = raw_daily_prices["adjustment"].unique().to_list()
    if len(sources) != 1:
        raise ValueError(f"raw_daily_prices must contain exactly one source, found {sources}")
    if adjustments != ["raw"]:
        raise ValueError(f"raw_daily_prices must be on the raw basis, found {adjustments}")
    source = sources[0]

    company = (
        select_security_master_prices(
            raw_daily_prices, security_master, source=source, adjustment="raw"
        )
        if security_master is not None
        else filter_company_daily_prices(raw_daily_prices)
    )
    if ciks is not None:
        company = company.filter(pl.col("cik").cast(pl.String).str.zfill(10).is_in(
            [str(cik).zfill(10) for cik in ciks]
        ))
    company = company.with_columns(pl.col("cik").cast(pl.String).str.zfill(10).alias("instrument_id"))
    benchmark = raw_daily_prices.filter(pl.col("ticker") == benchmark_ticker).with_columns(
        pl.lit(benchmark_ticker).alias("instrument_id")
    )

    actions = total_return
    if "source" in actions.columns:
        actions = actions.filter(pl.col("source") == source)
    actions = actions.select(
        "ticker", "trade_date", "split_ratio", "cash_dividend", "unhandled_actions"
    )

    rows = (
        pl.concat([company.select("instrument_id", "ticker", "trade_date", "open", "close"),
                   benchmark.select("instrument_id", "ticker", "trade_date", "open", "close")])
        .join(actions, on=["ticker", "trade_date"], how="left")
        .with_columns(
            pl.col("split_ratio").cast(pl.Float64).fill_null(1.0),
            pl.col("cash_dividend").cast(pl.Float64).fill_null(0.0),
            pl.col("unhandled_actions").cast(pl.List(pl.String)).fill_null(
                pl.lit([], dtype=pl.List(pl.String))
            ),
        )
        .select(PRICE_COLUMNS)
        .sort("instrument_id", "trade_date")
    )
    if rows.select(pl.struct("instrument_id", "trade_date").is_duplicated().any()).item():
        raise ValueError("simulation prices contain duplicate (instrument_id, trade_date) rows")

    in_range = pl.lit(True)
    if start_date is not None:
        in_range &= pl.col("trade_date") >= start_date
    if end_date is not None:
        in_range &= pl.col("trade_date") <= end_date
    prices = rows.filter(in_range)
    if prices.filter(pl.col("instrument_id") == benchmark_ticker).is_empty():
        raise ValueError(f"benchmark {benchmark_ticker!r} has no price rows in range")

    last_rows = (
        rows.filter(pl.col("instrument_id") != benchmark_ticker)
        .group_by("instrument_id")
        .agg(
            pl.col("ticker").last(),
            pl.col("trade_date").last().alias("last_trade_date"),
        )
        .join(prices.select("instrument_id").unique(), on="instrument_id", how="semi")
    )
    delistings = (
        last_rows.join(
            listing_history.filter(pl.col("status") == "delisted").select(
                "ticker",
                "end_date",
                pl.when(pl.col("consideration_ambiguous").fill_null(False))
                .then(None)
                .otherwise(pl.col("delisting_value"))
                .cast(pl.Float64)
                .alias("delisting_value"),
            ),
            on="ticker",
            how="inner",
        )
        .filter(pl.col("end_date") >= pl.col("last_trade_date"))
    )
    if end_date is not None:
        delistings = delistings.filter(pl.col("end_date") <= end_date)
    delistings = delistings.select(
        "instrument_id", "ticker", "end_date", "delisting_value", "last_trade_date"
    ).sort("instrument_id")
    return prices, delistings
