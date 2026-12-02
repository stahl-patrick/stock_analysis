from __future__ import annotations

from datetime import timedelta

import polars as pl

from stock_analysis.watchlist.score_watchlist_strategies import QUALITY_WEIGHTS

DEFAULT_PERCENTILE_METRICS = [*QUALITY_WEIGHTS, "revenue_trend_rolling_12_months"]


def company_sector_percentiles(
    cik: str,
    quality: pl.DataFrame,
    companies: pl.DataFrame,
    metrics: list[str] | None = None,
    max_age_days: int = 365,
) -> pl.DataFrame:
    """The company's latest value of each metric and its percentile within its sector.

    Uses the watchlist's cross-section: each company's latest `quality` row, sector from
    `companies` (missing sector = "Unknown"), percentile = average rank / non-null count,
    higher is better. Unlike the watchlist score, missing values are not given a neutral
    0.5: a null metric has a null percentile and is not counted as a peer.

    Peers whose latest period ended more than `max_age_days` before the company's latest
    period are excluded so long-dead filers do not dilute the comparison. The watchlist
    itself also applies market filters this helper does not, so values can differ from
    the watchlist's published percentiles.

    Returns one row per metric: metric, value, percentile, peer_count, sector, period_end.
    Empty when the company has no quality rows.
    """
    metrics = metrics or DEFAULT_PERCENTILE_METRICS
    schema = {
        "metric": pl.String,
        "value": pl.Float64,
        "percentile": pl.Float64,
        "peer_count": pl.UInt32,
        "sector": pl.String,
        "period_end": pl.Date,
    }
    latest = quality.sort(["cik", "period_end"]).unique(
        subset=["cik"], keep="last", maintain_order=True
    )
    own = latest.filter(pl.col("cik") == cik)
    if own.is_empty():
        return pl.DataFrame(schema=schema)
    own_period_end = own["period_end"][0]

    sectors = companies.select("cik", "sector").unique(subset=["cik"], keep="first")
    peers = (
        latest.filter(pl.col("period_end") >= own_period_end - timedelta(days=max_age_days))
        .join(sectors, on="cik", how="left")
        .with_columns(pl.col("sector").fill_null("Unknown"))
    )
    sector = peers.filter(pl.col("cik") == cik)["sector"][0]
    peers = peers.filter(pl.col("sector") == sector)

    ranked = peers.select(
        "cik",
        *[
            (pl.col(metric).rank(method="average") / pl.col(metric).count()).alias(metric)
            for metric in metrics
        ],
    ).filter(pl.col("cik") == cik)
    return pl.DataFrame(
        {
            "metric": metrics,
            "value": [own[metric].cast(pl.Float64)[0] for metric in metrics],
            "percentile": [ranked[metric][0] for metric in metrics],
            "peer_count": [peers[metric].count() for metric in metrics],
            "sector": sector,
            "period_end": own_period_end,
        },
        schema=schema,
    )
