from __future__ import annotations

import polars as pl


STOOQ_ANALYTICAL_EXCLUSIONS = {
    "SNYR": (
        "Verified in the Stooq archive: zero OHLC on 2021-12-10, 2021-12-14 and "
        "2021-12-16 produces infinite momentum on 2025-09-12, 2025-09-15 and "
        "2025-09-16. Sparse history makes 252 observations span years. Retain "
        "source rows, but exclude this series from analysis pending source repair."
    ),
}


def excluded_price_series() -> pl.Expr:
    """Identify documented source-specific exclusions without deleting observations."""
    return ((pl.col("source") == "stooq") & pl.col("ticker").is_in(
        list(STOOQ_ANALYTICAL_EXCLUSIONS)
    )).fill_null(False)


def select_daily_price_series(
    prices: pl.DataFrame, source: str, adjustment: str
) -> pl.DataFrame:
    """Select one exact provider/basis, excluding documented unreliable series."""
    required = {"ticker", "trade_date", "source", "adjustment"}
    missing = required - set(prices.columns)
    if missing:
        raise ValueError(f"prices is missing required columns: {sorted(missing)}")
    selected = prices.filter(
        (pl.col("source") == source) & (pl.col("adjustment") == adjustment)
        & ~excluded_price_series()
    )
    if selected.is_empty():
        raise ValueError(f"No daily prices for source={source!r}, adjustment={adjustment!r}")
    if selected.select(pl.struct("ticker", "trade_date").is_duplicated().any()).item():
        raise ValueError("selected daily prices contain duplicate (ticker, trade_date) rows")
    return selected.sort(["ticker", "trade_date"])