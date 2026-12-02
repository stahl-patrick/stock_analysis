"""Offline contracts for the local five-table model and its report bindings.

These checks cover file structure and references, not Analysis Services DAX/M execution.
"""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import polars as pl

from stock_analysis.market_data import build_daily_prices, filter_company_daily_prices, select_daily_price_series

ROOT = Path(__file__).resolve().parents[1]
DEFINITION = ROOT / "powerbi" / "stock_analysis.SemanticModel" / "definition"
REPORT = ROOT / "powerbi" / "stock_analysis.Report" / "definition"
TABLES = {"Date", "Company", "Basic Metrics", "Features", "Stock Quotations"}


def _name(value: str) -> str:
    return value.strip().strip("'")


def _objects() -> dict[str, dict[str, set[str]]]:
    result = {}
    for path in (DEFINITION / "tables").glob("*.tmdl"):
        text = path.read_text()
        table = re.search(r"^table (.+)$", text, re.MULTILINE)
        assert table is not None
        result[_name(table[1])] = {
            kind: {
                _name(match)
                for match in re.findall(
                    rf"^\t{kind} (.+?)(?: =.*)?$", text, re.MULTILINE
                )
            }
            for kind in ("column", "measure", "hierarchy")
        }
    return result


def _walk(value: Any):
    yield value
    if isinstance(value, dict):
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


def test_exactly_five_tables_and_model_references() -> None:
    assert set(_objects()) == TABLES
    model = (DEFINITION / "model.tmdl").read_text()
    refs = {_name(ref) for ref in re.findall(r"^ref table (.+)$", model, re.MULTILINE)}
    assert refs == TABLES
    assert "discourageImplicitMeasures" in model


def test_quotation_partition_matches_selected_price_schema() -> None:
    text = (DEFINITION / "tables" / "Stock Quotations.tmdl").read_text()
    selected = re.search(r'Selected = Table.SelectColumns\(AvailablePrices, \{([^}]+)\}', text)[1]
    imported_columns = set(re.findall(r'"([^"]+)"', selected))
    rows = []
    for ticker, instrument_type in [("AAA", "STOCK"), ("AAB", "STOCK"), ("IVV", "ETF"), ("NONE", "STOCK")]:
        for provider, basis in [("stooq", "unknown"), ("alpaca", "raw"), ("alpaca", "all")]:
            rows.append({
                "ticker": ticker, "instrument_type": instrument_type, "exchange": "NYSE",
                "trade_date": date(2024, 1, 2), "source": provider, "adjustment": basis,
                "open": 10.0, "high": 11.0, "low": 9.0, "close": 10.0, "volume": 100.0,
            })
    companies = pl.DataFrame({"cik": ["1"], "tickers": ['["AAA", "AAB"]'], "exchanges": ['["NYSE", "NYSE"]']})
    prices = build_daily_prices(pl.DataFrame(rows), companies)
    assert imported_columns <= set(prices.columns)
    assert set(re.findall(r"sourceColumn: (\w+)", text)) == imported_columns
    company_prices = filter_company_daily_prices(select_daily_price_series(prices, "stooq", "unknown"))
    assert company_prices["ticker"].to_list() == ["AAA"]
    assert company_prices.schema["trade_date"] == pl.Date
    assert company_prices["is_adjusted"].to_list() == [None]
    assert "selected_company_prices.parquet" in text
    assert 'Table.RowCount(CompanyKeys)' in text and 'Table.RowCount(SecurityKeys)' in text
    assert 'then error "Duplicate quotation' in text
    assert 'then error "Selected company prices' in text
    assert "_priorSource = _nextSource" in text
    assert "_priorAdjustment = _nextAdjustment" in text


def test_relationship_endpoints_and_date_roles() -> None:
    objects = _objects()
    text = (DEFINITION / "relationships.tmdl").read_text()
    endpoints = re.findall(
        r"(?:fromColumn|toColumn): ('[^']+'|[\w ]+)\.('[^']+'|\w+)", text
    )
    assert len(endpoints) == 14
    for table, column in endpoints:
        assert _name(column) in objects[_name(table)]["column"]
    assert text.count("isActive: false") == 1
    assert "bothDirections" not in text
    assert "'Basic Metrics'.'Calendar Date'" in text
    assert "Features.'Calendar Date'" in text
    assert "'Stock Quotations'.'Trade Date'" in text


def test_dax_column_and_measure_references_resolve() -> None:
    objects = _objects()
    measures = {name for table in objects.values() for name in table["measure"]}
    for path in (DEFINITION / "tables").glob("*.tmdl"):
        text = path.read_text()
        for table, column in re.findall(r"'([^']+)'\[([^\]]+)\]", text):
            assert column in objects[table]["column"], (path, table, column)
        for declaration in re.findall(
            r"^\tmeasure .+?(?=^\t(?:measure|column|partition|hierarchy) |\Z)",
            text,
            re.MULTILINE | re.DOTALL,
        ):
            assert "\n\t\tformatString:" in declaration
            expression = declaration.split("\n\t\tformatString:")[0]
            without_columns = re.sub(r"'[^']+'\[[^\]]+\]", "", expression)
            for measure in re.findall(r"\[([^\]]+)\]", without_columns):
                assert measure in measures, (path, measure)


def test_calendar_and_exchange_contracts() -> None:
    date = (DEFINITION / "tables" / "Date.tmdl").read_text()
    for label, order in (
        ("Year Quarter", "Year Quarter Sort"),
        ("Year Month", "Year Month Sort"),
    ):
        assert f"column '{label}'" in date
        assert f"sortByColumn: '{order}'" in date
    assert '"-q"' in date and '"yyyyMM"' in date and '"yyyy-MM-dd"' in date
    for name in ("Basic Metrics", "Features"):
        text = (DEFINITION / "tables" / f"{name}.tmdl").read_text()
        assert "Date.EndOfQuarter(Date.AddDays([period_end], -15))" in text
    company = (DEFINITION / "tables" / "Company.tmdl").read_text()
    assert 'List.ContainsAny([exchange_list], RecognizedExchanges)' in company
    assert 'sourceColumn: is_listed' in company
    booleans = re.findall(r"\tcolumn (.+)\n\t\tdataType: boolean", company)
    assert booleans == ["'Is Listed'"]
    assert "Table.ExpandListColumn" not in company


@pytest.mark.parametrize(
    ("exchanges", "expected"),
    [
        (None, False),
        ("", False),
        (" | ", False),
        ("OTC", False),
        ("UNKNOWN", False),
        ("Nasdaq", True),
        ("NYSE", True),
        ("NYSE American", True),
        ("CBOE", True),
        (" otc | Nasdaq | nasdaq ", True),
        ("NOT NASDAQ", False),
    ],
)
def test_listing_vocabulary(exchanges: str | None, expected: bool) -> None:
    """Exercise the configured exact-token vocabulary; this does not execute Power Query."""
    company = (DEFINITION / "tables" / "Company.tmdl").read_text()
    vocabulary = re.search(r"RecognizedExchanges = \{([^}]+)\}", company)
    assert vocabulary is not None
    recognized = set(re.findall(r'"([^"]+)"', vocabulary[1]))
    tokens = {token.strip().upper() for token in (exchanges or "").split("|")}
    assert bool(tokens & recognized) is expected


@pytest.mark.parametrize("path", sorted(REPORT.rglob("*.json")))
def test_report_bindings_resolve(path: Path) -> None:
    objects = _objects()
    for node in _walk(json.loads(path.read_text())):
        if not isinstance(node, dict):
            continue
        for kind in ("Column", "Measure"):
            field = node.get(kind)
            if not isinstance(field, dict) or "Property" not in field:
                continue
            source = field.get("Expression", {}).get("SourceRef", {})
            if "Entity" not in source:
                continue
            assert field["Property"] in objects[source["Entity"]][kind.lower()], (
                path,
                field,
            )


def test_report_page_and_visual_interaction_references() -> None:
    pages = json.loads((REPORT / "pages" / "pages.json").read_text())
    assert len(pages["pageOrder"]) == 2
    for page_id in pages["pageOrder"]:
        directory = REPORT / "pages" / page_id
        page = json.loads((directory / "page.json").read_text())
        assert page["name"] == page_id
        visuals = {
            json.loads(path.read_text())["name"]
            for path in (directory / "visuals").glob("*/visual.json")
        }
        assert visuals
        for interaction in page.get("visualInteractions", []):
            assert interaction["source"] in visuals
            assert interaction["target"] in visuals
