"""Unit tests for the Track A (`quality_*.py`) and Track B (`red_flag_*.py`)
feature functions.

Ground truth is computed independently in plain Python (see the `_expected_*`
helpers below) from the same synthetic input lists used to build the `basics`
fixture, rather than hardcoded against the polars implementation. This still
catches real bugs (wrong shift direction, wrong window size, wrong sign) since
the expected-value computation is a separate code path from
`src/stock_analysis/features/`.
"""
from __future__ import annotations

import statistics
from datetime import date

import polars as pl
import pytest

from stock_analysis.features import add_all_features
from stock_analysis.features.quality_gross_profitability import add_gross_profitability
from stock_analysis.features.quality_fcf import add_fcf
from stock_analysis.features.quality_piotroski_f_score import add_piotroski_f_score
from stock_analysis.features.quality_net_share_issuance import add_net_share_issuance
from stock_analysis.features.quality_roa_stability import add_roa_stability
from stock_analysis.features.quality_revenue_acceleration import add_revenue_acceleration
from stock_analysis.features.red_flag_sloan_accruals import add_sloan_accruals
from stock_analysis.features.red_flag_cfo_ni_divergence import add_cfo_ni_divergence_trend
from stock_analysis.features.red_flag_dso_trend import add_dso_trend
from stock_analysis.features.red_flag_beneish_m_score import add_beneish_m_score
from stock_analysis.features.red_flag_altman_z_score import add_altman_z_score
from stock_analysis.features.red_flag_goodwill_concentration import add_goodwill_concentration
from stock_analysis.features.red_flag_inventory_revenue_divergence import (
    add_inventory_revenue_divergence,
)

N_QUARTERS = 12

REVENUE = [100 + 5 * i for i in range(N_QUARTERS)]
COST_OF_REVENUE = [0.6 * r for r in REVENUE]
NET_INCOME = [0.1 * r for r in REVENUE]
OPERATING_CASH_FLOW = [ni + 5 for ni in NET_INCOME]  # CFO always exceeds NI (good quality)
OPERATING_INCOME = [0.15 * r for r in REVENUE]
CAPEX = [3.0] * N_QUARTERS
SGA_EXPENSE = [0.05 * r for r in REVENUE]
DEPRECIATION_AND_AMORTIZATION = [2.0] * N_QUARTERS
GOODWILL_IMPAIRMENT = [0.0] * (N_QUARTERS - 1) + [50.0]  # impairment only in the last quarter
TOTAL_ASSETS = [1000 + 10 * i for i in range(N_QUARTERS)]
TOTAL_LIABILITIES = [400 + 2 * i for i in range(N_QUARTERS)]
STOCKHOLDERS_EQUITY = [a - l for a, l in zip(TOTAL_ASSETS, TOTAL_LIABILITIES)]
TOTAL_CURRENT_ASSETS = [300 + 3 * i for i in range(N_QUARTERS)]
TOTAL_CURRENT_LIABILITIES = [150 + i for i in range(N_QUARTERS)]
ACCOUNTS_RECEIVABLE = [30 + i for i in range(N_QUARTERS)]
INVENTORY = [20 + 2 * i for i in range(N_QUARTERS)]  # grows faster than revenue
GOODWILL = [200.0] * N_QUARTERS
LONG_TERM_DEBT = [100 - 2 * i for i in range(N_QUARTERS)]  # deleveraging every quarter
RETAINED_EARNINGS = [500 + 8 * i for i in range(N_QUARTERS)]
PROPERTY_PLANT_EQUIPMENT = [400 + 5 * i for i in range(N_QUARTERS)]
COMMON_SHARES_OUTSTANDING = [1000 - 5 * i for i in range(N_QUARTERS)]  # steady buybacks


def _quarter_end(i: int) -> date:
    year = 2022 + i // 4
    month = 3 * ((i % 4) + 1)
    day = 31 if month in (3, 12) else 30
    return date(year, month, day)


@pytest.fixture(scope="module")
def basics() -> pl.DataFrame:
    rows = []
    for i in range(N_QUARTERS):
        fiscal_quarter = (i % 4) + 1
        rows.append(
            {
                "cik": "0000000001",
                "company_ticker": "TESTCO",
                "period_end": _quarter_end(i),
                "fiscal_year": str(2022 + i // 4),
                "fiscal_quarter": fiscal_quarter,
                "form": "10-K" if fiscal_quarter == 4 else "10-Q",
                # Enriched company-dimension columns (see add_company_sector).
                # TESTCO is a healthy manufacturer: non-financial, physical goods,
                # so the sector gates leave Altman Z and inventory divergence active.
                "sic": 3711,
                "sic_description": "Motor Vehicles & Passenger Car Bodies",
                "sector": "manufacturing",
                "is_financial": False,
                "is_utility": False,
                "is_physical_goods": True,
                "revenue": REVENUE[i],
                "cost_of_revenue": COST_OF_REVENUE[i],
                "net_income": NET_INCOME[i],
                "operating_cash_flow": OPERATING_CASH_FLOW[i],
                "operating_income": OPERATING_INCOME[i],
                "capex": CAPEX[i],
                "sga_expense": SGA_EXPENSE[i],
                "depreciation_and_amortization": DEPRECIATION_AND_AMORTIZATION[i],
                "goodwill_impairment": GOODWILL_IMPAIRMENT[i],
                "total_assets": TOTAL_ASSETS[i],
                "total_liabilities": TOTAL_LIABILITIES[i],
                "stockholders_equity": STOCKHOLDERS_EQUITY[i],
                "total_current_assets": TOTAL_CURRENT_ASSETS[i],
                "total_current_liabilities": TOTAL_CURRENT_LIABILITIES[i],
                "accounts_receivable": ACCOUNTS_RECEIVABLE[i],
                "inventory": INVENTORY[i],
                "goodwill": GOODWILL[i],
                "long_term_debt": LONG_TERM_DEBT[i],
                "retained_earnings": RETAINED_EARNINGS[i],
                "property_plant_equipment": PROPERTY_PLANT_EQUIPMENT[i],
                "common_shares_outstanding": COMMON_SHARES_OUTSTANDING[i],
            }
        )
    return pl.DataFrame(rows).sort("company_ticker", "period_end")


def _ttm(values: list[float], i: int) -> float | None:
    return sum(values[i - 3 : i + 1]) if i >= 3 else None


def _avg4(values: list[float], i: int) -> float | None:
    return sum(values[i - 3 : i + 1]) / 4 if i >= 3 else None


def _shift4(values: list[float | None], i: int) -> float | None:
    return values[i - 4] if i >= 4 else None


LAST = N_QUARTERS - 1  # index 11, the row every test checks


def test_add_gross_profitability(basics: pl.DataFrame):
    result = add_gross_profitability(basics)
    expected = (_ttm(REVENUE, LAST) - _ttm(COST_OF_REVENUE, LAST)) / _avg4(TOTAL_ASSETS, LAST)
    assert result["gross_profitability"][LAST] == pytest.approx(expected)


def test_add_fcf(basics: pl.DataFrame):
    result = add_fcf(basics)
    assert result["fcf"][LAST] == pytest.approx(OPERATING_CASH_FLOW[LAST] - CAPEX[LAST])

    fcf_ttm_last = _ttm(OPERATING_CASH_FLOW, LAST) - _ttm(CAPEX, LAST)
    assert result["fcf_ttm"][LAST] == pytest.approx(fcf_ttm_last)

    fcf_margin_last = fcf_ttm_last / _ttm(REVENUE, LAST)
    assert result["fcf_margin"][LAST] == pytest.approx(fcf_margin_last)

    fcf_ttm_prior = _ttm(OPERATING_CASH_FLOW, LAST - 4) - _ttm(CAPEX, LAST - 4)
    fcf_margin_prior = fcf_ttm_prior / _ttm(REVENUE, LAST - 4)
    assert result["fcf_margin_trend"][LAST] == pytest.approx(fcf_margin_last - fcf_margin_prior)


def test_add_net_share_issuance(basics: pl.DataFrame):
    result = add_net_share_issuance(basics)
    shares_growth = COMMON_SHARES_OUTSTANDING[LAST] / COMMON_SHARES_OUTSTANDING[LAST - 4] - 1
    assert result["net_share_issuance"][LAST] == pytest.approx(-shares_growth)
    # Buybacks every quarter (share count strictly falling) => positive signal.
    assert result["net_share_issuance"][LAST] > 0


def test_add_roa_stability(basics: pl.DataFrame):
    result = add_roa_stability(basics)
    expected_roa_ttm = _ttm(NET_INCOME, LAST) / _avg4(TOTAL_ASSETS, LAST)
    assert result["roa_ttm"][LAST] == pytest.approx(expected_roa_ttm)

    quarterly_roa = [ni / ta for ni, ta in zip(NET_INCOME, TOTAL_ASSETS)]
    expected_volatility = statistics.stdev(quarterly_roa)  # window covers all 12 rows at the last index
    assert result["roa_volatility_12q"][LAST] == pytest.approx(expected_volatility)


def test_add_revenue_acceleration(basics: pl.DataFrame):
    result = add_revenue_acceleration(basics)

    def growth(i: int) -> float:
        return _ttm(REVENUE, i) / _ttm(REVENUE, i - 4) - 1

    expected_acceleration = growth(LAST) - growth(LAST - 1)
    assert result["revenue_acceleration"][LAST] == pytest.approx(expected_acceleration)

    # Gross margin is constant (COGS is always 60% of revenue) => stable/rising
    # gate passes, so the gated column must equal the ungated one here.
    assert result["revenue_acceleration_gated"][LAST] == pytest.approx(expected_acceleration)


def test_add_piotroski_f_score(basics: pl.DataFrame):
    result = add_piotroski_f_score(basics)
    score = result["piotroski_f_score"][LAST]

    # By construction every one of the 9 components should be met at the last row:
    # profitable, cash-generative, improving ROA, CFO > NI, deleveraging, improving
    # current ratio (current assets grow faster than current liabilities), no new
    # shares (buybacks), improving gross margin is flat/constant not improving --
    # so we only assert the score is high, not a perfect 9, since gross margin is
    # constant (not strictly improving) by construction.
    assert score >= 7
    assert 0 <= score <= 9


def test_add_sloan_accruals(basics: pl.DataFrame):
    result = add_sloan_accruals(basics)
    accruals_ttm = _ttm(NET_INCOME, LAST) - _ttm(OPERATING_CASH_FLOW, LAST)
    expected = accruals_ttm / _avg4(TOTAL_ASSETS, LAST)
    assert result["sloan_accruals"][LAST] == pytest.approx(expected)
    # CFO always exceeds NI by construction => negative accruals, not flagged.
    assert expected < 0
    assert result["sloan_accruals_flag"][LAST] == (abs(expected) > 0.10)


def test_add_cfo_ni_divergence_trend(basics: pl.DataFrame):
    result = add_cfo_ni_divergence_trend(basics)
    # CFO > NI in every quarter by construction, so the trailing-8-quarter count is 0.
    assert result["cfo_ni_divergence_count_8q"][LAST] == 0
    assert result["cfo_ni_divergence_flag"][LAST] is False


def test_add_dso_trend(basics: pl.DataFrame):
    result = add_dso_trend(basics)
    revenue_ttm_last = _ttm(REVENUE, LAST)
    expected_dso = ACCOUNTS_RECEIVABLE[LAST] / revenue_ttm_last * 365
    assert result["dso"][LAST] == pytest.approx(expected_dso)

    revenue_ttm_prior = _ttm(REVENUE, LAST - 4)
    expected_dso_prior = ACCOUNTS_RECEIVABLE[LAST - 4] / revenue_ttm_prior * 365
    assert result["dso_trend"][LAST] == pytest.approx(expected_dso - expected_dso_prior)


def test_add_beneish_m_score(basics: pl.DataFrame):
    result = add_beneish_m_score(basics)
    # Constructed data has no red flags (stable margins, growing sales, no
    # aggressive receivable/inventory build vs sales), so the score should be
    # well below the -1.78 manipulation threshold and not flagged.
    assert result["beneish_m_score"][LAST] is not None
    assert result["beneish_m_score_flag"][LAST] is False


def test_add_altman_z_score(basics: pl.DataFrame):
    result = add_altman_z_score(basics)
    working_capital = TOTAL_CURRENT_ASSETS[LAST] - TOTAL_CURRENT_LIABILITIES[LAST]
    ebit_ttm = _ttm(OPERATING_INCOME, LAST)
    expected = (
        6.56 * (working_capital / TOTAL_ASSETS[LAST])
        + 3.26 * (RETAINED_EARNINGS[LAST] / TOTAL_ASSETS[LAST])
        + 6.72 * (ebit_ttm / TOTAL_ASSETS[LAST])
        + 1.05 * (STOCKHOLDERS_EQUITY[LAST] / TOTAL_LIABILITIES[LAST])
    )
    assert result["altman_z_double_prime_score"][LAST] == pytest.approx(expected)
    # A financially healthy synthetic company should be well outside distress zone.
    assert result["altman_z_score_flag"][LAST] is False


def test_add_goodwill_concentration(basics: pl.DataFrame):
    result = add_goodwill_concentration(basics)
    assert result["goodwill_concentration"][LAST] == pytest.approx(
        GOODWILL[LAST] / TOTAL_ASSETS[LAST]
    )
    # Impairment only occurs in the last quarter, so the trailing-12-quarter sum
    # (a window that, at the last row, covers all 12 quarters) picks it up.
    assert result["goodwill_impairment_trailing_3y"][LAST] == pytest.approx(
        sum(GOODWILL_IMPAIRMENT)
    )
    assert result["goodwill_impairment_flag_3y"][LAST] is True


def test_add_inventory_revenue_divergence(basics: pl.DataFrame):
    result = add_inventory_revenue_divergence(basics)
    inventory_growth = INVENTORY[LAST] / INVENTORY[LAST - 4] - 1
    revenue_growth_ttm = _ttm(REVENUE, LAST) / _ttm(REVENUE, LAST - 4) - 1
    expected = inventory_growth - revenue_growth_ttm
    assert result["inventory_revenue_divergence"][LAST] == pytest.approx(expected)
    # Inventory (+2/quarter on a rising base) grows faster than revenue here.
    assert expected > 0
    assert result["inventory_revenue_divergence_flag"][LAST] == (expected > 0.10)


def test_add_all_features_runs_end_to_end(basics: pl.DataFrame):
    """The single orchestrator must run without error and add every expected column."""
    features = add_all_features(basics)

    expected_new_columns = {
        "revenue_ttm",
        "net_income_ttm",
        "operating_income_ttm",
        "operating_cash_flow_ttm",
        "revenue_trend_rolling_12_months",
        "rule_of_40",
        "gross_profitability",
        "fcf",
        "fcf_ttm",
        "fcf_margin",
        "fcf_margin_trend",
        "piotroski_f_score",
        "net_share_issuance",
        "roa_ttm",
        "roa_volatility_12q",
        "revenue_acceleration",
        "revenue_acceleration_gated",
        "sloan_accruals",
        "sloan_accruals_flag",
        "cfo_ni_divergence_count_8q",
        "cfo_ni_divergence_flag",
        "dso",
        "dso_trend",
        "dso_trend_flag",
        "beneish_m_score",
        "beneish_m_score_flag",
        "altman_z_double_prime_score",
        "altman_z_score_flag",
        "goodwill_concentration",
        "goodwill_impairment_trailing_3y",
        "goodwill_impairment_flag_3y",
        "inventory_revenue_divergence",
        "inventory_revenue_divergence_flag",
    }
    assert expected_new_columns.issubset(set(features.columns))
    assert features.height == basics.height
