from __future__ import annotations

import importlib
import json
from datetime import date
from typing import Any, Self
from urllib.parse import parse_qs, urlsplit

import polars as pl
import pytest

import stock_analysis.market_data.alpaca_daily_bars as alpaca
from stock_analysis.market_data.build_listing_history import build_listing_history
from stock_analysis.market_data.build_total_return_series import build_total_return_series
from stock_analysis.market_data.fetch_alpaca_corporate_actions import (
    CORPORATE_ACTION_SCHEMA,
    fetch_alpaca_corporate_actions,
    normalize_alpaca_corporate_actions,
)


# The package exports a function with the module's name, so look the module up directly.
corporate = importlib.import_module("stock_analysis.market_data.fetch_alpaca_corporate_actions")


class _Response:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> bool:
        return False

    def read(self) -> bytes:
        return json.dumps(self.payload).encode()


_PAYLOAD = {
    "corporate_actions": {
        "cash_dividends": [{
            "id": "d1", "symbol": "AAA", "cusip": "C1", "rate": 0.5, "special": False,
            "foreign": False, "process_date": "2024-01-05", "ex_date": "2024-01-06",
            "payable_date": "2024-01-20",
        }],
        "stock_dividends": [{
            "id": "s1", "symbol": "AAA", "cusip": "C1", "rate": 1.03,
            "process_date": "2024-02-01", "ex_date": "2024-02-01",
        }],
        "stock_and_cash_mergers": [{
            "id": "m1", "acquiree_symbol": "BBB", "acquiree_cusip": "C2", "acquiree_rate": 1,
            "acquirer_symbol": "CCC", "acquirer_cusip": "C3", "acquirer_rate": 0.5,
            "cash_rate": 4.0, "process_date": "2024-03-04", "effective_date": "2024-03-01",
        }],
    },
    "next_page_token": None,
}


def test_normalize_maps_each_action_type_to_one_schema() -> None:
    actions = normalize_alpaca_corporate_actions(_PAYLOAD)
    assert actions.schema == pl.Schema(CORPORATE_ACTION_SCHEMA)
    rows = {row["action_id"]: row for row in actions.to_dicts()}
    # Responses group records under plural keys; types are stored under the request names.
    assert sorted(actions["action_type"]) == ["cash_dividend", "stock_and_cash_merger", "stock_dividend"]
    assert rows["d1"]["cash_rate"] == 0.5 and rows["d1"]["ex_date"] == date(2024, 1, 6)
    assert (rows["s1"]["old_rate"], rows["s1"]["new_rate"]) == (1.0, 1.03)
    merger = rows["m1"]
    assert (merger["symbol"], merger["new_symbol"], merger["cash_rate"]) == ("BBB", "CCC", 4.0)
    assert (merger["old_rate"], merger["new_rate"]) == (1.0, 0.5)
    assert merger["effective_date"] == date(2024, 3, 1)


def test_fetch_batches_symbols_and_date_windows_and_follows_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    requests: list[dict[str, list[str]]] = []

    def fake_urlopen(request: Any, *, timeout: float) -> _Response:
        query = parse_qs(urlsplit(request.full_url).query)
        requests.append(query)
        if "page_token" not in query and query["start"] == ["2024-01-01"] and query["symbols"] == ["AAA,BBB"]:
            return _Response({**_PAYLOAD, "next_page_token": "next"})
        return _Response({"corporate_actions": {}, "next_page_token": None})

    monkeypatch.setattr(alpaca, "urlopen", fake_urlopen)
    monkeypatch.setattr(corporate, "_get_alpaca_credentials", lambda: ("key", "secret"))
    actions = fetch_alpaca_corporate_actions(
        "2024-01-01", "2024-01-20", symbols=["aaa", "BBB", "CCC"],
        types=["cash_dividend"], symbols_per_request=2, max_days_per_request=10,
    )

    assert [(q["start"][0], q["symbols"][0], "page_token" in q) for q in requests] == [
        ("2024-01-01", "AAA,BBB", False), ("2024-01-01", "AAA,BBB", True),
        ("2024-01-01", "CCC", False), ("2024-01-11", "AAA,BBB", False), ("2024-01-11", "CCC", False),
    ]
    assert all(q["types"] == ["cash_dividend"] for q in requests)
    assert sorted(actions["action_id"]) == ["d1", "m1", "s1"]


def _raw(rows: list[tuple[str, date, float]]) -> pl.DataFrame:
    return pl.DataFrame(
        rows, schema={"ticker": pl.String, "trade_date": pl.Date, "close": pl.Float64}, orient="row",
    ).with_columns(source=pl.lit("alpaca_iex"), adjustment=pl.lit("raw"))


def _actions(rows: list[dict[str, Any]]) -> pl.DataFrame:
    return pl.DataFrame(rows, schema=CORPORATE_ACTION_SCHEMA)


def test_total_return_adds_dividends_and_splits_and_never_turns_missing_value_into_zero() -> None:
    prices = _raw([
        ("AAA", date(2024, 1, 5), 100.0),
        ("AAA", date(2024, 1, 8), 99.0),   # dividend ex-date 2024-01-06 is a Saturday
        ("AAA", date(2024, 1, 9), 49.5),   # 2-for-1 split
        ("AAA", date(2024, 1, 10), 40.0),  # spin-off cannot be valued from cash and price
        ("AAA", date(2024, 1, 11), 41.0),
    ])
    actions = _actions([
        {"action_id": "d", "action_type": "cash_dividend", "symbol": "AAA", "ex_date": date(2024, 1, 6), "cash_rate": 1.0},
        {"action_id": "s", "action_type": "forward_split", "symbol": "AAA", "ex_date": date(2024, 1, 9), "old_rate": 1.0, "new_rate": 2.0},
        {"action_id": "p", "action_type": "spin_off", "symbol": "AAA", "ex_date": date(2024, 1, 10), "old_rate": 1.0, "new_rate": 0.2},
        {"action_id": "x", "action_type": "cash_dividend", "symbol": "ZZZ", "ex_date": date(2024, 1, 8), "cash_rate": 9.0},
    ])
    rows = build_total_return_series(prices, actions).to_dicts()

    assert rows[0]["total_return"] is None and rows[0]["total_return_index"] == 1.0
    assert rows[1]["cash_dividend"] == 1.0
    assert rows[1]["price_return"] == pytest.approx(-0.01)
    assert rows[1]["total_return"] == pytest.approx(0.0)
    assert rows[2]["split_ratio"] == 2.0 and rows[2]["total_return"] == pytest.approx(0.0)
    assert rows[3]["unhandled_actions"] == ["spin_off"]
    assert rows[3]["price_return"] is None and rows[3]["total_return"] is None
    assert rows[4]["total_return"] == pytest.approx(0.025)
    assert [row["total_return_index"] for row in rows[3:]] == [None, None]


def test_total_return_rejects_adjusted_prices() -> None:
    prices = _raw([("AAA", date(2024, 1, 5), 100.0)]).with_columns(adjustment=pl.lit("all"))
    with pytest.raises(ValueError, match="raw"):
        build_total_return_series(prices, _actions([]))


def test_listing_history_values_delistings_and_flags_unexplained_gaps() -> None:
    prices = _raw([
        ("CASH", date(2024, 2, 27), 9.0),
        ("STK", date(2024, 2, 28), 20.0),
        ("ACQ", date(2024, 2, 29), 50.0),
        ("ACQ", date(2024, 3, 29), 52.0),
        ("NOPX", date(2024, 2, 28), 5.0),
        ("BUST", date(2024, 1, 10), 0.5),
        ("GONE", date(2024, 1, 2), 7.0),
    ])
    actions = _actions([
        {"action_id": "1", "action_type": "cash_merger", "symbol": "CASH", "new_symbol": "ACQ", "effective_date": date(2024, 3, 1), "cash_rate": 10.0},
        {"action_id": "2", "action_type": "stock_and_cash_merger", "symbol": "STK", "new_symbol": "ACQ", "effective_date": date(2024, 3, 1), "cash_rate": 1.0, "old_rate": 1.0, "new_rate": 0.4},
        {"action_id": "3", "action_type": "stock_merger", "symbol": "NOPX", "new_symbol": "UNPRICED", "effective_date": date(2024, 3, 1), "old_rate": 1.0, "new_rate": 2.0},
        {"action_id": "4", "action_type": "worthless_removal", "symbol": "BUST", "process_date": date(2024, 2, 1)},
        {"action_id": "5", "action_type": "cash_merger", "symbol": "OLD", "effective_date": date(2023, 6, 1), "cash_rate": 3.0},
        # Cash-or-stock election recorded as two legs (as Alpaca does for VMW -> AVGO).
        {"action_id": "6", "action_type": "stock_merger", "symbol": "ELECT", "new_symbol": "ACQ", "effective_date": date(2024, 2, 20), "old_rate": 1.0, "new_rate": 0.25},
        {"action_id": "7", "action_type": "cash_merger", "symbol": "ELECT", "effective_date": date(2024, 2, 25), "cash_rate": 14.0},
    ])
    rows = {row["ticker"]: row for row in build_listing_history(prices, actions).to_dicts()}

    assert rows["CASH"]["status"] == "delisted"
    assert rows["CASH"]["delisting_return"] == pytest.approx(10.0 / 9.0 - 1)
    assert rows["STK"]["successor_close"] == 50.0  # acquirer close on or before the end date
    assert rows["STK"]["delisting_value"] == pytest.approx(1.0 + 0.4 * 50.0)
    assert rows["NOPX"]["delisting_value"] is None and rows["NOPX"]["delisting_return"] is None
    assert rows["BUST"]["delisting_value"] == 0.0 and rows["BUST"]["delisting_return"] == -1.0
    assert rows["OLD"]["status"] == "delisted" and rows["OLD"]["first_trade_date"] is None
    assert rows["ACQ"]["status"] == "active"
    assert rows["GONE"]["status"] == "stopped_trading"
    assert rows["ELECT"]["consideration_ambiguous"] is True
    assert rows["ELECT"]["status"] == "delisted" and rows["ELECT"]["delisting_value"] is None
    assert rows["CASH"]["consideration_ambiguous"] is False


def test_stock_dividend_normalization_handles_multiplier_and_fractional_rates() -> None:
    payload = {
        "corporate_actions": {
            "stock_dividends": [
                {"id": "mult", "symbol": "SCCO", "rate": 1.0104, "ex_date": "2024-05-07"},
                {"id": "frac", "symbol": "FRAC", "rate": 0.05, "ex_date": "2024-05-07"},
            ],
        },
    }
    rows = {row["action_id"]: row for row in normalize_alpaca_corporate_actions(payload).to_dicts()}
    assert (rows["mult"]["old_rate"], rows["mult"]["new_rate"]) == (1.0, pytest.approx(1.0104))
    assert (rows["frac"]["old_rate"], rows["frac"]["new_rate"]) == (1.0, pytest.approx(1.05))


def test_total_return_deduplicates_matching_forward_split_and_stock_dividend() -> None:
    prices = _raw([
        ("DIT", date(2026, 3, 20), 120.0),
        ("DIT", date(2026, 3, 23), 80.0),  # 3-for-2 / 50% stock dividend reported as both
    ])
    actions = _actions([
        {"action_id": "fs", "action_type": "forward_split", "symbol": "DIT", "ex_date": date(2026, 3, 23), "old_rate": 2.0, "new_rate": 3.0},
        {"action_id": "sd", "action_type": "stock_dividend", "symbol": "DIT", "ex_date": date(2026, 3, 23), "old_rate": 1.0, "new_rate": 1.5},
    ])
    result = build_total_return_series(prices, actions).filter(pl.col("trade_date") == date(2026, 3, 23)).to_dicts()[0]
    assert result["split_ratio"] == pytest.approx(1.5)
    assert result["price_return"] == pytest.approx(0.0)

