from __future__ import annotations

from datetime import date

import polars as pl

# Actions that end a security's listing and pay its holders (or pay nothing).
TERMINAL_ACTION_TYPES = (
    "cash_merger",
    "stock_merger",
    "stock_and_cash_merger",
    "worthless_removal",
    "redemption",
)
_STOCK_CONSIDERATION = ("stock_merger", "stock_and_cash_merger")
# Terminal actions of different types this close together are alternative or prorated legs
# of one deal (e.g. a cash-or-stock election), so no single leg is the holder's outcome.
_ELECTION_WINDOW_DAYS = 31


def build_listing_history(
    prices: pl.DataFrame,
    corporate_actions: pl.DataFrame,
    *,
    as_of: date | None = None,
    stale_after_days: int = 10,
) -> pl.DataFrame:
    """One row per ticker: observed trading span and how the listing ended, if it did.

    `prices` is one raw (unadjusted) price source (`ticker`, `trade_date`, `close`).
    Tickers come from both the prices and the corporate actions, so market-wide terminal
    actions add delisted securities that have no price history here. For each ticker the
    latest terminal action (merger, worthless removal, redemption) or, failing that, name
    change defines the end. The delisting value per old share is

        cash_rate + (new_rate / old_rate) * acquirer close on or before the end date

    and is 0.0 for a worthless removal. It stays null when a stock component cannot be
    priced, or when the ticker has terminal actions of different types within 31 days of
    its end (`consideration_ambiguous`, e.g. a cash-or-stock election), so missing value is
    never reported as a total loss. `delisting_return`
    compares it with the ticker's last raw close on or before the end date.

    `status` is `delisted`, `renamed`, `active` (priced within `stale_after_days` of
    `as_of`, default the latest price date), `stopped_trading` (prices end earlier with no
    known action: an unexplained gap that may hide a delisting), or `no_prices`.
    Tickers can be reused by later companies; this table keys on the symbol only.
    """
    required = {"ticker", "trade_date", "close"}
    missing = required - set(prices.columns)
    if missing:
        raise ValueError(f"prices is missing required columns: {sorted(missing)}")
    if "adjustment" in prices.columns and prices.filter(pl.col("adjustment") != "raw").height:
        raise ValueError("listing history requires raw (unadjusted) closes")
    if "source" in prices.columns and prices["source"].n_unique() > 1:
        raise ValueError("select a single price source before building listing history")
    closes = prices.select("ticker", "trade_date", "close").sort("ticker", "trade_date")
    if as_of is None:
        as_of = closes["trade_date"].max()

    span = closes.group_by("ticker").agg(
        pl.col("trade_date").min().alias("first_trade_date"),
        pl.col("trade_date").max().alias("last_trade_date"),
    )
    terminal = corporate_actions.filter(
        pl.col("action_type").is_in(TERMINAL_ACTION_TYPES) & pl.col("symbol").is_not_null()
    ).select(
        pl.col("symbol").str.to_uppercase().alias("ticker"),
        "action_type",
        pl.coalesce("effective_date", "payable_date", "process_date").alias("end_date"),
    )
    ambiguous = (
        terminal.filter(
            pl.col("end_date")
            >= pl.col("end_date").max().over("ticker") - pl.duration(days=_ELECTION_WINDOW_DAYS)
        )
        .group_by("ticker")
        .agg((pl.col("action_type").n_unique() > 1).alias("consideration_ambiguous"))
    )
    ending = (
        corporate_actions.filter(
            pl.col("action_type").is_in([*TERMINAL_ACTION_TYPES, "name_change"])
            & pl.col("symbol").is_not_null()
        )
        .with_columns(
            pl.col("symbol").str.to_uppercase().alias("ticker"),
            pl.coalesce("effective_date", "payable_date", "process_date").alias("end_date"),
            pl.col("action_type").is_in(TERMINAL_ACTION_TYPES).alias("is_terminal"),
        )
        .sort("ticker", "is_terminal", "end_date", "action_id")
        .group_by("ticker", maintain_order=True)
        .agg(pl.all().last(), pl.col("is_terminal").sum().alias("terminal_action_count"))
        .select(
            "ticker",
            "end_date",
            pl.col("action_type").alias("end_action_type"),
            pl.col("action_id").alias("end_action_id"),
            pl.col("new_symbol").str.to_uppercase().alias("successor_symbol"),
            "cash_rate",
            pl.when(pl.col("action_type").is_in(_STOCK_CONSIDERATION) & (pl.col("old_rate") > 0))
            .then(pl.col("new_rate") / pl.col("old_rate"))
            .alias("successor_shares_per_share"),
            "terminal_action_count",
            "is_terminal",
        )
    )

    history = (
        span.join(ending, on="ticker", how="full", coalesce=True)
        .with_columns(pl.coalesce("end_date", pl.lit(as_of)).alias("_price_cutoff"))
        .sort("ticker", "_price_cutoff")
    )
    last_close = history.select("ticker", "_price_cutoff").join_asof(
        closes.rename({"trade_date": "last_close_date", "close": "last_close"}),
        left_on="_price_cutoff",
        right_on="last_close_date",
        by="ticker",
        strategy="backward",
        check_sortedness=False,
    )
    successor_close = (
        history.filter(pl.col("successor_symbol").is_not_null())
        .select("ticker", pl.col("successor_symbol").alias("_successor"), "_price_cutoff")
        .sort("_successor", "_price_cutoff")
        .join_asof(
            closes.rename({
                "ticker": "_successor",
                "trade_date": "successor_close_date",
                "close": "successor_close",
            }),
            left_on="_price_cutoff",
            right_on="successor_close_date",
            by="_successor",
            strategy="backward",
            check_sortedness=False,
        )
        .select("ticker", "successor_close_date", "successor_close")
    )
    history = (
        history.join(last_close, on=["ticker", "_price_cutoff"], how="left")
        .join(successor_close, on="ticker", how="left")
        .join(ambiguous, on="ticker", how="left")
        .with_columns(pl.col("consideration_ambiguous").fill_null(False))
    )

    action = pl.col("end_action_type")
    stock_value = pl.col("successor_shares_per_share") * pl.col("successor_close")
    delisting_value = (
        pl.when(pl.col("consideration_ambiguous"))
        .then(None)
        .when(action == "worthless_removal")
        .then(0.0)
        .when(action.is_in(_STOCK_CONSIDERATION))
        .then(pl.col("cash_rate").fill_null(0.0) + stock_value)
        .when(action.is_in(TERMINAL_ACTION_TYPES))
        .then(pl.col("cash_rate"))
    )
    status = (
        pl.when(pl.col("is_terminal").fill_null(False))
        .then(pl.lit("delisted"))
        .when(action == "name_change")
        .then(pl.lit("renamed"))
        .when(pl.col("last_trade_date").is_null())
        .then(pl.lit("no_prices"))
        .when((pl.lit(as_of) - pl.col("last_trade_date")).dt.total_days() <= stale_after_days)
        .then(pl.lit("active"))
        .otherwise(pl.lit("stopped_trading"))
    )
    return (
        history.with_columns(delisting_value.alias("delisting_value"), status.alias("status"))
        .with_columns(
            pl.when(pl.col("last_close") > 0)
            .then(pl.col("delisting_value") / pl.col("last_close") - 1)
            .alias("delisting_return"),
            pl.col("terminal_action_count").fill_null(0),
        )
        .select(
            "ticker",
            "status",
            "first_trade_date",
            "last_trade_date",
            "end_date",
            "end_action_type",
            "end_action_id",
            "terminal_action_count",
            "consideration_ambiguous",
            "successor_symbol",
            "cash_rate",
            "successor_shares_per_share",
            "successor_close_date",
            "successor_close",
            "last_close_date",
            "last_close",
            "delisting_value",
            "delisting_return",
        )
        .sort("ticker")
    )
