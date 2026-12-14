"""Fetch and persist raw FRED/ALFRED macro series to data/raw/fred/.

Reads FRED_API_KEY from the environment or repository .env file and writes one
Parquet file per series atomically under data/raw/fred/<series_id>.parquet.

Usage:
    .venv/bin/python scripts/refresh_fred_data.py
    .venv/bin/python scripts/refresh_fred_data.py --series WALCL --series INDPRO --start 2010-01-01
"""
from __future__ import annotations

import argparse
import logging
import os
import time
from pathlib import Path
from typing import Any

import requests

from _common import (
    PROJECT_ROOT,
    configure_logging,
    load_project_env,
    write_parquet_atomic,
)
from stock_analysis.market_data.fetch_fred_series import (
    DEFAULT_FRED_SERIES,
    FRED_SERIES_BY_ID,
    FredSeriesSpec,
    fetch_fred_series,
)

logger = logging.getLogger(__name__)

DEFAULT_REQUEST_PACING_SECONDS = 0.5


def get_fred_api_key() -> str:
    api_key = os.getenv("FRED_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError(
            "Set FRED_API_KEY in the environment or repository .env before fetching FRED data."
        )
    return api_key


def _resolve_specs(series_ids: list[str] | None) -> tuple[FredSeriesSpec, ...]:
    if not series_ids:
        return DEFAULT_FRED_SERIES

    unknown = [series_id for series_id in series_ids if series_id not in FRED_SERIES_BY_ID]
    if unknown:
        valid = ", ".join(spec.series_id for spec in DEFAULT_FRED_SERIES)
        raise ValueError(
            f"Unknown FRED series id(s): {', '.join(unknown)}. Known series: {valid}"
        )

    seen: set[str] = set()
    resolved: list[FredSeriesSpec] = []
    for series_id in series_ids:
        if series_id not in seen:
            seen.add(series_id)
            resolved.append(FRED_SERIES_BY_ID[series_id])
    return tuple(resolved)


def refresh_fred_data(
    *,
    series_ids: list[str] | None = None,
    observation_start: str = "2000-01-01",
    project_root: Path = PROJECT_ROOT,
    pacing_seconds: float = DEFAULT_REQUEST_PACING_SECONDS,
    session: requests.Session | None = None,
) -> dict[str, Any]:
    """Fetch selected FRED/ALFRED series and write them to data/raw/fred/."""
    load_project_env(project_root)
    api_key = get_fred_api_key()
    specs = _resolve_specs(series_ids)
    raw_dir = project_root / "data" / "raw" / "fred"

    series_summaries: dict[str, dict[str, Any]] = {}

    def _run_with_session(active_session: requests.Session) -> None:
        for index, spec in enumerate(specs):
            if index > 0 and pacing_seconds > 0:
                time.sleep(pacing_seconds)

            df = fetch_fred_series(
                spec.series_id,
                api_key=api_key,
                observation_start=observation_start,
                use_alfred=spec.use_alfred,
                session=active_session,
            )
            output_path = raw_dir / f"{spec.series_id}.parquet"
            write_parquet_atomic(df, output_path)

            min_date = df["observation_date"].min()
            max_date = df["observation_date"].max()
            series_summaries[spec.series_id] = {
                "rows": df.height,
                "null_values": int(df["value"].null_count()),
                "use_alfred": spec.use_alfred,
                "first_date": min_date.isoformat() if min_date is not None else None,
                "last_date": max_date.isoformat() if max_date is not None else None,
            }
            logger.info(
                "Saved %s (%s rows, alfred=%s) to %s",
                spec.series_id,
                df.height,
                spec.use_alfred,
                output_path,
            )

    if session is not None:
        _run_with_session(session)
    else:
        with requests.Session() as owned_session:
            _run_with_session(owned_session)

    summary = {
        "series_count": len(series_summaries),
        "observation_start": observation_start,
        "output_dir": str(raw_dir),
        "series": series_summaries,
    }
    logger.info("FRED data refresh complete: %s series written.", len(series_summaries))
    return summary


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fetch raw FRED/ALFRED macro series into data/raw/fred/."
    )
    parser.add_argument(
        "--series",
        action="append",
        dest="series_ids",
        default=None,
        help="Optional repeatable FRED series ID subset (defaults to all DEFAULT_FRED_SERIES).",
    )
    parser.add_argument(
        "--start",
        dest="observation_start",
        default="2000-01-01",
        help="Observation start date YYYY-MM-DD (default: 2000-01-01).",
    )
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    configure_logging(args.verbose)
    refresh_fred_data(
        series_ids=args.series_ids,
        observation_start=args.observation_start,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
