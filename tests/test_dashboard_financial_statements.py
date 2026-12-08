from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import polars as pl
import pytest

from stock_analysis.dashboard.build_financial_statements import (
    FLOW_COLUMNS,
    STATEMENT_SCHEMA,
    STOCK_COLUMNS,
    build_financial_statements,
)
from stock_analysis.dashboard.financial_glossary import GLOSSARY

CIK = "0000000001"
_SCHEMA = {
    "cik": pl.String,
    "submission_number": pl.String,
    "form": pl.String,
    "filing_date": pl.Date,
    "period_end": pl.Date,
    "fiscal_year": pl.Int32,
    "fiscal_quarter": pl.Int8,
    **{column: pl.Float64 for column in (*FLOW_COLUMNS, *STOCK_COLUMNS)},
}


def _quarter(fiscal_year: int, fiscal_quarter: int, period_end: date, **values: Any) -> dict[str, Any]:
    row: dict[str, Any] = {column: None for column in _SCHEMA}
    row.update(
        cik=CIK,
        submission_number=f"acc-{fiscal_year}-{fiscal_quarter}",
        form="10-K" if fiscal_quarter == 4 else "10-Q",
        filing_date=period_end + timedelta(days=30),
        period_end=period_end,
        fiscal_year=fiscal_year,
        fiscal_quarter=fiscal_quarter,
    )
    row.update(values)
    return row


def _basics(*rows: dict[str, Any]) -> pl.DataFrame:
    return pl.DataFrame(list(rows), schema=_SCHEMA)


def _value(table: pl.DataFrame, line: str, period_order: int = 0) -> float | None:
    return table.filter((pl.col("line") == line) & (pl.col("period_order") == period_order))["value"].item()


def _full_year(fiscal_year: int, overrides: dict[int, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    ends = [date(fiscal_year - 1, 12, 31), date(fiscal_year, 3, 31), date(fiscal_year, 6, 30), date(fiscal_year, 9, 30)]
    rows = []
    for quarter, period_end in enumerate(ends, start=1):
        values = {
            "revenue": 100.0 * quarter,
            "cost_of_revenue": 40.0 * quarter,
            "operating_income": 30.0 * quarter,
            "net_income": 20.0 * quarter,
            "operating_cash_flow": 25.0 * quarter,
            "capex": 5.0 * quarter,
            "total_assets": 1000.0 + quarter,
            "total_liabilities": 600.0 + quarter,
            "stockholders_equity": 400.0,
            "total_current_assets": 300.0,
            "total_current_liabilities": 150.0,
        }
        values.update((overrides or {}).get(quarter, {}))
        rows.append(_quarter(fiscal_year, quarter, period_end, **values))
    return rows


def test_annual_sums_four_quarters_and_uses_q4_balances() -> None:
    result = build_financial_statements(_basics(*_full_year(2024)), CIK, frequency="annual")

    income = result["income_statement"]
    assert _value(income, "revenue") == 1000.0
    assert _value(income, "gross_profit") == 600.0
    assert income.filter(pl.col("line") == "revenue")["quarters_available"].item() == 4
    balance = result["balance_sheet"]
    assert _value(balance, "total_assets") == 1004.0
    assert _value(balance, "total_liabilities") == 604.0
    period = balance.row(0, named=True)
    assert (period["period_label"], period["period_end"], period["form"]) == ("FY2024", date(2024, 9, 30), "10-K")
    assert period["fiscal_quarter"] is None
    assert result["key_ratios"].pipe(_value, "gross_margin") == pytest.approx(0.6)


def test_annual_flows_need_all_four_quarters() -> None:
    missing_quarter = [row for row in _full_year(2024) if row["fiscal_quarter"] != 1]
    missing_value = _full_year(2025, {2: {"capex": None}})
    result = build_financial_statements(_basics(*missing_quarter, *missing_value), CIK, frequency="annual")

    income = result["income_statement"]
    cash = result["cash_flow"]
    # period_order 0 = FY2025 (one capex value missing), 1 = FY2024 (no fiscal Q1 row)
    assert _value(income, "revenue", 1) is None
    assert income.filter((pl.col("line") == "revenue") & (pl.col("period_order") == 1))[
        "quarters_available"
    ].item() == 3
    assert _value(result["balance_sheet"], "total_assets", 1) == 1004.0
    assert _value(income, "revenue", 0) == 1000.0
    assert _value(cash, "capex", 0) is None
    assert _value(cash, "free_cash_flow", 0) is None
    assert _value(cash, "operating_cash_flow", 0) == 250.0


def test_annual_skips_years_without_fiscal_q4() -> None:
    rows = [*_full_year(2024), *[row for row in _full_year(2025) if row["fiscal_quarter"] < 4]]
    result = build_financial_statements(_basics(*rows), CIK, frequency="annual")

    assert result["income_statement"]["period_label"].unique().to_list() == ["FY2024"]


def test_derived_lines_propagate_missing_inputs_and_never_fill_zero() -> None:
    rows = _full_year(2024, {4: {"cost_of_revenue": None, "total_current_liabilities": None}})
    result = build_financial_statements(_basics(*rows), CIK, frequency="quarterly", periods=2)

    income = result["income_statement"]
    ratios = result["key_ratios"]
    assert _value(income, "revenue") == 400.0
    for line in ("cost_of_revenue", "gross_profit", "operating_expenses", "goodwill_impairment"):
        assert _value(income, line) is None
    assert _value(ratios, "gross_margin") is None
    assert _value(ratios, "current_ratio") is None
    assert _value(ratios, "operating_margin") == pytest.approx(0.3)
    assert _value(income, "gross_profit", 1) == 180.0
    assert _value(result["cash_flow"], "other_operating_cash_items") is None  # D&A missing


def test_capex_is_shown_as_outflow_and_subtracted_for_free_cash_flow() -> None:
    result = build_financial_statements(_basics(*_full_year(2024)), CIK, periods=1)

    cash = result["cash_flow"]
    assert _value(cash, "capex") == -20.0
    assert _value(cash, "free_cash_flow") == 100.0 - 20.0
    assert _value(result["key_ratios"], "fcf_margin") == pytest.approx(80.0 / 400.0)


def test_quarterly_returns_latest_periods_in_document_order() -> None:
    result = build_financial_statements(_basics(*_full_year(2024)), CIK, periods=3)

    income = result["income_statement"]
    assert income.schema == pl.Schema(STATEMENT_SCHEMA)
    assert income.filter(pl.col("period_order") == 0)["period_label"].unique().to_list() == ["FY2024 Q4"]
    assert income["period_order"].unique().sort().to_list() == [0, 1, 2]
    assert income.filter(pl.col("period_order") == 0)["line"].to_list()[:3] == [
        "revenue",
        "cost_of_revenue",
        "gross_profit",
    ]
    assert income["quarters_available"].null_count() == income.height


def test_identity_check_statuses() -> None:
    rows = [
        _quarter(2024, 1, date(2023, 12, 31), total_assets=100.0, total_liabilities=60.0, stockholders_equity=40.0),
        _quarter(2024, 2, date(2024, 3, 31), total_assets=100.0, total_liabilities=50.0, stockholders_equity=40.0),
        _quarter(2024, 3, date(2024, 6, 30), total_assets=100.0, total_liabilities=None, stockholders_equity=40.0),
    ]
    check = build_financial_statements(_basics(*rows), CIK)["identity_check"]

    assert check["status"].to_list() == ["missing", "gap", "balanced"]
    assert check["difference"].to_list() == [None, 10.0, 0.0]
    assert check["is_exact"].to_list() == [None, False, True]


def test_unknown_company_and_invalid_arguments() -> None:
    basics = _basics(*_full_year(2024))
    assert build_financial_statements(basics, "0000000002")["balance_sheet"].is_empty()
    with pytest.raises(ValueError):
        build_financial_statements(basics, CIK, frequency="monthly")
    with pytest.raises(ValueError):
        build_financial_statements(basics, CIK, periods=0)


def test_glossary_covers_every_emitted_line_and_cites_extractor_concepts() -> None:
    from edgar.standardization import get_synonym_groups

    result = build_financial_statements(_basics(*_full_year(2024)), CIK)
    lines = set().union(*(result[name]["line"].to_list() for name in result if name != "identity_check"))
    inputs = set().union(*(set(result[name]["inputs"].explode().drop_nulls()) for name in result if name != "identity_check"))
    assert lines | inputs <= set(GLOSSARY)
    assert "balance_sheet_identity" in GLOSSARY

    groups = get_synonym_groups()
    for column in (*FLOW_COLUMNS, *STOCK_COLUMNS):
        entry = GLOSSARY[column]
        group = groups.get_group(column)
        expected = (
            ("GoodwillImpairmentLoss", "GoodwillAndIntangibleAssetImpairment")
            if column == "goodwill_impairment" and group is None
            else tuple(group.synonyms)
        )
        assert entry.xbrl_concepts == expected, column

    for key, entry in GLOSSARY.items():
        assert entry.icon, key
        assert entry.tagline, key
        assert entry.whats_inside, key
        assert entry.kind_badge, key
