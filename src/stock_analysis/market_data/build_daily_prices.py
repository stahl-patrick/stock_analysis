from __future__ import annotations

import polars as pl

from stock_analysis.market_data.build_company_daily_prices import build_company_daily_prices
from stock_analysis.market_data.build_stooq_security_bridge import build_stooq_security_bridge


def build_daily_prices(
    daily_bars: pl.DataFrame,
    companies: pl.DataFrame,
    securities: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """Annotate all observations, using retrospective company-primary/liquidity selection.

    Optional ticker-grain securities supply exchange and instrument_type when absent.
    Unknown classifications are not inferred from a CIK. Liquidity uses one complete
    lexically selected source/basis per ticker, never a per-day provider splice.
    """
    required = {"ticker", "trade_date", "open", "high", "low", "close", "volume", "source", "adjustment"}
    missing = required - set(daily_bars.columns)
    if missing:
        raise ValueError(f"daily_bars is missing required columns: {sorted(missing)}")
    trade_date = (
        pl.col("trade_date").str.to_date()
        if daily_bars.schema["trade_date"] == pl.String
        else pl.col("trade_date").cast(pl.Date)
    )
    prices = daily_bars.with_columns(
        pl.col("ticker").cast(pl.String).str.to_uppercase(),
        trade_date,
    )
    key = ["ticker", "trade_date", "source", "adjustment"]
    if prices.select(pl.any_horizontal(pl.col(key).is_null()).any()).item():
        raise ValueError("daily price identity cannot contain nulls")
    if prices.select(pl.struct(key).is_duplicated().any()).item():
        raise ValueError("daily prices contain duplicate (ticker, trade_date, source, adjustment) rows")
    if prices.filter(~pl.col("adjustment").is_in(["raw", "all", "unknown", "split", "dividend", "spin-off"])).height:
        raise ValueError("unsupported adjustment basis")
    prices = prices.with_columns(
        pl.when(pl.col("adjustment") == "unknown")
        .then(pl.lit(None, dtype=pl.Boolean))
        .otherwise(pl.col("adjustment") != "raw")
        .alias("is_adjusted")
    )
    for column, default in (("instrument_type", "UNKNOWN"), ("exchange", "")):
        if column not in prices.columns:
            prices = prices.with_columns(pl.lit(None, dtype=pl.String).alias(column))
        if securities is not None and column in securities.columns:
            reference = securities.select(
                pl.col("ticker").str.to_uppercase(), pl.col(column).alias("_reference")
            ).unique()
            if reference["ticker"].is_duplicated().any():
                raise ValueError(f"securities has conflicting {column} values per ticker")
            prices = prices.join(reference, on="ticker", how="left", validate="m:1").with_columns(
                pl.when(pl.col(column).is_null() | pl.col(column).is_in([default, ""]))
                .then(pl.coalesce("_reference", column))
                .otherwise(pl.col(column))
                .alias(column)
            ).drop("_reference")
        prices = prices.with_columns(pl.col(column).fill_null(default).str.to_uppercase())

    mapping_keys = ["ticker", "exchange", "instrument_type"]
    bridge = build_stooq_security_bridge(
        prices.select(mapping_keys).unique().with_columns(pl.col("ticker").alias("stooq_symbol")),
        companies,
    ).drop("stooq_symbol")
    annotations = ["cik", "company_ticker", "mapping_status", "is_primary_series", "primary_selection_reason"]
    prices = prices.drop([column for column in annotations if column in prices.columns]).join(
        bridge, on=mapping_keys, how="left", validate="m:1"
    )
    representative = prices.select("ticker", "source", "adjustment").unique().sort(
        ["ticker", "source", "adjustment"]
    ).unique(subset="ticker", keep="first", maintain_order=True)
    ranking_prices = prices.join(representative, on=["ticker", "source", "adjustment"], how="inner").with_columns(
        pl.col("ticker").alias("stooq_symbol"),
        (pl.col("close") * pl.col("volume")).alias("dollar_volume"),
    )
    primary = build_company_daily_prices(ranking_prices, companies).select(
        "cik", "ticker", "primary_selection_reason"
    ).unique()
    return prices.join(primary, on=["cik", "ticker"], how="left", validate="m:1").with_columns(
        ((pl.col("instrument_type") == "STOCK") & pl.col("primary_selection_reason").is_not_null())
        .alias("is_primary_series")
    ).sort(key)