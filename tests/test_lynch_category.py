"""Tests for the Lynch fast-grower/stalwart classification.

Expected growth values are computed in plain Python from the fixture lists.
"""
from __future__ import annotations

from datetime import date, timedelta

import polars as pl
import pytest

from stock_analysis.backtest import build_rebalance_panel
from stock_analysis.features.category_lynch import classify_lynch_category

N = 16


def _quarter_end(i: int) -> date:
    year = 2020 + i // 4
    month = 3 * ((i % 4) + 1)
    return date(year, month, 31 if month in (3, 12) else 30)


def _growing(start: float, annual_growth: float) -> list[float]:
    quarterly = (1 + annual_growth) ** 0.25
    return [start * quarterly**i for i in range(N)]


def _company(
    cik: str,
    net_income: list[float],
    revenue: list[float] | None = None,
    shares: list[float] | None = None,
    *,
    is_utility: bool = False,
    period_ends: list[date] | None = None,
) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "cik": [cik] * N,
            "period_end": period_ends or [_quarter_end(i) for i in range(N)],
            "filing_date": [
                (period_ends or [_quarter_end(i) for i in range(N)])[i] + timedelta(days=40)
                for i in range(N)
            ],
            "net_income": net_income,
            "revenue": revenue or [10 * value for value in net_income],
            "total_assets": [1_000.0] * N,
            "common_shares_outstanding": shares or [100.0] * N,
            "is_utility": [is_utility] * N,
        }
    )


def _expected_growth(values: list[float], shares: list[float] | None = None) -> float:
    shares = shares or [100.0] * N
    current = sum(values[12:16]) / shares[15]
    previous = sum(values[0:4]) / shares[3]
    return (current / previous) ** (1 / 3) - 1


def _latest(frame: pl.DataFrame) -> dict:
    return classify_lynch_category(frame).sort("period_end").row(-1, named=True)


def test_fast_grower_needs_eps_and_revenue_growth() -> None:
    net_income = _growing(10.0, 0.25)
    row = _latest(_company("1", net_income))
    assert row["eps_growth_3y"] == pytest.approx(_expected_growth(net_income))
    assert row["lynch_fundamental_category"] == "fast_grower"

    slow_revenue = _latest(_company("1", net_income, revenue=_growing(500.0, 0.10)))
    assert slow_revenue["lynch_fundamental_category"] == "unclassified"
    assert slow_revenue["lynch_fundamental_reason"] == "revenue_growth_below_fast_grower"


def test_threshold_boundaries_are_respected() -> None:
    assert _latest(_company("1", _growing(10.0, 0.21)))["lynch_fundamental_category"] == "fast_grower"
    assert _latest(_company("1", _growing(10.0, 0.19)))["lynch_fundamental_category"] == "stalwart"
    below = _latest(_company("1", _growing(10.0, 0.07)))
    assert below["lynch_fundamental_reason"] == "eps_growth_below_stalwart"


def test_dilution_driven_growth_is_not_per_share_growth() -> None:
    net_income = _growing(10.0, 0.25)
    shares = _growing(100.0, 0.25)
    row = _latest(_company("1", net_income, shares=shares))
    assert row["eps_growth_3y"] == pytest.approx(_expected_growth(net_income, shares))
    assert row["eps_growth_3y"] == pytest.approx(0.0, abs=1e-9)
    assert row["lynch_fundamental_reason"] == "eps_growth_below_stalwart"


def test_stalwart_requires_twelve_profitable_quarters_and_stable_roa() -> None:
    steady = _growing(10.0, 0.10)
    assert _latest(_company("1", steady))["lynch_fundamental_reason"] == "stalwart_fundamentals"

    with_loss = steady.copy()
    with_loss[8] = -1.0  # outside both TTM endpoints, so EPS growth is unchanged
    assert _latest(_company("1", with_loss))["lynch_fundamental_reason"] == "not_profitable_12q"

    erratic = [value * (0.2 if i % 2 else 1.8) for i, value in enumerate(steady)]
    row = _latest(_company("1", erratic))
    assert row["roa_cv_12q"] > 0.5
    assert row["lynch_fundamental_reason"] == "unstable_roa"


def test_negative_missing_short_and_utility_rows_stay_unclassified() -> None:
    negative_start = [-5.0] * 4 + _growing(10.0, 0.25)[4:]
    assert _latest(_company("1", negative_start))["lynch_fundamental_reason"] == "nonpositive_earnings"

    missing_shares = [100.0] * N
    missing_shares[3] = None
    row = _latest(_company("1", _growing(10.0, 0.25), shares=missing_shares))
    assert row["lynch_fundamental_reason"] == "missing_inputs"
    assert row["eps_growth_3y"] is None

    gap_dates = [_quarter_end(i) for i in range(N)]
    gap_dates[:5] = [value - timedelta(days=365) for value in gap_dates[:5]]
    gap = _latest(_company("1", _growing(10.0, 0.25), period_ends=gap_dates))
    assert gap["lynch_fundamental_reason"] == "insufficient_history"

    utility = _latest(_company("1", _growing(10.0, 0.25), is_utility=True))
    assert utility["lynch_fundamental_reason"] == "utility_excluded"

    early = classify_lynch_category(_company("1", _growing(10.0, 0.25))).sort("period_end")
    assert early["lynch_fundamental_reason"][:N - 1].unique().to_list() == ["insufficient_history"]


def test_rebalance_panel_applies_stalwart_market_cap() -> None:
    features = pl.DataFrame(
        {
            "cik": ["1", "2", "3"],
            "sector": ["A"] * 3,
            "period_end": [date(2024, 3, 31)] * 3,
            "filing_date": [date(2024, 5, 1)] * 3,
            "common_shares_outstanding": [1e9, 1e8, 1e8],
            "fcf_ttm": [1.0] * 3,
            "gross_profitability": [0.5] * 3,
            "fcf_margin": [0.5] * 3,
            "piotroski_f_score": [5.0] * 3,
            "roa_ttm": [0.1] * 3,
            "revenue_acceleration": [0.0] * 3,
            "lynch_fundamental_category": ["stalwart", "stalwart", "fast_grower"],
            "lynch_fundamental_reason": ["stalwart_fundamentals", "stalwart_fundamentals", "fast_grower"],
        }
    )
    prices = pl.DataFrame(
        {
            "cik": ["1", "2", "3"],
            "trade_date": [date(2024, 6, 28)] * 3,
            "close": [20.0] * 3,
            "median_dollar_volume_63d": [2e6] * 3,
            "momentum_12_1_price_return": [0.1] * 3,
        }
    )
    panel = build_rebalance_panel(
        features, prices, rebalance_dates=[date(2024, 6, 30)], minimum_market_cap=0.0
    ).sort("cik")
    assert panel["lynch_category"].to_list() == ["stalwart", "unclassified", "fast_grower"]
    assert panel["lynch_reason"].to_list() == ["stalwart", "below_stalwart_market_cap", "fast_grower"]
