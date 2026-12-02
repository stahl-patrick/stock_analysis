from __future__ import annotations

from datetime import date
from typing import Any

import polars as pl

from stock_analysis.watchlist.score_watchlist_strategies import (
    QUALITY_WEIGHTS,
    RED_FLAG_COLUMNS,
    add_strategy_scores,
)

QUALITY_SCORE_COLUMNS = list(QUALITY_WEIGHTS)

# Sector percentiles behind each score, published so consumers can explain a selection.
# Missing inputs carry the neutral 0.5 the score used; check the raw column for null.
_PERCENTILE_COLUMNS = [
    *[f"{column}_percentile" for column in QUALITY_SCORE_COLUMNS],
    "fcf_yield_percentile",
    "momentum_12_1_price_return_percentile",
]

MARKET_FILTER_COLUMNS = [
    "close",
    "market_cap",
    "median_dollar_volume_63d",
]

MARKET_OUTPUT_COLUMNS = [
    "trade_date",
    "close",
    "market_cap",
    "market_cap_shares_date",
    "fcf_yield",
    "median_dollar_volume_63d",
    "moving_average_200d",
    "above_moving_average_200d",
    "momentum_12_1_price_return",
    "source",
    "adjustment",
    "technical_adjustment",
    "market_data_reference_date",
    "market_data_is_stale",
]

_QUALITY_LABELS = {
    "gross_profitability": "gross profitability",
    "fcf_margin": "FCF margin",
    "piotroski_f_score": "Piotroski F-score",
    "roa_ttm": "ROA TTM",
    "revenue_acceleration": "revenue acceleration",
}


def _apply_market_filters(
    latest: pl.DataFrame,
    *,
    minimum_price: float,
    minimum_market_cap: float,
    minimum_median_dollar_volume: float,
) -> pl.DataFrame:
    present = [column for column in MARKET_FILTER_COLUMNS if column in latest.columns]
    if not present:
        return latest
    if len(present) != len(MARKET_FILTER_COLUMNS):
        missing = sorted(set(MARKET_FILTER_COLUMNS) - set(present))
        raise ValueError(f"market screening columns are incomplete; missing: {missing}")
    return latest.filter(
        (pl.col("close") >= minimum_price)
        & (pl.col("market_cap") >= minimum_market_cap)
        & (pl.col("median_dollar_volume_63d") >= minimum_median_dollar_volume)
    )


def _strategy_date(frame: pl.DataFrame) -> date | None:
    for column in ("trade_date", "filing_date"):
        if column in frame.columns:
            value = frame[column].drop_nulls().max()
            if value is not None:
                if not isinstance(value, date):
                    raise ValueError(f"{column} must contain dates")
                return value
    return None


def _score_reason(row: dict[str, Any]) -> str:
    if row["strategy"] == "qvm":
        return (
            f"QVM: quality {row['quality_score']:.1%}, "
            f"FCF yield {row['value_score']:.1%}, "
            f"12-1 momentum {row['momentum_score']:.1%}"
        )

    ranked_signals = sorted(
        (
            (
                QUALITY_WEIGHTS[column] * float(row[f"{column}_percentile"]),
                _QUALITY_LABELS[column],
                float(row[f"{column}_percentile"]),
            )
            for column in QUALITY_SCORE_COLUMNS
            if row.get(column) is not None
        ),
        key=lambda item: (-item[0], item[1]),
    )
    leaders = ", ".join(
        f"{label} {percentile:.1%}" for _, label, percentile in ranked_signals[:3]
    )
    return f"Quality: {leaders}"


def build_watchlist(
    quality_features: pl.DataFrame,
    red_flags: pl.DataFrame,
    companies: pl.DataFrame,
    top_n: int = 100,
    *,
    market_features: pl.DataFrame | None = None,
    minimum_price: float = 5.0,
    minimum_market_cap: float = 300_000_000.0,
    minimum_median_dollar_volume: float = 1_000_000.0,
) -> pl.DataFrame:
    """Publish the top eligible, non-vetoed names for each fixed strategy."""
    if top_n <= 0:
        raise ValueError("top_n must be positive")

    latest = (
        quality_features.sort(["cik", "period_end"])
        .unique(subset=["cik"], keep="last", maintain_order=True)
        .join(red_flags, on=["cik", "period_end"], how="left")
    )
    if market_features is not None:
        if market_features["cik"].n_unique() != market_features.height:
            raise ValueError("market_features must contain at most one current row per cik")
        latest = latest.join(market_features, on="cik", how="left")

    dimension = companies.select(
        "cik",
        pl.col("name").alias("company_name"),
        "sector",
        pl.col("tickers").str.split("|").list.first().alias("company_ticker"),
    ).unique(subset=["cik"], keep="first")
    latest = _apply_market_filters(
        latest.join(dimension, on="cik", how="left"),
        minimum_price=minimum_price,
        minimum_market_cap=minimum_market_cap,
        minimum_median_dollar_volume=minimum_median_dollar_volume,
    )
    strategy_date = _strategy_date(latest)
    scored = (
        add_strategy_scores(latest.with_columns(pl.lit(strategy_date).alias("strategy_date")))
        .with_columns(
            pl.len().over(["strategy", "sector", "strategy_date"]).alias("sector_peer_count")
        )
        .filter(pl.col("strategy_eligible") & ~pl.col("forensic_veto"))
        .sort(
            ["strategy", "watchlist_score", "cik"],
            descending=[False, True, False],
        )
        .with_columns(pl.col("cik").cum_count().over("strategy").alias("score_rank"))
        .filter(pl.col("score_rank") <= top_n)
    )
    reason_columns = [
        "strategy",
        "quality_score",
        "value_score",
        "momentum_score",
        *QUALITY_SCORE_COLUMNS,
        *[f"{column}_percentile" for column in QUALITY_SCORE_COLUMNS],
    ]
    selected = (
        scored.with_columns(
            pl.struct(reason_columns)
            .map_elements(_score_reason, return_dtype=pl.String)
            .alias("reason")
        )
        .rename({"period_end": "asof_period_end", "filing_date": "event_date"})
        .sort(["strategy", "score_rank"])
    )
    return selected.select(
        "strategy",
        "cik",
        "company_ticker",
        "company_name",
        "sector",
        "strategy_date",
        "watchlist_score",
        "score_rank",
        "quality_score",
        "value_score",
        "momentum_score",
        "reason",
        "red_flags",
        "red_flag_count",
        "forensic_veto",
        *[column for column in QUALITY_SCORE_COLUMNS if column in selected.columns],
        *[column for column in _PERCENTILE_COLUMNS if column in selected.columns],
        "sector_peer_count",
        *[column for column in MARKET_OUTPUT_COLUMNS if column in selected.columns],
        "asof_period_end",
        "event_date",
    )
