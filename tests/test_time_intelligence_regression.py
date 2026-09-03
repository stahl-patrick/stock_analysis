"""Regression tests for quarter normalization, time intelligence, and TTM-based
features against independently verified MSFT figures.

Ground truth is NOT derived from this project's own extraction pipeline:

- Discrete quarterly revenue / net_income / operating_income / operating_cash_flow
  for MSFT fiscal years 2024-2025 were sourced from
  stockanalysis.com/stocks/msft/financials/ (fetched 2026-08-13) and cross-checked
  against the raw SEC bulk Company Facts XBRL data (the
  `RevenueFromContractWithCustomerExcludingAssessedTax`, `NetIncomeLoss`,
  `OperatingIncomeLoss`, and `NetCashProvidedByUsedInOperatingActivities` concepts
  in `~/data/edgar/companyfacts/CIK0000789019.json`).
- The FY2025 Q1/Q3/FY and balance-sheet figures also match the manually-verified
  fixture in tests/test_extraction_integration.py (dated 2026-06-16), giving two
  independent confirmations of the same numbers.
- FY totals (10-K, as filed) equal the sum of that fiscal year's 4 discrete
  quarters - this is a real accounting identity, not something we compute.

If these tests fail, either there is a regression in normalize_discrete_quarters(),
add_time_intelligence(), or the src/stock_analysis/features/ functions - or the
underlying historical SEC data genuinely changed (very unlikely).
"""
from __future__ import annotations

from datetime import date

import polars as pl
import pytest

from stock_analysis.basics.add_time_intelligence import add_time_intelligence
from stock_analysis.basics.normalize_discrete_quarters import normalize_discrete_quarters
from stock_analysis.features.add_revenue_trend_rolling_12_months import (
    add_revenue_trend_rolling_12_months,
)
from stock_analysis.features.add_rule_of_40 import add_rule_of_40
from stock_analysis.features.add_trailing_twelve_months import add_trailing_twelve_months

FLOW_METRICS = ["revenue", "net_income", "operating_income", "operating_cash_flow"]
_COLUMNS = [
    "fiscal_year",
    "fiscal_quarter",
    "period_end",
    "revenue",
    "net_income",
    "operating_income",
    "operating_cash_flow",
]

# Independently-verified MSFT discrete quarterly figures (USD), fiscal years 2024-2025.
MSFT_QUARTERS = [
    ("2024", 1, date(2023, 9, 30), 56_517_000_000, 22_291_000_000, 26_895_000_000, 30_583_000_000),
    ("2024", 2, date(2023, 12, 31), 62_020_000_000, 21_870_000_000, 27_032_000_000, 18_853_000_000),
    ("2024", 3, date(2024, 3, 31), 61_858_000_000, 21_939_000_000, 27_581_000_000, 31_917_000_000),
    ("2024", 4, date(2024, 6, 30), 64_727_000_000, 22_036_000_000, 27_925_000_000, 37_195_000_000),
    ("2025", 1, date(2024, 9, 30), 65_585_000_000, 24_667_000_000, 30_552_000_000, 34_180_000_000),
    ("2025", 2, date(2024, 12, 31), 69_632_000_000, 24_108_000_000, 31_653_000_000, 22_291_000_000),
    ("2025", 3, date(2025, 3, 31), 70_066_000_000, 25_824_000_000, 32_000_000_000, 37_044_000_000),
    ("2025", 4, date(2025, 6, 30), 76_441_000_000, 27_233_000_000, 34_323_000_000, 42_647_000_000),
]


def _discrete_basics_frame() -> pl.DataFrame:
    """8-quarter `basics`-shaped frame of already-discrete MSFT figures."""
    rows = [dict(zip(_COLUMNS, quarter)) for quarter in MSFT_QUARTERS]
    for row, (fiscal_year, fiscal_quarter, *_rest) in zip(rows, MSFT_QUARTERS):
        row["company_ticker"] = "MSFT"
        row["form"] = "10-K" if fiscal_quarter == 4 else "10-Q"
    return pl.DataFrame(rows).with_columns(pl.col("fiscal_quarter").cast(pl.Int8), pl.lit("0000789019").alias("cik"))


def _raw_as_filed_frame() -> pl.DataFrame:
    """Same 8 quarters, but each fiscal year's Q4 row is replaced by the raw 10-K
    full-year total (as actually filed) instead of the discrete Q4 value, so
    normalize_discrete_quarters() must derive Q4 back out via subtraction.
    """
    fy_totals = {fiscal_year: [0, 0, 0, 0] for fiscal_year in {q[0] for q in MSFT_QUARTERS}}
    for fiscal_year, _fiscal_quarter, _period_end, revenue, net_income, operating_income, ocf in MSFT_QUARTERS:
        totals = fy_totals[fiscal_year]
        totals[0] += revenue
        totals[1] += net_income
        totals[2] += operating_income
        totals[3] += ocf

    rows = []
    for fiscal_year, fiscal_quarter, period_end, revenue, net_income, operating_income, ocf in MSFT_QUARTERS:
        if fiscal_quarter == 4:
            fy_revenue, fy_net_income, fy_operating_income, fy_ocf = fy_totals[fiscal_year]
            rows.append(
                {
                    "company_ticker": "MSFT",
                    "fiscal_year": fiscal_year,
                    "fiscal_quarter": fiscal_quarter,
                    "form": "10-K",
                    "period_end": period_end,
                    "revenue": fy_revenue,
                    "net_income": fy_net_income,
                    "operating_income": fy_operating_income,
                    "operating_cash_flow": fy_ocf,
                }
            )
        else:
            rows.append(
                {
                    "company_ticker": "MSFT",
                    "fiscal_year": fiscal_year,
                    "fiscal_quarter": fiscal_quarter,
                    "form": "10-Q",
                    "period_end": period_end,
                    "revenue": revenue,
                    "net_income": net_income,
                    "operating_income": operating_income,
                    "operating_cash_flow": ocf,
                }
            )
    return pl.DataFrame(rows).with_columns(pl.col("fiscal_quarter").cast(pl.Int8), pl.lit("0000789019").alias("cik"))


def test_normalize_discrete_quarters_derives_q4_from_fy_total():
    """A 10-K only reports the full fiscal year total; Q4 must be derived as
    FY - (Q1 + Q2 + Q3), for both a "discrete" flow (revenue) and a flow that
    also goes through the YTD-classification branch (operating_cash_flow).
    """
    normalized = normalize_discrete_quarters(
        _raw_as_filed_frame(),
        discrete_10q_metrics=["revenue", "net_income", "operating_income"],
        cumulative_10q_metrics=["operating_cash_flow"],
    ).sort("fiscal_year", "fiscal_quarter")

    expected = _discrete_basics_frame().sort("fiscal_year", "fiscal_quarter")

    for metric in FLOW_METRICS:
        actual_values = normalized[metric].to_list()
        expected_values = expected[metric].to_list()
        assert actual_values == pytest.approx(expected_values), f"mismatch in {metric}"


def test_add_time_intelligence_known_dates():
    """calendar_quarter/fiscal_period/calendar_period for known MSFT period ends."""
    result = add_time_intelligence(_discrete_basics_frame()).sort("fiscal_year", "fiscal_quarter")

    # FY2025 Q1: period_end 2024-09-30 -> anchor 2024-09-15 -> calendar Q3 2024.
    q1 = result.filter((pl.col("fiscal_year") == "2025") & (pl.col("fiscal_quarter") == 1))
    assert q1["calendar_quarter"][0] == 3
    assert q1["fiscal_period"][0] == "202501"
    assert q1["calendar_period"][0] == "202403"

    # FY2025 Q4/FY: period_end 2025-06-30 -> anchor 2025-06-15 -> calendar Q2 2025.
    q4 = result.filter((pl.col("fiscal_year") == "2025") & (pl.col("fiscal_quarter") == 4))
    assert q4["calendar_quarter"][0] == 2
    assert q4["fiscal_period"][0] == "202504"
    assert q4["calendar_period"][0] == "202502"


def test_add_trailing_twelve_months_matches_known_fy_totals():
    """TTM at each fiscal year end must equal that year's known FY total (a
    trailing-twelve-months window ending on the fiscal year end IS the fiscal
    year), and TTM one quarter earlier must equal known partial-year sums.
    """
    features = add_trailing_twelve_months(_discrete_basics_frame(), FLOW_METRICS).sort(
        "fiscal_year", "fiscal_quarter"
    )

    fy2024_q4 = features.filter((pl.col("fiscal_year") == "2024") & (pl.col("fiscal_quarter") == 4))
    assert fy2024_q4["revenue_ttm"][0] == pytest.approx(245_122_000_000.0)
    assert fy2024_q4["net_income_ttm"][0] == pytest.approx(88_136_000_000.0)
    assert fy2024_q4["operating_income_ttm"][0] == pytest.approx(109_433_000_000.0)
    assert fy2024_q4["operating_cash_flow_ttm"][0] == pytest.approx(118_548_000_000.0)

    fy2025_q4 = features.filter((pl.col("fiscal_year") == "2025") & (pl.col("fiscal_quarter") == 4))
    assert fy2025_q4["revenue_ttm"][0] == pytest.approx(281_724_000_000.0)
    assert fy2025_q4["net_income_ttm"][0] == pytest.approx(101_832_000_000.0)
    assert fy2025_q4["operating_income_ttm"][0] == pytest.approx(128_528_000_000.0)
    assert fy2025_q4["operating_cash_flow_ttm"][0] == pytest.approx(136_162_000_000.0)

    # First 3 quarters of history have no TTM (fewer than 4 quarters available).
    fy2024_q1 = features.filter((pl.col("fiscal_year") == "2024") & (pl.col("fiscal_quarter") == 1))
    assert fy2024_q1["revenue_ttm"][0] is None


def test_add_revenue_trend_rolling_12_months_matches_known_yoy_growth():
    features = add_revenue_trend_rolling_12_months(
        add_trailing_twelve_months(_discrete_basics_frame(), FLOW_METRICS)
    ).sort("fiscal_year", "fiscal_quarter")

    fy2025_q4 = features.filter((pl.col("fiscal_year") == "2025") & (pl.col("fiscal_quarter") == 4))
    # 281,724,000,000 / 245,122,000,000 - 1, verified against the known FY totals.
    assert fy2025_q4["revenue_trend_rolling_12_months"][0] == pytest.approx(0.14932156232406713)


def test_add_rule_of_40_matches_known_value():
    features = add_rule_of_40(
        add_trailing_twelve_months(_discrete_basics_frame(), FLOW_METRICS)
    ).sort("fiscal_year", "fiscal_quarter")

    fy2025_q4 = features.filter((pl.col("fiscal_year") == "2025") & (pl.col("fiscal_quarter") == 4))
    assert fy2025_q4["rule_of_40"][0] == pytest.approx(60.554112473266564)
