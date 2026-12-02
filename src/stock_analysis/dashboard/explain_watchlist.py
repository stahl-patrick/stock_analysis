from __future__ import annotations

from dataclasses import dataclass

import polars as pl

from stock_analysis.watchlist.score_watchlist_strategies import (
    QUALITY_WEIGHTS,
    QVM_BLOCK_WEIGHTS,
)


@dataclass(frozen=True)
class WatchlistFeature:
    column: str
    label: str
    kind: str  # format_value kind
    description: str


QUALITY_FEATURES = [
    WatchlistFeature(
        "gross_profitability", "Gross profitability", "percent",
        "TTM gross profit (revenue − cost of revenue) divided by the average of the last four "
        "quarters' total assets: gross profit earned per dollar of assets (Novy-Marx).",
    ),
    WatchlistFeature(
        "fcf_margin", "FCF margin", "percent",
        "TTM free cash flow (operating cash flow − capital expenditure) divided by TTM "
        "revenue: how much of each sales dollar turns into spendable cash.",
    ),
    WatchlistFeature(
        "piotroski_f_score", "Piotroski F-score", "count",
        "0–9 count of TTM-based tests: positive and improving ROA, positive operating cash "
        "flow above net income, lower leverage, better current ratio, no share issuance, "
        "rising gross margin and asset turnover. Missing data counts as a failed test.",
    ),
    WatchlistFeature(
        "roa_ttm", "ROA (TTM)", "percent",
        "Return on assets: TTM net income divided by the average of the last four quarters' "
        "total assets.",
    ),
    WatchlistFeature(
        "revenue_acceleration", "Revenue acceleration", "percent",
        "Change in year-over-year TTM revenue growth versus the previous quarter (in "
        "percentage points): positive means growth is speeding up.",
    ),
]

QVM_FEATURES = [
    WatchlistFeature(
        "fcf_yield", "FCF yield (value)", "percent",
        "TTM free cash flow divided by market capitalisation (latest close × latest reported "
        "shares): higher means cheaper relative to the cash the business generates.",
    ),
    WatchlistFeature(
        "momentum_12_1_price_return", "12-1 momentum", "percent",
        "Price return from about 12 months to 1 month ago (252 to 21 trading days), skipping "
        "the latest month.",
    ),
]

_QVM_BLOCK_FOR_FEATURE = {
    "fcf_yield": ("value_score", QVM_BLOCK_WEIGHTS["value_score"]),
    "momentum_12_1_price_return": ("momentum_score", QVM_BLOCK_WEIGHTS["momentum_score"]),
}


def feature_weights(strategy: str) -> dict[str, float]:
    """Effective weight of each raw feature in the strategy's final score."""
    if strategy == "quality":
        return dict(QUALITY_WEIGHTS)
    if strategy == "qvm":
        quality_block = QVM_BLOCK_WEIGHTS["quality_score"]
        weights = {column: weight * quality_block for column, weight in QUALITY_WEIGHTS.items()}
        weights.update({column: block[1] for column, block in _QVM_BLOCK_FOR_FEATURE.items()})
        return weights
    raise ValueError(f"unknown strategy: {strategy!r}")


def explain_watchlist(watchlist: pl.DataFrame, strategy: str) -> pl.DataFrame:
    """Rows of one strategy with per-feature contributions to `watchlist_score`.

    `{feature}_contribution` = effective weight × sector percentile, so contributions sum to
    the score. `{feature}_is_missing` marks inputs the score treated as a neutral 0.5.
    Requires the percentile columns published by `build_watchlist`.
    """
    weights = feature_weights(strategy)
    missing = [
        f"{column}_percentile" for column in weights if f"{column}_percentile" not in watchlist.columns
    ]
    if missing:
        raise ValueError(
            f"watchlist lacks published percentiles {missing}; rebuild it with the current code"
        )
    rows = watchlist.filter(pl.col("strategy") == strategy).sort("score_rank")
    return rows.with_columns(
        *[
            (pl.col(f"{column}_percentile") * weight).alias(f"{column}_contribution")
            for column, weight in weights.items()
        ],
        *[pl.col(column).is_null().alias(f"{column}_is_missing") for column in weights],
    )
