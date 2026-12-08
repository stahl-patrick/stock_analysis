from __future__ import annotations

import json
import logging
import os
from datetime import date, datetime, time, timedelta, timezone
from time import monotonic, sleep
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

import polars as pl


_BAR_SCHEMA = {
    "ticker": pl.String,
    "trade_date": pl.Date,
    "open": pl.Float64,
    "high": pl.Float64,
    "low": pl.Float64,
    "close": pl.Float64,
    "volume": pl.Float64,
    "source": pl.String,
    "adjustment": pl.String,
    "is_adjusted": pl.Boolean,
}
_BAR_KEYS = ["ticker", "trade_date", "source", "adjustment"]
_BARS_URL = "https://data.alpaca.markets/v2/stocks/bars"
# A rejected symbol (HTTP 400/422) fails its whole batch; the batch is then split to isolate it.
_INVALID_REQUEST_STATUSES = {400, 422}
logger = logging.getLogger(__name__)


class AlpacaRequestError(RuntimeError):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status
_MARKET_TIMEZONE = ZoneInfo("America/New_York")
# Alpaca's free plan forbids querying SIP data within the last 15 minutes; use a 16-minute
# buffer so small clock skew right after NY midnight cannot trigger HTTP 403.
_SIP_DELAY = timedelta(minutes=16)
# Shared across calls: callers fetch one ticker per call, so per-call pacing would not
# limit the overall request rate.
_last_request_at: float | None = None


def _market_now() -> datetime:
    return datetime.now(_MARKET_TIMEZONE)


def _bars_end_timestamp(end: date, feed: str) -> datetime:
    end_at = datetime.combine(end, time.max, _MARKET_TIMEZONE)
    if feed == "sip":
        cutoff = _market_now().replace(microsecond=0) - _SIP_DELAY
        if end_at > cutoff:
            end_at = cutoff
    return end_at


def _pace_request(min_request_interval: float) -> None:
    global _last_request_at
    if min_request_interval > 0 and _last_request_at is not None:
        remaining = min_request_interval - (monotonic() - _last_request_at)
        if remaining > 0:
            sleep(remaining)
    _last_request_at = monotonic()


def _get_alpaca_credentials() -> tuple[str, str]:
    api_key = os.getenv("ALPACA_API_KEY_ID")
    api_secret = os.getenv("ALPACA_API_SECRET_KEY")
    if not api_key or not api_secret:
        raise ValueError(
            "ALPACA_API_KEY_ID and ALPACA_API_SECRET_KEY must be set in the environment"
        )
    return api_key, api_secret


def _request_context(url: str) -> str:
    parsed = urlsplit(url)
    query = parse_qs(parsed.query)
    fields = [f"endpoint={parsed.path}"]
    for name in ("feed", "adjustment", "start", "end"):
        if name in query:
            fields.append(f"{name}={query[name][0]}")
    if "symbols" in query:
        fields.append(f"symbols={len(query['symbols'][0].split(','))}")
    fields.append(f"paginated={'page_token' in query}")
    return ", ".join(fields)


def _error_detail(error: HTTPError, credentials: tuple[str, str], url: str) -> str:
    try:
        body = error.read(4097)
    except OSError:
        return "response body unavailable"
    if not body:
        return "response body empty"
    if len(body) > 4096:
        return "response body exceeds 4096 bytes"
    try:
        payload = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return "response body is not valid JSON"
    if not isinstance(payload, dict) or not isinstance(payload.get("message"), str):
        return "response has no error message"
    message = payload["message"]
    query = parse_qs(urlsplit(url).query)
    secrets = (*credentials, *query.get("page_token", []), url)
    for secret in sorted(secrets, key=len, reverse=True):
        if secret:
            message = message.replace(secret, "[REDACTED]")
    message = " ".join(message.split())[:500]
    code = payload.get("code")
    if isinstance(code, int) and not isinstance(code, bool):
        return f"code={code}, message={message}"
    return f"message={message}"


def _request_json(
    url: str,
    credentials: tuple[str, str],
    *,
    timeout: float,
    max_retries: int,
    min_request_interval: float,
) -> Any:
    """GET one Alpaca data URL with pacing and bounded HTTP 429 retries; never logs credentials."""
    request = Request(
        url,
        headers={
            "APCA-API-KEY-ID": credentials[0],
            "APCA-API-SECRET-KEY": credentials[1],
            "Accept": "application/json",
        },
    )
    context = _request_context(url)
    for attempt in range(max_retries + 1):
        try:
            _pace_request(min_request_interval)
            with urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except HTTPError as error:
            status = error.code
            retry_after = error.headers.get("Retry-After") if error.headers else None
            if status != 429 or attempt == max_retries:
                try:
                    detail = _error_detail(error, credentials, url)
                finally:
                    error.close()
                raise AlpacaRequestError(
                    f"Alpaca request failed (HTTP {status}; {context}; {detail})", status
                ) from None
            error.close()
            try:
                delay = float(retry_after) if retry_after else float(2 ** attempt)
            except ValueError:
                delay = float(2 ** attempt)
            delay = min(30.0, max(0.0, delay))
            logger.warning(
                "Alpaca request rate limited (%s); retry %d/%d in %.1f seconds",
                context, attempt + 1, max_retries, delay,
            )
            sleep(delay)
        except (URLError, TimeoutError):
            raise AlpacaRequestError(f"Alpaca request failed or timed out ({context})") from None
    raise AlpacaRequestError("Alpaca request failed")


def _coerce_bar_rows(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        bars = payload
        fallback_symbol: str | None = None
    elif isinstance(payload, dict) and isinstance(payload.get("bars"), dict):
        # Multi-symbol responses key bar lists by symbol.
        return [
            row
            for symbol, symbol_bars in payload["bars"].items()
            for row in _coerce_bar_rows({"bars": symbol_bars or [], "symbol": symbol})
        ]
    elif isinstance(payload, dict):
        bars = payload.get("bars") or []
        fallback_symbol = payload.get("symbol")
        if not bars and any(key in payload for key in ("t", "o", "h", "l", "c", "v")):
            bars = [payload]
    else:
        raise TypeError("alpaca payload must be a list of bars or a dict with a 'bars' list")

    if not isinstance(bars, list):
        raise TypeError("alpaca bar payload must resolve to a list of bar dictionaries")

    rows: list[dict[str, Any]] = []
    for raw in bars:
        if not isinstance(raw, dict):
            raise TypeError("each alpaca bar must be a dictionary")
        symbol_value = str(raw.get("symbol") or fallback_symbol or "").strip()
        if not symbol_value:
            raise ValueError("alpaca bar row is missing a ticker symbol")

        timestamp = raw.get("t")
        if timestamp is None:
            raise ValueError("alpaca bar row is missing the timestamp 't'")
        if isinstance(timestamp, str):
            normalized = timestamp.replace("Z", "+00:00")
            parsing = datetime.fromisoformat(normalized)
            if parsing.tzinfo is None:
                parsing = parsing.replace(tzinfo=timezone.utc)
            trade_date = parsing.date()
        else:
            raise TypeError("alpaca bar timestamp must be an ISO-8601 string")

        rows.append(
            {
                "ticker": symbol_value.upper(),
                "trade_date": trade_date,
                "open": float(raw["o"]),
                "high": float(raw["h"]),
                "low": float(raw["l"]),
                "close": float(raw["c"]),
                "volume": float(raw["v"]),
            }
        )

    return rows


def normalize_alpaca_daily_bars(
    payload: Any,
    *,
    source: str,
    is_adjusted: bool,
) -> pl.DataFrame:
    """Return core bars with Date trade_date and raw/all adjustment provenance.

    Provider daily timestamps identify the session date in their supplied offset.
    Security/company metadata enrichment belongs to the separate daily-price builder.
    """
    if not source.strip():
        raise ValueError("source must not be empty")
    rows = _coerce_bar_rows(payload)
    for row in rows:
        row["source"] = source
        row["adjustment"] = "all" if is_adjusted else "raw"
        row["is_adjusted"] = is_adjusted

    return pl.DataFrame(rows, schema=_BAR_SCHEMA)


def _with_adjustment(prices: pl.DataFrame) -> pl.DataFrame:
    if "is_adjusted" in prices.columns and prices.schema["is_adjusted"] not in (
        pl.Boolean, pl.Null,
    ):
        raise ValueError("is_adjusted must contain explicit booleans or nulls")
    if "adjustment" not in prices.columns:
        adjustment = pl.lit(None, dtype=pl.String)
        if "is_adjusted" in prices.columns:
            adjustment = (
                pl.when(pl.col("is_adjusted") == True)
                .then(pl.lit("all"))
                .when(pl.col("is_adjusted") == False)
                .then(pl.lit("raw"))
                .otherwise(pl.lit(None, dtype=pl.String))
            )
        prices = prices.with_columns(adjustment.alias("adjustment"))
    if "is_adjusted" not in prices.columns:
        prices = prices.with_columns(
            pl.when(pl.col("adjustment").is_in(["raw", "all"]))
            .then(pl.col("adjustment") == "all")
            .otherwise(pl.lit(None, dtype=pl.Boolean))
            .alias("is_adjusted")
        )
    return prices


def _prepare_history(prices: pl.DataFrame) -> pl.DataFrame:
    if not prices.columns:
        return pl.DataFrame(schema=_BAR_SCHEMA)
    prices = _with_adjustment(prices)
    missing = set(_BAR_SCHEMA) - set(prices.columns)
    if missing:
        raise ValueError(f"daily price schema is missing required columns: {sorted(missing)}")
    return prices.with_columns(
        *[_cast_column(prices, name, dtype) for name, dtype in _BAR_SCHEMA.items()],
    ).with_columns(pl.col("ticker").str.strip_chars().str.to_uppercase())


def _cast_column(prices: pl.DataFrame, name: str, dtype: pl.DataType) -> pl.Expr:
    # Polars 2 removed implicit String -> Date casts; parse ISO dates explicitly.
    if dtype == pl.Date and prices.schema[name] == pl.String:
        return pl.col(name).str.to_date()
    return pl.col(name).cast(dtype)


def _ticker_list(tickers: str | list[str]) -> list[str]:
    symbols = [tickers] if isinstance(tickers, str) else tickers
    normalized = list(dict.fromkeys(symbol.strip().upper() for symbol in symbols))
    if any(not symbol for symbol in normalized):
        raise ValueError("tickers must not contain an empty symbol")
    return normalized


def _completed_end(end_date: str | None) -> date:
    if end_date is None:
        raise ValueError("end_date must explicitly identify a completed day")
    end = date.fromisoformat(end_date)
    if end >= _market_now().date():
        raise ValueError("end_date must precede the current America/New_York calendar day")
    return end


def get_latest_trade_date(
    prices: pl.DataFrame,
    *,
    tickers: str | list[str] | None = None,
    source: str | None = None,
    adjustment: str | None = None,
) -> str | None:
    """Return an ISO date, optionally filtered to one provider/adjustment series."""
    if prices.is_empty():
        return None

    filtered = _with_adjustment(prices)
    if tickers is not None:
        filtered = filtered.filter(
            pl.col("ticker").str.strip_chars().str.to_uppercase().is_in(_ticker_list(tickers))
        )
    if source is not None:
        filtered = filtered.filter(pl.col("source") == source)
    if adjustment is not None:
        filtered = filtered.filter(pl.col("adjustment") == adjustment)

    if filtered.is_empty():
        return None

    trade_dates = filtered["trade_date"]
    if trade_dates.dtype == pl.String:
        trade_dates = trade_dates.str.to_date()
    latest = trade_dates.cast(pl.Date).max()
    return None if latest is None else str(latest)


def fetch_alpaca_daily_bars(
    tickers: str | list[str],
    start_date: str,
    end_date: str,
    *,
    adjusted: bool = False,
    source: str = "alpaca_sip",
    feed: str = "sip",
    timeout: float = 30.0,
    max_retries: int = 3,
    min_request_interval: float = 0.0,
    symbols_per_request: int = 100,
) -> pl.DataFrame:
    """Fetch all pages between inclusive ISO dates, through a completed NY day.

    Uses the multi-symbol bars endpoint in batches of `symbols_per_request`. SIP is the
    consolidated feed (Alpaca's free plan serves it for data older than 15 minutes, so SIP
    `end` timestamps are clamped to at least 16 minutes before now); IEX is a single
    exchange. Feeds are never silently substituted; keep a persisted series on one feed
    under its own source label. A symbol Alpaca rejects (HTTP 400/422) is isolated by
    splitting its batch and skipped with a warning; a symbol without bars (e.g. OTC)
    simply returns none. HTTP 429 retries are bounded to max_retries (0..5), each delay
    capped at 30 seconds. timeout is per request. Credentials are never logged.
    min_request_interval (seconds) spaces requests, including across calls in this
    process; 0 disables pacing.
    """
    start = date.fromisoformat(start_date)
    end = _completed_end(end_date)
    if start > end:
        raise ValueError("start_date must not be after end_date")
    if feed not in {"iex", "sip"}:
        raise ValueError("feed must be 'iex' or 'sip'")
    if not 0 < timeout < float("inf") or not 0 <= max_retries <= 5:
        raise ValueError("timeout must be finite and positive; max_retries must be 0..5")
    if not 0 <= min_request_interval <= 60:
        raise ValueError("min_request_interval must be between 0 and 60 seconds")
    if symbols_per_request < 1:
        raise ValueError("symbols_per_request must be positive")
    empty = normalize_alpaca_daily_bars([], source=source, is_adjusted=adjusted)
    ticker_list = _ticker_list(tickers)
    if not ticker_list:
        return empty

    credentials = _get_alpaca_credentials()
    parameters = {
        "timeframe": "1D",
        "start": datetime.combine(start, time.min, _MARKET_TIMEZONE).isoformat(),
        "end": _bars_end_timestamp(end, feed).isoformat(),
        "adjustment": "all" if adjusted else "raw",
        "limit": "10000",
        "sort": "asc",
        "feed": feed,
    }

    def fetch_batch(batch: list[str]) -> list[pl.DataFrame]:
        query = {**parameters, "symbols": ",".join(batch)}
        pages: list[pl.DataFrame] = []
        seen_tokens: set[str] = set()
        while True:
            try:
                parsed = _request_json(
                    f"{_BARS_URL}?{urlencode(query)}",
                    credentials,
                    timeout=timeout,
                    max_retries=max_retries,
                    min_request_interval=min_request_interval,
                )
            except AlpacaRequestError as error:
                if error.status not in _INVALID_REQUEST_STATUSES or "page_token" in query:
                    raise
                if len(batch) == 1:
                    logger.warning("Alpaca rejected symbol %s (HTTP %s); skipped", batch[0], error.status)
                    return []
                middle = len(batch) // 2
                return fetch_batch(batch[:middle]) + fetch_batch(batch[middle:])
            if not isinstance(parsed, dict) or "bars" not in parsed:
                raise ValueError("Alpaca response must contain bars")
            payload = parsed if len(batch) > 1 else {**parsed, "symbol": batch[0]}
            pages.append(normalize_alpaca_daily_bars(payload, source=source, is_adjusted=adjusted))
            token = parsed.get("next_page_token")
            if not token:
                return pages
            if not isinstance(token, str) or token in seen_tokens:
                raise ValueError("Alpaca returned an invalid or repeated page token")
            seen_tokens.add(token)
            query["page_token"] = token

    frames = [empty]
    for index in range(0, len(ticker_list), symbols_per_request):
        frames.extend(fetch_batch(ticker_list[index:index + symbols_per_request]))

    return (
        pl.concat(frames, how="vertical")
        .filter(pl.col("trade_date").is_between(start, end))
        .unique(subset=_BAR_KEYS, keep="last")
        .sort(_BAR_KEYS)
    )


def backfill_alpaca_daily_bars(
    existing: pl.DataFrame,
    *,
    tickers: str | list[str] | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    new_rows: pl.DataFrame | None = None,
    adjusted: bool = True,
    source: str = "alpaca_sip",
    feed: str = "sip",
    timeout: float = 30.0,
    max_retries: int = 3,
    min_request_interval: float = 0.0,
    symbols_per_request: int = 100,
) -> pl.DataFrame:
    """Upsert on ticker/date/source/adjustment, retaining all extra columns.

    Fetch each ticker from its own matching series' latest date (one-day overlap),
    bounded below by start_date when supplied; tickers sharing a start date are fetched
    together in batches. Missing series require start_date; fetching always requires an
    explicit completed end_date. All boundaries are validated before any requests.
    This does not fill internal gaps.

    Adjusted ("all") prices are rewritten by the provider after each split or dividend.
    When an adjusted series' overlap-day close differs from the stored one, that
    ticker's adjusted history is refetched in full from its first stored date (or
    start_date, if earlier) so it stays on one adjustment basis.

    Incoming bars win overlaps; extra columns retain their last non-null value on
    that exact identity. New identities are not enriched from other observations.
    Without an adjustment column, only explicit legacy booleans infer raw/all;
    missing/null booleans stay unknown. Existing adjustment labels (including
    unknown, split, or null) are never replaced by boolean inference.
    """
    existing_cast = _prepare_history(existing)
    if new_rows is None:
        if tickers is None:
            raise ValueError("tickers must be provided when new_rows is not supplied")
        end = _completed_end(end_date)
        initial_start = date.fromisoformat(start_date) if start_date is not None else None
        if initial_start is not None and initial_start > end:
            raise ValueError("start_date must not be after end_date")
        basis = "all" if adjusted else "raw"
        series = existing_cast.filter((pl.col("source") == source) & (pl.col("adjustment") == basis))
        stored = {
            row["ticker"]: (row["first"], row["last"])
            for row in series.group_by("ticker").agg(
                pl.col("trade_date").min().alias("first"), pl.col("trade_date").max().alias("last")
            ).to_dicts()
        }
        starts: dict[date, list[str]] = {}
        for ticker in _ticker_list(tickers):
            latest = stored.get(ticker, (None, None))[1]
            if latest is None and initial_start is None:
                raise ValueError(f"start_date is required for missing history: {ticker}/{source}")
            start = latest if latest is not None else initial_start
            assert start is not None
            if initial_start is not None:
                start = max(start, initial_start)
            if start <= end:
                starts.setdefault(start, []).append(ticker)
        options = {
            "adjusted": adjusted, "source": source, "feed": feed, "timeout": timeout,
            "max_retries": max_retries, "min_request_interval": min_request_interval,
            "symbols_per_request": symbols_per_request,
        }
        frames = [
            fetch_alpaca_daily_bars(group, start.isoformat(), end.isoformat(), **options)
            for start, group in sorted(starts.items())
        ]
        new_rows = pl.concat(frames, how="diagonal_relaxed") if frames else pl.DataFrame(schema=_BAR_SCHEMA)
        if adjusted and stored and not new_rows.is_empty():
            overlap = new_rows.join(
                series.select("ticker", "trade_date", pl.col("close").alias("_stored_close")),
                on=["ticker", "trade_date"],
                how="inner",
            )
            rebased = overlap.filter(
                (pl.col("close") - pl.col("_stored_close")).abs()
                > 1e-6 * pl.max_horizontal(pl.col("close").abs(), pl.col("_stored_close").abs(), pl.lit(1.0))
            )["ticker"].unique().sort().to_list()
            refetch: dict[date, list[str]] = {}
            for ticker in rebased:
                first = stored[ticker][0]
                refetch_start = min(first, initial_start) if initial_start is not None else first
                refetch.setdefault(refetch_start, []).append(ticker)
            if rebased:
                logger.info("Adjusted history changed for %d tickers; refetching it", len(rebased))
                full = [
                    fetch_alpaca_daily_bars(group, start.isoformat(), end.isoformat(), **options)
                    for start, group in sorted(refetch.items())
                ]
                existing_cast = existing_cast.filter(
                    ~((pl.col("source") == source) & (pl.col("adjustment") == basis)
                      & pl.col("ticker").is_in(rebased))
                )
                new_rows = pl.concat(
                    [new_rows.filter(~pl.col("ticker").is_in(rebased)), *full], how="diagonal_relaxed"
                )

    combined = pl.concat([existing_cast, _prepare_history(new_rows)], how="diagonal_relaxed")
    return (
        combined.group_by(_BAR_KEYS)
        .agg([
            pl.col(name).last() if name in _BAR_SCHEMA else pl.col(name).drop_nulls().last()
            for name in combined.columns if name not in _BAR_KEYS
        ])
        .select(combined.columns)
        .sort(_BAR_KEYS)
    )
