from __future__ import annotations

from datetime import date, timedelta
from typing import Any
from urllib.parse import urlencode

import polars as pl

from stock_analysis.market_data.alpaca_daily_bars import (
    _completed_end,
    _get_alpaca_credentials,
    _request_json,
    _ticker_list,
)

CORPORATE_ACTION_SCHEMA = {
    "action_id": pl.String,
    "action_type": pl.String,
    "symbol": pl.String,
    "cusip": pl.String,
    "new_symbol": pl.String,
    "new_cusip": pl.String,
    "ex_date": pl.Date,
    "effective_date": pl.Date,
    "record_date": pl.Date,
    "payable_date": pl.Date,
    "process_date": pl.Date,
    "cash_rate": pl.Float64,
    "old_rate": pl.Float64,
    "new_rate": pl.Float64,
    "special": pl.Boolean,
    "foreign": pl.Boolean,
    "sub_type": pl.String,
    "currency": pl.String,
    "source": pl.String,
}
# Cash paid per old share, by action type.
_CASH_RATE_FIELD = {
    "cash_dividend": "rate",
    "capital_gains_distribution": "rate",
    "cash_merger": "rate",
    "redemption": "rate",
    "stock_and_cash_merger": "cash_rate",
    "reorganization": "cash_rate",
}
# (old shares, new shares): old_rate old shares become new_rate new/acquirer shares.
_SHARE_RATE_FIELDS = {
    "forward_split": ("old_rate", "new_rate"),
    "reverse_split": ("old_rate", "new_rate"),
    "unit_split": ("old_rate", "new_rate"),
    "stock_merger": ("acquiree_rate", "acquirer_rate"),
    "stock_and_cash_merger": ("acquiree_rate", "acquirer_rate"),
    "spin_off": ("source_rate", "new_rate"),
}
_URL = "https://data.alpaca.markets/v1/corporate-actions"
# Request filters use these names; responses group records under their plural forms.
ACTION_TYPES = frozenset({
    "cash_dividend", "capital_gains_distribution", "stock_dividend", "forward_split",
    "reverse_split", "unit_split", "spin_off", "cash_merger", "stock_merger",
    "stock_and_cash_merger", "redemption", "name_change", "worthless_removal",
    "rights_distribution", "partial_call", "reorganization",
})


def _action_type(response_key: str) -> str:
    singular = response_key.removesuffix("s")
    return singular if singular in ACTION_TYPES else response_key


def _first(record: dict[str, Any], *names: str) -> Any:
    return next((record[name] for name in names if record.get(name) not in (None, "")), None)


def _rate(record: dict[str, Any], name: str | None) -> float | None:
    value = record.get(name) if name else None
    return None if value is None else float(value)


def _normalize(action_type: str, record: dict[str, Any]) -> dict[str, Any]:
    if not record.get("id"):
        raise ValueError(f"Alpaca {action_type} record has no id")
    old_field, new_field = _SHARE_RATE_FIELDS.get(action_type, (None, None))
    new_rate = _rate(record, new_field)
    if action_type == "stock_dividend":
        # Alpaca reports stock_dividend.rate as post-dividend shares per held share (e.g. 1.03
        # for a 3% stock dividend); fall back to 1 + rate only if a fractional rate (< 1) is given.
        raw_rate = float(record["rate"])
        old_rate = 1.0
        new_rate = raw_rate if raw_rate >= 1.0 else 1.0 + raw_rate
    else:
        old_rate = _rate(record, old_field)
    return {
        "action_id": str(record["id"]),
        "action_type": action_type,
        "symbol": _first(record, "symbol", "acquiree_symbol", "old_symbol", "source_symbol"),
        "cusip": _first(record, "cusip", "acquiree_cusip", "old_cusip", "source_cusip"),
        "new_symbol": _first(record, "acquirer_symbol", "new_symbol"),
        "new_cusip": _first(record, "acquirer_cusip", "new_cusip"),
        "ex_date": record.get("ex_date"),
        "effective_date": record.get("effective_date"),
        "record_date": record.get("record_date"),
        "payable_date": record.get("payable_date"),
        "process_date": record.get("process_date"),
        "cash_rate": _rate(record, _CASH_RATE_FIELD.get(action_type)),
        "old_rate": old_rate,
        "new_rate": new_rate,
        "special": record.get("special"),
        "foreign": record.get("foreign"),
        "sub_type": record.get("sub_type"),
        "currency": record.get("currency"),
        "source": "alpaca",
    }


def normalize_alpaca_corporate_actions(payload: dict[str, Any]) -> pl.DataFrame:
    """Flatten one `/v1/corporate-actions` response into one row per action."""
    actions = payload.get("corporate_actions")
    if not isinstance(actions, dict):
        raise ValueError("Alpaca response must contain corporate_actions")
    rows = [
        _normalize(_action_type(response_key), record)
        for response_key, records in actions.items()
        for record in records or []
    ]
    frame = pl.DataFrame(
        rows,
        schema={**CORPORATE_ACTION_SCHEMA, **{
            name: pl.String for name, dtype in CORPORATE_ACTION_SCHEMA.items() if dtype == pl.Date
        }},
    )
    return frame.with_columns(
        pl.col(name).str.to_date() for name, dtype in CORPORATE_ACTION_SCHEMA.items() if dtype == pl.Date
    )


def fetch_alpaca_corporate_actions(
    start_date: str,
    end_date: str,
    *,
    symbols: list[str] | None = None,
    types: list[str] | None = None,
    symbols_per_request: int = 100,
    max_days_per_request: int = 365,
    timeout: float = 30.0,
    max_retries: int = 3,
    min_request_interval: float = 0.0,
) -> pl.DataFrame:
    """Fetch Alpaca corporate actions whose *process date* falls in an inclusive range.

    `symbols=None` fetches every symbol (market-wide), which is how delisted securities
    absent from today's ticker lists are found. Requests are split into symbol batches and
    date windows; all pages are read. Rates are stored as reported: `cash_rate` is cash per
    old share and `old_rate` old shares become `new_rate` new (or acquirer) shares.
    Incomplete records Alpaca has not processed are excluded by the API default.
    """
    start = date.fromisoformat(start_date)
    end = _completed_end(end_date)
    if start > end:
        raise ValueError("start_date must not be after end_date")
    if symbols_per_request < 1 or max_days_per_request < 1:
        raise ValueError("symbols_per_request and max_days_per_request must be positive")
    symbol_batches: list[list[str] | None] = [None]
    if symbols is not None:
        tickers = _ticker_list(symbols)
        if not tickers:
            return pl.DataFrame(schema=CORPORATE_ACTION_SCHEMA)
        symbol_batches = [
            tickers[index:index + symbols_per_request]
            for index in range(0, len(tickers), symbols_per_request)
        ]

    credentials = _get_alpaca_credentials()
    frames = [pl.DataFrame(schema=CORPORATE_ACTION_SCHEMA)]
    window_start = start
    while window_start <= end:
        window_end = min(end, window_start + timedelta(days=max_days_per_request - 1))
        for batch in symbol_batches:
            parameters = {
                "start": window_start.isoformat(),
                "end": window_end.isoformat(),
                "limit": "1000",
                "sort": "asc",
            }
            if batch is not None:
                parameters["symbols"] = ",".join(batch)
            if types:
                parameters["types"] = ",".join(types)
            seen_tokens: set[str] = set()
            while True:
                payload = _request_json(
                    f"{_URL}?{urlencode(parameters)}",
                    credentials,
                    timeout=timeout,
                    max_retries=max_retries,
                    min_request_interval=min_request_interval,
                )
                if not isinstance(payload, dict):
                    raise ValueError("Alpaca corporate-actions response must be an object")
                frames.append(normalize_alpaca_corporate_actions(payload))
                token = payload.get("next_page_token")
                if not token:
                    break
                if not isinstance(token, str) or token in seen_tokens:
                    raise ValueError("Alpaca returned an invalid or repeated page token")
                seen_tokens.add(token)
                parameters["page_token"] = token
        window_start = window_end + timedelta(days=1)

    return (
        pl.concat(frames, how="vertical")
        .unique(subset=["action_id"], keep="last", maintain_order=True)
        .sort(["process_date", "action_type", "symbol", "action_id"], nulls_last=True)
    )
