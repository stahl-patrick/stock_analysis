from __future__ import annotations

import polars as pl

# Actions whose effect on a holder's value this series reproduces.
_CASH_TYPES = ("cash_dividend", "capital_gains_distribution")
_SHARE_TYPES = ("forward_split", "reverse_split", "stock_dividend")
# Actions that change a holder's value in ways price and cash alone cannot measure.
_UNHANDLED_TYPES = ("spin_off", "unit_split", "rights_distribution", "reorganization")


def build_total_return_series(prices: pl.DataFrame, corporate_actions: pl.DataFrame) -> pl.DataFrame:
    """Daily price and total returns per ticker from raw closes and corporate actions.

    `prices` must hold one raw (unadjusted) series per ticker: `ticker`, `trade_date`,
    `close`, `source`, `adjustment == "raw"`. Each action counts on the first observed
    trading date on or after its ex-date. On that date a holder of one share before the
    action holds `split_ratio` shares and received `cash_dividend` per pre-action share:

        price_return = close * split_ratio / previous_close - 1
        total_return = (close * split_ratio + cash_dividend) / previous_close - 1

    A day with an action this series cannot value (spin-off, unit split, rights,
    reorganization, or a non-USD cash amount) has null returns and lists the action in
    `unhandled_actions`, so missing value is never reported as a zero return. Returns span
    consecutive observed rows; `previous_trade_date` exposes gaps. `total_return_index`
    starts at 1.0 on each ticker's first row and stays null after its first null return.
    """
    required = {"ticker", "trade_date", "close", "source", "adjustment"}
    missing = required - set(prices.columns)
    if missing:
        raise ValueError(f"prices is missing required columns: {sorted(missing)}")
    if prices.filter(pl.col("adjustment") != "raw").height or prices["adjustment"].null_count():
        raise ValueError("total returns require raw (unadjusted) closes")
    if prices["source"].n_unique() > 1:
        raise ValueError("select a single price source before building total returns")
    if prices.select(pl.struct("ticker", "trade_date").is_duplicated().any()).item():
        raise ValueError("prices must contain one row per (ticker, trade_date)")

    series = prices.select("ticker", "trade_date", "close", "source").sort("ticker", "trade_date")
    actions = (
        corporate_actions.filter(
            pl.col("action_type").is_in([*_CASH_TYPES, *_SHARE_TYPES, *_UNHANDLED_TYPES])
            & pl.col("ex_date").is_not_null()
            & pl.col("symbol").is_not_null()
        )
        .select(
            pl.col("symbol").str.to_uppercase().alias("ticker"),
            "ex_date",
            "action_type",
            "cash_rate",
            "old_rate",
            "new_rate",
            "currency",
        )
        .sort("ticker", "ex_date")
        .join_asof(
            series.select("ticker", "trade_date"),
            left_on="ex_date",
            right_on="trade_date",
            by="ticker",
            strategy="forward",
            check_sortedness=False,
        )
        .filter(pl.col("trade_date").is_not_null())
    )
    usd = pl.col("currency").is_null() | (pl.col("currency") == "USD")
    is_cash = pl.col("action_type").is_in(_CASH_TYPES)
    is_share = pl.col("action_type").is_in(_SHARE_TYPES)
    unhandled = (
        pl.col("action_type").is_in(_UNHANDLED_TYPES)
        | (is_cash & (~usd | pl.col("cash_rate").is_null()))
        | (is_share & ~((pl.col("old_rate") > 0) & (pl.col("new_rate") > 0)))
    )
    # Alpaca sometimes emits both a forward_split and a stock_dividend with the same ratio
    # on the same ex_date (e.g. a 50% stock dividend / 3-for-2 split); count it once.
    actions = actions.with_columns(
        pl.when(is_share & ~unhandled)
        .then((pl.col("new_rate") / pl.col("old_rate")).round(4))
        .alias("_share_ratio_key")
    ).with_columns(
        (
            (pl.col("action_type") == "stock_dividend")
            & pl.col("_share_ratio_key").is_not_null()
            & (pl.col("action_type") == "forward_split")
            .any()
            .over(["ticker", "trade_date", "_share_ratio_key"])
        ).alias("_duplicate_stock_dividend")
    )
    daily_actions = actions.group_by("ticker", "trade_date").agg(
        pl.col("cash_rate").filter(is_cash & ~unhandled).sum().alias("cash_dividend"),
        (pl.col("new_rate") / pl.col("old_rate"))
        .filter(is_share & ~unhandled & ~pl.col("_duplicate_stock_dividend"))
        .product()
        .alias("split_ratio"),
        pl.col("action_type").filter(unhandled).unique().sort().alias("unhandled_actions"),
    )

    previous_close = pl.col("close").shift(1).over("ticker")
    valid = (
        (previous_close > 0)
        & pl.col("close").is_not_null()
        & (pl.col("unhandled_actions").list.len() == 0)
    )
    held_value = pl.col("close") * pl.col("split_ratio")
    returns = series.join(daily_actions, on=["ticker", "trade_date"], how="left").with_columns(
        pl.col("cash_dividend").fill_null(0.0),
        pl.col("split_ratio").fill_null(1.0),
        pl.col("unhandled_actions").fill_null(pl.lit([], dtype=pl.List(pl.String))),
        pl.col("trade_date").shift(1).over("ticker").alias("previous_trade_date"),
        previous_close.alias("previous_close"),
    ).with_columns(
        pl.when(valid).then(held_value / pl.col("previous_close") - 1).alias("price_return"),
        pl.when(valid)
        .then((held_value + pl.col("cash_dividend")) / pl.col("previous_close") - 1)
        .alias("total_return"),
    )
    first_row = pl.col("previous_trade_date").is_null()
    growth = pl.when(first_row).then(1.0).otherwise(1 + pl.col("total_return"))
    broken = growth.is_null().cast(pl.Int32).cum_sum().over("ticker") > 0
    return returns.with_columns(
        pl.when(~broken).then(growth.cum_prod().over("ticker")).alias("total_return_index"),
    ).select(
        "ticker",
        "trade_date",
        "source",
        "close",
        "previous_trade_date",
        "previous_close",
        "split_ratio",
        "cash_dividend",
        "unhandled_actions",
        "price_return",
        "total_return",
        "total_return_index",
    )
