from __future__ import annotations

import logging
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import polars as pl
import requests

logger = logging.getLogger(__name__)

FRED_OBSERVATIONS_URL = "https://api.stlouisfed.org/fred/series/observations"
_BASE_BACKOFF_SECONDS = 1.0
_MAX_BACKOFF_SECONDS = 30.0

FRED_RAW_SCHEMA: dict[str, pl.DataType] = {
    "series_id": pl.String,
    "observation_date": pl.Date,
    "realtime_start": pl.Date,
    "realtime_end": pl.Date,
    "available_date": pl.Date,
    "value": pl.Float64,
    "is_alfred_vintage": pl.Boolean,
    "retrieved_at": pl.Datetime("us", "UTC"),
    "source": pl.String,
}


@dataclass(frozen=True)
class FredSeriesSpec:
    series_id: str
    pillar: str
    description: str
    frequency: str
    use_alfred: bool = False
    unit_scale: float = 1.0


DEFAULT_FRED_SERIES: tuple[FredSeriesSpec, ...] = (
    FredSeriesSpec(
        series_id="WALCL",
        pillar="liquidity",
        frequency="weekly",
        use_alfred=False,
        unit_scale=1.0,
        description="Federal Reserve Total Assets (Millions USD)",
    ),
    FredSeriesSpec(
        series_id="WTREGEN",
        pillar="liquidity",
        frequency="weekly",
        use_alfred=False,
        unit_scale=1.0,
        description="Treasury General Account (Millions USD)",
    ),
    FredSeriesSpec(
        series_id="RRPONTSYD",
        pillar="liquidity",
        frequency="daily",
        use_alfred=False,
        unit_scale=1000.0,
        description="Overnight Reverse Repo (Billions USD; unit_scale=1000 -> Millions USD)",
    ),
    FredSeriesSpec(
        series_id="DGS10",
        pillar="rates",
        frequency="daily",
        use_alfred=False,
        description="10-Year Treasury Constant Maturity Yield (%)",
    ),
    FredSeriesSpec(
        series_id="DFII10",
        pillar="rates",
        frequency="daily",
        use_alfred=False,
        description="10-Year TIPS Real Yield (%)",
    ),
    FredSeriesSpec(
        series_id="T10Y2Y",
        pillar="rates",
        frequency="daily",
        use_alfred=False,
        description="10Y-2Y Treasury Yield Curve Spread (%)",
    ),
    FredSeriesSpec(
        series_id="INDPRO",
        pillar="economy",
        frequency="monthly",
        use_alfred=True,
        description="Industrial Production Index (ALFRED vintages)",
    ),
    FredSeriesSpec(
        series_id="CFNAI",
        pillar="economy",
        frequency="monthly",
        use_alfred=True,
        description="Chicago Fed National Activity Index (ALFRED vintages)",
    ),
    FredSeriesSpec(
        series_id="CPIAUCSL",
        pillar="economy",
        frequency="monthly",
        use_alfred=True,
        description="Consumer Price Index All Urban (ALFRED vintages)",
    ),
    FredSeriesSpec(
        series_id="T10YIE",
        pillar="economy",
        frequency="daily",
        use_alfred=False,
        description="10-Year Breakeven Inflation Rate (%)",
    ),
    FredSeriesSpec(
        series_id="BAA10Y",
        pillar="credit",
        frequency="daily",
        use_alfred=False,
        description="Moody's Baa Corporate Bond Spread vs 10Y Treasury (%)",
    ),
    FredSeriesSpec(
        series_id="BAMLH0A0HYM2",
        pillar="credit",
        frequency="daily",
        use_alfred=False,
        description="ICE BofA US High Yield OAS (%)",
    ),
    FredSeriesSpec(
        series_id="VIXCLS",
        pillar="credit",
        frequency="daily",
        use_alfred=False,
        description="CBOE Volatility Index (VIX)",
    ),
)

FRED_SERIES_BY_ID: dict[str, FredSeriesSpec] = {
    spec.series_id: spec for spec in DEFAULT_FRED_SERIES
}


def _retry_delay(response: requests.Response, attempt: int) -> float:
    retry_after = response.headers.get("Retry-After")
    if retry_after is not None:
        try:
            parsed = float(retry_after)
            if parsed > 0:
                return min(parsed, _MAX_BACKOFF_SECONDS)
        except ValueError:
            pass
    return min(_BASE_BACKOFF_SECONDS * (2**attempt), _MAX_BACKOFF_SECONDS)


def _is_retryable_status(status_code: int) -> bool:
    return status_code == 429 or 500 <= status_code < 600


def _request_observations(
    *,
    series_id: str,
    params: dict[str, str],
    session: requests.Session,
    timeout: float,
    max_retries: int,
) -> list[dict[str, Any]]:
    for attempt in range(max_retries + 1):
        try:
            response = session.get(FRED_OBSERVATIONS_URL, params=params, timeout=timeout)
        except requests.RequestException as exc:
            # Never chain or format exc directly because it may include the request URL with api_key.
            raise RuntimeError(
                f"FRED API request for {series_id} failed ({type(exc).__name__})."
            ) from None
        if response.status_code == 200:
            payload = response.json()
            observations = payload.get("observations")
            if not isinstance(observations, list):
                raise ValueError(
                    f"FRED API response for {series_id} is missing an 'observations' list."
                )
            return observations

        if _is_retryable_status(response.status_code) and attempt < max_retries:
            delay = _retry_delay(response, attempt)
            logger.warning(
                "FRED API returned HTTP %s for %s (attempt %s/%s); retrying in %.2fs.",
                response.status_code,
                series_id,
                attempt + 1,
                max_retries + 1,
                delay,
            )
            time.sleep(delay)
            continue

        # Never include response.url or params because they contain the API key.
        raise RuntimeError(
            f"FRED API request for {series_id} failed with HTTP {response.status_code}."
        )

    raise RuntimeError(f"FRED API request for {series_id} exhausted retries.")


def _parse_observations(
    observations: list[dict[str, Any]],
    *,
    series_id: str,
    use_alfred: bool,
    retrieved_at: datetime,
) -> pl.DataFrame:
    if not observations:
        return pl.DataFrame(schema=FRED_RAW_SCHEMA)

    raw = pl.DataFrame(
        {
            "date": [obs.get("date") for obs in observations],
            "realtime_start": [obs.get("realtime_start") for obs in observations],
            "realtime_end": [obs.get("realtime_end") for obs in observations],
            "value": [obs.get("value") for obs in observations],
        },
        schema={
            "date": pl.String,
            "realtime_start": pl.String,
            "realtime_end": pl.String,
            "value": pl.String,
        },
    )

    rt_start_clean = pl.col("realtime_start").str.strip_chars()
    rt_end_clean = pl.col("realtime_end").str.strip_chars()
    value_clean = pl.col("value").str.strip_chars()

    parsed = raw.with_columns(
        pl.col("date")
        .str.strip_chars()
        .str.to_date("%Y-%m-%d", strict=True)
        .alias("observation_date"),
        pl.when(rt_start_clean.is_null() | (rt_start_clean == ""))
        .then(None)
        .otherwise(rt_start_clean)
        .str.to_date("%Y-%m-%d", strict=True)
        .alias("realtime_start"),
        pl.when(rt_end_clean.is_null() | (rt_end_clean == ""))
        .then(None)
        .otherwise(rt_end_clean)
        .str.to_date("%Y-%m-%d", strict=True)
        .alias("realtime_end"),
        pl.when(value_clean.is_null() | value_clean.is_in(["", "."]))
        .then(None)
        .otherwise(value_clean)
        .cast(pl.Float64, strict=True)
        .alias("value"),
    ).with_columns(
        pl.col("realtime_start").fill_null(pl.col("observation_date")),
    )

    available_date_expr = (
        pl.col("realtime_start") if use_alfred else pl.col("observation_date")
    ).alias("available_date")

    return (
        parsed.with_columns(
            pl.lit(series_id, dtype=pl.String).alias("series_id"),
            available_date_expr,
            pl.lit(use_alfred, dtype=pl.Boolean).alias("is_alfred_vintage"),
            pl.lit(retrieved_at, dtype=pl.Datetime("us", "UTC")).alias("retrieved_at"),
            pl.lit("alfred" if use_alfred else "fred", dtype=pl.String).alias("source"),
        )
        .select(list(FRED_RAW_SCHEMA.keys()))
        .sort(["observation_date", "realtime_start"])
    )


def fetch_fred_series(
    series_id: str,
    *,
    api_key: str,
    observation_start: str = "2000-01-01",
    use_alfred: bool = False,
    session: requests.Session | None = None,
    timeout: float = 30.0,
    max_retries: int = 3,
) -> pl.DataFrame:
    """Fetch observations (or ALFRED point-in-time vintages) for one FRED series."""
    clean_series_id = series_id.strip()
    if not clean_series_id:
        raise ValueError("series_id must be a non-empty string.")
    clean_api_key = api_key.strip()
    if not clean_api_key:
        raise ValueError("FRED API key is required.")
    if max_retries < 0:
        raise ValueError("max_retries must be non-negative.")

    params: dict[str, str] = {
        "series_id": clean_series_id,
        "api_key": clean_api_key,
        "file_type": "json",
        "observation_start": observation_start,
    }
    if use_alfred:
        params["realtime_start"] = observation_start
        params["realtime_end"] = "9999-12-31"

    retrieved_at = datetime.now(timezone.utc)

    if session is not None:
        observations = _request_observations(
            series_id=clean_series_id,
            params=params,
            session=session,
            timeout=timeout,
            max_retries=max_retries,
        )
    else:
        with requests.Session() as owned_session:
            observations = _request_observations(
                series_id=clean_series_id,
                params=params,
                session=owned_session,
                timeout=timeout,
                max_retries=max_retries,
            )

    return _parse_observations(
        observations,
        series_id=clean_series_id,
        use_alfred=use_alfred,
        retrieved_at=retrieved_at,
    )


def _write_parquet_atomic(df: pl.DataFrame, target_path: Path) -> None:
    tmp_path = target_path.with_suffix(".parquet.tmp")
    df.write_parquet(tmp_path)
    tmp_path.replace(target_path)


def fetch_and_save_fred_series(
    raw_dir: Path,
    *,
    api_key: str,
    series_specs: Sequence[FredSeriesSpec] = DEFAULT_FRED_SERIES,
    observation_start: str = "2000-01-01",
    pause_seconds: float = 0.5,
    session: requests.Session | None = None,
) -> dict[str, pl.DataFrame]:
    """Fetch each FRED/ALFRED series spec and atomically write ``<series_id>.parquet``."""
    clean_api_key = api_key.strip()
    if not clean_api_key:
        raise ValueError("FRED API key is required.")
    if pause_seconds < 0:
        raise ValueError("pause_seconds must be non-negative.")

    raw_dir.mkdir(parents=True, exist_ok=True)
    results: dict[str, pl.DataFrame] = {}

    def _run(active_session: requests.Session) -> dict[str, pl.DataFrame]:
        total = len(series_specs)
        for index, spec in enumerate(series_specs):
            df = fetch_fred_series(
                spec.series_id,
                api_key=clean_api_key,
                observation_start=observation_start,
                use_alfred=spec.use_alfred,
                session=active_session,
            )
            _write_parquet_atomic(df, raw_dir / f"{spec.series_id}.parquet")
            results[spec.series_id] = df
            if pause_seconds > 0 and index < total - 1:
                time.sleep(pause_seconds)
        return results

    if session is not None:
        return _run(session)

    with requests.Session() as owned_session:
        return _run(owned_session)


def load_fred_raw_series(
    raw_dir: Path,
    series_ids: Iterable[str] | None = None,
) -> dict[str, pl.DataFrame]:
    """Load raw FRED/ALFRED Parquet series files from ``raw_dir``."""
    if not raw_dir.exists():
        return {}

    loaded: dict[str, pl.DataFrame] = {}
    if series_ids is None:
        for path in sorted(raw_dir.glob("*.parquet")):
            loaded[path.stem] = pl.read_parquet(path)
        return loaded

    for series_id in series_ids:
        path = raw_dir / f"{series_id}.parquet"
        if path.is_file():
            loaded[series_id] = pl.read_parquet(path)
    return loaded
