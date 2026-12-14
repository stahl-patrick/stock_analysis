"""Shared, cached data access for the Streamlit pages (read-only)."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import polars as pl
import streamlit as st

DATA_DIR = Path(
    os.environ.get(
        "STOCK_ANALYSIS_DATA_DIR",
        Path(__file__).resolve().parents[1] / "data" / "modelled",
    )
)

TABLES = {
    "basics": "basics/bulk_company_basics.parquet",
    "quality": "quality_features/bulk_features.parquet",
    "red_flags": "red_flags/bulk_features.parquet",
    "market_quarterly": "market_features/bulk_features.parquet",
    "market_latest": "market_features/latest.parquet",
    "watchlist": "watchlist/watchlist.parquet",
    "companies": "companies/companies.parquet",
    "daily_prices": "market_data/daily_prices.parquet",
    "market_regimes": "market_data/market_regimes.parquet",
    "market_regime_daily": "market_data/market_regime_daily.parquet",
    "insider_transactions": "insider_transactions/insider_transactions.parquet",
    "filing_events": "filing_events/filing_events.parquet",
}

DISCLAIMER = (
    "Research and learning aid only — not investment advice. Scores are comparative screens, "
    "not validated predictions; see the project docs for data limitations."
)


def _mtime(name: str) -> float:
    path = DATA_DIR / TABLES[name]
    return path.stat().st_mtime if path.exists() else 0.0


@st.cache_resource(show_spinner=False, max_entries=16)
def _read_parquet(path: str, modified: float) -> pl.DataFrame:
    # `modified` is part of the cache key so refreshed files are re-read. cache_resource
    # shares one frame across reruns and sessions; cache_data would unpickle a full copy of
    # the table on every call. Polars operations return new frames, so sharing is safe.
    return pl.read_parquet(path)


def table_exists(name: str) -> bool:
    return (DATA_DIR / TABLES[name]).exists()


def load_table(name: str) -> pl.DataFrame | None:
    """Return a modelled table, or None when it has not been produced yet."""
    path = DATA_DIR / TABLES[name]
    if not path.exists():
        return None
    return _read_parquet(str(path), path.stat().st_mtime)


def require_table(name: str) -> pl.DataFrame:
    """Return a table or stop the page with an explanation when it is missing."""
    table = load_table(name)
    if table is None:
        st.error(
            f"`{TABLES[name]}` was not found under `{DATA_DIR}`. Run the refresh scripts "
            "(see docs/homelab-schedule.md) or set STOCK_ANALYSIS_DATA_DIR."
        )
        st.stop()
    return table


def load_run_status() -> dict[str, Any] | None:
    path = DATA_DIR / "run_status.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def load_run_history() -> list[dict[str, Any]]:
    path = DATA_DIR / "run_history.json"
    if not path.exists():
        return []
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [entry for entry in loaded if isinstance(entry, dict)] if isinstance(loaded, list) else []


def table_modified_times() -> dict[str, float | None]:
    """Return file mtime (epoch seconds) for each modelled table, or None if missing."""
    result: dict[str, float | None] = {}
    for name, rel_path in TABLES.items():
        path = DATA_DIR / rel_path
        result[name] = path.stat().st_mtime if path.exists() else None
    return result


@st.cache_data(show_spinner=False)
def _company_options(basics_modified: float, companies_modified: float) -> pl.DataFrame:
    basics = load_table("basics")
    companies = load_table("companies")
    schema = {"cik": pl.String, "ticker": pl.String, "name": pl.String, "sector": pl.String, "label": pl.String}
    if basics is None or companies is None:
        return pl.DataFrame(schema=schema)
    return (
        companies.join(basics.select("cik").unique(), on="cik", how="semi")
        .select(
            "cik",
            pl.col("tickers").str.split("|").list.first().alias("ticker"),
            "name",
            "sector",
        )
        .with_columns(
            pl.concat_str(
                [pl.col("ticker").fill_null(pl.col("cik")), pl.lit(" — "), pl.col("name")]
            ).alias("label")
        )
        .sort("label")
    )


def company_options() -> pl.DataFrame:
    """Companies that have standardized fundamentals: cik, ticker, name, sector, label."""
    return _company_options(_mtime("basics"), _mtime("companies"))


def select_company(label: str = "Company", default_ticker: str = "AAPL") -> dict[str, Any]:
    """Company picker shared by pages.

    The choice is kept in `st.session_state["cik"]` and the `?cik=` query parameter, so it
    carries across pages and links (for example from the watchlist) can preselect a company.
    Returns the chosen row: cik, ticker, name, sector, label.
    """
    options = company_options()
    if options.is_empty():
        st.error("No companies with standardized fundamentals are available.")
        st.stop()
    ciks = options["cik"].to_list()
    wanted = st.query_params.get("cik") or st.session_state.get("cik")
    if wanted not in ciks:
        defaults = options.filter(pl.col("ticker") == default_ticker)["cik"].to_list()
        wanted = defaults[0] if defaults else ciks[0]
    labels = dict(zip(ciks, options["label"].to_list()))
    chosen = st.selectbox(
        label,
        ciks,
        index=ciks.index(wanted),
        format_func=labels.__getitem__,
        help="Type a ticker or company name to search.",
    )
    st.session_state["cik"] = chosen
    st.query_params["cik"] = chosen
    return options.filter(pl.col("cik") == chosen).row(0, named=True)
