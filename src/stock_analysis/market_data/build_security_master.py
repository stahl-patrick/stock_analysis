from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import polars as pl

from stock_analysis.market_data.build_listing_history import TERMINAL_ACTION_TYPES
from stock_analysis.market_data.select_daily_price_series import select_daily_price_series

MAX_RENAME_HOPS = 10

SECURITY_MASTER_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.String,
    "ticker": pl.String,
    "company_ticker": pl.String,
    "cusip": pl.String,
    "valid_from": pl.Date,
    "valid_to": pl.Date,
    "status": pl.String,
    "end_action_type": pl.String,
    "end_action_id": pl.String,
    "successor_ticker": pl.String,
    "symbol_reused": pl.Boolean,
    "mapping_source": pl.String,
    "mapping_confidence": pl.String,
}


def _intervals_overlap(
    s1: date | None,
    e1: date | None,
    s2: date | None,
    e2: date | None,
) -> bool:
    return (s1 is None or e2 is None or s1 <= e2) and (s2 is None or e1 is None or s2 <= e1)


def _normalize_symbol(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip().upper().replace("-", ".")
    return cleaned or None


def build_security_master(
    companies: pl.DataFrame,
    corporate_actions: pl.DataFrame,
    *,
    ciks: list[str] | None = None,
    listing_history: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """Build a dated (cik, ticker, valid_from, valid_to) security master.

    Starts from each SEC company's primary non-OTC ticker, walks `name_change` actions
    backward (up to 10 hops, cycle-guarded) to reconstruct predecessor ticker intervals,
    and attaches date-bounded terminal actions (`cash_merger`, `stock_merger`,
    `stock_and_cash_merger`, `worthless_removal`, `redemption`).

    Symbol reuse across distinct CIKs (or distinct non-null CUSIPs) sets
    `symbol_reused = True`. When two distinct CIKs have overlapping validity intervals on
    the same ticker, both rows are flagged `mapping_confidence = "ambiguous"` so callers
    never silently misattribute bars.
    """
    primary = companies.filter(pl.col("tickers").is_not_null()).select(
        pl.col("cik").cast(pl.String).str.zfill(10).alias("cik"),
        pl.col("tickers")
        .str.split("|")
        .list.first()
        .str.strip_chars()
        .str.to_uppercase()
        .alias("company_ticker"),
        pl.col("exchanges")
        .str.split("|")
        .list.first()
        .str.strip_chars()
        .str.to_uppercase()
        .alias("_exchange"),
    )
    if ciks is not None:
        normalized_ciks = [str(cik).zfill(10) for cik in ciks]
        primary = primary.filter(pl.col("cik").is_in(normalized_ciks))

    roots = (
        primary.filter(
            pl.col("company_ticker").str.contains(r"^[A-Z0-9-]+$")
            & (pl.col("_exchange").is_null() | (pl.col("_exchange") != "OTC"))
        )
        .with_columns(pl.col("company_ticker").str.replace_all("-", ".").alias("ticker"))
        .unique(subset=["cik"], keep="first")
        .select("cik", "ticker", "company_ticker")
    )
    if roots.is_empty():
        return pl.DataFrame(schema=SECURITY_MASTER_SCHEMA)

    # Index name_change actions by new_symbol (backward traversal) and by old_symbol (outgoing guard).
    name_changes_by_new: dict[str, list[dict[str, Any]]] = {}
    name_change_out_dates: dict[str, list[date]] = {}
    if not corporate_actions.is_empty():
        nc_df = (
            corporate_actions.filter(
                (pl.col("action_type") == "name_change")
                & pl.col("symbol").is_not_null()
                & pl.col("new_symbol").is_not_null()
            )
            .with_columns(
                pl.coalesce("effective_date", "payable_date", "process_date").alias("_eff_date"),
                pl.col("symbol").str.strip_chars().str.to_uppercase().str.replace_all("-", ".").alias("_old_sym"),
                pl.col("new_symbol").str.strip_chars().str.to_uppercase().str.replace_all("-", ".").alias("_new_sym"),
            )
            .filter(pl.col("_eff_date").is_not_null() & (pl.col("_old_sym") != pl.col("_new_sym")))
            .select(
                "action_id",
                "_old_sym",
                "_new_sym",
                "_eff_date",
                "cusip",
                "new_cusip",
            )
            .sort(["_eff_date", "action_id"], descending=True)
        )
        for action in nc_df.to_dicts():
            name_changes_by_new.setdefault(action["_new_sym"], []).append(action)
            name_change_out_dates.setdefault(action["_old_sym"], []).append(action["_eff_date"])

    # Index terminal actions by symbol (sorted ascending by end_date, action_id).
    terminal_by_symbol: dict[str, list[dict[str, Any]]] = {}
    if not corporate_actions.is_empty():
        term_df = (
            corporate_actions.filter(
                pl.col("action_type").is_in(TERMINAL_ACTION_TYPES) & pl.col("symbol").is_not_null()
            )
            .with_columns(
                pl.coalesce("effective_date", "payable_date", "process_date").alias("_end_date"),
                pl.col("symbol").str.strip_chars().str.to_uppercase().str.replace_all("-", ".").alias("_sym"),
            )
            .filter(pl.col("_end_date").is_not_null())
            .select(
                "action_id",
                "action_type",
                "_sym",
                "_end_date",
                "new_symbol",
                "cusip",
            )
            .sort(["_end_date", "action_id"])
        )
        for action in term_df.to_dicts():
            terminal_by_symbol.setdefault(action["_sym"], []).append(action)

    # Optional listing_history status map for non-delisted/non-renamed enrichment.
    listing_status_by_ticker: dict[str, str] = {}
    if listing_history is not None and not listing_history.is_empty():
        for row in listing_history.select(
            pl.col("ticker").str.strip_chars().str.to_uppercase().alias("ticker"),
            "status",
        ).to_dicts():
            if row["ticker"] and row["status"]:
                listing_status_by_ticker[row["ticker"]] = row["status"]

    rows: list[dict[str, Any]] = []
    for root in roots.to_dicts():
        cik: str = root["cik"]
        root_ticker: str = root["ticker"]
        company_ticker: str = root["company_ticker"]

        chain: list[dict[str, Any]] = [
            {
                "cik": cik,
                "ticker": root_ticker,
                "company_ticker": company_ticker,
                "cusip": None,
                "valid_from": None,
                "valid_to": None,
                "status": "active",
                "end_action_type": None,
                "end_action_id": None,
                "successor_ticker": None,
                "symbol_reused": False,
                "mapping_source": "sec_companies",
                "mapping_confidence": "sec_current_ticker",
            }
        ]

        visited: set[str] = {root_ticker}
        current_idx = 0
        upper_bound: date | None = None

        for _ in range(MAX_RENAME_HOPS):
            current = chain[current_idx]
            candidates = name_changes_by_new.get(current["ticker"], [])
            matched: dict[str, Any] | None = None
            for action in candidates:
                eff_date: date = action["_eff_date"]
                old_sym: str = action["_old_sym"]
                if old_sym in visited:
                    continue
                if upper_bound is not None and eff_date > upper_bound:
                    continue
                if current_idx == 0 and any(
                    out_date >= eff_date for out_date in name_change_out_dates.get(current["ticker"], ())
                ):
                    # A rename into this root ticker that was later renamed away belongs to
                    # another company's chain, not a company whose final SEC ticker is here.
                    continue
                matched = action
                break
            if matched is None:
                break

            eff_date = matched["_eff_date"]
            old_sym = matched["_old_sym"]
            current["valid_from"] = eff_date
            if current["cusip"] is None and matched["new_cusip"]:
                current["cusip"] = matched["new_cusip"]

            prev_valid_to = eff_date - timedelta(days=1)
            chain.append(
                {
                    "cik": cik,
                    "ticker": old_sym,
                    "company_ticker": company_ticker,
                    "cusip": matched["cusip"],
                    "valid_from": None,
                    "valid_to": prev_valid_to,
                    "status": "renamed",
                    "end_action_type": "name_change",
                    "end_action_id": matched["action_id"],
                    "successor_ticker": current["ticker"],
                    "symbol_reused": False,
                    "mapping_source": "corporate_actions_name_change",
                    "mapping_confidence": "verified_chain",
                }
            )
            visited.add(old_sym)
            current_idx = len(chain) - 1
            upper_bound = prev_valid_to

        # Attach date-bounded terminal action to the non-renamed row (root).
        for entry in chain:
            if entry["status"] == "renamed":
                continue
            term_candidates = terminal_by_symbol.get(entry["ticker"], [])
            valid_from: date | None = entry["valid_from"]
            valid_to: date | None = entry["valid_to"]
            bounded = [
                action
                for action in term_candidates
                if (valid_from is None or action["_end_date"] >= valid_from)
                and (valid_to is None or action["_end_date"] <= valid_to)
            ]
            if bounded:
                chosen = bounded[-1]
                entry["valid_to"] = chosen["_end_date"]
                entry["status"] = "delisted"
                entry["end_action_type"] = chosen["action_type"]
                entry["end_action_id"] = chosen["action_id"]
                entry["successor_ticker"] = _normalize_symbol(chosen["new_symbol"])
                if chosen["cusip"]:
                    entry["cusip"] = chosen["cusip"]
            elif listing_status_by_ticker:
                lh_status = listing_status_by_ticker.get(entry["ticker"])
                if lh_status in {"stopped_trading", "no_prices"}:
                    entry["status"] = "inactive_unknown"
                elif lh_status == "active":
                    entry["status"] = "active"

            if entry["valid_from"] is not None or entry["valid_to"] is not None:
                entry["mapping_confidence"] = "verified_chain"

        rows.extend(chain)

    # Detect symbol reuse and overlapping ambiguous intervals per ticker.
    by_ticker: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_ticker.setdefault(row["ticker"], []).append(row)

    for ticker_rows in by_ticker.values():
        distinct_ciks = {row["cik"] for row in ticker_rows}
        distinct_cusips = {row["cusip"] for row in ticker_rows if row["cusip"]}
        reused = len(distinct_ciks) > 1 or len(distinct_cusips) > 1
        if reused:
            for row in ticker_rows:
                row["symbol_reused"] = True

        if len(distinct_ciks) > 1:
            for i in range(len(ticker_rows)):
                for j in range(i + 1, len(ticker_rows)):
                    r1, r2 = ticker_rows[i], ticker_rows[j]
                    if r1["cik"] == r2["cik"]:
                        continue
                    if _intervals_overlap(
                        r1["valid_from"], r1["valid_to"], r2["valid_from"], r2["valid_to"]
                    ):
                        r1["mapping_confidence"] = "ambiguous"
                        r2["mapping_confidence"] = "ambiguous"

    return pl.DataFrame(rows, schema=SECURITY_MASTER_SCHEMA).sort(
        ["cik", "valid_from", "ticker"], nulls_last=[False, False, False]
    )


def select_security_master_prices(
    daily_prices: pl.DataFrame,
    security_master: pl.DataFrame,
    *,
    source: str = "alpaca_sip",
    adjustment: str = "raw",
) -> pl.DataFrame:
    """Resolve daily prices to dated CIK intervals, excluding ambiguous symbol reuse.

    Selects one exact `(source, adjustment)` price series via
    `select_daily_price_series`, joins non-ambiguous `security_master` intervals on
    `ticker`, clamps `trade_date` to `[valid_from, valid_to]`, replaces `cik` and
    `company_ticker` from `security_master`, retains `security_status`, `symbol_reused`,
    and `mapping_confidence` provenance, and validates zero duplicate `(cik, trade_date)`
    rows.
    """
    required_master = {
        "cik",
        "ticker",
        "company_ticker",
        "valid_from",
        "valid_to",
        "status",
        "symbol_reused",
        "mapping_confidence",
    }
    missing = required_master - set(security_master.columns)
    if missing:
        raise ValueError(f"security_master is missing required columns: {sorted(missing)}")

    selected = select_daily_price_series(daily_prices, source=source, adjustment=adjustment)
    master = security_master.filter(pl.col("mapping_confidence") != "ambiguous").select(
        "cik",
        "ticker",
        "company_ticker",
        "valid_from",
        "valid_to",
        pl.col("status").alias("security_status"),
        "symbol_reused",
        "mapping_confidence",
    )

    drop_cols = [
        col
        for col in ("cik", "company_ticker", "security_status", "symbol_reused", "mapping_confidence")
        if col in selected.columns
    ]
    base = selected.drop(drop_cols) if drop_cols else selected

    joined = (
        base.join(master, on="ticker", how="inner")
        .filter(
            (pl.col("valid_from").is_null() | (pl.col("trade_date") >= pl.col("valid_from")))
            & (pl.col("valid_to").is_null() | (pl.col("trade_date") <= pl.col("valid_to")))
        )
        .drop("valid_from", "valid_to")
    )

    if not joined.is_empty() and joined.select(
        pl.struct("cik", "trade_date").is_duplicated().any()
    ).item():
        raise ValueError("security master prices contain duplicate (cik, trade_date) rows")

    return joined.sort(["cik", "trade_date"])
