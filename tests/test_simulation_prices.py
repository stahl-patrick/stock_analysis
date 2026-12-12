from __future__ import annotations

from datetime import date

import polars as pl
import pytest

from stock_analysis.simulation import build_simulation_prices

D1, D2, D3 = date(2020, 1, 2), date(2020, 1, 3), date(2020, 1, 6)


def _bar(
    ticker: str,
    trade_date: date,
    close: float,
    *,
    cik: str | None = None,
    primary: bool = True,
    instrument_type: str = "STOCK",
    adjustment: str = "raw",
) -> dict:
    return {
        "ticker": ticker,
        "trade_date": trade_date,
        "open": close,
        "close": close,
        "source": "alpaca_sip",
        "adjustment": adjustment,
        "instrument_type": instrument_type,
        "cik": cik,
        "is_primary_series": primary,
    }


def _prices(rows: list[dict]) -> pl.DataFrame:
    return pl.DataFrame(rows, schema_overrides={"cik": pl.String})


def _total_return(rows: list[dict] | None = None) -> pl.DataFrame:
    schema = {
        "ticker": pl.String,
        "trade_date": pl.Date,
        "source": pl.String,
        "split_ratio": pl.Float64,
        "cash_dividend": pl.Float64,
        "unhandled_actions": pl.List(pl.String),
    }
    return pl.DataFrame(rows or [], schema=schema)


def _listing(rows: list[dict] | None = None) -> pl.DataFrame:
    schema = {
        "ticker": pl.String,
        "status": pl.String,
        "end_date": pl.Date,
        "consideration_ambiguous": pl.Boolean,
        "delisting_value": pl.Float64,
    }
    return pl.DataFrame(rows or [], schema=schema)


def _base_prices() -> pl.DataFrame:
    rows = []
    for d, c in [(D1, 10.0), (D2, 11.0)]:
        rows.append(_bar("AAA", d, c, cik="0000000001"))
        rows.append(_bar("BBB", d, c, cik="0000000002"))
        rows.append(_bar("IVV", d, 300.0, instrument_type="ETF", primary=False))
    rows.append(_bar("AAA.B", D1, 9.0, cik="0000000001", primary=False))
    rows.append(_bar("ETF1", D1, 5.0, instrument_type="ETF", cik="0000000003"))
    return _prices(rows)


def test_instruments_primary_only_and_ciks_keep_benchmark() -> None:
    prices, _ = build_simulation_prices(_base_prices(), _total_return(), _listing())
    assert prices.columns == [
        "instrument_id", "ticker", "trade_date", "open", "close",
        "split_ratio", "cash_dividend", "unhandled_actions",
    ]
    assert prices.select("instrument_id", "ticker").unique().sort("instrument_id").rows() == [
        ("0000000001", "AAA"), ("0000000002", "BBB"), ("IVV", "IVV"),
    ]

    restricted, _ = build_simulation_prices(
        _base_prices(), _total_return(), _listing(), ciks=["0000000002"]
    )
    assert sorted(restricted["instrument_id"].unique().to_list()) == ["0000000002", "IVV"]


def test_actions_joined_and_defaults_filled() -> None:
    actions = _total_return(
        [
            {"ticker": "AAA", "trade_date": D2, "source": "alpaca_sip", "split_ratio": 2.0,
             "cash_dividend": 0.5, "unhandled_actions": ["spin_off"]},
            {"ticker": "BBB", "trade_date": D2, "source": "other", "split_ratio": 9.0,
             "cash_dividend": 9.0, "unhandled_actions": []},
        ]
    )
    prices, _ = build_simulation_prices(_base_prices(), actions, _listing())
    aaa = prices.filter(pl.col("ticker") == "AAA").sort("trade_date")
    assert aaa["split_ratio"].to_list() == [1.0, 2.0]
    assert aaa["cash_dividend"].to_list() == [0.0, 0.5]
    assert aaa["unhandled_actions"].to_list() == [[], ["spin_off"]]
    bbb = prices.filter(pl.col("ticker") == "BBB")
    assert bbb["split_ratio"].to_list() == [1.0, 1.0]
    assert bbb["cash_dividend"].to_list() == [0.0, 0.0]

    ranged, _ = build_simulation_prices(_base_prices(), actions, _listing(), start_date=D2)
    assert ranged["trade_date"].unique().to_list() == [D2]


def test_delistings_use_last_ticker_value_and_ambiguity() -> None:
    rows = [
        _bar("OLD", D1, 10.0, cik="0000000001"),
        _bar("NEW", D2, 11.0, cik="0000000001"),
        _bar("AMB", D1, 10.0, cik="0000000002"),
        _bar("ACT", D1, 10.0, cik="0000000003"),
        _bar("ACT", D3, 10.0, cik="0000000003"),
        _bar("IVV", D1, 300.0, instrument_type="ETF", primary=False),
        _bar("IVV", D3, 300.0, instrument_type="ETF", primary=False),
    ]
    listing = _listing(
        [
            {"ticker": "OLD", "status": "delisted", "end_date": D2,
             "consideration_ambiguous": False, "delisting_value": 99.0},
            {"ticker": "NEW", "status": "delisted", "end_date": D3,
             "consideration_ambiguous": False, "delisting_value": 12.5},
            {"ticker": "AMB", "status": "delisted", "end_date": D2,
             "consideration_ambiguous": True, "delisting_value": 142.5},
            {"ticker": "ACT", "status": "active", "end_date": None,
             "consideration_ambiguous": False, "delisting_value": None},
        ]
    )
    _, delistings = build_simulation_prices(_prices(rows), _total_return(), listing)
    assert delistings.columns == [
        "instrument_id", "ticker", "end_date", "delisting_value", "last_trade_date",
    ]
    assert delistings.rows() == [
        ("0000000001", "NEW", D3, 12.5, D2),
        ("0000000002", "AMB", D2, None, D1),
    ]

    # An end date before the last trade is not this instrument's delisting.
    early = listing.with_columns(
        pl.when(pl.col("ticker") == "NEW").then(D1).otherwise(pl.col("end_date")).alias("end_date")
    )
    _, early_delistings = build_simulation_prices(_prices(rows), _total_return(), early)
    assert early_delistings["instrument_id"].to_list() == ["0000000002"]

    _, capped = build_simulation_prices(
        _prices(rows), _total_return(), listing, end_date=D2
    )
    assert capped["instrument_id"].to_list() == ["0000000002"]


def test_invalid_inputs_raise() -> None:
    adjusted = _base_prices().with_columns(pl.lit("all").alias("adjustment"))
    with pytest.raises(ValueError, match="raw"):
        build_simulation_prices(adjusted, _total_return(), _listing())

    no_benchmark = _base_prices().filter(pl.col("ticker") != "IVV")
    with pytest.raises(ValueError, match="benchmark"):
        build_simulation_prices(no_benchmark, _total_return(), _listing())
    with pytest.raises(ValueError, match="benchmark"):
        build_simulation_prices(
            _base_prices(), _total_return(), _listing(), start_date=date(2021, 1, 1)
        )

    duplicated = pl.concat([_base_prices(), _base_prices().filter(pl.col("ticker") == "IVV")])
    with pytest.raises(ValueError, match="duplicate"):
        build_simulation_prices(duplicated, _total_return(), _listing())

    two_sources = pl.concat(
        [_base_prices(), _base_prices().with_columns(pl.lit("stooq").alias("source"))]
    )
    with pytest.raises(ValueError, match="source"):
        build_simulation_prices(two_sources, _total_return(), _listing())


def test_security_master_resolves_delisted_and_renamed_bars() -> None:
    rows = [
        # Predecessor and successor bars have no cik / primary flag on raw prices;
        # security_master resolves both to CIK 0000000001 across the rename boundary.
        _bar("OLD", D1, 10.0, cik=None, primary=False),
        _bar("NEW", D2, 11.5, cik=None, primary=False),
        # Ambiguous reused ticker must be excluded.
        _bar("AMB", D1, 7.0, cik=None, primary=False),
        _bar("IVV", D1, 300.0, instrument_type="ETF", primary=False),
        _bar("IVV", D2, 301.0, instrument_type="ETF", primary=False),
        _bar("IVV", D3, 302.0, instrument_type="ETF", primary=False),
    ]
    security_master = pl.DataFrame(
        [
            {
                "cik": "0000000001",
                "ticker": "OLD",
                "company_ticker": "NEW",
                "valid_from": None,
                "valid_to": D1,
                "status": "renamed",
                "symbol_reused": False,
                "mapping_confidence": "high",
            },
            {
                "cik": "0000000001",
                "ticker": "NEW",
                "company_ticker": "NEW",
                "valid_from": D2,
                "valid_to": D3,
                "status": "delisted",
                "symbol_reused": False,
                "mapping_confidence": "high",
            },
            {
                "cik": "0000000002",
                "ticker": "AMB",
                "company_ticker": "AMB",
                "valid_from": None,
                "valid_to": None,
                "status": "active",
                "symbol_reused": True,
                "mapping_confidence": "ambiguous",
            },
        ]
    )
    listing = _listing(
        [
            {
                "ticker": "NEW",
                "status": "delisted",
                "end_date": D3,
                "consideration_ambiguous": False,
                "delisting_value": 12.5,
            }
        ]
    )

    prices, delistings = build_simulation_prices(
        _prices(rows), _total_return(), listing, security_master=security_master
    )
    company_rows = prices.filter(pl.col("instrument_id") == "0000000001").sort("trade_date")
    assert company_rows.select("ticker", "trade_date", "close").rows() == [
        ("OLD", D1, 10.0),
        ("NEW", D2, 11.5),
    ]
    assert "0000000002" not in prices["instrument_id"].to_list()
    assert delistings.rows() == [("0000000001", "NEW", D3, 12.5, D2)]
