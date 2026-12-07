from __future__ import annotations

import os
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl


def _default_reference_dir() -> Path:
    if override := os.environ.get("STOCK_ANALYSIS_REFERENCE_DIR"):
        return Path(override)
    for root in (Path(__file__).resolve().parents[3], Path.cwd()):
        candidate = root / "reference" / "activism"
        if candidate.exists():
            return candidate
    return Path(__file__).resolve().parents[3] / "reference" / "activism"


REFERENCE_DIR = _default_reference_dir()
CAMPAIGN_PATH = REFERENCE_DIR / "campaigns.csv"
EVENT_PATH = REFERENCE_DIR / "events.csv"
PEOPLE_PATH = REFERENCE_DIR / "people.csv"


def load_campaign_catalog(
    campaign_path: Path = CAMPAIGN_PATH,
    event_path: Path = EVENT_PATH,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Load and validate the curated campaign and event catalog."""
    campaigns = pl.read_csv(
        campaign_path,
        try_parse_dates=True,
        schema_overrides={"campaign_id": pl.String, "target_cik": pl.String},
    )
    events = pl.read_csv(
        event_path,
        try_parse_dates=True,
        schema_overrides={
            "campaign_id": pl.String,
            "accession_number": pl.String,
        },
    )
    required_campaign_columns = {
        "campaign_id",
        "target_cik",
        "target_ticker",
        "target_name",
        "activist",
        "start_date",
        "review_status",
        "source_url",
    }
    required_event_columns = {
        "campaign_id",
        "event_date",
        "event_type",
        "party",
        "title",
        "source_url",
        "confidence",
    }
    missing_campaign_columns = required_campaign_columns - set(campaigns.columns)
    missing_event_columns = required_event_columns - set(events.columns)
    if missing_campaign_columns or missing_event_columns:
        raise ValueError(
            "Invalid activism catalog; missing campaign columns "
            f"{sorted(missing_campaign_columns)} and event columns "
            f"{sorted(missing_event_columns)}."
        )
    if campaigns["campaign_id"].n_unique() != campaigns.height:
        raise ValueError("Campaign ids must be unique.")
    unknown_campaigns = events.join(
        campaigns.select("campaign_id").unique(), on="campaign_id", how="anti"
    )
    if unknown_campaigns.height:
        raise ValueError("Every event must reference a campaign in the catalog.")
    return campaigns, events


def load_campaign_people(
    people_path: Path = PEOPLE_PATH,
    campaigns: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """Load and validate curated key people associated with each campaign."""
    people = pl.read_csv(
        people_path,
        schema_overrides={"campaign_id": pl.String},
    )
    required = {"campaign_id", "person_name", "role", "side", "source_url"}
    if missing := required - set(people.columns):
        raise ValueError(f"Invalid people catalog; missing columns {sorted(missing)}.")
    if campaigns is not None:
        unknown = people.join(
            campaigns.select("campaign_id").unique(), on="campaign_id", how="anti"
        )
        if unknown.height:
            raise ValueError("Every person must reference a campaign in the catalog.")
    return people


def financial_series(
    basics: pl.DataFrame | pl.LazyFrame,
    cik: str,
    metric: str,
) -> pl.DataFrame:
    """Select one company's available quarterly metric without imputing missing values.

    Includes `filing_date` for provenance and point-in-time baseline checks.
    Pass a `pl.scan_parquet` LazyFrame to read only the selected company's rows.
    """
    basics = basics.lazy()
    columns = basics.collect_schema().names()
    if metric not in columns:
        raise ValueError(f"Unknown basics metric: {metric}")
    if "filing_date" not in columns:
        raise ValueError("Basics table is missing required column: filing_date")
    return (
        basics.filter((pl.col("cik") == cik) & pl.col(metric).is_not_null())
        .select("period_end", "filing_date", metric)
        .sort("period_end")
        .collect()
    )


def financial_baseline(
    financials: pl.DataFrame,
    before_date: date,
) -> dict[str, Any] | None:
    """Return the latest quarter filed strictly before `before_date`, or None.

    Uses `filing_date < before_date` (excluding same-day filings conservatively) to avoid
    look-ahead bias from quarters whose period ended before the campaign but were filed later.
    """
    if "filing_date" not in financials.columns or "period_end" not in financials.columns:
        raise ValueError("Financials frame must include 'period_end' and 'filing_date'.")
    eligible = (
        financials.filter(
            pl.col("filing_date").is_not_null() & (pl.col("filing_date") < before_date)
        )
        .sort("period_end")
        .tail(1)
    )
    if eligible.is_empty():
        return None
    return eligible.row(0, named=True)


def relative_price_series(
    daily_prices: pl.DataFrame | pl.LazyFrame,
    ticker: str,
    benchmark: str = "IVV",
) -> pl.DataFrame:
    """Rebase adjusted target and benchmark closes to 100 at their common first date.

    Pass a `pl.scan_parquet` LazyFrame to read only the two tickers' adjusted rows.
    """
    daily_prices = daily_prices.lazy()
    required = {"ticker", "trade_date", "close", "adjustment"}
    if missing := required - set(daily_prices.collect_schema().names()):
        raise ValueError(f"Daily prices are missing columns: {sorted(missing)}")
    prices = (
        daily_prices.filter(
            pl.col("ticker").is_in([ticker, benchmark])
            & (pl.col("adjustment") == "all")
            & pl.col("close").is_not_null()
        )
        .select("ticker", "trade_date", "close")
        .collect()
    )
    target = prices.filter(pl.col("ticker") == ticker).select(
        "trade_date", pl.col("close").alias("target_close")
    )
    comparison = prices.filter(pl.col("ticker") == benchmark).select(
        "trade_date", pl.col("close").alias("benchmark_close")
    )
    aligned = target.join(comparison, on="trade_date", how="inner").sort("trade_date")
    if aligned.is_empty():
        return pl.DataFrame(
            schema={
                "trade_date": pl.Date,
                "target_index": pl.Float64,
                "benchmark_index": pl.Float64,
            }
        )
    return aligned.with_columns(
        (pl.col("target_close") / pl.col("target_close").first() * 100).alias("target_index"),
        (pl.col("benchmark_close") / pl.col("benchmark_close").first() * 100).alias(
            "benchmark_index"
        ),
    ).select("trade_date", "target_index", "benchmark_index")
