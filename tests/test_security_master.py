from __future__ import annotations

from datetime import date
from typing import Any

import polars as pl
import pytest

from stock_analysis.market_data.build_security_master import (
    SECURITY_MASTER_SCHEMA,
    build_security_master,
    select_security_master_prices,
)
from stock_analysis.market_data.fetch_alpaca_corporate_actions import CORPORATE_ACTION_SCHEMA


def _companies(rows: list[tuple[str, str | None, str | None]]) -> pl.DataFrame:
    return pl.DataFrame(
        rows,
        schema={"cik": pl.String, "tickers": pl.String, "exchanges": pl.String},
        orient="row",
    )


def _actions(rows: list[dict[str, Any]]) -> pl.DataFrame:
    if not rows:
        return pl.DataFrame(schema=CORPORATE_ACTION_SCHEMA)
    return pl.DataFrame(rows, schema=CORPORATE_ACTION_SCHEMA)


def _prices(rows: list[tuple[str, date, float]]) -> pl.DataFrame:
    return pl.DataFrame(
        rows,
        schema={"ticker": pl.String, "trade_date": pl.Date, "close": pl.Float64},
        orient="row",
    ).with_columns(
        pl.lit("alpaca_sip").alias("source"),
        pl.lit("raw").alias("adjustment"),
        pl.lit(False).alias("is_adjusted"),
    )


def test_active_company_normalizes_cik_share_class_and_excludes_otc() -> None:
    companies = _companies([
        ("320193", "aapl|AAPLX", "Nasdaq|NYSE"),
        ("1067983", "BRK-B|BRK-A", "NYSE|NYSE"),
        ("999999", "OTCX", "OTC"),
        ("888888", "BAD$SYM", "NYSE"),
    ])
    master = build_security_master(companies, _actions([]), ciks=["320193", "0001067983", "999999", "888888"])

    assert master.schema == pl.Schema(SECURITY_MASTER_SCHEMA)
    assert master.height == 2
    by_cik = {row["cik"]: row for row in master.to_dicts()}

    aapl = by_cik["0000320193"]
    assert aapl["ticker"] == "AAPL"
    assert aapl["company_ticker"] == "AAPL"
    assert aapl["status"] == "active"
    assert aapl["valid_from"] is None and aapl["valid_to"] is None
    assert aapl["symbol_reused"] is False
    assert aapl["mapping_source"] == "sec_companies"
    assert aapl["mapping_confidence"] == "sec_current_ticker"

    brk = by_cik["0001067983"]
    assert brk["ticker"] == "BRK.B"
    assert brk["company_ticker"] == "BRK-B"


def test_delisting_actions_cash_stock_merger_and_worthless_removal() -> None:
    companies = _companies([
        ("1", "CASHCO", "NYSE"),
        ("2", "STKCO", "NYSE"),
        ("3", "ZEROCO", "Nasdaq"),
    ])
    actions = _actions([
        {
            "action_id": "m_cash",
            "action_type": "cash_merger",
            "symbol": "CASHCO",
            "cusip": "C111",
            "effective_date": date(2021, 5, 10),
            "cash_rate": 50.0,
        },
        {
            "action_id": "m_stock",
            "action_type": "stock_merger",
            "symbol": "STKCO",
            "cusip": "C222",
            "new_symbol": "ACQ",
            "payable_date": date(2022, 8, 15),
        },
        {
            "action_id": "w_rem",
            "action_type": "worthless_removal",
            "symbol": "ZEROCO",
            "cusip": "C333",
            "process_date": date(2023, 3, 20),
        },
    ])
    master = build_security_master(companies, actions)
    by_ticker = {row["ticker"]: row for row in master.to_dicts()}

    assert by_ticker["CASHCO"]["status"] == "delisted"
    assert by_ticker["CASHCO"]["valid_to"] == date(2021, 5, 10)
    assert by_ticker["CASHCO"]["end_action_type"] == "cash_merger"
    assert by_ticker["CASHCO"]["end_action_id"] == "m_cash"
    assert by_ticker["CASHCO"]["cusip"] == "C111"
    assert by_ticker["CASHCO"]["mapping_confidence"] == "verified_chain"

    assert by_ticker["STKCO"]["status"] == "delisted"
    assert by_ticker["STKCO"]["valid_to"] == date(2022, 8, 15)
    assert by_ticker["STKCO"]["successor_ticker"] == "ACQ"
    assert by_ticker["STKCO"]["end_action_type"] == "stock_merger"

    assert by_ticker["ZEROCO"]["status"] == "delisted"
    assert by_ticker["ZEROCO"]["valid_to"] == date(2023, 3, 20)
    assert by_ticker["ZEROCO"]["end_action_type"] == "worthless_removal"


def test_multi_hop_rename_chain_and_cycle_guard() -> None:
    companies = _companies([("10", "NEW", "NYSE")])
    actions = _actions([
        {
            "action_id": "nc1",
            "action_type": "name_change",
            "symbol": "OLD",
            "cusip": "C_OLD",
            "new_symbol": "MID",
            "new_cusip": "C_MID",
            "effective_date": date(2019, 4, 1),
        },
        {
            "action_id": "nc2",
            "action_type": "name_change",
            "symbol": "MID",
            "cusip": "C_MID",
            "new_symbol": "NEW",
            "new_cusip": "C_NEW",
            "effective_date": date(2022, 7, 15),
        },
        # Cycle edge back to NEW before OLD should be ignored by visited guard.
        {
            "action_id": "nc_cycle",
            "action_type": "name_change",
            "symbol": "NEW",
            "new_symbol": "OLD",
            "effective_date": date(2017, 1, 1),
        },
    ])
    master = build_security_master(companies, actions)
    assert master.height == 3
    rows = master.to_dicts()

    assert [r["ticker"] for r in rows] == ["OLD", "MID", "NEW"]
    assert (rows[0]["valid_from"], rows[0]["valid_to"]) == (None, date(2019, 3, 31))
    assert (rows[0]["status"], rows[0]["successor_ticker"]) == ("renamed", "MID")
    assert rows[0]["mapping_source"] == "corporate_actions_name_change"
    assert rows[0]["cusip"] == "C_OLD"

    assert (rows[1]["valid_from"], rows[1]["valid_to"]) == (date(2019, 4, 1), date(2022, 7, 14))
    assert (rows[1]["status"], rows[1]["successor_ticker"]) == ("renamed", "NEW")
    assert rows[1]["mapping_source"] == "corporate_actions_name_change"

    assert (rows[2]["valid_from"], rows[2]["valid_to"]) == (date(2022, 7, 15), None)
    assert rows[2]["status"] == "active"
    assert rows[2]["mapping_source"] == "sec_companies"
    assert rows[2]["mapping_confidence"] == "verified_chain"
    assert rows[2]["cusip"] == "C_NEW"


def test_non_overlapping_sequential_symbol_reuse_splits_prices_cleanly() -> None:
    # Company A (CIK 1) held XYZ until delisting 2019-06-01;
    # Company B (CIK 2) renamed OLDB -> XYZ on 2021-01-15 and XYZ -> NEWB on 2023-01-01.
    companies = _companies([
        ("1", "XYZ", "NYSE"),
        ("2", "NEWB", "NYSE"),
    ])
    actions = _actions([
        {
            "action_id": "m_a",
            "action_type": "cash_merger",
            "symbol": "XYZ",
            "cusip": "C_A",
            "effective_date": date(2019, 6, 1),
            "cash_rate": 25.0,
        },
        {
            "action_id": "nc_b1",
            "action_type": "name_change",
            "symbol": "OLDB",
            "cusip": "C_B0",
            "new_symbol": "XYZ",
            "new_cusip": "C_B1",
            "effective_date": date(2021, 1, 15),
        },
        {
            "action_id": "nc_b2",
            "action_type": "name_change",
            "symbol": "XYZ",
            "cusip": "C_B1",
            "new_symbol": "NEWB",
            "new_cusip": "C_B2",
            "effective_date": date(2023, 1, 1),
        },
    ])
    master = build_security_master(companies, actions)
    xyz_rows = master.filter(pl.col("ticker") == "XYZ").sort("cik").to_dicts()

    assert len(xyz_rows) == 2
    assert xyz_rows[0]["cik"] == "0000000001"
    assert (xyz_rows[0]["valid_from"], xyz_rows[0]["valid_to"]) == (None, date(2019, 6, 1))
    assert xyz_rows[0]["status"] == "delisted"
    assert xyz_rows[0]["symbol_reused"] is True
    assert xyz_rows[0]["mapping_confidence"] == "verified_chain"

    assert xyz_rows[1]["cik"] == "0000000002"
    assert (xyz_rows[1]["valid_from"], xyz_rows[1]["valid_to"]) == (date(2021, 1, 15), date(2022, 12, 31))
    assert xyz_rows[1]["status"] == "renamed"
    assert xyz_rows[1]["symbol_reused"] is True
    assert xyz_rows[1]["mapping_confidence"] == "verified_chain"

    daily = _prices([
        ("XYZ", date(2019, 5, 31), 24.5),   # Company A
        ("XYZ", date(2020, 6, 15), 99.0),   # Gap between A and B -> excluded
        ("XYZ", date(2021, 1, 15), 10.0),   # Company B
        ("XYZ", date(2022, 12, 30), 12.0),  # Company B
        ("NEWB", date(2023, 1, 3), 12.5),   # Company B after rename
    ])
    resolved = select_security_master_prices(daily, master)
    assert resolved.select("cik", "ticker", "trade_date", "close", "security_status").to_dicts() == [
        {"cik": "0000000001", "ticker": "XYZ", "trade_date": date(2019, 5, 31), "close": 24.5, "security_status": "delisted"},
        {"cik": "0000000002", "ticker": "XYZ", "trade_date": date(2021, 1, 15), "close": 10.0, "security_status": "renamed"},
        {"cik": "0000000002", "ticker": "XYZ", "trade_date": date(2022, 12, 30), "close": 12.0, "security_status": "renamed"},
        {"cik": "0000000002", "ticker": "NEWB", "trade_date": date(2023, 1, 3), "close": 12.5, "security_status": "active"},
    ]


def test_overlapping_symbol_reuse_is_flagged_ambiguous_and_excluded_from_prices() -> None:
    companies = _companies([
        ("1", "DUP", "NYSE"),
        ("2", "DUP", "Nasdaq"),
        ("3", "OK", "NYSE"),
    ])
    master = build_security_master(companies, _actions([]))
    dup = master.filter(pl.col("ticker") == "DUP")
    assert dup.height == 2
    assert dup["symbol_reused"].to_list() == [True, True]
    assert dup["mapping_confidence"].to_list() == ["ambiguous", "ambiguous"]

    daily = _prices([
        ("DUP", date(2024, 1, 5), 10.0),
        ("OK", date(2024, 1, 5), 20.0),
    ])
    resolved = select_security_master_prices(daily, master)
    assert resolved["ticker"].to_list() == ["OK"]
    assert resolved["cik"].to_list() == ["0000000003"]


def test_listing_history_enriches_inactive_unknown_without_overwriting_delisted_or_renamed() -> None:
    companies = _companies([
        ("1", "ACT", "NYSE"),
        ("2", "STOP", "NYSE"),
        ("3", "DEL", "NYSE"),
        ("4", "NEW", "NYSE"),
    ])
    actions = _actions([
        {"action_id": "m1", "action_type": "cash_merger", "symbol": "DEL", "effective_date": date(2023, 1, 10)},
        {"action_id": "n1", "action_type": "name_change", "symbol": "OLD", "new_symbol": "NEW", "effective_date": date(2023, 5, 1)},
    ])
    listing_history = pl.DataFrame({
        "ticker": ["ACT", "STOP", "DEL", "OLD", "NEW"],
        "status": ["active", "stopped_trading", "no_prices", "stopped_trading", "no_prices"],
    })
    master = build_security_master(companies, actions, listing_history=listing_history)
    status_by_ticker = {r["ticker"]: r["status"] for r in master.to_dicts()}

    assert status_by_ticker == {
        "ACT": "active",
        "STOP": "inactive_unknown",
        "DEL": "delisted",
        "OLD": "renamed",
        "NEW": "inactive_unknown",
    }


def test_select_security_master_prices_raises_on_duplicate_cik_trade_date() -> None:
    # Malformed security master where one CIK has two overlapping tickers on the same date.
    bad_master = pl.DataFrame(
        [
            {
                "cik": "0000000001", "ticker": "T1", "company_ticker": "T1", "cusip": None,
                "valid_from": None, "valid_to": None, "status": "active",
                "end_action_type": None, "end_action_id": None, "successor_ticker": None,
                "symbol_reused": False, "mapping_source": "sec_companies", "mapping_confidence": "sec_current_ticker",
            },
            {
                "cik": "0000000001", "ticker": "T2", "company_ticker": "T1", "cusip": None,
                "valid_from": None, "valid_to": None, "status": "renamed",
                "end_action_type": None, "end_action_id": None, "successor_ticker": None,
                "symbol_reused": False, "mapping_source": "corporate_actions_name_change", "mapping_confidence": "verified_chain",
            },
        ],
        schema=SECURITY_MASTER_SCHEMA,
    )
    daily = _prices([
        ("T1", date(2024, 1, 5), 10.0),
        ("T2", date(2024, 1, 5), 11.0),
    ])
    with pytest.raises(ValueError, match="duplicate \\(cik, trade_date\\)"):
        select_security_master_prices(daily, bad_master)
