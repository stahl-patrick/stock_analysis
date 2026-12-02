from __future__ import annotations

import json
import re
from typing import Any

import polars as pl


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item) for item in value]
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return value.split("|")
        if isinstance(parsed, list):
            return [str(item) for item in parsed]
        return [str(parsed)]
    return [str(value)]


def canonicalize_ticker(value: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", value.upper())


def _canonical_exchange(value: str) -> str:
    normalized = re.sub(r"[^A-Z0-9]", "", value.upper())
    aliases = {
        "NASDAQGS": "NASDAQ",
        "NASDAQGM": "NASDAQ",
        "NASDAQCM": "NASDAQ",
        "NYSEAMERICAN": "NYSEAMERICAN",
        "NYSEMKT": "NYSEAMERICAN",
        "AMEX": "NYSEAMERICAN",
    }
    return aliases.get(normalized, normalized)


def build_stooq_security_bridge(
    securities: pl.DataFrame,
    companies: pl.DataFrame,
) -> pl.DataFrame:
    """Map Stooq stock symbols to SEC companies using ticker and exchange."""
    required_security_columns = {"stooq_symbol", "ticker", "exchange", "instrument_type"}
    missing_security_columns = required_security_columns - set(securities.columns)
    if missing_security_columns:
        raise ValueError(
            f"securities is missing required columns: {sorted(missing_security_columns)}"
        )
    required_company_columns = {"cik", "tickers", "exchanges"}
    missing_company_columns = required_company_columns - set(companies.columns)
    if missing_company_columns:
        raise ValueError(f"companies is missing required columns: {sorted(missing_company_columns)}")

    candidates: dict[tuple[str, str], list[tuple[str, str]]] = {}
    ticker_only_candidates: dict[str, list[tuple[str, str]]] = {}
    for company in companies.select("cik", "tickers", "exchanges").to_dicts():
        tickers = _as_list(company["tickers"])
        exchanges = _as_list(company["exchanges"])
        for index, ticker in enumerate(tickers):
            exchange = exchanges[index] if index < len(exchanges) else ""
            candidate = (str(company["cik"]).zfill(10), ticker)
            ticker_key = canonicalize_ticker(ticker)
            ticker_only_candidates.setdefault(ticker_key, []).append(candidate)
            if exchange:
                candidates.setdefault(
                    (ticker_key, _canonical_exchange(exchange)),
                    [],
                ).append(candidate)

    rows: list[dict[str, Any]] = []
    for security in securities.select(*required_security_columns).unique().to_dicts():
        base = {
            "stooq_symbol": security["stooq_symbol"],
            "ticker": security["ticker"],
            "exchange": security["exchange"],
            "instrument_type": security["instrument_type"],
        }
        if security["instrument_type"] != "STOCK":
            rows.append(
                {
                    **base,
                    "cik": None,
                    "company_ticker": None,
                    "mapping_status": "excluded_non_stock",
                }
            )
            continue

        ticker_key = canonicalize_ticker(security["ticker"])
        exact = candidates.get(
            (ticker_key, _canonical_exchange(security["exchange"])),
            [],
        )
        matches = exact if exact else ticker_only_candidates.get(ticker_key, [])
        unique_matches = sorted(set(matches))
        if len(unique_matches) == 1:
            cik, company_ticker = unique_matches[0]
            status = "matched_exact" if exact else "matched_ticker_only"
        elif not unique_matches:
            cik, company_ticker, status = None, None, "unmatched"
        else:
            cik, company_ticker, status = None, None, "ambiguous"

        rows.append(
            {
                **base,
                "cik": cik,
                "company_ticker": company_ticker,
                "mapping_status": status,
            }
        )

    return pl.DataFrame(
        rows,
        schema={
            "stooq_symbol": pl.String,
            "ticker": pl.String,
            "exchange": pl.String,
            "instrument_type": pl.String,
            "cik": pl.String,
            "company_ticker": pl.String,
            "mapping_status": pl.String,
        },
    ).sort("stooq_symbol")
